import json

import pytest
import requests

from common.db import Etat
from data.beds24 import Beds24, Beds24Erreur, normaliser


class Rep:
    def __init__(self, status=200, data=None, headers=None):
        self.status_code = status
        self._data = data
        self.headers = headers or {}

    def json(self):
        if self._data is None:
            raise ValueError
        return self._data


class SessionFactice:
    """Rejoue une liste de réponses et mémorise les appels."""
    def __init__(self, reponses):
        self.reponses = list(reponses)
        self.appels = []

    def request(self, methode, url, params=None, headers=None, timeout=None, json=None):
        self.appels.append({"methode": methode, "url": url, "params": params, "headers": headers,
                            "json": json})
        r = self.reponses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


JETON = Rep(data={"token": "acc-1", "expiresIn": 86400})
BRUTE = {"id": 11, "roomId": 80434, "propertyId": 34690, "status": "confirmed",
         "arrival": "2026-12-05", "departure": "2026-12-09", "numAdult": 2, "numChild": 1,
         "channel": "airbnb", "firstName": "Jean", "lastName": "Dupont",
         "email": "jean@example.com", "phone": "0600000000"}


def client(reponses, horloge=lambda: 1000.0):
    s = SessionFactice(reponses)
    attentes = []
    c = Beds24("refresh-x", Etat(":memory:"), session=s, attendre=attentes.append, horloge=horloge)
    return c, s, attentes


def test_normalisation_sans_donnees_personnelles():
    r = normaliser(BRUTE)
    assert r.logement.nom == "Le Petit Magny" and r.nb_voyageurs == 3 and r.canal == "airbnb"
    champs = json.dumps(r.__dict__, default=str)
    for interdit in ("Jean", "Dupont", "example.com", "0600000000"):
        assert interdit not in champs


def test_logement_inconnu_ignore():
    assert normaliser({**BRUTE, "roomId": 999}) is None


def test_pagination_jeton_et_credits():
    c, s, _ = client([
        JETON,
        Rep(data={"success": True, "data": [BRUTE], "pages": {"nextPageExists": True}},
            headers={"X-FiveMinCreditLimit-Remaining": "97", "X-RequestCost": "1"}),
        Rep(data={"success": True, "data": [{**BRUTE, "id": 12}], "pages": {"nextPageExists": False}},
            headers={"X-FiveMinCreditLimit-Remaining": "96", "X-RequestCost": "1"}),
    ])
    from common.config import LOGEMENTS
    from datetime import date
    res = c.reservations(LOGEMENTS, date(2026, 12, 7), date(2026, 12, 13))
    assert [r.id for r in res] == [11, 12]
    assert s.appels[0]["headers"] == {"refreshToken": "refresh-x"}
    assert s.appels[1]["headers"]["token"] == "acc-1"
    assert s.appels[1]["params"]["roomId"] == [80434, 327433]
    assert s.appels[2]["params"]["page"] == 2
    assert c.credits_restants == 96 and c.credits_consommes == 2


def test_jeton_reutilise_puis_renouvele_a_expiration():
    t = [1000.0]
    ok = Rep(data={"success": True, "data": [], "pages": {}})
    c, s, _ = client([JETON, ok, ok, Rep(data={"token": "acc-2", "expiresIn": 86400}), ok],
                     horloge=lambda: t[0])
    c._appel("GET", "/bookings")
    c._appel("GET", "/bookings")
    t[0] += 86400
    c._appel("GET", "/bookings")
    jetons = [a["headers"].get("token") for a in s.appels if "token" in a["headers"]]
    assert jetons == ["acc-1", "acc-1", "acc-2"]


def test_nouvelles_tentatives_sur_erreur_serveur_et_reseau():
    ok = Rep(data={"success": True, "data": []})
    c, s, attentes = client([JETON, Rep(status=503), requests.ConnectionError(), ok])
    assert c._appel("GET", "/bookings") == {"success": True, "data": []}
    assert len(attentes) == 2


def test_echec_apres_trois_tentatives():
    c, _, _ = client([JETON, Rep(status=500), Rep(status=500), Rep(status=500)])
    with pytest.raises(Beds24Erreur, match="3 tentatives"):
        c._appel("GET", "/bookings")


def test_401_renouvelle_le_jeton_une_fois():
    ok = Rep(data={"success": True})
    c, s, _ = client([JETON, Rep(status=401), Rep(data={"token": "acc-2", "expiresIn": 3600}), ok])
    c._appel("GET", "/bookings")
    assert s.appels[-1]["headers"]["token"] == "acc-2"


def test_quota_bas_fait_attendre():
    c, _, attentes = client([JETON, Rep(data={"success": True}, headers={
        "X-FiveMinCreditLimit-Remaining": "5", "X-FiveMinCreditLimit-ResetsIn": "42"})])
    c._appel("GET", "/bookings")
    assert attentes == [43.0]


def test_success_false_est_une_erreur():
    c, _, _ = client([JETON, Rep(data={"success": False, "error": "x"})])
    with pytest.raises(Beds24Erreur):
        c._appel("GET", "/bookings")


def test_seules_ecritures_beds24_envoi_et_lecture_de_messages():
    """Garde-fou n°3 : aucune écriture autre que l'envoi d'un message et son marquage « lu »."""
    import inspect
    import re
    import data.beds24 as m
    source = inspect.getsource(m)
    assert not any(v in source for v in ('"PUT"', '"PATCH"', '"DELETE"'))
    ecritures = re.findall(r'_appel\("POST", "([^"]+)"', source)
    assert ecritures == ["/bookings/messages", "/bookings/messages"]


def test_envoi_message_et_marquage_lu():
    ok = Rep(201, data=[{"success": True}])
    c, s, _ = client([JETON, ok, ok])
    c.envoyer_message(500, "Bonjour")
    c.marquer_lu([1, 2])
    assert s.appels[1]["methode"] == "POST" and s.appels[1]["json"] == [{"bookingId": 500, "message": "Bonjour"}]
    assert s.appels[2]["json"] == [{"id": 1, "read": True}, {"id": 2, "read": True}]


@pytest.mark.parametrize("reponse", [Rep(503), requests.Timeout()])
def test_envoi_jamais_retente_si_incertain(reponse):
    c, s, _ = client([JETON, reponse, Rep(201, data=[{"success": True}])])
    with pytest.raises(Beds24Erreur, match="incertain"):
        c.envoyer_message(500, "Bonjour")
    assert len([a for a in s.appels if a["methode"] == "POST"]) == 1


def test_envoi_refuse_par_beds24():
    c, _, _ = client([JETON, Rep(201, data=[{"success": False, "errors": ["x"]}])])
    with pytest.raises(Beds24Erreur, match="refusé"):
        c.envoyer_message(500, "Bonjour")


def test_refresh_token_absent():
    with pytest.raises(Beds24Erreur, match="beds24-init"):
        Beds24("", Etat(":memory:"))


def test_en_tetes_de_quota_reellement_renvoyes():
    c, _, attentes = client([JETON, Rep(data={"success": True}, headers={
        "X-Five-Min-Limit-Remaining": "8", "X-Five-Min-Limit-Resets-In": "30", "X-Request-Cost": "1"})])
    c._appel("GET", "/bookings")
    assert c.credits_restants == 8 and c.credits_consommes == 1 and attentes == [31.0]


def test_budget_maison_si_beds24_ne_donne_pas_le_reste():
    t = [1000.0]
    reps = [JETON] + [Rep(data={"success": True}, headers={"X-Request-Cost": "10"}) for _ in range(5)]
    c, _, attentes = client(reps, horloge=lambda: t[0])
    for _ in range(4):
        c._appel("GET", "/bookings")
    assert c.credits_restants == 20 and attentes == []
    c._appel("GET", "/bookings")                      # 50 crédits utilisés sur 60 : on ralentit
    assert c.credits_restants == 10 and len(attentes) == 1 and attentes[0] == 301.0
