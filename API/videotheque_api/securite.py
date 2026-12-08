"""Sécurité de l'API : comptes, mots de passe, jetons et contrôle des rôles.

Principes :
  * REST est sans état : l'API ne garde aucune session. Après connexion, elle
    remet un jeton signé que le client renvoie à chaque requête (en-tête
    Authorization). Chaque requête porte donc tout ce qu'il faut pour être traitée ;
  * le rôle n'est pas lu dans le jeton mais dans la collection des comptes à
    chaque requête : supprimer un compte ou changer son rôle prend effet tout de suite ;
  * c'est l'API qui refuse (401/403). Le site masque les boutons, mais masquer
    n'est pas protéger.
"""

import time
from functools import wraps

from flask import current_app, g, request
from itsdangerous import BadSignature, URLSafeTimedSerializer
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError
from werkzeug.security import check_password_hash, generate_password_hash

from .base import collection
from .erreurs import ErreurAPI
from .outils import maintenant_iso

# Un admin peut tout ce que peut un gestionnaire.
NIVEAUX = {"gestionnaire": 1, "admin": 2}


# ------------------------------------------------------------------ comptes

def hacher(mot_de_passe):
    """On ne stocke jamais un mot de passe, seulement son hachage salé."""
    return generate_password_hash(mot_de_passe, method=current_app.config["METHODE_HACHAGE"])


def trouver_compte(identifiant):
    """Le document du compte (son _id est l'identifiant de connexion), ou None."""
    if not isinstance(identifiant, str):
        return None
    return collection("utilisateurs").find_one({"_id": identifiant})


def nouveau_compte(identifiant, mot_de_passe, role):
    return {
        "_id": identifiant,
        "role": role,
        "hachage": hacher(mot_de_passe),
        "cree_le": maintenant_iso(),
        "echecs": 0,
        "bloque_jusqu_a": 0,
    }


def creer_admin_initial(app):
    """Au premier démarrage, crée le compte administrateur décrit par la configuration.

    Si deux workers démarrent en même temps, les deux peuvent tenter l'insertion :
    l'_id étant unique, MongoDB n'en accepte qu'une.
    """
    identifiant = app.config.get("ADMIN_IDENTIFIANT")
    mot_de_passe = app.config.get("ADMIN_MOT_DE_PASSE")
    with app.app_context():
        if collection("utilisateurs").count_documents({}, limit=1):
            return
        if not identifiant or not mot_de_passe:
            app.logger.warning("aucun compte : définir ADMIN_IDENTIFIANT et ADMIN_MOT_DE_PASSE")
            return
        if len(mot_de_passe) < 10:
            raise RuntimeError("ADMIN_MOT_DE_PASSE doit faire au moins 10 caractères")
        try:
            collection("utilisateurs").insert_one(nouveau_compte(identifiant, mot_de_passe, "admin"))
        except DuplicateKeyError:
            return  # un autre worker vient de le créer
        app.logger.info("compte administrateur initial créé : %s", identifiant)


def verifier_identifiants(identifiant, mot_de_passe):
    """Contrôle un couple identifiant / mot de passe et renvoie le compte.

    Après plusieurs échecs, le compte est bloqué un moment : cela rend la
    recherche du mot de passe par essais successifs impraticable.
    """
    config = current_app.config
    maintenant = time.time()
    comptes = collection("utilisateurs")
    compte = trouver_compte(identifiant)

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

    if not correct:
        if compte:
            # $inc est atomique dans MongoDB : deux échecs simultanés comptent pour deux.
            apres = comptes.find_one_and_update(
                {"_id": identifiant}, {"$inc": {"echecs": 1}}, return_document=ReturnDocument.AFTER
            )
            if apres and apres["echecs"] >= config["MAX_ECHECS_CONNEXION"]:
                comptes.update_one({"_id": identifiant}, {"$set": {
                    "echecs": 0, "bloque_jusqu_a": maintenant + config["DUREE_BLOCAGE_S"],
                }})
        # Même message dans les deux cas : on ne dit pas si l'identifiant existe.
        raise ErreurAPI(401, "identifiants_invalides", "Identifiant ou mot de passe incorrect.")

    comptes.update_one({"_id": identifiant}, {"$set": {"echecs": 0, "bloque_jusqu_a": 0}})
    return {"identifiant": compte["_id"], "role": compte["role"]}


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

    compte = trouver_compte(contenu.get("sub"))
    if compte is None:  # compte supprimé depuis l'émission du jeton
        raise refus
    g.utilisateur = {"identifiant": compte["_id"], "role": compte["role"]}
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
