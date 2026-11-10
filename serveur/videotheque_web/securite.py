"""Sécurité du tiers présentation : session, CSRF, contrôle d'accès, en-têtes.

La session vit uniquement ici, dans un cookie signé (cours, chap. IV :
« rémanence de session ») ; l'API, elle, reste sans état.
Le contrôle d'accès du site est un confort (ne pas montrer une page inutile) :
la vraie décision est prise par l'API, qui vérifie le jeton à chaque requête.
"""

import hmac
import re
import secrets
from functools import wraps

from flask import abort, flash, g, redirect, request, session, url_for

NIVEAUX = {"gestionnaire": 1, "admin": 2}
MODELE_IDENTIFIANT_RESSOURCE = re.compile(r"^[a-z0-9]{2,20}$")

POLITIQUE_CONTENU = "; ".join([
    "default-src 'self'",          # rien ne se charge depuis un autre site…
    "img-src 'self' https: data:", # … sauf les affiches de films
    "script-src 'self'",           # aucun script en ligne : une injection HTML ne s'exécute pas
    "style-src 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",      # le site ne peut pas être encadré (détournement de clic)
    "base-uri 'self'",
])


# ---------------------------------------------------------------------- CSRF

def jeton_csrf():
    """Jeton secret propre à la session, glissé dans chaque formulaire.

    Un autre site peut faire envoyer un formulaire par le navigateur de la
    victime (le cookie de session part tout seul), mais il ne peut pas deviner
    ce jeton : la requête forgée est refusée.
    """
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    return session["csrf"]


def verifier_csrf():
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        attendu = session.get("csrf", "")
        recu = request.form.get("csrf", "")
        if not attendu or not hmac.compare_digest(attendu, recu):
            abort(400, "Formulaire expiré ou invalide : rechargez la page et recommencez.")


# ------------------------------------------------------------ contrôle d'accès

def a_le_role(role):
    utilisateur = g.get("utilisateur")
    return bool(utilisateur) and NIVEAUX.get(utilisateur["role"], 0) >= NIVEAUX[role]


def connexion_requise(role="gestionnaire"):
    def decorateur(vue):
        @wraps(vue)
        def enveloppe(*args, **kwargs):
            if g.get("utilisateur") is None:
                flash("Connectez-vous pour accéder à cette page.", "info")
                return redirect(url_for("compte.connexion", suivant=page_courante()))
            if not a_le_role(role):
                abort(403)
            return vue(*args, **kwargs)
        return enveloppe
    return decorateur


def page_courante():
    """Adresse de la page demandée, pour y revenir après la connexion."""
    if request.method != "GET":
        return None
    return request.full_path.rstrip("?")


def destination_sure(cible):
    """N'accepte qu'un chemin interne au site pour la redirection après connexion.

    Sans ce contrôle, un lien piégé …/connexion?suivant=https://site-pirate
    renverrait la victime ailleurs juste après qu'elle s'est connectée.
    """
    if cible and cible.startswith("/") and not cible.startswith("//") and "\\" not in cible:
        return cible
    return None


def identifiant_valide(identifiant):
    """Les identifiants de films servent à construire l'adresse appelée sur l'API :
    on n'y laisse passer que des lettres et des chiffres."""
    if not MODELE_IDENTIFIANT_RESSOURCE.match(identifiant):
        abort(404)
    return identifiant


# ------------------------------------------------------------------- en-têtes

def ajouter_entetes_securite(reponse):
    reponse.headers["Content-Security-Policy"] = POLITIQUE_CONTENU
    reponse.headers["X-Content-Type-Options"] = "nosniff"
    reponse.headers["X-Frame-Options"] = "DENY"
    reponse.headers["Referrer-Policy"] = "same-origin"
    if g.get("utilisateur"):
        # Les pages d'un utilisateur connecté ne doivent pas rester dans un cache partagé.
        reponse.headers["Cache-Control"] = "no-store"
    return reponse
