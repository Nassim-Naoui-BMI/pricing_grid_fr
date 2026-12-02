import time
from typing import Callable, Hashable, List, Sequence, TypeVar

from src.pricing_grid_fr import config
from src.pricing_grid_fr.pricing_engine import PricingEngine
from src.pricing_grid_fr.grid_builder import ConsolidatedGroup, GridBuilder
from src.pricing_grid_fr.distributor import FileDistributor
from src.pricing_grid_fr.notifier import ProgressNotifier

T = TypeVar("T")

# Portion du chemin Drive masquée dans les logs affichés à l'utilisateur
_HIDDEN_PATH_CHAIN = (
    ".shortcut-targets-by-id\\1Hn5W4bo3IaXRI-17oRWJJAdiQ2Cd0KfE"
    "\\BMI France_BI_Sales\\pricing-grid-fr"
)


def clean_path(path) -> str:
    return str(path).replace(_HIDDEN_PATH_CHAIN, "...")


class GridOrchestrator:
    def __init__(self, redis_cache):
        print("Initialisation de l'orchestrateur...")
        self.loader = redis_cache
        self.engine = PricingEngine(self.loader)
        self.builder = GridBuilder(self.loader)
        self.distributor = FileDistributor(self.loader)
        self.notifier = ProgressNotifier()

    # ================================================================ GROUPES
    def build_groups(
        self, level: str, groups_ids: Sequence[Sequence[int]]
    ) -> List[ConsolidatedGroup]:
        """
        Transforme les sous-listes d'ids envoyées par l'UI en groupes consolidés.
        Le libellé du groupe (et le DR de rattachement pour les DC) est déduit de
        la BDD client : c'est la valeur du niveau partagée par les clients du paquet.
        """
        column = config.GROUP_LEVELS[level]["column"]
        parents = config.GROUP_LEVELS[level].get("parents", [])
        clients = self.loader.clients.drop_duplicates("id_externe").set_index(
            "id_externe"
        )
        ambiguous = self._ambiguous_values(clients, column, parents)

        groups = []
        for idx, ids in enumerate(groups_ids, 1):
            ids = list(dict.fromkeys(int(i) for i in ids))  # dédoublonnage
            known = clients.loc[clients.index.intersection(ids)]

            values = known[column].dropna() if column in known else []
            if len(values):
                label = str(values.mode().iloc[0])
                if values.nunique() > 1:
                    print(
                        f"⚠️ Groupe {idx} : plusieurs valeurs de '{column}' "
                        f"({values.unique().tolist()}), libellé retenu : {label}"
                    )
                # Nom présent sous plusieurs parents : on préfixe par le chemin
                # (évite deux groupes/fichiers homonymes dans le même dossier)
                if label in ambiguous:
                    path = known.loc[known[column] == label, parents].dropna()
                    if len(path):
                        prefix = path.astype(str).agg(" - ".join, axis=1).mode().iloc[0]
                        label = f"{prefix} - {label}"
            else:
                label = f"Groupe {idx}"

            dr = None
            if "dr" in known and known["dr"].notna().any():
                dr = str(known["dr"].dropna().mode().iloc[0])

            groups.append(
                ConsolidatedGroup(level=level, label=label, client_ids=ids, dr=dr)
            )
        return groups

    @staticmethod
    def _ambiguous_values(clients, column: str, parents: List[str]) -> set:
        """Valeurs du niveau qui existent sous plusieurs chemins de parents."""
        cols = [c for c in parents if c in clients.columns]
        if not cols or column not in clients.columns:
            return set()
        paths = clients.dropna(subset=[column])[[column, *cols]].drop_duplicates()
        counts = paths[column].value_counts()
        return set(counts[counts > 1].index.astype(str))

    # ================================================================ UNITAIRE
    def process_single_client(self, client_id: int):
        """Traite la grille standard et la grille dérogatoire pour un client."""

        # 1. Grille Standard (Diffus)
        df_std = self.engine.calculate_grid(client_id, is_derog=False)
        if not df_std.empty:
            path_std = self.builder.create_excel(
                df_std, client_id, self.loader.dic_produits, is_derog=False
            )
            target_path = self.distributor.move_to_drive(path_std, client_id)
            self.notifier.send_log(
                step="PROGRESS",
                message=f"Grille éditée dans : {clean_path(target_path)}",
            )

        # 2. Grille Dérogatoire (Table 73/74)
        df_derog = self.engine.calculate_grid(client_id, is_derog=True)
        if not df_derog.empty:
            path_derog = self.builder.create_excel(df_derog, client_id, is_derog=True)
            target_path = self.distributor.move_to_drive(path_derog, client_id)
            self.notifier.send_log(
                step="PROGRESS",
                message=f"Grille éditée dans : {clean_path(target_path)}",
            )

    def process_single_group(self, group: ConsolidatedGroup):
        """
        Traite une grille consolidée : une ligne par agence x article.
        Les grilles dérogatoires sont ignorées pour les grilles consolidées.
        """
        df = self.engine.calculate_grid(
            group.client_ids, is_derog=False, consolidated=True
        )
        if df.empty:
            self.notifier.send_log(
                step="PROGRESS",
                message=f"Aucune ligne tarifaire pour le groupe {group.label}",
            )
            return

        path = self.builder.create_consolidated_excel(
            df, group, self.loader.dic_produits
        )
        target_path = self.distributor.move_consolidated_to_drive(path, group)
        self.notifier.send_log(
            step="PROGRESS",
            message=f"Grille consolidée éditée dans : {clean_path(target_path)}",
        )

    # ================================================================ BATCHS
    def process_batch(
        self,
        client_ids: List[int],
        max_retries: int = 3,
        delay_between_retries: int = 5,
    ):
        """Grilles individuelles : un fichier par client."""
        self._run_with_retries(
            items=client_ids,
            process=self.process_single_client,
            key=lambda client_id: client_id,
            describe=lambda client_id: f"Édition de la grille : {client_id}",
            unit="clients",
            max_retries=max_retries,
            delay_between_retries=delay_between_retries,
        )

    def process_consolidated_batch(
        self,
        level: str,
        groups_ids: Sequence[Sequence[int]],
        max_retries: int = 3,
        delay_between_retries: int = 5,
    ):
        """Grilles consolidées : un fichier par groupe de clients."""
        groups = self.build_groups(level, groups_ids)
        self._run_with_retries(
            items=groups,
            process=self.process_single_group,
            key=lambda g: g.label,
            describe=lambda g: (
                f"Édition de la grille consolidée : {g.label} "
                f"({len(g.client_ids)} agences)"
            ),
            unit="groupes",
            max_retries=max_retries,
            delay_between_retries=delay_between_retries,
        )

    def _run_with_retries(
        self,
        items: Sequence[T],
        process: Callable[[T], None],
        key: Callable[[T], Hashable],
        describe: Callable[[T], str],
        unit: str,
        max_retries: int = 3,
        delay_between_retries: int = 5,
    ):
        """
        Traite une liste d'éléments (clients ou groupes).
        En cas d'échec, l'élément est placé dans une file d'attente pour être réessayé.
        """
        pending = list(items)
        total = len(pending)
        success_count = 0
        attempt = 1

        while pending and attempt <= max_retries:
            print(
                f"\n--- Lancement du Batch (Essai {attempt}/{max_retries}) - "
                f"{len(pending)} {unit} restants ---"
            )

            # File temporaire pour stocker les échecs de la tentative en cours
            current_failures = []

            for item in pending:
                try:
                    self.notifier.send_log(step="START", message=describe(item))

                    process(item)

                    success_count += 1
                    progress = round((success_count / total) * 100)
                    print(f"[{key(item)}] Traitement réussi.")
                    self.notifier.send_log(
                        step="PROGRESS",
                        message=f"Avancement : {progress} %",
                        progress_percent=progress,
                    )
                except Exception as e:
                    print(f"[{key(item)}] Erreur lors du traitement : {e}")
                    self.notifier.send_log(
                        step="WARNING",
                        message=f"[{key(item)}] Erreur (essai {attempt}) : {e}",
                    )
                    current_failures.append(item)

            pending = current_failures

            if pending and attempt < max_retries:
                print(
                    f"Attente de {delay_between_retries} secondes avant de relancer "
                    f"les {len(pending)} échecs..."
                )
                time.sleep(delay_between_retries)

            attempt += 1

        # Bilan final
        if pending:
            failed = [key(item) for item in pending]
            print(
                f"\nÉchec définitif après {max_retries} tentatives : {failed}"
            )
            self.notifier.send_log(
                step="DONE",
                message=(
                    f"Traitement terminé avec des échecs sur {len(failed)} {unit}. "
                    f"| liste : {failed}"
                ),
            )
        else:
            print("\nTous les éléments ont été traités avec succès !")
            self.notifier.send_log(
                step="DONE", message=f"Tous les {unit} ont été traités avec succès !"
            )
