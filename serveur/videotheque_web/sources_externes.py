"""Remplir une fiche de film depuis Internet : la « fonction exploitant des appels externes ».

Le gestionnaire tape un titre, le site lui montre les films trouvés (avec leur
affiche quand la source en fournit), puis remplit le formulaire avec celui qu'il
choisit. Il relit et enregistre : c'est toujours l'API qui valide, exactement
comme pour une saisie à la main.

Deux sources, avec la même interface (chercher, fiche) :

  * TMDb (The Movie Database) : affiches, synopsis en français, durée. Il faut
    un jeton d'accès gratuit, fourni par la variable TMDB_JETON ;
  * Wikidata : base libre, sans compte ni clé, mais sans affiche ni synopsis.
    C'est la source utilisée quand TMDB_JETON n'est pas définie.

Pourquoi le site, et pas l'API ? L'API est sur un réseau interne, sans accès à
Internet (cloisonnement). Le site est sur le réseau ouvert : c'est lui qui fait
l'appel externe, puis il envoie la fiche à l'API par le chemin habituel.

Les données reçues ne sont pas fiables a priori : on ne garde que des valeurs
simples, coupées aux limites de l'API. Si la source ne répond pas, on le dit et
le formulaire reste utilisable à la main.
"""

import contextlib
import re

import requests
from flask import current_app

DELAIS = (3, 6)   # secondes : établir la connexion, puis attendre la réponse
NOMBRE_RESULTATS = 12
NOMBRE_ACTEURS = 6
NOMBRE_GENRES = 4


class SourceIndisponible(Exception):
    """La source ne répond pas, trop lentement, ou par autre chose que du JSON attendu."""


def source_active():
    """TMDb si un jeton est configuré, Wikidata sinon."""
    jeton = current_app.config.get("TMDB_JETON")
    return TMDb(jeton) if jeton else Wikidata()


# --------------------------------------------------------------- utilitaires

def _appeler(adresse, params, entetes=None):
    try:
        reponse = requests.get(adresse, params=params, headers=entetes, timeout=DELAIS)
        reponse.raise_for_status()
        corps = reponse.json()
    except (requests.RequestException, ValueError) as erreur:
        current_app.logger.warning("source externe injoignable (%s) : %s", adresse, erreur)
        raise SourceIndisponible(str(erreur)) from erreur
    if not isinstance(corps, dict):
        raise SourceIndisponible("réponse inattendue")
    return corps


def _personne(nom_complet):
    """« Quentin Tarantino » -> {"prenom": "Quentin", "nom": "Tarantino"}.
    Un nom d'un seul mot (« Mononoké ») va dans « nom », seul champ obligatoire."""
    mots = str(nom_complet or "").split()
    if not mots:
        return None
    if len(mots) == 1:
        return {"prenom": "", "nom": mots[0][:100]}
    return {"prenom": mots[0][:100], "nom": " ".join(mots[1:])[:100]}


def _annee(texte):
    """« 1994-09-10 » -> 1994 ; None si la date est absente ou invraisemblable."""
    trouve = re.match(r"^\+?(\d{4})-", str(texte or ""))
    if trouve and 1888 <= int(trouve.group(1)) <= 2100:
        return int(trouve.group(1))
    return None


def _film(titre, annee, realisateur=None, acteurs=(), genres=(), synopsis="",
          duree_min=None, affiche_url=None):
    """Le film au format JSON attendu par l'API (et par le formulaire du site)."""
    genres_uniques = []
    for genre in genres:
        genre = str(genre).strip().lower()[:40]
        if genre and genre not in genres_uniques:
            genres_uniques.append(genre)
    return {
        "titre": str(titre or "")[:200],
        "annee": annee,
        "realisateur": _personne(realisateur),
        "acteurs": [p for p in map(_personne, acteurs) if p][:NOMBRE_ACTEURS],
        "genres": genres_uniques[:NOMBRE_GENRES],
        "synopsis": str(synopsis or "")[:2000],
        "duree_min": duree_min if isinstance(duree_min, int) and 1 <= duree_min <= 1000 else None,
        "affiche_url": affiche_url,
    }


# ---------------------------------------------------------------------- TMDb

class TMDb:
    nom = "TMDb"
    ADRESSE = "https://api.themoviedb.org/3"
    AFFICHES = "https://image.tmdb.org/t/p/"
    MOTIF_REF = re.compile(r"^[1-9][0-9]{0,9}$")

    def __init__(self, jeton):
        # Jeton « Bearer » : il voyage dans un en-tête, pas dans l'adresse,
        # donc il n'apparaît jamais dans les journaux d'accès.
        self.entetes = {"Authorization": "Bearer " + jeton, "Accept": "application/json"}

    def _affiche(self, chemin, taille):
        if isinstance(chemin, str) and re.match(r"^/[\w.-]+$", chemin):
            return self.AFFICHES + taille + chemin
        return None

    def chercher(self, titre):
        corps = _appeler(self.ADRESSE + "/search/movie", {
            "query": titre[:200], "language": "fr-FR", "include_adult": "false",
        }, self.entetes)
        return [
            {
                "ref": str(film["id"]),
                "titre": str(film.get("title") or "")[:200],
                "annee": _annee(film.get("release_date")),
                "affiche_url": self._affiche(film.get("poster_path"), "w185"),
                "description": str(film.get("overview") or "")[:200],
            }
            for film in corps.get("results", [])[:NOMBRE_RESULTATS]
            if isinstance(film, dict) and isinstance(film.get("id"), int)
        ]

    def fiche(self, ref):
        if not self.MOTIF_REF.match(ref):
            return None
        # Un seul appel : la fiche et, grâce à append_to_response, l'équipe du film.
        corps = _appeler(f"{self.ADRESSE}/movie/{ref}", {
            "language": "fr-FR", "append_to_response": "credits",
        }, self.entetes)
        equipe = corps.get("credits") or {}
        realisateur = next((p.get("name") for p in equipe.get("crew", [])
                            if p.get("job") == "Director"), None)
        return _film(
            titre=corps.get("title"),
            annee=_annee(corps.get("release_date")),
            realisateur=realisateur,
            acteurs=[p.get("name") for p in equipe.get("cast", [])[:NOMBRE_ACTEURS]],
            genres=[g.get("name") for g in corps.get("genres", []) if isinstance(g, dict)],
            synopsis=corps.get("overview"),
            duree_min=corps.get("runtime"),
            affiche_url=self._affiche(corps.get("poster_path"), "w500"),
        )


# ------------------------------------------------------------------ Wikidata

class Wikidata:
    nom = "Wikidata"
    ADRESSE = "https://www.wikidata.org/w/api.php"
    # Wikimedia demande un User-Agent qui identifie le programme.
    ENTETES = {"User-Agent": "VideothequeRT0705/1.0 (projet etudiant)"}
    MOTIF_REF = re.compile(r"^Q[1-9][0-9]{0,11}$")
    # Natures (propriété P31) qui désignent une œuvre de cinéma.
    CLASSES_FILM = {"Q11424", "Q24869", "Q202866", "Q29168811", "Q93204", "Q24862", "Q506240"}
    # Libellés de genres de Wikidata -> genres du catalogue.
    GENRES = [
        ("science-fiction", "science-fiction"), ("animation", "animation"),
        ("documentaire", "documentaire"), ("comédie", "comédie"), ("dramatique", "drame"),
        ("drame", "drame"), ("guerre", "guerre"), ("policier", "policier"),
        ("criminel", "policier"), ("thriller", "thriller"), ("horreur", "horreur"),
        ("aventure", "aventure"), ("fantastique", "fantastique"), ("action", "action"),
        ("romanti", "romance"), ("musical", "musical"), ("western", "western"),
        ("historique", "historique"), ("biograph", "biographie"),
    ]

    def _api(self, **params):
        corps = _appeler(self.ADRESSE, {**params, "format": "json"}, self.ENTETES)
        if "error" in corps:
            raise SourceIndisponible("Wikidata a refusé la requête")
        return corps

    def _entites(self, ids, proprietes):
        entites = {}
        for debut in range(0, len(ids), 50):   # 50 identifiants au plus par appel
            entites.update(self._api(action="wbgetentities", ids="|".join(ids[debut:debut + 50]),
                                     props=proprietes, languages="fr|en").get("entities", {}))
        return entites

    @staticmethod
    def _texte(entite, champ):
        for langue in ("fr", "en"):
            valeur = entite.get(champ, {}).get(langue, {}).get("value")
            if isinstance(valeur, str):
                return valeur.strip()
        return ""

    @staticmethod
    def _valeurs(entite, propriete):
        valeurs = []
        for declaration in entite.get("claims", {}).get(propriete, []):
            principal = declaration.get("mainsnak", {})
            if declaration.get("rank") != "deprecated" and "datavalue" in principal:
                valeurs.append(principal["datavalue"].get("value"))
        return valeurs

    def _references(self, entite, propriete):
        ids = [v.get("id", "") for v in self._valeurs(entite, propriete) if isinstance(v, dict)]
        return [i for i in ids if self.MOTIF_REF.match(i)]

    def _est_un_film(self, entite):
        return bool(self.CLASSES_FILM & set(self._references(entite, "P31")))

    def _annee(self, entite):
        annees = [_annee(v.get("time")) for v in self._valeurs(entite, "P577") if isinstance(v, dict)]
        return min((a for a in annees if a), default=None)

    def chercher(self, titre):
        trouves = self._api(action="wbsearchentities", search=titre[:200], language="fr",
                            uselang="fr", type="item", limit=20)
        ids = [r.get("id", "") for r in trouves.get("search", [])]
        ids = [i for i in ids if self.MOTIF_REF.match(i)]
        entites = self._entites(ids, "labels|descriptions|claims") if ids else {}
        return [
            {
                "ref": i,
                "titre": self._texte(entites[i], "labels")[:200] or i,
                "annee": self._annee(entites[i]),
                "affiche_url": None,
                "description": self._texte(entites[i], "descriptions")[:200],
            }
            for i in ids if self._est_un_film(entites.get(i, {}))
        ][:NOMBRE_RESULTATS]

    def fiche(self, ref):
        if not self.MOTIF_REF.match(ref):
            return None
        entite = self._entites([ref], "labels|claims").get(ref, {})
        if not self._est_un_film(entite):
            return None
        realisateurs = self._references(entite, "P57")[:1]
        acteurs = self._references(entite, "P161")[:NOMBRE_ACTEURS]
        genres = self._references(entite, "P136")
        cites = list(dict.fromkeys(realisateurs + acteurs + genres))
        noms = {i: self._texte(e, "labels") for i, e in self._entites(cites, "labels").items()} if cites else {}

        libelles = [noms.get(g, "").casefold() for g in genres]
        genres_catalogue = [genre for fragment, genre in self.GENRES
                            if any(fragment in libelle for libelle in libelles)]
        duree = None
        for valeur in self._valeurs(entite, "P2047"):   # durée ; Q7727 = minute
            if isinstance(valeur, dict) and str(valeur.get("unit", "")).endswith("/Q7727"):
                with contextlib.suppress(ValueError):   # quantité illisible : durée inconnue
                    duree = round(float(valeur.get("amount", "")))
                break
        return _film(
            titre=self._texte(entite, "labels"),
            annee=self._annee(entite),
            realisateur=noms.get(realisateurs[0]) if realisateurs else None,
            acteurs=[noms.get(a) for a in acteurs],
            genres=genres_catalogue,
            duree_min=duree,
        )
