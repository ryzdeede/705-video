"""Tests du client de l'API : délai, ré-essais, abandon (gestion des fautes côté client)."""

import pytest
import requests

from conftest import FausseReponse

from videotheque_web.client_api import APIIndisponible

COUPURE = requests.ConnectionError("connexion refusée")
DELAI_DEPASSE = requests.Timeout("délai dépassé")


@pytest.fixture
def client_api(app, api):
    with app.app_context():
        yield app.extensions["client_api"]


def test_un_get_est_rejoue_jusqu_a_la_reponse(client_api, api):
    api.prevoir_suite("GET", "/films", [COUPURE, DELAI_DEPASSE, FausseReponse(200, {"films": []})])

    reponse = client_api.requete("GET", "/films")

    assert reponse.ok and reponse.donnees == {"films": []}
    assert len(api.appels) == 3


def test_abandon_apres_le_nombre_d_essais_prevu(client_api, api):
    api.en_panne = True

    with pytest.raises(APIIndisponible) as erreur:
        client_api.requete("GET", "/films")

    assert len(api.appels) == 3
    assert erreur.value.incertain is False       # une lecture n'a rien pu modifier


def test_le_meme_identifiant_de_requete_est_repris_a_chaque_essai(client_api, api):
    api.en_panne = True
    with pytest.raises(APIIndisponible):
        client_api.requete("GET", "/films", id_requete="requete-123")
    assert {appel.entetes["X-Request-Id"] for appel in api.appels} == {"requete-123"}


def test_un_post_sans_cle_n_est_jamais_rejoue(client_api, api):
    """Rejouer un POST pourrait créer la ressource deux fois : un seul essai."""
    api.en_panne = True

    with pytest.raises(APIIndisponible) as erreur:
        client_api.requete("POST", "/films", corps={"titre": "Ran"})

    assert len(api.appels) == 1
    assert erreur.value.incertain is True        # peut-être exécuté, on ne sait pas


def test_un_post_avec_cle_d_idempotence_est_rejoue(client_api, api):
    api.prevoir_suite("POST", "/films", [COUPURE, FausseReponse(201, {"id": "f1"})])

    reponse = client_api.requete("POST", "/films", corps={"titre": "Ran"}, cle_idempotence="cle-1")

    assert reponse.statut == 201
    assert [appel.entetes["Idempotency-Key"] for appel in api.appels] == ["cle-1", "cle-1"]


@pytest.mark.parametrize("verbe", ["PUT", "DELETE"])
def test_put_et_delete_sont_rejoues(client_api, api, verbe):
    api.prevoir_suite(verbe, "/films/f1", [COUPURE, FausseReponse(200, {})])
    assert client_api.requete(verbe, "/films/f1").ok
    assert len(api.appels) == 2


def test_une_surcharge_passagere_est_rejouee_mais_pas_une_erreur_franche(client_api, api):
    api.prevoir_suite("GET", "/films", [FausseReponse(503), FausseReponse(200, {"films": []})])
    assert client_api.requete("GET", "/films").ok
    assert len(api.appels) == 2

    api.prevoir("GET", "/prets", 500, {"erreur": {"code": "erreur_interne", "message": "x"}})
    assert client_api.requete("GET", "/prets").statut == 500
    assert len(api.appels_vers("GET", "/prets")) == 1


def test_chaque_appel_a_un_delai_maximal(client_api, api):
    api.prevoir("GET", "/films", 200, {"films": []})
    client_api.requete("GET", "/films")
    connexion, reponse = api.appels[0].delai
    assert 0 < connexion <= reponse


def test_les_entetes_portent_jeton_et_version(client_api, api):
    api.prevoir("PUT", "/films/f1", 200, {}, {"ETag": '"8"'})

    reponse = client_api.requete("PUT", "/films/f1", jeton="abc", version="7", corps={})

    entetes = api.appels[0].entetes
    assert entetes["Authorization"] == "Bearer abc"
    assert entetes["If-Match"] == '"7"'
    assert entetes["Accept"] == "application/json"
    assert reponse.version == "8"


def test_lecture_d_une_erreur_de_l_api(client_api, api):
    api.prevoir("POST", "/films", 400, {"erreur": {
        "code": "donnees_invalides", "message": "Invalide.", "details": {"titre": "champ obligatoire"},
    }})
    reponse = client_api.requete("POST", "/films", corps={})
    assert not reponse.ok
    assert reponse.code_erreur == "donnees_invalides"
    assert reponse.details == {"titre": "champ obligatoire"}


def test_reponse_sans_corps(client_api, api):
    api.prevoir("DELETE", "/films/f1", 204)
    reponse = client_api.requete("DELETE", "/films/f1")
    assert reponse.ok and reponse.donnees is None
