from datetime import date

import pytest

from common.db import Etat
from finances import calcul, charges, render
from finances.agent import executer, mois_ecoule

PM, MH = "34690___80434", "147307___327433"


def brut(lid, arrivee, nuits, total, canal="airbnb", commission=0, statut="booked", reserve="2026-09-01"):
    return {"listing_id": lid, "check_in": arrivee, "no_of_days": nuits, "total_cost": str(total),
            "rental_revenue": "0", "ota_commission": str(commission), "booking_status": statut,
            "booked_date": reserve + "T10:00:00.000Z", "booking_channel": canal,
            "guestName": "Jean Dupont", "channelConfirmationCode": "SECRET"}


class PLFactice:
    def __init__(self, r):
        self.r, self.nb_requetes, self.appels = r, 0, []

    def reservations(self, du, au):
        self.appels.append((du, au))
        return self.r


def ecrire_charges(dossier, annee, lignes, encodage="utf-8-sig"):
    dossier.mkdir(exist_ok=True)
    mois = ";".join(f"M{i}" for i in range(1, 13))
    contenu = f"Poste;Type;{mois}\n" + "\n".join(lignes) + "\n"
    (dossier / f"charges-{annee}.csv").write_bytes(contenu.encode(encodage))


# ---------- canaux et mois d'encaissement ----------
def test_canaux():
    assert calcul.canal("airbnb") == "Airbnb" and calcul.canal("bcom") == "Booking.com"
    assert calcul.canal("manual") == "Direct" and calcul.canal("vrbo") == "Autres"


def test_airbnb_encaisse_au_mois_d_arrivee_booking_le_mois_suivant():
    a = calcul.normaliser(brut(PM, "2026-11-28", 3, 200))
    b = calcul.normaliser(brut(PM, "2026-12-30", 3, 200, canal="bcom"))
    assert a.encaissement == (2026, 11) and b.encaissement == (2027, 1)


def test_normaliser_ignore_autres_logements_et_ne_garde_pas_l_identite():
    assert calcul.normaliser(brut("autre", "2026-11-01", 2, 100)) is None
    r = calcul.normaliser(brut(MH, "2026-11-01", 2, 100))
    assert r.logement == "le-moulin-haut" and "Dupont" not in repr(r) and "SECRET" not in repr(r)


# ---------- colonne mensuelle ----------
def test_colonne_revenus_nuits_menage_et_annulations():
    resas = [calcul.normaliser(b) for b in [
        brut(PM, "2026-10-30", 4, 400, commission=60),               # 2 nuits oct., 2 nuits nov., départ 3 nov.
        brut(MH, "2026-10-20", 2, 150, canal="bcom", commission=25),  # Booking d'octobre : encaissé en novembre
        brut(MH, "2026-11-10", 3, 300, canal="bcom", commission=45),  # Booking de novembre : encaissé en décembre
        brut(PM, "2026-11-15", 2, 999, statut="cancelled"),
    ]]
    c = calcul.colonne(resas, (2026, 11), None, 2)
    assert c.revenus["Booking.com"] == 150 and c.revenus["Airbnb"] == 0   # Airbnb du 30/10 encaissé en octobre
    assert c.commission == 25
    assert c.nuits == 2 + 3 and c.dispo == 60
    assert c.revenu_nuits == pytest.approx(200 + 300)
    assert c.sejours == 1 and c.departs == 2                               # départs 3/11 (PM) et 13/11 (MH)
    assert c.menage == 50 and c.blanchisserie == 10 + 15


def test_blanchisserie_ancien_tarif_avant_octobre_2026():
    assert calcul.tarif_blanchisserie("le-moulin-haut", date(2026, 9, 30)) == 17
    assert calcul.tarif_blanchisserie("le-moulin-haut", date(2026, 10, 1)) == 15
    assert calcul.tarif_blanchisserie("le-petit-magny", date(2026, 10, 1)) == 10


def test_delai_de_reservation_et_duree():
    r = [calcul.normaliser(brut(PM, "2026-11-10", 4, 400, reserve="2026-10-31"))]
    c = calcul.colonne(r, (2026, 11), None, 1)
    assert c.delai_moyen == 10 and c.duree_moyenne == 4


# ---------- charges ----------
def test_lire_charges_utf8_et_excel_windows(tmp_path):
    ecrire_charges(tmp_path, 2026, ["Échéances d'emprunt;fixe" + ";1 330 €" * 12,
                                    "Travaux;variable;;;;;;;;;;;;2170,50"], "cp1252")
    p = charges.lire(2026, tmp_path)
    assert p[0].nom == "Échéances d'emprunt" and p[0].montants == (1330.0,) * 12
    assert p[1].type == "variable" and p[1].montants[11] == 2170.5 and p[1].montants[0] == 0


def test_charges_absentes_ou_illisibles(tmp_path):
    assert charges.lire(2030, tmp_path) is None
    ecrire_charges(tmp_path, 2026, ["Internet;fixe;abc" + ";0" * 11])
    with pytest.raises(charges.ChargesErreur, match="Internet"):
        charges.lire(2026, tmp_path)
    ecrire_charges(tmp_path, 2026, ["Internet;mensuel" + ";0" * 12])
    with pytest.raises(charges.ChargesErreur, match="fixe ou variable"):
        charges.lire(2026, tmp_path)


def test_fichier_charges_du_projet_est_lisible():
    p = charges.lire(2026)
    assert p and any(x.nom == "Échéances d'emprunt" and x.type == "fixe" for x in p)


# ---------- rapport ----------
def rapport_type(postes=None):
    bruts = [brut(PM, "2026-11-05", 3, 300, commission=45), brut(MH, "2026-10-12", 2, 200, canal="bcom"),
             brut(PM, "2025-11-05", 2, 150), brut(PM, "2026-01-10", 2, 100)]
    return calcul.calculer(bruts, (2026, 11), postes)


def test_rapport_net_tresorerie_et_an_dernier():
    postes = [charges.Poste("Emprunt", "fixe", (1000.0,) * 12), charges.Poste("Logiciel", "variable", (100.0,) * 12)]
    r = rapport_type(postes)
    assert len(r.colonnes) == 11
    c = r.courant
    assert c.total_revenus == 500 and c.commission == 45
    assert c.total_depenses == 1000 + 100 + 45 + 25 + 10   # départ PM le 8/11
    assert r.tresorerie[-1] == pytest.approx(sum(x.net for x in r.colonnes))
    assert r.an_dernier.total_revenus == 150 and r.an_dernier_cumul == 150


def test_rendu_html_texte_telegram():
    r = rapport_type()
    page = render.html(r)
    assert page.startswith("<!DOCTYPE html>") and "Booking.com" in page and "Novembre"[:4] in page
    assert "Calendrier des charges 2026 absent" in render.texte(r)
    t = render.resume_telegram(r)
    assert t.startswith("💶 Rapport financier : novembre 2026") and "Dupont" not in page + t


def test_mois_ecoule():
    assert mois_ecoule(date(2027, 1, 1)) == (2026, 12) and mois_ecoule(date(2026, 12, 17)) == (2026, 11)


def test_periode_couvre_booking_de_decembre_n_moins_2():
    du, au = calcul.periode_a_charger((2026, 11))
    assert du <= date(2024, 12, 1) and au == date(2026, 11, 30)


def test_executer_simulation_ne_cree_rien(tmp_path):
    class G:
        def creer_brouillon(self, *a, **k): raise AssertionError("aucun brouillon en simulation")
    r, page = executer(True, (2026, 11), PLFactice([brut(PM, "2026-11-05", 3, 300)]), Etat(":memory:"), G(),
                       dossier_charges=tmp_path)
    assert r.courant.total_revenus == 300 and "<table" in page


def test_executer_reel_cree_brouillon_et_fichier(tmp_path, monkeypatch):
    import finances.agent as agent

    class G:
        def __init__(self): self.b = []
        def creer_brouillon(self, a, objet, texte, copie=None, html=None):
            self.b.append((a, objet, html)); return "d"

    monkeypatch.setattr(agent, "PROJECT_ROOT", tmp_path)
    g, etat = G(), Etat(":memory:")
    executer(False, (2026, 11), PLFactice([brut(PM, "2026-11-05", 3, 300)]), etat, g, dossier_charges=tmp_path)
    a, objet, page = g.b[0]
    assert a == "mlvbnb@gmail.com" and objet == "Rapport financier MLVBNB : novembre 2026"
    assert (tmp_path / "reports" / "finances-2026-11.html").exists()
    assert etat.lire("finances.dernier_rapport") == "2026-11"
