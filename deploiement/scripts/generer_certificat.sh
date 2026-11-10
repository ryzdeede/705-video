#!/usr/bin/env bash
# Génère un certificat auto-signé pour le frontal HTTPS.
#
#   scripts/generer_certificat.sh [nom ou adresse IP du serveur]...
#
# Auto-signé : le navigateur affichera un avertissement, car aucune autorité
# reconnue ne se porte garante. Le chiffrement, lui, est bien réel. Pour un vrai
# service, on mettrait ici un certificat délivré par une autorité (Let's Encrypt).
set -euo pipefail

cd "$(dirname "$0")/../proxy"
mkdir -p certs

if [ -f certs/videotheque.crt ] && [ -f certs/videotheque.key ]; then
    echo "Certificat déjà présent dans proxy/certs : rien n'est modifié."
    exit 0
fi

# Noms pour lesquels le certificat est valable.
NOMS="DNS:localhost,IP:127.0.0.1"
for nom in "$@"; do
    if [[ "$nom" =~ ^[0-9.]+$ ]]; then NOMS="$NOMS,IP:$nom"; else NOMS="$NOMS,DNS:$nom"; fi
done

umask 077   # la clé privée n'est lisible que par son propriétaire
openssl req -x509 -newkey rsa:2048 -nodes -days 365 \
    -keyout certs/videotheque.key -out certs/videotheque.crt \
    -subj "/CN=videotheque" -addext "subjectAltName=$NOMS" 2>/dev/null
chmod 644 certs/videotheque.crt
../scripts/compte_conteneurs.sh >/dev/null   # la clé appartient au compte des conteneurs

echo "Certificat créé pour : $NOMS"
