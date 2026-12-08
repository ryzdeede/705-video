# Commandes du projet. « make » sans argument affiche cette aide.
#
# Tout passe par docker compose, depuis le répertoire deploiement/.

COMPOSE := cd deploiement && docker compose
# Port de publication du site, lu dans deploiement/.env (8080 par défaut).
PORT_WEB = $(or $(lastword $(subst :, ,$(shell sed -n 's/^PUBLICATION_WEB=//p' deploiement/.env 2>/dev/null))),8080)
HTTPS   := COMPOSE_PROFILES=https PUBLICATION_WEB=127.0.0.1:8080 COOKIE_SECURISE=1 DERRIERE_PROXY=1

.DEFAULT_GOAL := aide
.PHONY: aide preparer image tests couverture demarrer demarrer-https demo fumee cloisonnement \
        tester-api persistance charge concurrence base sauvegarde \
        etat journaux arreter deployer-segmente pare-feu fumee-segmente arreter-segmente

aide: ## Affiche cette aide
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F ':.*## ' '{printf "  make %-18s %s\n", $$1, $$2}'

# ----------------------------------------------------------- sur une machine

preparer: ## Crée deploiement/.env (secrets tirés au hasard) s'il n'existe pas
	@deploiement/scripts/preparer_env.sh

image: preparer ## Construit l'image Docker commune aux deux tiers
	$(COMPOSE) build

# Les tests de l'API parlent au vrai MongoDB (base « videotheque_tests », vidée
# à chaque test), avec le compte de l'application : MONGO_URL_TESTS reprend MONGO_URL.
TESTS_API := sh -c 'MONGO_URL_TESTS="$$MONGO_URL" exec python -m pytest "$$@"' pytest

tests: image ## Lance les tests unitaires des deux tiers dans des conteneurs
	$(COMPOSE) run --rm -T api $(TESTS_API)
	$(COMPOSE) run --rm --no-deps -T web python -m pytest

couverture: image ## Tests unitaires avec la part du code qu'ils exécutent
	$(COMPOSE) run --rm -T -e COVERAGE_FILE=/tmp/.coverage api $(TESTS_API) --cov=videotheque_api --cov-report=term-missing
	$(COMPOSE) run --rm --no-deps -T -e COVERAGE_FILE=/tmp/.coverage web python -m pytest --cov=videotheque_web --cov-report=term-missing

demarrer: tests ## Déploie sur cette machine : image, tests, conteneurs, vérifications
	$(COMPOSE) up -d --wait
	@deploiement/scripts/fumee.sh http://127.0.0.1:$(PORT_WEB)
	@deploiement/scripts/preuve_cloisonnement.sh
	@echo "Site : http://<adresse de cette machine>:$(PORT_WEB)"

demarrer-https: tests ## Idem, avec le frontal HTTPS (ports 80 et 443)
	@deploiement/scripts/generer_certificat.sh $(NOM)
	cd deploiement && $(HTTPS) docker compose up -d --wait
	@CURL_OPTIONS=-k deploiement/scripts/fumee.sh https://127.0.0.1
	@echo "Site : https://<adresse de cette machine>/"

demo: ## Charge le jeu de films de démonstration (en passant par l'API)
	$(COMPOSE) exec -T api python scripts/charger_demo.py --avec-prets

fumee: ## Vérifie que la pile répond
	@deploiement/scripts/fumee.sh http://127.0.0.1:$(PORT_WEB)

cloisonnement: ## Prouve que l'API n'est joignable que par le site
	@deploiement/scripts/preuve_cloisonnement.sh

tester-api: ## Teste chaque fonction de l'API avec curl (conteneur jetable sur le réseau interne)
	cd deploiement && docker run --rm -i --network videotheque_interne --env-file .env \
	    --entrypoint sh curlimages/curl:8.11.1 -s < scripts/tester_api.sh

persistance: ## Prouve que les données survivent à la suppression des conteneurs
	@deploiement/scripts/preuve_persistance.sh

concurrence: ## Montre les mises à jour perdues sans contrôle de version, et aucune avec
	$(COMPOSE) exec -T api python scripts/demo_concurrence.py

base: ## Ouvre le shell MongoDB sur la base de la vidéothèque (compte de l'application)
	$(COMPOSE) exec mongo sh -c 'mongosh --quiet -u "$$MONGO_UTILISATEUR" -p "$$MONGO_MOT_DE_PASSE" --authenticationDatabase videotheque videotheque'

sauvegarde: ## Copie la base dans deploiement/sauvegardes/ (mongodump compressé)
	@mkdir -p deploiement/sauvegardes
	$(COMPOSE) exec -T mongo sh -c 'mongodump --quiet --archive --gzip -u root -p "$$MONGO_INITDB_ROOT_PASSWORD" --authenticationDatabase admin --db videotheque' \
	    > deploiement/sauvegardes/videotheque-$$(date +%Y%m%d-%H%M%S).archive.gz
	@ls -lh deploiement/sauvegardes | tail -1

charge: ## Test de charge : 500 pages, 20 visiteurs simultanés
	docker run --rm --network videotheque_frontal -v "$(CURDIR)/deploiement/scripts:/scripts:ro" \
	    videotheque-flask:1.0 python /scripts/test_charge.py http://web:5000

etat: ## État des conteneurs
	$(COMPOSE) --profile https ps

journaux: ## Suit les journaux des conteneurs
	$(COMPOSE) --profile https logs -f --tail 50

arreter: ## Arrête et supprime les conteneurs (les données restent dans le volume donnees-mongo)
	$(COMPOSE) --profile https down

# ------------------------------------------------------- sur trois machines

deployer-segmente: ## Déploie sur les trois VM de deploiement/inventaire.env
	@deploiement/scripts/deployer_segmente.sh deployer

pare-feu: ## Pose les règles de pare-feu sur les VM (demande sudo sur chacune)
	@deploiement/scripts/deployer_segmente.sh pare-feu

fumee-segmente: ## Vérifie le déploiement segmenté et son cloisonnement
	@deploiement/scripts/deployer_segmente.sh fumee

arreter-segmente: ## Arrête les conteneurs sur les trois VM
	@deploiement/scripts/deployer_segmente.sh arreter
