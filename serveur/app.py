"""Point d'entrée du tiers présentation.

Dans le conteneur, gunicorn charge l'objet « app » de ce fichier (app:app).
"""

from videotheque_web import creer_app

app = creer_app()

if __name__ == "__main__":
    # Lancement direct pour un essai rapide, sans mode debug.
    app.run(host="127.0.0.1", port=5000)
