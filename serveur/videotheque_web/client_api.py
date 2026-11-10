"""Client de l'API REST : l'unique porte du site vers les données.

Le tiers présentation ne lit jamais les fichiers de données : il ne connaît
l'API que par une adresse (API_URL). C'est ce qui permet de déplacer l'API sur
une autre machine sans toucher au code.

Ce module applique la « gestion des fautes côté client » du cours (chap. IV) :

  * délai maximal (timeout) : on n'attend jamais indéfiniment un serveur muet ;
  * ré-essai, mais seulement quand rejouer la requête est sans danger ;
  * abandon propre : après les essais, on lève APIIndisponible et le site
    affiche une page d'explication au lieu d'une erreur brute.
"""

import time
import uuid

import requests
from flask import abort, current_app, g, session


class APIIndisponible(Exception):
    """L'API n'a pas répondu (panne, réseau coupé, surcharge)."""

    def __init__(self, message, incertain=False):
        super().__init__(message)
        # incertain : la requête est peut-être arrivée, on ne sait pas si elle a été exécutée.
        self.incertain = incertain


class ReconnexionNecessaire(Exception):
    """L'API a refusé le jeton (expiré, compte supprimé) : il faut se reconnecter."""


class ReponseAPI:
    """Réponse de l'API, réduite à ce dont les vues ont besoin."""

    def __init__(self, statut, donnees=None, entetes=None):
        self.statut = statut
        self.donnees = donnees
        self.entetes = entetes or {}

    @property
    def ok(self):
        return 200 <= self.statut < 300

    @property
    def version(self):
        """Version de la ressource, lue dans l'en-tête ETag."""
        etag = self.entetes.get("ETag")
        return etag.strip('"') if etag else None

    @property
    def _erreur(self):
        if isinstance(self.donnees, dict):
            return self.donnees.get("erreur") or {}
        return {}

    @property
    def code_erreur(self):
        return self._erreur.get("code")

    @property
    def message_erreur(self):
        return self._erreur.get("message", "Le service de données a refusé l'opération.")

    @property
    def details(self):
        """Erreurs de validation, champ par champ."""
        return self._erreur.get("details") or {}


class ClientAPI:
    # Rejouer ces verbes ne change rien de plus : GET ne modifie rien, PUT et
    # DELETE donnent le même état final une fois ou deux fois.
    VERBES_REJOUABLES = ("GET", "PUT", "DELETE")
    STATUTS_PASSAGERS = (502, 503, 504)

    def __init__(self, url_base, delai=4.0, essais=3, pause=0.2, session_http=None,
                 delai_connexion=1.5):
        self.url_base = url_base.rstrip("/")
        # Deux délais : un court pour établir la connexion (machine éteinte ou
        # pare-feu : inutile d'insister), un plus long pour attendre la réponse.
        self.delai = (delai_connexion, delai)
        self.essais = essais
        self.pause = pause
        # Une session requests réutilise les connexions TCP vers l'API.
        self.session_http = session_http or requests.Session()

    def requete(self, methode, chemin, jeton=None, corps=None, params=None,
                version=None, cle_idempotence=None, id_requete=None):
        entetes = {
            "Accept": "application/json",
            # « Identification des requêtes » : le même identifiant est repris
            # à chaque essai et se retrouve dans le journal de l'API.
            "X-Request-Id": id_requete or uuid.uuid4().hex,
        }
        if jeton:
            entetes["Authorization"] = "Bearer " + jeton
        if version is not None:
            entetes["If-Match"] = f'"{version}"'
        if cle_idempotence:
            entetes["Idempotency-Key"] = cle_idempotence

        # Un POST crée une ressource à chaque appel : on ne le rejoue que si
        # l'API peut reconnaître le doublon grâce à la clé d'idempotence.
        rejouable = methode in self.VERBES_REJOUABLES or bool(cle_idempotence)
        essais = self.essais if rejouable else 1

        for numero in range(1, essais + 1):
            try:
                brute = self.session_http.request(
                    methode, self.url_base + chemin, headers=entetes,
                    json=corps, params=params, timeout=self.delai,
                )
            except requests.RequestException as erreur:
                motif = type(erreur).__name__
            else:
                if brute.status_code not in self.STATUTS_PASSAGERS:
                    return self._lire(brute)
                motif = f"statut {brute.status_code}"

            current_app.logger.warning(
                "API injoignable (%s %s, essai %d/%d) : %s",
                methode, chemin, numero, essais, motif,
            )
            if numero < essais:
                time.sleep(self.pause * numero)  # on laisse un peu d'air au serveur

        raise APIIndisponible(
            f"{methode} {chemin} : pas de réponse après {essais} essai(s)",
            incertain=methode != "GET",
        )

    @staticmethod
    def _lire(brute):
        donnees = None
        if brute.content and "json" in brute.headers.get("Content-Type", ""):
            donnees = brute.json()
        return ReponseAPI(brute.status_code, donnees, dict(brute.headers))


def appeler_api(methode, chemin, introuvable_admis=False, **options):
    """Appelle l'API au nom de l'utilisateur connecté.

    Les refus généraux sont traités ici une fois pour toutes ; les vues ne
    reçoivent que les réponses qu'elles savent gérer (succès, erreur de saisie,
    conflit). Avec introuvable_admis, un 404 est rendu à la vue au lieu de
    devenir la page « introuvable ».
    """
    client = current_app.extensions["client_api"]
    reponse = client.requete(
        methode, chemin, jeton=session.get("jeton"), id_requete=g.get("id_requete"), **options
    )
    if reponse.statut == 401:
        raise ReconnexionNecessaire()
    if reponse.statut == 403:
        abort(403)
    if reponse.statut == 404 and not introuvable_admis:
        abort(404)
    if reponse.statut >= 500:
        raise APIIndisponible(f"{methode} {chemin} : erreur {reponse.statut} du service de données")
    return reponse
