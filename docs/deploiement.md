# Déploiement

Deux façons de déployer la même application, dans l'ordre conseillé :

1. **sur une machine** : les deux conteneurs sur le même hôte Docker ;
2. **sur trois machines** : un tiers par machine virtuelle, avec un pare-feu
   entre les tiers.

Le code et l'image Docker sont identiques dans les deux cas. Commencer par une
machine permet de valider l'application ; passer à trois ne met ensuite en jeu
que le réseau.

## Prérequis

Sur chaque machine qui fait tourner des conteneurs :

- Docker avec le greffon `docker compose` ;
- le compte utilisé doit pouvoir lancer Docker sans `sudo` (groupe `docker`), ou être root ;
- `make`, `openssl`, `curl`, `tar`.

```bash
docker --version
```

```bash
docker compose version
```

## Sur une machine

```bash
git clone https://github.com/ryzdeede/705v2.git
```

```bash
cd 705v2
```

```bash
make demarrer
```

Le dépôt étant privé, `git clone` demande une authentification : un jeton
d'accès personnel GitHub, ou une clé SSH déclarée sur GitHub. On peut aussi
copier le dossier depuis son poste (`scp -r 705v2 etudiant@<machine>:`).

`make demarrer` enchaîne :

1. création de `deploiement/.env` avec des secrets tirés au hasard (la première fois) ;
2. construction de l'image `videotheque-flask` ;
3. tests unitaires des deux tiers, exécutés dans des conteneurs ;
4. démarrage coordonné : l'API d'abord, le site quand l'API est en bonne santé ;
5. test de fumée : le site répond, joint l'API, protège ses pages de gestion ;
6. preuve du cloisonnement : l'API n'est joignable que par le site.

Si une étape échoue, les suivantes ne sont pas exécutées.

Le site est alors sur `http://<adresse de la machine>:8080`. Le compte
administrateur est `admin` ; son mot de passe est affiché à la première
exécution et reste lisible dans `deploiement/.env`.

Pour avoir des films à montrer :

```bash
make demo
```

### Avec le frontal HTTPS

```bash
make demarrer-https NOM=10.0.0.11
```

`NOM` est le nom ou l'adresse que l'on tape dans le navigateur ; il est inscrit
dans le certificat. Le site est alors sur `https://<adresse>/` (ports 80 et
443), et le port 8080 n'est plus ouvert que localement. Le certificat est
auto-signé : le navigateur affiche un avertissement, c'est attendu.

### Commandes utiles

| Commande | Effet |
|---|---|
| `make` | Liste des commandes |
| `make etat` | État des conteneurs |
| `make journaux` | Journaux en direct |
| `make tests` | Tests unitaires dans les conteneurs |
| `make fumee` | Test de fumée |
| `make cloisonnement` | Preuve que l'API n'est joignable que par le site |
| `make tester-api` | Chaque fonction de l'API testée avec curl (36 requêtes) |
| `make persistance` | Preuve que les données survivent à la recréation des conteneurs |
| `make charge` | Test de charge : 500 pages, 20 visiteurs simultanés |
| `make couverture` | Tests unitaires avec leur couverture du code |
| `make arreter` | Arrête et supprime les conteneurs ; les données restent |

Pendant le développement, pour que les serveurs se relancent quand le code
change :

```bash
RECHARGEMENT=1 make demarrer
```

### Réglages (`deploiement/.env`)

| Variable | Rôle |
|---|---|
| `CLE_JETONS` | Clé qui signe les jetons de l'API |
| `CLE_SESSION` | Clé qui signe le cookie de session du site |
| `ADMIN_IDENTIFIANT`, `ADMIN_MOT_DE_PASSE` | Compte créé au premier démarrage de l'API |
| `UID_HOTE`, `GID_HOTE` | Compte sous lequel tournent les conteneurs |
| `PUBLICATION_WEB` | Port publié du site (`8080`, ou `adresse:port`) |

## Sur trois machines

| Machine | Rôle | Contient | Écoute | Accepte |
|---|---|---|---|---|
| VM 1, frontale | Proxy HTTPS (nginx) | Configuration du proxy, certificat | 80, 443 | Les clients |
| VM 2, présentation | Site Flask | Code du site | 5000 | La VM 1 seulement |
| VM 3, données | API REST | Code de l'API, fichiers JSON | 5000 | La VM 2 seulement |

Le déploiement se lance depuis un **poste d'administration** : n'importe quelle
machine qui a ce dépôt et qui joint les trois VM en SSH (le poste physique, ou
l'une des VM).

### 1. Échange de clés SSH

Depuis le poste d'administration, vers chacune des trois VM :

```bash
ssh-copy-id etudiant@10.0.0.11
```

`ssh etudiant@10.0.0.11` ne doit plus demander de mot de passe.

### 2. Inventaire

```bash
cp deploiement/inventaire.exemple.env deploiement/inventaire.env
```

Puis y indiquer, pour chaque VM, l'accès SSH et l'adresse par laquelle les
autres VM la joignent. Ce fichier n'est pas suivi par git.

### 3. Déploiement

```bash
make deployer-segmente
```

Pour chaque VM, dans l'ordre données, présentation, frontale : copie du code
par SSH, écriture de sa configuration, construction de l'image, démarrage,
attente de la bonne santé. Puis test de fumée depuis le poste d'administration.

Chaque VM ne reçoit que ce qui la concerne :

| VM | Code reçu | Secrets reçus |
|---|---|---|
| Données | `API/`, `deploiement/` | Clé des jetons, compte administrateur |
| Présentation | `serveur/`, `deploiement/` | Clé de session |
| Frontale | `deploiement/` | Aucun |

Les secrets sont tirés au hasard à la première exécution et gardés dans
`deploiement/secrets.env` sur le poste d'administration (non suivi par git).

### 4. Pare-feu

```bash
make pare-feu
```

Pose une règle sur la VM des données (seule la VM de présentation atteint le
port 5000) et une sur la VM de présentation (seule la VM frontale l'atteint).
`sudo` est demandé sur chacune.

Les règles sont posées dans la chaîne iptables `DOCKER-USER` ; la raison est
expliquée dans `deploiement/scripts/pare_feu.sh`. Elles ne survivent pas à un
redémarrage de la machine : relancer `make pare-feu`, ou les rendre
persistantes avec le paquet `iptables-persistent`.

### 5. Vérification

```bash
make fumee-segmente
```

Vérifie, depuis le poste d'administration, que le site répond par le frontal
et que ni l'API ni le site ne sont joignables directement. Cette seconde
partie échoue tant que le pare-feu n'est pas posé, ou si le poste
d'administration est lui-même l'une des machines autorisées.

Jeu de démonstration :

```bash
deploiement/scripts/deployer_segmente.sh demo
```

### Ce qui change entre une et trois machines

| | Une machine | Trois machines |
|---|---|---|
| Image Docker | `videotheque-flask` | la même |
| Code | `API/`, `serveur/` | le même |
| Adresse de l'API vue du site | `http://api:5000` (nom Docker) | `http://<adresse VM 3>:5000` |
| Port de l'API | non publié | publié sur l'adresse interne de la VM 3 |
| Isolement de l'API | réseau Docker interne | pare-feu de la VM 3 |
| Chiffrement | facultatif (`make demarrer-https`) | frontal HTTPS sur la VM 1 |

## Ce qui a été vérifié, et ce qui reste à vérifier sur le lab

Vérifié à chaque envoi sur GitHub (intégration continue, sur une machine
neuve) : `make demarrer`, `make demo`, `make demarrer-https`.

Vérifié en simulation, les trois « machines » étant trois répertoires d'un même
hôte Docker reliés par l'adresse de cet hôte :

- `deployer_segmente.sh` de bout en bout (copie, configuration, démarrage, test de fumée) ;
- la règle de pare-feu : une machine non autorisée n'atteint plus le port, la
  machine autorisée oui, et le site continue de fonctionner par le frontal.

Reste à vérifier sur les VM du lab, que la simulation ne peut pas reproduire :

- les adresses réelles et le fait que le poste d'administration joint les trois VM ;
- la disponibilité de `sudo` pour `make pare-feu` ;
- l'accès des VM à Internet pour construire l'image (Docker Hub et PyPI).

## Données

Les données sont dans `API/donnees/` sur la machine qui porte l'API. Elles
survivent à `make arreter` et à un nouveau déploiement.

Sauvegarde :

```bash
tar -czf sauvegarde-videotheque.tgz -C API donnees
```

Remise à zéro (conteneurs arrêtés) : supprimer le contenu de `API/donnees/`
sauf `.gitkeep`. Le compte administrateur sera recréé au démarrage suivant.

## Dépannage

| Symptôme | Cause probable | Remède |
|---|---|---|
| `CLE_JETONS … absente` | `deploiement/.env` n'existe pas | `make preparer` |
| `port is already allocated` | Le port 8080 est pris | Changer `PUBLICATION_WEB` dans `deploiement/.env` |
| `permission denied` sur le socket Docker | Compte hors du groupe `docker` | `sudo usermod -aG docker $USER`, puis se reconnecter |
| Conteneur `api` en mauvaise santé, `Permission denied: '/donnees/…'` | `API/donnees/` n'appartient pas au compte des conteneurs | `deploiement/scripts/compte_conteneurs.sh` en root, ou `chown` vers le compte indiqué dans `.env` |
| Conteneur en mauvaise santé, `Permission denied` ou module introuvable sous `/app` | Le code n'est pas lisible par le compte des conteneurs (machine au masque de création restrictif) | `chmod -R a+rX API serveur` |
| Bandeau « mode dégradé » qui ne part pas | L'API est arrêtée ou injoignable | `make etat`, `make journaux` |
| `502 Bad Gateway` par le frontal | Le site est injoignable depuis la VM frontale | Vérifier `AMONT_WEB` et la règle de pare-feu de la VM de présentation |
| Le site segmenté affiche « mode dégradé » | La VM de présentation ne joint pas l'API | Vérifier `API_URL` et la règle de pare-feu de la VM des données (adresse autorisée) |
| Avertissement de certificat dans le navigateur | Certificat auto-signé | Attendu ; accepter l'exception |
| `429` sur la page de connexion | Limite de tentatives du frontal | Attendre une minute |
