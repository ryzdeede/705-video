#!/usr/bin/env python3
"""Démonstration : à quoi sert le verrou du stockage JSON ?

Huit processus incrémentent chacun 50 fois le même compteur dans un fichier
JSON (lire, ajouter 1, réécrire). Le total attendu est 400.

  * avec le verrou, on obtient toujours 400 ;
  * sans le verrou, des processus lisent la même valeur avant de la réécrire :
    des mises à jour sont perdues et le total est bien plus bas.

C'est exactement la situation de l'API avec plusieurs workers gunicorn.

    python scripts/demo_verrou.py
"""

import fcntl
import multiprocessing
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from videotheque_api.stockage import StockageJSON  # noqa: E402

PROCESSUS = 8
REPETITIONS = 50


def travailler(chemin, avec_verrou):
    if not avec_verrou:
        fcntl.flock = lambda *arguments: None  # on neutralise le verrou dans ce processus
    stockage = StockageJSON(chemin, {"compteur": 0})
    for _ in range(REPETITIONS):
        with stockage.transaction() as donnees:
            donnees["compteur"] += 1


def essai(avec_verrou):
    with tempfile.TemporaryDirectory() as repertoire:
        chemin = os.path.join(repertoire, "compteur.json")
        contexte = multiprocessing.get_context("fork")
        processus = [
            contexte.Process(target=travailler, args=(chemin, avec_verrou))
            for _ in range(PROCESSUS)
        ]
        for p in processus:
            p.start()
        for p in processus:
            p.join()
        return StockageJSON(chemin, {"compteur": 0}).lire()["compteur"]


if __name__ == "__main__":
    attendu = PROCESSUS * REPETITIONS
    print(f"{PROCESSUS} processus x {REPETITIONS} incréments, total attendu : {attendu}")
    print(f"  avec verrou : {essai(True)} / {attendu}")
    print(f"  sans verrou : {essai(False)} / {attendu}   <- mises à jour perdues")
