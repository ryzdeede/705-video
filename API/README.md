# API de la vidéothèque

Tiers d'accès aux données : une API REST (Flask) sur une base MongoDB. C'est le
seul composant qui parle à la base ; le site web et les scripts passent par ses
routes HTTP, en JSON.

## Contenu

| Élément | Rôle |
|---|---|
| `app.py` | Point d'entrée chargé par gunicorn |
| `videotheque_api/base.py` | Connexion à MongoDB, index, réécriture sans perte (contrôle de version) |
| `videotheque_api/films.py` | Routes des films, exemplaires et prêts |
| `videotheque_api/comptes.py` | Routes des jetons, comptes et journal |
| `videotheque_api/statistiques.py` | Totaux du catalogue |
| `videotheque_api/securite.py` | Mots de passe, jetons signés, rôles |
| `videotheque_api/validation.py` | Contrôle des données reçues |
| `videotheque_api/idempotence.py` | Un `POST` rejoué ne crée pas deux fois |
| `videotheque_api/journal.py` | Trace de chaque écriture |
| `jeu_demo/films.json` | Le fichier de la vidéothèque de démonstration |
| `scripts/charger_demo.py` | Envoie ce fichier à l'API, film par film |
| `scripts/demo_concurrence.py` | Montre les mises à jour perdues sans contrôle de version |
| `tests/` | Tests unitaires |

## Données dans MongoDB

```text
videotheque                      la base
├── films                        un document par film, ses exemplaires et leurs prêts dedans
├── utilisateurs                 un document par compte (_id = identifiant)
├── idempotence                  réponses mémorisées des POST, effacées au bout de 24 h
└── journal                      une entrée par écriture
```

## Routes

Toutes sous `/api/v1`, en JSON.

| Ressource | Routes |
|---|---|
| Films | `GET`, `POST /films` · `GET`, `PUT`, `DELETE /films/<id>` |
| Exemplaires | `GET`, `POST /films/<id>/exemplaires` · `GET`, `PUT`, `DELETE /films/<id>/exemplaires/<id>` |
| Prêt d'un exemplaire | `GET`, `PUT`, `DELETE /films/<id>/exemplaires/<id>/pret` |
| Prêts en cours | `GET /prets` |
| Statistiques | `GET /statistiques` |
| Connexion | `POST /jetons` |
| Comptes | `GET`, `POST /utilisateurs` · `PUT`, `DELETE /utilisateurs/<identifiant>` |
| Journal, état | `GET /journal` · `GET /sante` |

La lecture du catalogue est libre. Les écritures demandent un jeton
(`Authorization: Bearer …`) obtenu par `POST /jetons`. Modifier ou supprimer un
film demande la version lue (`If-Match`).

## Lancer sans Docker

Il faut un MongoDB joignable, par exemple :

```bash
docker run -d --rm --name mongo-essai -p 127.0.0.1:27017:27017 mongo:8.0
```

```bash
pip install -r requirements.txt
```

```bash
MONGO_URL=mongodb://127.0.0.1:27017 CLE_JETONS=$(openssl rand -hex 32) ADMIN_IDENTIFIANT=admin ADMIN_MOT_DE_PASSE=changez-moi-vite gunicorn --bind 127.0.0.1:5000 app:app
```

Dans un autre terminal :

```bash
curl http://127.0.0.1:5000/api/v1/films
```

```bash
ADMIN_MOT_DE_PASSE=changez-moi-vite python scripts/charger_demo.py
```

## Configuration

| Variable | Rôle | Défaut |
|---|---|---|
| `MONGO_URL` | Adresse de MongoDB, avec le compte de l'application | obligatoire |
| `MONGO_BASE` | Nom de la base | `videotheque` |
| `CLE_JETONS` | Clé qui signe les jetons (32 caractères au moins) | obligatoire |
| `ADMIN_IDENTIFIANT`, `ADMIN_MOT_DE_PASSE` | Compte créé au premier démarrage | aucun |
| `DUREE_JETON_S` | Durée de vie d'un jeton | `3600` |

## Tests

Sans serveur, sur mongomock (les tests de concurrence sont alors sautés) :

```bash
python -m pytest
```

Sur un vrai MongoDB (base `videotheque_tests`, vidée à chaque test) :

```bash
MONGO_URL_TESTS=mongodb://127.0.0.1:27017 python -m pytest
```

```bash
MONGO_URL=mongodb://127.0.0.1:27017 python scripts/demo_concurrence.py
```

Le dernier montre, chiffres à l'appui, ce que le contrôle de version évite.
