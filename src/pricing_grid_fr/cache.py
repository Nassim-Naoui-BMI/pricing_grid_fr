"""
Données tarifaires en mémoire, mises en cache dans Redis.

Le chargement tourne dans un thread d'arrière-plan : le serveur web démarre tout
de suite et l'interface affiche la progression (étape, avancement, erreur
éventuelle) via `status()`. Les nouvelles données ne remplacent les anciennes
qu'une fois entièrement chargées.
"""

import os
import pickle
import threading
import time
import traceback

import redis

from src.pricing_grid_fr import config
from src.pricing_grid_fr.analytics import reset_analytics
from src.pricing_grid_fr.data_loader import DataLoader
from src.pricing_grid_fr.redis_client import get_redis

# Clé Redis -> (méthode du DataLoader, libellé affiché pendant le chargement)
CACHE_SOURCES = {
    "clients": ("_load_clients", "Base clients"),
    "produits": ("_load_produits", "Hiérarchie produits"),
    "zpr0": ("_load_zpr0", "Tarifs publics (ZPR0)"),
    "zd01": ("_load_zd01", "Remises de base (ZD01)"),
    "zd03_art": ("_load_zd03_art", "Remises article (ZD03)"),
    "zd03_ph6": ("_load_zd03_ph6", "Remises famille (ZD03 PH6)"),
    "zd03_derog": ("_load_zd03_derog", "Dérogations (73/74)"),
    "zeco": ("_load_zeco", "Éco-contributions (ZECO)"),
}
CACHE_KEYS = list(CACHE_SOURCES) + ["dic_produits"]
CACHE_TTL = 86400  # 24h

# MOCK_MODE uniquement : pause (en secondes) par étape pour voir le loader
MOCK_LOAD_DELAY = float(os.getenv("MOCK_LOAD_DELAY", "0") or 0)


def make_loader() -> DataLoader:
    if config.MOCK_MODE:
        from src.pricing_grid_fr.mock_data import MockDataLoader

        print("🧪 MOCK_MODE actif : données synthétiques.")
        return MockDataLoader()
    return DataLoader()


def _explain(error: Exception) -> str:
    """Message d'erreur compréhensible pour l'utilisateur."""
    message = f"{type(error).__name__} : {str(error).rstrip('. ')}"
    if isinstance(error, redis.exceptions.ConnectionError):
        return (
            f"{message}. Redis ne répond pas : vérifier que le conteneur Docker "
            "est démarré (docker start redis)."
        )
    if isinstance(error, FileNotFoundError):
        return f"{message}. Vérifier le chemin G_DRIVE dans le fichier .env."
    if isinstance(error, OSError):
        return (
            f"{message}. Fichier inaccessible : vérifier qu'il n'est pas ouvert dans "
            "Excel, que Google Drive est connecté et que le fichier est disponible "
            "hors connexion."
        )
    return message


class RedisCache:
    def __init__(self):
        self._redis = get_redis(decode_responses=False)
        self._lock = threading.Lock()
        self._ready = threading.Event()
        self._state = {
            "status": "idle",  # idle | loading | ready | error
            "step": None,
            "done": 0,
            "total": 0,
            "source": None,  # redis | fichiers
            "error": None,
            "duration": None,
        }

    # ------------------------------------------------------------- état
    @property
    def ready(self) -> bool:
        return self._ready.is_set()

    def status(self) -> dict:
        with self._lock:
            return dict(self._state)

    def wait_until_ready(self, timeout: float = None) -> bool:
        return self._ready.wait(timeout)

    def _progress(self, step: str, done: int, total: int):
        with self._lock:
            self._state.update(step=step, done=done, total=total)
        print(f"   [{done}/{total}] {step}")

    # ------------------------------------------------------------- pilotage
    def start_loading(self, force: bool = False) -> bool:
        """
        Lance le chargement en arrière-plan. force=True ignore le cache Redis et
        relit les fichiers sources. Retourne False si un chargement est en cours.
        """
        with self._lock:
            if self._state["status"] == "loading":
                return False
            self._state.update(
                status="loading", step="Démarrage", done=0, total=0,
                source=None, error=None, duration=None,
            )
            self._ready.clear()
            threading.Thread(target=self._load, args=(force,), daemon=True).start()
        return True

    def ensure_loading(self):
        """Démarre le chargement s'il n'a jamais été lancé."""
        if self._state["status"] == "idle":
            self.start_loading()

    def clear_cache(self):
        """Supprime les clés Redis (les données en mémoire restent utilisées)."""
        self._redis.delete(*CACHE_KEYS)
        print("🧹 Cache des données tarifaires vidé avec succès.")

    # ------------------------------------------------------------- chargement
    def _load(self, force: bool):
        started = time.perf_counter()
        try:
            data, source, total = None, None, 1

            if force:
                self.clear_cache()
            else:
                self._progress("Lecture du cache Redis", 0, 1)
                # Un seul aller-retour Redis pour toutes les clés
                cached = self._redis.mget(CACHE_KEYS)
                if all(cached):
                    print("⚡ Chargement des données depuis le cache Redis...")
                    data = {k: pickle.loads(v) for k, v in zip(CACHE_KEYS, cached)}
                    source = "redis"

            if data is None:
                print("⏳ Chargement depuis les fichiers sources...")
                loader = make_loader()
                total = len(CACHE_SOURCES) + 2
                data = {}
                for i, (key, (method, label)) in enumerate(CACHE_SOURCES.items()):
                    self._progress(f"Chargement : {label}", i, total)
                    data[key] = getattr(loader, method)()
                    if config.MOCK_MODE and MOCK_LOAD_DELAY:
                        time.sleep(MOCK_LOAD_DELAY)

                n = len(CACHE_SOURCES)
                self._progress("Construction du dictionnaire produits", n, total)
                data["dic_produits"] = loader._build_product_dic(data["produits"])

                self._progress("Sauvegarde dans Redis", n + 1, total)
                pipe = self._redis.pipeline()
                for key in CACHE_KEYS:
                    pipe.set(key, pickle.dumps(data[key]), ex=CACHE_TTL)
                pipe.execute()
                source = "fichiers"

            # Bascule d'un coup vers les nouvelles données
            with self._lock:
                for key, value in data.items():
                    setattr(self, key, value)
                self._state.update(
                    status="ready", step="Données prêtes", done=total, total=total,
                    source=source, duration=round(time.perf_counter() - started, 1),
                )
            reset_analytics()  # l'analyse des prix sera recalculée sur ces données
            self._ready.set()
            print("✅ Données prêtes.")

        except Exception as e:
            traceback.print_exc()
            with self._lock:
                step = self._state["step"]
                self._state.update(status="error", error=f"{step} — {_explain(e)}")
