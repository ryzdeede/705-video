"""Tests de la couche MongoDB : documents, index, écriture sans perte.

On regarde ici ce qui est réellement écrit dans la base, et comment l'API se
comporte quand quelqu'un d'autre écrit au même moment.
"""

import multiprocessing
from datetime import datetime

import pymongo
import pytest
from flask import g
from pymongo.errors import DuplicateKeyError

from conftest import (
    BASE,
    MONGO_URL_TESTS,
    config_de_test,
    film_exemple,
    vrai_mongo_requis,
)
from videotheque_api import creer_app
from videotheque_api.base import modifier_document
from videotheque_api.erreurs import ErreurAPI
from videotheque_api.films import _modifier_film, _nouvel_exemplaire

# ------------------------------------------------------------ les documents


def test_un_film_est_un_seul_document_qui_contient_ses_exemplaires(base, film):
    document = base.films.find_one({"_id": film["id"]})

    assert document["titre"] == "Pulp Fiction"
    assert [e["support"] for e in document["exemplaires"]] == ["bluray", "numerique"]
    assert document["exemplaires"][0]["pret"] is None
    assert base.films.count_documents({}) == 1     # pas de collection « exemplaires » à part


def test_le_pret_est_range_dans_l_exemplaire(base, client, gestionnaire, film):
    bluray = film["exemplaires"][0]
    client.put(f"{BASE}/films/{film['id']}/exemplaires/{bluray['id']}/pret",
               headers=gestionnaire, json={"emprunteur": "Bruno Martin"})

    document = base.films.find_one({"_id": film["id"]})
    assert document["exemplaires"][0]["pret"]["emprunteur"] == "Bruno Martin"


def test_les_champs_techniques_ne_sortent_pas_de_l_api(base, client, film):
    document = base.films.find_one({"_id": film["id"]})
    assert document["titre_cle"] == "pulp fiction"
    assert "tarantino" in document["recherche"]

    renvoye = client.get(f"{BASE}/films/{film['id']}").get_json()
    assert "titre_cle" not in renvoye and "recherche" not in renvoye and "_id" not in renvoye
    assert renvoye["id"] == film["id"]


def test_les_accents_sont_conserves_tels_quels(base, client, gestionnaire):
    client.post(f"{BASE}/films", headers=gestionnaire,
                json=film_exemple(titre="Le Fabuleux Destin d'Amélie Poulain", annee=2001))
    document = base.films.find_one({"annee": 2001})
    assert document["titre"] == "Le Fabuleux Destin d'Amélie Poulain"
    assert document["titre_cle"] == "le fabuleux destin d'amelie poulain"


def test_l_identifiant_d_un_compte_est_l_id_du_document(base, admin):
    compte = base.utilisateurs.find_one({"_id": "admin"})
    assert compte["role"] == "admin"


def test_les_index_existent(base, film):
    """Les règles d'unicité et d'effacement sont confiées à MongoDB lui-même."""
    index_films = base.films.index_information()
    assert index_films["un_seul_film_par_titre_et_annee"]["unique"] is True

    index_cles = base.idempotence.index_information()
    assert index_cles["oubli_apres_24_h"]["expireAfterSeconds"] == 24 * 3600


def test_l_index_unique_refuse_un_doublon_meme_sans_passer_par_l_api(base, film):
    copie = base.films.find_one({"_id": film["id"]})
    copie["_id"] = "f-copie"
    with pytest.raises(DuplicateKeyError):
        base.films.insert_one(copie)


def test_une_cle_d_idempotence_est_datee_pour_etre_oubliee(base, client, gestionnaire, film):
    client.post(f"{BASE}/films/{film['id']}/exemplaires",
                headers={**gestionnaire, "Idempotency-Key": "formulaire-1"},
                json={"support": "dvd", "emplacement": "Étagère A1"})
    cle = base.idempotence.find_one()
    assert cle["etat"] == "terminee"
    assert isinstance(cle["date"], datetime)     # l'index TTL ne lit que des dates


def test_le_journal_est_une_collection(base, client, gestionnaire, film):
    entree = base.journal.find_one({"operation": "creation", "titre": "Pulp Fiction"})
    assert entree["ressource"] == f"/films/{film['id']}"
    assert entree["utilisateur"] == "alice"


def test_sante_interroge_la_base(client, film):
    sante = client.get(f"{BASE}/sante").get_json()
    assert sante["base"] == "ok" and sante["films"] == 1


def test_l_api_refuse_de_demarrer_sans_adresse_de_base(client_mongo):
    with pytest.raises(RuntimeError, match="MONGO_URL"):
        creer_app(config_de_test(client_mongo, MONGO_CLIENT=None, MONGO_URL=None))


# ---------------------------------------------------- écriture sans perte


def test_une_ecriture_concurrente_n_est_pas_perdue(app, base, film):
    """Quelqu'un modifie le film entre notre lecture et notre écriture.

    Notre remplacement échoue (la version a changé), on relit et on rejoue :
    les deux modifications sont dans la base.
    """
    passages = []

    def operation(document):
        passages.append(document["version"])
        if len(passages) == 1:
            # Un autre processus écrit pendant que nous travaillons.
            base.films.update_one({"_id": film["id"]},
                                  {"$set": {"synopsis": "écrit par l'autre"}, "$inc": {"version": 1}})
        document["duree_min"] = 160

    with app.test_request_context():
        document, _ = modifier_document("films", film["id"], operation, lambda: ErreurAPI(404, "x", "x"))

    assert passages == [1, 2]                         # rejouée sur la version fraîche
    enregistre = base.films.find_one({"_id": film["id"]})
    assert enregistre["synopsis"] == "écrit par l'autre"
    assert enregistre["duree_min"] == 160
    assert enregistre["version"] == 3


def test_trop_de_conflits_donne_503(app, base, film):
    def operation(document):
        base.films.update_one({"_id": film["id"]}, {"$inc": {"version": 1}})

    with app.test_request_context(), pytest.raises(ErreurAPI) as erreur:
        modifier_document("films", film["id"], operation, lambda: ErreurAPI(404, "x", "x"))
    assert erreur.value.statut == 503


def test_suppression_puis_modification_simultanee(client, gestionnaire, film, base):
    """Le film disparaît pendant qu'on le modifie : 404, et rien n'est recréé."""
    base.films.delete_one({"_id": film["id"]})
    reponse = client.post(f"{BASE}/films/{film['id']}/exemplaires", headers=gestionnaire,
                          json={"support": "dvd", "emplacement": "Étagère A1"})
    assert reponse.status_code == 404
    assert base.films.count_documents({}) == 0


# ------------------------------------------------ plusieurs processus réels


def _ajouter_des_exemplaires(id_film, nombre):
    """Travail d'un processus : sa propre application, sa propre connexion."""
    client = pymongo.MongoClient(MONGO_URL_TESTS)
    app = creer_app(config_de_test(client))
    champs = {"support": "dvd", "etat": "bon", "emplacement": "Carton", "note": None}

    def ajouter(film):
        film["exemplaires"].append(_nouvel_exemplaire(champs, film))

    with app.test_request_context():
        g.utilisateur = {"identifiant": "processus", "role": "gestionnaire"}
        for _ in range(nombre):
            _modifier_film(id_film, ajouter)
    client.close()


@vrai_mongo_requis
def test_aucune_mise_a_jour_perdue_entre_processus(base, film):
    """Le cas réel : plusieurs workers gunicorn écrivent le même document."""
    contexte = multiprocessing.get_context("spawn")
    processus = [contexte.Process(target=_ajouter_des_exemplaires, args=(film["id"], 15))
                 for _ in range(6)]
    for p in processus:
        p.start()
    for p in processus:
        p.join(timeout=120)

    assert all(p.exitcode == 0 for p in processus)
    document = base.films.find_one({"_id": film["id"]})
    assert len(document["exemplaires"]) == 2 + 6 * 15
    assert document["version"] == 1 + 6 * 15
