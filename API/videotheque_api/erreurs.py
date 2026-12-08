"""Erreurs de l'API : toujours du JSON, toujours la même forme.

    {"erreur": {"code": "film_introuvable", "message": "…", "details": {…}}}

Le code HTTP dit la famille de l'erreur (4xx : le client, 5xx : le serveur),
le champ « code » permet au tiers présentation de réagir sans analyser un texte.
"""

from flask import current_app, jsonify
from pymongo.errors import ConnectionFailure
from werkzeug.exceptions import HTTPException


class ErreurAPI(Exception):
    """Erreur métier levée n'importe où dans l'API et transformée en réponse JSON."""

    def __init__(self, statut, code, message, details=None, entetes=None, **supplement):
        super().__init__(message)
        self.statut = statut
        self.code = code
        self.message = message
        self.details = details
        self.entetes = entetes or {}
        self.supplement = supplement  # champs en plus dans le corps (ex. « actuel »)


def _corps(code, message, details=None, **supplement):
    erreur = {"code": code, "message": message}
    if details:
        erreur["details"] = details
    return {"erreur": erreur, **supplement}


def enregistrer_gestion_erreurs(app):
    @app.errorhandler(ErreurAPI)
    def erreur_metier(erreur):
        reponse = jsonify(_corps(erreur.code, erreur.message, erreur.details, **erreur.supplement))
        reponse.status_code = erreur.statut
        reponse.headers.update(erreur.entetes)
        return reponse

    @app.errorhandler(HTTPException)
    def erreur_http(erreur):
        # Route inconnue (404), verbe non prévu (405), corps trop gros (413)…
        code = erreur.name.lower().replace(" ", "_")
        return jsonify(_corps(code, erreur.description)), erreur.code

    @app.errorhandler(ConnectionFailure)
    def base_injoignable(erreur):
        # MongoDB ne répond pas (arrêté, réseau coupé) : 503 dit au client que
        # le problème est passager. Le site bascule alors sur sa copie de secours.
        current_app.logger.error("base de données injoignable : %s", erreur)
        reponse = jsonify(_corps("base_indisponible", "La base de données ne répond pas."))
        reponse.status_code = 503
        reponse.headers["Retry-After"] = "5"
        return reponse

    @app.errorhandler(Exception)
    def erreur_inattendue(erreur):
        # On journalise le détail côté serveur, mais on ne le montre jamais au
        # client : une trace d'exécution renseigne un attaquant.
        current_app.logger.exception("erreur inattendue")
        return jsonify(_corps("erreur_interne", "Erreur interne du service de données.")), 500
