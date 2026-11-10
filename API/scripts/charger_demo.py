#!/usr/bin/env python3
"""Remplit la vidéothèque avec un jeu de démonstration, en passant par l'API.

Le script est un client de l'API comme un autre : il se connecte, puis crée
chaque film avec POST /films. Il ne touche jamais au fichier JSON lui-même.
On peut le relancer sans risque : un film déjà présent est refusé par l'API
(409) et simplement ignoré.

Exemples :
    python scripts/charger_demo.py
    python scripts/charger_demo.py --url http://127.0.0.1:5000/api/v1 --avec-prets
"""

import argparse
import json
import os
import sys
from datetime import date, timedelta
from pathlib import Path

import requests

DELAI = 10
JEU_PAR_DEFAUT = Path(__file__).resolve().parent.parent / "jeu_demo" / "films.json"
PRETS_DE_DEMO = [("Pulp Fiction", "bluray", "Bruno Martin"), ("Ran", "dvd", "Chloé Durand")]


def main():
    analyseur = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    analyseur.add_argument("--url", default=os.environ.get("API_URL", "http://127.0.0.1:5000/api/v1"))
    analyseur.add_argument("--identifiant", default=os.environ.get("ADMIN_IDENTIFIANT", "admin"))
    analyseur.add_argument("--mot-de-passe", default=os.environ.get("ADMIN_MOT_DE_PASSE"))
    analyseur.add_argument("--fichier", default=str(JEU_PAR_DEFAUT))
    analyseur.add_argument("--avec-prets", action="store_true",
                           help="enregistre aussi deux prêts, pour avoir quelque chose à montrer")
    options = analyseur.parse_args()

    if not options.mot_de_passe:
        sys.exit("Mot de passe absent : utilisez --mot-de-passe ou la variable ADMIN_MOT_DE_PASSE.")

    url = options.url.rstrip("/")
    reponse = requests.post(
        f"{url}/jetons", timeout=DELAI,
        json={"identifiant": options.identifiant, "mot_de_passe": options.mot_de_passe},
    )
    if reponse.status_code != 201:
        sys.exit(f"Connexion refusée ({reponse.status_code}) : {reponse.text}")
    entetes = {"Authorization": "Bearer " + reponse.json()["jeton"]}

    with open(options.fichier, encoding="utf-8") as fichier:
        films = json.load(fichier)["films"]

    crees = {}
    for film in films:
        reponse = requests.post(f"{url}/films", json=film, headers=entetes, timeout=DELAI)
        if reponse.status_code == 201:
            crees[film["titre"]] = reponse.json()
            print(f"  ajouté        {film['titre']} ({film['annee']})")
        elif reponse.status_code == 409:
            print(f"  déjà présent  {film['titre']} ({film['annee']})")
        else:
            sys.exit(f"Échec pour « {film['titre']} » ({reponse.status_code}) : {reponse.text}")

    if options.avec_prets:
        retour = (date.today() + timedelta(days=14)).isoformat()
        for titre, support, emprunteur in PRETS_DE_DEMO:
            film = crees.get(titre)
            exemplaire = next(
                (e for e in (film or {}).get("exemplaires", []) if e["support"] == support), None
            )
            if exemplaire is None:
                continue
            reponse = requests.put(
                f"{url}/films/{film['id']}/exemplaires/{exemplaire['id']}/pret",
                json={"emprunteur": emprunteur, "retour_prevu": retour},
                headers=entetes, timeout=DELAI,
            )
            print(f"  prêt          {titre} ({support}) à {emprunteur} : {reponse.status_code}")

    print(f"{len(crees)} film(s) ajouté(s) sur {len(films)}.")


if __name__ == "__main__":
    main()
