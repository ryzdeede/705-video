#!/usr/bin/env bash
# Sous quel compte les conteneurs doivent-ils tourner sur cette machine ?
#
# Affiche les lignes UID_HOTE=… et GID_HOTE=… à placer dans le fichier .env.
#
#   * utilisateur ordinaire : son propre compte, pour que le conteneur puisse
#     écrire dans les répertoires montés depuis l'hôte ;
#   * root : le compte 1000. Un conteneur ne tourne jamais en root, même si la
#     machine est administrée en root ; on donne alors à ce compte les seuls
#     répertoires où un conteneur doit écrire ou lire un secret.
set -euo pipefail
cd "$(dirname "$0")/.."

uid=$(id -u)
gid=$(id -g)
if [ "$uid" -eq 0 ]; then
    uid=1000
    gid=1000
    for repertoire in ../API/donnees proxy/certs; do
        if [ -d "$repertoire" ]; then chown -R "$uid:$gid" "$repertoire"; fi
    done
fi
echo "UID_HOTE=$uid"
echo "GID_HOTE=$gid"
