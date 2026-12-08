# Choix techniques

Chaque choix est donné avec sa raison, la notion du cours qu'il met en œuvre,
et l'endroit du code où le vérifier.

## Fil conducteur

Une application répartie se juge moins sur ce qu'elle fait quand tout va bien
que sur ce qui arrive quand deux personnes écrivent en même temps, quand un
tiers tombe, ou quand le réseau est cloisonné. Les choix ci-dessous répondent à
ces trois situations, qui sont celles des chapitres I (firewalls, réseaux
privés) et IV (rémanence, concurrence, gestion des fautes) du cours.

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
diacritiques, minuscules). La même forme sert à détecter les doublons.

→ `sans_accents()` dans `API/videotheque_api/outils.py`

## Concurrence : le fichier JSON comme donnée rémanente partagée

Le cours distingue les données non rémanentes (situation idéale : pas de
concurrence, pas de tolérance aux fautes à gérer) des données rémanentes, pour
lesquelles il faut gérer persistance, concurrence et tolérance aux fautes. Un
fichier JSON modifié par un serveur web est exactement le second cas.

### Pourquoi un verrou de fichier, et pas un verrou en mémoire ?

L'API tourne dans gunicorn avec plusieurs processus. Chaque processus a sa
propre mémoire : un `threading.Lock` ne protège que les fils d'un même
processus. Le verrou est donc posé sur un fichier (`fcntl.flock`), que le
système d'exploitation arbitre entre tous les processus.

Sans verrou, deux écritures se croisent : A lit, B lit, A écrit, B écrit, et le
travail de A a disparu. Le script `API/scripts/demo_verrou.py` le montre : huit
processus font chacun 50 incréments ; avec le verrou on obtient 400, sans lui
nettement moins (entre 50 et 110 lors de nos essais).

Le verrou est posé sur un fichier à part (`videotheque.json.verrou`) parce que
le fichier de données est remplacé à chaque écriture : verrouiller un fichier
qui va être remplacé ne protège rien.

→ `API/videotheque_api/stockage.py`, `API/tests/test_stockage.py`

### Pourquoi une écriture « atomique » ?

Si le serveur s'arrête au milieu d'un `json.dump`, le fichier est tronqué et
tout le catalogue est perdu. On écrit donc dans un fichier temporaire, on force
son écriture sur le disque, puis on le renomme à la place de l'ancien. Le
renommage est atomique : à tout instant le fichier est soit l'ancien, soit le
nouveau. Conséquence utile : les lectures n'ont pas besoin de verrou.

Détail de mise en œuvre : il faut monter dans le conteneur le **répertoire** de
données et non le fichier, sinon le renommage échoue.

### Pourquoi garder une sauvegarde de la version précédente ?

C'est la « stratégie de reprise » du cours (remise dans un état sauvegardé) :
si le fichier principal est illisible, l'API se replie sur
`videotheque.json.sauvegarde`.

### Pourquoi un numéro de version par film ?

Le verrou empêche deux écritures de se mélanger, mais pas la mise à jour
perdue « lente » : Alice et Bob ouvrent le même formulaire, Alice enregistre,
Bob enregistre dix minutes plus tard et écrase Alice sans le savoir. Chaque
film porte un numéro de version, renvoyé dans l'en-tête `ETag`. Pour modifier,
le client renvoie la version qu'il a lue (`If-Match`). Si elle n'est plus la
bonne, l'API répond `412 Precondition Failed` et joint l'état actuel.

C'est un contrôle de concurrence « optimiste » : on ne bloque personne pendant
qu'il remplit son formulaire, on vérifie au moment d'écrire. Le site affiche
alors les deux versions côte à côte.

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
l'en-tête `Idempotency-Key`. L'API mémorise la réponse donnée pour cette clé et
la renvoie telle quelle si la même requête revient. C'est aussi ce qui autorise
le site à rejouer un `POST` après une coupure.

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
bandeau, quand l'API ne répond plus. La copie ne contient que la vue publique
des films : elle peut avoir été demandée par un gestionnaire, mais elle est
servie à tout le monde.

→ `videotheque_web/cache.py`, `serveur/tests/test_mode_degrade.py`

## Exécution et déploiement

### Pourquoi gunicorn plutôt que `app.run(debug=True)` ?

`app.run` est le serveur de développement de Flask : un seul processus, et en
mode debug une console Python interactive accessible depuis le navigateur.
Exposé sur `0.0.0.0`, c'est une prise de contrôle de la machine. gunicorn est un
serveur WSGI de production, à plusieurs processus. C'est d'ailleurs ce passage
à plusieurs processus qui rend le verrou de fichier nécessaire.

### Pourquoi une seule image, et le code monté depuis l'hôte ?

C'est ce que demande le sujet. L'image contient Python, Flask et
l'arborescence ; le code de chaque tiers est monté dans `/app`. Le montage est
en lecture seule : un conteneur compromis ne peut pas modifier son propre code.

### Pourquoi deux réseaux Docker dès la version sur une machine ?

Pour que la segmentation ne soit pas un chantier mais un changement de
configuration. Sur une machine, l'API est déjà isolée : réseau interne sans
sortie, aucun port publié. Sur trois machines, le même code tourne ; seules
changent l'adresse de l'API et les adresses d'écoute.

L'ordre « une machine d'abord, puis segmenter » permet de ne déboguer qu'une
famille de problèmes à la fois : le code d'abord, le réseau ensuite.

### Pourquoi copier le code par SSH plutôt que `git pull` sur les VM ?

Les VM n'ont alors besoin ni de git ni d'un accès à GitHub, et chacune ne
reçoit que son tiers. La VM du site n'a jamais le code de l'API ni les données.
C'est le « déploiement » du cours au sens littéral : copie des briques
logicielles, configuration, paramétrage.

### Pourquoi une règle iptables dans DOCKER-USER, et pas ufw ?

Docker publie un port en redirigeant le trafic vers le conteneur. Ce trafic
passe par la chaîne `FORWARD`, pas par `INPUT` : une règle ufw « deny 5000 »
n'a aucun effet sur un port publié par Docker. La chaîne `DOCKER-USER` est
prévue pour l'administrateur et consultée avant les règles de Docker.

→ `deploiement/scripts/pare_feu.sh`

## Limites connues

- **Passage à l'échelle.** Le fichier JSON est relu en entier à chaque requête
  et réécrit en entier à chaque écriture. C'est adapté à quelques milliers de
  films. Le stockage est isolé dans `stockage.py` : le remplacer par MongoDB
  (vu en cours) ne toucherait ni les routes ni le site.
- **Pas de pagination** de `GET /films`.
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
- **Journal non borné** : il grandit sans rotation.
- **Sauvegarde locale seulement** : la version précédente est sur le même
  disque que l'original.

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
