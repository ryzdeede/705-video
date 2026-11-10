"""Tests de la couche de stockage : verrou, écriture atomique, reprise."""

import json
import multiprocessing
import os
import threading

import pytest

from videotheque_api.stockage import StockageJSON


@pytest.fixture
def stockage(tmp_path):
    return StockageJSON(tmp_path / "donnees.json", {"compteur": 0, "liste": []})


def test_fichier_absent_renvoie_la_valeur_par_defaut(stockage):
    assert stockage.lire() == {"compteur": 0, "liste": []}


def test_la_valeur_par_defaut_n_est_pas_partagee(stockage):
    stockage.lire()["liste"].append("x")
    assert stockage.lire()["liste"] == []


def test_une_transaction_enregistre_les_modifications(stockage):
    with stockage.transaction() as donnees:
        donnees["compteur"] = 7
    assert stockage.lire()["compteur"] == 7


def test_une_exception_annule_la_transaction(stockage):
    with stockage.transaction() as donnees:
        donnees["compteur"] = 1

    with pytest.raises(RuntimeError):
        with stockage.transaction() as donnees:
            donnees["compteur"] = 99
            raise RuntimeError("panne au milieu de l'opération")

    assert stockage.lire()["compteur"] == 1


def test_les_accents_sont_ecrits_en_utf8(stockage):
    with stockage.transaction() as donnees:
        donnees["liste"].append("Amélie Poulain")
    with open(stockage.chemin, encoding="utf-8") as fichier:
        assert "Amélie Poulain" in fichier.read()


def test_aucun_fichier_temporaire_ne_traine(stockage, tmp_path):
    for valeur in range(5):
        with stockage.transaction() as donnees:
            donnees["compteur"] = valeur
    restes = [nom for nom in os.listdir(tmp_path) if nom.startswith(".tmp-")]
    assert restes == []


def test_reprise_sur_la_sauvegarde_si_le_fichier_est_corrompu(stockage):
    with stockage.transaction() as donnees:
        donnees["compteur"] = 1
    with stockage.transaction() as donnees:
        donnees["compteur"] = 2

    # Simulation d'une corruption : le fichier principal ne contient plus du JSON.
    with open(stockage.chemin, "w", encoding="utf-8") as fichier:
        fichier.write('{"compteur": 2, "lis')

    # La sauvegarde contient l'état précédant la dernière écriture.
    assert stockage.lire()["compteur"] == 1


def test_le_fichier_reste_du_json_valide_apres_ecriture(stockage):
    with stockage.transaction() as donnees:
        donnees["liste"] = list(range(1000))
    with open(stockage.chemin, encoding="utf-8") as fichier:
        assert json.load(fichier)["liste"][-1] == 999


# ------------------------------------------------------------ concurrence

def _incrementer(chemin, repetitions):
    """Travail d'un processus : lire-modifier-écrire le compteur, plusieurs fois."""
    stockage = StockageJSON(chemin, {"compteur": 0})
    for _ in range(repetitions):
        with stockage.transaction() as donnees:
            donnees["compteur"] += 1


def test_aucune_mise_a_jour_perdue_entre_processus(tmp_path):
    """Le cas réel : plusieurs workers gunicorn écrivent le même fichier."""
    chemin = str(tmp_path / "compteur.json")
    contexte = multiprocessing.get_context("fork")
    processus = [contexte.Process(target=_incrementer, args=(chemin, 50)) for _ in range(8)]
    for p in processus:
        p.start()
    for p in processus:
        p.join(timeout=60)

    assert all(p.exitcode == 0 for p in processus)
    assert StockageJSON(chemin, {}).lire()["compteur"] == 8 * 50


def test_aucune_mise_a_jour_perdue_entre_fils_d_execution(tmp_path):
    chemin = str(tmp_path / "compteur.json")
    fils = [threading.Thread(target=_incrementer, args=(chemin, 50)) for _ in range(8)]
    for fil in fils:
        fil.start()
    for fil in fils:
        fil.join(timeout=60)

    assert StockageJSON(chemin, {}).lire()["compteur"] == 8 * 50
