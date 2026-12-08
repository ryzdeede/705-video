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
from datetime import UTC, datetime
from functools import wraps

from flask import jsonify, make_response, request
from pymongo.errors import DuplicateKeyError

from .base import collection
from .erreurs import ErreurAPI
from .securite import utilisateur_courant

ENTETES_MEMORISES = ("Location", "ETag")
ATTENTE_MAX_S = 10       # durée maximale d'attente de la première requête
PAUSE_S = 0.05


def idempotent(vue):
    @wraps(vue)
    def enveloppe(*args, **kwargs):
        cle_client = request.headers.get("Idempotency-Key")
        if not cle_client:
            return vue(*args, **kwargs)

        utilisateur = utilisateur_courant()
        qui = utilisateur["identifiant"] if utilisateur else "-"
        cle = f"{qui} {request.method} {request.path} {cle_client[:100]}"
        cles = collection("idempotence")

        limite = time.monotonic() + ATTENTE_MAX_S
        while True:
            # On réserve la clé : l'_id est unique, donc une seule requête y arrive.
            # La date sert à l'index TTL, qui efface la clé au bout de 24 heures.
            try:
                cles.insert_one({"_id": cle, "etat": "en_cours", "date": datetime.now(UTC)})
                break
            except DuplicateKeyError:
                memoire = cles.find_one({"_id": cle})
            if memoire is not None and memoire["etat"] == "terminee":
                return _rejouer(memoire)
            # La même requête est en train de s'exécuter (double-clic) : on attend
            # son résultat. Si elle a échoué, la clé a été libérée et on réessaie.
            if time.monotonic() > limite:
                raise ErreurAPI(409, "requete_en_cours",
                                "La même demande est déjà en cours de traitement.")
            time.sleep(PAUSE_S)

        try:
            reponse = make_response(vue(*args, **kwargs))
        except BaseException:
            cles.delete_one({"_id": cle})
            raise

        # On ne mémorise que les succès : après une erreur de saisie,
        # l'utilisateur doit pouvoir corriger et renvoyer.
        if 200 <= reponse.status_code < 300:
            cles.update_one({"_id": cle}, {"$set": {
                "etat": "terminee",
                "statut": reponse.status_code,
                "corps": reponse.get_json(),
                "entetes": {nom: reponse.headers[nom]
                            for nom in ENTETES_MEMORISES if nom in reponse.headers},
            }})
        else:
            cles.delete_one({"_id": cle})
        return reponse
    return enveloppe


def _rejouer(memoire):
    reponse = make_response(jsonify(memoire["corps"]), memoire["statut"])
    reponse.headers.update(memoire["entetes"])
    reponse.headers["Idempotent-Replayed"] = "true"
    return reponse
