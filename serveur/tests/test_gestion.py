"""Tests des pages de gestion : formulaire -> JSON -> API, puis réaction à sa réponse."""

from conftest import connecter, csrf, film_api

FILM = "/films/f1a2b3c4d"
EXEMPLAIRE = FILM + "/exemplaires/e11111111"


def _texte(reponse):
    return reponse.get_data(as_text=True)


def _formulaire_film(client, **remplacements):
    champs = {
        "csrf": csrf(client),
        "titre": "  Ran ", "annee": "1985",
        "realisateur_prenom": "Akira", "realisateur_nom": "Kurosawa",
        "acteur_prenom": ["Tatsuya", "", "Mieko"], "acteur_nom": ["Nakadai", "", "Harada"],
        "genres": "Drame,  guerre ,",
        "duree_min": "162", "synopsis": "Un vieux seigneur.", "affiche_url": "",
    }
    champs.update(remplacements)
    return champs


# ------------------------------------------------------ création d'un film

def test_le_formulaire_devient_le_json_attendu_par_l_api(client, api):
    connecter(client, api)
    api.prevoir("POST", "/films", 201, film_api(id="f99999999", titre="Ran"))

    reponse = client.post("/films/nouveau", data=_formulaire_film(client, cle_idempotence="cle-du-formulaire"))

    appel = api.appels_vers("POST", "/films")[0]
    assert appel.corps == {
        "titre": "Ran", "annee": 1985,
        "realisateur": {"nom": "Kurosawa", "prenom": "Akira"},
        "acteurs": [{"nom": "Nakadai", "prenom": "Tatsuya"}, {"nom": "Harada", "prenom": "Mieko"}],
        "genres": ["Drame", "guerre"],
        "synopsis": "Un vieux seigneur.", "duree_min": 162, "affiche_url": None,
    }
    assert appel.entetes["Idempotency-Key"] == "cle-du-formulaire"
    assert appel.entetes["Authorization"] == "Bearer jeton-de-alice"
    assert reponse.status_code == 302 and reponse.headers["Location"] == "/films/f99999999"


def test_le_formulaire_de_creation_porte_une_cle_d_idempotence_unique(client, api):
    connecter(client, api)
    import re
    cles = {re.search(r'name="cle_idempotence" value="(\w+)"', _texte(client.get("/films/nouveau"))).group(1)
            for _ in range(3)}
    assert len(cles) == 3


def test_les_erreurs_de_l_api_sont_affichees_avec_la_saisie(client, api):
    connecter(client, api)
    api.prevoir("POST", "/films", 400, {"erreur": {
        "code": "donnees_invalides", "message": "Les données envoyées sont invalides.",
        "details": {"annee": "un nombre entier est attendu", "acteurs[1].nom": "champ obligatoire"},
    }})

    reponse = client.post("/films/nouveau", data=_formulaire_film(client, annee="mille neuf cent"))

    page = _texte(reponse)
    assert reponse.status_code == 400
    assert api.appels_vers("POST", "/films")[0].corps["annee"] == "mille neuf cent"   # transmis tel quel
    assert "un nombre entier est attendu" in page          # sous le champ
    assert "acteurs[1].nom" in page                        # erreur sans champ dédié : dans le résumé
    assert 'value="Ran"' in page and 'value="Kurosawa"' in page   # la saisie n'est pas perdue


def test_un_doublon_renvoie_vers_la_fiche_existante(client, api):
    connecter(client, api)
    api.prevoir("POST", "/films", 409, {
        "erreur": {"code": "film_deja_present", "message": "« Ran » (1985) est déjà dans la vidéothèque."},
        "existant": "f1a2b3c4d",
    })
    reponse = client.post("/films/nouveau", data=_formulaire_film(client))
    page = _texte(reponse)
    assert reponse.status_code == 409
    assert "est déjà dans la vidéothèque" in page and 'href="/films/f1a2b3c4d"' in page


# -------------------------------------------------- modification, conflit

def test_le_formulaire_de_modification_memorise_la_version_lue(client, api):
    connecter(client, api)
    api.prevoir("GET", FILM, 200, film_api(), {"ETag": '"3"'})
    page = _texte(client.get(FILM + "/modifier"))
    assert 'name="version" value="3"' in page
    assert 'value="Pulp Fiction"' in page and 'value="Tarantino"' in page


def test_la_modification_envoie_la_version_en_if_match(client, api):
    connecter(client, api)
    api.prevoir("PUT", FILM, 200, film_api(version=4), {"ETag": '"4"'})

    reponse = client.post(FILM + "/modifier", data=_formulaire_film(client, version="3"))

    assert api.appels_vers("PUT", FILM)[0].entetes["If-Match"] == '"3"'
    assert reponse.status_code == 302 and reponse.headers["Location"] == FILM


def test_conflit_de_version_rien_n_est_ecrase(client, api):
    """Scénario des deux onglets, vu du site : l'API répond 412, on montre les deux versions."""
    connecter(client, api)
    actuel = film_api(version=4, synopsis="Texte enregistré par Bob", modifie_par="bob")
    api.prevoir("PUT", FILM, 412, {
        "erreur": {"code": "version_perimee", "message": "Ce film a été modifié entre-temps."},
        "actuel": actuel,
    }, {"ETag": '"4"'})

    reponse = client.post(FILM + "/modifier", data=_formulaire_film(
        client, version="3", titre="Pulp Fiction", annee="1994", synopsis="Mon texte à moi",
    ))

    page = _texte(reponse)
    assert reponse.status_code == 409
    assert "modifié entre-temps" in page and "par bob" in page
    assert "Texte enregistré par Bob" in page and "Mon texte à moi" in page   # les deux versions
    assert 'name="version" value="4"' in page       # un nouvel envoi se fera en connaissance de cause
    assert "Remplacer par ma saisie" in page
    assert len(api.appels_vers("PUT", FILM)) == 1   # aucun second envoi automatique


def test_suppression_avec_version(client, api):
    connecter(client, api)
    api.prevoir("DELETE", FILM, 204)
    reponse = client.post(FILM + "/supprimer", data={"csrf": csrf(client), "version": "3"})
    assert api.appels_vers("DELETE", FILM)[0].entetes["If-Match"] == '"3"'
    assert reponse.headers["Location"] == "/films"


def test_suppression_refusee_si_pret_en_cours_ou_version_perimee(client, api):
    connecter(client, api)
    api.prevoir("GET", FILM, 200, film_api())

    api.prevoir("DELETE", FILM, 409, {"erreur": {"code": "pret_en_cours", "message": "Un exemplaire est prêté."}})
    reponse = client.post(FILM + "/supprimer", data={"csrf": csrf(client), "version": "3"})
    assert reponse.headers["Location"] == FILM
    assert "Un exemplaire est prêté." in _texte(client.get(FILM))

    api.prevoir("DELETE", FILM, 412, {"erreur": {"code": "version_perimee", "message": "x"}, "actuel": film_api()})
    client.post(FILM + "/supprimer", data={"csrf": csrf(client), "version": "2"})
    assert "modifié entre-temps" in _texte(client.get(FILM))


# ------------------------------------------------------------- exemplaires

def test_ajout_d_un_exemplaire(client, api):
    connecter(client, api)
    api.prevoir("GET", FILM, 200, film_api())
    api.prevoir("POST", FILM + "/exemplaires", 201, {"id": "e33333333"})

    reponse = client.post(FILM + "/exemplaires/nouveau", data={
        "csrf": csrf(client), "cle_idempotence": "cle-ex", "support": "dvd",
        "emplacement": " Étagère A1 ", "etat": "abime", "note": "",
    })

    appel = api.appels_vers("POST", FILM + "/exemplaires")[0]
    assert appel.corps == {"support": "dvd", "emplacement": "Étagère A1", "etat": "abime", "note": ""}
    assert appel.entetes["Idempotency-Key"] == "cle-ex"
    assert reponse.headers["Location"] == FILM


def test_exemplaire_invalide_reaffiche_le_formulaire(client, api):
    connecter(client, api)
    api.prevoir("GET", FILM, 200, film_api())
    api.prevoir("POST", FILM + "/exemplaires", 400, {"erreur": {
        "code": "donnees_invalides", "message": "Invalide.", "details": {"emplacement": "champ obligatoire"},
    }})
    reponse = client.post(FILM + "/exemplaires/nouveau", data={"csrf": csrf(client), "support": "dvd"})
    assert reponse.status_code == 400
    assert "champ obligatoire" in _texte(reponse)


def test_modification_et_suppression_d_un_exemplaire(client, api):
    connecter(client, api)
    api.prevoir("GET", FILM, 200, film_api())
    assert 'value="Étagère B2"' in _texte(client.get(EXEMPLAIRE + "/modifier"))
    assert client.get(FILM + "/exemplaires/e99999999/modifier").status_code == 404

    api.prevoir("PUT", EXEMPLAIRE, 200, {})
    reponse = client.post(EXEMPLAIRE + "/modifier", data={
        "csrf": csrf(client), "support": "bluray", "emplacement": "Étagère C3", "etat": "bon",
    })
    assert reponse.headers["Location"] == FILM
    assert api.appels_vers("PUT", EXEMPLAIRE)[0].corps["emplacement"] == "Étagère C3"

    api.prevoir("DELETE", EXEMPLAIRE, 204)
    assert client.post(EXEMPLAIRE + "/supprimer", data={"csrf": csrf(client)}).headers["Location"] == FILM


# -------------------------------------------------------------------- prêts

def test_pret_d_un_exemplaire(client, api):
    connecter(client, api)
    api.prevoir("GET", FILM, 200, film_api())
    assert "Prêter un exemplaire" in _texte(client.get(EXEMPLAIRE + "/preter"))

    api.prevoir("PUT", EXEMPLAIRE + "/pret", 201, {"emprunteur": "Chloé Durand"})
    reponse = client.post(EXEMPLAIRE + "/preter", data={
        "csrf": csrf(client), "emprunteur": " Chloé Durand ", "retour_prevu": "2026-12-01",
    })

    assert api.appels_vers("PUT", EXEMPLAIRE + "/pret")[0].corps == {
        "emprunteur": "Chloé Durand", "retour_prevu": "2026-12-01",
    }
    assert reponse.headers["Location"] == FILM
    assert "Exemplaire prêté à Chloé Durand" in _texte(client.get(FILM))


def test_pret_refuse_exemplaire_deja_sorti(client, api):
    connecter(client, api)
    api.prevoir("GET", FILM, 200, film_api())
    api.prevoir("PUT", EXEMPLAIRE + "/pret", 409, {"erreur": {
        "code": "exemplaire_deja_prete", "message": "Cet exemplaire est déjà prêté à Bruno Martin.",
    }})
    client.post(EXEMPLAIRE + "/preter", data={"csrf": csrf(client), "emprunteur": "Chloé Durand"})
    assert "déjà prêté à Bruno Martin" in _texte(client.get(FILM))


def test_retour_d_un_exemplaire(client, api):
    connecter(client, api)
    api.prevoir("GET", FILM, 200, film_api())
    api.prevoir("DELETE", EXEMPLAIRE + "/pret", 204)
    reponse = client.post(EXEMPLAIRE + "/rendre", data={"csrf": csrf(client)})
    assert reponse.headers["Location"] == FILM
    assert "Le retour a été enregistré" in _texte(client.get(FILM))


def test_retour_deja_enregistre_n_est_pas_une_erreur(client, api):
    """Un collègue a déjà enregistré le retour : l'API répond 404, le site l'explique."""
    connecter(client, api)
    api.prevoir("GET", "/prets", 200, {"prets": [], "total": 0})
    api.prevoir("DELETE", EXEMPLAIRE + "/pret", 404, {"erreur": {"code": "aucun_pret", "message": "x"}})

    reponse = client.post(EXEMPLAIRE + "/rendre", data={"csrf": csrf(client), "depuis": "prets"})

    assert reponse.status_code == 302 and reponse.headers["Location"] == "/prets"
    assert "avait déjà été enregistré" in _texte(client.get("/prets"))


def test_liste_des_prets(client, api):
    connecter(client, api)
    api.prevoir("GET", "/prets", 200, {"total": 1, "prets": [{
        "film": {"id": "f1a2b3c4d", "titre": "Pulp Fiction", "annee": 1994},
        "exemplaire": {"id": "e11111111", "support": "bluray", "emplacement": "Étagère B2"},
        "pret": {"emprunteur": "Bruno Martin", "date_pret": "2026-10-01",
                 "retour_prevu": "2026-10-15", "en_retard": True},
    }]})
    page = _texte(client.get("/prets"))
    assert "Bruno Martin" in page and "01/10/2026" in page and "En retard" in page


# ---------------------------------------------------------- administration

def test_gestion_des_comptes(client, api):
    connecter(client, api, role="admin", identifiant="admin")
    api.prevoir("GET", "/utilisateurs", 200, {"utilisateurs": [
        {"identifiant": "admin", "role": "admin", "cree_le": "2026-11-01T10:00:00+00:00"},
        {"identifiant": "alice", "role": "gestionnaire", "cree_le": "2026-11-02T10:00:00+00:00"},
    ]})
    page = _texte(client.get("/admin/utilisateurs"))
    assert "alice" in page and "votre compte" in page
    assert page.count("Supprimer</button>") == 1          # pas de bouton pour son propre compte

    api.prevoir("POST", "/utilisateurs", 400, {"erreur": {
        "code": "donnees_invalides", "message": "Invalide.",
        "details": {"mot_de_passe": "10 caractères au minimum"},
    }})
    reponse = client.post("/admin/utilisateurs", data={
        "csrf": csrf(client), "identifiant": "carla", "mot_de_passe": "court", "role": "gestionnaire",
    })
    page = _texte(reponse)
    assert reponse.status_code == 400
    assert "10 caractères au minimum" in page and 'value="carla"' in page
    assert 'value="court"' not in page                    # le mot de passe saisi n'est pas réaffiché

    api.prevoir("POST", "/utilisateurs", 201, {"identifiant": "carla"})
    assert client.post("/admin/utilisateurs", data={
        "csrf": csrf(client), "identifiant": "carla", "mot_de_passe": "carla-motdepasse", "role": "gestionnaire",
    }).status_code == 302

    api.prevoir("DELETE", "/utilisateurs/alice", 204)
    assert client.post("/admin/utilisateurs/alice/supprimer", data={"csrf": csrf(client)}).status_code == 302
    assert client.post("/admin/utilisateurs/..%2Fjournal/supprimer", data={"csrf": csrf(client)}).status_code == 404


def test_journal(client, api):
    connecter(client, api, role="admin", identifiant="admin")
    api.prevoir("GET", "/journal", 200, {"operations": [{
        "date": "2026-11-10T09:00:00+00:00", "utilisateur": "alice", "operation": "pret",
        "ressource": "/films/f1a2b3c4d/exemplaires/e11111111/pret",
        "id_requete": "0123456789abcdef", "emprunteur": "Bruno Martin",
    }]})
    page = _texte(client.get("/admin/journal"))
    assert "10/11/2026 à 09:00 UTC" in page
    assert "emprunteur : Bruno Martin" in page and "01234567" in page
