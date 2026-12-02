import os
import threading
from functools import wraps

from flask import Flask, render_template, Response, jsonify, request
from src.pricing_grid_fr import config
from src.pricing_grid_fr.analytics import DIMENSIONS, get_analytics
from src.pricing_grid_fr.cache import RedisCache
from src.pricing_grid_fr.data_loader import DataLoader
from src.pricing_grid_fr.notifier import ProgressNotifier
from src.pricing_grid_fr.orchestrator import GridOrchestrator

app = Flask(__name__)

# --------------------- DONNÉES (CACHE REDIS) -----------------

# Chargement en arrière-plan : le serveur répond tout de suite et l'interface
# affiche la progression (voir /api/cache/status)
redis_cache = RedisCache()


@app.before_request
def _start_loading():
    # Couvre tous les modes de lancement (python app.py, flask run, tests)
    redis_cache.ensure_loading()


def require_data(view):
    """Répond 503 tant que les données ne sont pas chargées."""

    @wraps(view)
    def wrapper(*args, **kwargs):
        if not redis_cache.ready:
            return (
                jsonify(
                    {
                        "status": "loading",
                        "message": "Données en cours de chargement, réessayez dans un instant.",
                        "cache": redis_cache.status(),
                    }
                ),
                503,
            )
        return view(*args, **kwargs)

    return wrapper


# Un seul job à la fois : les logs passent par un channel Redis unique, deux jobs
# simultanés mélangeraient leurs logs et le premier "DONE" fermerait les deux flux.
job_lock = threading.Lock()


# --------------------- ROUTES --------------------------------
@app.route("/")
def home():
    return render_template("index.html", mock_mode=config.MOCK_MODE)


@app.route("/customer/catalogue", methods=["GET"])
@require_data
def get_customer_catalogue():
    catalogue = DataLoader()._generate_customer_catalogue(
        redis_cache.clients, redis_cache.zd01
    )
    return Response(catalogue, status=200, mimetype="application/json")


@app.route("/api/group-levels", methods=["GET"])
def get_group_levels():
    """Niveaux de regroupement disponibles pour les grilles consolidées."""
    return jsonify(
        [
            {
                "key": key,
                "column": lvl["column"],
                "label": lvl["label"],
                "destination": lvl["destination"],
                "parents": lvl.get("parents", []),
            }
            for key, lvl in config.GROUP_LEVELS.items()
        ]
    )


@app.route("/api/progress")
def progress_stream():
    notifier = ProgressNotifier()

    return Response(notifier.listen_logs(), mimetype="text/event-stream")


@app.route("/api/clear-cache")
def clear_redis_cache():
    redis_cache.clear_cache()

    return jsonify({"status": "cache clear"}), 200


@app.route("/api/cache/status", methods=["GET"])
def cache_status():
    return jsonify(redis_cache.status())


@app.route("/api/cache/load", methods=["POST"])
def cache_load():
    """
    (Re)lance le chargement des données. {"force": true} relit les fichiers
    sources au lieu du cache Redis (bouton « Charger le cache »).
    """
    force = bool((request.get_json(silent=True) or {}).get("force"))
    if job_lock.locked():
        return _error("Un job d'édition est en cours : rechargement impossible.", 409)
    if not redis_cache.start_loading(force=force):
        return _error("Un chargement est déjà en cours.", 409)
    return jsonify({"status": "loading", "force": force}), 202


# --------------------- CONSULTATION DE PRIX ------------------


def _pricing_params():
    """Filtres et options du tableau de bord, lus dans la query string."""
    args = request.args
    filters = {key: args.get(key, "") for key in DIMENSIONS if args.get(key)}
    include_derog = args.get("derog", "1") not in ("0", "false", "non")
    return filters, include_derog


@app.route("/api/pricing/meta", methods=["GET"])
@require_data
def pricing_meta():
    return jsonify(get_analytics(redis_cache).meta())


@app.route("/api/pricing/dashboard", methods=["GET"])
@require_data
def pricing_dashboard():
    filters, include_derog = _pricing_params()
    try:
        data = get_analytics(redis_cache).dashboard(
            filters,
            granularity=request.args.get("granularity", "h1"),
            scatter_level=request.args.get("scatter", "client"),
            include_derog=include_derog,
            table_sort=request.args.get("sort", "remise"),
            table_desc=request.args.get("desc", "1") != "0",
        )
    except ValueError as e:
        return _error(str(e))
    return jsonify(data)


@app.route("/api/pricing/export.csv", methods=["GET"])
@require_data
def pricing_export():
    filters, include_derog = _pricing_params()
    csv = get_analytics(redis_cache).export_csv(filters, include_derog)
    return Response(
        "\ufeff" + csv,  # BOM : accents corrects à l'ouverture dans Excel
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=consultation_prix.csv"},
    )


def _error(message: str, status: int = 400):
    return jsonify({"status": "error", "message": message}), status


def _parse_individual(clients_ids):
    """[id, id, ...] -> liste d'int dédoublonnée."""
    if not isinstance(clients_ids, list) or not clients_ids:
        raise ValueError("Aucun client sélectionné")
    if any(isinstance(i, list) for i in clients_ids):
        raise ValueError("Grille individuelle : liste d'IDs attendue, pas de groupes")
    return list(dict.fromkeys(int(i) for i in clients_ids))


def _parse_consolidated(clients_ids):
    """[[id, ...], [id, ...]] -> liste de groupes non vides (int)."""
    if not isinstance(clients_ids, list) or not clients_ids:
        raise ValueError("Aucun groupe sélectionné")
    if not all(isinstance(g, list) for g in clients_ids):
        raise ValueError("Grille consolidée : liste de groupes attendue [[...], [...]]")
    groups = [[int(i) for i in g] for g in clients_ids]
    groups = [g for g in groups if g]
    if not groups:
        raise ValueError("Tous les groupes sélectionnés sont vides")
    return groups


@app.route("/api/job/status", methods=["GET"])
def job_status():
    """Un job d'édition est-il en cours ? (reconnexion du terminal)"""
    return jsonify({"running": job_lock.locked()})


@app.route("/api/edit-grid", methods=["POST"])
@require_data
def edit_grid():
    data = request.get_json(silent=True) or {}

    # On extrait les arguments
    marque = data.get("marque")
    type_grille = data.get("type_grille")
    niveau = data.get("niveau")
    clients_ids = data.get("clients_ids", [])

    # Validation + conversion en int (au cas où un ID serait mal formaté)
    try:
        if type_grille == "individuelle":
            payload = _parse_individual(clients_ids)
        elif type_grille == "consolidee":
            if niveau not in config.GROUP_LEVELS:
                return _error(
                    f"Niveau de regroupement invalide : {niveau!r} "
                    f"(attendu : {', '.join(config.GROUP_LEVELS)})"
                )
            payload = _parse_consolidated(clients_ids)
        else:
            return _error(f"Type de grille inconnu : {type_grille!r}")
    except (TypeError, ValueError) as e:
        message = str(e)
        if "invalid literal" in message or "int()" in message:
            message = "Format d'ID client invalide"
        return _error(message)

    if not job_lock.acquire(blocking=False):
        return _error("Un job d'édition est déjà en cours, réessayez plus tard.", 409)

    # Fonction encapsulée qui sera exécutée en arrière-plan
    def background_task():
        try:
            runner = GridOrchestrator(redis_cache=redis_cache)
            if type_grille == "individuelle":
                runner.process_batch(client_ids=payload)
            else:
                runner.process_consolidated_batch(level=niveau, groups_ids=payload)
        except Exception as e:  # erreur hors retry (init, etc.) -> on prévient l'UI
            print(f"Erreur fatale du job : {e}")
            ProgressNotifier().send_log(step="ERROR", message=f"Erreur fatale : {e}")
        finally:
            job_lock.release()

    # Lancement du worker dans un thread séparé
    thread = threading.Thread(target=background_task, daemon=True)
    thread.start()

    # Flask répond immédiatement : le navigateur a déjà sa connexion SSE ouverte
    return jsonify(
        {
            "status": "success",
            "message": "Worker lancé en arrière-plan",
            "marque": marque,
            "type_grille": type_grille,
            "nb_elements": len(payload),
        }
    )


if __name__ == "__main__":
    # Avec le rechargement automatique (debug), seul le processus enfant sert les
    # requêtes : on ne charge les données que dans celui-là.
    if os.environ.get("WERKZEUG_RUN_MAIN") == "true":
        redis_cache.start_loading()
    app.run(host="0.0.0.0", port=5000, debug=True, threaded=True)
