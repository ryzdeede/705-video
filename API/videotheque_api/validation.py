"""Validation des données reçues par l'API.

Règle de sécurité : l'API ne fait confiance à personne, pas même au tiers
présentation. Tout ce qui arrive est vérifié ici (type, longueur, valeurs
permises) et tout champ inconnu est refusé. C'est aussi ce module qui définit,
de fait, le format JSON des objets du système.
"""

import re
from datetime import date
from urllib.parse import urlparse

from .erreurs import ErreurAPI

SUPPORTS_PHYSIQUES = ("dvd", "bluray", "vhs")
SUPPORTS = SUPPORTS_PHYSIQUES + ("numerique",)
ETATS = ("neuf", "bon", "abime")
ROLES = ("gestionnaire", "admin")

ANNEE_PREMIER_FILM = 1888
MODELE_IDENTIFIANT = re.compile(r"^[a-z0-9._-]{3,30}$")
LONGUEUR_MINI_MOT_DE_PASSE = 10


class Validateur:
    """Parcourt un objet JSON, nettoie les valeurs et accumule les erreurs.

    On accumule au lieu de s'arrêter à la première erreur : le formulaire du
    site peut ainsi afficher tous les problèmes d'un coup.
    """

    def __init__(self, corps, champs_permis, prefixe=""):
        self.erreurs = {}
        self.prefixe = prefixe
        if not isinstance(corps, dict):
            self.erreurs[prefixe.rstrip(".") or "corps"] = "un objet JSON est attendu"
            corps = {}
        self.corps = corps
        for champ in corps:
            if champ not in champs_permis:
                self._erreur(champ, "champ inconnu")

    def _erreur(self, champ, message):
        self.erreurs[self.prefixe + champ] = message

    def texte(self, champ, maxi, obligatoire=False, multiligne=False):
        valeur = self.corps.get(champ)
        if valeur is None or valeur == "":
            if obligatoire:
                self._erreur(champ, "champ obligatoire")
            return None
        if not isinstance(valeur, str):
            self._erreur(champ, "une chaîne de caractères est attendue")
            return None
        # Champ sur une ligne : on ramène toute suite d'espaces à un seul espace.
        valeur = valeur.strip() if multiligne else " ".join(valeur.split())
        if not valeur:
            if obligatoire:
                self._erreur(champ, "champ obligatoire")
            return None
        if len(valeur) > maxi:
            self._erreur(champ, f"{maxi} caractères au maximum")
            return None
        return valeur

    def entier(self, champ, mini, maxi, obligatoire=False):
        valeur = self.corps.get(champ)
        if valeur is None:
            if obligatoire:
                self._erreur(champ, "champ obligatoire")
            return None
        # type(...) is int : en Python True est aussi un int, on le refuse.
        if type(valeur) is not int:
            self._erreur(champ, "un nombre entier est attendu")
            return None
        if not mini <= valeur <= maxi:
            self._erreur(champ, f"doit être compris entre {mini} et {maxi}")
            return None
        return valeur

    def choix(self, champ, valeurs, obligatoire=False, defaut=None):
        valeur = self.corps.get(champ)
        if valeur is None:
            if obligatoire:
                self._erreur(champ, "champ obligatoire")
            return defaut
        if valeur not in valeurs:
            self._erreur(champ, "valeurs possibles : " + ", ".join(valeurs))
            return defaut
        return valeur

    def liste(self, champ, maxi):
        valeur = self.corps.get(champ)
        if valeur is None:
            return []
        if not isinstance(valeur, list):
            self._erreur(champ, "une liste est attendue")
            return []
        if len(valeur) > maxi:
            self._erreur(champ, f"{maxi} éléments au maximum")
            return []
        return valeur

    def integrer(self, autre):
        """Récupère les erreurs d'un validateur imbriqué (ex. le réalisateur)."""
        self.erreurs.update(autre.erreurs)

    def verifier(self):
        if self.erreurs:
            raise ErreurAPI(
                400, "donnees_invalides", "Les données envoyées sont invalides.",
                details=self.erreurs,
            )


def _valider_personne(corps, prefixe):
    v = Validateur(corps, ("nom", "prenom"), prefixe)
    personne = {
        "nom": v.texte("nom", 100, obligatoire=True),
        "prenom": v.texte("prenom", 100) or "",
    }
    return personne, v


def valider_film(corps, avec_exemplaires=False):
    """Champs descriptifs d'un film (l'œuvre), sans ses exemplaires."""
    champs = ["titre", "annee", "realisateur", "acteurs", "genres",
              "synopsis", "duree_min", "affiche_url"]
    if avec_exemplaires:
        champs.append("exemplaires")
    v = Validateur(corps, champs)

    film = {
        "titre": v.texte("titre", 200, obligatoire=True),
        "annee": v.entier("annee", ANNEE_PREMIER_FILM, date.today().year + 5, obligatoire=True),
        "realisateur": None,
        "acteurs": [],
        "genres": [],
        "synopsis": v.texte("synopsis", 2000, multiligne=True) or "",
        "duree_min": v.entier("duree_min", 1, 1000),
        "affiche_url": v.texte("affiche_url", 500),
    }

    if v.corps.get("realisateur") is not None:
        film["realisateur"], sous_validateur = _valider_personne(v.corps["realisateur"], "realisateur.")
        v.integrer(sous_validateur)

    for rang, acteur in enumerate(v.liste("acteurs", 50)):
        personne, sous_validateur = _valider_personne(acteur, f"acteurs[{rang}].")
        v.integrer(sous_validateur)
        film["acteurs"].append(personne)

    for rang, genre in enumerate(v.liste("genres", 10)):
        if isinstance(genre, str) and 0 < len(genre.strip()) <= 40:
            genre = " ".join(genre.split()).lower()
            if genre not in film["genres"]:
                film["genres"].append(genre)
        else:
            v._erreur(f"genres[{rang}]", "un texte de 40 caractères au maximum est attendu")

    # L'adresse de l'affiche finira dans une balise <img> du site : on n'accepte
    # que du http(s), jamais javascript: ou data:.
    if film["affiche_url"]:
        adresse = urlparse(film["affiche_url"])
        if adresse.scheme not in ("http", "https") or not adresse.netloc:
            v._erreur("affiche_url", "une adresse http(s) est attendue")

    exemplaires = []
    if avec_exemplaires:
        for rang, exemplaire in enumerate(v.liste("exemplaires", 20)):
            ve = _validateur_exemplaire(exemplaire, f"exemplaires[{rang}].")
            exemplaires.append(_lire_exemplaire(ve))
            v.integrer(ve)

    v.verifier()
    return (film, exemplaires) if avec_exemplaires else film


def _validateur_exemplaire(corps, prefixe=""):
    return Validateur(corps, ("support", "emplacement", "etat", "note"), prefixe)


def _lire_exemplaire(v):
    return {
        "support": v.choix("support", SUPPORTS, obligatoire=True),
        "emplacement": v.texte("emplacement", 200, obligatoire=True),
        "etat": v.choix("etat", ETATS, defaut="bon"),
        "note": v.texte("note", 300) or "",
    }


def valider_exemplaire(corps):
    """Un exemplaire : la copie concrète d'un film (un disque, un fichier)."""
    v = _validateur_exemplaire(corps)
    exemplaire = _lire_exemplaire(v)
    v.verifier()
    return exemplaire


def valider_pret(corps):
    v = Validateur(corps, ("emprunteur", "retour_prevu"))
    pret = {
        "emprunteur": v.texte("emprunteur", 100, obligatoire=True),
        "retour_prevu": None,
    }
    retour = v.texte("retour_prevu", 10)
    if retour:
        try:
            if date.fromisoformat(retour) < date.today():
                v._erreur("retour_prevu", "la date de retour ne peut pas être passée")
            pret["retour_prevu"] = retour
        except ValueError:
            v._erreur("retour_prevu", "date attendue au format AAAA-MM-JJ")
    v.verifier()
    return pret


def valider_utilisateur(corps, creation=True):
    v = Validateur(corps, ("identifiant", "mot_de_passe", "role"))
    compte = {}
    if creation:
        identifiant = v.texte("identifiant", 30, obligatoire=True)
        if identifiant and not MODELE_IDENTIFIANT.match(identifiant):
            v._erreur("identifiant", "3 à 30 caractères parmi a-z, 0-9, point, tiret, souligné")
        compte["identifiant"] = identifiant

    mot_de_passe = v.corps.get("mot_de_passe")
    if mot_de_passe is None:
        if creation:
            v._erreur("mot_de_passe", "champ obligatoire")
    elif not isinstance(mot_de_passe, str) or not (
        LONGUEUR_MINI_MOT_DE_PASSE <= len(mot_de_passe) <= 200
    ):
        v._erreur("mot_de_passe", f"{LONGUEUR_MINI_MOT_DE_PASSE} caractères au minimum")
    else:
        compte["mot_de_passe"] = mot_de_passe

    role = v.choix("role", ROLES, obligatoire=creation)
    if role:
        compte["role"] = role
    v.verifier()
    return compte
