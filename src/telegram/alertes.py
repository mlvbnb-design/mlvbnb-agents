"""Envoi d'alertes à Rom, utilisable par tous les agents.

Heures calmes (22h-8h, Europe/Paris) : notification sans son, sauf URGENT.
Ne jamais y mettre de secret, de code d'accès, de téléphone ni d'e-mail.
"""
from __future__ import annotations

from datetime import datetime

from common.config import env
from common.logs import evenement
from common.timeutil import maintenant
from data.telegram_api import Telegram, TelegramErreur

HEURE_CALME_DEBUT, HEURE_CALME_FIN = 22, 8


def heures_calmes(moment: datetime | None = None) -> bool:
    h = (moment or maintenant()).hour
    return h >= HEURE_CALME_DEBUT or h < HEURE_CALME_FIN


def alerter(texte: str, urgent: bool = False, client: Telegram | None = None,
            moment: datetime | None = None) -> bool:
    """Renvoie True si l'alerte est partie. N'échoue jamais (un agent ne doit pas planter pour ça)."""
    chat = env("TELEGRAM_ALLOWED_CHAT_ID")
    try:
        tg = client or Telegram(env("TELEGRAM_BOT_TOKEN"))
        if not chat:
            raise TelegramErreur("TELEGRAM_ALLOWED_CHAT_ID absent")
        prefixe = "🚨 URGENT\n" if urgent else ""
        tg.envoyer(int(chat), prefixe + texte, silencieux=heures_calmes(moment) and not urgent)
        return True
    except TelegramErreur as e:
        evenement("alertes", "echec_alerte", erreur=str(e), urgent=urgent)
        return False
