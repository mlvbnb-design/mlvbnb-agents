#!/usr/bin/env bash
# Mise à jour des agents MLVBNB sur le serveur, depuis GitHub.
# Usage (depuis le PC) : ssh fn-vps "sudo bash /opt/mlvbnb-agents/deploy/deploy.sh"
#
# 1. récupère la dernière version (git pull, avance rapide uniquement) ;
# 2. installe les dépendances si requirements.txt a changé ;
# 3. lance les tests : en cas d'échec, revient à la version précédente et s'arrête ;
# 4. copie les unités systemd MLVBNB modifiées, puis redémarre concierge et bot.
# Ne touche à rien d'autre sur le serveur (Football & Nutrition, Caddy...).
set -euo pipefail

RACINE=/opt/mlvbnb-agents
UTIL=mlvbnb
cd "$RACINE"

en_mlvbnb() { sudo -u "$UTIL" -H "$@"; }

if [ "$(id -u)" -ne 0 ]; then
  echo "À lancer avec sudo." >&2
  exit 1
fi

avant=$(en_mlvbnb git rev-parse HEAD)
en_mlvbnb git pull --ff-only --quiet
apres=$(en_mlvbnb git rev-parse HEAD)

if [ "$avant" = "$apres" ]; then
  echo "Déjà à jour ($(en_mlvbnb git log -1 --format='%h %s'))."
  exit 0
fi

echo "Mise à jour : ${avant:0:7} -> ${apres:0:7}"
en_mlvbnb git log --format='  - %h %s' "$avant..$apres"

if ! en_mlvbnb git diff --quiet "$avant" "$apres" -- requirements.txt; then
  echo "Installation des dépendances..."
  en_mlvbnb .venv/bin/pip install --quiet -r requirements.txt
fi

echo "Tests..."
if ! en_mlvbnb .venv/bin/python -m pytest -q -p no:cacheprovider tests >/tmp/mlvbnb-tests.log 2>&1; then
  tail -n 30 /tmp/mlvbnb-tests.log
  echo "ÉCHEC des tests : retour à la version ${avant:0:7}, rien n'est redémarré." >&2
  en_mlvbnb git reset --hard --quiet "$avant"
  exit 1
fi
tail -n 1 /tmp/mlvbnb-tests.log

recharger=0
for f in deploy/*.service deploy/*.timer; do
  cible=/etc/systemd/system/$(basename "$f")
  if ! cmp -s "$f" "$cible"; then
    install -m 644 "$f" "$cible"
    echo "Unité mise à jour : $(basename "$f")"
    recharger=1
  fi
done
if [ "$recharger" -eq 1 ]; then
  systemctl daemon-reload
fi

systemctl restart mlvbnb-concierge mlvbnb-bot
sleep 3
systemctl is-active mlvbnb-concierge mlvbnb-bot
echo "Déploiement terminé."
