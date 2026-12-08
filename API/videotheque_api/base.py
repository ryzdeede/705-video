"""Accès à la base MongoDB : connexion, collections, index, écriture sans perte.

Hiérarchie des données (cours, chap. II « MongoDB » : base, collection, document) :

    videotheque                la base
    ├── films                  un document par film ; ses exemplaires et leurs prêts sont dedans
    ├── utilisateurs           un document par compte (_id = identifiant de connexion)
    ├── idempotence            réponses mémorisées des POST rejoués, effacées au bout de 24 h
    └── journal                une entrée par écriture : qui, quand, quoi

MongoDB enregistre les documents en BSON, la forme binaire du JSON. Pour l'API
ce sont des dictionnaires Python, et pour les autres tiers du JSON : le format
ne change jamais entre le navigateur et le disque.

Pourquoi les exemplaires sont DANS le document du film : on les lit toujours
avec le film, et ajouter un exemplaire ou enregistrer un prêt ne touche qu'un
seul document. Or MongoDB garantit qu'une écriture sur un document est
atomique : elle passe entièrement ou pas du tout. Aucune transaction sur
plusieurs documents n'est nécessaire.
"""

import pymongo
from flask import current_app

from .erreurs import ErreurAPI

# Au-delà de ce délai sans réponse de MongoDB, l'API répond 503 au lieu d'attendre.
DELAI_BASE_MS = 3000
DUREE_IDEMPOTENCE_S = 24 * 3600
ESSAIS_ECRITURE = 50


def ouvrir_base(app):
    """Connecte l'application à sa base et crée les index (opération sans effet s'ils existent)."""
    client = app.config.get("MONGO_CLIENT")  # les tests fournissent leur propre client
    if client is None:
        if not app.config.get("MONGO_URL"):
            raise RuntimeError("MONGO_URL doit être définie (ex. mongodb://utilisateur:mdp@mongo:27017/videotheque)")
        client = pymongo.MongoClient(
            app.config["MONGO_URL"],
            serverSelectionTimeoutMS=DELAI_BASE_MS,
            connectTimeoutMS=DELAI_BASE_MS,
            appname="videotheque-api",
        )
    base = client[app.config["MONGO_BASE"]]
    creer_index(base)
    app.extensions["base"] = base
    return base


def creer_index(base):
    """Les règles que MongoDB fait respecter lui-même, même à deux requêtes simultanées."""
    # Deux films de même titre (sans accents ni majuscules) et même année : refusé.
    base.films.create_index(
        [("titre_cle", pymongo.ASCENDING), ("annee", pymongo.ASCENDING)],
        unique=True, name="un_seul_film_par_titre_et_annee",
    )
    base.films.create_index([("cree_le", pymongo.DESCENDING)], name="tri_par_date_d_ajout")
    # Index TTL : MongoDB efface seul les clés d'idempotence de plus de 24 heures.
    base.idempotence.create_index(
        "date", expireAfterSeconds=DUREE_IDEMPOTENCE_S, name="oubli_apres_24_h"
    )
    base.journal.create_index([("date", pymongo.DESCENDING)], name="plus_recent_d_abord")


def collection(nom):
    return current_app.extensions["base"][nom]


def modifier_document(nom, identifiant, operation, introuvable):
    """Lire, modifier, réécrire un document sans jamais perdre la modification d'un autre.

    Le problème : deux processus lisent la version 4, chacun la modifie et la
    réécrit ; la seconde écriture efface la première (mise à jour perdue).

    La solution, un contrôle optimiste : on ne réécrit le document que s'il
    porte encore le numéro de version qu'on a lu (filtre {_id, version}).
    Si quelqu'un l'a modifié entre-temps, MongoDB ne remplace rien ; on relit
    alors la version fraîche et on rejoue l'opération dessus.

    operation(document) modifie le document reçu (et peut lever ErreurAPI pour
    refuser) ; sa valeur de retour est renvoyée avec le document enregistré.
    introuvable() fabrique l'erreur à lever si le document n'existe pas.
    """
    for _ in range(ESSAIS_ECRITURE):
        document = collection(nom).find_one({"_id": identifiant})
        if document is None:
            raise introuvable()
        version_lue = document["version"]
        resultat = operation(document)
        document["version"] = version_lue + 1
        remplace = collection(nom).replace_one({"_id": identifiant, "version": version_lue}, document)
        if remplace.matched_count == 1:
            return document, resultat
    raise ErreurAPI(503, "trop_de_conflits", "Trop d'écritures simultanées : réessayez.")


def supprimer_document(nom, identifiant, verification, introuvable):
    """Supprimer un document après vérification, avec le même contrôle de version."""
    for _ in range(ESSAIS_ECRITURE):
        document = collection(nom).find_one({"_id": identifiant})
        if document is None:
            raise introuvable()
        verification(document)
        supprime = collection(nom).delete_one({"_id": identifiant, "version": document["version"]})
        if supprime.deleted_count == 1:
            return document
    raise ErreurAPI(503, "trop_de_conflits", "Trop d'écritures simultanées : réessayez.")

