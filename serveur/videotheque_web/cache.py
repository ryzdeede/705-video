"""Copie de secours du catalogue, pour le mode dégradé.

Quand l'API ne répond plus, le site reste consultable en lecture seule à partir
de la dernière liste de films reçue. Ce n'est pas un second stockage : la copie
n'est jamais utilisée tant que l'API répond, et rien n'y est modifié.

Le fichier est dans un répertoire temporaire propre au conteneur, partagé par
tous les workers du site.
"""

import json
import os
import tempfile
from datetime import datetime, timezone

from flask import current_app

CHAMPS_PUBLICS_EXEMPLAIRE = ("id", "support", "etat", "disponible")


def _chemin():
    return os.path.join(current_app.config["REPERTOIRE_CACHE"], "catalogue_secours.json")


def enregistrer(films):
    """Mémorise le catalogue dans sa version publique.

    La liste peut avoir été demandée par un gestionnaire et contenir des noms
    d'emprunteurs : on ne garde que ce qu'un visiteur anonyme a le droit de voir,
    car la copie sera servie à tout le monde.
    """
    publics = []
    for film in films:
        public = {cle: valeur for cle, valeur in film.items() if cle != "modifie_par"}
        public["exemplaires"] = [
            {champ: exemplaire[champ] for champ in CHAMPS_PUBLICS_EXEMPLAIRE}
            for exemplaire in film["exemplaires"]
        ]
        publics.append(public)

    contenu = {
        "enregistre_le": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "films": publics,
    }
    try:
        # Écriture atomique (temporaire puis renommage), comme dans l'API.
        descripteur, temporaire = tempfile.mkstemp(dir=os.path.dirname(_chemin()), prefix=".tmp-")
        with os.fdopen(descripteur, "w", encoding="utf-8") as fichier:
            json.dump(contenu, fichier, ensure_ascii=False)
        os.replace(temporaire, _chemin())
    except OSError:
        # La copie de secours est un confort : son échec ne doit jamais casser une page.
        current_app.logger.warning("copie de secours du catalogue non enregistrée")


def lire():
    """Renvoie {"enregistre_le", "films"}, ou None s'il n'y a pas de copie."""
    try:
        with open(_chemin(), encoding="utf-8") as fichier:
            return json.load(fichier)
    except (OSError, ValueError):
        return None
