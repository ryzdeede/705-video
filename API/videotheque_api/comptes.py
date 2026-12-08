"""Ressources « jetons », « utilisateurs » et « journal » de l'API REST.

    POST   /jetons                       se connecter : échange identifiant + mot de passe contre un jeton
    GET    /utilisateurs                 lister les comptes            (admin)
    POST   /utilisateurs                 créer un compte               (admin)
    PUT    /utilisateurs/<identifiant>   changer rôle / mot de passe   (admin)
    DELETE /utilisateurs/<identifiant>   supprimer un compte           (admin)
    GET    /journal                      dernières opérations          (admin)
"""

from flask import Blueprint, current_app, jsonify, request, url_for
from pymongo.errors import DuplicateKeyError

from .base import collection
from .erreurs import ErreurAPI
from .journal import journaliser, lire_journal
from .outils import corps_json
from .securite import (
    creer_jeton,
    hacher,
    nouveau_compte,
    role_requis,
    trouver_compte,
    utilisateur_courant,
    verifier_identifiants,
)
from .validation import valider_utilisateur

bp = Blueprint("comptes", __name__)


def _representer_compte(compte):
    """Le hachage du mot de passe ne sort jamais de l'API."""
    return {
        "identifiant": compte["_id"],
        "role": compte["role"],
        "cree_le": compte["cree_le"],
    }


def _compte_ou_404(identifiant):
    compte = trouver_compte(identifiant)
    if compte is None:
        raise ErreurAPI(404, "utilisateur_introuvable", "Ce compte n'existe pas.")
    return compte


def _refuser_si_dernier_admin(compte):
    if compte["role"] == "admin" and collection("utilisateurs").count_documents({"role": "admin"}) == 1:
        raise ErreurAPI(409, "dernier_admin", "Il doit rester au moins un administrateur.")


@bp.post("/jetons")
def creer_un_jeton():
    corps = corps_json()
    identifiant = corps.get("identifiant") if isinstance(corps, dict) else None
    mot_de_passe = corps.get("mot_de_passe") if isinstance(corps, dict) else None
    if not isinstance(identifiant, str) or not isinstance(mot_de_passe, str):
        raise ErreurAPI(400, "donnees_invalides", "identifiant et mot_de_passe sont attendus.")

    try:
        compte = verifier_identifiants(identifiant, mot_de_passe)
    except ErreurAPI as erreur:
        journaliser("connexion_refusee", "/jetons", identifiant=identifiant[:30], motif=erreur.code)
        raise

    journaliser("connexion", "/jetons", identifiant=compte["identifiant"])
    return jsonify({
        "jeton": creer_jeton(compte["identifiant"]),
        "type": "Bearer",
        "expire_dans": current_app.config["DUREE_JETON_S"],
        "utilisateur": compte,
    }), 201


@bp.get("/utilisateurs")
@role_requis("admin")
def lister_utilisateurs():
    comptes = collection("utilisateurs").find().sort("_id")
    return jsonify({"utilisateurs": [_representer_compte(c) for c in comptes]})


@bp.post("/utilisateurs")
@role_requis("admin")
def creer_utilisateur():
    champs = valider_utilisateur(corps_json())
    compte = nouveau_compte(champs["identifiant"], champs["mot_de_passe"], champs["role"])
    try:
        # L'identifiant est l'_id du document : MongoDB refuse lui-même un doublon.
        collection("utilisateurs").insert_one(compte)
    except DuplicateKeyError:
        raise ErreurAPI(409, "utilisateur_deja_present", "Cet identifiant est déjà pris.") from None

    journaliser("creation", f"/utilisateurs/{compte['_id']}", role=compte["role"])
    reponse = jsonify(_representer_compte(compte))
    reponse.status_code = 201
    reponse.headers["Location"] = url_for("comptes.lister_utilisateurs") + "/" + compte["_id"]
    return reponse


@bp.put("/utilisateurs/<identifiant>")
@role_requis("admin")
def modifier_utilisateur(identifiant):
    champs = valider_utilisateur(corps_json(), creation=False)
    compte = _compte_ou_404(identifiant)
    modifications = {"role": champs.get("role", compte["role"])}
    if modifications["role"] != "admin":
        _refuser_si_dernier_admin(compte)
    if "mot_de_passe" in champs:
        modifications.update(hachage=hacher(champs["mot_de_passe"]), echecs=0, bloque_jusqu_a=0)
    collection("utilisateurs").update_one({"_id": identifiant}, {"$set": modifications})

    journaliser("modification", f"/utilisateurs/{identifiant}", role=modifications["role"])
    return jsonify(_representer_compte({**compte, **modifications}))


@bp.delete("/utilisateurs/<identifiant>")
@role_requis("admin")
def supprimer_utilisateur(identifiant):
    compte = _compte_ou_404(identifiant)
    if identifiant == utilisateur_courant()["identifiant"]:
        raise ErreurAPI(409, "suppression_de_soi", "On ne supprime pas son propre compte.")
    _refuser_si_dernier_admin(compte)
    collection("utilisateurs").delete_one({"_id": identifiant})

    journaliser("suppression", f"/utilisateurs/{identifiant}")
    return "", 204


@bp.get("/journal")
@role_requis("admin")
def consulter_journal():
    try:
        limite = min(max(int(request.args.get("limite", 100)), 1), 500)
    except ValueError:
        raise ErreurAPI(400, "limite_invalide", "limite doit être un nombre entier.") from None
    return jsonify({"operations": lire_journal(limite)})
