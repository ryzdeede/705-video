#!/usr/bin/env bash
# Prouve que les données survivent à l'arrêt complet des conteneurs.
#
# Les conteneurs sont jetables : « docker compose down » les supprime, base
# comprise. Les données, elles, sont dans le volume nommé « donnees-mongo », qui
# survit aux conteneurs. On relève le catalogue, on supprime et recrée les
# conteneurs, puis on compare.
#
# À lancer quand la pile tourne (make demarrer).
set -euo pipefail
cd "$(dirname "$0")/.."

# Empreinte du catalogue : nombre de films et somme de contrôle de leur contenu,
# lue par l'API elle-même (depuis son conteneur, puisqu'elle n'est pas publiée).
EMPREINTE='import hashlib, json, urllib.request as u
films = json.load(u.urlopen("http://127.0.0.1:5000/api/v1/films", timeout=5))["films"]
print(len(films), "films, empreinte", hashlib.sha256(json.dumps(films, sort_keys=True).encode()).hexdigest()[:16])'

avant=$(docker compose exec -T api python -c "$EMPREINTE")
echo "  avant   : $avant"
echo "  arrêt et suppression des conteneurs…"
docker compose down >/dev/null 2>&1
echo "  recréation des conteneurs…"
docker compose up -d --wait >/dev/null 2>&1
apres=$(docker compose exec -T api python -c "$EMPREINTE")
echo "  après   : $apres"

if [ "$avant" = "$apres" ]; then
    echo "Persistance vérifiée : catalogue identique après recréation des conteneurs."
else
    echo "ÉCHEC : le catalogue a changé."
    exit 1
fi
