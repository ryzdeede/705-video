"""Tests de sécurité du site : session, CSRF, contrôle d'accès, en-têtes, échappement."""

import pytest

from conftest import catalogue_api, connecter, csrf, film_api

from videotheque_web import creer_app


def _texte(reponse):
    return reponse.get_data(as_text=True)


# --------------------------------------------------------------- connexion

def test_connexion_reussie_ouvre_une_session(client, api):
    reponse = connecter(client, api, role="admin", identifiant="admin")

    assert reponse.headers["Location"] == "/"
    with client.session_transaction() as session:
        assert session["utilisateur"] == {"identifiant": "admin", "role": "admin"}
        assert session["jeton"] == "jeton-de-admin"
    # Le site n'a rien vérifié lui-même : il a transmis les identifiants à l'API.
    assert api.appels_vers("POST", "/jetons")[0].corps == {
        "identifiant": "admin", "mot_de_passe": "mot-de-passe-1",
    }


def test_la_session_est_renouvelee_a_la_connexion(client, api):
    jeton_avant = csrf(client)
    connecter(client, api)
    assert csrf(client) != jeton_avant


def test_connexion_refusee(client, api):
    api.prevoir("POST", "/jetons", 401, {"erreur": {"code": "identifiants_invalides", "message": "x"}})

    reponse = client.post("/connexion", data={
        "csrf": csrf(client), "identifiant": "alice", "mot_de_passe": "mauvais-secret",
    })

    page = _texte(reponse)
    assert reponse.status_code == 401
    assert "Identifiant ou mot de passe incorrect" in page
    assert 'value="alice"' in page
    assert "mauvais-secret" not in page                 # un mot de passe n'est jamais réaffiché
    with client.session_transaction() as session:
        assert "utilisateur" not in session


def test_compte_bloque(client, api):
    api.prevoir("POST", "/jetons", 429, {"erreur": {"code": "compte_bloque", "message": "x"}},
                {"Retry-After": "290"})
    reponse = client.post("/connexion", data={
        "csrf": csrf(client), "identifiant": "alice", "mot_de_passe": "mot-de-passe-1",
    })
    assert "réessayez dans 5 min" in _texte(reponse)


def test_redirection_vers_la_page_demandee_apres_connexion(client, api):
    reponse = client.get("/films/nouveau")
    assert reponse.status_code == 302
    assert reponse.headers["Location"] == "/connexion?suivant=/films/nouveau"

    api.prevoir("POST", "/jetons", 201, {
        "jeton": "j", "utilisateur": {"identifiant": "alice", "role": "gestionnaire"},
    })
    reponse = client.post("/connexion", data={
        "csrf": csrf(client), "identifiant": "alice", "mot_de_passe": "mot-de-passe-1",
        "suivant": "/films/nouveau",
    })
    assert reponse.headers["Location"] == "/films/nouveau"


@pytest.mark.parametrize("piege", [
    "https://site-pirate.example/", "//site-pirate.example/", "/\\site-pirate.example", "javascript:alert(1)",
])
def test_pas_de_redirection_vers_un_autre_site(client, api, piege):
    api.prevoir("POST", "/jetons", 201, {
        "jeton": "j", "utilisateur": {"identifiant": "alice", "role": "gestionnaire"},
    })
    reponse = client.post("/connexion", data={
        "csrf": csrf(client), "identifiant": "alice", "mot_de_passe": "mot-de-passe-1",
        "suivant": piege,
    })
    assert reponse.headers["Location"] == "/"


def test_deconnexion(client, api):
    connecter(client, api)
    reponse = client.post("/deconnexion", data={"csrf": csrf(client)})
    assert reponse.status_code == 302
    with client.session_transaction() as session:
        assert "utilisateur" not in session and "jeton" not in session


def test_jeton_refuse_par_l_api_ferme_la_session(client, api):
    """Jeton expiré ou compte supprimé : l'API répond 401, le site redemande la connexion."""
    connecter(client, api)
    api.prevoir("GET", "/prets", 401, {"erreur": {"code": "jeton_invalide", "message": "x"}})

    reponse = client.get("/prets")

    assert reponse.status_code == 302
    assert reponse.headers["Location"].startswith("/connexion")
    with client.session_transaction() as session:
        assert "jeton" not in session
    assert "session a expiré" in _texte(client.get("/connexion"))


# -------------------------------------------------------------------- CSRF

@pytest.mark.parametrize("chemin", [
    "/connexion", "/deconnexion", "/films/nouveau", "/films/f1a2b3c4d/supprimer",
    "/films/f1a2b3c4d/exemplaires/e11111111/rendre", "/admin/utilisateurs", "/tp/traitement",
])
def test_un_formulaire_sans_jeton_csrf_est_refuse(client, api, chemin):
    connecter(client, api, role="admin")
    nombre_d_appels = len(api.appels)

    sans_jeton = client.post(chemin, data={"titre": "Film forgé"})
    faux_jeton = client.post(chemin, data={"titre": "Film forgé", "csrf": "devine"})

    assert sans_jeton.status_code == faux_jeton.status_code == 400
    assert "Formulaire expiré ou invalide" in _texte(sans_jeton)
    assert len(api.appels) == nombre_d_appels            # rien n'est parti vers l'API


# --------------------------------------------------------- contrôle d'accès

@pytest.mark.parametrize("chemin", [
    "/films/nouveau", "/films/f1a2b3c4d/modifier", "/prets", "/admin/utilisateurs", "/admin/journal",
    "/films/f1a2b3c4d/exemplaires/nouveau", "/films/f1a2b3c4d/exemplaires/e11111111/preter",
])
def test_un_visiteur_est_renvoye_a_la_connexion(client, api, chemin):
    reponse = client.get(chemin)
    assert reponse.status_code == 302
    assert reponse.headers["Location"].startswith("/connexion?suivant=")
    assert api.appels == []


@pytest.mark.parametrize("chemin", ["/admin/utilisateurs", "/admin/journal"])
def test_un_gestionnaire_n_entre_pas_dans_l_administration(client, api, chemin):
    connecter(client, api, role="gestionnaire")
    nombre_d_appels = len(api.appels)
    reponse = client.get(chemin)
    assert reponse.status_code == 403
    assert "Accès refusé" in _texte(reponse)
    assert len(api.appels) == nombre_d_appels


def test_un_refus_de_l_api_devient_une_page_403(client, api):
    """Même si le site laissait passer, c'est l'API qui a le dernier mot."""
    connecter(client, api, role="admin")
    api.prevoir("GET", "/utilisateurs", 403, {"erreur": {"code": "droits_insuffisants", "message": "x"}})
    assert client.get("/admin/utilisateurs").status_code == 403


def test_le_menu_suit_le_role(client, api):
    api.prevoir("GET", "/films", 200, catalogue_api())
    assert ">Prêts<" not in _texte(client.get("/films"))

    connecter(client, api, role="gestionnaire")
    page = _texte(client.get("/films"))
    assert ">Prêts<" in page and ">Comptes<" not in page

    connecter(client, api, role="admin", identifiant="admin")
    assert ">Comptes<" in _texte(client.get("/films"))


# ------------------------------------------------------ en-têtes et cookie

def test_en_tetes_de_securite(client, api):
    api.prevoir("GET", "/films", 200, catalogue_api())
    entetes = client.get("/films").headers

    politique = entetes["Content-Security-Policy"]
    assert "default-src 'self'" in politique
    assert "script-src 'self'" in politique and "unsafe-inline" not in politique
    assert "frame-ancestors 'none'" in politique
    assert entetes["X-Content-Type-Options"] == "nosniff"
    assert entetes["X-Frame-Options"] == "DENY"


def test_aucun_script_ni_style_en_ligne_dans_les_pages(client, api):
    connecter(client, api)
    api.prevoir("GET", "/films", 200, catalogue_api())
    api.prevoir("GET", "/films/f1a2b3c4d", 200, film_api(), {"ETag": '"3"'})
    for chemin in ("/", "/films", "/films/f1a2b3c4d", "/films/f1a2b3c4d/modifier", "/connexion"):
        page = _texte(client.get(chemin))
        assert "<script>" not in page and " style=" not in page and " onclick=" not in page, chemin


def test_le_cookie_de_session_est_protege(client, api):
    reponse = connecter(client, api)
    cookie = reponse.headers["Set-Cookie"]
    assert cookie.startswith("videotheque=")
    assert "HttpOnly" in cookie and "SameSite=Lax" in cookie


def test_le_cookie_est_reserve_a_https_derriere_le_proxy(tmp_path, monkeypatch):
    monkeypatch.setenv("COOKIE_SECURISE", "1")
    app = creer_app({"SECRET_KEY": "x" * 40, "REPERTOIRE_CACHE": str(tmp_path)})
    assert app.config["SESSION_COOKIE_SECURE"] is True


def test_les_pages_d_un_utilisateur_connecte_ne_sont_pas_mises_en_cache(client, api):
    api.prevoir("GET", "/films", 200, catalogue_api())
    assert "Cache-Control" not in client.get("/films").headers
    connecter(client, api)
    assert client.get("/films").headers["Cache-Control"] == "no-store"


def test_le_site_refuse_de_demarrer_sans_cle_de_session(monkeypatch):
    monkeypatch.delenv("CLE_SESSION", raising=False)
    with pytest.raises(RuntimeError):
        creer_app()


# ------------------------------------------------------------- échappement

def test_un_titre_malveillant_est_affiche_comme_du_texte(client, api):
    piege = '<script>alert("xss")</script>'
    api.prevoir("GET", "/films", 200, catalogue_api(film_api(titre=piege, synopsis=piege)))
    api.prevoir("GET", "/films/f1a2b3c4d", 200, film_api(titre=piege, synopsis=piege))

    for chemin in ("/", "/films", "/films/f1a2b3c4d"):
        page = _texte(client.get(chemin))
        assert piege not in page
        assert "&lt;script&gt;" in page


def test_une_saisie_malveillante_dans_le_formulaire_du_tp_est_echappee(client):
    reponse = client.post("/tp/traitement", data={
        "csrf": csrf(client), "prenom": "<img src=x onerror=alert(1)>", "nom": "", "film": "",
    })
    page = _texte(reponse)
    assert "<img src=x" not in page and "&lt;img src=x" in page


def test_une_erreur_interne_ne_montre_aucun_detail(app, client, api, monkeypatch):
    def panne(*arguments, **options):
        raise RuntimeError("détail interne à ne pas montrer")
    monkeypatch.setattr(api, "request", panne)

    reponse = client.get("/films")

    assert reponse.status_code == 500
    page = _texte(reponse)
    assert "Erreur interne" in page and "détail interne" not in page
