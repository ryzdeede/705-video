"""Test de charge du site : beaucoup de visiteurs en même temps.

    make charge                                     (pile lancée sur cette machine)
    python scripts/test_charge.py http://10.0.0.11 --requetes 1000 --clients 50

Simule des visiteurs qui parcourent les pages publiques (accueil, catalogue,
recherche, fiche d'un film, statistiques). Chaque page affichée demande au
moins un appel du site à l'API : c'est toute la chaîne qui est mesurée.

Affiche le débit, les temps de réponse (médiane, 95e centile, maximum) et le
nombre d'erreurs. Code de retour 1 s'il y a des erreurs.
"""

import argparse
import re
import statistics
import time
from concurrent.futures import ThreadPoolExecutor

import requests


def main():
    parametres = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parametres.add_argument("url", nargs="?", default="http://127.0.0.1:8080")
    parametres.add_argument("--requetes", type=int, default=500)
    parametres.add_argument("--clients", type=int, default=20)
    options = parametres.parse_args()
    url = options.url.rstrip("/")

    # Une fiche de film réelle, prise dans le catalogue.
    catalogue = requests.get(url + "/films", timeout=10).text
    fiches = re.findall(r'href="(/films/f[0-9a-f]+)"', catalogue)
    pages = ["/", "/films", "/films?q=le", "/statistiques"] + fiches[:3]

    def visiter(numero):
        page = pages[numero % len(pages)]
        debut = time.perf_counter()
        try:
            statut = requests.get(url + page, timeout=15).status_code
        except requests.RequestException:
            statut = None
        return page, statut, time.perf_counter() - debut

    print(f"{options.requetes} requêtes, {options.clients} clients simultanés, sur {url}")
    debut = time.perf_counter()
    with ThreadPoolExecutor(options.clients) as clients:
        resultats = list(clients.map(visiter, range(options.requetes)))
    duree = time.perf_counter() - debut

    temps = sorted(t * 1000 for _, _, t in resultats)
    erreurs = [(page, statut) for page, statut, _ in resultats if statut != 200]
    print(f"  durée totale     {duree:.1f} s")
    print(f"  débit            {len(resultats) / duree:.0f} pages/s")
    print(f"  temps médian     {statistics.median(temps):.0f} ms")
    print(f"  95e centile      {temps[int(len(temps) * 0.95) - 1]:.0f} ms")
    print(f"  maximum          {temps[-1]:.0f} ms")
    print(f"  erreurs          {len(erreurs)}" + (f"  ex. {erreurs[:3]}" if erreurs else ""))
    raise SystemExit(1 if erreurs else 0)


if __name__ == "__main__":
    main()
