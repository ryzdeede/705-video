"""Tests des routes /films : CRUD, codes HTTP, validation, recherche, versions."""

from conftest import BASE, film_exemple, si_version


# ------------------------------------------------------------------ santé

def test_sante(client):
    reponse = client.get(f"{BASE}/sante")
    assert reponse.status_code == 200
    assert reponse.get_json()["etat"] == "ok"


def test_les_reponses_declarent_json_utf8(client):
    reponse = client.get(f"{BASE}/films")
    assert reponse.headers["Content-Type"] == "application/json; charset=utf-8"
    assert reponse.headers["X-Content-Type-Options"] == "nosniff"


def test_route_inconnue_renvoie_une_erreur_json(client):
    reponse = client.get(f"{BASE}/inconnu")
    assert reponse.status_code == 404
    assert "erreur" in reponse.get_json()


def test_verbe_non_prevu_renvoie_405(client):
    assert client.patch(f"{BASE}/films").status_code == 405


# --------------------------------------------------------------- création

def test_creer_un_film(client, gestionnaire):
    reponse = client.post(f"{BASE}/films", headers=gestionnaire, json=film_exemple())

    assert reponse.status_code == 201
    film = reponse.get_json()
    assert film["titre"] == "Pulp Fiction"
    assert film["version"] == 1
    assert film["genres"] == ["policier"]          # normalisé en minuscules
    assert film["exemplaires"] == []
    assert film["modifie_par"] == "alice"
    assert reponse.headers["ETag"] == '"1"'
    # Location pointe sur la ressource créée, qu'on peut relire.
    assert reponse.headers["Location"] == f"{BASE}/films/{film['id']}"
    assert client.get(reponse.headers["Location"]).status_code == 200


def test_les_accents_traversent_l_api(client, gestionnaire):
    corps = film_exemple(titre="Le Fabuleux Destin d'Amélie Poulain", annee=2001,
                         realisateur={"nom": "Jeunet", "prenom": "Jean-Pierre"})
    reponse = client.post(f"{BASE}/films", headers=gestionnaire, json=corps)
    assert "Amélie" in reponse.get_data(as_text=True)   # pas de é dans la réponse


def test_creer_sans_titre_est_refuse(client, gestionnaire):
    corps = film_exemple()
    del corps["titre"]
    reponse = client.post(f"{BASE}/films", headers=gestionnaire, json=corps)

    assert reponse.status_code == 400
    erreur = reponse.get_json()["erreur"]
    assert erreur["code"] == "donnees_invalides"
    assert "titre" in erreur["details"]


def test_toutes_les_erreurs_de_saisie_sont_signalees_ensemble(client, gestionnaire):
    reponse = client.post(f"{BASE}/films", headers=gestionnaire, json={
        "titre": "", "annee": "1994", "realisateur": {"prenom": "Quentin"},
        "acteurs": [{"nom": "Travolta"}, {"prenom": "Uma"}],
        "affiche_url": "javascript:alert(1)", "champ_surprise": 1,
    })

    details = reponse.get_json()["erreur"]["details"]
    assert set(details) == {
        "titre", "annee", "realisateur.nom", "acteurs[1].nom", "affiche_url", "champ_surprise",
    }


def test_annee_hors_bornes_et_booleen_refuses(client, gestionnaire):
    for annee in (1500, 3000, True, 19.94):
        reponse = client.post(f"{BASE}/films", headers=gestionnaire, json=film_exemple(annee=annee))
        assert reponse.status_code == 400, annee


def test_corps_non_json_refuse(client, gestionnaire):
    reponse = client.post(f"{BASE}/films", headers=gestionnaire, data="titre=Ran")
    assert reponse.status_code == 415

    reponse = client.post(f"{BASE}/films", headers=gestionnaire, data="{pas du json",
                          content_type="application/json")
    assert reponse.status_code == 400


def test_corps_trop_gros_refuse(client, gestionnaire):
    reponse = client.post(f"{BASE}/films", headers=gestionnaire,
                          json=film_exemple(synopsis="x" * 100_000))
    assert reponse.status_code == 413


def test_un_doublon_est_refuse(client, gestionnaire, film):
    # Même film saisi une seconde fois, avec une casse et des espaces différents.
    reponse = client.post(f"{BASE}/films", headers=gestionnaire,
                          json=film_exemple(titre="  pulp   FICTION "))

    assert reponse.status_code == 409
    assert reponse.get_json()["erreur"]["code"] == "film_deja_present"
    assert reponse.get_json()["existant"] == film["id"]


def test_meme_titre_autre_annee_est_accepte(client, gestionnaire, film):
    reponse = client.post(f"{BASE}/films", headers=gestionnaire, json=film_exemple(annee=2024))
    assert reponse.status_code == 201


# ---------------------------------------------------------------- lecture

def test_lire_un_film(client, film):
    reponse = client.get(f"{BASE}/films/{film['id']}")
    assert reponse.status_code == 200
    assert reponse.get_json()["titre"] == "Pulp Fiction"
    assert reponse.headers["ETag"] == '"1"'


def test_film_inconnu(client):
    reponse = client.get(f"{BASE}/films/f00000000")
    assert reponse.status_code == 404
    assert reponse.get_json()["erreur"]["code"] == "film_introuvable"


def _titres(reponse):
    return [film["titre"] for film in reponse.get_json()["films"]]


def test_lister_rechercher_filtrer_trier(client, gestionnaire, film):
    client.post(f"{BASE}/films", headers=gestionnaire, json=film_exemple(
        titre="Le Fabuleux Destin d'Amélie Poulain", annee=2001, genres=["comédie"],
        realisateur={"nom": "Jeunet", "prenom": "Jean-Pierre"},
        acteurs=[{"nom": "Tautou", "prenom": "Audrey"}],
        exemplaires=[{"support": "dvd", "emplacement": "Étagère A1"}],
    ))
    client.post(f"{BASE}/films", headers=gestionnaire, json=film_exemple(
        titre="Ran", annee=1985, genres=["drame"],
        realisateur={"nom": "Kurosawa", "prenom": "Akira"}, acteurs=[],
    ))

    tout = client.get(f"{BASE}/films").get_json()
    assert tout["total"] == 3
    assert tout["genres"] == ["comédie", "drame", "policier"]
    assert _titres(client.get(f"{BASE}/films")) == [
        "Le Fabuleux Destin d'Amélie Poulain", "Pulp Fiction", "Ran",
    ]

    # Recherche sans tenir compte des accents ni de la casse, dans le titre et les personnes.
    assert _titres(client.get(f"{BASE}/films?q=amelie")) == ["Le Fabuleux Destin d'Amélie Poulain"]
    assert _titres(client.get(f"{BASE}/films?q=KUROSAWA")) == ["Ran"]
    assert _titres(client.get(f"{BASE}/films?q=uma thurman")) == ["Pulp Fiction"]

    assert _titres(client.get(f"{BASE}/films?genre=drame")) == ["Ran"]
    assert _titres(client.get(f"{BASE}/films?support=dvd")) == ["Le Fabuleux Destin d'Amélie Poulain"]
    assert _titres(client.get(f"{BASE}/films?disponible=1")) == [
        "Le Fabuleux Destin d'Amélie Poulain", "Pulp Fiction",
    ]
    assert _titres(client.get(f"{BASE}/films?tri=annee")) == [
        "Ran", "Pulp Fiction", "Le Fabuleux Destin d'Amélie Poulain",
    ]
    assert _titres(client.get(f"{BASE}/films?tri=-annee"))[0] == "Le Fabuleux Destin d'Amélie Poulain"

    assert client.get(f"{BASE}/films?tri=couleur").status_code == 400
    assert client.get(f"{BASE}/films?support=betamax").status_code == 400


# ----------------------------------------------------------- modification

def test_modifier_un_film(client, gestionnaire, film):
    reponse = client.put(f"{BASE}/films/{film['id']}", headers={**gestionnaire, **si_version(film)},
                         json=film_exemple(duree_min=149))

    assert reponse.status_code == 200
    modifie = reponse.get_json()
    assert modifie["duree_min"] == 149
    assert modifie["version"] == 2
    assert reponse.headers["ETag"] == '"2"'
    assert len(modifie["exemplaires"]) == 2      # PUT ne touche pas aux exemplaires


def test_modifier_sans_version_est_refuse(client, gestionnaire, film):
    reponse = client.put(f"{BASE}/films/{film['id']}", headers=gestionnaire, json=film_exemple())
    assert reponse.status_code == 428
    assert reponse.get_json()["erreur"]["code"] == "version_requise"


def test_modifier_avec_une_version_perimee_est_refuse(client, gestionnaire, film):
    """Le scénario des deux onglets : le second ne doit pas écraser le premier."""
    url = f"{BASE}/films/{film['id']}"
    version_lue = si_version(film)           # les deux onglets ont lu la version 1

    premier = client.put(url, headers={**gestionnaire, **version_lue},
                         json=film_exemple(synopsis="Texte du premier onglet"))
    second = client.put(url, headers={**gestionnaire, **version_lue},
                        json=film_exemple(synopsis="Texte du second onglet"))

    assert premier.status_code == 200
    assert second.status_code == 412
    corps = second.get_json()
    assert corps["erreur"]["code"] == "version_perimee"
    # L'API joint l'état actuel pour que le site montre la différence.
    assert corps["actuel"]["synopsis"] == "Texte du premier onglet"
    assert second.headers["ETag"] == '"2"'
    assert client.get(url).get_json()["synopsis"] == "Texte du premier onglet"


def test_modifier_vers_un_doublon_est_refuse(client, gestionnaire, film):
    autre = client.post(f"{BASE}/films", headers=gestionnaire,
                        json=film_exemple(titre="Ran", annee=1985)).get_json()
    reponse = client.put(f"{BASE}/films/{autre['id']}", headers={**gestionnaire, **si_version(autre)},
                         json=film_exemple())
    assert reponse.status_code == 409


def test_modifier_un_film_inconnu(client, gestionnaire):
    reponse = client.put(f"{BASE}/films/f00000000", headers={**gestionnaire, "If-Match": '"1"'},
                         json=film_exemple())
    assert reponse.status_code == 404


# ------------------------------------------------------------ suppression

def test_supprimer_un_film(client, gestionnaire, film):
    url = f"{BASE}/films/{film['id']}"
    reponse = client.delete(url, headers={**gestionnaire, **si_version(film)})

    assert reponse.status_code == 204
    assert reponse.get_data() == b""
    assert client.get(url).status_code == 404


def test_supprimer_exige_la_version(client, gestionnaire, film):
    url = f"{BASE}/films/{film['id']}"
    assert client.delete(url, headers=gestionnaire).status_code == 428
    assert client.delete(url, headers={**gestionnaire, "If-Match": '"41"'}).status_code == 412
    assert client.get(url).status_code == 200
