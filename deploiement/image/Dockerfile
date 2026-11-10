# Image unique des deux tiers.
#
# Le sujet demande « une image contenant Python 3, Flask et l'arborescence
# nécessaire à une application Flask, l'application étant dans un volume partagé
# avec l'hôte ». Le code n'est donc pas copié dans l'image : il est monté dans
# /app au lancement. La même image sert à l'API et au site ; seul le répertoire
# monté change.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

COPY requirements.txt /tmp/requirements.txt
RUN pip install -r /tmp/requirements.txt && rm /tmp/requirements.txt

# Arborescence d'une application Flask, et un compte sans privilèges : le
# serveur ne tourne jamais en root dans le conteneur.
RUN useradd --uid 1000 --create-home appli \
 && mkdir -p /app/templates /app/static /donnees \
 && chown -R appli:appli /app /donnees

COPY --chmod=755 demarrer.sh /usr/local/bin/demarrer.sh

WORKDIR /app
USER appli
EXPOSE 5000
CMD ["demarrer.sh"]
