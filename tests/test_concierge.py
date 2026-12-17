"""Concierge : garde-fous, décision, envoi au plus une fois, redémarrage."""
from datetime import date, datetime, timezone

import pytest

from common.config import LOGEMENTS
from common.db import Etat
from concierge import fiches
from concierge.agent import Concierge
from concierge.regles import Analyse, decider
from concierge.securite import contient_code, controle_sortie, masquer_codes, masquer_coordonnees
from concierge.validation import Validation
from data.beds24 import Beds24Erreur, MessageBeds24, Reservation
from data.claude import ClaudeErreur, ClaudeRefus, Resultat

PM, MH = LOGEMENTS
MAINTENANT = datetime(2026, 12, 8, 10, 0, tzinfo=timezone.utc)


# ---------- garde-fous texte ----------
@pytest.mark.parametrize("texte", [
    "Le code de la boîte à clés est 4521.",
    "Digicode : 1234A",
    "Your key box code is 8 4 7 2",
    "The lockbox PIN: 0915",
    "El código de la caja de llaves es 7788",
    "Tapez 4512# sur le clavier",
    "Codice cassetta 3344",
])
def test_codes_detectes_et_masques(texte):
    assert contient_code(texte)
    assert controle_sortie(texte) is not None
    masque = masquer_codes(texte)
    assert "[code masqué]" in masque
    assert not any(c in masque for c in ("4521", "8 4 7 2", "0915", "7788", "4512", "3344"))


@pytest.mark.parametrize("texte", [
    "Bonjour Paul, l'arrivée se fait à partir de 15h et le départ avant 11h. Romuald",
    "Hello Anna, the parking is free in the street right in front. Romuald",
    "Hola Lucía, el supermercado está a 300 m. Romuald",
    "Le RER A est à 10 minutes à pied, pour 2 personnes c'est parfait. Romuald",
])
def test_reponses_normales_non_bloquees(texte):
    assert controle_sortie(texte) is None


def test_mot_de_passe_wifi_autorise_mais_pas_un_code():
    rep = "Le réseau est MLV-Box, mot de passe du wifi : Magny2024!. Romuald"
    assert controle_sortie(rep, autorises=["Magny2024!"]) is None
    assert controle_sortie("Le code wifi est 77854123", autorises=[]) is not None


def test_code_interdit_connu_bloque():
    assert controle_sortie("Voici le numéro : 9988", codes_interdits=["9988"]) is not None


def test_coordonnees_masquees():
    t = masquer_coordonnees("Écrivez-moi à jean.dupont@mail.com ou au +33 6 12 34 56 78")
    assert "@" not in t and "12 34" not in t


# ---------- décision ----------
def analyse(categorie="parking", urgence=False, fiche=True, reponse="Bonjour, parking gratuit. Romuald"):
    return Analyse(categorie, urgence, "fr", "Demande parking", fiche, reponse)


@pytest.mark.parametrize("a,canal,phase,auto,pause,blocage,attendu", [
    (analyse(), "airbnb", 1, {"parking"}, False, None, "valider"),
    (analyse(), "airbnb", 2, {"parking"}, False, None, "envoi_auto"),
    (analyse(), "airbnb", 2, {"wifi"}, False, None, "valider"),
    (analyse(), "airbnb", 2, {"parking"}, True, None, "valider"),
    (analyse(), "direct", 1, set(), False, None, "transmettre"),
    (analyse(fiche=False), "booking", 1, set(), False, None, "transmettre"),
    (analyse(), "booking", 2, {"parking"}, False, "code", "transmettre"),
    (analyse("remboursement_annulation"), "airbnb", 2, {"parking"}, False, None, "transmettre"),
    (analyse("arrivee_anticipee_depart_tardif"), "airbnb", 1, set(), False, None, "transmettre"),
    (analyse(urgence=True), "airbnb", 1, set(), False, None, "urgent"),
    (analyse("bloque_dehors"), "airbnb", 1, set(), False, None, "urgent"),
])
def test_decision(a, canal, phase, auto, pause, blocage, attendu):
    assert decider(a, canal, phase, auto, pause, blocage).action == attendu


# ---------- doubles pour l'agent ----------
class Beds24Factice:
    def __init__(self, messages, canal="airbnb", echec_envoi=False):
        self._messages = messages
        self.canal = canal
        self.envoyes = []
        self.lus = []
        self.echec_envoi = echec_envoi
        self.credits_restants = 99

    def messages(self, logements=None, booking_id=None, age_max_jours=2):
        if booking_id is not None:
            return [m for m in self._messages if m.booking_id == booking_id]
        return list(self._messages)

    def reservation(self, booking_id):
        return Reservation(booking_id, PM.beds24_room_id, PM, date(2026, 12, 7), date(2026, 12, 10),
                           "confirmed", self.canal, 2), "Paul"

    def envoyer_message(self, booking_id, texte):
        if self.echec_envoi:
            raise Beds24Erreur("HTTP 503, envoi incertain")
        self.envoyes.append((booking_id, texte))

    def marquer_lu(self, ids):
        self.lus.append(ids)


class ClaudeFactice:
    def __init__(self, donnees=None, erreur=None):
        self.donnees = donnees or {"categorie": "parking", "urgence": False, "langue": "fr",
                                   "resume_fr": "Demande où se garer", "fiche_suffit": True,
                                   "reponse": "Bonjour Paul, vous pouvez vous garer devant. Romuald"}
        self.erreur = erreur
        self.appels = []

    def json(self, agent, systeme, contenu, schema, max_tokens=2000, effort="low"):
        self.appels.append(contenu)
        if self.erreur:
            raise self.erreur
        return Resultat(self.donnees, "claude-opus-5-5", 100, 50, 0)


class TgFactice:
    def __init__(self):
        self.envoyes = []
        self.appels = []
        self.n = 0

    def envoyer(self, chat_id, texte, silencieux=False, boutons=None):
        self.n += 1
        self.envoyes.append({"texte": texte, "silencieux": silencieux, "boutons": boutons})
        return {"message_id": self.n}

    def appel(self, methode, **params):
        self.appels.append(methode)
        return True


def msg(id_, texte="Où peut-on se garer ?", source="guest", booking=500, minute=0):
    return MessageBeds24(id_, booking, PM.beds24_room_id, source,
                         datetime(2026, 12, 8, 9, minute, tzinfo=timezone.utc), texte, False)


@pytest.fixture(autouse=True)
def fiche_complete(monkeypatch):
    monkeypatch.setattr(fiches, "charger", lambda logement: "Parking : gratuit devant la maison.")


def concierge(beds, claude=None, etat=None, tg=None):
    return Concierge(beds, claude or ClaudeFactice(), etat or Etat(":memory:"), tg or TgFactice(), 42,
                     horloge=lambda: MAINTENANT)


# ---------- agent ----------
def test_question_pratique_proposee_a_rom_avec_boutons_et_rien_envoye():
    b, tg = Beds24Factice([msg(1)]), TgFactice()
    c = concierge(b, tg=tg)
    c.releve()
    assert b.envoyes == []
    assert len(tg.envoyes) == 1 and tg.envoyes[0]["boutons"]
    assert "garer devant" in tg.envoyes[0]["texte"]
    assert c.etat.message(1)["statut"] == "en_attente_validation"


def test_meme_message_jamais_traite_deux_fois_meme_apres_redemarrage():
    etat = Etat(":memory:")
    b, tg, claude = Beds24Factice([msg(1)]), TgFactice(), ClaudeFactice()
    concierge(b, claude, etat, tg).releve()
    concierge(b, claude, etat, tg).releve()          # nouveau processus, même base
    assert len(claude.appels) == 1 and len(tg.envoyes) == 1


def test_initialisation_ignore_les_messages_existants():
    etat = Etat(":memory:")
    b, claude = Beds24Factice([msg(1), msg(2, minute=5)]), ClaudeFactice()
    c = concierge(b, claude, etat)
    assert c.initialiser() == 2
    c.releve()
    assert claude.appels == []


def test_plusieurs_messages_regroupes_une_seule_proposition():
    b, tg, claude = Beds24Factice([msg(1, "Bonjour"), msg(2, "Où se garer ?", minute=1)]), TgFactice(), ClaudeFactice()
    c = concierge(b, claude, tg=tg)
    c.releve()
    assert len(claude.appels) == 1 and "Bonjour\nOù se garer ?" in claude.appels[0]
    assert c.etat.message(2)["statut"] == "en_attente_validation"
    assert c.etat.deja_vu(1) and c.etat.deja_vu(2)


def test_urgence_alerte_sans_proposition():
    claude = ClaudeFactice({"categorie": "casse_panne_probleme", "urgence": True, "langue": "fr",
                            "resume_fr": "Fuite d'eau", "fiche_suffit": False, "reponse": ""})
    b, tg = Beds24Factice([msg(1, "Il y a une fuite d'eau !")]), TgFactice()
    c = concierge(b, claude, tg=tg)
    c.releve()
    assert tg.envoyes[0]["texte"].startswith("🚨 URGENT") and not tg.envoyes[0]["boutons"]
    assert tg.envoyes[0]["silencieux"] is False
    assert b.envoyes == [] and c.etat.message(1)["statut"] == "urgent"


def test_sujet_a_transmettre_sans_proposition():
    claude = ClaudeFactice({"categorie": "arrivee_anticipee_depart_tardif", "urgence": False,
                            "langue": "en", "resume_fr": "Veut arriver à 11h", "fiche_suffit": False,
                            "reponse": "Sure, come at 11!"})
    b, tg = Beds24Factice([msg(1, "Can we arrive at 11am?")]), TgFactice()
    c = concierge(b, claude, tg=tg)
    c.releve()
    assert "À traiter par vous" in tg.envoyes[0]["texte"] and "Sure" not in tg.envoyes[0]["texte"]
    assert c.etat.message(1)["statut"] == "transmis"


def test_reservation_directe_transmise():
    b, tg = Beds24Factice([msg(1)], canal="direct"), TgFactice()
    c = concierge(b, tg=tg)
    c.releve()
    assert c.etat.message(1)["statut"] == "transmis" and "réservation directe" in tg.envoyes[0]["texte"]


def test_reponse_contenant_un_code_bloquee():
    claude = ClaudeFactice({"categorie": "adresse_acces_quartier", "urgence": False, "langue": "fr",
                            "resume_fr": "Demande le code", "fiche_suffit": True,
                            "reponse": "Le code de la boîte à clés est 4521. Romuald"})
    b, tg = Beds24Factice([msg(1, "Quel est le code ?")]), TgFactice()
    c = concierge(b, claude, tg=tg)
    c.releve()
    assert c.etat.message(1)["statut"] == "transmis"
    assert all("4521" not in e["texte"] for e in tg.envoyes)


def test_code_dans_l_historique_masque_avant_claude_et_telegram():
    hist = msg(1, "Bienvenue ! Code boîte à clés : 4521", source="system")
    b, tg, claude = Beds24Factice([hist, msg(2, "Le code 4521 ne marche pas", minute=3)]), TgFactice(), ClaudeFactice()
    concierge(b, claude, tg=tg).releve()
    assert "4521" not in claude.appels[0]
    assert all("4521" not in e["texte"] for e in tg.envoyes)


def test_rom_a_deja_repondu():
    b = Beds24Factice([msg(1), msg(2, "C'est devant.", source="host", minute=4)])
    claude = ClaudeFactice()
    c = concierge(b, claude)
    c.releve()
    assert claude.appels == [] and c.etat.message(1)["statut"] == "ignore"


@pytest.mark.parametrize("erreur,statut", [(ClaudeRefus("x"), "transmis"), (ClaudeErreur("réseau"), "erreur")])
def test_erreur_ou_refus_claude_rom_prevenu(erreur, statut):
    b, tg = Beds24Factice([msg(1)]), TgFactice()
    c = concierge(b, ClaudeFactice(erreur=erreur), tg=tg)
    c.releve()
    assert c.etat.message(1)["statut"] == statut and len(tg.envoyes) == 1 and b.envoyes == []


def test_nouvelle_question_remplace_la_proposition_en_attente():
    etat, tg = Etat(":memory:"), TgFactice()
    b = Beds24Factice([msg(1)])
    concierge(b, etat=etat, tg=tg).releve()
    b._messages.append(msg(2, "Et le wifi ?", minute=10))
    concierge(b, etat=etat, tg=tg).releve()
    assert etat.message(1)["statut"] == "remplace" and etat.message(2)["statut"] == "en_attente_validation"


def test_phase_2_envoi_automatique_et_pause(monkeypatch):
    monkeypatch.setenv("CONCIERGE_PHASE", "2")
    monkeypatch.setenv("CONCIERGE_AUTO_CATEGORIES", "parking")
    b, tg = Beds24Factice([msg(1)]), TgFactice()
    c = concierge(b, tg=tg)
    c.releve()
    assert len(b.envoyes) == 1 and c.etat.message(1)["statut"] == "envoye"
    assert "envoyée automatiquement" in tg.envoyes[0]["texte"]
    # /pause : plus rien d'automatique
    c.etat.ecrire("concierge.pause", "1")
    b._messages.append(msg(2, "Et pour une 2e voiture ?", minute=20))
    c.releve()
    assert len(b.envoyes) == 1 and c.etat.message(2)["statut"] == "en_attente_validation"


# ---------- validation : au plus un envoi ----------
def prepare():
    etat, b, tg = Etat(":memory:"), Beds24Factice([msg(1)]), TgFactice()
    concierge(b, etat=etat, tg=tg).releve()
    return etat, b


def test_double_clic_envoyer_un_seul_envoi():
    etat, b = prepare()
    v = Validation(etat, b)
    assert "Envoyé" in v.clic("env", 1)
    assert "Déjà traité" in v.clic("env", 1)
    assert len(b.envoyes) == 1 and b.lus == [[1]]
    assert etat.message(1)["brouillon"] is None        # texte effacé une fois traité


def test_redemarrage_pendant_envoi_pas_de_renvoi():
    etat, b = prepare()
    etat.transition(1, "en_attente_validation", "envoi_en_cours")   # crash simulé en plein envoi
    assert "Déjà traité" in Validation(etat, b).clic("env", 1)
    assert b.envoyes == []


def test_echec_envoi_pas_de_nouvelle_tentative():
    etat, b = prepare()
    b.echec_envoi = True
    assert "Vérifiez dans Beds24" in Validation(etat, b).clic("env", 1)
    assert etat.message(1)["statut"] == "erreur_envoi"
    b.echec_envoi = False
    assert "Déjà traité" in Validation(etat, b).clic("env", 1)
    assert b.envoyes == []


def test_modifier_envoie_le_texte_de_rom_tel_quel():
    etat, b = prepare()
    v = Validation(etat, b)
    v.clic("mod", 1)
    assert v.edition_en_cours() == 1
    v.texte_de_rom("Bonjour Paul, garez-vous dans la cour. Romuald")
    assert b.envoyes == [(500, "Bonjour Paul, garez-vous dans la cour. Romuald")]
    assert v.edition_en_cours() is None
    assert "Déjà traité" in v.clic("mod", 1)
    assert v.texte_de_rom("encore") == ""
    assert len(b.envoyes) == 1


def test_ignorer():
    etat, b = prepare()
    assert "Ignoré" in Validation(etat, b).clic("ign", 1)
    assert b.envoyes == [] and etat.message(1)["statut"] == "ignore_par_rom"


# ---------- nouveau passage après mise à jour de la fiche ----------
def test_retraiter_un_message_transmis_apres_fiche_completee():
    etat, tg = Etat(":memory:"), TgFactice()
    b = Beds24Factice([msg(1, "Y a-t-il un sèche-cheveux ?")])
    incomplet = ClaudeFactice({"categorie": "equipements", "urgence": False, "langue": "fr",
                               "resume_fr": "Sèche-cheveux ?", "fiche_suffit": False, "reponse": ""})
    concierge(b, incomplet, etat, tg).releve()
    assert etat.message(1)["statut"] == "transmis"
    complet = ClaudeFactice({"categorie": "equipements", "urgence": False, "langue": "fr",
                             "resume_fr": "Sèche-cheveux ?", "fiche_suffit": True,
                             "reponse": "Bonjour, oui, un sèche-cheveux est à disposition. Romuald"})
    c = concierge(b, complet, etat, tg)
    t = c.retraiter(1)
    assert t.decision.action == "valider" and etat.message(1)["statut"] == "en_attente_validation"
    assert tg.envoyes[-1]["boutons"] and b.envoyes == []           # rien ne part sans clic
    assert c.retraiter(1) is None                                   # en attente : pas de nouveau passage


def test_retraiter_refuse_un_message_deja_envoye():
    etat = Etat(":memory:")
    b = Beds24Factice([msg(1)])
    concierge(b, etat=etat).releve()
    etat.transition(1, "en_attente_validation", "envoye")
    assert concierge(b, etat=etat).retraiter(1) is None
    assert concierge(b, etat=etat).retraiter(999) is None
