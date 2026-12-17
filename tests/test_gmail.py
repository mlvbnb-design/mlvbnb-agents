import base64
import email
import inspect
from email import policy

import pytest

import data.gmail as module
from data.gmail import Gmail, GmailErreur, construire_message


class Rep:
    def __init__(self, status=200, data=None):
        self.status_code = status
        self._data = data or {}
        self.content = b"x"

    def json(self):
        return self._data


class Session:
    def __init__(self, reponses):
        self.reponses = list(reponses)
        self.appels = []

    def post(self, url, data=None, json=None, headers=None, timeout=None):
        self.appels.append({"url": url, "data": data, "json": json, "headers": headers})
        return self.reponses.pop(0)


def test_aucune_fonction_d_envoi_dans_le_module():
    source = inspect.getsource(module)
    assert "/send" not in source and "messages.send" not in source
    assert [n for n in dir(Gmail) if "envo" in n.lower() or "send" in n.lower()] == []


def test_message_utf8_avec_copie():
    brut = construire_message("isabelle@example.com", "Planning ménage du 7 au 13 décembre",
                              "Bonjour Isabelle,\nRéponds OK.", copie="mlvbnb@gmail.com")
    m = email.message_from_bytes(base64.urlsafe_b64decode(brut), policy=policy.default)
    assert m["To"] == "isabelle@example.com" and m["Cc"] == "mlvbnb@gmail.com"
    assert m["Subject"] == "Planning ménage du 7 au 13 décembre"
    assert "Réponds OK." in m.get_content()


def test_creation_brouillon_avec_renouvellement_du_jeton():
    s = Session([Rep(data={"access_token": "acc", "expires_in": 3600}), Rep(data={"id": "r-1"})])
    g = Gmail("id", "secret", "refresh", session=s)
    assert g.creer_brouillon("a@b.c", "Objet", "Texte") == "r-1"
    assert s.appels[0]["data"]["grant_type"] == "refresh_token"
    assert s.appels[1]["url"].endswith("/users/me/drafts")
    assert s.appels[1]["headers"]["Authorization"] == "Bearer acc"


def test_acces_revoque_message_clair():
    s = Session([Rep(400, {"error": "invalid_grant"})])
    with pytest.raises(GmailErreur, match="invalid_grant.*gmail-init"):
        Gmail("id", "secret", "refresh", session=s).creer_brouillon("a@b.c", "O", "T")


def test_acces_absent():
    with pytest.raises(GmailErreur, match="gmail-init"):
        Gmail("", "", "")
