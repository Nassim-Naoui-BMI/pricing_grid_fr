"""
Données synthétiques pour développer sans accès aux exports SAP / BDD.

MockDataLoader expose les mêmes méthodes `_load_*` que DataLoader et renvoie des
DataFrames au même format (mêmes colonnes, mêmes types) que les vrais chargements.
Les noms sont fictifs. Les données sont déterministes (seed fixe).
"""

import numpy as np
import pandas as pd
from src.pricing_grid_fr import config
from src.pricing_grid_fr.data_loader import DataLoader

SEED = 42

N_CLIENTS = 400
N_ARTICLES_PAR_PROFIL = 6

DRS = {
    "DR Nord": ["DC Lille", "DC Rouen", "DC Amiens"],
    "DR Est": ["DC Nancy", "DC Dijon", "DC Reims"],
    "DR Ouest": ["DC Nantes", "DC Rennes", "DC Tours"],
    "DR Sud": ["DC Toulouse", "DC Lyon", "DC Marseille"],
}
DEPS = [f"{d:02d}" for d in range(1, 96)]

# Hiérarchie client fictive : Niv 1 -> Niv 2 -> Niv 3
HIERARCHIE_CLIENTS = {
    f"GROUPEMENT {g}": {
        f"GROUPEMENT {g} - REGION {r}": [
            f"GROUPEMENT {g} - REGION {r} - SECTEUR {s}" for s in range(1, 3)
        ]
        for r in range(1, 4)
    }
    for g in "ABCDEF"
}

PRODUITS = {
    # Hiérarchie 1 : {Hiérarchie 2 : [Hiérarchie 3]}
    "Béton": {
        "Tuiles Béton": ["Profil B1", "Profil B2", "Profil B3"],
        "Accessoires Béton": ["Faîtières B", "Rives B"],
    },
    "Terre Cuite": {
        "Tuiles Terre Cuite": ["Profil T1", "Profil T2", "Profil T3"],
        "Accessoires Terre Cuite": ["Faîtières T", "Rives T"],
    },
    "Composants toits en pente": {
        "Ecrans": ["Ecran HPV", "Ecran pare-pluie"],
        "Fixations": ["Crochets", "Vis"],
        "Isolation": ["Panneaux", "Rouleaux"],
    },
}


class MockDataLoader(DataLoader):
    def __init__(self):
        super().__init__()
        self.rng = np.random.default_rng(SEED)
        self._produits_cache = None
        self._clients_cache = None

    # ------------------------------------------------------------------ BDD
    def _load_clients(self) -> pd.DataFrame:
        if self._clients_cache is not None:
            return self._clients_cache.copy()

        rng = np.random.default_rng(SEED)
        rows = []
        h1_keys = list(HIERARCHIE_CLIENTS)
        dr_keys = list(DRS)
        for i in range(N_CLIENTS):
            id_externe = 1_000_000 + i
            dr = dr_keys[i % len(dr_keys)]
            dc = DRS[dr][rng.integers(len(DRS[dr]))]

            # ~10% des clients n'appartiennent à aucun groupement
            if rng.random() < 0.10:
                h1 = h2 = h3 = None
            else:
                h1 = h1_keys[rng.integers(len(h1_keys))]
                h2_keys = list(HIERARCHIE_CLIENTS[h1])
                h2 = h2_keys[rng.integers(len(h2_keys))]
                h3_list = HIERARCHIE_CLIENTS[h1][h2]
                h3 = h3_list[rng.integers(len(h3_list))]

            rows.append(
                {
                    "id_externe": id_externe,
                    "marque": config.MARQUE_CIBLE,
                    "id_externe_marque": f"{config.MARQUE_CIBLE}{id_externe}",
                    "nom_client": f"Agence fictive {i:03d}",
                    "code_dep": DEPS[rng.integers(len(DEPS))],
                    "dc": dc,
                    "dr": dr,
                    "cust_sales_level_1": h1,
                    "cust_sales_level_2": h2,
                    "cust_sales_level_3": h3,
                }
            )
        df = pd.DataFrame(rows)
        df["id_externe"] = df["id_externe"].astype(int)
        self._clients_cache = df
        return df.copy()

    def _load_produits(self) -> pd.DataFrame:
        if self._produits_cache is not None:
            return self._produits_cache.copy()

        rng = np.random.default_rng(SEED + 1)
        rows = []
        n = 0
        for h1, h2_dict in PRODUITS.items():
            for h2, h3_list in h2_dict.items():
                for h3 in h3_list:
                    for k in range(N_ARTICLES_PAR_PROFIL):
                        n += 1
                        article = str(10_000_000 + n)
                        is_tuile = h2.startswith("Tuiles")
                        rows.append(
                            {
                                "Article": article,
                                "Legacy code": f"L{n:05d}",
                                "Code EAN": str(3_000_000_000_000 + n),
                                "Libellé Article": f"{h3} - Article {k + 1}",
                                "Coloris": ["Rouge", "Ardoise", "Brun", "Sable"][
                                    k % 4
                                ],
                                "Hiérarchie 1": h1,
                                "Hiérarchie 2": h2,
                                "Hiérarchie 3": h3,
                                "Conditionnement": int(rng.integers(1, 200)),
                                "Poids unitaire": round(float(rng.uniform(0.1, 5)), 2),
                                "ph_level_5": (
                                    "Concrete Main Tiles"
                                    if h1 == "Béton" and is_tuile
                                    else (
                                        "Clay Main Tiles"
                                        if h1 == "Terre Cuite" and is_tuile
                                        else "Other"
                                    )
                                ),
                                # 1 code PH6 par profil (Hiérarchie 3)
                                "PH6_CODE": f"PH6{h3.replace(' ', '')}",
                            }
                        )
        df = pd.DataFrame(rows)
        self._produits_cache = df
        return df.copy()

    # ------------------------------------------------------------------ SAP
    def _load_zpr0(self) -> pd.DataFrame:
        produits = self._load_produits()
        rng = np.random.default_rng(SEED + 2)
        rates = rng.uniform(1, 150, len(produits)).round(2)
        rates[:3] = 0  # quelques articles sans prix (exclus de la grille)
        return pd.DataFrame(
            {
                "Article": produits["Article"],
                "Rate": rates,
                "Unit of Measure": "PC",
            }
        )

    def _load_zd01(self) -> pd.DataFrame:
        clients = self._load_clients()
        rng = np.random.default_rng(SEED + 3)
        # Remise de base : commune au groupement Niv 1, avec quelques agences
        # qui ont une remise spécifique (pour avoir des écarts dans un groupe)
        base_par_groupe = {
            g: round(float(rng.uniform(0.20, 0.45)), 3) for g in HIERARCHIE_CLIENTS
        }
        zd01 = []
        for _, c in clients.iterrows():
            base = base_par_groupe.get(c["cust_sales_level_1"], 0.25)
            if rng.random() < 0.30:
                base = round(base + float(rng.uniform(-0.08, 0.08)), 3)
            zd01.append(base)
        df = pd.DataFrame({"id_externe": clients["id_externe"], "ZD01": zd01})
        # quelques clients sans ZD01 (exclus du catalogue)
        return df.iloc[5:].reset_index(drop=True)

    def _load_zd03_art(self) -> pd.DataFrame:
        clients = self._load_clients()
        produits = self._load_produits()
        rng = np.random.default_rng(SEED + 4)
        ids = rng.choice(clients["id_externe"], 160, replace=False)
        rows = [
            {
                "id_externe": int(i),
                "Article": art,
                "ZD03_ARTICLE": round(float(rng.uniform(0.03, 0.15)), 3),
            }
            for i in ids
            for art in rng.choice(produits["Article"], 10, replace=False)
        ]
        return pd.DataFrame(rows)

    def _load_zd03_ph6(self) -> pd.DataFrame:
        clients = self._load_clients()
        produits = self._load_produits()
        rng = np.random.default_rng(SEED + 5)
        ph6 = produits["PH6_CODE"].unique()
        ids = rng.choice(clients["id_externe"], 240, replace=False)
        rows = [
            {
                "id_externe": int(i),
                "PH6_CODE": code,
                "ZD03_PH6": round(float(rng.uniform(0.02, 0.12)), 3),
            }
            for i in ids
            for code in rng.choice(ph6, 6, replace=False)
        ]
        return pd.DataFrame(rows)

    def _load_zd03_derog(self) -> pd.DataFrame:
        clients = self._load_clients()
        produits = self._load_produits()
        rng = np.random.default_rng(SEED + 6)
        ids = rng.choice(clients["id_externe"], 80, replace=False)
        rows = [
            {
                "id_externe": int(i),
                "Article": art,
                "Dérog": round(float(rng.uniform(0.10, 0.30)), 3),
            }
            for i in ids
            for art in rng.choice(produits["Article"], 8, replace=False)
        ]
        return pd.DataFrame(rows)

    def _load_zeco(self) -> pd.DataFrame:
        produits = self._load_produits()
        rng = np.random.default_rng(SEED + 7)
        return pd.DataFrame(
            {
                "Article": produits["Article"],
                "ZECO": rng.uniform(0, 0.5, len(produits)).round(4),
                "Unit of Measure": "PC",
            }
        )
