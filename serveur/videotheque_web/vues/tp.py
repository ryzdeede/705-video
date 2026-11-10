"""Pages de test du conteneur demandées par le sujet (« Création et test des conteneurs Flask »).

  1. /tp/simple       une page HTML simple ;
  2. /tp/formulaire   un formulaire, traité par /tp/traitement en Python + Jinja ;
  3. /tp/videotheque  un gabarit Jinja alimenté par un fichier JSON.

Ces pages valident l'image Docker (Python, Flask, arborescence, volume partagé).
Elles sont indépendantes de l'application : le fichier JSON lu ici est un simple
fichier d'essai. Les vraies données de la vidéothèque ne sont jamais lues
directement par le site, seulement à travers l'API.
"""

import json
from pathlib import Path

from flask import Blueprint, render_template, request

bp = Blueprint("tp", __name__, url_prefix="/tp")

FICHIER_ESSAI = Path(__file__).resolve().parent.parent.parent / "donnees_tp" / "video.json"


@bp.get("/")
def sommaire():
    return render_template("tp/sommaire.html")


@bp.get("/simple")
def simple():
    return render_template("tp/simple.html")


@bp.get("/formulaire")
def formulaire():
    return render_template("tp/formulaire.html")


@bp.post("/traitement")
def traitement():
    return render_template(
        "tp/traitement.html",
        prenom=request.form.get("prenom", "").strip(),
        nom=request.form.get("nom", "").strip(),
        film=request.form.get("film", "").strip(),
    )


@bp.get("/videotheque")
def videotheque():
    with open(FICHIER_ESSAI, encoding="utf-8") as fichier:
        donnees = json.load(fichier)
    return render_template("tp/videotheque.html", films=donnees["films"])
