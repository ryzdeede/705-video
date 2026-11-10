#!/usr/bin/env bash
# Test de fumée : la pile déployée répond-elle, et est-elle bien cloisonnée ?
#
#   scripts/fumee.sh [URL du site] [adresse:port qui doit être injoignable]...
#
#   scripts/fumee.sh http://127.0.0.1:8080
#   CURL_OPTIONS=-k scripts/fumee.sh https://10.0.0.11 10.0.0.13:5000 10.0.0.12:5000
#
# Lancé après chaque déploiement. Code de retour 0 si tout est bon, 1 sinon.
set -u

URL="${1:-http://127.0.0.1:8080}"
shift || true
# CURL_OPTIONS=-k : accepter le certificat auto-signé du frontal.
CURL=(curl --silent --max-time 10 ${CURL_OPTIONS:-})

echecs=0
verifier() {
    local nom="$1"; shift
    if "$@" >/dev/null 2>&1; then
        echo "  ok      $nom"
    else
        echo "  ÉCHEC   $nom"
        echecs=$((echecs + 1))
    fi
}
statut() { "${CURL[@]}" -o /dev/null -w '%{http_code}' "$URL$1"; }
statut_est() { [ "$(statut "$1")" = "$2" ]; }
entete_present() { "${CURL[@]}" -o /dev/null -D - "$URL$1" | grep -qi "^$2"; }
injoignable() { ! curl --silent --max-time 4 -o /dev/null "http://$1/"; }

echo "Test de fumée sur $URL"
sante=$("${CURL[@]}" "$URL/sante" || true)
verifier "le site répond"                          grep -q '"etat":"ok"' <<<"$sante"
verifier "le site joint l'API"                     grep -q '"api":"ok"' <<<"$sante"
verifier "page d'accueil"                          statut_est / 200
verifier "catalogue"                               statut_est /films 200
verifier "feuille de style"                        statut_est /static/css/style.css 200
verifier "page de test du sujet (fichier JSON)"    statut_est /tp/videotheque 200
verifier "page inconnue -> 404"                    statut_est /nexiste-pas 404
verifier "page de gestion protégée -> connexion"   statut_est /films/nouveau 302
verifier "politique de sécurité du contenu"        entete_present / "content-security-policy"

for adresse in "$@"; do
    verifier "injoignable depuis ce poste : $adresse" injoignable "$adresse"
done

if [ "$echecs" -eq 0 ]; then
    echo "Tout est bon."
else
    echo "$echecs vérification(s) en échec."
    exit 1
fi
