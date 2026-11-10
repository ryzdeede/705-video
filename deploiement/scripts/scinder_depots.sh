#!/usr/bin/env bash
# Publie chaque tiers dans son propre dépôt git, puis en fait un sous-module de celui-ci.
#
#   deploiement/scripts/scinder_depots.sh <URL du dépôt de l'API> <URL du dépôt du site>
#
# Le sujet demande deux projets git, « serveur » et « API ». Ils sont développés
# ici côte à côte, dans deux dossiers autonomes. Ce script, à lancer une seule fois :
#
#   1. extrait l'historique de chaque dossier et le pousse dans le dépôt indiqué,
#      qui doit exister et être vide ;
#   2. remplace le dossier par un sous-module git qui pointe sur ce dépôt.
#
# Ce dépôt-ci ne contient alors plus que le déploiement, la documentation et les
# tests de bout en bout ; il référence une version précise de chaque tiers.
# Les chemins ne changent pas : tout le reste fonctionne comme avant.
# Pour le cloner ensuite :  git clone --recurse-submodules <URL de ce dépôt>
set -euo pipefail

if [ $# -ne 2 ]; then
    sed -n '2,5p' "$0" | sed 's/^# \{0,1\}//'
    exit 2
fi
cd "$(git rev-parse --show-toplevel)"

if [ -n "$(git status --porcelain)" ]; then
    echo "Des modifications ne sont pas commitées : commitez-les d'abord."
    exit 1
fi
if [ -f .gitmodules ]; then
    echo "Ce dépôt utilise déjà des sous-modules : la séparation a déjà été faite."
    exit 1
fi

publier() {   # publier <dossier> <URL du dépôt> : pousse l'historique du dossier
    local dossier="$1" url="$2" branche="scission-$1"
    echo "== $dossier -> $url"
    git subtree split --prefix="$dossier" -b "$branche" >/dev/null
    git push "$url" "$branche:main"
    git branch -D "$branche" >/dev/null
}

remplacer() {   # remplacer <dossier> <URL du dépôt> : le dossier devient un sous-module
    local dossier="$1" url="$2" reserve
    # Les données locales de l'API ne sont pas suivies par git : on les met de
    # côté le temps de remplacer le dossier.
    reserve="$(mktemp -d)"
    if [ -d "$dossier/donnees" ]; then cp -a "$dossier/donnees" "$reserve/"; fi
    git rm -r -q "$dossier"
    rm -rf "$dossier"
    git submodule add -b main "$url" "$dossier"
    if [ -d "$reserve/donnees" ]; then cp -a "$reserve/donnees/." "$dossier/donnees/"; fi
    rm -rf "$reserve"
}

trap 'echo "Échec. Pour revenir à l état de départ : git reset --hard HEAD"' ERR

# D'abord les deux envois : s'ils échouent, rien n'a été modifié ici.
publier API "$1"
publier serveur "$2"
remplacer API "$1"
remplacer serveur "$2"

git commit -q -m "Les deux tiers deviennent des sous-modules de leurs propres dépôts"
echo
echo "Fait. Il reste à pousser ce dépôt :  git push"
echo "Si les dépôts des tiers sont privés, l'intégration continue de ce dépôt a besoin"
echo "d'un jeton pour les lire (secret GitHub utilisé par actions/checkout)."
