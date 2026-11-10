"""Point d'entrée du tiers d'accès aux données.

Dans le conteneur, gunicorn charge l'objet « app » de ce fichier (app:app).
"""

from videotheque_api import creer_app

app = creer_app()

if __name__ == "__main__":
    # Lancement direct pour un essai rapide, sans mode debug : le débogueur de
    # Flask donnerait une console Python à quiconque atteint le port.
    app.run(host="127.0.0.1", port=5000)
