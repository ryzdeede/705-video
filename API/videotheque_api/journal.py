"""Journal des opérations (cours, chap. IV : « journalisation côté serveur »).

Chaque écriture est consignée sur une ligne JSON : qui, quand, quoi, et
l'identifiant de la requête (pour suivre une action du site jusqu'à l'API).
Le fichier ne fait que grandir par ajout en fin : on n'y réécrit jamais rien.
"""

import json
import os

from flask import current_app, g

from .outils import maintenant_iso


def _chemin():
    return os.path.join(current_app.config["REPERTOIRE_DONNEES"], "journal.jsonl")


def journaliser(operation, ressource, **details):
    utilisateur = g.get("utilisateur")
    ligne = {
        "date": maintenant_iso(),
        "utilisateur": utilisateur["identifiant"] if utilisateur else None,
        "operation": operation,
        "ressource": ressource,
        "id_requete": g.get("id_requete"),
        **details,
    }
    # Une ligne courte écrite en mode ajout : pas de mélange entre processus.
    with open(_chemin(), "a", encoding="utf-8") as fichier:
        fichier.write(json.dumps(ligne, ensure_ascii=False) + "\n")


def lire_journal(limite):
    """Les dernières opérations, de la plus récente à la plus ancienne."""
    try:
        with open(_chemin(), encoding="utf-8") as fichier:
            lignes = fichier.readlines()
    except FileNotFoundError:
        return []
    return [json.loads(ligne) for ligne in reversed(lignes[-limite:])]
