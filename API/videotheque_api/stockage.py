"""Couche de stockage : un fichier JSON traité comme une donnée rémanente partagée.

Pourquoi ce module existe (cours, chap. IV « données rémanentes ») :
l'API tourne dans plusieurs processus (les workers gunicorn). Deux requêtes
peuvent donc vouloir modifier le même fichier au même moment. Sans précaution :

  * mise à jour perdue : A lit, B lit, A écrit, B écrit -> le travail de A disparaît ;
  * fichier corrompu : un lecteur tombe sur un fichier à moitié écrit, ou le
    serveur s'arrête au milieu d'une écriture.

Trois mécanismes y répondent :

  1. un verrou de fichier inter-processus (fcntl.flock) : une seule écriture à
     la fois, quel que soit le processus. Un verrou en mémoire (threading.Lock)
     ne suffirait pas : chaque worker a sa propre mémoire ;
  2. une écriture atomique : on écrit dans un fichier temporaire puis on le
     renomme. Le renommage est atomique : le fichier est soit l'ancien, soit le
     nouveau, jamais un mélange ;
  3. une sauvegarde de la version précédente, sur laquelle on se replie si le
     fichier principal est illisible (stratégie de reprise).
"""

import copy
import fcntl
import json
import logging
import os
import tempfile
from contextlib import contextmanager

journal_technique = logging.getLogger(__name__)


class StockageJSON:
    """Accès sûr à un fichier JSON : lectures simples, écritures en transaction."""

    def __init__(self, chemin, defaut):
        self.chemin = str(chemin)
        # Le verrou porte sur un fichier à part : le fichier de données est
        # remplacé à chaque écriture, on ne peut donc pas le verrouiller lui-même.
        self.chemin_verrou = self.chemin + ".verrou"
        self.chemin_sauvegarde = self.chemin + ".sauvegarde"
        self._defaut = defaut
        os.makedirs(os.path.dirname(self.chemin) or ".", exist_ok=True)

    def lire(self):
        """Renvoie le contenu du fichier.

        Aucun verrou n'est nécessaire en lecture : grâce à l'écriture atomique,
        un lecteur voit toujours un fichier complet (l'ancien ou le nouveau).
        """
        return self._charger()

    @contextmanager
    def transaction(self):
        """Lit, laisse modifier, puis enregistre, le tout sous verrou exclusif.

        Utilisation :
            with stockage.transaction() as donnees:
                donnees["films"].append(film)

        Si le bloc lève une exception, rien n'est écrit : le fichier garde son
        état précédent (pas de modification à moitié faite).
        """
        with open(self.chemin_verrou, "a") as verrou:
            fcntl.flock(verrou, fcntl.LOCK_EX)  # attend que les autres aient fini
            try:
                donnees = self._charger()
                avant = copy.deepcopy(donnees)
                yield donnees
                if donnees != avant:
                    self._enregistrer(donnees)
            finally:
                fcntl.flock(verrou, fcntl.LOCK_UN)

    # ------------------------------------------------------------------ interne

    def _charger(self):
        try:
            return self._lire_fichier(self.chemin)
        except FileNotFoundError:
            return copy.deepcopy(self._defaut)
        except json.JSONDecodeError:
            journal_technique.error(
                "%s est illisible : reprise sur la sauvegarde", self.chemin
            )
            return self._lire_fichier(self.chemin_sauvegarde)

    @staticmethod
    def _lire_fichier(chemin):
        with open(chemin, encoding="utf-8") as fichier:
            return json.load(fichier)

    def _enregistrer(self, donnees):
        if os.path.exists(self.chemin):
            with open(self.chemin, encoding="utf-8") as fichier:
                self._remplacer(self.chemin_sauvegarde, fichier.read())
        # ensure_ascii=False : les accents sont écrits tels quels, en UTF-8.
        self._remplacer(self.chemin, json.dumps(donnees, ensure_ascii=False, indent=2))

    @staticmethod
    def _remplacer(chemin, texte):
        """Écriture atomique : fichier temporaire, puis renommage."""
        repertoire = os.path.dirname(chemin) or "."
        # Le temporaire est créé dans le même répertoire : un renommage n'est
        # atomique qu'à l'intérieur d'un même système de fichiers.
        descripteur, temporaire = tempfile.mkstemp(dir=repertoire, prefix=".tmp-")
        try:
            with os.fdopen(descripteur, "w", encoding="utf-8") as fichier:
                fichier.write(texte)
                fichier.flush()
                os.fsync(fichier.fileno())  # réellement sur le disque avant la bascule
            os.replace(temporaire, chemin)
        except BaseException:
            if os.path.exists(temporaire):
                os.unlink(temporaire)
            raise
