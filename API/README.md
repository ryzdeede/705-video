# API de la vidéothèque

Tiers d'accès aux données : une API REST (Flask) sur un stockage en fichiers
JSON. C'est le seul composant qui touche aux données ; le site web et les
scripts passent par ses routes HTTP.

## Contenu

| Élément | Rôle |
|---|---|
| `app.py` | Point d'entrée chargé par gunicorn |
| `videotheque_api/stockage.py` | Fichier JSON sous verrou, écriture atomique, sauvegarde |
| `videotheque_api/films.py` | Routes des films, exemplaires et prêts |
| `videotheque_api/comptes.py` | Routes des jetons, comptes et journal |
| `videotheque_api/securite.py` | Mots de passe, jetons signés, rôles |
| `videotheque_api/validation.py` | Contrôle des données reçues |
| `videotheque_api/idempotence.py` | Un `POST` rejoué ne crée pas deux fois |
| `videotheque_api/journal.py` | Trace de chaque écriture |
| `donnees/` | Fichiers JSON à l'exécution (jamais dans git) |
| `jeu_demo/`, `scripts/` | Jeu de démonstration et scripts clients |
| `tests/` | Tests unitaires |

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

```bash
pip install -r requirements.txt
```

```bash
CLE_JETONS=$(openssl rand -hex 32) ADMIN_IDENTIFIANT=admin ADMIN_MOT_DE_PASSE=changez-moi-vite gunicorn --bind 127.0.0.1:5000 app:app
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
| `CLE_JETONS` | Clé qui signe les jetons (32 caractères au moins) | obligatoire |
| `REPERTOIRE_DONNEES` | Répertoire des fichiers JSON | `donnees` |
| `ADMIN_IDENTIFIANT`, `ADMIN_MOT_DE_PASSE` | Compte créé au premier démarrage | aucun |
| `DUREE_JETON_S` | Durée de vie d'un jeton | `3600` |

## Tests

```bash
python -m pytest
```

```bash
python scripts/demo_verrou.py
```

Le second montre, chiffres à l'appui, ce que le verrou du stockage évite.
