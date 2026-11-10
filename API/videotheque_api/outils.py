"""Petites fonctions utilitaires partagées par les modules de l'API."""

import secrets
import unicodedata
from datetime import datetime, timezone

from flask import current_app, request

from .erreurs import ErreurAPI


def maintenant_iso():
    """Date et heure courantes en UTC, au format ISO 8601 (ex. 2026-11-10T09:00:00+00:00)."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sans_accents(texte):
    """« Amélie » -> « amelie » : sert à comparer et chercher sans tenir compte
    des accents ni de la casse (cours, chap. II : pièges de l'encodage)."""
    decompose = unicodedata.normalize("NFD", texte)
    return "".join(c for c in decompose if unicodedata.category(c) != "Mn").casefold()


def nouvel_identifiant(prefixe, deja_pris):
    """Identifiant court et imprévisible, généré par le serveur (jamais par le client)."""
    while True:
        identifiant = prefixe + secrets.token_hex(4)
        if identifiant not in deja_pris:
            return identifiant


def stockage(nom):
    return current_app.extensions["stockages"][nom]


def corps_json():
    """Corps de la requête, qui doit être du JSON (échanges inter-tiers en JSON)."""
    if not request.is_json:
        raise ErreurAPI(415, "json_attendu", "Le corps doit être envoyé en application/json.")
    corps = request.get_json(silent=True)
    if corps is None:
        raise ErreurAPI(400, "json_invalide", "Le corps de la requête n'est pas du JSON valide.")
    return corps
