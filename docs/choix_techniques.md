# Choix techniques

Chaque choix est donné avec le problème qu'il résout, sa raison, la notion du
cours qu'il met en œuvre, et l'endroit du code où le vérifier.

## Fil conducteur

Une application répartie se juge moins sur ce qu'elle fait quand tout va bien
que sur ce qui arrive quand deux personnes écrivent en même temps, quand un
tiers tombe, ou quand le réseau est cloisonné. Les choix ci-dessous répondent à
ces trois situations, qui sont celles des chapitres I (firewalls, réseaux
privés), II (données, MongoDB) et IV (rémanence, concurrence, gestion des
fautes) du cours.

## Les problèmes et leur solution, en un tableau

| Problème | Solution retenue | Où le vérifier |
|---|---|---|
| Un film existe en Blu-ray et en fichier ; on prête le disque, pas le fichier | Le film (l'œuvre) et ses exemplaires (les copies), dans un même document | `films.py`, modélisation §3 |
| Il faut une vraie base, et des échanges en JSON | MongoDB : base orientée documents, qui stocke du JSON (BSON) | `base.py` |
| Deux personnes modifient le même film | Numéro de version, `ETag` / `If-Match`, réponse `412` et page de conflit | `test_modifications_simultanees_une_seule_gagne` |
| Deux processus réécrivent le même document au même instant | Réécriture conditionnelle `{_id, version}`, relecture et rejeu | `make concurrence`, `test_base.py` |
| Le même film est saisi deux fois, peut-être au même instant | Index unique (titre sans accents, année) dans MongoDB | `test_creations_simultanees_du_meme_film_un_seul_cree` |
| Un formulaire est envoyé deux fois (double-clic, ré-essai) | Clé d'idempotence, réservée dans MongoDB, oubliée après 24 h (index TTL) | `test_idempotence_journal.py` |
| L'API ou la base tombe | Délais, ré-essais limités, `503`, copie de secours du catalogue | `test_mode_degrade.py`, démonstration |
| Quelqu'un veut joindre l'API ou la base sans passer par le site | Trois réseaux Docker, aucun port publié sauf le site, compte MongoDB limité | `make cloisonnement` |
| Un conteneur est compromis | Lecture seule, aucune capacité noyau, compte sans privilèges, code monté en lecture seule | `commun.yml` |
| Les conteneurs sont supprimés | Données dans un volume nommé, qui leur survit | `make persistance` |
| Passer d'une machine à trois | Même image et même code ; seule la configuration change | `compose.vm-*.yml` |

## Données

### Pourquoi séparer le film de ses exemplaires ?

Le sujet dit « films numériques ou sur format physique ». Avec un simple champ
`format` dans le film, on ne sait pas représenter un film possédé à la fois en
Blu-ray et en fichier, ni prêter le disque pendant que le fichier reste
disponible. Le film est l'œuvre ; l'exemplaire est la copie concrète, celle
qui a un emplacement, un état, et qui se prête.

Ce modèle donne une hiérarchie d'URI comme celle du cours
(`/RT0704/etudiants/toto/noteTP`) :
`/films/<id>/exemplaires/<id>/pret`.

→ `API/videotheque_api/films.py`, `docs/modelisation.md` §3

### Pourquoi des clés JSON sans accent ?

L'exemple du cours écrit `"année"` et `"réalisateur"`. C'est du JSON valide,
mais ces clés se retrouvent dans le code, dans les formulaires et dans les
messages d'erreur. On garde donc la structure du cours avec des clés ASCII
(`annee`, `realisateur`). Les **valeurs**, elles, gardent leurs accents :
l'encodage UTF-8 est fixé dans la spécification, déclaré dans l'en-tête
`Content-Type`, et le JSON est écrit avec `ensure_ascii=False` (chap. II,
« pièges » de l'encodage).

### Pourquoi la recherche ignore-t-elle les accents ?

Un utilisateur tape « amelie », le film s'appelle « Amélie ». La comparaison se
fait sur une forme normalisée (décomposition Unicode, suppression des signes
diacritiques, minuscules). L'API range cette forme dans deux champs techniques
du document, recalculés à chaque écriture : `recherche` (titre, réalisateur,
acteurs), sur lequel porte la recherche, et `titre_cle`, sur lequel porte
l'index d'unicité.

→ `sans_accents()` dans `API/videotheque_api/outils.py`, `_champs_calcules()` dans `films.py`

## La base de données : MongoDB

### Pourquoi une base de données, et pas un fichier JSON ?

Le sujet parle d'une API REST « agissant sur un stockage JSON ». Un simple
fichier JSON y répond sur le papier, mais il oblige à réinventer ce qu'une base
fait déjà : verrou entre processus, écriture atomique, reprise après un arrêt
brutal, unicité, recherche. Le cours (chap. II, « Sauvegarde et organisation
des données ») présente précisément les bases de données pour cela :
sauvegarde, organisation, accès et opérations CRUD.

### Pourquoi MongoDB, et pas une base relationnelle ?

- **Le format ne change jamais.** MongoDB est une base orientée documents qui
  range des documents JSON (en BSON, leur forme binaire). Le film que l'API
  renvoie au site en JSON est, à quelques champs près, le document rangé dans la
  base : pas de traduction en tables et en jointures.
- **La structure du film est naturellement imbriquée** : un film contient ses
  exemplaires, qui contiennent leur prêt. En relationnel, il faudrait trois
  tables et des jointures pour relire une fiche.
- **C'est la base vue en cours** (hiérarchie base / collection / document,
  `insert_one`, `find`, image Docker officielle).

### Pourquoi les exemplaires sont-ils dans le document du film ?

Un exemplaire n'existe pas sans son film et on les lit toujours ensemble. Et
surtout, MongoDB garantit qu'une écriture sur **un** document est atomique :
elle passe en entier ou pas du tout. Ajouter un exemplaire ou enregistrer un
prêt ne touche qu'un document, donc aucune transaction sur plusieurs documents
n'est nécessaire (et MongoDB n'en propose qu'en grappe répliquée).

### Pourquoi confier des règles à des index ?

Une règle vérifiée par le code en deux temps (« ce film existe-t-il ? non,
alors je l'insère ») laisse passer deux requêtes simultanées : les deux
vérifient, les deux insèrent. Un index unique la fait respecter par MongoDB
lui-même, au moment de l'insertion :

| Index | Règle |
|---|---|
| `films` : unique sur (`titre_cle`, `annee`) | Pas deux fois le même film |
| `utilisateurs` : `_id` = identifiant | Pas deux comptes de même nom |
| `idempotence` : `_id` = clé ; TTL sur `date` | Une seule requête réserve une clé ; MongoDB efface les clés de plus de 24 h |

→ `creer_index()` dans `API/videotheque_api/base.py`, `test_creations_simultanees_du_meme_film_un_seul_cree`

### Pourquoi l'API ne garde-t-elle rien sur le disque ?

Tout l'état (catalogue, comptes, clés d'idempotence, journal) est dans MongoDB.
Le conteneur de l'API n'a donc aucun répertoire inscriptible : on peut l'arrêter,
le recréer ou multiplier ses processus sans rien perdre. Les données vivent dans
le volume nommé `donnees-mongo`, qui survit à `docker compose down`
(`make persistance` le prouve).

## Concurrence : écrire à plusieurs sans rien perdre

Le cours distingue les données non rémanentes (situation idéale : pas de
concurrence, pas de tolérance aux fautes à gérer) des données rémanentes, pour
lesquelles il faut gérer persistance, concurrence et tolérance aux fautes. Une
base partagée par plusieurs processus est exactement le second cas.

### Le problème : la mise à jour perdue

L'API tourne dans gunicorn avec plusieurs processus. Pour ajouter un
exemplaire, un processus lit le film, ajoute l'exemplaire, réécrit le film. Si
deux processus le font en même temps : A lit, B lit, A écrit, B écrit, et
l'exemplaire de A a disparu. Personne n'a reçu d'erreur.

`make concurrence` le montre : huit processus ajoutent chacun 50 fois 1 au même
document. Sans précaution, le total est loin de 400 (entre 110 et 250 lors de
nos essais).

### La solution : réécrire seulement si la version n'a pas bougé

Chaque film porte un numéro de version. La réécriture est conditionnelle :
`replace_one({"_id": id, "version": version_lue}, film_modifié)`. Si un autre
processus est passé entre-temps, la version a changé, MongoDB ne remplace rien
et le dit (`matched_count == 0`). L'API relit alors le film à jour et rejoue la
modification dessus. Avec ce contrôle, `make concurrence` donne toujours 400.

C'est un contrôle de concurrence « optimiste » : personne n'attend un verrou ;
on vérifie au moment d'écrire, et on recommence dans le cas rare d'une collision.

→ `modifier_document()` dans `API/videotheque_api/base.py`, `test_une_ecriture_concurrente_n_est_pas_perdue`, `test_aucune_mise_a_jour_perdue_entre_processus`

### Pourquoi un numéro de version par film ?

La réécriture conditionnelle protège deux processus qui écrivent à la même
milliseconde. Reste la mise à jour perdue « lente » : Alice et Bob ouvrent le
même formulaire, Alice enregistre, Bob enregistre dix minutes plus tard et
écrase Alice sans le savoir. Le même numéro de version est donc remis au
client, dans l'en-tête `ETag`. Pour modifier, le client renvoie la version
qu'il a lue (`If-Match`). Si elle n'est plus la bonne, l'API répond
`412 Precondition Failed` et joint l'état actuel. Le site affiche alors les deux
versions côte à côte.

C'est le même principe qu'entre l'API et la base, appliqué un étage plus haut.

Cela illustre aussi une phrase du cours sur REST : « le client est responsable
de la gestion de l'état de la ressource ».

→ `_verifier_version()` dans `films.py` ; `test_modifications_simultanees_une_seule_gagne`

### Pourquoi une clé d'idempotence sur les POST ?

Le cours signale deux fois le problème : « risque d'exécution multiple d'une
même requête → identification des requêtes » (chap. IV) et, pour `POST`,
« création multiple d'une même ressource » (chap. VI). Un double-clic sur
« Ajouter un exemplaire », ou un ré-essai après un délai dépassé, crée deux
exemplaires ; et l'API ne peut pas deviner que c'est une erreur, car deux DVD
identiques sont légitimes.

Chaque formulaire de création contient donc un identifiant unique, envoyé dans
l'en-tête `Idempotency-Key`. L'API réserve la clé dans la collection
`idempotence` (son `_id` est unique : une seule requête y parvient), exécute la
création, puis mémorise la réponse. Si la même requête revient, elle reçoit la
réponse mémorisée ; si elle arrive pendant que la première s'exécute, elle
l'attend. Un index TTL efface les clés au bout de 24 heures. C'est aussi ce qui
autorise le site à rejouer un `POST` après une coupure.

→ `API/videotheque_api/idempotence.py`

## Échanges entre les tiers

### Pourquoi l'API est-elle sans état, et la session côté site ?

REST est sans état : chaque requête contient tout ce qu'il faut pour la
traiter. L'API ne garde donc aucune session. À la connexion, elle remet un
jeton signé que le site renvoie à chaque appel.

La session de l'utilisateur vit dans le tiers présentation, dans un cookie
signé. Le site lui-même ne garde rien en mémoire : ses processus sont
interchangeables.

### Pourquoi le site ne valide-t-il pas les formulaires ?

Une règle écrite à deux endroits finit par diverger. La validation fait
autorité dans l'API, qui ne fait confiance à aucun client. Le site transmet la
saisie et affiche les messages de l'API sous les champs concernés. Les
attributs HTML (`required`, `min`, `max`) ne sont qu'un confort.

### Pourquoi un seul module pour appeler l'API ?

`videotheque_web/client_api.py` est le seul endroit qui connaît l'adresse de
l'API. C'est ce qui permet de déplacer l'API sur une autre machine en changeant
une variable, et de tester le site sans l'API en remplaçant ce client.

### Quelle gestion des fautes côté client ?

Celle du cours (« panne du serveur : gestion côté client ») :

| Cours | Mise en œuvre |
|---|---|
| Utilisation d'un timeout | 1,5 s pour établir la connexion, 4 s pour la réponse |
| Ré-essai | 3 essais, avec une pause croissante |
| Risque d'exécution multiple | On ne rejoue que `GET`, `PUT`, `DELETE`, et `POST` muni d'une clé d'idempotence |
| Identification des requêtes | Même `X-Request-Id` à chaque essai, repris dans le journal de l'API |
| Abandon | Page d'explication, ou catalogue en lecture seule depuis la copie de secours |

Le rejeu d'un `PUT` a une conséquence assumée : si le premier essai a réussi
mais que sa réponse s'est perdue, le second reçoit un `412` (la version a déjà
avancé). L'utilisateur voit une page de conflit où les deux versions sont
identiques. On peut avoir un faux conflit, jamais une perte.

### Pourquoi une copie de secours du catalogue ?

Pour que la panne d'un tiers ne rende pas tout le système inutilisable. Le site
garde la dernière liste complète reçue et la sert, en lecture seule et avec un
bandeau, quand l'API ne répond plus, ou quand elle répond `503` parce que la
base est arrêtée (l'API abandonne au bout de 3 secondes au lieu d'attendre). La copie ne contient que la vue publique
des films : elle peut avoir été demandée par un gestionnaire, mais elle est
servie à tout le monde.

→ `videotheque_web/cache.py`, `serveur/tests/test_mode_degrade.py`

## Exécution et déploiement

### Pourquoi gunicorn plutôt que `app.run(debug=True)` ?

`app.run` est le serveur de développement de Flask : un seul processus, et en
mode debug une console Python interactive accessible depuis le navigateur.
Exposé sur `0.0.0.0`, c'est une prise de contrôle de la machine. gunicorn est un
serveur WSGI de production, à plusieurs processus. C'est d'ailleurs ce passage
à plusieurs processus qui rend le contrôle de version nécessaire.

### Pourquoi une seule image, et le code monté depuis l'hôte ?

C'est ce que demande le sujet. L'image contient Python, Flask et
l'arborescence ; le code de chaque tiers est monté dans `/app`. Le montage est
en lecture seule : un conteneur compromis ne peut pas modifier son propre code.
MongoDB tourne dans son image officielle, comme dans le cours.

### Pourquoi trois réseaux Docker dès la version sur une machine ?

Pour que chaque conteneur ne joigne que son voisin : le client joint le site
(réseau `frontal`), le site joint l'API (réseau `interne`), l'API joint la base
(réseau `donnees`). Le site, s'il était compromis, ne pourrait même pas ouvrir
une connexion vers la base. Seul le port du site est publié.

Et pour que la segmentation ne soit pas un chantier mais un changement de
configuration : sur trois machines, le même code tourne ; seules changent
l'adresse de l'API et les adresses d'écoute.

### Pourquoi un compte MongoDB à part pour l'API ?

Le compte `root` de MongoDB peut tout : créer des comptes, effacer n'importe
quelle base. L'API n'en a pas besoin. Au premier démarrage, un script
(`deploiement/mongo/creer_compte_application.sh`) crée le compte `videotheque`,
qui ne peut que lire et écrire dans la base `videotheque` (et dans sa base de
tests). C'est le principe du moindre privilège : si l'API était compromise, les
dégâts resteraient limités à sa base. Les deux mots de passe sont tirés au
hasard dans `deploiement/.env`, jamais dans le code.

### Pourquoi borner la mémoire de MongoDB ?

Par défaut, MongoDB réserve pour son cache la moitié de la mémoire de la
machine. Les VM du lab sont petites et portent aussi l'API : le cache est
limité à 256 Mo (`--wiredTigerCacheSizeGB 0.25`), largement assez pour une
vidéothèque. C'est le « dimensionnement des acteurs » du cours.

L'ordre « une machine d'abord, puis segmenter » permet de ne déboguer qu'une
famille de problèmes à la fois : le code d'abord, le réseau ensuite.

### Pourquoi copier le code par SSH plutôt que `git pull` sur les VM ?

Les VM n'ont alors besoin ni de git ni d'un accès à GitHub, et chacune ne
reçoit que son tiers. La VM du site n'a jamais le code de l'API ni la base.
C'est le « déploiement » du cours au sens littéral : copie des briques
logicielles, configuration, paramétrage.

### Pourquoi une règle iptables dans DOCKER-USER, et pas ufw ?

Docker publie un port en redirigeant le trafic vers le conteneur. Ce trafic
passe par la chaîne `FORWARD`, pas par `INPUT` : une règle ufw « deny 5000 »
n'a aucun effet sur un port publié par Docker. La chaîne `DOCKER-USER` est
prévue pour l'administrateur et consultée avant les règles de Docker.

→ `deploiement/scripts/pare_feu.sh`

## Limites connues

- **Pas de pagination** de `GET /films` : adapté à quelques milliers de films.
- **Recherche par expression régulière** sur un champ normalisé : simple et
  sans accents, mais sans index plein texte. Au-delà de quelques dizaines de
  milliers de films, un index de texte MongoDB serait plus rapide.
- **Un seul serveur MongoDB.** Pas de réplication : si le disque de la VM est
  perdu, seules restent les copies faites par `make sauvegarde`. Une grappe
  répliquée (replica set) apporterait aussi les transactions multi-documents.
- **Dernier administrateur.** La règle « il reste au moins un administrateur »
  est vérifiée puis appliquée en deux temps : deux administrateurs qui se
  retirent mutuellement leurs droits à la même seconde pourraient la contourner.
  L'opération est rare et réservée aux administrateurs.
- **Un seul réalisateur** par film.
- **Sans le frontal HTTPS** (`make demarrer` simple), le navigateur et le site
  échangent en clair, mot de passe compris : à réserver au réseau du lab.
- **Échanges entre VM en HTTP.** Le jeton circule en clair entre le site et
  l'API. C'est acceptable sur un réseau interne filtré par pare-feu ; l'étape
  suivante serait TLS entre les tiers.
- **Certificat auto-signé** sur le frontal : le navigateur affiche un
  avertissement.
- **Jeton non révocable individuellement.** Un jeton volé reste valable jusqu'à
  son expiration (une heure), sauf si le compte est supprimé.
- **Blocage de compte.** Cinq échecs bloquent un compte cinq minutes : c'est
  une protection, mais aussi un moyen de gêner un utilisateur dont on connaît
  l'identifiant.
- **Mode dégradé en lecture seule**, limité au catalogue public.
- **Journal non borné** : la collection grandit sans rotation.
- **Processeurs sans AVX** : MongoDB 5 et plus l'exigent. Sur une VM qui ne
  l'expose pas, `MONGO_IMAGE=mongo:4.4` dans `deploiement/.env` (voir le dépannage).

## Import des films depuis Internet

Le sujet propose de créer le fichier de la vidéothèque « à l'aide d'une fonction
exploitant des appels externes ». Le gestionnaire tape un titre sur
`/films/importer`, choisit un film parmi les résultats, et le formulaire d'ajout
se remplit (titre, année, réalisateur, acteurs, genres, et avec TMDb le
synopsis, la durée et l'affiche). Il relit et enregistre : la fiche passe par
`POST /films` et la validation de l'API, comme une saisie à la main.

- **Deux sources, une interface.** TMDb donne les affiches et des textes en
  français, mais demande un jeton gratuit (`TMDB_JETON` dans `deploiement/.env`).
  Sans jeton, le site utilise Wikidata, libre et sans compte. Le code
  (`serveur/videotheque_web/sources_externes.py`) expose les deux avec les mêmes
  fonctions `chercher` et `fiche`.
- **C'est le site qui appelle, pas l'API.** L'API est sur le réseau interne,
  sans accès à Internet ; le cloisonnement reste intact.
- **Données externes non fiables.** Références contrôlées par une expression
  régulière avant tout appel, textes coupés aux limites de l'API, adresse
  d'affiche reconstruite par le site, délai maximal sur chaque appel. Si la
  source ne répond pas, un message le dit et la saisie à la main reste possible.
- **Le jeton dans un en-tête.** `Authorization: Bearer …`, jamais dans l'adresse :
  il n'apparaît pas dans les journaux.
