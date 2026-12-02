from typing import Iterable, Union

import pandas as pd
import numpy as np
from src.pricing_grid_fr import config

COLS_COMMUNES = [
    "Article",
    "Legacy code",
    "Code EAN",
    "Libellé Article",
    "Coloris",
    "Hiérarchie 1",
    "Hiérarchie 2",
    "Hiérarchie 3",
    "Conditionnement",
    "Poids unitaire",
    "Unité de facturation",
    "Prix tarif public HT",
]
COLS_STD = COLS_COMMUNES + ["Remise totale", "Prix diffus", "Eco-contrib"]
COLS_DEROG = COLS_COMMUNES + ["Prix Dérog - 4001473", "Eco-contrib"]

# Colonnes ajoutées en tête des grilles consolidées (une ligne par agence x article)
COLS_CLIENT = ["N° client", "Nom client"]


class PricingEngine:
    def __init__(self, data_loader):
        self.db = data_loader
        self.master_products = self._build_master_products()
        self._noms_clients = (
            self.db.clients.drop_duplicates("id_externe")
            .set_index("id_externe")["nom_client"]
        )

    def _build_master_products(self) -> pd.DataFrame:
        """Construit le socle commun (Produits + ZPR0 + ZECO) au démarrage."""
        df = self.db.produits.copy()

        # Jointures de base
        df = pd.merge(df, self.db.zpr0, how="left", on="Article")
        df = pd.merge(df, self.db.zeco, how="left", on="Article")

        # Ajustement des unités de facturation (Tuiles et Génoises)
        mask_tuiles = df["ph_level_5"].isin(config.CATEGORIES_TUILES)
        mask_genoise = df["Article"].isin(config.ARTICLES_GENOISES)

        df.loc[mask_tuiles | mask_genoise, "ZECO"] *= 1000
        df["Unité de facturation"] = np.where(mask_tuiles | mask_genoise, 1000, 1)

        # Cas spécifique du produit au carton
        df.loc[df["Article"] == config.ARTICLE_CARTON, "Unité de facturation"] = 100

        return df

    def _merge_zd03(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        Ajoute les remises ZD03 (article et famille PH6) et la remise ZD03
        retenue : la remise Article prime sur la remise Famille (PH6).
        Étape partagée par les grilles et l'analyse des prix (une seule règle).
        """
        df = pd.merge(df, self.db.zd03_art, how="left", on=["id_externe", "Article"])
        df = pd.merge(df, self.db.zd03_ph6, how="left", on=["id_externe", "PH6_CODE"])
        df["ZD03"] = np.where(
            df["ZD03_ARTICLE"].notna(), df["ZD03_ARTICLE"], df["ZD03_PH6"]
        )
        return df

    def decompose(self, client_ids: Iterable[int]) -> pd.DataFrame:
        """
        Décomposition du prix par type de remise, une ligne par client x article,
        pour l'analyse des prix (consultation). Mêmes règles que calculate_grid :

          prix diffus = prix public x (1 - ZD01) x (1 - ZD03)
          prix dérog  = prix public x (1 - ZD01) x (1 - Dérog)   (table 73/74)

        Colonnes brutes : taux ZD01, ZD03_ARTICLE, ZD03_PH6, ZD03 (retenu), Dérog.
        Les valeurs ne sont pas arrondies (l'arrondi au centime est fait dans
        les grilles éditées).
        """
        clients = pd.DataFrame({"id_externe": list(dict.fromkeys(client_ids))})
        df = clients.merge(self.master_products, how="cross")
        df = pd.merge(df, self.db.zd01, how="left", on="id_externe")
        df = self._merge_zd03(df)
        df = pd.merge(df, self.db.zd03_derog, how="left", on=["id_externe", "Article"])

        df = df[df["Rate"].notna() & (df["Rate"] != 0)]
        df[["ZD01", "ZD03"]] = df[["ZD01", "ZD03"]].fillna(0)
        df["Prix diffus"] = df["Rate"] * (1 - df["ZD01"]) * (1 - df["ZD03"])
        df["Prix dérog"] = np.where(
            df["Dérog"].notna(), df["Rate"] * (1 - df["ZD01"]) * (1 - df["Dérog"]), np.nan
        )
        cols = [
            "id_externe", "Article", "Libellé Article", "Coloris",
            "Hiérarchie 1", "Hiérarchie 2", "Hiérarchie 3",
            "Rate", "ZD01", "ZD03_ARTICLE", "ZD03_PH6", "ZD03", "Dérog",
            "Prix diffus", "Prix dérog",
        ]
        return df.loc[:, [c for c in cols if c in df.columns]].reset_index(drop=True)

    def calculate_grid(
        self,
        client_ids: Union[int, Iterable[int]],
        is_derog: bool = False,
        consolidated: bool = False,
    ) -> pd.DataFrame:
        """
        Génère la grille tarifaire pour un ou plusieurs clients.

        - client_ids : un id client (grille individuelle) ou une liste d'ids.
          Le calcul multi-clients est vectorisé (produit cartésien clients x articles
          puis mêmes jointures que pour un client seul), sans boucle Python.
        - consolidated : ajoute en tête les colonnes "N° client" / "Nom client"
          (une ligne par agence x article), triées par client puis par article.
        """
        if isinstance(client_ids, (int, np.integer)):
            client_ids = [int(client_ids)]
        clients = pd.DataFrame({"id_externe": list(dict.fromkeys(client_ids))})

        # Clients en tête -> lignes regroupées par client, ordre des articles conservé
        df = clients.merge(self.master_products, how="cross")

        # 1. Remise de base (ZD01)
        df = pd.merge(df, self.db.zd01, how="left", on="id_externe")

        if is_derog:
            # --- LOGIQUE DÉROG ---
            df = pd.merge(
                df, self.db.zd03_derog, how="left", on=["id_externe", "Article"]
            )

            df = df[df["Dérog"].notna()].copy()
            df["ZD01"] = df["ZD01"].fillna(0)

            # Calcul du prix dérog
            df["Prix Dérog - 4001473"] = round(
                df["Rate"] * (1 - df["ZD01"]) * (1 - df["Dérog"]), 2
            )
            cols = COLS_DEROG

        else:
            # --- LOGIQUE STANDARD (DIFFUS) ---
            df = self._merge_zd03(df)

            # Remplacement des valeurs manquantes par 0
            df[["ZD01", "ZD03", "ZECO"]] = df[["ZD01", "ZD03", "ZECO"]].fillna(0)

            # Calculs du prix diffus et de la remise totale
            df["Prix diffus"] = round(
                df["Rate"] * (1 - df["ZD01"]) * (1 - df["ZD03"]), 2
            )
            df["Remise totale"] = round(
                (df["Rate"] - df["Prix diffus"]) / df["Rate"], 2
            )
            cols = COLS_STD

        # Mise en forme finale
        df = df.rename(columns={"Rate": "Prix tarif public HT", "ZECO": "Eco-contrib"})

        if consolidated:
            df["N° client"] = df["id_externe"]
            df["Nom client"] = df["id_externe"].map(self._noms_clients)
            cols = COLS_CLIENT + cols

        df = df.loc[:, [c for c in cols if c in df.columns]]

        # Exclure les articles sans prix (prix à 0 ou absent de ZPR0)
        prix = df["Prix tarif public HT"]
        df = df[prix.notna() & (prix != 0)].copy()

        return df
