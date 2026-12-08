"""Tiers présentation de la vidéothèque : un site Flask + Jinja.

Ce tiers met en forme et affiche. Il ne stocke aucune donnée métier : tout ce
qu'il montre vient de l'API REST, et tout ce qu'il enregistre y retourne.
"""

import os
import tempfile
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path

from flask import Flask, flash, g, jsonify, redirect, render_template, session, url_for
from markupsafe import Markup
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix

from .client_api import APIIndisponible, ClientAPI, ReconnexionNecessaire
from .securite import (
    a_le_role,
    ajouter_entetes_securite,
    jeton_csrf,
    page_courante,
    verifier_csrf,
)

RACINE = Path(__file__).resolve().parent.parent
LIBELLES_SUPPORT = {"dvd": "DVD", "bluray": "Blu-ray", "vhs": "VHS", "numerique": "Numérique"}
LIBELLES_ETAT = {"neuf": "Neuf", "bon": "Bon état", "abime": "Abîmé"}
NOMBRE_TEINTES = 6
ARTICLES = ("le", "la", "les", "l'", "l’", "un", "une", "des", "the")


def creer_app(config=None):
    app = Flask(
        __name__,
        template_folder=str(RACINE / "templates"),
        static_folder=str(RACINE / "static"),
    )
    app.config.update(
        # Clé qui signe le cookie de session : un secret fourni par l'environnement.
        SECRET_KEY=os.environ.get("CLE_SESSION"),
        # Seul lien entre le site et les données : l'adresse de l'API.
        API_URL=os.environ.get("API_URL", "http://127.0.0.1:5001/api/v1"),
        DELAI_API_S=float(os.environ.get("DELAI_API_S", 4)),
        ESSAIS_API=int(os.environ.get("ESSAIS_API", 3)),
        REPERTOIRE_CACHE=os.environ.get("REPERTOIRE_CACHE", tempfile.gettempdir()),
        # Jeton d'accès à TMDb pour importer des films ; sans lui, l'import passe par Wikidata.
        TMDB_JETON=os.environ.get("TMDB_JETON") or None,
        SESSION_COOKIE_NAME="videotheque",
        SESSION_COOKIE_HTTPONLY=True,   # illisible depuis JavaScript
        SESSION_COOKIE_SAMESITE="Lax",  # pas envoyé par un formulaire d'un autre site
        SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURISE") == "1",  # HTTPS seulement
        PERMANENT_SESSION_LIFETIME=timedelta(hours=1),
        MAX_CONTENT_LENGTH=64 * 1024,
    )
    app.config.update(config or {})

    if len(app.config["SECRET_KEY"] or "") < 32:
        raise RuntimeError("CLE_SESSION doit être définie (32 caractères au minimum)")

    if os.environ.get("DERRIERE_PROXY") == "1":
        # Derrière le proxy HTTPS, l'adresse du client et le protocole d'origine
        # arrivent dans les en-têtes X-Forwarded-* ajoutés par le proxy.
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    app.extensions["client_api"] = ClientAPI(
        app.config["API_URL"], delai=app.config["DELAI_API_S"], essais=app.config["ESSAIS_API"]
    )

    from .vues import admin, catalogue, compte, gestion, importation, tp
    for module in (catalogue, gestion, importation, compte, admin, tp):
        app.register_blueprint(module.bp)

    _brancher_cycle_de_requete(app)
    _brancher_gabarits(app)
    _brancher_erreurs(app)

    @app.get("/sante")
    def sante():
        """État du site. Il reste « ok » même si l'API est en panne : c'est le
        principe du mode dégradé, et le healthcheck Docker ne doit pas
        redémarrer le site pour une panne qui n'est pas la sienne."""
        try:
            reponse = app.extensions["client_api"].requete("GET", "/sante")
            etat_api = "ok" if reponse.ok else "erreur"
        except APIIndisponible:
            etat_api = "indisponible"
        return jsonify({"etat": "ok", "service": "web", "api": etat_api})

    return app


def _brancher_cycle_de_requete(app):
    @app.before_request
    def preparer_la_requete():
        g.id_requete = uuid.uuid4().hex
        g.utilisateur = session.get("utilisateur")
        g.mode_degrade = None
        verifier_csrf()

    app.after_request(ajouter_entetes_securite)


def _brancher_gabarits(app):
    @app.context_processor
    def variables_communes():
        return {
            "utilisateur": g.get("utilisateur"),
            "peut_gerer": a_le_role("gestionnaire"),
            "est_admin": a_le_role("admin"),
            "mode_degrade": g.get("mode_degrade"),
            "champ_csrf": lambda: Markup(
                f'<input type="hidden" name="csrf" value="{jeton_csrf()}">'
            ),
            "aujourd_hui": date.today().isoformat(),
            "SUPPORTS": LIBELLES_SUPPORT,
            "ETATS": LIBELLES_ETAT,
        }

    @app.template_filter("support")
    def libelle_support(code):
        return LIBELLES_SUPPORT.get(code, code)

    @app.template_filter("etat")
    def libelle_etat(code):
        return LIBELLES_ETAT.get(code, code)

    @app.template_filter("personne")
    def nom_complet(personne):
        if not personne:
            return ""
        return f"{personne.get('prenom', '')} {personne.get('nom', '')}".strip()

    @app.template_filter("date_fr")
    def date_fr(texte):
        """« 2026-11-10 » ou « 2026-11-10T09:00:00+00:00 » -> « 10/11/2026 »."""
        if not texte:
            return ""
        return datetime.fromisoformat(texte).strftime("%d/%m/%Y")

    @app.template_filter("date_heure_fr")
    def date_heure_fr(texte):
        if not texte:
            return ""
        return datetime.fromisoformat(texte).strftime("%d/%m/%Y à %H:%M UTC")

    @app.template_filter("initiale")
    def initiale(titre):
        """Première lettre du titre, sans l'article : « Le Parrain » -> « P »."""
        mots = titre.replace("'", "' ").replace("’", "’ ").split()
        if len(mots) > 1 and mots[0].lower() in ARTICLES:
            mots = mots[1:]
        return mots[0][:1].upper() if mots else "?"

    @app.template_filter("teinte")
    def teinte(identifiant):
        """Couleur d'affiche de remplacement, stable pour un film donné."""
        return sum(ord(c) for c in str(identifiant)) % NOMBRE_TEINTES


def _brancher_erreurs(app):
    @app.errorhandler(APIIndisponible)
    def api_indisponible(erreur):
        app.logger.error("service de données indisponible : %s", erreur)
        page = render_template("erreurs/indisponible.html", incertain=erreur.incertain)
        return page, 503, {"Retry-After": "30"}

    @app.errorhandler(ReconnexionNecessaire)
    def reconnexion(erreur):
        etait_connecte = "jeton" in session
        session.clear()
        flash(
            "Votre session a expiré : reconnectez-vous." if etait_connecte
            else "Connectez-vous pour accéder à cette page.",
            "info",
        )
        return redirect(url_for("compte.connexion", suivant=page_courante()))

    @app.errorhandler(HTTPException)
    def erreur_http(erreur):
        titres = {
            400: "Requête refusée",
            403: "Accès refusé",
            404: "Page introuvable",
            405: "Opération non prévue",
            413: "Envoi trop volumineux",
        }
        messages = {
            403: "Votre compte n'a pas les droits nécessaires pour cette opération.",
            404: "Cette page ou ce film n'existe pas (ou plus).",
        }
        return render_template(
            "erreurs/erreur.html",
            code=erreur.code,
            titre=titres.get(erreur.code, "Erreur"),
            message=messages.get(erreur.code, erreur.description),
        ), erreur.code

    @app.errorhandler(Exception)
    def erreur_inattendue(erreur):
        # Le détail part dans les journaux du serveur, jamais dans la page.
        app.logger.exception("erreur inattendue (requête %s)", g.get("id_requete"))
        return render_template(
            "erreurs/erreur.html", code=500, titre="Erreur interne",
            message="Une erreur est survenue. Référence à communiquer : " + g.get("id_requete", "-"),
        ), 500
