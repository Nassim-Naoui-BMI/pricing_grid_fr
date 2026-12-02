"""
Analyse des prix : données du tableau de bord « Consultation de prix ».

Une table de faits (une ligne par client x article du catalogue) est construite
une fois, avec la décomposition du prix par type de remise. Chaque appel du
tableau de bord filtre cette table et renvoie uniquement des agrégats (KPIs,
bridge, décomposition par granularité, statistiques de box plot, nuage de
points échantillonné, lignes de détail) : le navigateur ne reçoit jamais la
table complète.

Décomposition (en part du prix public, les remises s'appliquent en cascade) :

    remise de base      ZD01
    remise famille      (1 - ZD01) x ZD03   si la remise ZD03 vient de la famille PH6
    remise article      (1 - ZD01) x ZD03   si la remise ZD03 vient de l'article
    -> prix diffus      = prix public x (1 - ZD01) x (1 - ZD03)
    effet dérogation    (prix diffus - prix dérog) / prix public   (table 73/74)
    -> prix net         = prix dérog s'il existe, sinon prix diffus

La somme des contributions est exactement la remise totale de la ligne. Les
moyennes sont des moyennes simples par ligne (pas de pondération par volume :
les volumes de vente ne sont pas dans les données).
"""

import math
import threading
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

from src.pricing_grid_fr.pricing_engine import PricingEngine

# Dimensions de filtre et de granularité : clé -> (colonne, libellé)
DIMENSIONS: Dict[str, tuple] = {
    "h1": ("Hiérarchie 1", "Famille produit (H1)"),
    "h2": ("Hiérarchie 2", "Sous-famille (H2)"),
    "h3": ("Hiérarchie 3", "Profil (H3)"),
    "article": ("article", "Article"),
    "dr": ("dr", "Directeur Régional (DR)"),
    "dc": ("dc", "Délégué Commercial (DC)"),
    "ch1": ("cust_sales_level_1", "Hiérarchie client Niv 1"),
    "ch2": ("cust_sales_level_2", "Hiérarchie client Niv 2"),
    "ch3": ("cust_sales_level_3", "Hiérarchie client Niv 3"),
    "client": ("client", "Client"),
}

# Types de remise, dans l'ordre de la cascade
COMPONENTS = [
    ("c_zd01", "Remise de base (ZD01)"),
    ("c_zd03_ph6", "Remise famille (ZD03 PH6)"),
    ("c_zd03_art", "Remise article (ZD03 article)"),
    ("c_derog", "Effet dérogation (73/74)"),
]

SCATTER_LEVELS = {
    "client": "Client",
    "article": "Article",
}

TABLE_SORTS = {
    "remise": "remise",
    "prix_public": "Rate",
    "prix_net": "prix_final",
    "zd01": "ZD01",
    "client": "client",
    "article": "article",
}

MAX_CHART_GROUPS = 24  # groupes affichés dans les graphiques (extrêmes)
MAX_TABLE_GROUPS = 1000  # groupes dans la vue tableau
MAX_SCATTER_POINTS = 3000
MAX_SCATTER_COLORS = 3  # au-delà : "Autres" (lisibilité daltoniens)
MAX_DETAIL_ROWS = 200
MAX_EXPORT_ROWS = 200_000


def _num(value, digits: int = 6):
    """Nombre JSON-compatible (NaN -> None)."""
    if value is None:
        return None
    value = float(value)
    if math.isnan(value) or math.isinf(value):
        return None
    return round(value, digits)


def _article_label(code, libelle, coloris) -> str:
    """
    « code - libellé - coloris ». Le coloris distingue des articles au libellé
    identique (ex : une même tuile en plusieurs teintes) ; il n'est pas répété
    s'il figure déjà dans le libellé.
    """
    def clean(value):
        if value is None or (isinstance(value, float) and math.isnan(value)):
            return ""
        return str(value).strip()

    libelle, coloris = clean(libelle), clean(coloris)
    parts = [str(code), libelle]
    if coloris and coloris.lower() not in libelle.lower():
        parts.append(coloris)
    return " - ".join(p for p in parts if p)


class PriceAnalytics:
    def __init__(self, data):
        self.facts = self._build_facts(data)
        # Couleur des familles H1 du nuage de points : ordre fixe calculé sur
        # TOUTES les données (une famille garde sa couleur quel que soit le filtre)
        self.scatter_families = (
            self.facts["Hiérarchie 1"].astype(str).value_counts()
            .index[:MAX_SCATTER_COLORS].tolist()
        )

    # ================================================================ FAITS
    @staticmethod
    def _build_facts(data) -> pd.DataFrame:
        # Même périmètre que le catalogue de l'édition : clients ayant une ZD01
        clients = data.clients.drop_duplicates("id_externe")
        clients = clients[clients["id_externe"].isin(data.zd01["id_externe"])]

        df = PricingEngine(data).decompose(clients["id_externe"].tolist())

        has_art = df["ZD03_ARTICLE"].notna()
        has_ph6 = ~has_art & df["ZD03_PH6"].notna()
        has_derog = df["Dérog"].notna()
        cascade = (1 - df["ZD01"]) * df["ZD03"]

        df["c_zd01"] = df["ZD01"]
        df["c_zd03_ph6"] = np.where(has_ph6, cascade, 0.0)
        df["c_zd03_art"] = np.where(has_art, cascade, 0.0)
        df["c_derog"] = np.where(
            has_derog, (df["Prix diffus"] - df["Prix dérog"]) / df["Rate"], 0.0
        )
        df["has_zd03"] = has_art | has_ph6
        df["has_derog"] = has_derog
        df["remise_diffus"] = 1 - df["Prix diffus"] / df["Rate"]
        df["prix_net"] = np.where(has_derog, df["Prix dérog"], df["Prix diffus"])
        df["remise_nette"] = 1 - df["prix_net"] / df["Rate"]

        # Attributs client
        attrs = clients.set_index("id_externe")
        for col in ["dr", "dc", "cust_sales_level_1", "cust_sales_level_2", "cust_sales_level_3"]:
            if col in attrs:
                df[col] = df["id_externe"].map(attrs[col])
        client_labels = attrs.index.astype(str) + " - " + attrs["nom_client"].astype(str)
        df["client"] = df["id_externe"].map(pd.Series(client_labels, index=attrs.index))

        # Libellé article (calculé sur la table produit, pas ligne à ligne)
        art_cols = [c for c in ["Article", "Libellé Article", "Coloris"] if c in df]
        art = df[art_cols].drop_duplicates("Article").set_index("Article")
        art_labels = pd.Series(
            [
                _article_label(code, row.get("Libellé Article"), row.get("Coloris"))
                for code, row in art.iterrows()
            ],
            index=art.index,
        )
        df["article"] = df["Article"].map(art_labels)

        # Libellé et coloris sont dans "article" : inutile de les garder ligne à ligne
        df = df.drop(columns=[c for c in ["Libellé Article", "Coloris"] if c in df])

        # Dimensions en catégories : mémoire réduite, filtres et groupby rapides
        for col in [c for c, _ in DIMENSIONS.values()] + ["Article"]:
            df[col] = df[col].astype("category")
        df["id_externe"] = df["id_externe"].astype("int32")

        float_cols = [
            "Rate", "ZD01", "ZD03_ARTICLE", "ZD03_PH6", "ZD03", "Dérog",
            "Prix diffus", "Prix dérog",
            "c_zd01", "c_zd03_ph6", "c_zd03_art", "c_derog",
            "remise_diffus", "prix_net", "remise_nette",
        ]
        df[float_cols] = df[float_cols].astype("float32")
        return df.reset_index(drop=True)

    # ================================================================ FILTRES
    def _filter(self, filters: Dict[str, str]) -> pd.DataFrame:
        mask = np.ones(len(self.facts), dtype=bool)
        for key, value in filters.items():
            if key in DIMENSIONS and value:
                col = DIMENSIONS[key][0]
                mask &= (self.facts[col] == value).to_numpy()
        return self.facts[mask]

    @staticmethod
    def _options(df: pd.DataFrame) -> Dict[str, List[str]]:
        """Valeurs disponibles pour chaque filtre (filtres interconnectés)."""
        options = {}
        for key, (col, _) in DIMENSIONS.items():
            values = df[col].dropna().unique()
            options[key] = sorted(str(v) for v in values)
        return options

    @staticmethod
    def _with_mode(df: pd.DataFrame, include_derog: bool) -> pd.DataFrame:
        """Ajoute 'remise' / 'prix_final' selon la prise en compte des dérogations."""
        df = df.copy()
        if include_derog:
            df["remise"] = df["remise_nette"]
            df["prix_final"] = df["prix_net"]
        else:
            df["remise"] = df["remise_diffus"]
            df["prix_final"] = df["Prix diffus"]
            df["c_derog"] = 0.0
        return df

    # ================================================================ BLOCS
    @staticmethod
    def _kpis(df: pd.DataFrame) -> dict:
        q = df["remise"].quantile([0.25, 0.5, 0.75])
        return {
            "lignes": int(len(df)),
            "clients": int(df["id_externe"].nunique()),
            "articles": int(df["Article"].nunique()),
            "prix_public_moyen": _num(df["Rate"].mean(), 2),
            "prix_net_moyen": _num(df["prix_final"].mean(), 2),
            "remise_moyenne": _num(df["remise"].mean()),
            "remise_mediane": _num(q.loc[0.5]),
            "remise_p25": _num(q.loc[0.25]),
            "remise_p75": _num(q.loc[0.75]),
            "part_zd03": _num(df["has_zd03"].mean()),
            "part_derog": _num(df["has_derog"].mean()),
        }

    @staticmethod
    def _bridge(df: pd.DataFrame, include_derog: bool) -> List[dict]:
        """
        Pont prix public -> prix diffus (-> prix net). Valeurs en part moyenne du
        prix public (pct) et en euros moyens par ligne (eur).
        """
        rate = df["Rate"].astype("float64")
        steps = [{"label": "Prix public", "kind": "total", "pct": 1.0, "eur": _num(rate.mean(), 4)}]

        def step(col, label):
            c = df[col].astype("float64")
            steps.append(
                {
                    "label": label,
                    "key": col,
                    "kind": "delta",
                    "pct": _num(-c.mean()),
                    "eur": _num(-(rate * c).mean(), 4),
                }
            )

        for col, label in COMPONENTS[:3]:
            step(col, label)
        steps.append(
            {
                "label": "Prix diffus",
                "kind": "total",
                "pct": _num(1 - df["remise_diffus"].mean()),
                "eur": _num(df["Prix diffus"].mean(), 4),
            }
        )
        if include_derog:
            step("c_derog", COMPONENTS[3][1])
            steps.append(
                {
                    "label": "Prix net",
                    "kind": "total",
                    "pct": _num(1 - df["remise"].mean()),
                    "eur": _num(df["prix_final"].mean(), 4),
                }
            )
        return steps

    @staticmethod
    def _breakdown(df: pd.DataFrame, granularity: str) -> dict:
        """Décomposition moyenne + statistiques de distribution par groupe."""
        col, label = DIMENSIONS[granularity]
        g = df.groupby(col, observed=True)

        stats = g.agg(
            n=("remise", "size"),
            clients=("id_externe", "nunique"),
            articles=("Article", "nunique"),
            prix_public=("Rate", "mean"),
            prix_final=("prix_final", "mean"),
            remise=("remise", "mean"),
            c_zd01=("c_zd01", "mean"),
            c_zd03_ph6=("c_zd03_ph6", "mean"),
            c_zd03_art=("c_zd03_art", "mean"),
            c_derog=("c_derog", "mean"),
        )
        q = g["remise"].quantile([0, 0.25, 0.5, 0.75, 1]).unstack()
        q.columns = ["min", "q1", "median", "q3", "max"]
        stats = stats.join(q)

        # Moustaches (convention Tukey) : point extrême dans 1,5 x IQR
        iqr = stats["q3"] - stats["q1"]
        bounds = pd.DataFrame(
            {"lo": stats["q1"] - 1.5 * iqr, "hi": stats["q3"] + 1.5 * iqr}
        )
        tmp = df[[col, "remise"]].join(bounds, on=col)
        inside = tmp[(tmp["remise"] >= tmp["lo"]) & (tmp["remise"] <= tmp["hi"])]
        fences = inside.groupby(col, observed=True)["remise"].agg(["min", "max"])
        stats["lowerfence"] = fences["min"]
        stats["upperfence"] = fences["max"]
        stats["outliers"] = (
            ((tmp["remise"] < tmp["lo"]) | (tmp["remise"] > tmp["hi"]))
            .groupby(tmp[col], observed=True)
            .sum()
        )

        stats = stats.sort_values("remise", ascending=False)
        total = len(stats)

        def rows(frame):
            out = []
            for name, r in frame.iterrows():
                out.append(
                    {
                        "label": str(name),
                        "n": int(r["n"]),
                        "clients": int(r["clients"]),
                        "articles": int(r["articles"]),
                        "prix_public": _num(r["prix_public"], 4),
                        "prix_final": _num(r["prix_final"], 4),
                        "remise": _num(r["remise"]),
                        **{c: _num(r[c]) for c, _ in COMPONENTS},
                        "box": {
                            k: _num(r[k])
                            for k in ["min", "q1", "median", "q3", "max", "lowerfence", "upperfence"]
                        },
                        "outliers": int(r["outliers"]),
                    }
                )
            return out

        # Graphiques : tous les groupes s'ils sont peu nombreux, sinon les plus
        # et les moins remisés (les extrêmes sont ce qui explique la dispersion)
        if total > MAX_CHART_GROUPS:
            half = MAX_CHART_GROUPS // 2
            chart = pd.concat([stats.head(half), stats.tail(half)])
        else:
            chart = stats

        return {
            "dimension": granularity,
            "label": label,
            "total_groups": total,
            "truncated": total > MAX_CHART_GROUPS,
            "chart": rows(chart),
            "table": rows(stats.head(MAX_TABLE_GROUPS)),
        }

    def _scatter(self, df: pd.DataFrame, level: str) -> dict:
        if level == "article":
            g = df.groupby("Article", observed=True)
            pts = g.agg(
                label=("article", "first"),
                x=("Rate", "mean"),
                y=("remise", "mean"),
                n=("remise", "size"),
                famille=("Hiérarchie 1", "first"),
            )
            # Couleur par famille H1 : 3 au plus (ordre global fixe), le reste en "Autres"
            familles = pts["famille"].astype(str)
            pts["serie"] = np.where(familles.isin(self.scatter_families), familles, "Autres")
            present = set(pts["serie"])
            series = [f for f in [*self.scatter_families, "Autres"] if f in present]
            x_label, y_label = "Prix public moyen (€)", "Remise totale moyenne"
        else:
            g = df.groupby("id_externe")
            pts = g.agg(
                label=("client", "first"),
                x=("ZD01", "mean"),
                y=("remise", "mean"),
                n=("remise", "size"),
            )
            pts["serie"] = "Clients"
            x_label, y_label = "Remise de base ZD01", "Remise totale moyenne"
            series = ["Clients"]

        total = len(pts)
        if total > MAX_SCATTER_POINTS:
            pts = pts.sample(MAX_SCATTER_POINTS, random_state=0)

        return {
            "level": level,
            "x_label": x_label,
            "y_label": y_label,
            "total_points": total,
            "sampled": total > MAX_SCATTER_POINTS,
            "series": series,
            "points": [
                {
                    "label": str(r.label),
                    "x": _num(r.x, 4),
                    "y": _num(r.y),
                    "n": int(r.n),
                    "serie": str(r.serie),
                }
                for r in pts.itertuples()
            ],
        }

    @staticmethod
    def _detail_frame(df: pd.DataFrame) -> pd.DataFrame:
        return pd.DataFrame(
            {
                "Client": df["client"].astype(str),
                "Article": df["article"].astype(str),
                "Profil (H3)": df["Hiérarchie 3"].astype(str),
                "Prix public": df["Rate"],
                "ZD01": df["ZD01"],
                "ZD03 famille": df["ZD03_PH6"].where(df["c_zd03_ph6"] > 0),
                "ZD03 article": df["ZD03_ARTICLE"],
                "Dérog": df["Dérog"],
                "Prix diffus": df["Prix diffus"],
                "Prix net": df["prix_final"],
                "Remise totale": df["remise"],
            }
        )

    def _detail(self, df: pd.DataFrame, sort: str, descending: bool) -> dict:
        key = TABLE_SORTS.get(sort, "remise")
        top = df.sort_values(key, ascending=not descending, kind="stable").head(MAX_DETAIL_ROWS)
        frame = self._detail_frame(top)
        return {
            "columns": list(frame.columns),
            "rows": [
                [v if isinstance(v, str) else _num(v) for v in row]
                for row in frame.itertuples(index=False, name=None)
            ],
            "total": int(len(df)),
            "sort": sort if sort in TABLE_SORTS else "remise",
            "descending": descending,
        }

    # ================================================================ API
    def dashboard(
        self,
        filters: Dict[str, str],
        granularity: str = "h1",
        scatter_level: str = "client",
        include_derog: bool = True,
        table_sort: str = "remise",
        table_desc: bool = True,
    ) -> dict:
        if granularity not in DIMENSIONS:
            raise ValueError(f"Granularité inconnue : {granularity!r}")
        if scatter_level not in SCATTER_LEVELS:
            raise ValueError(f"Niveau de nuage de points inconnu : {scatter_level!r}")

        filtered = self._filter(filters)
        result = {
            "filters": {k: v for k, v in filters.items() if k in DIMENSIONS and v},
            "options": self._options(filtered),
            "include_derog": include_derog,
            "empty": filtered.empty,
        }
        if filtered.empty:
            return result

        df = self._with_mode(filtered, include_derog)
        result.update(
            kpis=self._kpis(df),
            bridge=self._bridge(df, include_derog),
            breakdown=self._breakdown(df, granularity),
            scatter=self._scatter(df, scatter_level),
            detail=self._detail(df, table_sort, table_desc),
        )
        return result

    def export_csv(self, filters: Dict[str, str], include_derog: bool = True) -> str:
        """Lignes détaillées au format CSV (séparateur ';', décimales ',' : Excel FR)."""
        df = self._with_mode(self._filter(filters), include_derog).head(MAX_EXPORT_ROWS)
        return self._detail_frame(df).to_csv(
            index=False, sep=";", decimal=",", float_format="%.4f"
        )

    def meta(self) -> dict:
        return {
            "scatter_families": self.scatter_families,
            "dimensions": [{"key": k, "label": lbl} for k, (_, lbl) in DIMENSIONS.items()],
            "components": [{"key": k, "label": lbl} for k, lbl in COMPONENTS],
            "scatter_levels": [{"key": k, "label": lbl} for k, lbl in SCATTER_LEVELS.items()],
            "table_sorts": list(TABLE_SORTS),
        }


# ---------------------------------------------------------------- singleton
_instance: Optional[PriceAnalytics] = None
_lock = threading.Lock()


def get_analytics(data) -> PriceAnalytics:
    """Table de faits construite au premier appel puis gardée en mémoire."""
    global _instance
    if _instance is None:
        with _lock:
            if _instance is None:
                _instance = PriceAnalytics(data)
    return _instance


def reset_analytics():
    """À appeler quand les données sources sont rechargées."""
    global _instance
    with _lock:
        _instance = None
