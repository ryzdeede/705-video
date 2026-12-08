"""Ressources « films », « exemplaires » et « prêts » de l'API REST.

Hiérarchie des ressources (cours, chap. VI : une URI par ressource) :

    /films                                    la collection
    /films/<id>                               un film (l'œuvre)
    /films/<id>/exemplaires                   ses exemplaires (disque, fichier…)
    /films/<id>/exemplaires/<id>              un exemplaire
    /films/<id>/exemplaires/<id>/pret         le prêt en cours de cet exemplaire
    /prets                                    vue d'ensemble des prêts en cours

Correspondance CRUD <-> verbes HTTP : POST crée, GET lit, PUT remplace,
DELETE supprime.

Écritures concurrentes : chaque film porte un numéro de version, renvoyé dans
l'en-tête ETag. Pour modifier ou supprimer un film, le client doit renvoyer la
version qu'il a lue (en-tête If-Match). Si quelqu'un a modifié le film entre-temps,
la version ne correspond plus et l'API répond 412 au lieu d'écraser.
"""

from datetime import date

from flask import Blueprint, jsonify, request, url_for

from .erreurs import ErreurAPI
from .idempotence import idempotent
from .journal import journaliser
from .outils import corps_json, maintenant_iso, nouvel_identifiant, sans_accents, stockage
from .securite import role_requis, utilisateur_courant
from .validation import (
    SUPPORTS,
    SUPPORTS_PHYSIQUES,
    valider_exemplaire,
    valider_film,
    valider_pret,
)

bp = Blueprint("films", __name__)

TRIS = ("titre", "annee", "-annee", "recent")
CHAMPS_FILM = ("id", "version", "titre", "annee", "realisateur", "acteurs", "genres",
               "synopsis", "duree_min", "affiche_url", "cree_le", "modifie_le")


# --------------------------------------------------------- représentations

def _representer_pret(pret):
    if pret is None:
        return None
    retour = pret.get("retour_prevu")
    return {**pret, "en_retard": bool(retour) and retour < date.today().isoformat()}


def representer_exemplaire(exemplaire, complet):
    """Ce que l'API montre d'un exemplaire.

    Un visiteur anonyme voit qu'un exemplaire existe et s'il est disponible,
    mais ni son emplacement ni le nom de l'emprunteur (donnée personnelle).
    """
    vue = {
        "id": exemplaire["id"],
        "support": exemplaire["support"],
        "etat": exemplaire["etat"],
        "disponible": exemplaire["pret"] is None,
    }
    if complet:
        vue["emplacement"] = exemplaire["emplacement"]
        vue["note"] = exemplaire["note"]
        vue["pret"] = _representer_pret(exemplaire["pret"])
    return vue


def representer_film(film, complet):
    vue = {champ: film[champ] for champ in CHAMPS_FILM}
    vue["exemplaires"] = [representer_exemplaire(e, complet) for e in film["exemplaires"]]
    vue["nb_exemplaires"] = len(vue["exemplaires"])
    vue["nb_disponibles"] = sum(1 for e in vue["exemplaires"] if e["disponible"])
    if complet:
        vue["modifie_par"] = film.get("modifie_par")
    return vue


def _etag(film):
    return f'"{film["version"]}"'


def _reponse_film(film, statut=200):
    reponse = jsonify(representer_film(film, complet=utilisateur_courant() is not None))
    reponse.status_code = statut
    reponse.headers["ETag"] = _etag(film)
    return reponse


def _reponse_exemplaire(film, exemplaire, statut=200):
    reponse = jsonify(representer_exemplaire(exemplaire, complet=True))
    reponse.status_code = statut
    reponse.headers["ETag"] = _etag(film)  # version du film qui contient l'exemplaire
    return reponse


# ------------------------------------------------------------- utilitaires

def _trouver_film(donnees, id_film):
    for film in donnees["films"]:
        if film["id"] == id_film:
            return film
    raise ErreurAPI(404, "film_introuvable", "Ce film n'existe pas (ou plus).")


def _trouver_exemplaire(film, id_exemplaire):
    for exemplaire in film["exemplaires"]:
        if exemplaire["id"] == id_exemplaire:
            return exemplaire
    raise ErreurAPI(404, "exemplaire_introuvable", "Cet exemplaire n'existe pas (ou plus).")


def _cle_doublon(film):
    return (sans_accents(film["titre"]), film["annee"])


def _refuser_doublon(donnees, champs, sauf=None):
    """Deux films de même titre et même année : presque sûrement une double saisie."""
    for film in donnees["films"]:
        if film["id"] != sauf and _cle_doublon(film) == _cle_doublon(champs):
            raise ErreurAPI(
                409, "film_deja_present",
                f"« {film['titre']} » ({film['annee']}) est déjà dans la vidéothèque.",
                existant=film["id"],
            )


def _verifier_version(film):
    """Contrôle optimiste de concurrence : le client a-t-il la dernière version ?"""
    attendu = request.headers.get("If-Match")
    if attendu is None:
        raise ErreurAPI(
            428, "version_requise",
            "Indiquez la version lue (en-tête If-Match) pour modifier ce film.",
        )
    attendu = attendu.strip()
    if attendu == "*":
        return
    if attendu.removeprefix("W/").strip('"') != str(film["version"]):
        raise ErreurAPI(
            412, "version_perimee", "Ce film a été modifié entre-temps.",
            entetes={"ETag": _etag(film)},
            actuel=representer_film(film, complet=True),
        )


def _marquer_modification(film):
    film["version"] += 1
    film["modifie_le"] = maintenant_iso()
    film["modifie_par"] = utilisateur_courant()["identifiant"]


def _nouvel_exemplaire(champs, film):
    deja_pris = {e["id"] for e in film["exemplaires"]}
    return {"id": nouvel_identifiant("e", deja_pris), **champs, "pret": None}


# ------------------------------------------------------------------- films

@bp.get("/films")
def lister_films():
    """Lecture de la collection, avec recherche et filtres en paramètres d'URL."""
    recherche = sans_accents(request.args.get("q", "").strip())
    genre = request.args.get("genre", "").strip().lower()
    support = request.args.get("support", "")
    disponible = request.args.get("disponible", "") in ("1", "true", "oui")
    tri = request.args.get("tri", "titre")
    if tri not in TRIS:
        raise ErreurAPI(400, "tri_inconnu", "Tris possibles : " + ", ".join(TRIS))
    if support and support not in SUPPORTS:
        raise ErreurAPI(400, "support_inconnu", "Supports possibles : " + ", ".join(SUPPORTS))

    tous = stockage("films").lire()["films"]

    def correspond(film):
        if recherche:
            personnes = [film["realisateur"] or {}] + film["acteurs"]
            texte = " ".join(
                [film["titre"]] + [f"{p.get('prenom', '')} {p.get('nom', '')}" for p in personnes]
            )
            if recherche not in sans_accents(texte):
                return False
        if genre and genre not in film["genres"]:
            return False
        if support and all(e["support"] != support for e in film["exemplaires"]):
            return False
        if disponible and all(e["pret"] is not None for e in film["exemplaires"]):
            return False
        return True

    films = [film for film in tous if correspond(film)]
    if tri == "titre":
        films.sort(key=lambda f: sans_accents(f["titre"]))
    elif tri == "recent":
        films.sort(key=lambda f: f["cree_le"], reverse=True)
    else:
        films.sort(key=lambda f: f["annee"], reverse=tri.startswith("-"))

    complet = utilisateur_courant() is not None
    return jsonify({
        "films": [representer_film(film, complet) for film in films],
        "total": len(films),
        # Tous les genres connus, pour que le site puisse proposer un filtre.
        "genres": sorted({g for film in tous for g in film["genres"]}),
    })


@bp.post("/films")
@role_requis("gestionnaire")
@idempotent
def creer_film():
    champs, exemplaires = valider_film(corps_json(), avec_exemplaires=True)
    with stockage("films").transaction() as donnees:
        _refuser_doublon(donnees, champs)
        maintenant = maintenant_iso()
        film = {
            "id": nouvel_identifiant("f", {f["id"] for f in donnees["films"]}),
            "version": 1,
            **champs,
            "exemplaires": [],
            "cree_le": maintenant,
            "modifie_le": maintenant,
            "modifie_par": utilisateur_courant()["identifiant"],
        }
        for exemplaire in exemplaires:
            film["exemplaires"].append(_nouvel_exemplaire(exemplaire, film))
        donnees["films"].append(film)

    journaliser("creation", f"/films/{film['id']}", titre=film["titre"])
    reponse = _reponse_film(film, 201)
    reponse.headers["Location"] = url_for("films.lire_film", id_film=film["id"])
    return reponse


@bp.get("/films/<id_film>")
def lire_film(id_film):
    film = _trouver_film(stockage("films").lire(), id_film)
    return _reponse_film(film)


@bp.put("/films/<id_film>")
@role_requis("gestionnaire")
def remplacer_film(id_film):
    """Remplace les champs descriptifs du film. Les exemplaires ont leurs propres routes."""
    champs = valider_film(corps_json())
    with stockage("films").transaction() as donnees:
        film = _trouver_film(donnees, id_film)
        _verifier_version(film)
        _refuser_doublon(donnees, champs, sauf=id_film)
        film.update(champs)
        _marquer_modification(film)

    journaliser("modification", f"/films/{id_film}", version=film["version"])
    return _reponse_film(film)


@bp.delete("/films/<id_film>")
@role_requis("gestionnaire")
def supprimer_film(id_film):
    with stockage("films").transaction() as donnees:
        film = _trouver_film(donnees, id_film)
        _verifier_version(film)
        if any(e["pret"] is not None for e in film["exemplaires"]):
            raise ErreurAPI(
                409, "pret_en_cours",
                "Un exemplaire de ce film est prêté : enregistrez son retour d'abord.",
            )
        donnees["films"].remove(film)

    journaliser("suppression", f"/films/{id_film}", titre=film["titre"])
    return "", 204


# ------------------------------------------------------------- exemplaires

@bp.get("/films/<id_film>/exemplaires")
def lister_exemplaires(id_film):
    film = _trouver_film(stockage("films").lire(), id_film)
    complet = utilisateur_courant() is not None
    return jsonify({
        "exemplaires": [representer_exemplaire(e, complet) for e in film["exemplaires"]],
    })


@bp.post("/films/<id_film>/exemplaires")
@role_requis("gestionnaire")
@idempotent
def creer_exemplaire(id_film):
    champs = valider_exemplaire(corps_json())
    with stockage("films").transaction() as donnees:
        film = _trouver_film(donnees, id_film)
        exemplaire = _nouvel_exemplaire(champs, film)
        film["exemplaires"].append(exemplaire)
        _marquer_modification(film)

    journaliser("creation", f"/films/{id_film}/exemplaires/{exemplaire['id']}",
                support=exemplaire["support"])
    reponse = _reponse_exemplaire(film, exemplaire, 201)
    reponse.headers["Location"] = url_for(
        "films.lire_exemplaire", id_film=id_film, id_exemplaire=exemplaire["id"]
    )
    return reponse


@bp.get("/films/<id_film>/exemplaires/<id_exemplaire>")
def lire_exemplaire(id_film, id_exemplaire):
    film = _trouver_film(stockage("films").lire(), id_film)
    exemplaire = _trouver_exemplaire(film, id_exemplaire)
    complet = utilisateur_courant() is not None
    return jsonify(representer_exemplaire(exemplaire, complet))


@bp.put("/films/<id_film>/exemplaires/<id_exemplaire>")
@role_requis("gestionnaire")
def remplacer_exemplaire(id_film, id_exemplaire):
    champs = valider_exemplaire(corps_json())
    with stockage("films").transaction() as donnees:
        film = _trouver_film(donnees, id_film)
        exemplaire = _trouver_exemplaire(film, id_exemplaire)
        if exemplaire["pret"] is not None and champs["support"] not in SUPPORTS_PHYSIQUES:
            raise ErreurAPI(
                409, "pret_en_cours",
                "Cet exemplaire est prêté : il ne peut pas devenir un fichier numérique.",
            )
        exemplaire.update(champs)
        _marquer_modification(film)

    journaliser("modification", f"/films/{id_film}/exemplaires/{id_exemplaire}")
    return _reponse_exemplaire(film, exemplaire)


@bp.delete("/films/<id_film>/exemplaires/<id_exemplaire>")
@role_requis("gestionnaire")
def supprimer_exemplaire(id_film, id_exemplaire):
    with stockage("films").transaction() as donnees:
        film = _trouver_film(donnees, id_film)
        exemplaire = _trouver_exemplaire(film, id_exemplaire)
        if exemplaire["pret"] is not None:
            raise ErreurAPI(
                409, "pret_en_cours",
                "Cet exemplaire est prêté : enregistrez son retour d'abord.",
            )
        film["exemplaires"].remove(exemplaire)
        _marquer_modification(film)

    journaliser("suppression", f"/films/{id_film}/exemplaires/{id_exemplaire}")
    return "", 204


# -------------------------------------------------------------------- prêts

@bp.get("/films/<id_film>/exemplaires/<id_exemplaire>/pret")
@role_requis("gestionnaire")
def lire_pret(id_film, id_exemplaire):
    film = _trouver_film(stockage("films").lire(), id_film)
    exemplaire = _trouver_exemplaire(film, id_exemplaire)
    if exemplaire["pret"] is None:
        raise ErreurAPI(404, "aucun_pret", "Cet exemplaire n'est pas prêté.")
    return jsonify(_representer_pret(exemplaire["pret"]))


@bp.put("/films/<id_film>/exemplaires/<id_exemplaire>/pret")
@role_requis("gestionnaire")
def enregistrer_pret(id_film, id_exemplaire):
    """Prête l'exemplaire (201), ou met à jour le prêt du même emprunteur (200).

    PUT est idempotent : renvoyer deux fois la même demande ne change rien de plus.
    En revanche, prêter à quelqu'un d'autre un exemplaire déjà sorti est un
    conflit (409) : c'est ce qui protège deux gestionnaires qui prêteraient le
    même disque en même temps.
    """
    champs = valider_pret(corps_json())
    with stockage("films").transaction() as donnees:
        film = _trouver_film(donnees, id_film)
        exemplaire = _trouver_exemplaire(film, id_exemplaire)
        if exemplaire["support"] not in SUPPORTS_PHYSIQUES:
            raise ErreurAPI(
                409, "exemplaire_non_pretable",
                "Un fichier numérique ne se prête pas : seul un support physique sort de l'étagère.",
            )
        pret = exemplaire["pret"]
        if pret is None:
            statut = 201
            exemplaire["pret"] = {
                **champs,
                "date_pret": date.today().isoformat(),
                "enregistre_par": utilisateur_courant()["identifiant"],
            }
        elif sans_accents(pret["emprunteur"]) == sans_accents(champs["emprunteur"]):
            statut = 200
            pret["retour_prevu"] = champs["retour_prevu"]
        else:
            raise ErreurAPI(
                409, "exemplaire_deja_prete",
                f"Cet exemplaire est déjà prêté à {pret['emprunteur']}.",
            )
        _marquer_modification(film)

    journaliser("pret", f"/films/{id_film}/exemplaires/{id_exemplaire}/pret",
                emprunteur=champs["emprunteur"])
    reponse = jsonify(_representer_pret(exemplaire["pret"]))
    reponse.status_code = statut
    reponse.headers["ETag"] = _etag(film)
    return reponse


@bp.delete("/films/<id_film>/exemplaires/<id_exemplaire>/pret")
@role_requis("gestionnaire")
def enregistrer_retour(id_film, id_exemplaire):
    with stockage("films").transaction() as donnees:
        film = _trouver_film(donnees, id_film)
        exemplaire = _trouver_exemplaire(film, id_exemplaire)
        if exemplaire["pret"] is None:
            raise ErreurAPI(404, "aucun_pret", "Cet exemplaire n'est pas prêté.")
        emprunteur = exemplaire["pret"]["emprunteur"]
        exemplaire["pret"] = None
        _marquer_modification(film)

    journaliser("retour", f"/films/{id_film}/exemplaires/{id_exemplaire}/pret",
                emprunteur=emprunteur)
    return "", 204


@bp.get("/prets")
@role_requis("gestionnaire")
def lister_prets():
    """Tous les prêts en cours, les plus anciens d'abord."""
    prets = []
    for film in stockage("films").lire()["films"]:
        for exemplaire in film["exemplaires"]:
            if exemplaire["pret"] is not None:
                prets.append({
                    "film": {"id": film["id"], "titre": film["titre"], "annee": film["annee"]},
                    "exemplaire": {
                        "id": exemplaire["id"],
                        "support": exemplaire["support"],
                        "emplacement": exemplaire["emplacement"],
                    },
                    "pret": _representer_pret(exemplaire["pret"]),
                })
    prets.sort(key=lambda p: p["pret"]["date_pret"])
    return jsonify({"prets": prets, "total": len(prets)})
