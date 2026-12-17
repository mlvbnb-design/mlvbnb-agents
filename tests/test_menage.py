import re
from datetime import date, datetime, timedelta, timezone

from common.config import LOGEMENTS
from common.timeutil import semaine_suivante
from data.beds24 import Reservation
from menage.planning import construire_planning
from menage.render import SEPARATEUR_ROM, rediger

PM, MH = LOGEMENTS
LUNDI, DIMANCHE = date(2026, 12, 7), date(2026, 12, 13)
AVANT = datetime(2026, 11, 27, 14, 0, tzinfo=timezone.utc)


def resa(id_, log, arr, dep, statut="confirmed", voy=2, annulee=None):
    return Reservation(id=id_, room_id=log.beds24_room_id, logement=log, arrivee=arr, depart=dep,
                       statut=statut, canal="airbnb", nb_voyageurs=voy, annulee_le=annulee)


def d(jour, mois=12):
    return date(2026, mois, jour)


def planning(resas, depuis=AVANT):
    return construire_planning(resas, LUNDI, DIMANCHE, annulees_depuis=depuis)


def test_semaine_suivante_depuis_vendredi_et_dimanche():
    assert semaine_suivante(d(4)) == (LUNDI, DIMANCHE)   # vendredi
    assert semaine_suivante(d(6)) == (LUNDI, DIMANCHE)   # dimanche
    assert semaine_suivante(d(7)) == (d(14), d(20))      # lundi -> semaine d'après


def test_exemple_du_brief():
    p = planning([
        resa(1, PM, d(5), d(9)), resa(2, PM, d(11), d(13)), resa(3, PM, d(14), d(16)),
        resa(4, MH, d(6), d(10)), resa(5, MH, d(11), d(15)),
    ])
    lignes = [(i.jour, i.logement.nom, i.prochaine_arrivee) for i in p.interventions]
    assert lignes == [
        (d(9), "Le Petit Magny", d(11)),
        (d(10), "Le Moulin Haut", d(11)),
        (d(13), "Le Petit Magny", d(14)),
    ]
    assert p.rotations_serrees == [] and p.jours_doubles == [] and not p.escalade_rom


def test_rotation_serree_signalee_a_l_intervenante_sans_note_pour_rom():
    p = planning([resa(1, PM, d(5), d(9)), resa(2, PM, d(9), d(12))])
    assert [i.jour for i in p.rotations_serrees] == [d(9)]
    assert not p.escalade_rom
    m = rediger(p, "Isabelle", "Romuald")
    assert "NOTE POUR ROM" not in m.corps and m.corps.startswith("Bonjour Isabelle")
    assert "arrivée le jour même à 15h" in m.corps


def test_double_menage_meme_jour():
    p = planning([resa(1, PM, d(5), d(10)), resa(2, MH, d(8), d(10))])
    assert p.jours_doubles == [d(10)]
    assert "les deux logements à faire" in rediger(p, "Isabelle", "Romuald").corps


def test_annulation_depuis_dernier_planning():
    annulee_recemment = resa(7, MH, d(8), d(11), statut="cancelled",
                             annulee=datetime(2026, 12, 2, 9, tzinfo=timezone.utc))
    annulee_avant = resa(8, PM, d(8), d(12), statut="cancelled",
                         annulee=datetime(2026, 11, 20, tzinfo=timezone.utc))
    p = planning([annulee_recemment, annulee_avant])
    assert [(a.reservation_id, a.jour_menage) for a in p.annulations] == [(7, d(11))]
    assert p.interventions == []
    corps = rediger(p, "Isabelle", "R").corps
    assert "plus de ménage au Moulin Haut le ven. 11 déc.\n" in corps
    assert ".." not in corps


def test_annulation_remplacee_par_une_autre_reservation_non_signalee():
    p = planning([
        resa(7, MH, d(8), d(11), statut="cancelled", annulee=datetime(2026, 12, 2, tzinfo=timezone.utc)),
        resa(9, MH, d(9), d(11)),
    ])
    assert p.annulations == [] and len(p.interventions) == 1


def test_semaine_vide():
    p = planning([resa(1, PM, d(14), d(18))])
    assert p.interventions == []
    corps = rediger(p, "Isabelle", "Romuald").corps
    assert "Pas de ménage prévu" in corps and "Répondez" not in corps


def test_incoherences_escaladees():
    p = planning([
        resa(1, PM, d(10), d(9)),                         # départ avant arrivée
        resa(2, MH, d(6), d(10)), resa(3, MH, d(9), d(12)),  # chevauchement
    ])
    assert len(p.incoherences) == 2 and p.escalade_rom
    assert "Donnée incohérente" in rediger(p, "Isabelle", "Romuald").corps


def test_demande_non_confirmee_exclue_et_signalee():
    p = planning([resa(1, PM, d(5), d(9), statut="request")])
    assert p.interventions == [] and len(p.demandes_en_attente) == 1


def test_bloque_proprietaire_ignore():
    p = planning([resa(1, PM, d(5), d(9), statut="black")])
    assert p.interventions == [] and p.codes_alertes == []


def test_message_conforme():
    p = planning([resa(1, PM, d(5), d(9), voy=3), resa(2, PM, d(20), d(22))])
    m = rediger(p, "Isabelle", "Romuald")
    assert m.objet == "Planning ménage du 7 au 13 décembre"
    assert m.corps.startswith("Bonjour Isabelle,")
    assert SEPARATEUR_ROM not in m.corps
    assert "- Mer. 9 déc. : Le Petit Magny (3 voyageurs), prochaine arrivée 20 déc.\n" in m.corps
    assert ".." not in m.corps
    assert "Répondez simplement OK" in m.corps
    # Aucun code d'accès : pas de suite de 4 chiffres ou plus dans le message
    assert not re.search(r"\d{4,}", m.corps)


class ClientFactice:
    nb_requetes, credits_consommes = 1, 1

    def __init__(self, resas):
        self.resas = resas
        self.appels = []

    def reservations(self, logements, depart_du, depart_au, statuts):
        self.appels.append((depart_du, depart_au, tuple(statuts)))
        return self.resas


def test_agent_dry_run_ne_cree_rien():
    from common.db import Etat
    from menage.agent import executer
    etat = Etat(":memory:")
    c = ClientFactice([resa(1, PM, d(5), d(9))])
    p, m = executer(dry_run=True, jour_de_reference=d(4), client=c, etat=etat)
    assert len(p.interventions) == 1 and m.objet.endswith("13 décembre")
    assert c.appels[0][0] == LUNDI and "cancelled" in c.appels[0][2]
    assert etat.dernier_run_menage() is None   # le dry-run n'enregistre pas de planning


class GmailFactice:
    def __init__(self, erreur=None):
        self.brouillons = []
        self.erreur = erreur

    def creer_brouillon(self, destinataire, objet, texte, copie=None, html=None):
        if self.erreur:
            raise self.erreur
        self.brouillons.append({"a": destinataire, "cc": copie, "objet": objet, "texte": texte})
        return "draft-1"


def test_agent_reel_cree_un_brouillon_et_memorise_le_planning(monkeypatch):
    from common.db import Etat
    from menage.agent import executer
    monkeypatch.setenv("MENAGE_DESTINATAIRE_EMAIL", "isabelle@example.com")
    monkeypatch.setenv("MENAGE_COPIE_EMAIL", "mlvbnb@gmail.com")
    etat, g = Etat(":memory:"), GmailFactice()
    executer(dry_run=False, jour_de_reference=d(4), client=ClientFactice([resa(1, PM, d(5), d(9))]),
             etat=etat, gmail=g)
    b = g.brouillons[0]
    assert b["a"] == "isabelle@example.com" and b["cc"] == "mlvbnb@gmail.com"
    assert b["objet"] == "Planning ménage du 7 au 13 décembre" and "Bonjour Isabelle" in b["texte"]
    assert etat.dernier_run_menage()["nb_interventions"] == 1


def test_echec_gmail_rien_n_est_memorise(monkeypatch):
    import pytest
    from common.db import Etat
    from data.gmail import GmailErreur
    from menage.agent import executer
    monkeypatch.setenv("MENAGE_DESTINATAIRE_EMAIL", "isabelle@example.com")
    etat = Etat(":memory:")
    with pytest.raises(GmailErreur):
        executer(dry_run=False, jour_de_reference=d(4), client=ClientFactice([]), etat=etat,
                 gmail=GmailFactice(erreur=GmailErreur("refusé")))
    assert etat.dernier_run_menage() is None


def test_destinataire_absent_bloque_avant_gmail(monkeypatch):
    import pytest
    from common.config import ConfigManquante
    from common.db import Etat
    from menage.agent import executer
    monkeypatch.delenv("MENAGE_DESTINATAIRE_EMAIL", raising=False)
    g = GmailFactice()
    with pytest.raises(ConfigManquante):
        executer(dry_run=False, jour_de_reference=d(4), client=ClientFactice([]), etat=Etat(":memory:"), gmail=g)
    assert g.brouillons == []


def test_annulation_lointaine_non_signalee():
    """Une annulation hors de la semaine planifiée est déjà signalée par l'Auto Action Beds24."""
    p = planning([resa(7, MH, d(2, 2), d(6, 2), statut="cancelled",
                       annulee=datetime(2026, 12, 2, tzinfo=timezone.utc))])
    assert p.annulations == []
