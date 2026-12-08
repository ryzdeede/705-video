# Vidéothèque

Projet RT0705 « Programmation des applications en réseau » (M1 Réseaux et
Télécoms, URCA) : gestion d'une vidéothèque par une application répartie en
trois tiers, déployée dans des conteneurs Docker.

![Tests](https://github.com/ryzdeede/705-video/actions/workflows/tests.yml/badge.svg)

```mermaid
flowchart LR
    N[Navigateur<br><i>tiers client</i>]
    S[Site Flask + Jinja<br><i>tiers présentation</i>]
    A[API REST Flask<br><i>tiers d'accès aux données</i>]
    M[(MongoDB<br><i>documents JSON</i>)]
    T[TMDb / Wikidata<br><i>Internet</i>]
    N -- "HTML, formulaires" --> S
    S -- "HTTP + JSON" --> A
    A -- "documents BSON" --> M
    S -. "import d'un film" .-> T
```

Trois conteneurs (site, API, base), trois réseaux Docker : chacun ne joint que
son voisin. Les échanges entre tiers sont en JSON ; MongoDB range ces mêmes
documents en BSON, la forme binaire du JSON.

## Qui s'en sert

| Persona | Ce qu'elle ou il fait |
|---|---|
| **Léa**, adhérente, sans compte | Cherche un film depuis son téléphone, voit s'il existe en Blu-ray et s'il est disponible |
| **Marc**, gestionnaire au comptoir | Ajoute les films (en important la fiche depuis Internet), enregistre les prêts et les retours |
| **Sophie**, administratrice | Crée les comptes des gestionnaires, consulte le journal et les statistiques |

Le détail (besoins, droits, ce que chacun voit) est dans
[docs/modelisation.md](docs/modelisation.md).

## Ce que le projet cherche à montrer

Une vidéothèque qui affiche et enregistre des films quand tout va bien, c'est
le minimum. Le projet s'attache à ce qui arrive dans les autres cas, ceux du
cours sur les applications réparties :

| Situation | Réponse |
|---|---|
| Un film existe en Blu-ray et en fichier, et on prête le disque | Le film (l'œuvre) est distinct de ses exemplaires (les copies), rangés dans le même document |
| Deux personnes modifient le même film en même temps | Numéro de version (ETag / If-Match) : la seconde est prévenue, rien n'est écrasé |
| Plusieurs processus écrivent le même document | Écriture conditionnelle sur la version dans MongoDB : aucune mise à jour perdue |
| Le même film est saisi deux fois | Index unique (titre, année) : MongoDB refuse le doublon |
| Un formulaire est envoyé deux fois | Clé d'idempotence : une seule création |
| L'API ou la base tombe | Délais, ré-essais mesurés, puis catalogue en lecture seule (mode dégradé) |
| Un client veut atteindre l'API ou la base directement | Réseaux cloisonnés, compte MongoDB à droits limités |
| On passe d'une machine à trois | Même image, même code ; seule la configuration change |

| Fiche d'un film | Conflit de modification | API arrêtée |
|---|---|---|
| ![Fiche d'un film avec ses exemplaires](docs/captures/fiche.png) | ![Page de conflit montrant les deux versions](docs/captures/conflit.png) | ![Catalogue en mode dégradé](docs/captures/mode-degrade.png) |

## Démarrage

Il faut Docker (avec `docker compose`) et `make`.

```bash
git clone https://github.com/ryzdeede/705-video.git
```

```bash
cd 705-video
```

```bash
make demarrer
```

Cette commande crée les secrets (`deploiement/.env`), construit l'image, lance
les tests dans des conteneurs (ceux de l'API contre le vrai MongoDB), démarre
les trois services, puis vérifie que le site répond et que l'API et la base
sont bien isolées. Le site est sur `http://<adresse de la machine>:8080`. Le
compte `admin` et son mot de passe sont affichés à la première exécution.

Pour remplir la vidéothèque avec un jeu de films, chargé en passant par l'API :

```bash
make demo
```

`make` sans argument liste les autres commandes (`make base` ouvre le shell
MongoDB, `make sauvegarde` copie la base). Le déploiement sur trois machines
virtuelles est décrit dans [docs/deploiement.md](docs/deploiement.md).

## Organisation

| Dossier | Contenu |
|---|---|
| [`API/`](API/) | Tiers d'accès aux données : API REST sur MongoDB, jeu de démonstration, tests |
| [`serveur/`](serveur/) | Tiers présentation : site Flask, gabarits, feuille de style, import TMDb/Wikidata, tests |
| [`deploiement/`](deploiement/) | Image Docker, fichiers compose (une et trois machines), création du compte MongoDB, scripts |
| [`tests_integration/`](tests_integration/) | Tests de bout en bout : les tiers réels lancés ensemble |
| [`docs/`](docs/) | Modélisation, choix techniques, sécurité, déploiement, démonstrations |

`API/` et `serveur/` sont les deux projets demandés par le sujet. Chacun est
autonome : ses dépendances, ses tests, son intégration continue. Le script
`deploiement/scripts/scinder_depots.sh` publie chacun dans son propre dépôt git
et en fait un sous-module de celui-ci.

## Tests

| Niveau | Ce qui est vérifié | Commande |
|---|---|---|
| Unitaires, API | Routes, documents MongoDB, index, écritures concurrentes, sécurité, statistiques (95 tests) | `make tests` |
| Unitaires, site | Pages, formulaires, sécurité, pannes, import TMDb/Wikidata, avec une API et des sources simulées (105 tests) | `make tests` |
| Couverture | Part du code exécutée par les tests : 96 % pour chaque tiers | `make couverture` |
| Bout en bout | Les tiers réels : conflit, double envoi, 20 écritures simultanées sur deux processus, panne (7 tests) | voir [tests_integration](tests_integration/test_bout_en_bout.py) |
| API avec curl | Chaque route de l'API, cas normaux et refus (36 requêtes), comme le demande le sujet | `make tester-api` |
| Concurrence | 8 processus, 400 écritures : des pertes sans contrôle de version, aucune avec | `make concurrence` |
| Déploiement | Le site répond ; l'API et la base sont cloisonnées ; la base refuse l'accès anonyme | `make fumee`, `make cloisonnement` |
| Persistance | Les données survivent à la suppression et à la recréation des conteneurs | `make persistance` |
| Charge | 500 pages, 20 visiteurs simultanés : débit, temps de réponse, erreurs | `make charge` |
| Analyse statique | Style et pièges courants du code Python (ruff, règles dans `ruff.toml`) | `ruff check .` |

Tout est rejoué par GitHub Actions à chaque envoi, déploiement Docker compris.

Sans Docker, dans un environnement Python, les tests de l'API tournent sur
mongomock (MongoDB simulé en mémoire) ; seuls les tests de concurrence, qui
demandent un vrai serveur, sont alors sautés :

```bash
pip install -r API/requirements.txt
```

```bash
cd API && python -m pytest
```

## Documentation

| Document | Contenu |
|---|---|
| [docs/modelisation.md](docs/modelisation.md) | Personas, fonctionnalités, acteurs, données, échanges, API REST, pages |
| [docs/choix_techniques.md](docs/choix_techniques.md) | Les problèmes rencontrés, la solution retenue et pourquoi, les limites connues |
| [docs/securite.md](docs/securite.md) | Menaces et mesures, couche par couche |
| [docs/deploiement.md](docs/deploiement.md) | Une machine, trois machines, dépannage |
| [docs/demonstrations.md](docs/demonstrations.md) | Scénarios reproductibles |
