#!/usr/bin/env bash
# Pare-feu d'une VM du déploiement segmenté : le port publié par Docker
# n'accepte plus qu'une seule machine.
#
#   sudo scripts/pare_feu.sh <adresse de cette VM> <port> <adresse autorisée> [retirer]
#
#   sur la VM de l'API :  sudo scripts/pare_feu.sh 10.0.0.13 5000 10.0.0.12
#   sur la VM du site :   sudo scripts/pare_feu.sh 10.0.0.12 5000 10.0.0.11
#
# Pourquoi iptables et pas ufw : Docker publie un port en redirigeant le trafic
# vers le conteneur (DNAT). Ce trafic ne passe pas par la chaîne INPUT, celle que
# règle ufw, mais par la chaîne FORWARD : une règle ufw « deny 5000 » serait
# sans effet. Docker réserve à l'administrateur une chaîne consultée avant les
# siennes, DOCKER-USER : c'est là qu'on filtre.
#
# La règle : tout paquet d'une connexion ouverte vers <cette VM>:<port>, dans
# le sens client -> serveur, et qui ne vient pas de l'adresse autorisée, est jeté.
# On reconnaît la connexion à sa destination d'origine (avant la redirection),
# ce qui laisse passer les connexions sortantes du conteneur vers d'autres machines.
set -euo pipefail

if [ $# -lt 3 ]; then
    sed -n '2,8p' "$0" | sed 's/^# \{0,1\}//'
    exit 2
fi
IP_LOCALE=$1
PORT=$2
AUTORISEE=$3
ACTION=${4:-poser}

REGLE=(-p tcp -m conntrack --ctorigdst "$IP_LOCALE" --ctorigdstport "$PORT" --ctdir ORIGINAL
       ! -s "$AUTORISEE" -j DROP)

if [ "$ACTION" = "retirer" ]; then
    iptables -D DOCKER-USER "${REGLE[@]}" && echo "Règle retirée."
elif iptables -C DOCKER-USER "${REGLE[@]}" 2>/dev/null; then
    echo "Règle déjà en place."
else
    iptables -I DOCKER-USER "${REGLE[@]}"
    echo "Règle posée : $IP_LOCALE:$PORT n'accepte plus que $AUTORISEE."
fi
echo "Chaîne DOCKER-USER :"
iptables -S DOCKER-USER
