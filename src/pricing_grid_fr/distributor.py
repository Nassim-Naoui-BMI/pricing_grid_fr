import shutil
from pathlib import Path
from typing import Optional

from src.pricing_grid_fr import config
from src.pricing_grid_fr.grid_builder import ConsolidatedGroup, safe_filename


class FileDistributor:
    def __init__(
        self,
        data_loader,
        drive_base_path: str = config.DIR_STOCKAGE,
    ):
        self.db = data_loader
        self.drive_base = Path(drive_base_path)
        self.title_dir = f"GM{config.ANNEE}"
        # Index client -> lookup O(1) au lieu d'un filtre sur tout le DataFrame
        self._clients = self.db.clients.drop_duplicates("id_externe").set_index(
            "id_externe"
        )

    # ------------------------------------------------------------- chemins
    def dr_dir(self, dr: str) -> Path:
        """Racine du dossier DR : <base>/GM2026 - <DR>"""
        return self.drive_base / safe_filename(f"{self.title_dir} - {dr}")

    def dc_dir(self, dr: str, dc: str) -> Path:
        """Racine du dossier DC : <base>/GM2026 - <DR>/GM2026 - <DC>"""
        return self.dr_dir(dr) / safe_filename(f"{self.title_dir} - {dc}")

    def consolidated_dir(self, group: ConsolidatedGroup) -> Path:
        """
        Dossier cible d'une grille consolidée selon le niveau de regroupement :
          Hiérarchie Niv 1      -> <base>/Grilles Nationales
          Hiérarchie Niv 2 / 3  -> <base>/Grilles Régionales
          DR                    -> racine du dossier DR
          DC                    -> racine du dossier DC
        """
        destination = config.GROUP_LEVELS[group.level]["destination"]
        if destination == "national":
            return self.drive_base / config.DIR_NAME_NATIONAL
        if destination == "regional":
            return self.drive_base / config.DIR_NAME_REGIONAL
        if destination == "dr":
            return self.dr_dir(group.label)
        if destination == "dc":
            return self.dc_dir(group.dr or "Inconnu", group.label)
        raise ValueError(f"Destination inconnue pour le niveau {group.level}")

    # ------------------------------------------------------------- déplacement
    @staticmethod
    def _move(source_path: Path, target_dir: Path) -> Path:
        target_dir.mkdir(parents=True, exist_ok=True)
        target_path = target_dir / source_path.name
        # Déplacement et écrasement si existant
        shutil.move(source_path, target_path)
        print(f"✅ {source_path.name} déplacé vers {target_dir}")
        return target_path

    def move_to_drive(self, filepath: str, client_id: int) -> Optional[Path]:
        """Déplace une grille individuelle vers le bon dossier du Drive."""
        source_path = Path(filepath)
        if not source_path.exists():
            print(f"Erreur : Le fichier {source_path.name} n'existe pas.")
            return None

        if client_id not in self._clients.index:
            print(f"Erreur : Client {client_id} introuvable pour le routage.")
            return None

        row = self._clients.loc[client_id]
        dr = str(row.get("dr", "Inconnu"))
        dc = str(row.get("dc", "Inconnu"))
        dep = str(row.get("code_dep", "00"))

        # G:/Mon Drive/.../GM2026 - DR/GM2026 - DC/DEP
        return self._move(source_path, self.dc_dir(dr, dc) / dep)

    def move_consolidated_to_drive(
        self, filepath: str, group: ConsolidatedGroup
    ) -> Optional[Path]:
        """Déplace une grille consolidée vers le dossier de son niveau."""
        source_path = Path(filepath)
        if not source_path.exists():
            print(f"Erreur : Le fichier {source_path.name} n'existe pas.")
            return None
        return self._move(source_path, self.consolidated_dir(group))
