"""Tests de GET /statistiques : la vidéothèque en chiffres."""

from datetime import date, timedelta

from conftest import BASE, film_exemple


def _statistiques(client, **options):
    reponse = client.get(f"{BASE}/statistiques", **options)
    assert reponse.status_code == 200
    return reponse.get_json()


def test_catalogue_vide(client):
    stats = _statistiques(client)
    assert stats["films"] == 0 and stats["exemplaires"] == 0
    assert stats["par_support"] == {"dvd": 0, "bluray": 0, "vhs": 0, "numerique": 0}
    assert stats["par_genre"] == [] and stats["par_decennie"] == []
    assert stats["annee_moyenne"] is None and stats["duree_moyenne_min"] is None


def test_les_chiffres_du_catalogue(client, gestionnaire, film):
    # film : Pulp Fiction (1994, 154 min, policier), un Blu-ray et un fichier.
    client.post(f"{BASE}/films", headers=gestionnaire, json=film_exemple(
        titre="Ran", annee=1985, duree_min=None, genres=["Drame", "Guerre"],
        realisateur={"nom": "Kurosawa", "prenom": "Akira"}, acteurs=[],
    ))
    client.post(f"{BASE}/films", headers=gestionnaire, json=film_exemple(
        titre="Heat", annee=1995, duree_min=170, genres=["Policier", "Drame"], acteurs=[],
        realisateur={"nom": "Mann", "prenom": "Michael"},
    ))

    stats = _statistiques(client)
    assert stats["films"] == 3
    assert stats["exemplaires"] == 2
    assert stats["par_support"] == {"dvd": 0, "bluray": 1, "vhs": 0, "numerique": 1}
    assert stats["films_sans_exemplaire"] == 2
    # Les plus fréquents d'abord, à égalité par ordre alphabétique.
    assert stats["par_genre"] == [
        {"genre": "drame", "films": 2}, {"genre": "policier", "films": 2},
        {"genre": "guerre", "films": 1},
    ]
    assert stats["par_decennie"] == [{"decennie": 1980, "films": 1}, {"decennie": 1990, "films": 2}]
    assert stats["annee_moyenne"] == round((1994 + 1985 + 1995) / 3)
    assert stats["duree_moyenne_min"] == round((154 + 170) / 2)   # le film sans durée est ignoré


def test_prets_et_retards(base, client, gestionnaire, film):
    bluray = next(e for e in film["exemplaires"] if e["support"] == "bluray")
    adresse = f"{BASE}/films/{film['id']}/exemplaires/{bluray['id']}/pret"
    dans_huit_jours = (date.today() + timedelta(days=8)).isoformat()
    client.put(adresse, headers=gestionnaire, json={"emprunteur": "Bruno Martin",
                                                     "retour_prevu": dans_huit_jours})
    stats = _statistiques(client)
    assert stats["prets_en_cours"] == 1 and stats["retards"] == 0

    # L'API refuse une date de retour passée : on vieillit le prêt directement dans la base.
    base.films.update_one({"_id": film["id"], "exemplaires.id": bluray["id"]},
                          {"$set": {"exemplaires.$.pret.retour_prevu": "2000-01-01"}})
    assert _statistiques(client)["retards"] == 1


def test_aucune_donnee_personnelle(client, gestionnaire, film):
    """Lisible sans être connecté : seulement des totaux, ni emprunteur ni emplacement."""
    bluray = next(e for e in film["exemplaires"] if e["support"] == "bluray")
    client.put(f"{BASE}/films/{film['id']}/exemplaires/{bluray['id']}/pret",
               headers=gestionnaire, json={"emprunteur": "Bruno Martin"})
    texte = client.get(f"{BASE}/statistiques").get_data(as_text=True)
    assert "Bruno" not in texte and "Étagère" not in texte
