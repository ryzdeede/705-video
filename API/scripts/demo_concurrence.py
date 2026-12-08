#!/usr/bin/env python3
"""Démonstration : pourquoi chaque écriture vérifie le numéro de version.

Huit processus (comme les workers gunicorn) ajoutent chacun 50 fois 1 à un
compteur rangé dans un document MongoDB : lire le document, ajouter 1, le
réécrire. Le total attendu est 400.

  * sans contrôle : deux processus lisent la même valeur et la réécrivent
    chacun ; l'un efface le travail de l'autre (mises à jour perdues) ;
  * avec contrôle : la réécriture exige que la version n'ait pas changé
    depuis la lecture (filtre {_id, version}) ; sinon on relit et on recommence.
    C'est ce que fait l'API (videotheque_api/base.py, modifier_document).

Le compteur est rangé dans une collection jetable, supprimée à la fin.

    docker compose exec api python scripts/demo_concurrence.py     (ou : make concurrence)
"""

import multiprocessing
import os
import sys

import pymongo

PROCESSUS = 8
AJOUTS = 50
COLLECTION = "demo_concurrence"


def collection():
    client = pymongo.MongoClient(os.environ["MONGO_URL"])
    return client[os.environ.get("MONGO_BASE", "videotheque")][COLLECTION]


def travailler(avec_controle):
    compteurs = collection()
    for _ in range(AJOUTS):
        while True:
            document = compteurs.find_one({"_id": "compteur"})
            filtre = {"_id": "compteur"}
            if avec_controle:
                filtre["version"] = document["version"]
            nouveau = {"valeur": document["valeur"] + 1, "version": document["version"] + 1}
            if compteurs.replace_one(filtre, nouveau).matched_count == 1:
                break  # écrit ; sinon, quelqu'un est passé avant nous : on relit


def essai(avec_controle):
    compteurs = collection()
    compteurs.replace_one({"_id": "compteur"}, {"valeur": 0, "version": 0}, upsert=True)
    contexte = multiprocessing.get_context("spawn")
    processus = [contexte.Process(target=travailler, args=(avec_controle,)) for _ in range(PROCESSUS)]
    for p in processus:
        p.start()
    for p in processus:
        p.join()
    return compteurs.find_one({"_id": "compteur"})["valeur"]


def main():
    if "MONGO_URL" not in os.environ:
        sys.exit("MONGO_URL absente : lancez ce script dans le conteneur de l'API.")
    attendu = PROCESSUS * AJOUTS
    try:
        print(f"{PROCESSUS} processus ajoutent chacun {AJOUTS} fois 1 au même document.")
        print(f"  sans contrôle de version : {essai(False)} / {attendu}   <- mises à jour perdues")
        print(f"  avec contrôle de version : {essai(True)} / {attendu}")
    finally:
        collection().drop()


if __name__ == "__main__":
    main()
