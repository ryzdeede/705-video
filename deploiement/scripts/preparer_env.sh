#!/usr/bin/env bash
# Crée deploiement/.env avec des secrets tirés au hasard, s'il n'existe pas déjà.
#
# Les secrets (clés de signature, mot de passe administrateur) ne sont jamais
# écrits dans le code ni dans le dépôt : ils vivent dans ce fichier, ignoré par
# git, et arrivent aux conteneurs par des variables d'environnement.
set -euo pipefail

cd "$(dirname "$0")/.."
FICHIER=.env

# Mots de passe de MongoDB : le compte root (administration seulement) et le
# compte de l'application, celui avec lequel l'API se connecte.
secrets_mongo() {
    cat <<FIN

# MongoDB : compte d'administration (root), jamais utilisé par l'API…
MONGO_ROOT_MOT_DE_PASSE=$(openssl rand -hex 16)
# … et compte de l'application (lecture/écriture sur la base videotheque seulement).
MONGO_MOT_DE_PASSE=$(openssl rand -hex 16)
FIN
}

if [ -f "$FICHIER" ]; then
    # Fichier d'une version précédente, sans base de données : on complète.
    if ! grep -q '^MONGO_MOT_DE_PASSE=' "$FICHIER"; then
        secrets_mongo >> "$FICHIER"
        echo "$FICHIER complété avec les mots de passe de MongoDB."
    else
        echo "$FICHIER existe déjà : rien n'est modifié."
    fi
    exit 0
fi

MOT_DE_PASSE=$(openssl rand -hex 10)

umask 077   # fichier lisible par son seul propriétaire
cat > "$FICHIER" <<FIN
# Généré par scripts/preparer_env.sh. Ne jamais commiter ce fichier.

# Clé qui signe les jetons d'accès délivrés par l'API.
CLE_JETONS=$(openssl rand -hex 32)
# Clé qui signe le cookie de session du site.
CLE_SESSION=$(openssl rand -hex 32)

# Compte administrateur créé au premier démarrage de l'API.
ADMIN_IDENTIFIANT=admin
ADMIN_MOT_DE_PASSE=$MOT_DE_PASSE
$(secrets_mongo)

# Compte sous lequel tournent les conteneurs (voir scripts/compte_conteneurs.sh).
$(scripts/compte_conteneurs.sh)

# Port de l'hôte sur lequel le site est publié (forme « port » ou « adresse:port »).
PUBLICATION_WEB=8080

# Facultatif : jeton d'accès (« API Read Access Token ») de themoviedb.org pour
# importer les films avec leur affiche. Vide : l'import passe par Wikidata.
TMDB_JETON=
FIN

echo "$FICHIER créé."
echo "Compte administrateur : admin / $MOT_DE_PASSE"
echo "(le mot de passe reste lisible dans deploiement/$FICHIER)"
