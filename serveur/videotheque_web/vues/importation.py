"""Importer un film depuis Internet (rôle gestionnaire).

    /films/importer?q=<titre>    cherche le titre et montre les films trouvés
    /films/importer/<ref>        formulaire « Ajouter un film » rempli avec la fiche choisie

Aucune donnée n'est enregistrée ici : la fiche remplie est le formulaire de
création habituel, qui part vers l'API (POST /films) quand le gestionnaire
l'envoie. Les appels externes sont dans sources_externes.py.
"""

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for

from .. import sources_externes
from ..securite import connexion_requise
from .gestion import _afficher_formulaire_film

bp = Blueprint("importation", __name__)


@bp.get("/films/importer")
@connexion_requise("gestionnaire")
def chercher():
    source = sources_externes.source_active()
    titre = request.args.get("q", "").strip()
    resultats = None
    if titre:
        try:
            resultats = source.chercher(titre)
        except sources_externes.SourceIndisponible:
            flash(f"{source.nom} ne répond pas : réessayez, ou remplissez la fiche à la main.", "erreur")
    return render_template("films/importer.html", source=source.nom, titre=titre, resultats=resultats)


@bp.get("/films/importer/<ref>")
@connexion_requise("gestionnaire")
def remplir(ref):
    source = sources_externes.source_active()
    try:
        film = source.fiche(ref)
    except sources_externes.SourceIndisponible:
        flash(f"{source.nom} ne répond pas : remplissez la fiche à la main.", "erreur")
        return redirect(url_for("gestion.nouveau_film"))
    if film is None:
        abort(404)
    flash(f"Fiche remplie depuis {source.nom} : relisez-la avant de l'enregistrer.", "info")
    return _afficher_formulaire_film(film, creation=True)
