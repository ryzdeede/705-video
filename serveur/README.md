# Site de la vidéothèque

Tiers présentation : un site Flask + Jinja. Il met en forme et affiche ; il ne
stocke aucune donnée. Tout ce qu'il montre vient de l'API REST, dont il ne
connaît que l'adresse (`API_URL`).

## Contenu

| Élément | Rôle |
|---|---|
| `app.py` | Point d'entrée chargé par gunicorn |
| `videotheque_web/client_api.py` | Client de l'API : délai maximal, ré-essais, abandon |
| `videotheque_web/cache.py` | Copie de secours du catalogue, pour le mode dégradé |
| `videotheque_web/securite.py` | Session, CSRF, contrôle d'accès, en-têtes |
| `videotheque_web/vues/` | Les pages : catalogue, gestion, compte, administration, tests du sujet |
| `templates/` | Gabarits Jinja (`base.html` hérité par toutes les pages) |
| `static/` | Feuille de style, script facultatif, icône |
| `donnees_tp/` | Fichier JSON d'essai de la page `/tp/videotheque` |
| `tests/` | Tests unitaires, avec une API simulée |

## Pages

| Adresse | Contenu |
|---|---|
| `/`, `/films`, `/films/<id>` | Accueil, catalogue, fiche d'un film |
| `/films/nouveau`, `/films/<id>/modifier` | Formulaires d'un film (gestionnaire) |
| `/films/<id>/exemplaires/…` | Exemplaires : ajout, modification, prêt, retour |
| `/prets` | Prêts en cours (gestionnaire) |
| `/films/importer` | Importer un film depuis TMDb (ou Wikidata) : recherche par titre, affiches, fiche pré-remplie (gestionnaire) |
| `/statistiques` | La vidéothèque en chiffres |
| `/connexion` | Connexion |
| `/admin/utilisateurs`, `/admin/journal` | Comptes et journal (administrateur) |
| `/tp/` | Les trois pages de test du conteneur demandées par le sujet |
| `/sante` | État du site et de l'API |

## Lancer sans Docker

L'API doit tourner (voir son dépôt), par exemple sur le port 5000.

```bash
pip install -r requirements.txt
```

```bash
CLE_SESSION=$(openssl rand -hex 32) API_URL=http://127.0.0.1:5000/api/v1 gunicorn --bind 127.0.0.1:8080 app:app
```

## Configuration

| Variable | Rôle | Défaut |
|---|---|---|
| `CLE_SESSION` | Clé qui signe le cookie de session (32 caractères au moins) | obligatoire |
| `API_URL` | Adresse de l'API | `http://127.0.0.1:5001/api/v1` |
| `DELAI_API_S`, `ESSAIS_API` | Délai de réponse et nombre d'essais vers l'API | `4`, `3` |
| `COOKIE_SECURISE` | `1` : cookie réservé à HTTPS | `0` |
| `DERRIERE_PROXY` | `1` : faire confiance aux en-têtes du frontal | `0` |
| `REPERTOIRE_CACHE` | Répertoire de la copie de secours | répertoire temporaire |

## Tests

```bash
python -m pytest
```

Les tests n'ont pas besoin de l'API : le client HTTP est remplacé par une
fausse API qui répond ce que le test a prévu. Ils couvrent aussi le
comportement du site quand l'API est en panne.
