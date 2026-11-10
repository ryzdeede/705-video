"""Tests de la clé d'idempotence, de l'identifiant de requête et du journal."""

from conftest import BASE, film_exemple, si_version


# ------------------------------------------------------------- idempotence

def test_un_post_rejoue_avec_la_meme_cle_ne_cree_qu_un_exemplaire(client, gestionnaire, film):
    """Double-clic ou ré-essai après un délai dépassé : une seule création."""
    url = f"{BASE}/films/{film['id']}/exemplaires"
    entetes = {**gestionnaire, "Idempotency-Key": "formulaire-42"}
    corps = {"support": "dvd", "emplacement": "Étagère A1"}

    premier = client.post(url, headers=entetes, json=corps)
    second = client.post(url, headers=entetes, json=corps)

    assert premier.status_code == second.status_code == 201
    assert premier.get_json() == second.get_json()               # même ressource
    assert second.headers["Location"] == premier.headers["Location"]
    assert second.headers["Idempotent-Replayed"] == "true"
    assert client.get(f"{BASE}/films/{film['id']}").get_json()["nb_exemplaires"] == 3


def test_sans_cle_chaque_post_cree_un_exemplaire(client, gestionnaire, film):
    """Deux DVD identiques sont légitimes : sans clé, l'API ne peut pas deviner un doublon."""
    url = f"{BASE}/films/{film['id']}/exemplaires"
    corps = {"support": "dvd", "emplacement": "Étagère A1"}
    client.post(url, headers=gestionnaire, json=corps)
    client.post(url, headers=gestionnaire, json=corps)
    assert client.get(f"{BASE}/films/{film['id']}").get_json()["nb_exemplaires"] == 4


def test_deux_cles_differentes_creent_deux_exemplaires(client, gestionnaire, film):
    url = f"{BASE}/films/{film['id']}/exemplaires"
    corps = {"support": "dvd", "emplacement": "Étagère A1"}
    client.post(url, headers={**gestionnaire, "Idempotency-Key": "a"}, json=corps)
    client.post(url, headers={**gestionnaire, "Idempotency-Key": "b"}, json=corps)
    assert client.get(f"{BASE}/films/{film['id']}").get_json()["nb_exemplaires"] == 4


def test_une_erreur_n_est_pas_memorisee(client, gestionnaire):
    """Après une erreur de saisie, on doit pouvoir corriger et renvoyer avec la même clé."""
    entetes = {**gestionnaire, "Idempotency-Key": "formulaire-7"}
    assert client.post(f"{BASE}/films", headers=entetes, json={"titre": "Ran"}).status_code == 400
    assert client.post(f"{BASE}/films", headers=entetes,
                       json=film_exemple(titre="Ran", annee=1985)).status_code == 201


def test_creation_de_film_rejouee(client, gestionnaire):
    entetes = {**gestionnaire, "Idempotency-Key": "formulaire-9"}
    premier = client.post(f"{BASE}/films", headers=entetes, json=film_exemple())
    second = client.post(f"{BASE}/films", headers=entetes, json=film_exemple())

    # Sans la clé, le second envoi aurait reçu 409 (doublon) ; avec, il reçoit la même réponse.
    assert second.status_code == 201
    assert second.get_json()["id"] == premier.get_json()["id"]
    assert client.get(f"{BASE}/films").get_json()["total"] == 1


# --------------------------------------------------- identifiant de requête

def test_l_identifiant_de_requete_du_client_est_repris(client):
    reponse = client.get(f"{BASE}/sante", headers={"X-Request-Id": "abcdef12-3456"})
    assert reponse.headers["X-Request-Id"] == "abcdef12-3456"


def test_un_identifiant_de_requete_douteux_est_remplace(client):
    reponse = client.get(f"{BASE}/sante", headers={"X-Request-Id": "<script>alert(1)</script>"})
    assert "<" not in reponse.headers["X-Request-Id"]
    assert len(reponse.headers["X-Request-Id"]) == 32


# ----------------------------------------------------------------- journal

def test_le_journal_retrace_les_ecritures(client, admin, gestionnaire, film):
    client.put(f"{BASE}/films/{film['id']}",
               headers={**gestionnaire, **si_version(film), "X-Request-Id": "requete-de-test"},
               json=film_exemple(duree_min=149))
    client.post(f"{BASE}/jetons", json={"identifiant": "alice", "mot_de_passe": "mauvais-mdp-1"})

    operations = client.get(f"{BASE}/journal", headers=admin).get_json()["operations"]

    # Du plus récent au plus ancien.
    assert operations[0]["operation"] == "connexion_refusee"
    assert operations[0]["identifiant"] == "alice"
    modification = operations[1]
    assert modification["operation"] == "modification"
    assert modification["ressource"] == f"/films/{film['id']}"
    assert modification["utilisateur"] == "alice"
    assert modification["id_requete"] == "requete-de-test"
    assert any(op["operation"] == "creation" and op.get("titre") == "Pulp Fiction"
               for op in operations)


def test_le_journal_ne_contient_aucun_mot_de_passe(client, admin):
    client.post(f"{BASE}/jetons", json={"identifiant": "admin", "mot_de_passe": "secret-saisi-1"})
    assert "secret-saisi-1" not in client.get(f"{BASE}/journal", headers=admin).get_data(as_text=True)


def test_limite_du_journal(client, admin):
    assert len(client.get(f"{BASE}/journal?limite=1", headers=admin).get_json()["operations"]) == 1
    assert client.get(f"{BASE}/journal?limite=beaucoup", headers=admin).status_code == 400
