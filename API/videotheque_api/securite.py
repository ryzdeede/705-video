"""Sécurité de l'API : comptes, mots de passe, jetons et contrôle des rôles.

Principes :
  * REST est sans état : l'API ne garde aucune session. Après connexion, elle
    remet un jeton signé que le client renvoie à chaque requête (en-tête
    Authorization). Chaque requête porte donc tout ce qu'il faut pour être traitée ;
  * le rôle n'est pas lu dans le jeton mais dans le fichier des comptes à chaque
    requête : supprimer un compte ou changer son rôle prend effet tout de suite ;
  * c'est l'API qui refuse (401/403). Le site masque les boutons, mais masquer
    n'est pas protéger.
"""

import time
from functools import wraps

from flask import current_app, g, request
from itsdangerous import BadSignature, URLSafeTimedSerializer
from werkzeug.security import check_password_hash, generate_password_hash

from .erreurs import ErreurAPI
from .outils import maintenant_iso, stockage

# Un admin peut tout ce que peut un gestionnaire.
NIVEAUX = {"gestionnaire": 1, "admin": 2}


# ------------------------------------------------------------------ comptes

def hacher(mot_de_passe):
    """On ne stocke jamais un mot de passe, seulement son hachage salé."""
    return generate_password_hash(mot_de_passe, method=current_app.config["METHODE_HACHAGE"])


def trouver_compte(donnees, identifiant):
    for compte in donnees["utilisateurs"]:
        if compte["identifiant"] == identifiant:
            return compte
    return None


def nouveau_compte(identifiant, mot_de_passe, role):
    return {
        "identifiant": identifiant,
        "role": role,
        "hachage": hacher(mot_de_passe),
        "cree_le": maintenant_iso(),
        "echecs": 0,
        "bloque_jusqu_a": 0,
    }


def creer_admin_initial(app):
    """Au premier démarrage, crée le compte administrateur décrit par la configuration.

    Fait sous verrou : si deux workers démarrent en même temps, un seul crée le compte.
    """
    identifiant = app.config.get("ADMIN_IDENTIFIANT")
    mot_de_passe = app.config.get("ADMIN_MOT_DE_PASSE")
    with app.app_context():
        with stockage("utilisateurs").transaction() as donnees:
            if donnees["utilisateurs"]:
                return
            if not identifiant or not mot_de_passe:
                app.logger.warning(
                    "aucun compte : définir ADMIN_IDENTIFIANT et ADMIN_MOT_DE_PASSE"
                )
                return
            if len(mot_de_passe) < 10:
                raise RuntimeError("ADMIN_MOT_DE_PASSE doit faire au moins 10 caractères")
            donnees["utilisateurs"].append(nouveau_compte(identifiant, mot_de_passe, "admin"))
            app.logger.info("compte administrateur initial créé : %s", identifiant)


def verifier_identifiants(identifiant, mot_de_passe):
    """Contrôle un couple identifiant / mot de passe et renvoie le compte.

    Après plusieurs échecs, le compte est bloqué un moment : cela rend la
    recherche du mot de passe par essais successifs impraticable.
    """
    config = current_app.config
    maintenant = time.time()
    compte = trouver_compte(stockage("utilisateurs").lire(), identifiant)

    if compte and compte.get("bloque_jusqu_a", 0) > maintenant:
        attente = int(compte["bloque_jusqu_a"] - maintenant) + 1
        raise ErreurAPI(
            429, "compte_bloque", "Trop de tentatives : compte temporairement bloqué.",
            entetes={"Retry-After": str(attente)},
        )

    # On calcule un hachage même si le compte n'existe pas : le temps de réponse
    # ne révèle pas quels identifiants existent.
    hachage = compte["hachage"] if compte else current_app.extensions["hachage_factice"]
    correct = check_password_hash(hachage, mot_de_passe) and compte is not None

    # Le compteur d'échecs est un état partagé entre workers : mise à jour sous verrou.
    with stockage("utilisateurs").transaction() as donnees:
        compte = trouver_compte(donnees, identifiant)
        if compte and correct:
            compte["echecs"] = 0
            compte["bloque_jusqu_a"] = 0
        elif compte:
            compte["echecs"] = compte.get("echecs", 0) + 1
            if compte["echecs"] >= config["MAX_ECHECS_CONNEXION"]:
                compte["echecs"] = 0
                compte["bloque_jusqu_a"] = maintenant + config["DUREE_BLOCAGE_S"]

    if not correct or compte is None:
        # Même message dans les deux cas : on ne dit pas si l'identifiant existe.
        raise ErreurAPI(401, "identifiants_invalides", "Identifiant ou mot de passe incorrect.")
    return {"identifiant": compte["identifiant"], "role": compte["role"]}


# ------------------------------------------------------------------- jetons

def _serialiseur():
    return URLSafeTimedSerializer(current_app.config["CLE_JETONS"], salt="jeton-acces")


def creer_jeton(identifiant):
    """Jeton signé avec la clé secrète de l'API : infalsifiable, et daté."""
    return _serialiseur().dumps({"sub": identifiant})


def utilisateur_courant():
    """Qui appelle ? Renvoie {"identifiant", "role"}, ou None pour un visiteur anonyme."""
    if "utilisateur" in g:
        return g.utilisateur

    g.utilisateur = None
    entete = request.headers.get("Authorization")
    if not entete:
        return None

    refus = ErreurAPI(
        401, "jeton_invalide", "Jeton absent, invalide ou expiré : reconnectez-vous.",
        entetes={"WWW-Authenticate": "Bearer"},
    )
    if not entete.startswith("Bearer "):
        raise refus
    try:
        contenu = _serialiseur().loads(
            entete[len("Bearer "):], max_age=current_app.config["DUREE_JETON_S"]
        )
    except BadSignature:  # signature fausse, ou jeton expiré (SignatureExpired en hérite)
        raise refus from None

    compte = trouver_compte(stockage("utilisateurs").lire(), contenu.get("sub"))
    if compte is None:  # compte supprimé depuis l'émission du jeton
        raise refus
    g.utilisateur = {"identifiant": compte["identifiant"], "role": compte["role"]}
    return g.utilisateur


def role_requis(role):
    """Décorateur : la route exige au moins ce rôle."""
    def decorateur(vue):
        @wraps(vue)
        def enveloppe(*args, **kwargs):
            utilisateur = utilisateur_courant()
            if utilisateur is None:
                raise ErreurAPI(
                    401, "authentification_requise", "Cette opération demande d'être connecté.",
                    entetes={"WWW-Authenticate": "Bearer"},
                )
            if NIVEAUX[utilisateur["role"]] < NIVEAUX[role]:
                raise ErreurAPI(403, "droits_insuffisants", f"Rôle « {role} » requis.")
            return vue(*args, **kwargs)
        return enveloppe
    return decorateur
