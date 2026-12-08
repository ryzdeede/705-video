#!/usr/bin/env bash
# Déploiement segmenté : un tiers par machine virtuelle.
#
#   VM frontale ── HTTPS ──► VM site ── HTTP + JSON ──► VM API ──► MongoDB (même VM)
#
# Lancé depuis un poste qui joint les trois VM en SSH (échange de clés fait).
# Chaque VM ne reçoit que ce dont elle a besoin : son code, sa configuration,
# ses secrets. La VM du site n'a jamais ni le code de l'API, ni la base.
#
#   scripts/deployer_segmente.sh deployer   copie, configure, lance, vérifie
#   scripts/deployer_segmente.sh pare-feu   pose les règles de filtrage (sudo sur les VM)
#   scripts/deployer_segmente.sh fumee      vérifie le site et le cloisonnement
#   scripts/deployer_segmente.sh demo       charge le jeu de films de démonstration
#   scripts/deployer_segmente.sh arreter    arrête les conteneurs
set -euo pipefail

RACINE="$(cd "$(dirname "$0")/../.." && pwd)"
DEPLOIEMENT="$RACINE/deploiement"
INVENTAIRE="${INVENTAIRE:-$DEPLOIEMENT/inventaire.env}"
SECRETS="$DEPLOIEMENT/secrets.env"

if [ ! -f "$INVENTAIRE" ]; then
    echo "Inventaire absent : copiez deploiement/inventaire.exemple.env en inventaire.env et adaptez-le."
    exit 1
fi
# shellcheck disable=SC1090
source "$INVENTAIRE"
REP="${REPERTOIRE_DISTANT:-videotheque}"
PORT_API="${PORT_API:-5000}"
PORT_WEB="${PORT_WEB:-5000}"

distant() {   # distant <utilisateur@machine> <commande>
    local cible="$1"; shift
    ssh -o BatchMode=yes -o ConnectTimeout=8 "$cible" "$@"
}

preparer_secrets() {
    # Tirés au hasard une seule fois, gardés sur le poste d'administration.
    if [ ! -f "$SECRETS" ]; then
        (umask 077; cat > "$SECRETS" <<FIN
CLE_JETONS=$(openssl rand -hex 32)
CLE_SESSION=$(openssl rand -hex 32)
ADMIN_IDENTIFIANT=admin
ADMIN_MOT_DE_PASSE=$(openssl rand -hex 10)
MONGO_ROOT_MOT_DE_PASSE=$(openssl rand -hex 16)
MONGO_MOT_DE_PASSE=$(openssl rand -hex 16)
FIN
        )
        echo "Secrets créés dans deploiement/secrets.env (le compte admin s'y trouve)."
    fi
    # Fichier d'une version précédente, sans base de données : on complète.
    if ! grep -q '^MONGO_MOT_DE_PASSE=' "$SECRETS"; then
        (umask 077; printf 'MONGO_ROOT_MOT_DE_PASSE=%s\nMONGO_MOT_DE_PASSE=%s\n' \
            "$(openssl rand -hex 16)" "$(openssl rand -hex 16)" >> "$SECRETS")
    fi
    # shellcheck disable=SC1090
    source "$SECRETS"
}

envoyer() {   # envoyer <utilisateur@machine> <dossier>...
    local cible="$1"; shift
    echo "  copie de : $*"
    # On retire l'ancien code (jamais les données ni la configuration)…
    distant "$cible" "mkdir -p $REP && cd $REP && rm -rf \
        API/videotheque_api API/tests API/scripts API/jeu_demo \
        serveur/videotheque_web serveur/templates serveur/static serveur/tests \
        deploiement/image deploiement/scripts deploiement/mongo"
    # … puis on copie le nouveau, sans données locales ni secrets.
    tar -C "$RACINE" -czf - \
        --exclude='__pycache__' --exclude='.git' --exclude='.pytest_cache' \
        --exclude='*.env' --exclude='deploiement/proxy/certs' \
        "$@" | distant "$cible" "tar -xzf - --no-same-owner -C $REP"
}

ecrire_env() {   # ecrire_env <utilisateur@machine> : contenu lu sur l'entrée standard
    local cible="$1"
    distant "$cible" "umask 077 && cd $REP/deploiement && cat > .env \
        && scripts/compte_conteneurs.sh >> .env"
}

lancer() {   # lancer <utilisateur@machine> <fichier compose>
    echo "  démarrage des conteneurs"
    distant "$1" "cd $REP/deploiement && docker compose -f $2 up -d --build --wait"
}

deployer() {
    preparer_secrets

    echo "1/3  Tiers données (API + MongoDB) sur $SSH_API"
    envoyer "$SSH_API" API deploiement
    ecrire_env "$SSH_API" <<FIN
CLE_JETONS=$CLE_JETONS
ADMIN_IDENTIFIANT=$ADMIN_IDENTIFIANT
ADMIN_MOT_DE_PASSE=$ADMIN_MOT_DE_PASSE
MONGO_ROOT_MOT_DE_PASSE=$MONGO_ROOT_MOT_DE_PASSE
MONGO_MOT_DE_PASSE=$MONGO_MOT_DE_PASSE
ECOUTE_API=$IP_API:$PORT_API
FIN
    lancer "$SSH_API" compose.vm-api.yml

    echo "2/3  Tiers présentation sur $SSH_WEB"
    envoyer "$SSH_WEB" serveur deploiement
    ecrire_env "$SSH_WEB" <<FIN
CLE_SESSION=$CLE_SESSION
API_URL=http://$IP_API:$PORT_API/api/v1
ECOUTE_WEB=$IP_WEB:$PORT_WEB
FIN
    lancer "$SSH_WEB" compose.vm-web.yml

    echo "3/3  Frontal HTTPS sur $SSH_FRONTAL"
    envoyer "$SSH_FRONTAL" deploiement
    ecrire_env "$SSH_FRONTAL" <<FIN
AMONT_WEB=http://$IP_WEB:$PORT_WEB
FIN
    distant "$SSH_FRONTAL" "cd $REP/deploiement && scripts/generer_certificat.sh $NOM_PUBLIC $IP_FRONTAL"
    lancer "$SSH_FRONTAL" compose.vm-frontal.yml

    CURL_OPTIONS=-k "$DEPLOIEMENT/scripts/fumee.sh" "https://$NOM_PUBLIC"
    echo "Site : https://$NOM_PUBLIC/   (certificat auto-signé : avertissement attendu)"
    echo "Étape suivante : make pare-feu, puis make fumee-segmente"
}

pare_feu() {
    echo "Pare-feu de la VM API : seul le site ($IP_WEB) atteint le port $PORT_API"
    ssh -t "$SSH_API" "sudo $REP/deploiement/scripts/pare_feu.sh $IP_API $PORT_API $IP_WEB"
    echo "Pare-feu de la VM site : seul le frontal ($IP_FRONTAL) atteint le port $PORT_WEB"
    ssh -t "$SSH_WEB" "sudo $REP/deploiement/scripts/pare_feu.sh $IP_WEB $PORT_WEB $IP_FRONTAL"
}

fumee() {
    # Depuis ce poste : le site répond par le frontal, mais ni l'API ni le
    # site ne sont joignables directement.
    CURL_OPTIONS=-k "$DEPLOIEMENT/scripts/fumee.sh" "https://$NOM_PUBLIC" \
        "$IP_API:$PORT_API" "$IP_WEB:$PORT_WEB"
}

demo() {
    distant "$SSH_API" "cd $REP/deploiement && docker compose -f compose.vm-api.yml \
        exec -T api python scripts/charger_demo.py --avec-prets"
}

arreter() {
    distant "$SSH_FRONTAL" "cd $REP/deploiement && docker compose -f compose.vm-frontal.yml down"
    distant "$SSH_WEB" "cd $REP/deploiement && docker compose -f compose.vm-web.yml down"
    distant "$SSH_API" "cd $REP/deploiement && docker compose -f compose.vm-api.yml down"
}

case "${1:-}" in
    deployer) deployer ;;
    pare-feu) pare_feu ;;
    fumee)    fumee ;;
    demo)     demo ;;
    arreter)  arreter ;;
    *) sed -n '2,15p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
