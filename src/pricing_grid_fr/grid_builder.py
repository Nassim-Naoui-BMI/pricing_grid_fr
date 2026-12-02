import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple

import numpy as np
import pandas as pd
from openpyxl import Workbook

from src.pricing_grid_fr import config
from src.pricing_grid_fr.formatter import ExcelFormatter

# Bloc d'informations : lignes 2 à 5, en-tête du tableau en ligne 7
TABLE_HEADER_ROW = 7

# Clé du dictionnaire produit traitée à part dans la synthèse
SECTION_COMPOSANTS = "Composants et Isolations"

_FORBIDDEN_CHARS = re.compile(r'[\\/:*?"<>|]+')


def safe_filename(name: str) -> str:
    """Retire les caractères interdits dans un nom de fichier / dossier."""
    return _FORBIDDEN_CHARS.sub("-", str(name)).strip().rstrip(".")


@dataclass
class ConsolidatedGroup:
    """Un paquet de clients = une grille consolidée."""

    level: str  # clé de config.GROUP_LEVELS (h1, h2, h3, dr, dc)
    label: str  # valeur du niveau (ex : nom du groupement, du DR, du DC)
    client_ids: List[int] = field(default_factory=list)
    dr: Optional[str] = None  # DR de rattachement (routage des grilles DC)

    @property
    def level_label(self) -> str:
        return config.GROUP_LEVELS[self.level]["label"]


class GridBuilder:

    def __init__(
        self,
        data_loader,
        output_dir: str = config.DIR_STAGGING,
        formatter: Optional[ExcelFormatter] = None,
    ):
        self.db = data_loader
        self.output_dir = Path(output_dir)
        self.validity_period = config.VALIDITY_PERIOD
        self.formatter = formatter or ExcelFormatter()
        # Index client -> lookup O(1) au lieu d'un filtre sur tout le DataFrame
        self._clients = self.db.clients.drop_duplicates("id_externe").set_index(
            "id_externe"
        )

    # ------------------------------------------------------------- métadonnées
    def _get_client_info(self, client_id: int) -> dict:
        """Récupère les métadonnées du client pour l'en-tête du fichier."""
        if client_id not in self._clients.index:
            return {"nom": "Inconnu", "dep": "00", "delegue": "Inconnu"}

        row = self._clients.loc[client_id]
        # On privilégie 'dc' s'il existe, sinon 'dr', sinon 'Inconnu'
        delegue = row.get("dc", row.get("dr", "Inconnu"))

        return {
            "nom": row.get("nom_client", "Inconnu"),
            "dep": str(row.get("code_dep", "00")),
            "delegue": delegue,
        }

    def _client_header(self, client_id: int, info: dict) -> List[Tuple[str, object]]:
        return [
            ("N° client :", client_id),
            ("Nom client :", info["nom"]),
            ("Délégué :", info["delegue"]),
            ("Date de validité :", self.validity_period),
        ]

    def _group_header(self, group: ConsolidatedGroup) -> List[Tuple[str, object]]:
        return [
            ("Groupement :", group.label),
            ("Niveau :", group.level_label),
            ("Nb agences :", len(group.client_ids)),
            ("Date de validité :", self.validity_period),
        ]

    def _agences_table(self, client_ids: List[int]) -> pd.DataFrame:
        cols = {
            "id_externe": "N° client",
            "nom_client": "Nom client",
            "code_dep": "Dép.",
            "dc": "DC",
            "dr": "DR",
        }
        ids = [i for i in client_ids if i in self._clients.index]
        df = self._clients.loc[ids].reset_index()
        return df.loc[:, [c for c in cols if c in df.columns]].rename(columns=cols)

    # ------------------------------------------------------------- synthèse
    def _build_summary(
        self, df: pd.DataFrame, dictionary
    ) -> Tuple[pd.DataFrame, List[int]]:
        """
        Génère la synthèse des remises moyennes par catégories.
        Retourne (tableau, niveau de chaque ligne) ; le niveau (1, 2, 3) sert
        à la mise en forme, sans dépendre de numéros de lignes figés.
        """

        if "Remise totale" not in df.columns or "Hiérarchie 1" not in df.columns:
            return pd.DataFrame(), []

        rows, levels = [], []

        def add(label, value, level):
            rows.append({"Catégorie": label, "Remise Moyenne": value})
            levels.append(level)

        # --- 1. Terre Cuite et Béton ---
        # "Composants et Isolations" est traité par les sections 2 à 4 : le
        # parcourir ici créait une section en double avec des moyennes vides
        # (aucun article n'a "Composants et Isolations" en Hiérarchie 1).
        for key, h2_dict in dictionary.items():
            if key == SECTION_COMPOSANTS:
                continue
            # Masque et calcul Niveau 1
            mask_h1 = df["Hiérarchie 1"] == key
            # Remise moyenne de la famille (ex : toute la gamme Béton)
            add(key, df.loc[mask_h1, "Remise totale"].mean(), 1)

            # Niveau 2 & 3
            for jkey, h3_list in h2_dict.items():
                is_tuile = jkey.startswith("Tuiles")

                # Masque et calcul Niveau 2
                if is_tuile:
                    mask_h2 = df["Hiérarchie 2"] == jkey
                else:
                    # On réutilise mask_h1 pour la performance
                    mask_h2 = mask_h1 & (
                        df["Hiérarchie 2"].str.slice(0, 11) == "Accessoires"
                    )

                # Remise moyenne de la sous-famille (ex : Tuiles Béton)
                add(jkey, df.loc[mask_h2, "Remise totale"].mean(), 2)

                # Niveau 3 : une seule passe groupby au lieu d'un filtre par profil
                means_h3 = df.loc[mask_h2].groupby("Hiérarchie 3")["Remise totale"].mean()
                for kkey in sorted(h3_list):
                    add(kkey, means_h3.get(kkey, np.nan), 3)

        # --- 2. Composants et Isolation (Global) ---
        mask_not_in_dict = ~df["Hiérarchie 1"].isin(dictionary.keys())
        add(
            SECTION_COMPOSANTS,
            df.loc[mask_not_in_dict, "Remise totale"].mean(),
            1,
        )

        # --- 3. Composants ---
        mask_composants = (df["Hiérarchie 1"] == "Composants toits en pente") & (
            df["Hiérarchie 2"] != "Isolation"
        )
        add("Composants", df.loc[mask_composants, "Remise totale"].mean(), 2)

        # Composants enfants (Utilisation de groupby pour la performance)
        composants_df = df.loc[mask_composants]
        if not composants_df.empty:
            comp_means = composants_df.groupby("Hiérarchie 3")["Remise totale"].mean()
            for cat, mean_val in sorted(comp_means.items()):
                add(cat, mean_val, 3)

        # --- 4. Isolation ---
        mask_isolation = df["Hiérarchie 2"] == "Isolation"
        add("Isolation", df.loc[mask_isolation, "Remise totale"].mean(), 2)

        # Isolation enfants (Utilisation de groupby pour la performance)
        isolation_df = df.loc[mask_isolation]
        if not isolation_df.empty:
            iso_means = isolation_df.groupby("Hiérarchie 3")["Remise totale"].mean()
            for cat, mean_val in sorted(iso_means.items()):
                add(cat, mean_val, 3)

        return pd.DataFrame(rows), levels

    # ------------------------------------------------------------- écriture
    def _write_workbook(
        self,
        filepath: Path,
        df: pd.DataFrame,
        header: List[Tuple[str, object]],
        product_dictionary: Optional[dict],
        with_summary: bool,
        agences: Optional[pd.DataFrame] = None,
    ) -> str:
        """Écrit + met en forme le classeur en mémoire, puis le sauvegarde une fois."""
        if len(df) + TABLE_HEADER_ROW > config.EXCEL_MAX_ROWS:
            raise ValueError(
                f"{filepath.name} : {len(df)} lignes, au-delà de la limite Excel "
                f"({config.EXCEL_MAX_ROWS}). Réduire la taille du groupe."
            )

        # Mode write-only : écriture en flux, mémoire constante quelle que soit
        # la taille de la grille (cf. formatter)
        wb = Workbook(write_only=True)
        self.formatter.register_styles(wb)

        # Onglet 1 : Grille tarifaire
        ws_grid = wb.create_sheet("Grille tarifaire")
        self.formatter.write_grid(ws_grid, df, header)

        # Onglet 2 : Synthèse (uniquement si non dérogatoire)
        if with_summary:
            df_summary, levels = self._build_summary(df, product_dictionary or {})
            if not df_summary.empty:
                ws_summary = wb.create_sheet("Synthèse")
                self.formatter.write_summary(ws_summary, df_summary, header, levels)

        # Onglet 3 : Liste des agences (grilles consolidées)
        if agences is not None:
            ws_ag = wb.create_sheet("Agences")
            self.formatter.write_table(ws_ag, agences, header)

        self.output_dir.mkdir(parents=True, exist_ok=True)
        wb.save(filepath)
        return str(filepath)

    def create_excel(
        self,
        df: pd.DataFrame,
        client_id: int,
        product_dictionary: Optional[dict] = None,
        is_derog: bool = False,
    ) -> str:
        """Grille individuelle (1 client) : fichier Excel déjà mis en forme."""
        info = self._get_client_info(client_id)

        # Définition du nom de fichier
        suffix = "_dérog" if is_derog else ""
        filename = safe_filename(f"{client_id}_{info['nom']}_{info['dep']}{suffix}")
        filepath = self.output_dir / f"{filename}.xlsx"

        return self._write_workbook(
            filepath,
            df,
            self._client_header(client_id, info),
            product_dictionary,
            with_summary=not is_derog,
        )

    def create_consolidated_excel(
        self,
        df: pd.DataFrame,
        group: ConsolidatedGroup,
        product_dictionary: Optional[dict] = None,
    ) -> str:
        """
        Grille consolidée (1 fichier par groupe) : même structure que la grille
        individuelle avec une ligne par agence x article, un en-tête "groupement"
        et un onglet listant les agences du groupe.
        """
        filename = safe_filename(f"{group.label}_consolidée")
        filepath = self.output_dir / f"{filename}.xlsx"

        return self._write_workbook(
            filepath,
            df,
            self._group_header(group),
            product_dictionary,
            with_summary=True,
            agences=self._agences_table(group.client_ids),
        )
