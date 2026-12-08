#!/bin/sh
# Teste toutes les fonctions de l'API REST avec curl, comme le demande le sujet
# (« Testez l'ensemble des fonctions écrites […] depuis une commande curl »).
#
#   make tester-api                        (pile lancée sur cette machine)
#   ADMIN_MOT_DE_PASSE=… scripts/tester_api.sh http://10.0.0.13:5000/api/v1
#
# Avec make, le script tourne dans un conteneur curl jetable branché sur le
# réseau interne : l'API n'étant publiée nulle part, c'est le seul moyen de la
# joindre depuis l'hôte. Écrit en sh (pas bash) pour tourner dans ce conteneur.
#
# Chaque ligne affiche : ok/ÉCHEC, le code HTTP reçu, la requête, ce qu'elle vérifie.
# Le script crée un film, un exemplaire, un prêt et un compte de test, puis les
# supprime : il laisse le catalogue tel qu'il l'a trouvé.

URL="${1:-http://api:5000/api/v1}"
ADMIN="${ADMIN_IDENTIFIANT:-admin}"
MDP="${ADMIN_MOT_DE_PASSE:?ADMIN_MOT_DE_PASSE doit être définie}"
CORPS=/tmp/corps.json
ENTETES=/tmp/entetes.txt
echecs=0
total=0

# appel ATTENDU MÉTHODE CHEMIN DESCRIPTION [options curl…]
appel() {
    attendu="$1"; methode="$2"; chemin="$3"; description="$4"; shift 4
    recu=$(curl --silent --max-time 10 -o "$CORPS" -D "$ENTETES" -w '%{http_code}' \
                -X "$methode" "$@" "$URL$chemin")
    total=$((total + 1))
    if [ "$recu" = "$attendu" ]; then etat="ok    "; else etat="ÉCHEC "; echecs=$((echecs + 1)); fi
    printf '  %s %s  %-7s %-44s %s\n' "$etat" "$recu" "$methode" "$chemin" "$description"
}

# Lecture d'un champ texte du dernier corps JSON reçu (premier trouvé).
champ() { sed -n "s/.*\"$1\": *\"\([^\"]*\)\".*/\1/p" "$CORPS" | head -n 1; }
# Version lue dans l'en-tête ETag de la dernière réponse.
version() { sed -n 's/^[Ee][Tt][Aa][Gg]: *"\([0-9]*\)".*/\1/p' "$ENTETES"; }

JSON="Content-Type: application/json"
CLE="test-curl-$(date +%s)"

echo "Test des fonctions de l'API sur $URL"
echo
echo "État et connexion"
appel 200 GET    /sante "l'API répond"
appel 401 POST   /jetons "mauvais mot de passe refusé" -H "$JSON" \
      -d "{\"identifiant\":\"$ADMIN\",\"mot_de_passe\":\"faux\"}"
appel 201 POST   /jetons "connexion : un jeton est délivré" -H "$JSON" \
      -d "{\"identifiant\":\"$ADMIN\",\"mot_de_passe\":\"$MDP\"}"
JETON=$(champ jeton)
AUTH="Authorization: Bearer $JETON"

echo
echo "Films"
appel 200 GET    "/films" "catalogue, lisible sans être connecté"
appel 200 GET    "/films?q=amelie&tri=-annee" "recherche sans accents, tri"
appel 400 GET    "/films?tri=nimporte" "tri inconnu refusé"
appel 401 POST   /films "création sans jeton refusée" -H "$JSON" -d '{"titre":"X","annee":2000}'
appel 415 POST   /films "corps qui n'est pas du JSON refusé" -H "$AUTH" -d 'titre=X'
appel 400 POST   /films "données invalides : erreurs par champ" -H "$AUTH" -H "$JSON" \
      -d '{"titre":"","annee":"deux mille"}'
FILM_JSON='{"titre":"Film de test curl","annee":2001,"realisateur":{"prenom":"Ada","nom":"Test"},"genres":["essai"],"duree_min":90}'
appel 201 POST   /films "création" -H "$AUTH" -H "$JSON" -H "Idempotency-Key: $CLE" -d "$FILM_JSON"
ID=$(champ id)
appel 201 POST   /films "même clé d'idempotence : pas de doublon" -H "$AUTH" -H "$JSON" \
      -H "Idempotency-Key: $CLE" -d "$FILM_JSON"
[ "$(champ id)" = "$ID" ] || { echo "  ÉCHEC  le rejeu a créé un second film"; echecs=$((echecs + 1)); }
appel 409 POST   /films "même titre et même année : doublon refusé" -H "$AUTH" -H "$JSON" -d "$FILM_JSON"
appel 200 GET    "/films/$ID" "lecture d'un film (version dans ETag)"
V=$(version)
MODIF='{"titre":"Film de test curl","annee":2002,"genres":["essai"]}'
appel 428 PUT    "/films/$ID" "modification sans version refusée" -H "$AUTH" -H "$JSON" -d "$MODIF"
appel 200 PUT    "/films/$ID" "modification avec la bonne version" -H "$AUTH" -H "$JSON" \
      -H "If-Match: \"$V\"" -d "$MODIF"
appel 412 PUT    "/films/$ID" "ancienne version : conflit, rien n'est écrasé" -H "$AUTH" -H "$JSON" \
      -H "If-Match: \"$V\"" -d "$MODIF"
appel 404 GET    "/films/fnexistepas" "film inconnu"

echo
echo "Exemplaires et prêts"
appel 201 POST   "/films/$ID/exemplaires" "ajout d'un DVD" -H "$AUTH" -H "$JSON" \
      -d '{"support":"dvd","emplacement":"Étagère test"}'
EX=$(champ id)
appel 200 GET    "/films/$ID/exemplaires" "liste des exemplaires"
appel 200 PUT    "/films/$ID/exemplaires/$EX" "modification de l'exemplaire" -H "$AUTH" -H "$JSON" \
      -d '{"support":"dvd","emplacement":"Étagère test 2","etat":"bon"}'
appel 201 PUT    "/films/$ID/exemplaires/$EX/pret" "prêt" -H "$AUTH" -H "$JSON" \
      -d '{"emprunteur":"Bruno Test"}'
appel 409 DELETE "/films/$ID/exemplaires/$EX" "exemplaire prêté : suppression refusée" -H "$AUTH"
appel 200 GET    "/films/$ID/exemplaires/$EX/pret" "lecture du prêt" -H "$AUTH"
appel 200 GET    /prets "prêts en cours" -H "$AUTH"
appel 204 DELETE "/films/$ID/exemplaires/$EX/pret" "retour" -H "$AUTH"
appel 404 DELETE "/films/$ID/exemplaires/$EX/pret" "second retour : plus rien à rendre" -H "$AUTH"

echo
echo "Statistiques, comptes, journal"
appel 200 GET    /statistiques "la vidéothèque en chiffres"
appel 201 POST   /utilisateurs "création d'un compte" -H "$AUTH" -H "$JSON" \
      -d '{"identifiant":"testcurl","mot_de_passe":"mot-de-passe-test-1","role":"gestionnaire"}'
appel 200 GET    /utilisateurs "liste des comptes" -H "$AUTH"
appel 200 PUT    /utilisateurs/testcurl "changement de rôle" -H "$AUTH" -H "$JSON" -d '{"role":"admin"}'
appel 204 DELETE /utilisateurs/testcurl "suppression du compte" -H "$AUTH"
appel 200 GET    "/journal?limite=5" "journal des opérations" -H "$AUTH"

echo
echo "Nettoyage"
appel 204 DELETE "/films/$ID/exemplaires/$EX" "suppression de l'exemplaire" -H "$AUTH"
appel 200 GET    "/films/$ID" "version actuelle du film"
appel 204 DELETE "/films/$ID" "suppression du film" -H "$AUTH" -H "If-Match: \"$(version)\""
appel 404 GET    "/films/$ID" "le film n'existe plus"

echo
if [ "$echecs" -eq 0 ]; then
    echo "$total requêtes, toutes conformes."
else
    echo "$echecs requête(s) sur $total en échec."
    exit 1
fi
