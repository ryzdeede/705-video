"""Tests de concurrence au niveau de l'API : plusieurs requêtes en même temps.

Chaque fil d'exécution joue le rôle d'un client différent. Une barrière fait
partir toutes les requêtes au même instant pour provoquer la collision.
Ces tests demandent un vrai MongoDB : c'est lui qui arbitre les collisions.
"""

import threading

from conftest import BASE, film_exemple, si_version, vrai_mongo_requis

pytestmark = vrai_mongo_requis

NOMBRE = 12


def _lancer_ensemble(travail):
    """Exécute travail(numero) dans NOMBRE fils qui démarrent en même temps."""
    barriere = threading.Barrier(NOMBRE)
    resultats = [None] * NOMBRE

    def executer(numero):
        barriere.wait()
        resultats[numero] = travail(numero)

    fils = [threading.Thread(target=executer, args=(numero,)) for numero in range(NOMBRE)]
    for fil in fils:
        fil.start()
    for fil in fils:
        fil.join(timeout=60)
    return resultats


def test_ajouts_simultanes_aucun_exemplaire_perdu(app, gestionnaire, film):
    url = f"{BASE}/films/{film['id']}/exemplaires"

    def ajouter(numero):
        reponse = app.test_client().post(
            url, headers=gestionnaire, json={"support": "dvd", "emplacement": f"Carton {numero}"}
        )
        return reponse.status_code

    assert _lancer_ensemble(ajouter) == [201] * NOMBRE

    etat = app.test_client().get(f"{BASE}/films/{film['id']}", headers=gestionnaire).get_json()
    emplacements = {e["emplacement"] for e in etat["exemplaires"]}
    assert emplacements >= {f"Carton {numero}" for numero in range(NOMBRE)}
    assert len({e["id"] for e in etat["exemplaires"]}) == 2 + NOMBRE     # identifiants uniques
    assert etat["version"] == 1 + NOMBRE                                # une version par écriture


def test_modifications_simultanees_une_seule_gagne(app, gestionnaire, film):
    """Tous ont lu la version 1 : un seul PUT passe, les autres reçoivent 412."""
    url = f"{BASE}/films/{film['id']}"

    def modifier(numero):
        reponse = app.test_client().put(
            url, headers={**gestionnaire, **si_version(film)},
            json=film_exemple(synopsis=f"Version du client {numero}"),
        )
        return reponse.status_code

    statuts = _lancer_ensemble(modifier)

    assert statuts.count(200) == 1
    assert statuts.count(412) == NOMBRE - 1
    assert app.test_client().get(url).get_json()["version"] == 2


def test_prets_simultanes_un_seul_emprunteur(app, gestionnaire, film):
    """Douze gestionnaires prêtent le même disque à douze personnes : un seul prêt."""
    bluray = film["exemplaires"][0]
    url = f"{BASE}/films/{film['id']}/exemplaires/{bluray['id']}/pret"

    def preter(numero):
        reponse = app.test_client().put(
            url, headers=gestionnaire, json={"emprunteur": f"Emprunteur {numero}"}
        )
        return reponse.status_code

    statuts = _lancer_ensemble(preter)

    assert statuts.count(201) == 1
    assert statuts.count(409) == NOMBRE - 1


def test_creations_simultanees_du_meme_film_un_seul_cree(app, gestionnaire):
    def creer(numero):
        return app.test_client().post(
            f"{BASE}/films", headers=gestionnaire, json=film_exemple()
        ).status_code

    statuts = _lancer_ensemble(creer)

    assert statuts.count(201) == 1
    assert statuts.count(409) == NOMBRE - 1


def test_meme_cle_d_idempotence_en_simultane_une_seule_creation(app, gestionnaire, film):
    url = f"{BASE}/films/{film['id']}/exemplaires"

    def ajouter(numero):
        reponse = app.test_client().post(
            url, headers={**gestionnaire, "Idempotency-Key": "double-clic"},
            json={"support": "dvd", "emplacement": "Étagère A1"},
        )
        return reponse.status_code, reponse.get_json()["id"]

    resultats = _lancer_ensemble(ajouter)

    assert {statut for statut, _ in resultats} == {201}
    assert len({identifiant for _, identifiant in resultats}) == 1
    etat = app.test_client().get(f"{BASE}/films/{film['id']}").get_json()
    assert etat["nb_exemplaires"] == 3
