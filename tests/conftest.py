"""Tous les tests tournent en MOCK_MODE : données fictives, fakeredis, Drive temporaire."""

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["MOCK_MODE"] = "1"
os.environ.setdefault("G_DRIVE", "G_DRIVE_PATH")  # -> _mock_drive (écrasé par tmp_drive)


class MockCache:
    """Équivalent de RedisCache (attributs chargés) sans Redis."""

    def __init__(self):
        from src.pricing_grid_fr.mock_data import MockDataLoader

        loader = MockDataLoader()
        self.clients = loader._load_clients()
        self.produits = loader._load_produits()
        self.dic_produits = loader._build_product_dic(self.produits)
        self.zpr0 = loader._load_zpr0()
        self.zd01 = loader._load_zd01()
        self.zd03_art = loader._load_zd03_art()
        self.zd03_ph6 = loader._load_zd03_ph6()
        self.zd03_derog = loader._load_zd03_derog()
        self.zeco = loader._load_zeco()


@pytest.fixture(scope="session")
def cache():
    return MockCache()


@pytest.fixture
def tmp_drive(tmp_path, monkeypatch):
    """Redirige staging + dépôt vers un dossier temporaire."""
    from src.pricing_grid_fr import config, distributor, grid_builder

    staging, stockage = tmp_path / "staging", tmp_path / "stockage"
    monkeypatch.setattr(config, "DIR_STAGGING", staging)
    monkeypatch.setattr(config, "DIR_STOCKAGE", stockage)
    # valeurs par défaut des __init__ évaluées à l'import
    monkeypatch.setattr(
        grid_builder.GridBuilder.__init__, "__defaults__", (staging, None)
    )
    monkeypatch.setattr(
        distributor.FileDistributor.__init__, "__defaults__", (stockage,)
    )
    return {"staging": staging, "stockage": stockage}


@pytest.fixture
def flask_app():
    """Application Flask avec les données (mock) chargées."""
    import app as flask_app

    flask_app.redis_cache.ensure_loading()
    assert flask_app.redis_cache.wait_until_ready(60), flask_app.redis_cache.status()
    flask_app.app.config["TESTING"] = True
    return flask_app
