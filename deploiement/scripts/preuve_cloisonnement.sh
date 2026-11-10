#!/usr/bin/env bash
# Prouve le cloisonnement réseau de la pile mono-VM.
#
#   1. le site, lui, joint l'API ;
#   2. l'API n'a aucun port publié sur l'hôte ;
#   3. un conteneur placé sur le réseau « frontal » (là où arrivent les clients)
#      ne peut pas joindre l'API.
#
# À lancer quand la pile tourne (make demarrer).
set -u
cd "$(dirname "$0")/.."

echecs=0
resultat() { if [ "$1" -eq 0 ]; then echo "  ok      $2"; else echo "  ÉCHEC   $2"; echecs=$((echecs + 1)); fi; }

APPEL='import sys, urllib.request as u; u.urlopen(sys.argv[1], timeout=4)'

docker compose exec -T web python -c "$APPEL" http://api:5000/api/v1/sante >/dev/null 2>&1
resultat $? "depuis le conteneur du site : l'API répond"

publies=$(docker inspect -f '{{json .NetworkSettings.Ports}}' "$(docker compose ps -q api)")
! grep -q HostPort <<<"$publies"
resultat $? "l'API n'a aucun port publié sur l'hôte"

# Un conteneur jetable, branché uniquement sur le réseau frontal.
docker run --rm --network videotheque_frontal videotheque-flask:1.0 \
    python -c "$APPEL" http://api:5000/api/v1/sante >/dev/null 2>&1
[ $? -ne 0 ]
resultat $? "depuis le réseau frontal : l'API est injoignable"

ip_api=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$(docker compose ps -q api)")
docker run --rm --network videotheque_frontal videotheque-flask:1.0 \
    python -c "$APPEL" "http://$ip_api:5000/api/v1/sante" >/dev/null 2>&1
[ $? -ne 0 ]
resultat $? "même en visant son adresse IP ($ip_api)"

[ "$echecs" -eq 0 ] && echo "Cloisonnement vérifié." || { echo "$echecs vérification(s) en échec."; exit 1; }
