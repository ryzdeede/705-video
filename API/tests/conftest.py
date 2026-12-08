"""Outils communs aux tests de l'API.

Les tests parlent à un vrai MongoDB quand MONGO_URL_TESTS est définie (c'est
le cas dans les conteneurs : make tests, et dans l'intégration continue). Sinon,
mongomock simule MongoDB en mémoire, pour lancer les tests sans aucun serveur.

Chaque test part d'une base vide, « videotheque_tests », distincte de la base
réelle : les tests ne touchent jamais aux vraies données.
"""

import os

import pymongo
import pytest

from videotheque_api import creer_app

MOT_DE_PASSE_ADMIN = "admin-motdepasse"
MOT_DE_PASSE_GESTION = "gestion-motdepasse"
BASE = "/api/v1"
BASE_TESTS = "videotheque_tests"
MONGO_URL_TESTS = os.environ.get("MONGO_URL_TESTS")
SUR_VRAI_MONGO = bool(MONGO_URL_TESTS)

# Les tests de concurrence exigent un vrai serveur : mongomock ne rend pas
# atomique un remplacement conditionnel entre deux fils d'exécution.
vrai_mongo_requis = pytest.mark.skipif(
    not SUR_VRAI_MONGO, reason="demande un vrai MongoDB (définir MONGO_URL_TESTS)"
)


def _vider(base):
    for nom in base.list_collection_names():
        base.drop_collection(nom)


@pytest.fixture(scope="session")
def client_mongo():
    if SUR_VRAI_MONGO:
        client = pymongo.MongoClient(MONGO_URL_TESTS, serverSelectionTimeoutMS=5000)
    else:
        import mongomock
        client = mongomock.MongoClient()
    yield client
    _vider(client[BASE_TESTS])
    client.close()


def config_de_test(client_mongo, **remplacements):
    return {
        "TESTING": True,
        "MONGO_CLIENT": client_mongo,
        "MONGO_BASE": BASE_TESTS,
        "CLE_JETONS": "cle-de-test-" + "x" * 32,
        "ADMIN_IDENTIFIANT": "admin",
        "ADMIN_MOT_DE_PASSE": MOT_DE_PASSE_ADMIN,
        # Hachage volontairement rapide : on teste la logique, pas la robustesse du hachage.
        "METHODE_HACHAGE": "pbkdf2:sha256:1000",
        **remplacements,
    }


@pytest.fixture
def app(client_mongo):
    _vider(client_mongo[BASE_TESTS])
    return creer_app(config_de_test(client_mongo))


@pytest.fixture
def base(app):
    """La base MongoDB de l'application, pour vérifier ce qui y est réellement écrit."""
    return app.extensions["base"]


@pytest.fixture
def client(app):
    return app.test_client()


def connecter(client, identifiant, mot_de_passe):
    """Se connecte et renvoie l'en-tête Authorization à joindre aux requêtes."""
    reponse = client.post(
        f"{BASE}/jetons", json={"identifiant": identifiant, "mot_de_passe": mot_de_passe}
    )
    assert reponse.status_code == 201, reponse.get_json()
    return {"Authorization": "Bearer " + reponse.get_json()["jeton"]}


@pytest.fixture
def admin(client):
    return connecter(client, "admin", MOT_DE_PASSE_ADMIN)


@pytest.fixture
def gestionnaire(client, admin):
    reponse = client.post(f"{BASE}/utilisateurs", headers=admin, json={
        "identifiant": "alice", "mot_de_passe": MOT_DE_PASSE_GESTION, "role": "gestionnaire",
    })
    assert reponse.status_code == 201
    return connecter(client, "alice", MOT_DE_PASSE_GESTION)


def film_exemple(**remplacements):
    film = {
        "titre": "Pulp Fiction",
        "annee": 1994,
        "realisateur": {"nom": "Tarantino", "prenom": "Quentin"},
        "acteurs": [
            {"nom": "Travolta", "prenom": "John"},
            {"nom": "Thurman", "prenom": "Uma"},
        ],
        "genres": ["Policier"],
        "synopsis": "Les destins croisés de deux tueurs à gages.",
        "duree_min": 154,
    }
    film.update(remplacements)
    return film


@pytest.fixture
def film(client, gestionnaire):
    """Un film déjà enregistré, avec un Blu-ray et un fichier numérique."""
    reponse = client.post(f"{BASE}/films", headers=gestionnaire, json=film_exemple(exemplaires=[
        {"support": "bluray", "emplacement": "Étagère B2"},
        {"support": "numerique", "emplacement": "/nas/films/pulp_fiction.mkv"},
    ]))
    assert reponse.status_code == 201, reponse.get_json()
    return reponse.get_json()


def si_version(film):
    """En-tête If-Match portant la version lue."""
    return {"If-Match": f'"{film["version"]}"'}
