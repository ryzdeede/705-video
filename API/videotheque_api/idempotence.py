"""Clé d'idempotence : rejouer un POST sans créer deux fois la ressource.

Le problème (cours, chap. IV et VI) : POST crée une ressource à chaque appel.
Si le client n'a pas reçu la réponse (délai dépassé, réseau coupé) et ré-essaie,
ou si l'utilisateur double-clique sur « Ajouter », on crée deux exemplaires.

La solution, « identification des requêtes » : le client joint un identifiant
unique à sa requête (en-tête Idempotency-Key). L'API mémorise la réponse donnée
pour cette clé ; si la même requête revient, elle renvoie la réponse mémorisée
au lieu de recréer.
"""

import time
from functools import wraps

from flask import jsonify, make_response, request

from .outils import stockage
from .securite import utilisateur_courant

DUREE_MEMOIRE_S = 24 * 3600
ENTETES_MEMORISES = ("Location", "ETag")


def idempotent(vue):
    @wraps(vue)
    def enveloppe(*args, **kwargs):
        cle_client = request.headers.get("Idempotency-Key")
        if not cle_client:
            return vue(*args, **kwargs)

        utilisateur = utilisateur_courant()
        qui = utilisateur["identifiant"] if utilisateur else "-"
        cle = f"{qui} {request.method} {request.path} {cle_client[:100]}"

        # Tout se passe sous le verrou des clés : deux requêtes identiques
        # simultanées ne peuvent pas s'exécuter toutes les deux.
        with stockage("idempotence").transaction() as donnees:
            maintenant = time.time()
            cles = donnees["cles"]
            for ancienne in [c for c, v in cles.items() if v["date"] < maintenant - DUREE_MEMOIRE_S]:
                del cles[ancienne]

            if cle in cles:
                memoire = cles[cle]
                reponse = make_response(jsonify(memoire["corps"]), memoire["statut"])
                reponse.headers.update(memoire["entetes"])
                reponse.headers["Idempotent-Replayed"] = "true"
                return reponse

            reponse = make_response(vue(*args, **kwargs))
            # On ne mémorise que les succès : après une erreur de saisie,
            # l'utilisateur doit pouvoir corriger et renvoyer.
            if 200 <= reponse.status_code < 300:
                cles[cle] = {
                    "date": maintenant,
                    "statut": reponse.status_code,
                    "corps": reponse.get_json(),
                    "entetes": {
                        nom: reponse.headers[nom]
                        for nom in ENTETES_MEMORISES if nom in reponse.headers
                    },
                }
            return reponse
    return enveloppe
