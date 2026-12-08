"""Tests de l'import d'un film depuis Internet (TMDb, ou Wikidata sans jeton TMDb).

Aucun appel ne part sur Internet : requests.get est remplacé par une fausse
source qui répond selon l'adresse appelée et note chaque appel.
"""

import pytest
import requests

from conftest import connecter
from videotheque_web import sources_externes


class FausseReponse:
    def __init__(self, corps):
        self._corps = corps

    def raise_for_status(self):
        pass

    def json(self):
        return self._corps


class FausseSource:
    def __init__(self, reponses):
        self.reponses = reponses   # fin de l'adresse -> corps JSON
        self.appels = []
        self.en_panne = False

    def __call__(self, adresse, params=None, headers=None, timeout=None):
        self.appels.append({"adresse": adresse, "params": params, "entetes": headers, "delai": timeout})
        if self.en_panne:
            raise requests.ConnectTimeout("délai dépassé")
        for fin, corps in self.reponses.items():
            if adresse.endswith(fin):
                return FausseReponse(corps(params) if callable(corps) else corps)
        raise AssertionError("adresse inattendue : " + adresse)


RECHERCHE_TMDB = {"results": [
    {"id": 680, "title": "Pulp Fiction", "release_date": "1994-09-10",
     "poster_path": "/pulp.jpg", "overview": "Deux tueurs à gages."},
    {"id": 99, "title": "Sans date", "release_date": "", "poster_path": None, "overview": ""},
    {"id": "pas-un-nombre", "title": "Ignoré"},
]}

FICHE_TMDB = {
    "title": "Pulp Fiction", "release_date": "1994-09-10", "runtime": 154,
    "overview": "L'odyssée sanglante de petits malfrats.",
    "poster_path": "/pulp.jpg",
    "genres": [{"name": "Thriller"}, {"name": "Crime"}],
    "credits": {
        "crew": [{"name": "Lawrence Bender", "job": "Producer"},
                 {"name": "Quentin Tarantino", "job": "Director"}],
        "cast": [{"name": "John Travolta"}, {"name": "Uma Thurman"}, {"name": "Zendaya"}],
    },
}


@pytest.fixture
def tmdb(app, monkeypatch):
    app.config["TMDB_JETON"] = "jeton-tmdb-de-test"
    fausse = FausseSource({"/search/movie": RECHERCHE_TMDB, "/movie/680": FICHE_TMDB})
    monkeypatch.setattr(sources_externes.requests, "get", fausse)
    return fausse


# --------------------------------------------------------------------- TMDb

def test_reserve_aux_gestionnaires_connectes(client, api, tmdb):
    reponse = client.get("/films/importer?q=pulp")
    assert reponse.status_code == 302 and "/connexion" in reponse.headers["Location"]
    assert tmdb.appels == []


def test_recherche_tmdb_avec_affiches(client, api, tmdb):
    connecter(client, api)
    page = client.get("/films/importer?q=pulp").get_data(as_text=True)

    appel = tmdb.appels[0]
    assert appel["params"]["query"] == "pulp" and appel["params"]["language"] == "fr-FR"
    # Le jeton voyage dans un en-tête, jamais dans l'adresse.
    assert appel["entetes"]["Authorization"] == "Bearer jeton-tmdb-de-test"
    assert "jeton" not in str(appel["params"])
    assert appel["delai"] is not None
    assert "2 résultats" in page
    assert 'src="https://image.tmdb.org/t/p/w185/pulp.jpg"' in page
    assert 'href="/films/importer/680"' in page
    assert "Ignoré" not in page


def test_le_formulaire_est_rempli_depuis_tmdb(client, api, tmdb):
    connecter(client, api)
    page = client.get("/films/importer/680").get_data(as_text=True)

    assert "Fiche remplie depuis TMDb" in page
    assert 'value="Pulp Fiction"' in page and 'value="1994"' in page and 'value="154"' in page
    assert 'value="Quentin"' in page and 'value="Tarantino"' in page       # le réalisateur, pas le producteur
    assert 'value="Travolta"' in page and 'value="Zendaya"' in page         # un nom d'un seul mot
    assert 'value="thriller, crime"' in page
    assert "petits malfrats" in page
    assert 'value="https://image.tmdb.org/t/p/w500/pulp.jpg"' in page
    # C'est le formulaire de création habituel : il part vers POST /films, avec sa clé d'idempotence.
    assert 'action="/films/nouveau"' in page and 'name="cle_idempotence"' in page
    assert api.appels_vers("POST", "/films") == []   # rien n'est enregistré sans relecture


def test_reference_invalide(client, api, tmdb):
    connecter(client, api)
    assert client.get("/films/importer/..%2Fsecret").status_code == 404
    assert client.get("/films/importer/abc").status_code == 404
    assert tmdb.appels == []   # aucun appel externe avec une référence mal formée


def test_source_en_panne(client, api, tmdb):
    connecter(client, api)
    tmdb.en_panne = True
    page = client.get("/films/importer?q=pulp")
    assert page.status_code == 200
    assert "TMDb ne répond pas" in page.get_data(as_text=True)

    reponse = client.get("/films/importer/680")
    assert reponse.status_code == 302 and reponse.headers["Location"] == "/films/nouveau"


def test_affiche_douteuse_ignoree(app):
    with app.app_context():
        source = sources_externes.TMDb("jeton")
        assert source._affiche("/a.jpg", "w185") == "https://image.tmdb.org/t/p/w185/a.jpg"
        assert source._affiche('/a.jpg" onerror="x', "w185") is None
        assert source._affiche(None, "w185") is None


# ----------------------------------------------------------------- Wikidata

def _wikidata(params):
    """Fausse API de Wikidata : Q1 est un film, Q2 un roman du même nom."""
    if params["action"] == "wbsearchentities":
        return {"search": [{"id": "Q2"}, {"id": "Q1"}, {"id": "invalide"}]}
    entites = {
        "Q1": {"labels": {"fr": {"value": "Ran"}}, "descriptions": {"fr": {"value": "film de 1985"}},
               "claims": {
                   "P31": [{"mainsnak": {"datavalue": {"value": {"id": "Q11424"}}}}],
                   "P577": [{"mainsnak": {"datavalue": {"value": {"time": "+1985-06-01T00:00:00Z"}}}}],
                   "P57": [{"mainsnak": {"datavalue": {"value": {"id": "Q10"}}}}],
                   "P161": [{"mainsnak": {"datavalue": {"value": {"id": "Q11"}}}}],
                   "P136": [{"mainsnak": {"datavalue": {"value": {"id": "Q20"}}}}],
                   "P2047": [{"mainsnak": {"datavalue": {"value": {
                       "amount": "+162", "unit": "http://www.wikidata.org/entity/Q7727"}}}}],
               }},
        "Q2": {"labels": {"fr": {"value": "Ran (roman)"}}, "claims": {
            "P31": [{"mainsnak": {"datavalue": {"value": {"id": "Q7725634"}}}}]}},
        "Q10": {"labels": {"fr": {"value": "Akira Kurosawa"}}},
        "Q11": {"labels": {"en": {"value": "Tatsuya Nakadai"}}},
        "Q20": {"labels": {"fr": {"value": "film dramatique"}}},
    }
    return {"entities": {i: entites[i] for i in params["ids"].split("|") if i in entites}}


@pytest.fixture
def wikidata(app, monkeypatch):
    app.config["TMDB_JETON"] = None
    fausse = FausseSource({"/w/api.php": _wikidata})
    monkeypatch.setattr(sources_externes.requests, "get", fausse)
    return fausse


def test_sans_jeton_tmdb_c_est_wikidata(client, api, wikidata):
    connecter(client, api)
    page = client.get("/films/importer?q=ran").get_data(as_text=True)
    assert "Importer un film depuis Wikidata" in page
    assert 'href="/films/importer/Q1"' in page
    assert "Q2" not in page        # le roman n'est pas un film
    assert "1 résultat " in page


def test_le_formulaire_est_rempli_depuis_wikidata(client, api, wikidata):
    connecter(client, api)
    page = client.get("/films/importer/Q1").get_data(as_text=True)
    assert "Fiche remplie depuis Wikidata" in page
    assert 'value="Ran"' in page and 'value="1985"' in page and 'value="162"' in page
    assert 'value="Akira"' in page and 'value="Kurosawa"' in page
    assert 'value="Nakadai"' in page
    assert 'value="drame"' in page


def test_un_element_qui_n_est_pas_un_film(client, api, wikidata):
    connecter(client, api)
    assert client.get("/films/importer/Q2").status_code == 404
