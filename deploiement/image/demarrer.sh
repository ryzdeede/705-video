#!/bin/sh
# Lance l'application Flask montée dans /app avec gunicorn.
#
# gunicorn remplace le serveur de développement de Flask (app.run) : plusieurs
# processus répondent en parallèle, et il n'y a pas de mode debug, dont la
# console interactive serait une porte ouverte sur la machine.
#
#   WORKERS       nombre de processus (2 par défaut)
#   RECHARGEMENT  si défini, relance les workers quand le code change (développement)
set -e
exec gunicorn \
    --bind 0.0.0.0:5000 \
    --workers "${WORKERS:-2}" \
    --worker-tmp-dir /dev/shm \
    --no-control-socket \
    --access-logfile - \
    ${RECHARGEMENT:+--reload} \
    "${APP_MODULE:-app:app}"
