"""Ressource « statistiques » : la vidéothèque en chiffres.

    GET /statistiques     chiffres calculés sur tout le catalogue

Les chiffres sont calculés ici, dans le tiers données, et non par le site :
c'est l'API qui a tout le catalogue sous la main, et le site n'a pas à
télécharger tous les films pour les compter.

La réponse ne contient que des totaux, jamais de nom d'emprunteur ni
d'emplacement : elle est donc lisible sans être connecté.
"""

from collections import Counter
from datetime import date

from flask import Blueprint, jsonify

from .base import collection
from .validation import SUPPORTS

bp = Blueprint("statistiques", __name__)

NOMBRE_GENRES = 10


@bp.get("/statistiques")
def statistiques():
    # Projection : seuls les champs utiles aux calculs sont lus.
    films = list(collection("films").find({}, {
        "genres": 1, "annee": 1, "duree_min": 1, "exemplaires.support": 1, "exemplaires.pret": 1,
    }))
    exemplaires = [e for film in films for e in film["exemplaires"]]
    prets = [e["pret"] for e in exemplaires if e["pret"] is not None]
    aujourd_hui = date.today().isoformat()

    genres = Counter(genre for film in films for genre in film["genres"])
    decennies = Counter(film["annee"] // 10 * 10 for film in films)
    durees = [film["duree_min"] for film in films if film["duree_min"]]
    annees = [film["annee"] for film in films]

    return jsonify({
        "films": len(films),
        "exemplaires": len(exemplaires),
        # Tous les supports, même absents, pour que le site affiche toujours la même liste.
        "par_support": {s: sum(1 for e in exemplaires if e["support"] == s) for s in SUPPORTS},
        "prets_en_cours": len(prets),
        "retards": sum(1 for p in prets if p.get("retour_prevu") and p["retour_prevu"] < aujourd_hui),
        "films_sans_exemplaire": sum(1 for film in films if not film["exemplaires"]),
        # Les genres les plus représentés d'abord ; à égalité, par ordre alphabétique.
        "par_genre": [
            {"genre": g, "films": n}
            for g, n in sorted(genres.items(), key=lambda gn: (-gn[1], gn[0]))[:NOMBRE_GENRES]
        ],
        "par_decennie": [{"decennie": d, "films": n} for d, n in sorted(decennies.items())],
        "annee_moyenne": round(sum(annees) / len(annees)) if annees else None,
        "duree_moyenne_min": round(sum(durees) / len(durees)) if durees else None,
    })
