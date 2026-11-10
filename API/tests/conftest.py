"""Outils communs aux tests de l'API.

Chaque test reçoit une API neuve, dont les fichiers de données sont dans un
répertoire temporaire : les tests ne se gênent pas et ne touchent jamais aux
vraies données.
"""

import pytest

from videotheque_api import creer_app

MOT_DE_PASSE_ADMIN = "admin-motdepasse"
MOT_DE_PASSE_GESTION = "gestion-motdepasse"
BASE = "/api/v1"


@pytest.fixture
def app(tmp_path):
    return creer_app({
        "TESTING": True,
        "REPERTOIRE_DONNEES": str(tmp_path),
        "CLE_JETONS": "cle-de-test-" + "x" * 32,
        "ADMIN_IDENTIFIANT": "admin",
        "ADMIN_MOT_DE_PASSE": MOT_DE_PASSE_ADMIN,
        # Hachage volontairement rapide : on teste la logique, pas la robustesse du hachage.
        "METHODE_HACHAGE": "pbkdf2:sha256:1000",
    })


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
