#!/bin/sh
# Appelé par systemd (OnFailure) quand un service MLVBNB échoue de façon imprévue.
# Envoie l'alerte directement à l'API Telegram, sans passer par le bot (qui peut être en panne).
# Le token est lu dans .env et transmis à curl par un fichier de configuration sur l'entrée
# standard : il n'apparaît ni dans la liste des processus ni dans les journaux.
set -eu
SERVICE="${1:-inconnu}"
ENV_FILE=/opt/mlvbnb-agents/.env
TOKEN=$(grep '^TELEGRAM_BOT_TOKEN=' "$ENV_FILE" | cut -d= -f2-)
CHAT=$(grep '^TELEGRAM_ALLOWED_CHAT_ID=' "$ENV_FILE" | cut -d= -f2-)
[ -n "$TOKEN" ] && [ -n "$CHAT" ] || exit 0
TEXTE="🚨 URGENT
Le service ${SERVICE} a échoué (plantage imprévu ou plantages répétés).
Vérifiez sur le serveur ce qui n a pas été fait.
Sur le serveur : journalctl -u ${SERVICE} -n 50"
printf 'url = "https://api.telegram.org/bot%s/sendMessage"\n' "$TOKEN" \
  | curl -s -o /dev/null --max-time 20 -K - \
      --data-urlencode "chat_id=${CHAT}" --data-urlencode "text=${TEXTE}"
