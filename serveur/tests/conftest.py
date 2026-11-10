"""Outils communs aux tests du site.

Le site est testé sans l'API : on remplace la session HTTP de son client par
une fausse API qui répond ce que le test a prévu et qui note chaque appel reçu.
C'est possible parce que le site ne connaît les données qu'à travers ce client :
c'est la preuve pratique du découplage entre les deux tiers.
"""

from collections import namedtuple

import pytest
import requests

from videotheque_web import creer_app

URL_API = "http://api.test/api/v1"
Appel = namedtuple("Appel", "methode chemin entetes corps params delai")


class FausseReponse:
    def __init__(self, statut=200, corps=None, entetes=None):
        self.status_code = statut
        self._corps = corps
        self.headers = dict(entetes or {})
        self.content = b""
        if corps is not None:
            self.headers.setdefault("Content-Type", "application/json; charset=utf-8")
            self.content = b"{}"

    def json(self):
        return self._corps


class FausseAPI:
    """Tient lieu de requests.Session : aucune requête ne part sur le réseau."""

    def __init__(self):
        self.appels = []
        self.prevues = {}
        self.en_panne = False

    def prevoir(self, methode, chemin, statut=200, corps=None, entetes=None):
        self.prevues[(methode, chemin)] = [FausseReponse(statut, corps, entetes)]

    def prevoir_suite(self, methode, chemin, reponses):
        """Réponses successives ; une exception dans la liste simule une coupure."""
        self.prevues[(methode, chemin)] = list(reponses)

    def request(self, methode, url, headers=None, json=None, params=None, timeout=None):
        chemin = url.removeprefix(URL_API)
        self.appels.append(Appel(methode, chemin, dict(headers or {}), json, params, timeout))
        if self.en_panne:
            raise requests.ConnectionError("connexion refusée")
        suite = self.prevues.get((methode, chemin))
        if not suite:
            return FausseReponse(404, {"erreur": {"code": "introuvable", "message": "Introuvable."}})
        reponse = suite.pop(0) if len(suite) > 1 else suite[0]
        if isinstance(reponse, Exception):
            raise reponse
        return reponse

    def appels_vers(self, methode, chemin):
        return [a for a in self.appels if a.methode == methode and a.chemin == chemin]


@pytest.fixture
def app(tmp_path):
    app = creer_app({
        "TESTING": True,
        "SECRET_KEY": "cle-de-test-" + "x" * 32,
        "API_URL": URL_API,
        "REPERTOIRE_CACHE": str(tmp_path),
    })
    app.extensions["client_api"].pause = 0   # pas d'attente entre deux essais pendant les tests
    return app


@pytest.fixture
def api(app):
    fausse = FausseAPI()
    app.extensions["client_api"].session_http = fausse
    return fausse


@pytest.fixture
def client(app):
    return app.test_client()


def csrf(client):
    """Jeton CSRF de la session en cours (créé à l'affichage d'un formulaire)."""
    client.get("/connexion")
    with client.session_transaction() as session:
        return session["csrf"]


def connecter(client, api, role="gestionnaire", identifiant="alice"):
    api.prevoir("POST", "/jetons", 201, {
        "jeton": "jeton-de-" + identifiant, "type": "Bearer", "expire_dans": 3600,
        "utilisateur": {"identifiant": identifiant, "role": role},
    })
    reponse = client.post("/connexion", data={
        "csrf": csrf(client), "identifiant": identifiant, "mot_de_passe": "mot-de-passe-1",
    })
    assert reponse.status_code == 302
    return reponse


def film_api(**remplacements):
    """Un film tel que l'API le renvoie à un gestionnaire."""
    film = {
        "id": "f1a2b3c4d", "version": 3,
        "titre": "Pulp Fiction", "annee": 1994,
        "realisateur": {"nom": "Tarantino", "prenom": "Quentin"},
        "acteurs": [{"nom": "Travolta", "prenom": "John"}],
        "genres": ["policier"], "synopsis": "Deux tueurs à gages.", "duree_min": 154,
        "affiche_url": None,
        "cree_le": "2026-11-01T10:00:00+00:00", "modifie_le": "2026-11-02T11:30:00+00:00",
        "modifie_par": "bob",
        "exemplaires": [
            {"id": "e11111111", "support": "bluray", "etat": "bon", "disponible": False,
             "emplacement": "Étagère B2", "note": "",
             "pret": {"emprunteur": "Bruno Martin", "date_pret": "2026-11-05",
                      "retour_prevu": "2026-11-19", "enregistre_par": "alice", "en_retard": False}},
            {"id": "e22222222", "support": "numerique", "etat": "bon", "disponible": True,
             "emplacement": "/nas/films/pulp.mkv", "note": "", "pret": None},
        ],
        "nb_exemplaires": 2, "nb_disponibles": 1,
    }
    film.update(remplacements)
    return film


def catalogue_api(*films):
    films = list(films) or [film_api()]
    return {"films": films, "total": len(films),
            "genres": sorted({g for f in films for g in f["genres"]})}
