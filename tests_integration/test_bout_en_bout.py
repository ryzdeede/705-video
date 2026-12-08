"""Tests de bout en bout : les deux tiers lancés pour de vrai et reliés par HTTP.

Les tests unitaires vérifient chaque tiers isolément (l'API seule, le site avec
une API simulée). Ici rien n'est simulé : l'API et le site tournent chacun dans
son serveur gunicorn à deux processus, comme dans les conteneurs, et un
« navigateur » minimal parcourt le site.

On y rejoue les situations que le projet doit tenir :
  * deux personnes modifient le même film en même temps ;
  * un formulaire est envoyé deux fois ;
  * vingt écritures arrivent ensemble sur deux processus ;
  * l'API tombe, puis revient.

Il faut un MongoDB joignable, désigné par MONGO_URL_TESTS ; la base
« videotheque_tests » est vidée au début et à la fin.

    docker run -d --rm -p 127.0.0.1:27017:27017 mongo:8.0
    MONGO_URL_TESTS=mongodb://127.0.0.1:27017 python -m pytest tests_integration -q -p no:cacheprovider
"""

import os
import re
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pymongo
import pytest
import requests

RACINE = Path(__file__).resolve().parent.parent
IDENTIFIANT = "admin"
MOT_DE_PASSE = "admin-bout-en-bout"
MONGO_URL = os.environ.get("MONGO_URL_TESTS")
BASE_TESTS = "videotheque_tests"

pytestmark = pytest.mark.skipif(not MONGO_URL, reason="demande un MongoDB (définir MONGO_URL_TESTS)")


# ------------------------------------------------------------- les serveurs

def _port_libre():
    with socket.socket() as prise:
        prise.bind(("127.0.0.1", 0))
        return prise.getsockname()[1]


class Serveur:
    """Un tiers lancé avec gunicorn dans un processus à part."""

    def __init__(self, repertoire, environnement):
        self.repertoire = repertoire
        self.port = _port_libre()
        self.url = f"http://127.0.0.1:{self.port}"
        self.environnement = {**os.environ, **environnement}
        self.processus = None

    def demarrer(self, chemin_sante):
        self.processus = subprocess.Popen(
            [sys.executable, "-m", "gunicorn", "--bind", f"127.0.0.1:{self.port}",
             "--workers", "2", "--no-control-socket", "--log-level", "warning", "app:app"],
            cwd=self.repertoire, env=self.environnement,
        )
        limite = time.time() + 20
        while time.time() < limite:
            try:
                if requests.get(self.url + chemin_sante, timeout=1).status_code == 200:
                    return
            except requests.RequestException:
                time.sleep(0.2)
        raise RuntimeError(f"{self.repertoire.name} n'a pas démarré")

    def arreter(self):
        if self.processus:
            self.processus.terminate()
            self.processus.wait(timeout=15)
            self.processus = None


class Pile:
    def __init__(self, api, site):
        self.api = api
        self.site = site
        self.url_api = api.url + "/api/v1"


def _vider_la_base():
    client = pymongo.MongoClient(MONGO_URL, serverSelectionTimeoutMS=5000)
    for nom in client[BASE_TESTS].list_collection_names():
        client[BASE_TESTS].drop_collection(nom)
    client.close()


@pytest.fixture(scope="module")
def pile(tmp_path_factory):
    _vider_la_base()
    api = Serveur(RACINE / "API", {
        "MONGO_URL": MONGO_URL,
        "MONGO_BASE": BASE_TESTS,
        "CLE_JETONS": "cle-jetons-bout-en-bout-" + "x" * 24,
        "ADMIN_IDENTIFIANT": IDENTIFIANT,
        "ADMIN_MOT_DE_PASSE": MOT_DE_PASSE,
    })
    site = Serveur(RACINE / "serveur", {
        "API_URL": api.url + "/api/v1",
        "CLE_SESSION": "cle-session-bout-en-bout-" + "x" * 24,
        "REPERTOIRE_CACHE": str(tmp_path_factory.mktemp("cache")),
        "DELAI_API_S": "3",
    })
    api.demarrer("/api/v1/sante")
    site.demarrer("/sante")
    yield Pile(api, site)
    site.arreter()
    api.arreter()
    _vider_la_base()


# ----------------------------------------------------------- le navigateur

def _champ_cache(page, nom):
    trouve = re.search(rf'name="{nom}" value="([^"]*)"', page)
    assert trouve, f"champ caché « {nom} » absent de la page"
    return trouve.group(1)


class Navigateur:
    """Garde les cookies comme un navigateur et renvoie le jeton CSRF des formulaires."""

    def __init__(self, pile):
        self.base = pile.site.url
        self.session = requests.Session()

    def get(self, chemin):
        return self.session.get(self.base + chemin, timeout=30)

    def envoyer(self, chemin, champs, page_du_formulaire=None):
        page = self.get(page_du_formulaire or chemin).text
        return self.session.post(
            self.base + chemin, data={"csrf": _champ_cache(page, "csrf"), **champs}, timeout=30,
        )

    def connecter(self):
        reponse = self.envoyer("/connexion", {"identifiant": IDENTIFIANT, "mot_de_passe": MOT_DE_PASSE})
        assert "Bienvenue" in reponse.text
        return self


def _film(titre, annee=1985, **champs):
    return {"titre": titre, "annee": str(annee), "realisateur_prenom": "Akira",
            "realisateur_nom": "Kurosawa", "genres": "drame", **champs}


def _creer_film(navigateur, titre, **champs):
    """Crée un film par le formulaire du site et renvoie son identifiant."""
    reponse = navigateur.envoyer("/films/nouveau", _film(titre, **champs))
    assert reponse.status_code == 200 and "a été ajouté" in reponse.text, reponse.text[:300]
    return reponse.url.rsplit("/", 1)[1]


def _jeton(pile):
    reponse = requests.post(pile.url_api + "/jetons", timeout=10,
                            json={"identifiant": IDENTIFIANT, "mot_de_passe": MOT_DE_PASSE})
    return {"Authorization": "Bearer " + reponse.json()["jeton"]}


# ---------------------------------------------------------------- les tests

def test_les_deux_tiers_se_parlent(pile):
    assert requests.get(pile.site.url + "/sante", timeout=10).json() == {
        "etat": "ok", "service": "web", "api": "ok",
    }


def test_parcours_complet_d_un_gestionnaire(pile):
    gestionnaire = Navigateur(pile).connecter()
    film = _creer_film(gestionnaire, "Ran")

    reponse = gestionnaire.envoyer(
        f"/films/{film}/exemplaires/nouveau",
        {"support": "bluray", "emplacement": "Étagère B2", "etat": "bon"},
    )
    assert "exemplaire a été ajouté" in reponse.text
    exemplaire = re.search(rf"/films/{film}/exemplaires/(\w+)/preter", reponse.text).group(1)

    reponse = gestionnaire.envoyer(
        f"/films/{film}/exemplaires/{exemplaire}/preter", {"emprunteur": "Bruno Martin"},
    )
    assert "Exemplaire prêté à Bruno Martin" in reponse.text

    # Un visiteur voit le film et l'état du prêt, mais ni l'emprunteur ni l'emplacement.
    fiche_publique = Navigateur(pile).get(f"/films/{film}").text
    assert "Ran" in fiche_publique and "Prêté" in fiche_publique
    assert "Bruno Martin" not in fiche_publique and "Étagère B2" not in fiche_publique

    reponse = gestionnaire.envoyer(f"/films/{film}/exemplaires/{exemplaire}/rendre", {},
                                   page_du_formulaire=f"/films/{film}")
    assert "Le retour a été enregistré" in reponse.text


def test_deux_personnes_modifient_le_meme_film(pile):
    alice = Navigateur(pile).connecter()
    bob = Navigateur(pile).connecter()
    film = _creer_film(alice, "Dersou Ouzala", annee=1975)

    # Les deux ouvrent le formulaire : ils ont la même version du film.
    version_alice = _champ_cache(alice.get(f"/films/{film}/modifier").text, "version")
    version_bob = _champ_cache(bob.get(f"/films/{film}/modifier").text, "version")
    assert version_alice == version_bob

    reponse_alice = alice.envoyer(f"/films/{film}/modifier", _film(
        "Dersou Ouzala", annee=1975, synopsis="Texte d'Alice", version=version_alice))
    reponse_bob = bob.envoyer(f"/films/{film}/modifier", _film(
        "Dersou Ouzala", annee=1975, synopsis="Texte de Bob", version=version_bob))

    assert "Les modifications ont été enregistrées" in reponse_alice.text
    # Bob n'écrase pas Alice : il est prévenu et voit les deux textes.
    assert reponse_bob.status_code == 409
    assert "modifié entre-temps" in reponse_bob.text
    assert "Texte d&#39;Alice" in reponse_bob.text and "Texte de Bob" in reponse_bob.text
    etat = requests.get(f"{pile.url_api}/films/{film}", timeout=10).json()
    assert etat["synopsis"] == "Texte d'Alice"

    # Bob choisit de remplacer : le formulaire affiché porte la nouvelle version.
    reponse = bob.session.post(f"{pile.site.url}/films/{film}/modifier", timeout=30, data=_film(
        "Dersou Ouzala", annee=1975, synopsis="Texte de Bob",
        version=_champ_cache(reponse_bob.text, "version"), csrf=_champ_cache(reponse_bob.text, "csrf"),
    ))
    assert "Les modifications ont été enregistrées" in reponse.text


def test_un_formulaire_envoye_deux_fois_ne_cree_qu_un_exemplaire(pile):
    """Le double-clic : la même page de formulaire, donc la même clé, envoyée deux fois."""
    gestionnaire = Navigateur(pile).connecter()
    film = _creer_film(gestionnaire, "Kagemusha", annee=1980)

    page = gestionnaire.get(f"/films/{film}/exemplaires/nouveau").text
    champs = {
        "csrf": _champ_cache(page, "csrf"), "cle_idempotence": _champ_cache(page, "cle_idempotence"),
        "support": "dvd", "emplacement": "Étagère A1", "etat": "bon",
    }
    for _ in range(2):
        reponse = gestionnaire.session.post(
            f"{pile.site.url}/films/{film}/exemplaires/nouveau", data=champs, timeout=30)
        assert "exemplaire a été ajouté" in reponse.text

    assert requests.get(f"{pile.url_api}/films/{film}", timeout=10).json()["nb_exemplaires"] == 1


def test_vingt_ecritures_simultanees_sur_deux_processus(pile):
    """Le contrôle de version à l'épreuve : aucun ajout ne se perd entre les deux workers."""
    entetes = _jeton(pile)
    film = requests.post(pile.url_api + "/films", headers=entetes, timeout=10,
                         json={"titre": "Rashōmon", "annee": 1950}).json()

    def ajouter(numero):
        return requests.post(
            f"{pile.url_api}/films/{film['id']}/exemplaires", headers=entetes, timeout=30,
            json={"support": "dvd", "emplacement": f"Carton {numero}"},
        ).status_code

    with ThreadPoolExecutor(max_workers=20) as groupe:
        statuts = list(groupe.map(ajouter, range(20)))

    assert statuts == [201] * 20
    etat = requests.get(f"{pile.url_api}/films/{film['id']}", headers=entetes, timeout=10).json()
    assert {e["emplacement"] for e in etat["exemplaires"]} == {f"Carton {n}" for n in range(20)}
    assert etat["version"] == 21


def test_l_api_se_protege_elle_meme(pile):
    """Même en contournant le site, on n'écrit pas sans jeton valide."""
    corps = {"titre": "Film pirate", "annee": 2020}
    assert requests.post(pile.url_api + "/films", json=corps, timeout=10).status_code == 401
    faux = {"Authorization": "Bearer jeton-invente"}
    assert requests.post(pile.url_api + "/films", json=corps, headers=faux, timeout=10).status_code == 401
    assert requests.get(pile.url_api + "/utilisateurs", timeout=10).status_code == 401


def test_panne_de_l_api_puis_retablissement(pile):
    gestionnaire = Navigateur(pile).connecter()
    film = _creer_film(gestionnaire, "Vivre", annee=1952)
    assert "Vivre" in gestionnaire.get("/films").text       # copie de secours à jour

    pile.api.arreter()
    try:
        # Le site reste debout et sert le catalogue en lecture seule.
        catalogue = Navigateur(pile).get("/films")
        assert catalogue.status_code == 200
        assert "Mode dégradé" in catalogue.text and "Vivre" in catalogue.text
        assert Navigateur(pile).get(f"/films/{film}").status_code == 200
        assert requests.get(pile.site.url + "/sante", timeout=30).json()["api"] == "indisponible"

        # Une écriture échoue proprement : page d'explication, pas une erreur brute.
        reponse = gestionnaire.envoyer("/films/nouveau", _film("Film pendant la panne"),
                                       page_du_formulaire="/connexion")
        assert reponse.status_code == 503
        assert "Le service de données ne répond pas" in reponse.text
        assert "Traceback" not in reponse.text
    finally:
        pile.api.demarrer("/api/v1/sante")

    # L'API revenue : fin du mode dégradé, et les données d'avant la panne sont là.
    catalogue = gestionnaire.get("/films")
    assert "Mode dégradé" not in catalogue.text
    for titre in ("Vivre", "Ran", "Kagemusha"):
        assert titre in catalogue.text
    assert "Film pendant la panne" not in catalogue.text
