"""Tests des exemplaires et des prêts : hiérarchie d'URI et règles métier."""

from datetime import date, timedelta

from conftest import BASE, si_version


def _exemplaire(film, support):
    return next(e for e in film["exemplaires"] if e["support"] == support)


def _url(film, exemplaire=None, suite=""):
    url = f"{BASE}/films/{film['id']}/exemplaires"
    if exemplaire:
        url += f"/{exemplaire['id']}{suite}"
    return url


# ------------------------------------------------------------- exemplaires

def test_un_film_a_plusieurs_exemplaires(client, gestionnaire, film):
    exemplaires = client.get(_url(film), headers=gestionnaire).get_json()["exemplaires"]
    assert [e["support"] for e in exemplaires] == ["bluray", "numerique"]
    assert all(e["disponible"] for e in exemplaires)


def test_ajouter_un_exemplaire(client, gestionnaire, film):
    reponse = client.post(_url(film), headers=gestionnaire,
                          json={"support": "dvd", "emplacement": "Étagère A1", "etat": "abime"})

    assert reponse.status_code == 201
    exemplaire = reponse.get_json()
    assert exemplaire["etat"] == "abime"
    assert exemplaire["pret"] is None
    assert reponse.headers["Location"] == _url(film, exemplaire)
    # Ajouter un exemplaire fait évoluer la version du film qui le contient.
    assert reponse.headers["ETag"] == '"2"'
    assert client.get(f"{BASE}/films/{film['id']}").get_json()["nb_exemplaires"] == 3


def test_exemplaire_invalide(client, gestionnaire, film):
    reponse = client.post(_url(film), headers=gestionnaire, json={"support": "betamax"})
    details = reponse.get_json()["erreur"]["details"]
    assert reponse.status_code == 400
    assert set(details) == {"support", "emplacement"}


def test_exemplaire_d_un_film_inconnu(client, gestionnaire):
    reponse = client.post(f"{BASE}/films/f00000000/exemplaires", headers=gestionnaire,
                          json={"support": "dvd", "emplacement": "A1"})
    assert reponse.status_code == 404


def test_modifier_et_supprimer_un_exemplaire(client, gestionnaire, film):
    bluray = _exemplaire(film, "bluray")

    reponse = client.put(_url(film, bluray), headers=gestionnaire,
                         json={"support": "bluray", "emplacement": "Étagère C3", "note": "coffret"})
    assert reponse.status_code == 200
    assert reponse.get_json()["emplacement"] == "Étagère C3"

    assert client.delete(_url(film, bluray), headers=gestionnaire).status_code == 204
    assert client.get(_url(film, bluray)).status_code == 404
    assert client.delete(_url(film, bluray), headers=gestionnaire).status_code == 404


# -------------------------------------------------------------------- prêts

def test_preter_un_exemplaire_physique(client, gestionnaire, film):
    bluray = _exemplaire(film, "bluray")
    retour = (date.today() + timedelta(days=14)).isoformat()

    reponse = client.put(_url(film, bluray, "/pret"), headers=gestionnaire,
                         json={"emprunteur": "Bruno Martin", "retour_prevu": retour})

    assert reponse.status_code == 201
    pret = reponse.get_json()
    assert pret["emprunteur"] == "Bruno Martin"
    assert pret["date_pret"] == date.today().isoformat()
    assert pret["enregistre_par"] == "alice"
    assert pret["en_retard"] is False

    etat = client.get(f"{BASE}/films/{film['id']}", headers=gestionnaire).get_json()
    assert etat["nb_disponibles"] == 1          # le fichier numérique reste disponible
    assert _exemplaire(etat, "bluray")["disponible"] is False


def test_un_fichier_numerique_ne_se_prete_pas(client, gestionnaire, film):
    fichier = _exemplaire(film, "numerique")
    reponse = client.put(_url(film, fichier, "/pret"), headers=gestionnaire,
                         json={"emprunteur": "Bruno Martin"})
    assert reponse.status_code == 409
    assert reponse.get_json()["erreur"]["code"] == "exemplaire_non_pretable"


def test_preter_deux_fois_au_meme_emprunteur_est_idempotent(client, gestionnaire, film):
    url = _url(film, _exemplaire(film, "bluray"), "/pret")
    retour = (date.today() + timedelta(days=30)).isoformat()

    assert client.put(url, headers=gestionnaire, json={"emprunteur": "Bruno Martin"}).status_code == 201
    # Même demande rejouée (ou prolongation) : pas d'erreur, pas de second prêt.
    reponse = client.put(url, headers=gestionnaire,
                         json={"emprunteur": "bruno martin", "retour_prevu": retour})
    assert reponse.status_code == 200
    assert reponse.get_json()["retour_prevu"] == retour


def test_preter_un_exemplaire_deja_sorti_est_un_conflit(client, gestionnaire, film):
    url = _url(film, _exemplaire(film, "bluray"), "/pret")
    client.put(url, headers=gestionnaire, json={"emprunteur": "Bruno Martin"})

    reponse = client.put(url, headers=gestionnaire, json={"emprunteur": "Chloé Durand"})

    assert reponse.status_code == 409
    assert reponse.get_json()["erreur"]["code"] == "exemplaire_deja_prete"
    assert client.get(url, headers=gestionnaire).get_json()["emprunteur"] == "Bruno Martin"


def test_pret_invalide(client, gestionnaire, film):
    url = _url(film, _exemplaire(film, "bluray"), "/pret")
    hier = (date.today() - timedelta(days=1)).isoformat()

    assert client.put(url, headers=gestionnaire, json={}).status_code == 400
    assert client.put(url, headers=gestionnaire,
                      json={"emprunteur": "Bruno", "retour_prevu": hier}).status_code == 400
    assert client.put(url, headers=gestionnaire,
                      json={"emprunteur": "Bruno", "retour_prevu": "bientôt"}).status_code == 400


def test_retour_d_un_exemplaire(client, gestionnaire, film):
    url = _url(film, _exemplaire(film, "bluray"), "/pret")
    client.put(url, headers=gestionnaire, json={"emprunteur": "Bruno Martin"})

    assert client.delete(url, headers=gestionnaire).status_code == 204
    assert client.get(url, headers=gestionnaire).status_code == 404
    assert client.delete(url, headers=gestionnaire).status_code == 404   # rien à rendre


def test_liste_des_prets_en_cours(client, gestionnaire, film):
    bluray = _exemplaire(film, "bluray")
    client.put(_url(film, bluray, "/pret"), headers=gestionnaire, json={"emprunteur": "Bruno Martin"})

    prets = client.get(f"{BASE}/prets", headers=gestionnaire).get_json()

    assert prets["total"] == 1
    assert prets["prets"][0]["film"]["titre"] == "Pulp Fiction"
    assert prets["prets"][0]["exemplaire"]["emplacement"] == "Étagère B2"
    assert prets["prets"][0]["pret"]["emprunteur"] == "Bruno Martin"


def test_un_exemplaire_prete_protege_film_et_exemplaire(client, gestionnaire, film):
    bluray = _exemplaire(film, "bluray")
    client.put(_url(film, bluray, "/pret"), headers=gestionnaire, json={"emprunteur": "Bruno Martin"})
    actuel = client.get(f"{BASE}/films/{film['id']}").get_json()

    # On ne supprime ni l'exemplaire sorti, ni le film qui le contient.
    assert client.delete(_url(film, bluray), headers=gestionnaire).status_code == 409
    reponse = client.delete(f"{BASE}/films/{film['id']}", headers={**gestionnaire, **si_version(actuel)})
    assert reponse.status_code == 409
    assert reponse.get_json()["erreur"]["code"] == "pret_en_cours"
    # … et un disque prêté ne devient pas un fichier.
    assert client.put(_url(film, bluray), headers=gestionnaire,
                      json={"support": "numerique", "emplacement": "/nas/x.mkv"}).status_code == 409
