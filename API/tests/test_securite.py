"""Tests de sécurité de l'API : authentification, rôles, données masquées, comptes."""

import pytest
from pymongo.errors import ServerSelectionTimeoutError

from conftest import (
    BASE,
    MOT_DE_PASSE_ADMIN,
    MOT_DE_PASSE_GESTION,
    config_de_test,
    connecter,
    film_exemple,
)
from videotheque_api import creer_app

# --------------------------------------------------------------- connexion

def test_connexion_reussie(client):
    reponse = client.post(f"{BASE}/jetons",
                          json={"identifiant": "admin", "mot_de_passe": MOT_DE_PASSE_ADMIN})
    assert reponse.status_code == 201
    corps = reponse.get_json()
    assert corps["utilisateur"] == {"identifiant": "admin", "role": "admin"}
    assert corps["type"] == "Bearer"


def test_meme_refus_pour_compte_inconnu_et_mauvais_mot_de_passe(client):
    """Le message ne doit pas révéler quels identifiants existent."""
    inconnu = client.post(f"{BASE}/jetons",
                          json={"identifiant": "personne", "mot_de_passe": "peu-importe-1"})
    mauvais = client.post(f"{BASE}/jetons",
                          json={"identifiant": "admin", "mot_de_passe": "peu-importe-1"})
    assert inconnu.status_code == mauvais.status_code == 401
    assert inconnu.get_json() == mauvais.get_json()


def test_connexion_mal_formee(client):
    assert client.post(f"{BASE}/jetons", json={"identifiant": "admin"}).status_code == 400
    assert client.post(f"{BASE}/jetons", json=["admin"]).status_code == 400


def test_blocage_apres_plusieurs_echecs(client):
    for _ in range(5):
        reponse = client.post(f"{BASE}/jetons",
                              json={"identifiant": "admin", "mot_de_passe": "mauvais-mot-de-passe"})
        assert reponse.status_code == 401

    # Même le bon mot de passe est maintenant refusé, le temps du blocage.
    reponse = client.post(f"{BASE}/jetons",
                          json={"identifiant": "admin", "mot_de_passe": MOT_DE_PASSE_ADMIN})
    assert reponse.status_code == 429
    assert int(reponse.headers["Retry-After"]) > 0


def test_le_blocage_se_leve_avec_le_temps(app, client):
    app.config["DUREE_BLOCAGE_S"] = 0
    for _ in range(5):
        client.post(f"{BASE}/jetons", json={"identifiant": "admin", "mot_de_passe": "mauvais-mdp-1"})
    assert connecter(client, "admin", MOT_DE_PASSE_ADMIN)


# ------------------------------------------------------------------ jetons

def test_ecrire_sans_jeton_est_refuse(client):
    reponse = client.post(f"{BASE}/films", json=film_exemple())
    assert reponse.status_code == 401
    assert reponse.get_json()["erreur"]["code"] == "authentification_requise"
    assert reponse.headers["WWW-Authenticate"] == "Bearer"


@pytest.mark.parametrize("entete", [
    "Bearer nimporte-quoi",
    "Bearer ",
    "Basic YWRtaW46YWRtaW4=",
])
def test_jeton_invalide_est_refuse_meme_en_lecture(client, entete):
    reponse = client.get(f"{BASE}/films", headers={"Authorization": entete})
    assert reponse.status_code == 401
    assert reponse.get_json()["erreur"]["code"] == "jeton_invalide"


def test_jeton_falsifie_est_refuse(client, admin):
    jeton = admin["Authorization"]
    falsifie = jeton[:-2] + ("AA" if not jeton.endswith("AA") else "BB")
    assert client.get(f"{BASE}/utilisateurs", headers={"Authorization": falsifie}).status_code == 401


def test_jeton_expire_est_refuse(app, client, admin):
    app.config["DUREE_JETON_S"] = -1
    assert client.get(f"{BASE}/utilisateurs", headers=admin).status_code == 401


def test_jeton_signe_avec_une_autre_cle_est_refuse(client, client_mongo):
    # Même base, mêmes comptes : seule la clé de signature diffère.
    autre_api = creer_app(config_de_test(client_mongo, CLE_JETONS="une-autre-cle-" + "y" * 32))
    jeton_etranger = connecter(autre_api.test_client(), "admin", MOT_DE_PASSE_ADMIN)
    assert client.get(f"{BASE}/utilisateurs", headers=jeton_etranger).status_code == 401


def test_l_api_refuse_de_demarrer_sans_cle(client_mongo):
    with pytest.raises(RuntimeError):
        creer_app(config_de_test(client_mongo, CLE_JETONS="trop-courte"))


# ------------------------------------------------------------------- rôles

def test_un_gestionnaire_ne_gere_pas_les_comptes(client, gestionnaire):
    assert client.get(f"{BASE}/utilisateurs", headers=gestionnaire).status_code == 403
    assert client.get(f"{BASE}/journal", headers=gestionnaire).status_code == 403
    reponse = client.post(f"{BASE}/utilisateurs", headers=gestionnaire, json={
        "identifiant": "pirate", "mot_de_passe": "pirate-motdepasse", "role": "admin",
    })
    assert reponse.status_code == 403


def test_un_admin_peut_tout_ce_que_peut_un_gestionnaire(client, admin):
    assert client.post(f"{BASE}/films", headers=admin, json=film_exemple()).status_code == 201


def test_un_compte_supprime_perd_l_acces_immediatement(client, admin, gestionnaire):
    assert client.get(f"{BASE}/prets", headers=gestionnaire).status_code == 200
    assert client.delete(f"{BASE}/utilisateurs/alice", headers=admin).status_code == 204
    # Le jeton d'Alice est encore valide cryptographiquement, mais son compte n'existe plus.
    assert client.get(f"{BASE}/prets", headers=gestionnaire).status_code == 401


def test_un_changement_de_role_prend_effet_immediatement(client, admin, gestionnaire):
    assert client.get(f"{BASE}/utilisateurs", headers=gestionnaire).status_code == 403
    client.put(f"{BASE}/utilisateurs/alice", headers=admin, json={"role": "admin"})
    assert client.get(f"{BASE}/utilisateurs", headers=gestionnaire).status_code == 200


# ----------------------------------------------- ce que voit un visiteur

def test_un_visiteur_lit_le_catalogue_sans_donnees_personnelles(client, gestionnaire, film):
    bluray = film["exemplaires"][0]
    client.put(f"{BASE}/films/{film['id']}/exemplaires/{bluray['id']}/pret",
               headers=gestionnaire, json={"emprunteur": "Bruno Martin"})

    reponse = client.get(f"{BASE}/films/{film['id']}")          # sans jeton

    assert reponse.status_code == 200
    exemplaire = reponse.get_json()["exemplaires"][0]
    assert exemplaire == {"id": bluray["id"], "support": "bluray", "etat": "bon", "disponible": False}
    texte = reponse.get_data(as_text=True)
    assert "Bruno" not in texte and "Étagère" not in texte and "alice" not in texte
    assert "Bruno" not in client.get(f"{BASE}/films").get_data(as_text=True)
    assert "Bruno" not in client.get(f"{BASE}/films/{film['id']}/exemplaires").get_data(as_text=True)


def test_un_visiteur_ne_voit_pas_les_prets(client, film):
    bluray = film["exemplaires"][0]
    assert client.get(f"{BASE}/prets").status_code == 401
    assert client.get(f"{BASE}/films/{film['id']}/exemplaires/{bluray['id']}/pret").status_code == 401


# ----------------------------------------------------------------- comptes

def test_cycle_de_vie_d_un_compte(client, admin):
    reponse = client.post(f"{BASE}/utilisateurs", headers=admin, json={
        "identifiant": "bob", "mot_de_passe": "bob-motdepasse-1", "role": "gestionnaire",
    })
    assert reponse.status_code == 201
    assert reponse.get_json() == {
        "identifiant": "bob", "role": "gestionnaire", "cree_le": reponse.get_json()["cree_le"],
    }

    identifiants = [u["identifiant"] for u in
                    client.get(f"{BASE}/utilisateurs", headers=admin).get_json()["utilisateurs"]]
    assert identifiants == ["admin", "bob"]

    # Changement de mot de passe : l'ancien ne marche plus, le nouveau oui.
    client.put(f"{BASE}/utilisateurs/bob", headers=admin, json={"mot_de_passe": "nouveau-motdepasse"})
    ancien = client.post(f"{BASE}/jetons", json={"identifiant": "bob", "mot_de_passe": "bob-motdepasse-1"})
    assert ancien.status_code == 401
    assert connecter(client, "bob", "nouveau-motdepasse")

    assert client.delete(f"{BASE}/utilisateurs/bob", headers=admin).status_code == 204
    assert client.delete(f"{BASE}/utilisateurs/bob", headers=admin).status_code == 404


def test_comptes_invalides_ou_en_double(client, admin):
    def creer(**champs):
        corps = {"identifiant": "carla", "mot_de_passe": "carla-motdepasse", "role": "gestionnaire"}
        corps.update(champs)
        return client.post(f"{BASE}/utilisateurs", headers=admin, json=corps).status_code

    assert creer(mot_de_passe="court") == 400
    assert creer(identifiant="Carla Dupont!") == 400
    assert creer(role="superadmin") == 400
    assert creer() == 201
    assert creer() == 409


def test_il_reste_toujours_un_administrateur(client, admin):
    assert client.delete(f"{BASE}/utilisateurs/admin", headers=admin).status_code == 409
    reponse = client.put(f"{BASE}/utilisateurs/admin", headers=admin, json={"role": "gestionnaire"})
    assert reponse.status_code == 409
    assert reponse.get_json()["erreur"]["code"] == "dernier_admin"


def test_les_mots_de_passe_ne_sont_jamais_stockes_ni_renvoyes_en_clair(base, client, admin, gestionnaire):
    comptes = list(base.utilisateurs.find())
    assert {compte["_id"] for compte in comptes} == {"admin", "alice"}
    contenu = repr(comptes)
    assert MOT_DE_PASSE_ADMIN not in contenu and MOT_DE_PASSE_GESTION not in contenu
    assert all(compte["hachage"].startswith("pbkdf2:") for compte in comptes)

    assert "hachage" not in client.get(f"{BASE}/utilisateurs", headers=admin).get_data(as_text=True)


def test_une_erreur_interne_ne_divulgue_rien(client, monkeypatch):
    def panne(nom):
        raise RuntimeError("détail interne à ne pas montrer")
    monkeypatch.setattr("videotheque_api.films.collection", panne)

    reponse = client.get(f"{BASE}/films")

    assert reponse.status_code == 500
    assert reponse.get_json()["erreur"]["code"] == "erreur_interne"
    assert "détail interne" not in reponse.get_data(as_text=True)


def test_base_injoignable_donne_503_et_rien_de_plus(client, monkeypatch):
    """MongoDB arrêté : 503 (passager, réessayez), que le site sait traiter."""
    def base_arretee(nom):
        raise ServerSelectionTimeoutError("mongo:27017 : connexion refusée")
    monkeypatch.setattr("videotheque_api.films.collection", base_arretee)

    reponse = client.get(f"{BASE}/films")

    assert reponse.status_code == 503
    assert reponse.get_json()["erreur"]["code"] == "base_indisponible"
    assert reponse.headers["Retry-After"]
    assert "27017" not in reponse.get_data(as_text=True)
