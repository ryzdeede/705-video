"""Journal des opérations (cours, chap. IV : « journalisation côté serveur »).

Chaque écriture est consignée dans la collection « journal » : qui, quand,
quoi, et l'identifiant de la requête (pour suivre une action du site jusqu'à
l'API). On n'y fait que des ajouts : aucune route ne modifie ni n'efface une
entrée.
"""

import pymongo
from flask import g

from .base import collection
from .outils import maintenant_iso


def journaliser(operation, ressource, **details):
    utilisateur = g.get("utilisateur")
    collection("journal").insert_one({
        "date": maintenant_iso(),
        "utilisateur": utilisateur["identifiant"] if utilisateur else None,
        "operation": operation,
        "ressource": ressource,
        "id_requete": g.get("id_requete"),
        **details,
    })


def lire_journal(limite):
    """Les dernières opérations, de la plus récente à la plus ancienne."""
    entrees = collection("journal").find(
        {}, {"_id": 0},  # projection : l'_id technique n'est pas renvoyé
        sort=[("date", pymongo.DESCENDING), ("_id", pymongo.DESCENDING)], limit=limite,
    )
    return list(entrees)
