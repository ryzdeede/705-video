# Sécurité

La sécurité est répartie sur les tiers : chaque couche a ses propres
protections et ne compte pas sur les autres. Pour chaque menace, on indique la
mesure, où elle est codée, et le test qui la vérifie.

## Vue d'ensemble

| Couche | Rôle dans la sécurité |
|---|---|
| Réseau | L'API n'est joignable que par le site, la base que par l'API ; le site, en déploiement segmenté, que par le frontal |
| Frontal HTTPS | Chiffre les échanges avec le navigateur ; limite les tentatives de connexion |
| Site | Session, protection des formulaires, en-têtes du navigateur, échappement de l'affichage |
| API | Authentification, droits, validation : c'est elle qui décide |
| Base MongoDB | Authentification obligatoire ; l'API a un compte limité à sa base |
| Conteneurs | Compte sans privilèges, système de fichiers en lecture seule |
| Dépôt | Aucun secret, aucune donnée réelle |

Principe : **le site masque, l'API refuse.** Un bouton absent de la page n'est
pas une protection ; la requête correspondante, envoyée à la main, est rejetée
par l'API.

## Réseau

| Menace | Mesure | Où | Vérification |
|---|---|---|---|
| Un client appelle l'API en contournant le site | Sur une machine : l'API est sur un réseau Docker interne, sans port publié | `deploiement/compose.yml` | `make cloisonnement` |
| Un client, ou le site compromis, parle directement à la base | La base n'est que sur le réseau `donnees`, partagé avec l'API seule ; aucun port publié, même en déploiement segmenté | `compose.yml`, `compose.vm-api.yml` | `make cloisonnement` |
| Idem, sur trois machines | Pare-feu sur la VM de l'API : seule l'adresse de la VM du site est acceptée | `deploiement/scripts/pare_feu.sh` | `make fumee-segmente` |
| Un client appelle le site en contournant le frontal HTTPS | Pare-feu sur la VM du site : seule l'adresse du frontal est acceptée | idem | idem |
| Écoute du trafic entre le navigateur et le site | HTTPS sur le frontal, redirection de HTTP vers HTTPS, en-tête HSTS | `deploiement/proxy/site.conf.template` | |

## Authentification et comptes (API)

| Menace | Mesure | Où | Test |
|---|---|---|---|
| Vol de la collection des comptes | Mots de passe jamais stockés : hachage salé (scrypt) ; collection séparée du catalogue | `securite.py` : `hacher()` | `test_les_mots_de_passe_ne_sont_jamais_stockes…` |
| Recherche du mot de passe par essais | Compte bloqué 5 minutes après 5 échecs (`429`) ; limite de débit sur `/connexion` au niveau du frontal | `verifier_identifiants()` ; nginx `limit_req` | `test_blocage_apres_plusieurs_echecs` |
| Découverte des identifiants existants | Même réponse pour « compte inconnu » et « mauvais mot de passe », avec le même temps de calcul | `verifier_identifiants()` | `test_meme_refus_pour_compte_inconnu…` |
| Jeton forgé ou modifié | Jeton signé avec une clé secrète connue de la seule API | `creer_jeton()` | `test_jeton_falsifie_est_refuse`, `test_jeton_signe_avec_une_autre_cle…` |
| Jeton ancien réutilisé | Durée de vie d'une heure | `utilisateur_courant()` | `test_jeton_expire_est_refuse` |
| Compte supprimé qui garde ses accès | Le compte et son rôle sont relus à chaque requête, pas recopiés du jeton | `utilisateur_courant()` | `test_un_compte_supprime_perd_l_acces_immediatement` |
| Mot de passe faible | 10 caractères au minimum | `validation.py` | `test_comptes_invalides_ou_en_double` |
| Plus personne ne peut administrer | Le dernier administrateur ne peut être ni supprimé ni rétrogradé | `comptes.py` | `test_il_reste_toujours_un_administrateur` |

## Base de données

| Menace | Mesure | Où | Vérification |
|---|---|---|---|
| Connexion anonyme à la base | Authentification obligatoire : l'image officielle l'active dès qu'un compte root est défini | `commun.yml` | `make cloisonnement` : « connexion sans mot de passe : refusée » |
| L'API compromise efface tout | L'API se connecte avec le compte `videotheque`, limité à la lecture et l'écriture de sa base ; le compte root ne sert qu'à l'administration | `mongo/creer_compte_application.sh` | `make cloisonnement` : « aucun droit sur la base d'administration » |
| Injection dans une requête MongoDB | La recherche est échappée (`re.escape`) avant de devenir une expression régulière ; les filtres sont construits par l'API à partir de valeurs contrôlées, jamais à partir d'un objet JSON reçu | `lister_films()` | `test_lister_rechercher_filtrer_trier` |
| Mots de passe de la base dans le code | Tirés au hasard dans `deploiement/.env`, ignoré par git, transmis par variables d'environnement | `scripts/preparer_env.sh` | |
| Perte des données | Volume nommé qui survit aux conteneurs ; copie à la demande | `make persistance`, `make sauvegarde` | |

## Droits (API)

| Menace | Mesure | Où | Test |
|---|---|---|---|
| Écriture sans être connecté | Toute route d'écriture exige un jeton (`401`) | `@role_requis` | `test_ecrire_sans_jeton_est_refuse` |
| Un gestionnaire agit comme administrateur | Rôle contrôlé route par route (`403`) | `@role_requis("admin")` | `test_un_gestionnaire_ne_gere_pas_les_comptes` |
| Fuite de données personnelles vers un visiteur | La réponse est réduite selon l'appelant : ni emprunteur, ni emplacement, ni auteur de la modification pour un anonyme | `representer_exemplaire()` | `test_un_visiteur_lit_le_catalogue_sans_donnees_personnelles` |

## Données reçues (API)

| Menace | Mesure | Où | Test |
|---|---|---|---|
| Données mal formées ou hostiles | Validation de chaque champ : type, longueur, valeurs permises ; tout champ inconnu est refusé | `validation.py` | `test_toutes_les_erreurs_de_saisie_sont_signalees_ensemble` |
| Adresse d'image piégée (`javascript:`) | Seules les adresses `http(s)` sont acceptées pour l'affiche | `valider_film()` | idem |
| Requête énorme | Corps limité à 64 Kio (`413`) | `MAX_CONTENT_LENGTH` | `test_corps_trop_gros_refuse` |
| Message d'erreur trop bavard | Les erreurs internes sont journalisées côté serveur ; le client ne reçoit qu'un message générique | `erreurs.py` | `test_une_erreur_interne_ne_divulgue_rien` |
| Injection dans les journaux | L'identifiant de requête fourni par le client n'est repris que s'il a une forme stricte | `__init__.py` | `test_un_identifiant_de_requete_douteux_est_remplace` |

## Navigateur et formulaires (site)

| Menace | Mesure | Où | Test |
|---|---|---|---|
| Injection de script (XSS) par un titre ou un synopsis | Jinja échappe toute valeur affichée ; politique de sécurité du contenu sans aucun script ni style en ligne | gabarits ; `POLITIQUE_CONTENU` | `test_un_titre_malveillant_est_affiche_comme_du_texte`, `test_aucun_script_ni_style_en_ligne…` |
| Formulaire forgé par un autre site (CSRF) | Jeton secret propre à la session dans chaque formulaire, vérifié sur toute requête qui modifie ; cookie `SameSite=Lax` | `verifier_csrf()` | `test_un_formulaire_sans_jeton_csrf_est_refuse` |
| Vol du cookie de session par un script | Cookie `HttpOnly` ; `Secure` derrière HTTPS | `creer_app()` | `test_le_cookie_de_session_est_protege` |
| Cookie de session forgé | Cookie signé avec une clé secrète | Flask | |
| Fixation de session | La session est vidée et recréée à la connexion | `vues/compte.py` | `test_la_session_est_renouvelee_a_la_connexion` |
| Redirection vers un site pirate après connexion | Seuls les chemins internes sont acceptés | `destination_sure()` | `test_pas_de_redirection_vers_un_autre_site` |
| Site affiché dans un cadre piégé | `X-Frame-Options: DENY`, `frame-ancestors 'none'` | `ajouter_entetes_securite()` | `test_en_tetes_de_securite` |
| Identifiant de film détourné pour viser une autre route de l'API | Les identifiants sont contrôlés avant de construire l'adresse appelée | `identifiant_valide()` | `test_un_identifiant_suspect_n_atteint_jamais_l_api` |
| Mot de passe réaffiché dans une page | Jamais renvoyé dans un formulaire | `vues/compte.py`, `vues/admin.py` | `test_connexion_refusee` |
| Page d'un utilisateur connecté gardée par un cache | `Cache-Control: no-store` | `ajouter_entetes_securite()` | `test_les_pages_d_un_utilisateur_connecte…` |

## Conteneurs et hôte

| Menace | Mesure | Où |
|---|---|---|
| Console de débogage exposée | gunicorn, jamais `debug=True` | `deploiement/image/demarrer.sh` |
| Évasion ou dégâts depuis un conteneur compromis | Compte sans privilèges, même si la machine est administrée en root (MongoDB tourne directement sous son compte `mongodb`) ; aucune capacité noyau ; pas d'élévation de privilèges | `commun.yml`, `scripts/compte_conteneurs.sh` |
| Modification du code depuis le conteneur | Code monté en lecture seule ; système de fichiers du conteneur en lecture seule (le seul endroit inscriptible est le volume de la base) | `commun.yml`, `compose.yml` |
| Secret dans le dépôt | Clés, mot de passe administrateur et mots de passe MongoDB tirés au hasard au premier déploiement, dans un `.env` ignoré par git | `scripts/preparer_env.sh` |
| Secret diffusé inutilement | En déploiement segmenté, chaque VM ne reçoit que ses propres secrets | `scripts/deployer_segmente.sh` |
| Données réelles dans le dépôt | Elles sont dans le volume Docker de la base ; les copies (`deploiement/sauvegardes/`) sont ignorées par git | `.gitignore` |

## Traçabilité

Chaque écriture, chaque connexion réussie et chaque connexion refusée est
consignée dans la collection `journal` : date, utilisateur, opération, ressource,
identifiant de requête. Aucun mot de passe n'y figure. L'administrateur le
consulte depuis le site.

→ `API/videotheque_api/journal.py`, `test_le_journal_ne_contient_aucun_mot_de_passe`

## Ce qui n'est pas couvert

Voir « Limites connues » dans [choix_techniques.md](choix_techniques.md) :
échanges en clair sans le frontal HTTPS et entre les VM, certificat auto-signé, jeton non révocable
avant expiration, blocage de compte détournable, base sans réplication.
