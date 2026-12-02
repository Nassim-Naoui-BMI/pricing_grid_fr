"""Point d'accès unique à Redis (réel ou simulé en MOCK_MODE)."""

import redis
from src.pricing_grid_fr import config

_fake_server = None


def get_redis(decode_responses: bool = False) -> redis.Redis:
    """
    Retourne un client Redis.
    En MOCK_MODE, tous les clients partagent le même serveur en mémoire
    (fakeredis) : cache et pub/sub fonctionnent entre threads comme avec un vrai Redis.
    """
    if config.MOCK_MODE:
        import fakeredis  # dépendance de dev uniquement

        global _fake_server
        if _fake_server is None:
            _fake_server = fakeredis.FakeServer()
        return fakeredis.FakeRedis(
            server=_fake_server, decode_responses=decode_responses
        )

    return redis.Redis(
        host=config.REDIS_HOST,
        port=config.REDIS_PORT,
        db=0,
        decode_responses=decode_responses,
    )
