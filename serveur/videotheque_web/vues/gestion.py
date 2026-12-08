"""Pages de gestion (rôle gestionnaire) : films, exemplaires, prêts.

Chaque formulaire est traduit en JSON, envoyé à l'API, puis la réponse de l'API
décide de la suite : succès, erreurs de saisie à afficher, ou conflit.
La validation fait autorité dans l'API ; le site se contente d'afficher ses
messages à côté des champs.
"""

import uuid
from datetime import date, timedelta

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for

from ..client_api import appeler_api
from ..securite import connexion_requise, identifiant_valide

bp = Blueprint("gestion", __name__)


# ------------------------------------------------------------- utilitaires

def _entier_ou_texte(valeur):
    """« 1994 » -> 1994. Une saisie non numérique est transmise telle quelle :
    c'est l'API qui dira qu'un nombre était attendu."""
    valeur = (valeur or "").strip()
    if not valeur:
        return None
    return int(valeur) if valeur.isdigit() else valeur


def _film_depuis_formulaire(formulaire):
    """Traduit les champs du formulaire HTML en l'objet JSON « film » attendu par l'API."""
    realisateur = None
    nom = formulaire.get("realisateur_nom", "").strip()
    prenom = formulaire.get("realisateur_prenom", "").strip()
    if nom or prenom:
        realisateur = {"nom": nom, "prenom": prenom}

    acteurs = [
        {"nom": nom.strip(), "prenom": prenom.strip()}
        for prenom, nom in zip(formulaire.getlist("acteur_prenom"), formulaire.getlist("acteur_nom"), strict=False)
        if nom.strip() or prenom.strip()
    ]
    return {
        "titre": formulaire.get("titre", "").strip(),
        "annee": _entier_ou_texte(formulaire.get("annee")),
        "realisateur": realisateur,
        "acteurs": acteurs,
        "genres": [g.strip() for g in formulaire.get("genres", "").split(",") if g.strip()],
        "synopsis": formulaire.get("synopsis", "").strip(),
        "duree_min": _entier_ou_texte(formulaire.get("duree_min")),
        "affiche_url": formulaire.get("affiche_url", "").strip() or None,
    }


def _exemplaire_depuis_formulaire(formulaire):
    return {
        "support": formulaire.get("support") or None,
        "emplacement": formulaire.get("emplacement", "").strip(),
        "etat": formulaire.get("etat") or None,
        "note": formulaire.get("note", "").strip(),
    }


def _chemin(id_film, id_exemplaire=None, suite=""):
    """Adresse de la ressource sur l'API, construite avec des identifiants contrôlés."""
    chemin = f"/films/{identifiant_valide(id_film)}"
    if id_exemplaire is not None:
        chemin += f"/exemplaires/{identifiant_valide(id_exemplaire)}"
    return chemin + suite


def _lire_film(id_film):
    reponse = appeler_api("GET", _chemin(id_film))
    return reponse.donnees, reponse.version


def _exemplaire_ou_404(film, id_exemplaire):
    for exemplaire in film["exemplaires"]:
        if exemplaire["id"] == id_exemplaire:
            return exemplaire
    abort(404)


def _nouvelle_cle():
    """Clé d'idempotence glissée dans le formulaire : un double-clic envoie deux
    fois la même clé, et l'API ne crée la ressource qu'une fois."""
    return uuid.uuid4().hex


def _afficher_formulaire_film(film, statut=200, **contexte):
    contexte.setdefault("erreurs", {})
    return render_template("films/formulaire.html", film=film, cle=_nouvelle_cle(), **contexte), statut


def _differences(actuel, saisie):
    """Champs qui diffèrent entre la version actuelle du film et la saisie de l'utilisateur."""
    def personne(p):
        return f"{p.get('prenom', '')} {p.get('nom', '')}".strip() if p else ""

    def texte(film):
        return {
            "Titre": film.get("titre") or "",
            "Année": str(film.get("annee") or ""),
            "Réalisateur": personne(film.get("realisateur")),
            "Acteurs": ", ".join(personne(a) for a in film.get("acteurs") or []),
            "Genres": ", ".join(g.lower() for g in film.get("genres") or []),
            "Durée (min)": str(film.get("duree_min") or ""),
            "Synopsis": film.get("synopsis") or "",
            "Affiche": film.get("affiche_url") or "",
        }

    avant, apres = texte(actuel), texte(saisie)
    return [(champ, avant[champ], apres[champ]) for champ in avant if avant[champ] != apres[champ]]


# ------------------------------------------------------------------- films

@bp.route("/films/nouveau", methods=["GET", "POST"])
@connexion_requise("gestionnaire")
def nouveau_film():
    if request.method == "GET":
        return _afficher_formulaire_film({}, creation=True)

    film = _film_depuis_formulaire(request.form)
    reponse = appeler_api("POST", "/films", corps=film,
                          cle_idempotence=request.form.get("cle_idempotence"))
    if reponse.statut == 201:
        flash(f"« {reponse.donnees['titre']} » a été ajouté à la vidéothèque.", "succes")
        return redirect(url_for("catalogue.detail", id_film=reponse.donnees["id"]))
    if reponse.statut == 409:
        return _afficher_formulaire_film(
            film, 409, creation=True, doublon=reponse.donnees.get("existant"),
            message=reponse.message_erreur,
        )
    return _afficher_formulaire_film(film, 400, creation=True, erreurs=reponse.details,
                                     message=reponse.message_erreur)


@bp.route("/films/<id_film>/modifier", methods=["GET", "POST"])
@connexion_requise("gestionnaire")
def modifier_film(id_film):
    if request.method == "GET":
        film, version = _lire_film(id_film)
        return _afficher_formulaire_film(film, id_film=id_film, version=version)

    saisie = _film_depuis_formulaire(request.form)
    version = request.form.get("version", "")
    reponse = appeler_api("PUT", _chemin(id_film), corps=saisie, version=version)

    if reponse.ok:
        flash("Les modifications ont été enregistrées.", "succes")
        return redirect(url_for("catalogue.detail", id_film=id_film))

    if reponse.statut == 412:
        # Quelqu'un a modifié le film depuis l'ouverture du formulaire. On
        # n'écrase rien : on montre les deux versions et on laisse choisir.
        actuel = reponse.donnees["actuel"]
        return _afficher_formulaire_film(
            saisie, 409, id_film=id_film, version=actuel["version"],
            conflit=actuel, differences=_differences(actuel, saisie),
        )
    if reponse.statut == 409:
        return _afficher_formulaire_film(saisie, 409, id_film=id_film, version=version,
                                         message=reponse.message_erreur)
    return _afficher_formulaire_film(saisie, 400, id_film=id_film, version=version,
                                     erreurs=reponse.details, message=reponse.message_erreur)


@bp.post("/films/<id_film>/supprimer")
@connexion_requise("gestionnaire")
def supprimer_film(id_film):
    reponse = appeler_api("DELETE", _chemin(id_film), version=request.form.get("version", ""))
    if reponse.ok:
        flash("Le film a été supprimé.", "succes")
        return redirect(url_for("catalogue.liste"))
    if reponse.statut == 412:
        flash("Ce film a été modifié entre-temps : vérifiez-le avant de le supprimer.", "erreur")
    else:
        flash(reponse.message_erreur, "erreur")
    return redirect(url_for("catalogue.detail", id_film=id_film))


# ------------------------------------------------------------- exemplaires

def _afficher_formulaire_exemplaire(film, exemplaire, statut=200, **contexte):
    contexte.setdefault("erreurs", {})
    return render_template("exemplaires/formulaire.html", film=film, exemplaire=exemplaire,
                           cle=_nouvelle_cle(), **contexte), statut


@bp.route("/films/<id_film>/exemplaires/nouveau", methods=["GET", "POST"])
@connexion_requise("gestionnaire")
def nouvel_exemplaire(id_film):
    film, _ = _lire_film(id_film)
    if request.method == "GET":
        return _afficher_formulaire_exemplaire(film, {"etat": "bon"}, creation=True)

    exemplaire = _exemplaire_depuis_formulaire(request.form)
    reponse = appeler_api("POST", _chemin(id_film, suite="/exemplaires"), corps=exemplaire,
                          cle_idempotence=request.form.get("cle_idempotence"))
    if reponse.statut == 201:
        flash("L'exemplaire a été ajouté.", "succes")
        return redirect(url_for("catalogue.detail", id_film=id_film))
    return _afficher_formulaire_exemplaire(film, exemplaire, 400, creation=True,
                                           erreurs=reponse.details, message=reponse.message_erreur)


@bp.route("/films/<id_film>/exemplaires/<id_exemplaire>/modifier", methods=["GET", "POST"])
@connexion_requise("gestionnaire")
def modifier_exemplaire(id_film, id_exemplaire):
    film, _ = _lire_film(id_film)
    actuel = _exemplaire_ou_404(film, id_exemplaire)
    if request.method == "GET":
        return _afficher_formulaire_exemplaire(film, actuel)

    exemplaire = _exemplaire_depuis_formulaire(request.form)
    reponse = appeler_api("PUT", _chemin(id_film, id_exemplaire), corps=exemplaire)
    if reponse.ok:
        flash("L'exemplaire a été modifié.", "succes")
        return redirect(url_for("catalogue.detail", id_film=id_film))
    exemplaire["id"] = id_exemplaire
    return _afficher_formulaire_exemplaire(
        film, exemplaire, 409 if reponse.statut == 409 else 400,
        erreurs=reponse.details, message=reponse.message_erreur,
    )


@bp.post("/films/<id_film>/exemplaires/<id_exemplaire>/supprimer")
@connexion_requise("gestionnaire")
def supprimer_exemplaire(id_film, id_exemplaire):
    reponse = appeler_api("DELETE", _chemin(id_film, id_exemplaire))
    if reponse.ok:
        flash("L'exemplaire a été supprimé.", "succes")
    else:
        flash(reponse.message_erreur, "erreur")
    return redirect(url_for("catalogue.detail", id_film=id_film))


# -------------------------------------------------------------------- prêts

@bp.route("/films/<id_film>/exemplaires/<id_exemplaire>/preter", methods=["GET", "POST"])
@connexion_requise("gestionnaire")
def preter(id_film, id_exemplaire):
    film, _ = _lire_film(id_film)
    exemplaire = _exemplaire_ou_404(film, id_exemplaire)
    retour_propose = (date.today() + timedelta(days=14)).isoformat()

    def afficher(pret, statut=200, **contexte):
        contexte.setdefault("erreurs", {})
        return render_template("prets/formulaire.html", film=film, exemplaire=exemplaire,
                               pret=pret, **contexte), statut

    if request.method == "GET":
        return afficher({"retour_prevu": retour_propose})

    pret = {
        "emprunteur": request.form.get("emprunteur", "").strip(),
        "retour_prevu": request.form.get("retour_prevu", "").strip() or None,
    }
    reponse = appeler_api("PUT", _chemin(id_film, id_exemplaire, "/pret"), corps=pret)
    if reponse.ok:
        flash(f"Exemplaire prêté à {reponse.donnees['emprunteur']}.", "succes")
        return redirect(url_for("catalogue.detail", id_film=id_film))
    if reponse.statut == 409:
        flash(reponse.message_erreur, "erreur")
        return redirect(url_for("catalogue.detail", id_film=id_film))
    return afficher(pret, 400, erreurs=reponse.details, message=reponse.message_erreur)


@bp.post("/films/<id_film>/exemplaires/<id_exemplaire>/rendre")
@connexion_requise("gestionnaire")
def rendre(id_film, id_exemplaire):
    # Ici un 404 de l'API ne veut pas dire « page introuvable » mais « rien à
    # rendre » : le retour a déjà été enregistré (par un collègue, ou par un
    # ré-essai de cette même requête).
    reponse = appeler_api("DELETE", _chemin(id_film, id_exemplaire, "/pret"),
                          introuvable_admis=True)
    if reponse.ok:
        flash("Le retour a été enregistré.", "succes")
    elif reponse.statut == 404:
        flash("Cet exemplaire n'était plus en prêt : le retour avait déjà été enregistré.", "info")
    else:
        flash(reponse.message_erreur, "erreur")

    if request.form.get("depuis") == "prets":
        return redirect(url_for("gestion.prets"))
    return redirect(url_for("catalogue.detail", id_film=id_film))


@bp.get("/prets")
@connexion_requise("gestionnaire")
def prets():
    reponse = appeler_api("GET", "/prets")
    return render_template("prets/liste.html", prets=reponse.donnees["prets"])
