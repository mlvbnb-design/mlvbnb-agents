from datetime import datetime

import pytest

from common.db import Etat
from common.timeutil import TZ
from telegram.alertes import alerter, heures_calmes
from telegram.bot import AIDE, Bot
from telegram.guard import expediteur_autorise

ROM = 111111
INCONNU = 999999


class TgFactice:
    def __init__(self):
        self.envoyes = []
        self.appels = []

    def envoyer(self, chat_id, texte, silencieux=False, boutons=None):
        self.envoyes.append({"chat": chat_id, "texte": texte, "silencieux": silencieux})
        return {}

    def appel(self, methode, **params):
        self.appels.append((methode, params))
        return True


def msg(texte, de=ROM, chat=None, type_chat="private"):
    return {"update_id": 1, "message": {"text": texte, "from": {"id": de, "first_name": "X"},
                                        "chat": {"id": chat if chat is not None else de, "type": type_chat}}}


def clic(de=ROM, chat=ROM):
    return {"update_id": 2, "callback_query": {"id": "cb1", "from": {"id": de}, "data": "x",
                                               "message": {"chat": {"id": chat}}}}


@pytest.fixture
def bot():
    return Bot(TgFactice(), ROM, Etat(":memory:"), calculer_planning=lambda: "Planning test")


# ---------- refus des inconnus ----------
@pytest.mark.parametrize("update", [
    msg("/statut", de=INCONNU),                              # autre personne
    msg("/pause", de=INCONNU, chat=ROM),                     # usurpation de chat
    msg("/statut", de=ROM, chat=-100123, type_chat="group"),  # Rom, mais dans un groupe
    msg("/statut", de=ROM, chat=-100123, type_chat="supergroup"),
    clic(de=INCONNU, chat=ROM),
    clic(de=ROM, chat=INCONNU),
    {"update_id": 3, "edited_message": {"text": "/pause"}},
])
def test_inconnus_ignores_sans_reponse(bot, update):
    assert not expediteur_autorise(update, ROM)
    assert bot.traiter(update) is None
    assert bot.tg.envoyes == [] and bot.tg.appels == []
    assert bot.etat.lire("concierge.pause") is None


def test_rom_autorise():
    assert expediteur_autorise(msg("/statut"), ROM)
    assert expediteur_autorise(clic(), ROM)


# ---------- commandes ----------
def test_pause_puis_reprise(bot):
    assert "Pause activée" in bot.traiter(msg("/pause"))
    assert bot.etat.lire("concierge.pause") == "1"
    assert "EN PAUSE" in bot.traiter(msg("/statut"))
    bot.traiter(msg("/reprise"))
    assert bot.etat.lire("concierge.pause") == "0"


def test_planning_et_rapport(bot):
    assert "Planning test" in bot.traiter(msg("/planning"))
    assert "premier arrive lundi" in bot.traiter(msg("/rapport"))


def test_planning_en_erreur_ne_plante_pas(bot):
    def boum():
        raise RuntimeError("Beds24 injoignable")
    bot.calculer_planning = boum
    assert "Impossible de calculer" in bot.traiter(msg("/planning"))


def test_commande_avec_nom_du_bot_et_texte_libre(bot):
    assert "Pause activée" in bot.traiter(msg("/pause@mlvbnb_agents_bot"))
    assert bot.traiter(msg("bonjour")) == AIDE


def test_clic_de_rom_acquitte(bot):
    bot.traiter(clic())
    assert bot.tg.appels[0][0] == "answerCallbackQuery"


# ---------- heures calmes et alertes ----------
@pytest.mark.parametrize("heure,calme", [(21, False), (22, True), (3, True), (7, True), (8, False), (14, False)])
def test_heures_calmes(heure, calme):
    assert heures_calmes(datetime(2026, 12, 6, heure, 30, tzinfo=TZ)) is calme


def test_alerte_nuit_silencieuse_sauf_urgent(monkeypatch):
    monkeypatch.setenv("TELEGRAM_ALLOWED_CHAT_ID", str(ROM))
    tg = TgFactice()
    nuit = datetime(2026, 12, 6, 2, 0, tzinfo=TZ)
    assert alerter("Info", client=tg, moment=nuit)
    assert alerter("Fuite d'eau", urgent=True, client=tg, moment=nuit)
    assert [e["silencieux"] for e in tg.envoyes] == [True, False]
    assert tg.envoyes[1]["texte"].startswith("🚨 URGENT")


def test_alerte_sans_configuration_ne_plante_pas(monkeypatch):
    monkeypatch.delenv("TELEGRAM_ALLOWED_CHAT_ID", raising=False)
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    assert alerter("Info") is False


# ---------- surveillance ----------
def bot_a(heure, minute=0, jour=8):
    t = {"now": datetime(2026, 12, jour, heure, minute, tzinfo=TZ)}
    b = Bot(TgFactice(), ROM, Etat(":memory:"), horloge=lambda: t["now"])
    b.etat.ecrire("bot.message_matin", f"2026-12-{jour:02d}")   # pas de message du matin ici
    return b, t


def test_alerte_si_concierge_sans_releve_depuis_10_min_puis_reprise():
    from datetime import timedelta
    b, t = bot_a(14)
    b.etat.ecrire("concierge.dernier_releve", (t["now"] - timedelta(minutes=5)).isoformat())
    assert b.surveiller() == []
    t["now"] += timedelta(minutes=6)
    alertes = b.surveiller()
    assert len(alertes) == 1 and "aucun relevé" in alertes[0]
    assert b.surveiller() == []                       # une seule alerte, pas de répétition
    b.etat.ecrire("concierge.dernier_releve", t["now"].isoformat())
    assert "reparti" in b.surveiller()[0]


def test_pas_d_alerte_si_concierge_jamais_demarre():
    b, _ = bot_a(14)
    assert b.surveiller() == []


def test_message_du_matin_une_fois_par_jour_apres_8h():
    b, t = bot_a(7, 30)
    b.etat.ecrire("bot.message_matin", "2026-12-07")
    assert b.surveiller() == []                       # avant 8h
    b.etat.creer_message(id=10, groupe="[10]", booking_id=1, logement="x", canal="airbnb",
                         recu_le="2026-12-07T15:00:00+01:00", statut="envoye")
    b.etat.creer_message(id=11, groupe="[11]", booking_id=2, logement="x", canal="airbnb",
                         recu_le="2026-12-07T18:00:00+01:00", statut="transmis")
    from datetime import timedelta
    t["now"] += timedelta(minutes=45)
    msgs = b.surveiller()
    assert len(msgs) == 1 and "Tout fonctionne" in msgs[0] and "2 message(s)" in msgs[0]
    assert b.surveiller() == []


def test_message_du_matin_signale_acces_gmail_en_panne():
    b, _ = bot_a(9)
    b.verifier_gmail = lambda: "renouvellement de l'accès Google refusé (invalid_grant)"
    m = b.message_du_matin()
    assert m.startswith("⚠️") and "Accès Gmail en panne" in m and "invalid_grant" in m
    b.verifier_gmail = lambda: None
    assert b.message_du_matin().startswith("☀️")


def test_statut_affiche_rapports_et_sauvegarde():
    b, _ = bot_a(9)
    b.etat.ecrire("finances.dernier_rapport", "2026-11")
    s = b.cmd_statut()
    assert "Rapport financier : dernier pour 2026-11" in s and "étape" not in s
