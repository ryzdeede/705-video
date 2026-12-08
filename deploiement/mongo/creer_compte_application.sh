# Exécuté par l'image officielle mongo une seule fois, au premier démarrage
# (volume de données vide), après la création du compte root.
#
# Crée le compte avec lequel l'API se connecte. Principe du moindre privilège :
# lecture et écriture sur la base de la vidéothèque (et sur sa base de tests),
# rien d'autre ; il ne peut ni créer de comptes, ni toucher aux autres bases.
#
# Ce fichier est lu par le script d'entrée de l'image (« source ») : la variable
# « mongo » y désigne déjà le shell MongoDB connecté en root.

"${mongo[@]}" "$MONGO_INITDB_DATABASE" <<FIN
db.createUser({
  user: "$MONGO_UTILISATEUR",
  pwd: "$MONGO_MOT_DE_PASSE",
  roles: [
    { role: "readWrite", db: "$MONGO_INITDB_DATABASE" },
    { role: "readWrite", db: "${MONGO_INITDB_DATABASE}_tests" }
  ]
})
FIN
echo "compte de l'application créé : $MONGO_UTILISATEUR (readWrite sur $MONGO_INITDB_DATABASE)"
