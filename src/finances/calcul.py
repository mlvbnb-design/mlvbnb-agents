"""Rapport financier mensuel : calculs (aucun appel réseau, aucune écriture).

Méthode choisie par Rom (2026-12-17) : les revenus sont comptés au mois où l'argent arrive,
comme son tableau 2025 :
- Airbnb (et réservations directes) : au mois d'arrivée du voyageur (Airbnb verse le lendemain) ;
- Booking.com : le mois suivant l'arrivée (versement mensuel).
Montants = total payé par le voyageur, ménage inclus (`total_cost` PriceLabs) ; la commission
est une dépense, comptée au même mois que le revenu. Réservations annulées : exclues.
L'activité (nuits, occupation, prix moyen par nuit, RevPAR) est comptée nuit par nuit.
Ménage et blanchisserie : estimés au tarif d'Isabelle, par départ, au mois du départ.
"""
from __future__ import annotations

import calendar
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from common.config import LOGEMENTS, Logement
from .charges import Poste

CANAUX = ("Airbnb", "Booking.com", "Direct", "Autres")
TARIF_MENAGE = 25.0
# Blanchisserie par départ ; la première période dont la date de début est atteinte s'applique.
BLANCHISSERIE: tuple[tuple[date, dict[str, float]], ...] = (
    (date(2026, 10, 1), {"le-petit-magny": 10.0, "le-moulin-haut": 15.0}),   # Isabelle, depuis fin sept. 2026
    (date(2000, 1, 1), {"le-petit-magny": 17.0, "le-moulin-haut": 17.0}),    # ancienne prestataire (moyenne 2025)
)

Mois = tuple[int, int]


def canal(code) -> str:
    c = str(code or "").lower()
    if "airbnb" in c:
        return "Airbnb"
    if c in ("bcom", "booking", "booking.com", "bookingcom"):
        return "Booking.com"
    if c in ("manual", "direct", "website", "wordpress"):
        return "Direct"
    return "Autres"


def suivant(m: Mois) -> Mois:
    return (m[0] + 1, 1) if m[1] == 12 else (m[0], m[1] + 1)


def precedent(m: Mois) -> Mois:
    return (m[0] - 1, 12) if m[1] == 1 else (m[0], m[1] - 1)


def jours(m: Mois) -> int:
    return calendar.monthrange(*m)[1]


def _jour(texte) -> date | None:
    try:
        j = datetime.fromisoformat(str(texte).replace("Z", "+00:00")).date()
    except (TypeError, ValueError):
        return None
    return j if j.year >= 2000 else None


def _nombre(x) -> float:
    try:
        return float(str(x).replace(",", "."))
    except (TypeError, ValueError):
        return 0.0


@dataclass(frozen=True)
class Resa:
    logement: str          # slug
    canal: str
    arrivee: date
    nuits: int
    montant: float         # payé par le voyageur, ménage inclus
    commission: float
    annule: bool
    reserve_le: date | None

    @property
    def depart(self) -> date:
        return self.arrivee + timedelta(days=self.nuits)

    @property
    def encaissement(self) -> Mois:
        m = (self.arrivee.year, self.arrivee.month)
        return suivant(m) if self.canal == "Booking.com" else m


def normaliser(brut: dict, logements: tuple[Logement, ...] = LOGEMENTS) -> Resa | None:
    """Ne garde que les montants et les dates : ni nom de voyageur ni code de confirmation."""
    l = next((x for x in logements if x.pricelabs_listing_id == str(brut.get("listing_id"))), None)
    arrivee, nuits = _jour(brut.get("check_in")), brut.get("no_of_days")
    if l is None or arrivee is None or not isinstance(nuits, int) or nuits <= 0:
        return None
    return Resa(l.slug, canal(brut.get("booking_channel")), arrivee, nuits, _nombre(brut.get("total_cost")),
                _nombre(brut.get("ota_commission")), brut.get("booking_status") == "cancelled",
                _jour(brut.get("booked_date")))


def tarif_blanchisserie(slug: str, depart: date) -> float:
    return next(t.get(slug, 0.0) for debut, t in BLANCHISSERIE if depart >= debut)


@dataclass
class Colonne:
    mois: Mois
    nb_logements: int
    revenus: dict[str, float] = field(default_factory=lambda: {c: 0.0 for c in CANAUX})
    commission: float = 0.0
    nuits: int = 0
    nuits_canal: dict[str, int] = field(default_factory=lambda: {c: 0 for c in CANAUX})
    revenu_nuits: float = 0.0
    sejours: int = 0
    nuits_sejours: int = 0
    delais: list[int] = field(default_factory=list)
    departs: int = 0
    menage: float = 0.0
    blanchisserie: float = 0.0
    fixes: dict[str, float] = field(default_factory=dict)
    variables: dict[str, float] = field(default_factory=dict)

    @property
    def total_revenus(self) -> float:
        return sum(self.revenus.values())

    @property
    def dispo(self) -> int:
        return jours(self.mois) * self.nb_logements

    @property
    def occupation(self) -> float:
        return 100 * self.nuits / self.dispo

    @property
    def prix_nuit(self) -> float | None:
        return self.revenu_nuits / self.nuits if self.nuits else None

    @property
    def revpar(self) -> float:
        return self.revenu_nuits / self.dispo

    @property
    def duree_moyenne(self) -> float | None:
        return self.nuits_sejours / self.sejours if self.sejours else None

    @property
    def delai_moyen(self) -> float | None:
        return sum(self.delais) / len(self.delais) if self.delais else None

    @property
    def total_fixes(self) -> float:
        return sum(self.fixes.values())

    @property
    def total_variables(self) -> float:
        return self.commission + self.blanchisserie + self.menage + sum(self.variables.values())

    @property
    def total_depenses(self) -> float:
        return self.total_fixes + self.total_variables

    @property
    def net(self) -> float:
        return self.total_revenus - self.total_depenses


def colonne(resas: list[Resa], mois: Mois, postes: list[Poste] | None, nb_logements: int) -> Colonne:
    c = Colonne(mois, nb_logements)
    debut = date(mois[0], mois[1], 1)
    fin = date(mois[0], mois[1], jours(mois))
    for r in resas:
        if r.annule:
            continue
        if r.encaissement == mois:
            c.revenus[r.canal] += r.montant
            c.commission += r.commission
        par_nuit = r.montant / r.nuits
        for i in range(r.nuits):
            if debut <= r.arrivee + timedelta(days=i) <= fin:
                c.nuits += 1
                c.nuits_canal[r.canal] += 1
                c.revenu_nuits += par_nuit
        if debut <= r.arrivee <= fin:
            c.sejours += 1
            c.nuits_sejours += r.nuits
            if r.reserve_le and r.reserve_le <= r.arrivee:
                c.delais.append((r.arrivee - r.reserve_le).days)
        if debut <= r.depart <= fin:
            c.departs += 1
            c.menage += TARIF_MENAGE
            c.blanchisserie += tarif_blanchisserie(r.logement, r.depart)
    for p in postes or []:
        (c.fixes if p.type == "fixe" else c.variables)[p.nom] = p.montants[mois[1] - 1]
    return c


@dataclass
class Rapport:
    mois: Mois                         # mois du rapport (dernier mois complet)
    colonnes: list[Colonne]            # janvier → mois du rapport
    an_dernier: Colonne                # même mois, année précédente (revenus et activité seulement)
    an_dernier_cumul: float            # revenus encaissés janvier → même mois, année précédente
    par_logement: list[tuple[str, Colonne]]
    postes: list[Poste] | None         # None : calendrier des charges absent
    nb_resas: int

    @property
    def courant(self) -> Colonne:
        return self.colonnes[-1]

    @property
    def tresorerie(self) -> list[float]:
        cumul, t = 0.0, []
        for c in self.colonnes:
            cumul += c.net
            t.append(cumul)
        return t


def calculer(bruts: list[dict], mois: Mois, postes: list[Poste] | None,
             logements: tuple[Logement, ...] = LOGEMENTS) -> Rapport:
    resas = [r for r in (normaliser(b, logements) for b in bruts) if r]
    n = len(logements)
    colonnes = [colonne(resas, (mois[0], m), postes, n) for m in range(1, mois[1] + 1)]
    ly = (mois[0] - 1, mois[1])
    an_dernier = colonne(resas, ly, None, n)
    cumul_ly = sum(colonne(resas, (ly[0], m), None, n).total_revenus for m in range(1, ly[1] + 1))
    par_logement = [(l.nom, colonne([r for r in resas if r.logement == l.slug], mois, None, 1))
                    for l in logements]
    return Rapport(mois, colonnes, an_dernier, cumul_ly, par_logement, postes, len(resas))


def periode_a_charger(mois: Mois) -> tuple[date, date]:
    """Arrivées utiles : depuis décembre N-2 (Booking versé en janvier N-1, séjours à cheval)
    jusqu'à la fin du mois du rapport."""
    return date(mois[0] - 2, 12, 1) - timedelta(days=31), date(mois[0], mois[1], jours(mois))
