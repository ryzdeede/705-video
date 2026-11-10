"""Connexion et déconnexion.

Le site ne vérifie aucun mot de passe lui-même : il le transmet à l'API, qui
répond par un jeton. Le jeton est rangé dans la session (cookie signé,
inaccessible à JavaScript) et rejoué à chaque appel de l'API.
"""

from flask import Blueprint, current_app, flash, g, redirect, render_template, request, session, url_for

from ..securite import destination_sure

bp = Blueprint("compte", __name__)


@bp.route("/connexion", methods=["GET", "POST"])
def connexion():
    suivant = destination_sure(request.values.get("suivant"))
    if request.method == "GET":
        return render_template("compte/connexion.html", suivant=suivant)

    identifiant = request.form.get("identifiant", "").strip()
    # Appel direct du client : ici un 401 signifie « mauvais mot de passe »,
    # pas « session expirée ».
    reponse = current_app.extensions["client_api"].requete(
        "POST", "/jetons", id_requete=g.id_requete,
        corps={"identifiant": identifiant, "mot_de_passe": request.form.get("mot_de_passe", "")},
    )

    if reponse.statut == 201:
        # On repart d'une session vide : un identifiant de session connu avant
        # la connexion ne doit pas survivre à l'authentification.
        session.clear()
        session.permanent = True
        session["utilisateur"] = reponse.donnees["utilisateur"]
        session["jeton"] = reponse.donnees["jeton"]
        flash(f"Bienvenue, {reponse.donnees['utilisateur']['identifiant']}.", "succes")
        return redirect(suivant or url_for("catalogue.accueil"))

    if reponse.statut == 429:
        minutes = int(reponse.entetes.get("Retry-After", 60)) // 60 + 1
        message = f"Trop de tentatives : compte bloqué, réessayez dans {minutes} min."
    elif reponse.statut in (400, 401):
        message = "Identifiant ou mot de passe incorrect."
    else:
        message = "La connexion est momentanément impossible."
    return render_template("compte/connexion.html", suivant=suivant, message=message,
                           identifiant=identifiant), 401


@bp.post("/deconnexion")
def deconnexion():
    session.clear()
    flash("Vous êtes déconnecté.", "info")
    return redirect(url_for("catalogue.accueil"))
