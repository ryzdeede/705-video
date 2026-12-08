#!/usr/bin/env bash
# Prouve le cloisonnement réseau de la pile mono-VM.
#
#   1. le site, lui, joint l'API ;
#   2. ni l'API ni la base n'ont de port publié sur l'hôte ;
#   3. un conteneur placé sur le réseau « frontal » (là où arrivent les clients)
#      ne peut pas joindre l'API ;
#   4. le site ne peut pas joindre la base : seule l'API y a accès ;
#   5. la base refuse une connexion sans mot de passe, et le compte de l'API
#      ne peut rien faire hors de sa base.
#
# À lancer quand la pile tourne (make demarrer).
set -u
cd "$(dirname "$0")/.."

echecs=0
resultat() { if [ "$1" -eq 0 ]; then echo "  ok      $2"; else echo "  ÉCHEC   $2"; echecs=$((echecs + 1)); fi; }

APPEL='import sys, urllib.request as u; u.urlopen(sys.argv[1], timeout=4)'

docker compose exec -T web python -c "$APPEL" http://api:5000/api/v1/sante >/dev/null 2>&1
resultat $? "depuis le conteneur du site : l'API répond"

for service in api mongo; do
    publies=$(docker inspect -f '{{json .NetworkSettings.Ports}}' "$(docker compose ps -q $service)")
    ! grep -q HostPort <<<"$publies"
    resultat $? "$service : aucun port publié sur l'hôte"
done

# Un conteneur jetable, branché uniquement sur le réseau frontal.
docker run --rm --network videotheque_frontal videotheque-flask:1.0 \
    python -c "$APPEL" http://api:5000/api/v1/sante >/dev/null 2>&1
[ $? -ne 0 ]
resultat $? "depuis le réseau frontal : l'API est injoignable"

# Son adresse sur le réseau « interne » (l'API est aussi sur le réseau « donnees »).
ip_api=$(docker inspect -f '{{(index .NetworkSettings.Networks "videotheque_interne").IPAddress}}' \
    "$(docker compose ps -q api)")
docker run --rm --network videotheque_frontal videotheque-flask:1.0 \
    python -c "$APPEL" "http://$ip_api:5000/api/v1/sante" >/dev/null 2>&1
[ $? -ne 0 ]
resultat $? "même en visant son adresse IP ($ip_api)"

# La base n'est que sur le réseau « donnees », que le site ne rejoint pas.
docker compose exec -T web python -c \
    'import socket; socket.create_connection(("mongo", 27017), timeout=4)' >/dev/null 2>&1
[ $? -ne 0 ]
resultat $? "depuis le conteneur du site : la base est injoignable"

# Depuis l'API (qui, elle, joint la base) : sans mot de passe, la base refuse tout.
docker compose exec -T api python -c '
import pymongo
pymongo.MongoClient("mongodb://mongo:27017", serverSelectionTimeoutMS=3000).videotheque.list_collection_names()
' >/dev/null 2>&1
[ $? -ne 0 ]
resultat $? "connexion à la base sans mot de passe : refusée"

# Moindre privilège : le compte de l'application ne lit pas la base d'administration.
docker compose exec -T api python -c '
import os, pymongo
pymongo.MongoClient(os.environ["MONGO_URL"], serverSelectionTimeoutMS=3000).admin.system.users.find_one()
' >/dev/null 2>&1
[ $? -ne 0 ]
resultat $? "compte de l'API : aucun droit sur la base d'administration"

[ "$echecs" -eq 0 ] && echo "Cloisonnement vérifié." || { echo "$echecs vérification(s) en échec."; exit 1; }
