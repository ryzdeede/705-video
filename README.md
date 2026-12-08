# Vidéothèque

Projet RT0705 « Programmation des applications en réseau » (M1 Réseaux et
Télécoms, URCA) : gestion d'une vidéothèque par une application répartie en
trois tiers.

![Tests](https://github.com/ryzdeede/705v2/actions/workflows/tests.yml/badge.svg)

```mermaid
flowchart LR
    N[Navigateur<br><i>tiers client</i>]
    S[Site Flask + Jinja<br><i>tiers présentation</i>]
    A[API REST Flask<br><i>tiers d'accès aux données</i>]
    F[(Fichiers JSON)]
    N -- "HTML, formulaires" --> S
    S -- "HTTP + JSON" --> A
    A --> F
```

Les deux services tournent dans des conteneurs Docker issus d'une même image,
et ne se parlent qu'en HTTP et en JSON.

## Ce que le projet cherche à montrer

Une vidéothèque qui affiche et enregistre des films quand tout va bien, c'est
le minimum. Le projet s'attache à ce qui arrive dans les autres cas, qui sont
ceux du cours sur les applications réparties :

| Situation | Réponse |
|---|---|
| Un film existe en Blu-ray et en fichier, et on prête le disque | Le film (l'œuvre) est distinct de ses exemplaires (les copies) |
| Deux personnes modifient le même film en même temps | Numéro de version : la seconde est prévenue, rien n'est écrasé |
| Plusieurs processus écrivent le même fichier JSON | Verrou de fichier et écriture atomique |
| Un formulaire est envoyé deux fois | Clé d'idempotence : une seule création |
| L'API tombe | Délai, ré-essais mesurés, puis catalogue en lecture seule |
| Un client veut atteindre l'API directement | Réseau cloisonné : seul le site la joint |
| On passe d'une machine à trois | Même image, même code ; seule la configuration change |

| Fiche d'un film | Conflit de modification | API arrêtée |
|---|---|---|
| ![Fiche d'un film avec ses exemplaires](docs/captures/fiche.png) | ![Page de conflit montrant les deux versions](docs/captures/conflit.png) | ![Catalogue en mode dégradé](docs/captures/mode-degrade.png) |

## Démarrage

Il faut Docker (avec `docker compose`) et `make`.

```bash
git clone https://github.com/ryzdeede/705v2.git
```

```bash
cd 705v2
```

```bash
make demarrer
```

Cette commande construit l'image, lance les tests dans des conteneurs, démarre
les deux services, puis vérifie que le site répond et que l'API est bien
isolée. Le site est sur `http://<adresse de la machine>:8080`. Le compte
`admin` et son mot de passe sont affichés à la première exécution.

Pour remplir la vidéothèque avec un jeu de films :

```bash
make demo
```

`make` sans argument liste les autres commandes. Le déploiement sur trois
machines virtuelles est décrit dans [docs/deploiement.md](docs/deploiement.md).

## Organisation

| Dossier | Contenu |
|---|---|
| [`API/`](API/) | Tiers d'accès aux données : API REST, stockage JSON, tests |
| [`serveur/`](serveur/) | Tiers présentation : site Flask, gabarits, feuille de style, tests |
| [`deploiement/`](deploiement/) | Image Docker, fichiers compose (une et trois machines), scripts |
| [`tests_integration/`](tests_integration/) | Tests de bout en bout : les deux tiers lancés ensemble |
| [`docs/`](docs/) | Modélisation, choix techniques, sécurité, déploiement, démonstrations |

`API/` et `serveur/` sont les deux projets demandés par le sujet. Chacun est
autonome : ses dépendances, ses tests, son intégration continue. Le script
`deploiement/scripts/scinder_depots.sh` publie chacun dans son propre dépôt git
et en fait un sous-module de celui-ci.

## Tests

| Niveau | Ce qui est vérifié | Commande |
|---|---|---|
| Unitaires, API | Stockage, routes, sécurité, concurrence, statistiques (90 tests) | `make tests` |
| Unitaires, site | Pages, formulaires, sécurité, pannes, import TMDb/Wikidata, avec une API et des sources simulées (105 tests) | `make tests` |
| Couverture | Part du code exécutée par les tests : 96 % pour chaque tiers | `make couverture` |
| Bout en bout | Les deux tiers réels : conflit, double envoi, écritures simultanées, panne (7 tests) | `python -m pytest tests_integration -q -p no:cacheprovider` |
| API avec curl | Chaque route de l'API, cas normaux et refus (36 requêtes), comme le demande le sujet | `make tester-api` |
| Déploiement | Le site répond, l'API est cloisonnée | `make fumee`, `make cloisonnement` |
| Persistance | Les données survivent à la suppression et à la recréation des conteneurs | `make persistance` |
| Charge | 500 pages, 20 visiteurs simultanés : débit, temps de réponse, erreurs | `make charge` |
| Analyse statique | Style et pièges courants du code Python (ruff, règles dans `ruff.toml`) | `ruff check .` |

Tout cela est rejoué par GitHub Actions à chaque envoi.

Sans Docker, dans un environnement Python :

```bash
pip install -r API/requirements.txt
```

```bash
cd API && python -m pytest
```

Tout est rejoué par GitHub Actions à chaque envoi, déploiement Docker compris.

## Documentation

| Document | Contenu |
|---|---|
| [docs/modelisation.md](docs/modelisation.md) | Fonctionnalités, acteurs, données, échanges, API REST, pages |
| [docs/choix_techniques.md](docs/choix_techniques.md) | Pourquoi chaque choix, et les limites connues |
| [docs/securite.md](docs/securite.md) | Menaces et mesures, couche par couche |
| [docs/deploiement.md](docs/deploiement.md) | Une machine, trois machines, dépannage |
| [docs/demonstrations.md](docs/demonstrations.md) | Scénarios reproductibles |
