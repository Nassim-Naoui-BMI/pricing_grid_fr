from pathlib import Path
from dotenv import load_dotenv
import os

load_dotenv()
print(".env loaded")

# --- MODE MOCK ---
# MOCK_MODE=1 : données synthétiques + Redis en mémoire (fakeredis) + Drive local.
# Permet de développer/tester sans accès aux fichiers SAP, au Drive ni à Redis.
MOCK_MODE = os.getenv("MOCK_MODE", "0").strip().lower() in ("1", "true", "yes")

# --- REDIS ---
REDIS_HOST = os.getenv("REDIS_HOST", "localhost")
REDIS_PORT = int(os.getenv("REDIS_PORT", "6379"))

# --- CHEMINS DE BASE ---
_g_drive = os.getenv("G_DRIVE")
if MOCK_MODE and (not _g_drive or _g_drive == "G_DRIVE_PATH"):
    _g_drive = str(Path(__file__).resolve().parents[2] / "_mock_drive")
if not _g_drive:
    raise RuntimeError(
        "Variable d'environnement G_DRIVE absente (ou lancer avec MOCK_MODE=1)."
    )
BASE_DIR = Path(_g_drive)

# --- CONSTANTE TEMPORELLE ---
ANNEE = 2026
VALIDITY_PERIOD = "01/10/2026 - 31/12/2026"

# --- CHEMIN MÉTIERS ---
BASE_DIR_PRICING = BASE_DIR / "pricing-grid-fr"
BASE_DIR_SALES = BASE_DIR / "sales-data-services"


# --- CHEMINS DE TRAVAIL
DIR_BDD = BASE_DIR_SALES / "01 - BDD"
DIR_SAP = BASE_DIR_PRICING / "01 - Extractions SAP"
DIR_SAP_CURRENT = DIR_SAP / f"{ANNEE}"
DIR_STAGGING = BASE_DIR_PRICING / "02 - Stagging"
DIR_STOCKAGE = BASE_DIR_PRICING / "03 - Dépôt des grilles" / "01 - Grilles Monier"

# --- DOSSIERS DES GRILLES CONSOLIDÉES ---
DIR_NAME_NATIONAL = "Grilles Nationales"
DIR_NAME_REGIONAL = "Grilles Régionales"

# --- NOMS DES FICHIERS ---
FILES = {
    "clients": f"bdd_client_{ANNEE}.xlsx",
    "produits_sap": f"Hierarchie produit {ANNEE} V2.xlsx",
    "produits_bdd": "bdd_produit.xlsx",
    "zpr0": f"ZPR0_{ANNEE}.xlsx",
    "zd01": f"ZD01_MON_{ANNEE}.xlsx",
    "zd03_art": f"ZD03_DIFF_ART_{ANNEE}.xlsx",
    "zd03_ph6": f"ZD03_DIFF_PH6_{ANNEE}.xlsx",
    "zd03_derog": "ZD03_73_74.xlsx",
    "zeco": "ZECO.xlsx",
}

# --- CONSTANTES METIER ---
MARQUE_CIBLE = "MON"
CODE_DEROG = 4001473

CATEGORIES_TUILES = ["Clay Main Tiles", "Concrete Main Tiles"]
ARTICLES_GENOISES = [
    "10036569",
    "10036570",
    "10036571",
    "10036572",
    "10036574",
    "10036576",
]
ARTICLE_CARTON = "20012666"

# --- NIVEAUX DE REGROUPEMENT (GRILLES CONSOLIDÉES) ---
# clé envoyée par l'UI -> colonne de la BDD client + libellé + destination
#   destination "national" : <DIR_STOCKAGE>/Grilles Nationales
#   destination "regional" : <DIR_STOCKAGE>/Grilles Régionales
#   destination "dr"       : racine du dossier DR
#   destination "dc"       : racine du dossier DC
GROUP_LEVELS = {
    "h1": {
        "column": "cust_sales_level_1",
        "label": "Hiérarchie Niv 1",
        "destination": "national",
    },
    "h2": {
        "column": "cust_sales_level_2",
        "label": "Hiérarchie Niv 2",
        "destination": "regional",
        # niveaux parents : un même nom sous deux parents = deux groupes distincts
        "parents": ["cust_sales_level_1"],
    },
    "h3": {
        "column": "cust_sales_level_3",
        "label": "Hiérarchie Niv 3",
        "destination": "regional",
        "parents": ["cust_sales_level_1", "cust_sales_level_2"],
    },
    "dr": {"column": "dr", "label": "Directeur Régional (DR)", "destination": "dr"},
    "dc": {"column": "dc", "label": "Délégué Commercial (DC)", "destination": "dc"},
}

# Limite de lignes d'une feuille Excel
EXCEL_MAX_ROWS = 1_048_576
