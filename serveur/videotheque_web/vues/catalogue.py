"""Pages publiques : accueil, catalogue, fiche d'un film.

Ce sont les pages qui restent disponibles en mode dégradé : si l'API ne répond
plus, elles s'affichent à partir de la copie de secours, en lecture seule.
"""

from flask import Blueprint, abort, g, render_template, request

from .. import cache
from ..client_api import APIIndisponible, appeler_api
from ..securite import identifiant_valide

bp = Blueprint("catalogue", __name__)

FILTRES = ("q", "genre", "support", "disponible", "tri")


def _catalogue(filtres=None):
    """Liste des films, depuis l'API, ou depuis la copie de secours si elle est en panne."""
    try:
        reponse = appeler_api("GET", "/films", params=filtres)
    except APIIndisponible:
        secours = cache.lire()
        if secours is None:
            raise  # aucune copie : page « service indisponible »
        g.mode_degrade = secours["enregistre_le"]
        films = secours["films"]
        return {"films": films, "total": len(films),
                "genres": sorted({genre for film in films for genre in film["genres"]})}

    if not reponse.ok:
        abort(400, reponse.message_erreur)
    if not filtres:
        cache.enregistrer(reponse.donnees["films"])  # liste complète : on rafraîchit la copie
    return reponse.donnees


@bp.get("/")
def accueil():
    films = _catalogue()["films"]
    exemplaires = [exemplaire for film in films for exemplaire in film["exemplaires"]]
    statistiques = {
        "films": len(films),
        "exemplaires": len(exemplaires),
        "physiques": sum(1 for e in exemplaires if e["support"] != "numerique"),
        "numeriques": sum(1 for e in exemplaires if e["support"] == "numerique"),
        "prets": sum(1 for e in exemplaires if not e["disponible"]),
    }
    recents = sorted(films, key=lambda film: film["cree_le"], reverse=True)[:6]
    return render_template("accueil.html", statistiques=statistiques, recents=recents)


@bp.get("/films")
def liste():
    filtres = {nom: request.args[nom].strip() for nom in FILTRES if request.args.get(nom, "").strip()}
    donnees = _catalogue(filtres)
    return render_template(
        "films/liste.html", films=donnees["films"], total=donnees["total"],
        genres=donnees["genres"], filtres=filtres,
    )


@bp.get("/films/<id_film>")
def detail(id_film):
    identifiant_valide(id_film)
    try:
        reponse = appeler_api("GET", f"/films/{id_film}")
    except APIIndisponible:
        secours = cache.lire()
        film = next((f for f in (secours or {}).get("films", []) if f["id"] == id_film), None)
        if film is None:
            raise
        g.mode_degrade = secours["enregistre_le"]
        return render_template("films/detail.html", film=film)
    return render_template("films/detail.html", film=reponse.donnees)
