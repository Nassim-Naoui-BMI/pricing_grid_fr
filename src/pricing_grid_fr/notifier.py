import json
from src.pricing_grid_fr.redis_client import get_redis


class ProgressNotifier:
    def __init__(self, channel="worker_progress"):
        self.r = get_redis(decode_responses=True)
        self.channel = channel

    def send_log(self, step, message, progress_percent=None):
        """Envoie un message de progression à l'interface web."""
        data = {
            "step": step,
            "message": message,
            "progress": progress_percent,
        }
        # Publication du message au format JSON sur le channel Redis
        self.r.publish(self.channel, json.dumps(data))

    def listen_logs(self):
        """Écoute le channel Redis et génère les messages au format SSE pour Flask."""
        pubsub = self.r.pubsub()
        pubsub.subscribe(self.channel)

        try:
            # Premier envoi immédiat (commentaire SSE ignoré par le navigateur) :
            # il force l'envoi des headers HTTP, donc déclenche `onopen` côté JS
            # une fois l'abonnement Redis actif -> aucun log du worker n'est perdu.
            yield ": connected\n\n"

            # pubsub.listen() crée une boucle infinie qui attend les nouveaux messages
            for message in pubsub.listen():
                # On ignore les messages de confirmation d'abonnement (type 'subscribe')
                if message["type"] == "message":
                    # Le format "data: {json}\n\n" est obligatoire pour le standard SSE
                    yield f"data: {message['data']}\n\n"
        finally:
            # Libère l'abonnement quand le navigateur ferme la connexion
            pubsub.close()
