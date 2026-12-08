"""Tiers d'accès aux données de la vidéothèque : une API REST sur un stockage JSON.

Ce tiers est le seul à toucher aux fichiers de données. Les autres acteurs
(le site web, un script, curl) passent obligatoirement par ses routes HTTP.
"""

import os
import re
import uuid

from flask import Flask, g, jsonify, request
from werkzeug.security import generate_password_hash

from . import comptes, films, statistiques
from .erreurs import enregistrer_gestion_erreurs
from .securite import creer_admin_initial
from .stockage import StockageJSON

PREFIXE = "/api/v1"
VERSION = "1.0"
MODELE_ID_REQUETE = re.compile(r"^[A-Za-z0-9-]{8,64}$")


def creer_app(config=None):
    """Fabrique de l'application : les tests passent leur propre configuration."""
    app = Flask(__name__)
    app.config.update(
        REPERTOIRE_DONNEES=os.environ.get("REPERTOIRE_DONNEES", "donnees"),
        # Clé qui signe les jetons : un secret, fourni par l'environnement, jamais dans le code.
        CLE_JETONS=os.environ.get("CLE_JETONS"),
        DUREE_JETON_S=int(os.environ.get("DUREE_JETON_S", 3600)),
        ADMIN_IDENTIFIANT=os.environ.get("ADMIN_IDENTIFIANT"),
        ADMIN_MOT_DE_PASSE=os.environ.get("ADMIN_MOT_DE_PASSE"),
        MAX_ECHECS_CONNEXION=5,
        DUREE_BLOCAGE_S=300,
        METHODE_HACHAGE="scrypt",
        MAX_CONTENT_LENGTH=64 * 1024,  # une requête de plus de 64 Kio est refusée (413)
    )
    app.config.update(config or {})

    # Tous les workers doivent partager la même clé : on refuse de démarrer sans
    # elle plutôt que d'en inventer une différente dans chaque processus.
    if len(app.config["CLE_JETONS"] or "") < 32:
        raise RuntimeError("CLE_JETONS doit être définie (32 caractères au minimum)")

    # Encodage fixé dans la spécification et déclaré dans l'en-tête (cours, chap. II).
    app.json.ensure_ascii = False
    app.json.mimetype = "application/json; charset=utf-8"

    repertoire = app.config["REPERTOIRE_DONNEES"]
    app.extensions["stockages"] = {
        "films": StockageJSON(
            os.path.join(repertoire, "videotheque.json"), {"schema": 1, "films": []}
        ),
        # Les comptes sont dans un fichier séparé : données plus sensibles,
        # jamais mélangées au catalogue.
        "utilisateurs": StockageJSON(
            os.path.join(repertoire, "utilisateurs.json"), {"schema": 1, "utilisateurs": []}
        ),
        "idempotence": StockageJSON(os.path.join(repertoire, "idempotence.json"), {"cles": {}}),
    }
    app.extensions["hachage_factice"] = generate_password_hash(
        "factice", method=app.config["METHODE_HACHAGE"]
    )

    app.register_blueprint(films.bp, url_prefix=PREFIXE)
    app.register_blueprint(comptes.bp, url_prefix=PREFIXE)
    app.register_blueprint(statistiques.bp, url_prefix=PREFIXE)
    enregistrer_gestion_erreurs(app)

    @app.before_request
    def identifier_la_requete():
        # « Identification des requêtes » (cours, chap. IV) : on reprend
        # l'identifiant fourni par le client, sinon on en crée un.
        recu = request.headers.get("X-Request-Id", "")
        g.id_requete = recu if MODELE_ID_REQUETE.match(recu) else uuid.uuid4().hex

    @app.after_request
    def completer_la_reponse(reponse):
        reponse.headers["X-Request-Id"] = g.get("id_requete", "-")
        reponse.headers["X-Content-Type-Options"] = "nosniff"
        reponse.headers["Cache-Control"] = "no-store"
        return reponse

    @app.get(PREFIXE + "/sante")
    def sante():
        """Utilisé par le healthcheck Docker et par le site pour savoir si l'API vit."""
        nombre = len(app.extensions["stockages"]["films"].lire()["films"])
        return jsonify({"etat": "ok", "service": "api", "version": VERSION, "films": nombre})

    creer_admin_initial(app)
    return app
