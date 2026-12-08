# Démonstrations

Huit scénarios courts, reproductibles, qui montrent chacun une propriété du
système. Tous partent de la pile lancée sur une machine avec des films :

```bash
make demarrer
```

```bash
make demo
```

Le mot de passe du compte `admin` est dans `deploiement/.env`.

## 1. Un film, plusieurs exemplaires

**Ce que ça montre :** le modèle de données (l'œuvre et ses copies).

1. Ouvrir le catalogue, puis la fiche de « Pulp Fiction » : un Blu-ray et un fichier numérique.
2. Sans être connecté : on voit les supports et la disponibilité, mais ni l'étagère ni l'emprunteur.
3. Se connecter : l'emplacement et le nom de l'emprunteur apparaissent.
4. Le Blu-ray est prêté, le fichier reste disponible ; le fichier n'a pas de bouton « Prêter ».

## 2. Deux personnes modifient le même film

**Ce que ça montre :** le numéro de version ; rien n'est écrasé.

1. Se connecter dans deux navigateurs (ou une fenêtre normale et une fenêtre privée).
2. Dans les deux, ouvrir la même fiche et cliquer « Modifier ».
3. Dans le premier, changer le synopsis et enregistrer : accepté.
4. Dans le second, changer autre chose et enregistrer : page de conflit, avec
   la version actuelle et la saisie côte à côte.

La même situation, jouée automatiquement avec douze clients simultanés :

```bash
cd deploiement && docker compose exec -T api sh -c 'MONGO_URL_TESTS="$MONGO_URL" python -m pytest tests/test_concurrence.py -v'
```

## 3. À quoi sert le numéro de version dans la base

**Ce que ça montre :** sans contrôle de version, des écritures concurrentes se perdent.

```bash
make concurrence
```

Huit processus ajoutent chacun 50 fois 1 au même document MongoDB. Résultat
attendu : 400 sur 400 avec le contrôle, nettement moins sans (le chiffre varie
d'une exécution à l'autre ; entre 110 et 250 lors de nos essais).

## 4. L'API tombe

**Ce que ça montre :** la gestion des fautes entre tiers.

```bash
cd deploiement && docker compose stop api
```

1. Recharger le catalogue : il s'affiche encore, avec le bandeau « mode dégradé », en lecture seule.
2. Tenter une page de gestion (« Prêts ») : page d'explication, pas d'erreur brute.
3. `http://<machine>:8080/sante` répond toujours, et signale `"api": "indisponible"`.

```bash
cd deploiement && docker compose start api
```

4. Recharger : le bandeau disparaît, les données sont intactes.

Même chose en arrêtant la base au lieu de l'API (`docker compose stop mongo`) :
l'API répond `503`, et le site passe en mode dégradé de la même façon.

## 5. Le cloisonnement réseau

**Ce que ça montre :** seul le site peut joindre l'API, seule l'API la base.

```bash
make cloisonnement
```

Les huit vérifications : le site joint l'API ; ni l'API ni la base n'ont de
port publié ; un conteneur placé sur le réseau des clients ne joint pas l'API,
ni par son nom ni par son adresse IP ; le site ne joint pas la base ; la base
refuse une connexion sans mot de passe ; le compte de l'API n'a aucun droit sur
la base d'administration.

Sur trois machines, après `make pare-feu` :

```bash
make fumee-segmente
```

## 6. Le site masque, l'API refuse

**Ce que ça montre :** la sécurité ne repose pas sur l'interface.

Un formulaire forgé, sans jeton CSRF, est refusé par le site (400) :

```bash
curl -s -o /dev/null -w "%{http_code}\n" -X POST -d "titre=Film forgé" http://127.0.0.1:8080/films/nouveau
```

Une écriture envoyée directement à l'API, sans jeton, est refusée par l'API
(401). On la lance depuis le conteneur du site, seul endroit d'où l'API est
joignable :

```bash
cd deploiement && docker compose exec -T web python -c "import requests; r = requests.post('http://api:5000/api/v1/films', json={'titre': 'Film pirate', 'annee': 2020}); print(r.status_code, r.json()['erreur']['code'])"
```

Et dans le navigateur, connecté comme gestionnaire : l'adresse
`/admin/utilisateurs` répond « Accès refusé ».

## 7. Tout reconstruire en une commande

**Ce que ça montre :** le déploiement automatique, et que les données survivent.

```bash
make arreter
```

```bash
make demarrer
```

Image, tests dans les conteneurs, démarrage, test de fumée, cloisonnement ; les
films ajoutés avant l'arrêt sont toujours là. Sur GitHub, l'onglet « Actions »
montre la même séquence rejouée à chaque envoi.

## 8. Ce qu'il y a dans la base

**Ce que ça montre :** la hiérarchie base / collections / documents du cours.

```bash
make base
```

Puis, dans le shell MongoDB :

```javascript
show collections
db.films.findOne({titre: "Pulp Fiction"})
db.films.getIndexes()
db.journal.find().sort({date: -1}).limit(3)
```

Un film est un document qui contient ses exemplaires et leurs prêts ; les index
portent les règles d'unicité.

## Les tests comme démonstrations

Les tests de bout en bout lancent les deux tiers pour de vrai et rejouent les
scénarios 2 et 4, ainsi que l'envoi en double d'un formulaire et vingt
écritures simultanées :

```bash
docker run -d --rm --name mongo-tests -p 127.0.0.1:27017:27017 mongo:8.0
```

```bash
MONGO_URL_TESTS=mongodb://127.0.0.1:27017 python -m pytest tests_integration -v -p no:cacheprovider
```

(avec les dépendances de `API/requirements.txt` installées).

## Déroulé possible pour une présentation de dix minutes

| Durée | Contenu | Support |
|---|---|---|
| 1 min 30 | Le problème et le modèle : film, exemplaire, prêt | Diagramme de `modelisation.md` §3, puis scénario 1 |
| 1 min 30 | Les acteurs, leur rôle et leur charge ; qui parle à qui | Schéma général, tableau des acteurs |
| 1 min 30 | Parcours dans l'application : catalogue, fiche, ajout, prêt | Le site |
| 1 min 30 | Écritures concurrentes : version dans la base et dans le client | Scénarios 3 puis 2 |
| 1 min | Panne d'un tiers | Scénario 4 |
| 1 min | Sécurité par couche | Scénario 6, tableau de `securite.md` |
| 1 min | Une machine, puis trois : ce qui change et ce qui ne change pas | Schémas réseau, scénario 5 |
| 1 min | Tests et déploiement en une commande | Scénario 7, onglet Actions |
| 30 s | Limites et évolutions | `choix_techniques.md`, « Limites connues » |
