"""Ressources « jetons », « utilisateurs » et « journal » de l'API REST.

    POST   /jetons                       se connecter : échange identifiant + mot de passe contre un jeton
    GET    /utilisateurs                 lister les comptes            (admin)
    POST   /utilisateurs                 créer un compte               (admin)
    PUT    /utilisateurs/<identifiant>   changer rôle / mot de passe   (admin)
    DELETE /utilisateurs/<identifiant>   supprimer un compte           (admin)
    GET    /journal                      dernières opérations          (admin)
"""

from flask import Blueprint, current_app, jsonify, request, url_for

from .erreurs import ErreurAPI
from .journal import journaliser, lire_journal
from .outils import corps_json, stockage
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
        "identifiant": compte["identifiant"],
        "role": compte["role"],
        "cree_le": compte["cree_le"],
    }


def _compte_ou_404(donnees, identifiant):
    compte = trouver_compte(donnees, identifiant)
    if compte is None:
        raise ErreurAPI(404, "utilisateur_introuvable", "Ce compte n'existe pas.")
    return compte


def _nombre_admins(donnees):
    return sum(1 for compte in donnees["utilisateurs"] if compte["role"] == "admin")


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
    comptes = stockage("utilisateurs").lire()["utilisateurs"]
    return jsonify({"utilisateurs": [_representer_compte(c) for c in comptes]})


@bp.post("/utilisateurs")
@role_requis("admin")
def creer_utilisateur():
    champs = valider_utilisateur(corps_json())
    with stockage("utilisateurs").transaction() as donnees:
        if trouver_compte(donnees, champs["identifiant"]):
            raise ErreurAPI(409, "utilisateur_deja_present", "Cet identifiant est déjà pris.")
        compte = nouveau_compte(champs["identifiant"], champs["mot_de_passe"], champs["role"])
        donnees["utilisateurs"].append(compte)

    journaliser("creation", f"/utilisateurs/{compte['identifiant']}", role=compte["role"])
    reponse = jsonify(_representer_compte(compte))
    reponse.status_code = 201
    reponse.headers["Location"] = url_for("comptes.lister_utilisateurs") + "/" + compte["identifiant"]
    return reponse


@bp.put("/utilisateurs/<identifiant>")
@role_requis("admin")
def modifier_utilisateur(identifiant):
    champs = valider_utilisateur(corps_json(), creation=False)
    with stockage("utilisateurs").transaction() as donnees:
        compte = _compte_ou_404(donnees, identifiant)
        nouveau_role = champs.get("role", compte["role"])
        if compte["role"] == "admin" and nouveau_role != "admin" and _nombre_admins(donnees) == 1:
            raise ErreurAPI(409, "dernier_admin", "Il doit rester au moins un administrateur.")
        compte["role"] = nouveau_role
        if "mot_de_passe" in champs:
            compte["hachage"] = hacher(champs["mot_de_passe"])
            compte["echecs"] = 0
            compte["bloque_jusqu_a"] = 0

    journaliser("modification", f"/utilisateurs/{identifiant}", role=compte["role"])
    return jsonify(_representer_compte(compte))


@bp.delete("/utilisateurs/<identifiant>")
@role_requis("admin")
def supprimer_utilisateur(identifiant):
    with stockage("utilisateurs").transaction() as donnees:
        compte = _compte_ou_404(donnees, identifiant)
        if identifiant == utilisateur_courant()["identifiant"]:
            raise ErreurAPI(409, "suppression_de_soi", "On ne supprime pas son propre compte.")
        if compte["role"] == "admin" and _nombre_admins(donnees) == 1:
            raise ErreurAPI(409, "dernier_admin", "Il doit rester au moins un administrateur.")
        donnees["utilisateurs"].remove(compte)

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
