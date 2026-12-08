"""Tests des pages publiques et des pages de test du sujet."""

from conftest import catalogue_api, connecter, csrf, film_api


def _texte(reponse):
    return reponse.get_data(as_text=True)


# ----------------------------------------------------------------- accueil

def test_accueil_affiche_les_chiffres_et_les_derniers_ajouts(client, api):
    api.prevoir("GET", "/films", 200, catalogue_api(
        film_api(),
        film_api(id="f2", titre="Ran", cree_le="2026-11-09T10:00:00+00:00", exemplaires=[],
                 nb_exemplaires=0, nb_disponibles=0),
    ))

    page = _texte(client.get("/"))

    assert "<dt>Films</dt><dd>2</dd>" in page
    assert "<dt>Supports physiques</dt><dd>1</dd>" in page
    assert "<dt>Fichiers numériques</dt><dd>1</dd>" in page
    assert "<dt>Prêts en cours</dt><dd>1</dd>" in page
    assert page.index("Ran") < page.index("Pulp Fiction")        # le plus récent d'abord


def test_accueil_vide(client, api):
    api.prevoir("GET", "/films", 200, {"films": [], "total": 0, "genres": []})
    assert "La vidéothèque est vide" in _texte(client.get("/"))


# --------------------------------------------------------------- catalogue

def test_le_catalogue_transmet_les_filtres_a_l_api(client, api):
    api.prevoir("GET", "/films", 200, catalogue_api())

    page = _texte(client.get("/films?q=pulp&support=bluray&disponible=1&tri=-annee&pirate=1&genre="))

    # Seuls les filtres connus et non vides partent vers l'API.
    assert api.appels[-1].params == {
        "q": "pulp", "support": "bluray", "disponible": "1", "tri": "-annee",
    }
    assert 'value="pulp"' in page
    assert "1 film pour ces critères" in page


def test_un_filtre_refuse_par_l_api_donne_une_page_400(client, api):
    api.prevoir("GET", "/films", 400, {"erreur": {"code": "tri_inconnu", "message": "Tri inconnu."}})
    reponse = client.get("/films?tri=couleur")
    assert reponse.status_code == 400
    assert "Tri inconnu." in _texte(reponse)


def test_catalogue_sans_resultat(client, api):
    api.prevoir("GET", "/films", 200, {"films": [], "total": 0, "genres": []})
    assert "Aucun film ne correspond" in _texte(client.get("/films?q=zzz"))


# -------------------------------------------------------- fiche d'un film

def test_la_fiche_d_un_visiteur_n_a_aucun_bouton_de_gestion(client, api):
    public = film_api()
    for exemplaire in public["exemplaires"]:
        for champ in ("emplacement", "note", "pret"):
            del exemplaire[champ]
    del public["modifie_par"]
    api.prevoir("GET", "/films/f1a2b3c4d", 200, public)

    page = _texte(client.get("/films/f1a2b3c4d"))

    assert "Pulp Fiction" in page and "Quentin Tarantino" in page
    assert "Prêté" in page and "Disponible" in page
    for interdit in ("Modifier", "Supprimer", "Prêter", "Emplacement", "Ajouter un exemplaire"):
        assert interdit not in page


def test_la_fiche_d_un_gestionnaire_montre_prets_et_actions(client, api):
    connecter(client, api)
    api.prevoir("GET", "/films/f1a2b3c4d", 200, film_api(), {"ETag": '"3"'})

    page = _texte(client.get("/films/f1a2b3c4d"))

    assert "Bruno Martin" in page and "Étagère B2" in page
    assert "Enregistrer le retour" in page
    assert 'name="version" value="3"' in page          # version jointe au formulaire de suppression
    assert "par bob" in page
    assert api.appels[-1].entetes["Authorization"] == "Bearer jeton-de-alice"


def test_un_fichier_numerique_n_a_pas_de_bouton_preter(client, api):
    connecter(client, api)
    film = film_api()
    film["exemplaires"] = [film["exemplaires"][1]]
    api.prevoir("GET", "/films/f1a2b3c4d", 200, film)
    assert "Prêter" not in _texte(client.get("/films/f1a2b3c4d"))


def test_film_inconnu(client, api):
    reponse = client.get("/films/f00000000")
    assert reponse.status_code == 404
    assert "Page introuvable" in _texte(reponse)


def test_un_identifiant_suspect_n_atteint_jamais_l_api(client, api):
    for identifiant in ("..", "f1%2F..%2Futilisateurs", "f1;rm", "F1?x=1%23"):
        assert client.get(f"/films/{identifiant}").status_code == 404
    assert api.appels == []


def test_l_initiale_de_l_affiche_ignore_l_article(client, api):
    api.prevoir("GET", "/films", 200, catalogue_api(
        film_api(titre="Le Parrain"), film_api(id="f2", titre="L'Avventura"), film_api(id="f3", titre="Ran"),
    ))
    page = _texte(client.get("/films"))
    for initiale in ("P", "A", "R"):
        assert f'<span class="affiche__initiale" aria-hidden="true">{initiale}</span>' in page


# ------------------------------------------------------------------- santé

def test_sante(client, api):
    api.prevoir("GET", "/sante", 200, {"etat": "ok"})
    assert client.get("/sante").get_json() == {"etat": "ok", "service": "web", "api": "ok"}


# ------------------------------------------- pages de test du sujet (/tp)

def test_tp_page_html_simple(client):
    page = _texte(client.get("/tp/simple"))
    assert "<h1>Page HTML simple</h1>" in page


def test_tp_formulaire_puis_traitement(client):
    assert 'action="/tp/traitement"' in _texte(client.get("/tp/formulaire"))

    reponse = client.post("/tp/traitement", data={
        "csrf": csrf(client), "prenom": "Ada", "nom": "Lovelace", "film": "Ran",
    })

    page = _texte(reponse)
    assert reponse.status_code == 200
    assert "Bonjour <strong>Ada Lovelace</strong>" in page
    assert "<em>Ran</em>" in page


def test_tp_gabarit_alimente_par_un_fichier_json(client):
    page = _texte(client.get("/tp/videotheque"))
    assert "Pulp Fiction" in page and "Akira Kurosawa" in page
    assert "Françoise Dorléac" in page                  # accents lus depuis le fichier JSON
    assert page.count("<tr>") == 1 + 3                   # l'en-tête + un film par ligne


# ------------------------------------------------------------ statistiques

def test_page_statistiques(client, api):
    api.prevoir("GET", "/statistiques", 200, {
        "films": 3, "exemplaires": 4, "prets_en_cours": 1, "retards": 1,
        "par_support": {"dvd": 1, "bluray": 2, "vhs": 0, "numerique": 1},
        "films_sans_exemplaire": 1,
        "par_genre": [{"genre": "drame", "films": 2}, {"genre": "policier", "films": 1}],
        "par_decennie": [{"decennie": 1990, "films": 3}],
        "annee_moyenne": 1991, "duree_moyenne_min": 128,
    })
    page = client.get("/statistiques")
    texte = page.get_data(as_text=True)
    assert page.status_code == 200
    assert "<dd>1991</dd>" in texte and "128 min" in texte
    assert '<meter min="0" max="2" value="2">' in texte          # drame : barre pleine
    assert 'href="/films?genre=drame"' in texte
    assert "Années 1990" in texte and "Blu-ray" in texte
    assert "1 film du catalogue n'a encore aucun exemplaire" in texte
    assert " style=" not in texte   # aucun style en ligne (politique de sécurité du contenu)


def test_page_statistiques_catalogue_vide(client, api):
    api.prevoir("GET", "/statistiques", 200, {
        "films": 0, "exemplaires": 0, "prets_en_cours": 0, "retards": 0,
        "par_support": {"dvd": 0, "bluray": 0, "vhs": 0, "numerique": 0},
        "films_sans_exemplaire": 0, "par_genre": [], "par_decennie": [],
        "annee_moyenne": None, "duree_moyenne_min": None,
    })
    texte = client.get("/statistiques").get_data(as_text=True)
    assert "Aucun film." in texte and "<dd>—</dd>" in texte
