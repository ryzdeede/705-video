"""Tests du comportement du site quand l'API est en panne (tolérance aux fautes)."""

import json
import os

from conftest import catalogue_api, connecter, csrf, film_api


def _texte(reponse):
    return reponse.get_data(as_text=True)


def test_sans_copie_de_secours_page_d_explication(client, api):
    api.en_panne = True

    reponse = client.get("/films")

    assert reponse.status_code == 503
    assert reponse.headers["Retry-After"] == "30"
    page = _texte(reponse)
    assert "Le service de données ne répond pas" in page
    assert "Traceback" not in page and "ConnectionError" not in page


def test_le_catalogue_reste_consultable_grace_a_la_copie(client, api):
    api.prevoir("GET", "/films", 200, catalogue_api())
    assert "Mode dégradé" not in _texte(client.get("/films"))    # passage normal : copie enregistrée

    api.en_panne = True
    reponse = client.get("/films")

    page = _texte(reponse)
    assert reponse.status_code == 200
    assert "Mode dégradé" in page and "lecture seule" in page
    assert "Pulp Fiction" in page
    assert "<fieldset disabled>" in page                          # filtres désactivés

    accueil = _texte(client.get("/"))
    assert "Mode dégradé" in accueil and "Pulp Fiction" in accueil


def test_la_fiche_d_un_film_vient_aussi_de_la_copie(client, api):
    api.prevoir("GET", "/films", 200, catalogue_api())
    client.get("/films")
    api.en_panne = True

    reponse = client.get("/films/f1a2b3c4d")

    assert reponse.status_code == 200
    assert "Mode dégradé" in _texte(reponse) and "Tarantino" in _texte(reponse)
    assert client.get("/films/f77777777").status_code == 503      # film absent de la copie


def test_la_copie_ne_contient_que_des_donnees_publiques(app, client, api):
    """La liste a été demandée par un gestionnaire : la copie servie à tous ne doit
    contenir ni emprunteur, ni emplacement."""
    connecter(client, api)
    api.prevoir("GET", "/films", 200, catalogue_api())
    assert "Bruno Martin" not in _texte(client.get("/films"))    # la liste ne l'affiche pas…

    chemin = os.path.join(app.config["REPERTOIRE_CACHE"], "catalogue_secours.json")
    with open(chemin, encoding="utf-8") as fichier:
        contenu = fichier.read()
    assert "Bruno Martin" not in contenu and "Étagère" not in contenu and "bob" not in contenu
    exemplaire = json.loads(contenu)["films"][0]["exemplaires"][0]
    assert set(exemplaire) == {"id", "support", "etat", "disponible"}


def test_en_mode_degrade_aucun_bouton_d_ecriture(client, api):
    connecter(client, api)
    api.prevoir("GET", "/films", 200, catalogue_api())
    client.get("/films")
    api.en_panne = True

    liste = _texte(client.get("/films"))
    fiche = _texte(client.get("/films/f1a2b3c4d"))

    assert "Ajouter un film" not in liste
    for bouton in ("Modifier", "Supprimer", "Ajouter un exemplaire", "Enregistrer le retour"):
        assert bouton not in fiche


def test_une_recherche_ne_remplace_pas_la_copie(app, client, api):
    api.prevoir("GET", "/films", 200, catalogue_api(film_api(), film_api(id="f2", titre="Ran")))
    client.get("/films")
    api.prevoir("GET", "/films", 200, catalogue_api(film_api(id="f2", titre="Ran")))
    client.get("/films?q=ran")                                    # liste partielle : pas de copie

    api.en_panne = True
    assert "Pulp Fiction" in _texte(client.get("/films"))


def test_ecriture_pendant_la_panne_message_d_incertitude(client, api):
    connecter(client, api)
    api.en_panne = True

    reponse = client.post("/films/f1a2b3c4d/supprimer", data={"csrf": csrf(client), "version": "3"})

    assert reponse.status_code == 503
    assert "a peut-être été enregistrée" in _texte(reponse)
    assert len(api.appels_vers("DELETE", "/films/f1a2b3c4d")) == 3   # DELETE est rejouable


def test_le_site_se_retablit_quand_l_api_revient(client, api):
    api.prevoir("GET", "/films", 200, catalogue_api())
    client.get("/films")
    api.en_panne = True
    assert "Mode dégradé" in _texte(client.get("/films"))

    api.en_panne = False
    assert "Mode dégradé" not in _texte(client.get("/films"))


def test_la_sante_du_site_ne_depend_pas_de_l_api(client, api):
    api.en_panne = True
    reponse = client.get("/sante")
    assert reponse.status_code == 200
    assert reponse.get_json() == {"etat": "ok", "service": "web", "api": "indisponible"}


def test_une_erreur_500_de_l_api_est_traitee_comme_une_panne(client, api):
    api.prevoir("GET", "/films", 500, {"erreur": {"code": "erreur_interne", "message": "x"}})
    assert client.get("/films").status_code == 503
