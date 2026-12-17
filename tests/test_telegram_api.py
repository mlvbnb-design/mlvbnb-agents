import pytest
import requests

from data.telegram_api import Telegram, TelegramErreur

TOKEN = "123456:SECRET-TOKEN"


class Rep:
    def __init__(self, status=200, data=None):
        self.status_code = status
        self._data = data

    def json(self):
        if self._data is None:
            raise ValueError
        return self._data


class Session:
    def __init__(self, reponses):
        self.reponses = list(reponses)
        self.appels = []

    def post(self, url, json=None, timeout=None):
        self.appels.append({"url": url, "json": json, "timeout": timeout})
        r = self.reponses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def tg(reponses):
    s = Session(reponses)
    attentes = []
    return Telegram(TOKEN, session=s, attendre=attentes.append), s, attentes


def test_mises_a_jour_separe_attente_telegram_et_delai_http():
    t, s, _ = tg([Rep(data={"ok": True, "result": []})])
    assert t.mises_a_jour(offset=7, attente_s=0) == []
    a = s.appels[0]
    assert a["json"]["timeout"] == 0 and a["json"]["offset"] == 7
    assert a["timeout"] == 10
    assert a["url"].endswith("/getUpdates")


def test_envoyer_silencieux_avec_boutons():
    t, s, _ = tg([Rep(data={"ok": True, "result": {"message_id": 1}})])
    t.envoyer(42, "Bonjour", silencieux=True, boutons=[[{"text": "Envoyer", "callback_data": "x"}]])
    j = s.appels[0]["json"]
    assert j["chat_id"] == 42 and j["disable_notification"] is True
    assert j["reply_markup"]["inline_keyboard"][0][0]["text"] == "Envoyer"


def test_nouvelles_tentatives_et_429():
    t, s, attentes = tg([requests.ConnectionError("x"),
                         Rep(429, {"ok": False, "parameters": {"retry_after": 3}}),
                         Rep(data={"ok": True, "result": {"username": "b"}})])
    assert t.moi() == {"username": "b"}
    assert attentes == [2, 3.0]


def test_erreur_sans_token_dans_le_message():
    t, _, _ = tg([Rep(401, {"ok": False, "description": "Unauthorized"})])
    with pytest.raises(TelegramErreur) as e:
        t.moi()
    assert "SECRET" not in str(e.value) and "Unauthorized" in str(e.value)


def test_echec_reseau_repete_sans_token_dans_le_message():
    t, _, _ = tg([requests.ConnectionError(f"https://api.telegram.org/bot{TOKEN}/getMe")] * 3)
    with pytest.raises(TelegramErreur) as e:
        t.moi()
    assert "SECRET" not in str(e.value)


def test_token_absent():
    with pytest.raises(TelegramErreur, match="telegram-init"):
        Telegram("")
