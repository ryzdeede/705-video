"""Pages d'administration (rôle admin) : comptes et journal des opérations."""

import re

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for

from ..client_api import appeler_api
from ..securite import connexion_requise

bp = Blueprint("admin", __name__, url_prefix="/admin")

MODELE_IDENTIFIANT = re.compile(r"^[a-z0-9._-]{3,30}$")


def _page_utilisateurs(statut=200, **contexte):
    comptes = appeler_api("GET", "/utilisateurs").donnees["utilisateurs"]
    contexte.setdefault("erreurs", {})
    contexte.setdefault("saisie", {})
    return render_template("admin/utilisateurs.html", comptes=comptes, **contexte), statut


@bp.route("/utilisateurs", methods=["GET", "POST"])
@connexion_requise("admin")
def utilisateurs():
    if request.method == "GET":
        return _page_utilisateurs()

    saisie = {
        "identifiant": request.form.get("identifiant", "").strip(),
        "mot_de_passe": request.form.get("mot_de_passe", ""),
        "role": request.form.get("role") or None,
    }
    reponse = appeler_api("POST", "/utilisateurs", corps=saisie)
    if reponse.statut == 201:
        flash(f"Le compte « {saisie['identifiant']} » a été créé.", "succes")
        return redirect(url_for("admin.utilisateurs"))
    saisie.pop("mot_de_passe")  # on ne réaffiche jamais un mot de passe
    return _page_utilisateurs(409 if reponse.statut == 409 else 400, saisie=saisie,
                              erreurs=reponse.details, message=reponse.message_erreur)


@bp.post("/utilisateurs/<identifiant>/supprimer")
@connexion_requise("admin")
def supprimer_utilisateur(identifiant):
    if not MODELE_IDENTIFIANT.match(identifiant):
        abort(404)
    reponse = appeler_api("DELETE", f"/utilisateurs/{identifiant}")
    if reponse.ok:
        flash(f"Le compte « {identifiant} » a été supprimé.", "succes")
    else:
        flash(reponse.message_erreur, "erreur")
    return redirect(url_for("admin.utilisateurs"))


@bp.get("/journal")
@connexion_requise("admin")
def journal():
    operations = appeler_api("GET", "/journal", params={"limite": 200}).donnees["operations"]
    return render_template("admin/journal.html", operations=operations)
