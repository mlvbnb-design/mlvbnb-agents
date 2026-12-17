import inspect
from datetime import date, timedelta

import pytest

import data.pricelabs as module_pl
from analyste import kpi, render
from analyste.agent import calculer, executer
from common.db import Etat
from data.pricelabs import PriceLabs, PriceLabsErreur

PM, MH = "34690___80434", "147307___327433"
LUNDI = date(2026, 12, 14)


def brut(lid, arrivee, nuits, revenu, statut="booked", reserve="2026-10-01", annule=None, canal="airbnb"):
    return {"listing_id": lid, "check_in": arrivee, "check_out": "ignoré", "no_of_days": nuits,
            "rental_revenue": str(revenu), "booking_status": statut, "booked_date": reserve + "T10:00:00.000Z",
            "cancelled_on": annule, "booking_channel": canal, "guestName": "Hidden",
            "channelConfirmationCode": "SECRET"}


def voisinage(occ=50.0, occ_ly=60.0, stly=40.0, prix=90.0, debut="2026-06-01", jours=540):
    xs = [(date.fromisoformat(debut) + timedelta(days=k)).isoformat() for k in range(jours)]
    serie = lambda v: [[v] * jours]
    labels = ["Occupancy", "New Bookings", "Canceled Bookings", "Occupancy_LY", "Occupancy_STLY",
              "New_Bookings_STLY", "Total_Available_Listings"]
    vals = [occ, 1, 0, occ_ly, stly, 1, 10]
    return {"Listings Used": 100,
            "Future Occ/New/Canc": {"Labels": labels, "Category": {"0": {
                "X_values": xs, "Y_values": [serie(v) for v in vals], "Listings Used": 40}}},
            "Future Percentile Prices": {"Labels": ["25th Percentile", "50th Percentile", "Median Booked Price"],
                                         "Category": {"0": {"X_values": xs,
                                                            "Y_values": [serie(70), serie(85), serie(prix)]}}}}


class PLFactice:
    def __init__(self, reservations, vois=None):
        self.r, self.v, self.nb_requetes = reservations, (voisinage() if vois is None else vois), 0

    def reservations(self, du, au):
        return self.r

    def voisinage(self, lid):
        return self.v


# ---------- client ----------
def test_client_pricelabs_lecture_seule():
    src = inspect.getsource(module_pl)
    assert ".post(" not in src and ".delete(" not in src and ".put(" not in src
    assert src.count("self._session.") == 1 and "self._session.get(" in src


def test_client_sans_cle():
    with pytest.raises(PriceLabsErreur):
        PriceLabs("")


def test_pagination_reservations():
    class Rep:
        def __init__(self, d): self.status_code, self._d = 200, d
        def json(self): return self._d

    class S:
        def __init__(self): self.params = []
        def get(self, url, params=None, headers=None, timeout=None):
            self.params.append(params["offset"])
            return Rep({"data": [{}] * (100 if params["offset"] == 0 else 3), "next_page": params["offset"] == 0})

    s = S()
    assert len(PriceLabs("k", session=s).reservations("2026-01-01", "2026-12-31")) == 103
    assert s.params == [0, 100]


# ---------- normalisation ----------
def test_normalisation_sans_donnees_personnelles_et_1970_inconnu():
    s = kpi.normaliser(brut(PM, "2026-12-01", 3, 150, statut="cancelled", annule="1970-01-01T00:00:00.000Z"))
    assert s.annule and s.annule_le is None and s.nuits == 3 and s.revenu == 150.0
    assert not hasattr(s, "guestName") and "SECRET" not in repr(s)
    assert kpi.normaliser({"check_in": "2026-12-01", "no_of_days": 0}) is None


# ---------- mesures ----------
def test_occupation_adr_revpar_avec_sejour_a_cheval():
    f = kpi.Fenetre("x", "x", date(2026, 12, 7), date(2026, 12, 13), False)
    sejours = [kpi.normaliser(brut(PM, "2026-12-05", 4, 200)),       # nuits 5,6,7,8 -> 2 dans la fenêtre
               kpi.normaliser(brut(PM, "2026-12-10", 2, 120)),       # 10, 11
               kpi.normaliser(brut(PM, "2026-12-12", 2, 999, statut="cancelled")),
               kpi.normaliser(brut(MH, "2026-12-07", 7, 700))]
    m = kpi.mesurer(sejours, PM, f)
    assert (m.nuits_vendues, m.revenu) == (4, 220.0)
    assert round(m.occupation) == 57 and m.adr == 55.0 and round(m.revpar, 2) == 31.43


def test_stly_compte_ce_qui_etait_reserve_a_la_date():
    ref = date(2025, 12, 15)
    f = kpi.Fenetre("f30", "x", date(2025, 12, 15), date(2025, 12, 21), True)
    sejours = [kpi.normaliser(brut(PM, "2025-12-15", 2, 100, reserve="2025-11-01")),   # compte
               kpi.normaliser(brut(PM, "2025-12-18", 2, 100, reserve="2025-12-16")),   # réservé après : non
               kpi.normaliser(brut(PM, "2025-12-20", 1, 50, statut="cancelled", reserve="2025-11-01",
                                   annule="2025-12-17T00:00:00.000Z"))]                # annulé après : oui
    assert kpi.mesurer(sejours, PM, f, reference=ref).nuits_vendues == 3


def test_rythme_et_annulations_de_la_semaine():
    sejours = [kpi.normaliser(brut(PM, "2027-01-10", 3, 180, reserve="2026-12-09")),
               kpi.normaliser(brut(MH, "2027-02-01", 2, 100, statut="cancelled", reserve="2026-10-01",
                                   annule="2026-12-10T00:00:00.000Z")),
               kpi.normaliser(brut(PM, "2027-03-01", 2, 100, reserve="2026-12-01"))]   # hors semaine
    r = kpi.rythme(sejours, None, date(2026, 12, 7), date(2026, 12, 13))
    a = kpi.annulations(sejours, None, date(2026, 12, 7), date(2026, 12, 13))
    assert (r.reservations, r.nuits, r.revenu) == (1, 3, 180.0)
    assert (a.reservations, a.nuits, a.revenu) == (1, 2, 100.0)


def test_serie_marche_ponderee_toutes_tailles():
    v = {"Future Occ/New/Canc": {"Labels": ["Occupancy", "Total_Available_Listings"], "Category": {
        "0": {"X_values": ["2026-12-14"], "Y_values": [[[40.0]], [[10]]]},
        "1": {"X_values": ["2026-12-14"], "Y_values": [[[70.0]], [[30]]]}}}}
    assert kpi.serie_marche(v, "Occupancy", None)[date(2026, 12, 14)] == pytest.approx(62.5)
    assert kpi.serie_marche(v, "Occupancy", "0")[date(2026, 12, 14)] == 40.0
    assert kpi.serie_marche(v, "Absent", None) == {}


# ---------- rapport complet ----------
def rapport_type(reservations=None, vois=None):
    resas = reservations if reservations is not None else [
        # an dernier (actif depuis 2025) et cette année : Petit Magny très rempli, prix bas
        brut(PM, "2025-11-01", 1, 50, reserve="2025-10-01"),
        brut(MH, "2025-11-01", 1, 50, reserve="2025-10-01"),
        *[brut(PM, (LUNDI + timedelta(days=k)).isoformat(), 1, 50) for k in range(28)],
        *[brut(MH, (LUNDI + timedelta(days=k)).isoformat(), 1, 80) for k in range(15)],
    ]
    return calculer(PLFactice(resas, vois), Etat(":memory:"), LUNDI)


def test_rapport_constat_prix_trop_bas_avec_chiffres_et_source():
    r = rapport_type()
    f30 = next(l for l in r.blocs[0].lignes if l.fenetre.cle == "f30")
    assert round(f30.nous.occupation) == 93 and f30.marche == 50.0
    assert r.constats and r.constats[0].startswith("Le Petit Magny : 93 % d'occupation")
    assert "PriceLabs" in r.constats[0] and "trop bas" in r.constats[0]
    assert len(r.constats) <= 3


def test_pas_d_an_dernier_si_logement_pas_encore_actif():
    r = rapport_type([brut(PM, "2026-12-01", 2, 100), brut(MH, "2026-12-01", 2, 100)])
    assert all(l.an_dernier is None for l in r.blocs[0].lignes)
    assert r.blocs[0].rythme_an_dernier is None
    assert "n/d" in render.texte(r)


def test_html_et_texte_sans_donnee_personnelle():
    r = rapport_type()
    page, txt = render.html(r), render.texte(r)
    assert page.startswith("<!DOCTYPE html>") and "Constats" in page and "Les deux logements" in page
    assert "SECRET" not in page + txt and "Hidden" not in page + txt
    assert "Rapport KPI MLVBNB" in render.objet(r) and "📊" in render.resume_telegram(r)


def test_marche_absent_ne_plante_pas():
    r = rapport_type(vois={})
    assert all(l.marche is None for b in r.blocs for l in b.lignes)
    render.html(r)


def test_executer_reel_cree_brouillon_html_et_fichier(tmp_path, monkeypatch):
    import analyste.agent as agent

    class G:
        def __init__(self): self.b = []
        def creer_brouillon(self, a, objet, texte, copie=None, html=None):
            self.b.append((a, objet, html)); return "d"

    monkeypatch.setattr(agent, "PROJECT_ROOT", tmp_path)
    g, etat = G(), Etat(":memory:")
    executer(False, LUNDI, PLFactice(rapport_type.__defaults__[0] or []), etat, gmail=g)
    a, objet, page = g.b[0]
    assert a == "mlvbnb@gmail.com" and page.startswith("<!DOCTYPE html>")
    assert (tmp_path / "reports" / "kpi-2026-12-14.html").exists()
    assert etat.lire("analyste.dernier_rapport") == "2026-12-14"


def test_dry_run_ne_cree_rien(tmp_path, monkeypatch):
    import analyste.agent as agent
    monkeypatch.setattr(agent, "PROJECT_ROOT", tmp_path)
    executer(True, LUNDI, PLFactice([]), Etat(":memory:"), gmail=object())
    assert not (tmp_path / "reports").exists()


def test_prix_median_des_deux_studios():
    r = rapport_type()
    assert r.blocs[0].prix_median_marche_30 == 90.0          # Petit Magny : studio
    assert r.blocs[1].prix_median_marche_30 == 90.0          # Moulin Haut : studio aussi


def test_pas_de_prix_median_si_taille_inconnue():
    r = kpi.calculer_bloc("X", PM, [], voisinage(), None, LUNDI)
    assert r.prix_median_marche_30 is None
