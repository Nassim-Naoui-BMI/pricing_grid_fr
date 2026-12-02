import time

import pytest

from src.pricing_grid_fr import cache as cache_module
from src.pricing_grid_fr.cache import CACHE_KEYS, RedisCache


def wait_status(cache, statuses, timeout=30):
    deadline = time.time() + timeout
    while time.time() < deadline:
        state = cache.status()
        if state["status"] in statuses:
            return state
        time.sleep(0.02)
    raise AssertionError(f"statut attendu {statuses}, obtenu {cache.status()}")


def test_load_from_files_then_redis():
    c = RedisCache()
    assert c.status()["status"] == "idle" and not c.ready

    assert c.start_loading(force=True)
    state = wait_status(c, {"ready", "error"})
    assert state["status"] == "ready", state
    assert state["source"] == "fichiers"
    assert state["done"] == state["total"] == len(CACHE_KEYS) + 1
    assert all(hasattr(c, k) for k in CACHE_KEYS)

    # Deuxième chargement : depuis Redis
    c2 = RedisCache()
    c2.start_loading()
    assert wait_status(c2, {"ready", "error"})["source"] == "redis"


def test_progress_is_reported(monkeypatch):
    monkeypatch.setattr(cache_module, "MOCK_LOAD_DELAY", 0.05)
    c = RedisCache()
    c.start_loading(force=True)
    steps = set()
    while c.status()["status"] == "loading":
        steps.add(c.status()["step"])
        time.sleep(0.01)
    assert any("Base clients" in (s or "") for s in steps)
    assert c.status()["status"] == "ready"


def test_second_load_refused_while_loading(monkeypatch):
    monkeypatch.setattr(cache_module, "MOCK_LOAD_DELAY", 0.05)
    c = RedisCache()
    assert c.start_loading(force=True)
    assert c.start_loading() is False
    wait_status(c, {"ready", "error"})


def test_error_is_explained(monkeypatch):
    class Broken(cache_module.DataLoader):
        def _load_clients(self):
            raise OSError(22, "Invalid argument")

    monkeypatch.setattr(cache_module, "make_loader", lambda: Broken())
    c = RedisCache()
    c.start_loading(force=True)
    state = wait_status(c, {"ready", "error"})
    assert state["status"] == "error"
    assert "Base clients" in state["error"]
    assert "ouvert dans Excel" in state["error"]
    assert not c.ready


# ------------------------------------------------------------------ API
def test_api_returns_503_while_loading(monkeypatch, flask_app):
    monkeypatch.setattr(cache_module, "MOCK_LOAD_DELAY", 0.05)
    client = flask_app.app.test_client()
    res = client.post("/api/cache/load", json={"force": True})
    assert res.status_code == 202

    busy = client.get("/api/pricing/meta")
    assert busy.status_code == 503 and busy.json["status"] == "loading"
    assert client.post("/api/cache/load", json={}).status_code == 409

    assert flask_app.redis_cache.wait_until_ready(30)
    assert client.get("/api/cache/status").json["status"] == "ready"
    assert client.get("/api/pricing/meta").status_code == 200


def test_redis_down_is_explained():
    import redis

    from src.pricing_grid_fr.cache import _explain

    message = _explain(redis.exceptions.ConnectionError("Error 61 connecting to localhost:6379"))
    assert "docker start redis" in message
