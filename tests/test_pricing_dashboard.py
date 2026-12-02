import numpy as np
import pytest

from src.pricing_grid_fr.analytics import MAX_CHART_GROUPS, PriceAnalytics
from src.pricing_grid_fr.pricing_engine import PricingEngine


@pytest.fixture(scope="module")
def analytics(cache):
    return PriceAnalytics(cache)


def test_decomposition_sums_to_total_discount(analytics):
    f = analytics.facts
    total = f["c_zd01"] + f["c_zd03_ph6"] + f["c_zd03_art"] + f["c_derog"]
    assert np.allclose(total, f["remise_nette"], atol=1e-5)
    # une ligne ne peut pas avoir à la fois une remise famille et une remise article
    assert not ((f["c_zd03_ph6"] > 0) & (f["c_zd03_art"] > 0)).any()


def test_diffus_price_matches_edited_grid(cache, analytics):
    """Le prix diffus de la consultation est celui des grilles éditées."""
    client_id = int(analytics.facts["id_externe"].iloc[0])
    grid = PricingEngine(cache).calculate_grid(client_id).set_index("Article")
    facts = analytics.facts[analytics.facts["id_externe"] == client_id].set_index("Article")
    assert set(grid.index) == set(facts.index)
    diffus = facts.loc[grid.index, "Prix diffus"].astype(float).round(2)
    assert np.allclose(diffus, grid["Prix diffus"], atol=0.011)


def test_bridge_is_consistent(analytics):
    d = analytics.dashboard({}, include_derog=True)
    steps = {s["label"]: s for s in d["bridge"]}
    deltas = sum(s["pct"] for s in d["bridge"] if s["kind"] == "delta")
    assert steps["Prix public"]["pct"] == 1.0
    assert steps["Prix net"]["pct"] == pytest.approx(1 + deltas, abs=1e-5)
    assert steps["Prix net"]["pct"] == pytest.approx(1 - d["kpis"]["remise_moyenne"], abs=1e-5)
    assert steps["Prix net"]["eur"] == pytest.approx(d["kpis"]["prix_net_moyen"], abs=0.01)


def test_without_derog(analytics):
    d = analytics.dashboard({}, include_derog=False)
    labels = [s["label"] for s in d["bridge"]]
    assert labels[-1] == "Prix diffus" and "Prix net" not in labels
    assert all(g["c_derog"] == 0 for g in d["breakdown"]["table"])


def test_filters_cascade(analytics):
    d = analytics.dashboard({"dr": "DR Nord"})
    assert d["options"]["dr"] == ["DR Nord"]
    assert set(d["options"]["dc"]) == {"DC Lille", "DC Rouen", "DC Amiens"}
    assert d["kpis"]["clients"] < analytics.facts["id_externe"].nunique()


def test_empty_selection(analytics):
    d = analytics.dashboard({"client": "inexistant"})
    assert d["empty"] is True and "kpis" not in d


def test_breakdown_truncation_and_box_stats(analytics):
    b = analytics.dashboard({}, granularity="client")["breakdown"]
    assert b["truncated"] and len(b["chart"]) == MAX_CHART_GROUPS
    assert len(b["table"]) == b["total_groups"]
    remises = [g["remise"] for g in b["table"]]
    assert remises == sorted(remises, reverse=True)
    for g in b["table"]:
        box = g["box"]
        assert box["min"] <= box["lowerfence"] <= box["q1"] <= box["median"] <= box["q3"] <= box["upperfence"] <= box["max"] + 1e-9


def test_scatter_colors_follow_family(analytics):
    all_series = analytics.dashboard({}, scatter_level="article")["scatter"]["series"]
    one = analytics.dashboard({"h1": "Béton"}, scatter_level="article")["scatter"]
    assert one["series"] == ["Béton"]
    assert "Béton" in analytics.scatter_families
    assert set(all_series) <= set(analytics.scatter_families) | {"Autres"}


def test_detail_sort(analytics):
    d = analytics.dashboard({}, table_sort="prix_public", table_desc=False)["detail"]
    col = d["columns"].index("Prix public")
    prices = [r[col] for r in d["rows"]]
    assert prices == sorted(prices) and len(d["rows"]) == 200


def test_invalid_granularity(analytics):
    with pytest.raises(ValueError):
        analytics.dashboard({}, granularity="xx")


# ------------------------------------------------------------------ API
@pytest.fixture
def client(flask_app):
    with flask_app.app.test_client() as c:
        yield c


def test_api_dashboard(client):
    res = client.get("/api/pricing/dashboard?dr=DR%20Nord&granularity=dc&scatter=article&derog=0")
    assert res.status_code == 200
    assert res.json["filters"] == {"dr": "DR Nord"}
    assert res.json["include_derog"] is False
    assert res.json["breakdown"]["dimension"] == "dc"


def test_api_dashboard_bad_param(client):
    assert client.get("/api/pricing/dashboard?granularity=xx").status_code == 400


def test_api_export_csv(client):
    res = client.get("/api/pricing/export.csv?h1=B%C3%A9ton")
    assert res.status_code == 200
    text = res.data.decode("utf-8")
    assert text.startswith("﻿Client;Article;")
    assert "attachment" in res.headers["Content-Disposition"]


def test_api_meta(client):
    meta = client.get("/api/pricing/meta").json
    assert [d["key"] for d in meta["dimensions"]][:3] == ["h1", "h2", "h3"]
    assert len(meta["components"]) == 4


def test_article_label_includes_coloris(analytics):
    from src.pricing_grid_fr.analytics import _article_label

    assert _article_label("100", "Tuile Romane", "Rouge") == "100 - Tuile Romane - Rouge"
    assert _article_label("100", "Tuile Romane Rouge", "Rouge") == "100 - Tuile Romane Rouge"
    assert _article_label("100", "Tuile Romane", float("nan")) == "100 - Tuile Romane"
    labels = analytics.dashboard({})["options"]["article"]
    assert any(label.endswith(" - Ardoise") for label in labels)
