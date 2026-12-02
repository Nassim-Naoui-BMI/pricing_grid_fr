import pandas as pd
import pytest
from openpyxl import load_workbook

from src.pricing_grid_fr import config
from src.pricing_grid_fr.grid_builder import ConsolidatedGroup, GridBuilder
from src.pricing_grid_fr.orchestrator import GridOrchestrator
from src.pricing_grid_fr.pricing_engine import PricingEngine


def group_ids(cache, column):
    clients = cache.clients[cache.clients["id_externe"].isin(cache.zd01["id_externe"])]
    return {
        label: g["id_externe"].tolist()
        for label, g in clients.dropna(subset=[column]).groupby(column)
    }


# ------------------------------------------------------------------ moteur
def test_multi_client_equals_individual(cache):
    """Le calcul vectorisé multi-clients donne les mêmes prix que client par client."""
    engine = PricingEngine(cache)
    ids = cache.clients["id_externe"].iloc[10:15].tolist()

    multi = engine.calculate_grid(ids, consolidated=True)
    assert list(multi.columns[:2]) == ["N° client", "Nom client"]
    assert multi["N° client"].tolist() == sorted(multi["N° client"].tolist(), key=ids.index)

    for client_id in ids:
        single = engine.calculate_grid(client_id).reset_index(drop=True)
        part = (
            multi[multi["N° client"] == client_id]
            .drop(columns=["N° client", "Nom client"])
            .reset_index(drop=True)
        )
        pd.testing.assert_frame_equal(single, part)


def test_individual_columns_unchanged(cache):
    df = PricingEngine(cache).calculate_grid(int(cache.clients["id_externe"].iloc[20]))
    assert df.columns[0] == "Article"
    assert "N° client" not in df.columns
    assert (df["Prix tarif public HT"] != 0).all()


# ------------------------------------------------------------------ fichiers
@pytest.mark.parametrize(
    "level, expected_dir",
    [
        ("h1", lambda d, g: d / "Grilles Nationales"),
        ("h2", lambda d, g: d / "Grilles Régionales"),
        ("h3", lambda d, g: d / "Grilles Régionales"),
        ("dr", lambda d, g: d / f"GM{config.ANNEE} - {g.label}"),
        (
            "dc",
            lambda d, g: d / f"GM{config.ANNEE} - {g.dr}" / f"GM{config.ANNEE} - {g.label}",
        ),
    ],
)
def test_consolidated_batch_destination(cache, tmp_drive, level, expected_dir):
    column = config.GROUP_LEVELS[level]["column"]
    groups = list(group_ids(cache, column).values())[:2]

    runner = GridOrchestrator(cache)
    runner.process_consolidated_batch(level, groups, max_retries=1)

    built = runner.build_groups(level, groups)
    for g in built:
        path = expected_dir(tmp_drive["stockage"], g) / f"{g.label}_consolidée.xlsx"
        assert path.exists(), path
        # Pas de fichier dérog pour les consolidées, plus rien dans le staging
        assert not list(tmp_drive["stockage"].rglob("*dérog*"))
    assert not list(tmp_drive["staging"].glob("*.xlsx"))


def test_consolidated_workbook_content(cache, tmp_drive):
    label, ids = next(iter(group_ids(cache, "cust_sales_level_1").items()))
    group = ConsolidatedGroup(level="h1", label=label, client_ids=ids)
    df = PricingEngine(cache).calculate_grid(ids, consolidated=True)

    path = GridBuilder(cache).create_consolidated_excel(df, group, cache.dic_produits)
    wb = load_workbook(path)
    assert wb.sheetnames == ["Grille tarifaire", "Synthèse", "Agences"]

    ws = wb["Grille tarifaire"]
    assert ws["A2"].value == "Groupement :" and ws["B2"].value == label
    assert ws["B3"].value == "Hiérarchie Niv 1"
    assert ws["B4"].value == len(ids)
    assert ws["A7"].value == "N° client" and ws["B7"].value == "Nom client"
    assert ws.max_row == 7 + len(df)
    assert set(ws.cell(row=r, column=1).value for r in range(8, ws.max_row + 1)) == set(ids)

    # formats par nom de colonne
    headers = {c.value: c.column for c in ws[7]}
    assert ws.cell(row=8, column=headers["Remise totale"]).number_format == "0.00%"
    assert ws.cell(row=8, column=headers["Prix diffus"]).number_format == "#,##0.00 €"

    ws_ag = wb["Agences"]
    assert ws_ag.max_row - 7 == len(ids)


def test_individual_workbook_layout(cache, tmp_drive):
    """Non-régression de la mise en page de la grille individuelle."""
    client_id = int(cache.zd01["id_externe"].iloc[0])
    df = PricingEngine(cache).calculate_grid(client_id)
    path = GridBuilder(cache).create_excel(df, client_id, cache.dic_produits)
    ws = load_workbook(path)["Grille tarifaire"]

    assert ws["A2"].value == "N° client :" and ws["B2"].value == client_id
    assert ws["A7"].value == "Article"
    assert ws.auto_filter.ref == "B7:O7"
    assert ws["M8"].number_format == "0.00%"   # Remise totale
    assert ws["N8"].number_format == "#,##0.00 €"  # Prix diffus
    assert ws["A8"].font.name == "Century Gothic"
    assert ws.column_dimensions["D"].width == 40
    syn = load_workbook(path)["Synthèse"]
    assert syn["A8"].value == "Béton" and syn["A8"].fill.start_color.rgb.endswith("C0504D")


def test_build_groups_label_and_dedup(cache):
    runner = GridOrchestrator(cache)
    dc_groups = group_ids(cache, "dc")
    label, ids = next(iter(dc_groups.items()))
    (g,) = runner.build_groups("dc", [ids + ids[:2]])
    assert g.label == label
    assert g.client_ids == ids
    assert g.dr == cache.clients.set_index("id_externe").loc[ids[0], "dr"]


# ------------------------------------------------------------------ API
@pytest.fixture
def client(monkeypatch, flask_app):
    started = []
    monkeypatch.setattr(
        flask_app.threading,
        "Thread",
        lambda target, daemon: type("T", (), {"start": lambda self: started.append(target)})(),
    )
    with flask_app.app.test_client() as c:
        c.started = started
        yield c
    if flask_app.job_lock.locked():
        flask_app.job_lock.release()


def test_api_consolidated_ok(client):
    res = client.post(
        "/api/edit-grid",
        json={"type_grille": "consolidee", "niveau": "h1", "clients_ids": [[1000010, 1000011], [1000012]]},
    )
    assert res.status_code == 200
    assert res.json["nb_elements"] == 2


@pytest.mark.parametrize(
    "payload, fragment",
    [
        ({"type_grille": "consolidee", "niveau": "xx", "clients_ids": [[1]]}, "Niveau"),
        ({"type_grille": "consolidee", "niveau": "h1", "clients_ids": [1, 2]}, "groupes"),
        ({"type_grille": "consolidee", "niveau": "h1", "clients_ids": [[]]}, "vides"),
        ({"type_grille": "individuelle", "clients_ids": []}, "Aucun client"),
        ({"type_grille": "individuelle", "clients_ids": ["abc"]}, "Format"),
        ({"type_grille": "autre", "clients_ids": [1]}, "inconnu"),
    ],
)
def test_api_validation(client, payload, fragment):
    res = client.post("/api/edit-grid", json=payload)
    assert res.status_code == 400
    assert fragment in res.json["message"]


def test_api_single_job_at_a_time(client):
    body = {"type_grille": "individuelle", "clients_ids": [1000010]}
    assert client.post("/api/edit-grid", json=body).status_code == 200
    assert client.post("/api/edit-grid", json=body).status_code == 409


def test_api_group_levels(client):
    res = client.get("/api/group-levels")
    assert [l["key"] for l in res.json] == ["h1", "h2", "h3", "dr", "dc"]


# ------------------------------------------------------------------ corrections
def test_summary_has_single_composants_section(cache):
    df = PricingEngine(cache).calculate_grid(int(cache.zd01["id_externe"].iloc[0]))
    summary, levels = GridBuilder(cache)._build_summary(df, cache.dic_produits)
    cats = summary["Catégorie"].tolist()
    assert cats.count("Composants et Isolations") == 1
    assert cats.count("Composants") == 1 and cats.count("Isolation") == 1
    assert len(levels) == len(summary)
    # la section restante porte bien une moyenne
    assert summary.loc[summary["Catégorie"] == "Composants", "Remise Moyenne"].notna().all()


def test_articles_without_price_excluded(cache, monkeypatch):
    import copy

    patched = copy.copy(cache)
    zpr0 = cache.zpr0.copy()
    missing = zpr0["Article"].iloc[10]
    patched.zpr0 = zpr0[zpr0["Article"] != missing]  # article absent de ZPR0
    df = PricingEngine(patched).calculate_grid(int(cache.zd01["id_externe"].iloc[0]))
    assert missing not in df["Article"].tolist()
    assert df["Prix tarif public HT"].notna().all()


def test_homonym_hierarchy_label_prefixed(cache):
    import copy

    patched = copy.copy(cache)
    clients = cache.clients.copy()
    # Même nom de Niv 2 sous deux Niv 1 différents
    a = clients["cust_sales_level_1"] == "GROUPEMENT A"
    b = clients["cust_sales_level_1"] == "GROUPEMENT B"
    clients.loc[a | b, "cust_sales_level_2"] = "REGION NORD"
    patched.clients = clients

    runner = GridOrchestrator(patched)
    ids_a = clients.loc[a, "id_externe"].tolist()
    ids_b = clients.loc[b, "id_externe"].tolist()
    ga, gb = runner.build_groups("h2", [ids_a, ids_b])
    assert ga.label == "GROUPEMENT A - REGION NORD"
    assert gb.label == "GROUPEMENT B - REGION NORD"

    # nom non ambigu : libellé inchangé
    label, ids = next(iter(group_ids(cache, "cust_sales_level_2").items()))
    (g,) = GridOrchestrator(cache).build_groups("h2", [ids])
    assert g.label == label


def test_summary_family_and_subfamily_means(cache):
    df = PricingEngine(cache).calculate_grid(int(cache.zd01["id_externe"].iloc[0]))
    summary, _ = GridBuilder(cache)._build_summary(df, cache.dic_produits)
    means = dict(zip(summary["Catégorie"], summary["Remise Moyenne"]))

    beton = df[df["Hiérarchie 1"] == "Béton"]
    assert means["Béton"] == pytest.approx(beton["Remise totale"].mean())
    assert means["Tuiles Béton"] == pytest.approx(
        df.loc[df["Hiérarchie 2"] == "Tuiles Béton", "Remise totale"].mean()
    )
    assert means["Accessoires Terre Cuite"] == pytest.approx(
        df.loc[
            (df["Hiérarchie 1"] == "Terre Cuite")
            & df["Hiérarchie 2"].str.startswith("Accessoires"),
            "Remise totale",
        ].mean()
    )
    assert summary["Remise Moyenne"].notna().all()


def test_api_job_status(client):
    assert client.get("/api/job/status").json == {"running": False}
    client.post("/api/edit-grid", json={"type_grille": "individuelle", "clients_ids": [1000010]})
    assert client.get("/api/job/status").json == {"running": True}
