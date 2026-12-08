# Modélisation de la vidéothèque

Ce document répond aux parties « Modélisation » et « Implémentation » du sujet
RT0705. Le vocabulaire est celui du cours : acteurs, rôles, charge, modèle
d'échanges, modèle d'exécution.

## 1. Fonctionnalités

La vidéothèque est une collection de films, dont chacun peut exister sous
plusieurs formes : des disques rangés sur des étagères et des fichiers sur un
disque réseau. Elle est partagée : on y prête des disques.

| Qui | Ce qu'il peut faire |
|---|---|
| **Visiteur** (sans compte) | Parcourir le catalogue ; chercher par titre, réalisateur ou acteur ; filtrer par genre, support, disponibilité ; trier ; ouvrir la fiche d'un film ; voir sur quels supports il existe et s'il est disponible. Il ne voit ni les emplacements ni les noms des emprunteurs. |
| **Gestionnaire** | Tout ce que fait le visiteur, plus : ajouter, modifier, supprimer un film ; ajouter, modifier, supprimer un exemplaire ; prêter un exemplaire physique, prolonger le prêt, enregistrer le retour ; consulter les prêts en cours et les retards. |
| **Administrateur** | Tout ce que fait le gestionnaire, plus : créer et supprimer des comptes ; consulter le journal des opérations. |

Fonctionnalités transverses, qui ne sont pas des écrans mais des garanties :

- deux personnes qui modifient le même film ne s'écrasent pas : la seconde est prévenue ;
- un formulaire envoyé deux fois ne crée pas deux fois la ressource ;
- si le service de données tombe, le catalogue reste consultable en lecture seule ;
- chaque écriture est tracée (qui, quand, quoi).

## 2. Acteurs et schéma général

### Les acteurs, leur rôle, leur charge

| Acteur | Rôle (cours, chap. I) | Charge qu'il porte | Ce qu'il ne fait pas |
|---|---|---|---|
| **Navigateur** (tiers client) | Visualisation, saisie | Affichage du HTML et du CSS | Aucun traitement : client léger. Le site fonctionne sans JavaScript. |
| **Frontal HTTPS** (nginx, déploiement segmenté) | Sécurité des échanges | Chiffrement TLS, limitation des tentatives de connexion | Ne connaît ni les données ni l'application : il relaie. |
| **Site web** (Flask + Jinja, tiers présentation) | Mise en forme des résultats, mise en forme des échanges | Calcul des pages ; traduction formulaire HTML ↔ JSON ; session de l'utilisateur ; gestion des pannes de l'API | Ne stocke aucune donnée métier, ne décide d'aucun droit, ne valide pas les données : il transmet et affiche. |
| **API REST** (Flask, tiers d'accès aux données) | Accès aux données, traitement | Règles métier, validation, contrôle des droits, cohérence des écritures concurrentes, journal | Ne produit aucun HTML ; ne garde aucune session. |
| **Stockage** (fichiers JSON) | Organisation et persistance des données | Conservation sur disque | Aucun traitement : seul le code de l'API y touche. |
| **Scripts clients** (jeu de démonstration) | Autre client de l'API | Appels HTTP | Ne touchent pas aux fichiers : ils passent par l'API comme le site. |

Le découpage suit le modèle WEB du cours : le navigateur visualise, un serveur
met en forme, une source de données organise. La différence avec le modèle à
deux serveurs du cours est que la source de données n'est pas interrogée
directement : elle est enveloppée dans un service REST, qui est le seul point
d'entrée vers les données.

### Schéma général

```mermaid
flowchart LR
    U([Visiteur, gestionnaire,<br>administrateur])
    N[Navigateur<br><i>tiers client</i>]
    S[Site web Flask + Jinja<br><i>tiers présentation</i>]
    A[API REST Flask<br><i>tiers d'accès aux données</i>]
    F[(Fichiers JSON)]
    C[Script client<br>jeu de démonstration]

    U --> N
    N -- "HTTP(S) : pages HTML,<br>formulaires" --> S
    S -- "HTTP : JSON<br>+ jeton, version, clé" --> A
    C -- "HTTP : JSON" --> A
    A -- "lecture, écriture<br>sous verrou" --> F
```

### Échanges de données entre les acteurs

| De → vers | Transport | Format | Contenu |
|---|---|---|---|
| Navigateur → site | HTTP (HTTPS derrière le frontal) | Formulaires `application/x-www-form-urlencoded`, cookie de session | Saisies de l'utilisateur, jeton CSRF |
| Site → navigateur | idem | HTML, CSS | Pages calculées |
| Site → API | HTTP | JSON, UTF-8 | Objets à créer ou modifier ; en-têtes : jeton d'accès, version lue, clé d'idempotence, identifiant de requête |
| API → site | HTTP | JSON, UTF-8 | Ressources, ou erreur structurée ; en-têtes : `ETag`, `Location` |
| API ↔ fichiers | Système de fichiers | JSON, UTF-8 | Catalogue, comptes, journal |

## 3. Données du système

### Les objets

Le sujet parle de films « numériques ou sur format physique ». Un même film
peut exister sous plusieurs formes à la fois : on distingue donc **l'œuvre**
(le film) de ses **exemplaires** (les copies concrètes). C'est l'exemplaire
qui est rangé quelque part, qui s'abîme, qui se prête.

```mermaid
classDiagram
    class Film {
        id : chaîne
        version : entier
        titre : chaîne
        annee : entier
        genres : liste de chaînes
        synopsis : chaîne
        duree_min : entier ou null
        affiche_url : chaîne ou null
        cree_le, modifie_le : date ISO
        modifie_par : chaîne
    }
    class Personne {
        nom : chaîne
        prenom : chaîne
    }
    class Exemplaire {
        id : chaîne
        support : dvd, bluray, vhs, numerique
        emplacement : chaîne
        etat : neuf, bon, abime
        note : chaîne
    }
    class Pret {
        emprunteur : chaîne
        date_pret : date
        retour_prevu : date ou null
        enregistre_par : chaîne
    }
    class Utilisateur {
        identifiant : chaîne
        role : gestionnaire, admin
        hachage : chaîne
    }
    Film "1" *-- "0..1" Personne : realisateur
    Film "1" *-- "0..*" Personne : acteurs
    Film "1" *-- "0..*" Exemplaire : exemplaires
    Exemplaire "1" *-- "0..1" Pret : pret
```

| Objet | Champ | Type | Règle |
|---|---|---|---|
| **Film** | `id` | chaîne | Généré par l'API (`f` + 8 caractères), jamais par le client |
| | `version` | entier | Commence à 1, augmente à chaque écriture sur le film ou ses exemplaires |
| | `titre` | chaîne | Obligatoire, 200 caractères au plus |
| | `annee` | entier | Obligatoire, de 1888 à l'année courante + 5 |
| | `realisateur` | Personne ou `null` | |
| | `acteurs` | liste de Personne | 50 au plus |
| | `genres` | liste de chaînes | 10 au plus, mis en minuscules |
| | `synopsis` | chaîne | 2000 caractères au plus |
| | `duree_min` | entier ou `null` | De 1 à 1000 |
| | `affiche_url` | chaîne ou `null` | Adresse `http(s)` uniquement |
| **Personne** | `nom`, `prenom` | chaînes | `nom` obligatoire |
| **Exemplaire** | `id` | chaîne | Généré par l'API (`e` + 8 caractères) |
| | `support` | énumération | `dvd`, `bluray`, `vhs`, `numerique` |
| | `emplacement` | chaîne | Obligatoire : une étagère, ou le chemin d'un fichier |
| | `etat` | énumération | `neuf`, `bon`, `abime` |
| | `note` | chaîne | 300 caractères au plus |
| **Prêt** | `emprunteur` | chaîne | Obligatoire |
| | `date_pret` | date | Fixée par l'API |
| | `retour_prevu` | date ou `null` | Pas dans le passé |
| **Utilisateur** | `identifiant` | chaîne | 3 à 30 caractères `a-z 0-9 . _ -` |
| | `role` | énumération | `gestionnaire`, `admin` |
| | `hachage` | chaîne | Hachage salé du mot de passe ; ne sort jamais de l'API |

Règles métier portées par l'API :

- deux films de même titre (sans tenir compte de la casse ni des accents) et de même année sont un doublon ;
- seul un exemplaire physique se prête ; un exemplaire a au plus un prêt en cours ;
- on ne supprime ni un exemplaire prêté, ni le film qui le contient ;
- il reste toujours au moins un administrateur.

### Format JSON d'un film

Ce que renvoie l'API à un gestionnaire (`GET /api/v1/films/f3a9c1e07`) :

```json
{
  "id": "f3a9c1e07",
  "version": 4,
  "titre": "Pulp Fiction",
  "annee": 1994,
  "realisateur": {"nom": "Tarantino", "prenom": "Quentin"},
  "acteurs": [
    {"nom": "Travolta", "prenom": "John"},
    {"nom": "Thurman", "prenom": "Uma"}
  ],
  "genres": ["policier", "drame"],
  "synopsis": "Les destins de deux tueurs à gages…",
  "duree_min": 154,
  "affiche_url": null,
  "cree_le": "2026-11-10T09:00:00+00:00",
  "modifie_le": "2026-11-10T09:12:41+00:00",
  "modifie_par": "alice",
  "exemplaires": [
    {
      "id": "e7b21c9d0",
      "support": "bluray",
      "etat": "bon",
      "emplacement": "Étagère B2",
      "note": "",
      "disponible": false,
      "pret": {
        "emprunteur": "Bruno Martin",
        "date_pret": "2026-11-10",
        "retour_prevu": "2026-11-24",
        "enregistre_par": "alice",
        "en_retard": false
      }
    },
    {
      "id": "e04f6a2c1",
      "support": "numerique",
      "etat": "bon",
      "emplacement": "/nas/films/pulp_fiction_1994.mkv",
      "note": "VOST français",
      "disponible": true,
      "pret": null
    }
  ],
  "nb_exemplaires": 2,
  "nb_disponibles": 1
}
```

La structure reprend l'exemple de vidéothèque du cours (titre, année,
réalisateur `{nom, prénom}`, tableau d'acteurs), avec des clés sans accent pour
qu'elles restent simples à manipuler dans le code et dans les URL.

Les champs `disponible`, `en_retard`, `nb_exemplaires` et `nb_disponibles` sont
calculés par l'API à chaque lecture : ils ne sont pas stockés.

**Un visiteur anonyme reçoit moins** : pour chaque exemplaire, seulement `id`,
`support`, `etat` et `disponible` ; pas de `modifie_par`. Le nom d'un
emprunteur est une donnée personnelle, l'emplacement d'un fichier une
information interne.

### Hiérarchie des données stockées

Tout est dans le répertoire de données de l'API (`API/donnees/`), jamais dans
le dépôt git.

| Fichier | Contenu | Remarque |
|---|---|---|
| `videotheque.json` | `{"schema": 1, "films": [ … ]}` | Un document par film, ses exemplaires imbriqués, le prêt imbriqué dans l'exemplaire : logique « orientée document » |
| `utilisateurs.json` | `{"schema": 1, "utilisateurs": [ … ]}` | Fichier séparé : données plus sensibles, lisible par le seul compte de l'API |
| `journal.jsonl` | Une opération par ligne | Ajout en fin de fichier uniquement |
| `idempotence.json` | Réponses mémorisées par clé | Purgé après 24 h |
| `*.verrou`, `*.sauvegarde` | Fichiers techniques | Verrou d'écriture ; version précédente |

Les exemplaires sont imbriqués dans le film plutôt que rangés dans une
collection à part : un exemplaire n'existe pas sans son film, on les lit
toujours ensemble, et un film entier se lit et s'écrit en une seule opération.

## 4. Modèle d'exécution et échanges

### Modèle d'exécution

- **Client / serveur, synchrone, à chaque étage.** Le navigateur envoie une
  requête au site et attend ; le site envoie une ou plusieurs requêtes à l'API
  et attend. Les appels sont bloquants, bornés par un délai maximal.
- **API sans état** (REST). Chaque requête porte tout ce qu'il faut pour être
  traitée : le jeton d'accès, la version lue, la clé d'idempotence. Aucune
  session n'est gardée par l'API.
- **Session côté présentation.** Le seul état « de session » est le cookie
  signé du site (identité, rôle, jeton). Le site ne garde rien en mémoire entre
  deux requêtes : on peut multiplier ses processus.
- **Données rémanentes côté API.** L'état durable du système est dans les
  fichiers JSON : c'est une rémanence globale, partagée par tous les clients.
- **Serveurs concurrents.** Chaque tiers tourne dans gunicorn avec plusieurs
  processus (workers). Deux requêtes peuvent donc être traitées en même temps,
  y compris deux écritures sur le même film. D'où les deux protections du
  stockage : un verrou de fichier (une écriture à la fois) et un numéro de
  version (on ne modifie que ce qu'on a lu).

### Consultation du catalogue

```mermaid
sequenceDiagram
    participant N as Navigateur
    participant S as Site
    participant A as API
    participant F as Fichiers JSON

    N->>S: GET /films?q=pulp
    S->>A: GET /api/v1/films?q=pulp
    A->>F: lecture (sans verrou)
    F-->>A: catalogue
    A-->>S: 200 {"films": [...], "total": 1}
    Note over S: calcul de la page (Jinja)
    S-->>N: 200 page HTML
```

À la réception, l'API filtre et trie, puis retire de la réponse ce que
l'appelant n'a pas le droit de voir. Le site ne fait que mettre en forme.

### Création d'un film

```mermaid
sequenceDiagram
    participant N as Navigateur
    participant S as Site
    participant A as API
    participant F as Fichiers JSON

    N->>S: POST /films/nouveau (formulaire, jeton CSRF, clé)
    Note over S: contrôle du jeton CSRF<br>formulaire -> objet JSON
    S->>A: POST /api/v1/films (JSON)<br>Authorization, Idempotency-Key
    Note over A: jeton valide ? rôle suffisant ?<br>clé déjà vue ? données valides ?
    A->>F: verrou, lecture
    Note over A: doublon ? sinon nouvel id, version 1
    A->>F: écriture atomique, déverrouillage
    A-->>S: 201 film, Location, ETag "1"
    S-->>N: 302 vers /films/<id>
```

Réponses possibles et réaction du site : `400` (données invalides : le
formulaire est réaffiché avec les messages de l'API sous les champs), `409`
(doublon : lien vers la fiche existante), `401` (jeton expiré : retour à la
connexion).

### Modification simultanée par deux personnes

```mermaid
sequenceDiagram
    participant X as Navigateur d'Alice
    participant Y as Navigateur de Bob
    participant S as Site
    participant A as API

    X->>S: GET /films/f1/modifier
    S->>A: GET /films/f1
    A-->>S: 200, ETag "3"
    S-->>X: formulaire (version 3 cachée)
    Y->>S: GET /films/f1/modifier
    S->>A: GET /films/f1
    A-->>S: 200, ETag "3"
    S-->>Y: formulaire (version 3 cachée)

    X->>S: POST (version 3)
    S->>A: PUT /films/f1, If-Match "3"
    Note over A: version actuelle = 3 : accepté
    A-->>S: 200, ETag "4"
    S-->>X: 302 vers la fiche

    Y->>S: POST (version 3)
    S->>A: PUT /films/f1, If-Match "3"
    Note over A: version actuelle = 4 : refusé
    A-->>S: 412, version actuelle jointe
    S-->>Y: 409 page de conflit : les deux saisies côte à côte
```

Rien n'est écrasé. Bob voit ce qu'Alice a enregistré, ce que lui avait saisi,
et choisit : remplacer en connaissance de cause (le formulaire porte maintenant
la version 4) ou abandonner.

### Panne de l'API

```mermaid
sequenceDiagram
    participant N as Navigateur
    participant S as Site
    participant A as API (arrêtée)

    N->>S: GET /films
    S-xA: GET /api/v1/films (essai 1)
    S-xA: essai 2, après une courte pause
    S-xA: essai 3
    Note over S: abandon : lecture de la<br>copie de secours du catalogue
    S-->>N: 200 catalogue en lecture seule,<br>bandeau « mode dégradé »
```

Le site borne chaque appel par un délai, ne rejoue que les requêtes sans danger
(`GET`, `PUT`, `DELETE`, et `POST` muni d'une clé d'idempotence), puis abandonne
proprement. Pour une lecture du catalogue, il se replie sur la dernière liste
reçue. Pour une écriture, il affiche une page d'explication (`503`) qui précise
que l'opération a peut-être été enregistrée avant la coupure.

### Récapitulatif par opération

| Opération | Échanges site → API | Traitement à la réception par l'API |
|---|---|---|
| Voir le catalogue | `GET /films` | Filtre, trie, masque selon l'appelant |
| Voir un film | `GET /films/<id>` | Lit, masque, renvoie `ETag` |
| Se connecter | `POST /jetons` | Vérifie le mot de passe, compte les échecs, délivre un jeton signé |
| Ajouter un film | `POST /films` | Droits, validation, doublon, création sous verrou |
| Modifier un film | `GET /films/<id>` puis `PUT /films/<id>` + `If-Match` | Droits, validation, comparaison de version, écriture sous verrou |
| Supprimer un film | `DELETE /films/<id>` + `If-Match` | Droits, version, refus si un exemplaire est prêté |
| Ajouter un exemplaire | `GET /films/<id>` puis `POST /films/<id>/exemplaires` | Droits, validation, ajout sous verrou, version du film + 1 |
| Prêter | `PUT …/exemplaires/<id>/pret` | Droits, support physique ?, déjà prêté à un autre ? |
| Rendre | `DELETE …/exemplaires/<id>/pret` | Droits, efface le prêt |
| Voir les prêts | `GET /prets` | Droits, parcours du catalogue |
| Gérer les comptes | `GET`, `POST`, `DELETE /utilisateurs` | Rôle admin, hachage du mot de passe |

## 5. Architecture générale

### Éléments système

- **Une seule image Docker** (`videotheque-flask`) : Python 3.12, Flask,
  gunicorn, et l'arborescence d'une application Flask (`/app`, `/app/templates`,
  `/app/static`). Le code n'est pas dans l'image : il est monté depuis l'hôte.
- **Deux conteneurs** instancient cette image : `api` (monte `API/` dans `/app`
  et `API/donnees/` dans `/donnees`) et `web` (monte `serveur/` dans `/app`).
- Les conteneurs tournent sous un compte sans privilèges, avec un système de
  fichiers en lecture seule ; seul `/donnees` est inscriptible, et seulement
  dans le conteneur de l'API.
- Les deux conteneurs sont créés de façon coordonnée par `docker compose` : le
  site n'est démarré qu'une fois l'API déclarée en bonne santé.

### Éléments réseau, sur une machine

```mermaid
flowchart LR
    N[Navigateur]
    subgraph VM["Machine virtuelle (hôte Docker)"]
        subgraph frontal["réseau Docker « frontal »"]
            W["conteneur web<br>port 5000"]
        end
        subgraph interne["réseau Docker « interne » (sans sortie)"]
            A["conteneur api<br>port 5000"]
        end
        D[("API/donnees/<br>fichiers JSON")]
    end
    N -- "port 8080 publié" --> W
    W -- "http://api:5000" --> A
    A --- D
```

Le conteneur `web` est branché sur les deux réseaux ; le conteneur `api`
seulement sur le réseau interne, et aucun de ses ports n'est publié sur l'hôte.
Un client ne peut donc joindre que le site.

### Éléments réseau, sur trois machines

```mermaid
flowchart LR
    N[Navigateur]
    subgraph VM1["VM 1 : frontale"]
        P["nginx<br>80, 443"]
    end
    subgraph VM2["VM 2 : présentation"]
        W["conteneur web<br>port 5000"]
    end
    subgraph VM3["VM 3 : données"]
        A["conteneur api<br>port 5000"]
        D[("fichiers JSON")]
    end
    N -- "HTTPS 443" --> P
    P -- "HTTP 5000<br>pare-feu : VM 1 seulement" --> W
    W -- "HTTP 5000, JSON<br>pare-feu : VM 2 seulement" --> A
    A --- D
```

Le code et l'image sont les mêmes que sur une machine. Ce qui change tient en
trois variables de configuration : l'adresse de l'API vue du site (`API_URL`),
et l'adresse sur laquelle chaque conteneur écoute. Chaque VM ne reçoit que son
tiers : la VM du site n'a ni le code de l'API ni les données.

Le détail du déploiement est dans [deploiement.md](deploiement.md).

## 6. Architecture du tiers données

### L'API REST

Toutes les routes sont sous `/api/v1`. Les corps de requête et de réponse sont
en JSON (`application/json; charset=utf-8`).

| Verbe | URI | Opération | Accès | Réponses |
|---|---|---|---|---|
| `GET` | `/sante` | État du service | tous | 200 |
| `POST` | `/jetons` | Se connecter : obtenir un jeton | tous | 201, 400, 401, 429 |
| `GET` | `/films` | Lister, chercher, filtrer, trier | tous | 200, 400 |
| `POST` | `/films` | Créer un film (et, si on veut, ses exemplaires) | gestionnaire | 201, 400, 401, 403, 409 |
| `GET` | `/films/<id>` | Lire un film | tous | 200, 404 |
| `PUT` | `/films/<id>` | Remplacer la description d'un film | gestionnaire | 200, 400, 404, 409, 412, 428 |
| `DELETE` | `/films/<id>` | Supprimer un film | gestionnaire | 204, 404, 409, 412, 428 |
| `GET` | `/films/<id>/exemplaires` | Lister les exemplaires | tous | 200, 404 |
| `POST` | `/films/<id>/exemplaires` | Ajouter un exemplaire | gestionnaire | 201, 400, 404 |
| `GET` | `/films/<id>/exemplaires/<id>` | Lire un exemplaire | tous | 200, 404 |
| `PUT` | `/films/<id>/exemplaires/<id>` | Remplacer un exemplaire | gestionnaire | 200, 400, 404, 409 |
| `DELETE` | `/films/<id>/exemplaires/<id>` | Supprimer un exemplaire | gestionnaire | 204, 404, 409 |
| `GET` | `/films/<id>/exemplaires/<id>/pret` | Lire le prêt en cours | gestionnaire | 200, 404 |
| `PUT` | `/films/<id>/exemplaires/<id>/pret` | Prêter, ou prolonger pour le même emprunteur | gestionnaire | 201, 200, 400, 404, 409 |
| `DELETE` | `/films/<id>/exemplaires/<id>/pret` | Enregistrer le retour | gestionnaire | 204, 404 |
| `GET` | `/prets` | Tous les prêts en cours | gestionnaire | 200 |
| `GET` | `/statistiques` | Totaux du catalogue : supports, prêts, retards, genres, décennies, moyennes | tous | 200 |
| `GET` | `/utilisateurs` | Lister les comptes | admin | 200 |
| `POST` | `/utilisateurs` | Créer un compte | admin | 201, 400, 409 |
| `PUT` | `/utilisateurs/<identifiant>` | Changer le rôle ou le mot de passe | admin | 200, 400, 404, 409 |
| `DELETE` | `/utilisateurs/<identifiant>` | Supprimer un compte | admin | 204, 404, 409 |
| `GET` | `/journal` | Dernières opérations | admin | 200, 400 |

Paramètres de `GET /films` : `q` (texte cherché dans le titre, le réalisateur et
les acteurs, sans tenir compte des accents ni de la casse), `genre`, `support`,
`disponible=1`, `tri` (`titre`, `annee`, `-annee`, `recent`).

Sens des codes d'erreur :

| Code | Signification ici |
|---|---|
| 400 | Données invalides ; le détail est donné champ par champ |
| 401 | Pas de jeton, jeton invalide ou expiré |
| 403 | Rôle insuffisant |
| 404 | Ressource inexistante |
| 409 | L'état de la ressource s'y oppose : doublon, exemplaire déjà prêté, prêt en cours |
| 412 | La version envoyée (`If-Match`) n'est plus la bonne : quelqu'un a modifié entre-temps |
| 428 | Modification demandée sans indiquer la version lue |
| 429 | Trop de tentatives de connexion : compte bloqué quelques minutes |

En-têtes utilisés, en plus des en-têtes HTTP habituels :

| En-tête | Sens | Rôle |
|---|---|---|
| `Authorization: Bearer <jeton>` | requête | Identité de l'appelant |
| `ETag: "<version>"` | réponse | Version du film renvoyé |
| `If-Match: "<version>"` | requête | « Ne modifie que si le film en est encore à cette version » |
| `Idempotency-Key: <clé>` | requête | Identifie un `POST` pour qu'un renvoi ne crée pas un doublon |
| `X-Request-Id: <id>` | les deux | Suit une requête du site jusqu'au journal de l'API |
| `Location` | réponse 201 | Adresse de la ressource créée |

### Format d'une erreur

```json
{
  "erreur": {
    "code": "donnees_invalides",
    "message": "Les données envoyées sont invalides.",
    "details": {
      "annee": "doit être compris entre 1888 et 2031",
      "realisateur.nom": "champ obligatoire"
    }
  }
}
```

### Autres formats JSON

Demande de connexion et réponse :

```json
{"identifiant": "alice", "mot_de_passe": "…"}
```

```json
{
  "jeton": "eyJzdWIiOiJhbGljZSJ9.…",
  "type": "Bearer",
  "expire_dans": 3600,
  "utilisateur": {"identifiant": "alice", "role": "gestionnaire"}
}
```

Demande de prêt :

```json
{"emprunteur": "Bruno Martin", "retour_prevu": "2026-11-24"}
```

Une ligne du journal :

```json
{"date": "2026-11-10T09:12:41+00:00", "utilisateur": "alice", "operation": "pret",
 "ressource": "/films/f3a9c1e07/exemplaires/e7b21c9d0/pret",
 "id_requete": "5d0c…", "emprunteur": "Bruno Martin"}
```

## 7. Architecture du tiers de présentation

### Pages

| Page | Adresse | Accès | Opérations | Appels à l'API |
|---|---|---|---|---|
| Accueil | `GET /` | tous | Chiffres de la collection, derniers ajouts, recherche | `GET /films` |
| Catalogue | `GET /films` | tous | Grille de films ; recherche, filtres, tri | `GET /films?…` |
| Fiche d'un film | `GET /films/<id>` | tous | Description, exemplaires, disponibilité ; boutons de gestion selon le rôle | `GET /films/<id>` |
| Nouveau film | `GET`, `POST /films/nouveau` | gestionnaire | Formulaire ; erreurs de l'API sous les champs | `POST /films` |
| Modifier un film | `GET`, `POST /films/<id>/modifier` | gestionnaire | Formulaire prérempli ; page de conflit si la version a changé | `GET /films/<id>`, `PUT /films/<id>` |
| Supprimer un film | `POST /films/<id>/supprimer` | gestionnaire | Suppression après confirmation | `DELETE /films/<id>` |
| Nouvel exemplaire | `GET`, `POST /films/<id>/exemplaires/nouveau` | gestionnaire | Formulaire | `GET /films/<id>`, `POST …/exemplaires` |
| Modifier un exemplaire | `GET`, `POST …/exemplaires/<id>/modifier` | gestionnaire | Formulaire prérempli | `GET /films/<id>`, `PUT …/exemplaires/<id>` |
| Supprimer un exemplaire | `POST …/exemplaires/<id>/supprimer` | gestionnaire | | `DELETE …/exemplaires/<id>` |
| Prêter | `GET`, `POST …/exemplaires/<id>/preter` | gestionnaire | Formulaire : emprunteur, date de retour | `GET /films/<id>`, `PUT …/pret` |
| Rendre | `POST …/exemplaires/<id>/rendre` | gestionnaire | | `DELETE …/pret` |
| Prêts en cours | `GET /prets` | gestionnaire | Tableau, retards signalés | `GET /prets` |
| Importer un film | `GET /films/importer?q=…` | gestionnaire | Cherche le titre sur TMDb (ou Wikidata sans jeton TMDb) et montre les films trouvés avec leur affiche | aucun (appel externe du site) |
| Fiche importée | `GET /films/importer/<ref>` | gestionnaire | Formulaire « Nouveau film » rempli avec la fiche choisie, à relire | aucun ; l'envoi passe par `POST /films` |
| Statistiques | `GET /statistiques` | tous | Chiffres, barres par support, genre et décennie | `GET /statistiques` |
| Connexion | `GET`, `POST /connexion` | tous | Ouvre la session | `POST /jetons` |
| Déconnexion | `POST /deconnexion` | connecté | Ferme la session | aucun |
| Comptes | `GET`, `POST /admin/utilisateurs` | admin | Liste, création | `GET`, `POST /utilisateurs` |
| Supprimer un compte | `POST /admin/utilisateurs/<id>/supprimer` | admin | | `DELETE /utilisateurs/<id>` |
| Journal | `GET /admin/journal` | admin | Dernières opérations | `GET /journal` |
| État du site | `GET /sante` | tous | JSON : état du site et de l'API | `GET /sante` |
| Pages de test du sujet | `GET /tp/…` | tous | Voir ci-dessous | aucun |

### Pages de test du conteneur

Demandées par le sujet pour valider l'image Docker ; elles ne font pas partie de
l'application.

| Page | Ce qu'elle prouve |
|---|---|
| `/tp/simple` | Une page HTML simple est servie |
| `/tp/formulaire` puis `/tp/traitement` | Un formulaire est traité en Python et affiché par Jinja |
| `/tp/videotheque` | Un gabarit Jinja exploite un fichier JSON (`serveur/donnees_tp/video.json`) |

### Scripts et modules

| Fichier | Rôle |
|---|---|
| `serveur/app.py` | Point d'entrée chargé par gunicorn |
| `videotheque_web/__init__.py` | Fabrique de l'application, filtres Jinja, pages d'erreur |
| `videotheque_web/client_api.py` | Client de l'API : délai, ré-essais, abandon |
| `videotheque_web/cache.py` | Copie de secours du catalogue (mode dégradé) |
| `videotheque_web/securite.py` | Session, CSRF, contrôle d'accès, en-têtes |
| `videotheque_web/vues/*.py` | Les pages, par domaine |
| `templates/` | Gabarits Jinja ; `base.html` est hérité par toutes les pages |
| `static/css/style.css` | Feuille de style |
| `static/js/site.js` | Deux conforts facultatifs : confirmation avant suppression, ajout d'une ligne « acteur » |
