"""
Écriture + mise en forme des onglets Excel, en flux (openpyxl write-only).

Optimisations par rapport à la version "écrire puis rouvrir pour formater" :
- un seul passage : chaque cellule est écrite et stylée en même temps, puis le
  classeur est sauvegardé une seule fois (plus de load_workbook / second save) ;
- mode write-only : les lignes partent sur disque au fil de l'eau, la mémoire
  reste constante même pour une grille consolidée de plusieurs centaines de
  milliers de lignes ;
- styles nommés (NamedStyle) : une seule affectation par cellule au lieu de
  font + border + alignment + number_format ;
- formats appliqués selon le NOM des colonnes et non leur position : la même
  logique sert aux grilles standard, dérog et consolidées (colonnes en plus).
"""

import math
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import pandas as pd
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Alignment, Border, Font, NamedStyle, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.workbook import Workbook
from openpyxl.worksheet._write_only import WriteOnlyWorksheet

# Colonnes au format monétaire / pourcentage / centrées
MONEY_COLUMNS = {
    "Prix tarif public HT",
    "Prix diffus",
    "Prix Dérog - 4001473",
    "Eco-contrib",
}
PERCENT_COLUMNS = {"Remise totale"}
CENTER_COLUMNS = {"Conditionnement", "Poids unitaire", "Unité de facturation"}

# Largeurs fixes par nom de colonne (reprend les largeurs historiques A..O)
COLUMN_WIDTHS = {
    "N° client": 12,
    "Nom client": 30,
    "Article": 14,
    "Legacy code": 12,
    "Libellé Article": 40,
    "Coloris": 22,
    "Hiérarchie 1": 22,
    "Hiérarchie 2": 33,
    "Hiérarchie 3": 33,
    "Conditionnement": 9,
    "Poids unitaire": 9,
    "Unité de facturation": 10,
    "Remise totale": 9,
    "Prix Dérog - 4001473": 9,
    "Prix diffus": 12,
    "Eco-contrib": 9,
}
# Grille dérog : largeurs historiques (M = Prix dérog : 9, N = Eco-contrib : 12)
DEROG_COLUMN_WIDTHS = {**COLUMN_WIDTHS, "Eco-contrib": 12}

HeaderRows = Sequence[Tuple[str, object]]


def _clean(value):
    """NaN/NaT -> cellule vide (openpyxl écrirait 'nan' sinon)."""
    if value is None:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    if value is pd.NaT:
        return None
    return value


class ExcelFormatter:
    def __init__(self):
        self.font_base = Font(name="Century Gothic", size=9)
        self.font_bold = Font(name="Century Gothic", size=9, bold=True)
        self.font_white_bold = Font(
            name="Century Gothic", size=9, bold=True, color="FFFFFF"
        )

        # Couleurs issues du VBA
        self.fill_header = PatternFill(start_color="C0504D", fill_type="solid")  # Rouge
        self.fill_dark_header = PatternFill(
            start_color="BFBFBF", fill_type="solid"
        )  # Gris
        self.fill_gray = PatternFill(start_color="F2F2F2", fill_type="solid")
        self.fill_sub_header = PatternFill(start_color="DA8C9E", fill_type="solid")

        self.border_thin = Border(
            left=Side(style="thin"),
            right=Side(style="thin"),
            top=Side(style="thin"),
            bottom=Side(style="thin"),
        )

        left = Alignment(horizontal="left", vertical="center")
        center = Alignment(horizontal="center", vertical="center")

        def ns(name, **kwargs):
            return NamedStyle(name=f"pg_{name}", **kwargs)

        self.styles = {
            # Bloc d'informations (lignes 2-5)
            "info_label": ns(
                "info_label",
                font=self.font_bold,
                fill=self.fill_gray,
                alignment=Alignment(horizontal="left"),
            ),
            "info_value": ns(
                "info_value",
                font=self.font_base,
                fill=self.fill_gray,
                alignment=Alignment(horizontal="left"),
            ),
            # Ligne d'en-tête des tableaux
            "table_head": ns(
                "table_head",
                font=self.font_white_bold,
                fill=self.fill_header,
                border=self.border_thin,
                alignment=Alignment(
                    wrap_text=True, horizontal="center", vertical="center"
                ),
            ),
            # Corps de la grille
            "body_left": ns(
                "body_left", font=self.font_base, border=self.border_thin, alignment=left
            ),
            "body_center": ns(
                "body_center",
                font=self.font_base,
                border=self.border_thin,
                alignment=center,
            ),
            "body_money": ns(
                "body_money",
                font=self.font_base,
                border=self.border_thin,
                alignment=center,
                number_format="#,##0.00 €",
            ),
            "body_pct": ns(
                "body_pct",
                font=self.font_base,
                border=self.border_thin,
                alignment=center,
                number_format="0.00%",
            ),
            # Synthèse
            "syn_head": ns(
                "syn_head",
                font=self.font_bold,
                fill=self.fill_dark_header,
                border=self.border_thin,
            ),
            "syn_l1": ns(
                "syn_l1",
                font=self.font_white_bold,
                fill=self.fill_header,
                border=self.border_thin,
            ),
            "syn_l1_pct": ns(
                "syn_l1_pct",
                font=self.font_white_bold,
                fill=self.fill_header,
                border=self.border_thin,
                alignment=center,
                number_format="0.00%",
            ),
            "syn_l2_label": ns(
                "syn_l2_label",
                font=self.font_bold,
                fill=self.fill_sub_header,
                border=self.border_thin,
            ),
            "syn_l2_pct": ns(
                "syn_l2_pct",
                font=self.font_base,
                fill=self.fill_sub_header,
                border=self.border_thin,
                alignment=center,
                number_format="0.00%",
            ),
            "syn_label": ns("syn_label", font=self.font_base, border=self.border_thin),
            "syn_pct": ns(
                "syn_pct",
                font=self.font_base,
                border=self.border_thin,
                alignment=center,
                number_format="0.00%",
            ),
        }

    # ------------------------------------------------------------------ utils
    def register_styles(self, wb: Workbook):
        """Déclare les styles nommés dans le classeur (une fois par classeur)."""
        for style in self.styles.values():
            if style.name not in wb.named_styles:
                wb.add_named_style(style)

    def _body_style(self, column_name: str) -> str:
        if column_name in PERCENT_COLUMNS:
            return "pg_body_pct"
        if column_name in MONEY_COLUMNS:
            return "pg_body_money"
        if column_name in CENTER_COLUMNS:
            return "pg_body_center"
        return "pg_body_left"

    @staticmethod
    def _cell(ws: WriteOnlyWorksheet, value, style: str) -> WriteOnlyCell:
        cell = WriteOnlyCell(ws, value=_clean(value))
        cell.style = style
        return cell

    @staticmethod
    def _autofit_widths(rows: Iterable[Sequence]) -> Dict[int, float]:
        """
        Largeur de colonne d'après le contenu (ligne la plus longue + 2).
        En write-only les largeurs doivent être connues AVANT d'écrire les lignes,
        on les calcule donc sur les valeurs à écrire.
        """
        widths: Dict[int, int] = {}
        for row in rows:
            for c, value in enumerate(row, 1):
                value = _clean(value)
                if value is None or value == "":
                    continue
                longest = max(len(line) for line in str(value).split("\n"))
                if longest > widths.get(c, 0):
                    widths[c] = longest
        return {c: w + 2 for c, w in widths.items()}

    @staticmethod
    def _set_widths(ws: WriteOnlyWorksheet, widths: Dict[int, float]):
        for c, width in widths.items():
            ws.column_dimensions[get_column_letter(c)].width = width

    # ------------------------------------------------------------------ blocs
    def _append_info_block(
        self, ws: WriteOnlyWorksheet, header: HeaderRows, last_col: int
    ):
        """
        Lignes 1 à 6 : ligne vide, bloc gris d'informations (client ou
        groupement) sur `last_col` colonnes, puis ligne vide avant le tableau.
        """
        ws.append([])
        for label, value in header:
            row = [self._cell(ws, label, "pg_info_label"), self._cell(ws, value, "pg_info_value")]
            row += [self._cell(ws, None, "pg_info_value") for _ in range(max(last_col, 2) - 2)]
            ws.append(row)
        ws.append([])

    def write_grid(
        self, ws: WriteOnlyWorksheet, df: pd.DataFrame, header: HeaderRows
    ):
        """Grille tarifaire : bloc d'infos + en-tête (ligne 7) + lignes stylées."""
        ws.sheet_view.showGridLines = False
        columns = list(df.columns)
        header_row = len(header) + 3

        widths = (
            DEROG_COLUMN_WIDTHS if "Prix Dérog - 4001473" in columns else COLUMN_WIDTHS
        )
        self._set_widths(
            ws, {c: widths[name] for c, name in enumerate(columns, 1) if name in widths}
        )
        last_letter = get_column_letter(len(columns))
        ws.auto_filter.ref = f"B{header_row}:{last_letter}{header_row}"

        self._append_info_block(ws, header, last_col=len(columns))
        ws.append([self._cell(ws, name, "pg_table_head") for name in columns])

        col_styles = [self._body_style(name) for name in columns]
        cell = self._cell
        for values in df.itertuples(index=False, name=None):
            ws.append([cell(ws, v, s) for v, s in zip(values, col_styles)])

    def write_summary(
        self,
        ws: WriteOnlyWorksheet,
        df_summary: pd.DataFrame,
        header: HeaderRows,
        levels: Optional[List[int]] = None,
    ):
        """
        Onglet Synthèse. `levels` donne le niveau (1, 2, 3) de chaque ligne pour
        la coloration : calculé par le builder, il ne dépend plus de numéros de
        lignes figés.
        """
        ws.sheet_view.showGridLines = False
        levels = levels or [3] * len(df_summary)
        header_row = len(header) + 3
        rows = list(df_summary.itertuples(index=False, name=None))

        self._set_widths(
            ws, self._autofit_widths([*header, tuple(df_summary.columns), *rows])
        )
        ws.auto_filter.ref = f"A{header_row}:B{header_row}"

        self._append_info_block(ws, header, last_col=2)
        ws.append([self._cell(ws, name, "pg_syn_head") for name in df_summary.columns])

        level_styles = {
            1: ("pg_syn_l1", "pg_syn_l1_pct"),
            2: ("pg_syn_l2_label", "pg_syn_l2_pct"),
        }
        for (label, mean, *_), level in zip(rows, levels):
            s_label, s_pct = level_styles.get(level, ("pg_syn_label", "pg_syn_pct"))
            ws.append([self._cell(ws, label, s_label), self._cell(ws, mean, s_pct)])

    def write_table(
        self, ws: WriteOnlyWorksheet, df: pd.DataFrame, header: HeaderRows
    ):
        """Tableau simple (ex : liste des agences d'une grille consolidée)."""
        ws.sheet_view.showGridLines = False
        header_row = len(header) + 3
        rows = list(df.itertuples(index=False, name=None))

        self._set_widths(ws, self._autofit_widths([tuple(df.columns), *rows]))
        if len(df.columns):
            last_letter = get_column_letter(len(df.columns))
            ws.auto_filter.ref = f"A{header_row}:{last_letter}{header_row}"

        self._append_info_block(ws, header, last_col=len(df.columns))
        ws.append([self._cell(ws, name, "pg_table_head") for name in df.columns])
        for values in rows:
            ws.append([self._cell(ws, v, "pg_body_left") for v in values])
