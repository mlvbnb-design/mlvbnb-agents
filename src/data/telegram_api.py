"""Client minimal de l'API Bot Telegram (long polling, sans port ouvert).

Le token n'apparaît jamais dans les journaux ni dans les messages d'erreur.
"""
from __future__ import annotations

import time
from typing import Any, Callable

import requests

API = "https://api.telegram.org/bot{token}/{methode}"


class TelegramErreur(RuntimeError):
    pass


class Telegram:
    def __init__(self, token: str, session: requests.Session | None = None,
                 attendre: Callable[[float], None] = time.sleep):
        if not token:
            raise TelegramErreur("TELEGRAM_BOT_TOKEN absent du .env (lancer : run.py telegram-init)")
        self._token = token
        self._session = session or requests.Session()
        self._attendre = attendre

    def appel(self, methode: str, delai_http: float = 30, **params: Any) -> Any:
        url = API.format(token=self._token, methode=methode)
        for tentative in range(3):
            try:
                r = self._session.post(url, json=params, timeout=delai_http)
            except requests.RequestException as e:
                derniere = f"réseau ({type(e).__name__})"
                self._attendre(2 ** tentative * 2)
                continue
            try:
                donnees = r.json()
            except ValueError:
                donnees = {}
            if r.status_code == 429:
                self._attendre(float((donnees.get("parameters") or {}).get("retry_after", 5)))
                derniere = "HTTP 429"
                continue
            if r.status_code >= 500:
                derniere = f"HTTP {r.status_code}"
                self._attendre(2 ** tentative * 2)
                continue
            if not donnees.get("ok"):
                raise TelegramErreur(f"{methode} : HTTP {r.status_code} "
                                     f"({donnees.get('description', 'réponse invalide')})")
            return donnees["result"]
        raise TelegramErreur(f"{methode} : échec après 3 tentatives ({derniere})")

    def moi(self) -> dict:
        return self.appel("getMe")

    def mises_a_jour(self, offset: int | None = None, attente_s: int = 25) -> list[dict]:
        params: dict[str, Any] = {"timeout": attente_s,
                                  "allowed_updates": ["message", "callback_query"]}
        if offset is not None:
            params["offset"] = offset
        return self.appel("getUpdates", delai_http=attente_s + 10, **params)

    def envoyer(self, chat_id: int | str, texte: str, silencieux: bool = False,
                boutons: list[list[dict]] | None = None) -> dict:
        params: dict[str, Any] = {"chat_id": chat_id, "text": texte,
                                  "disable_notification": silencieux,
                                  "link_preview_options": {"is_disabled": True}}
        if boutons:
            params["reply_markup"] = {"inline_keyboard": boutons}
        return self.appel("sendMessage", **params)
