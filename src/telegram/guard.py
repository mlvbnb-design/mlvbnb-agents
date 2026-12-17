"""Filtre d'accès : le bot ne traite que les messages et clics venant du compte de Rom."""
from __future__ import annotations


def expediteur_autorise(update: dict, chat_autorise: int) -> bool:
    if "message" in update:
        m = update["message"] or {}
        return ((m.get("chat") or {}).get("type") == "private"
                and (m.get("chat") or {}).get("id") == chat_autorise
                and (m.get("from") or {}).get("id") == chat_autorise)
    if "callback_query" in update:
        c = update["callback_query"] or {}
        chat = ((c.get("message") or {}).get("chat") or {})
        return (c.get("from") or {}).get("id") == chat_autorise and chat.get("id") == chat_autorise
    return False
