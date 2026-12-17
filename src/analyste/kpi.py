"""Calcul des indicateurs (fonctions pures, testées sans réseau).

Conventions :
- une fenêtre est un intervalle de NUITS [debut, fin] inclus ;
- l'an dernier = même fenêtre décalée de 364 jours (même jour de semaine) ;
- passé : chiffres réalisés ; futur : réservé à ce jour, comparé au « même jour l'an dernier »
  (STLY : réservé à J-364 pour la période J-364 et suivantes) ;
- revenu = `rental_revenue` PriceLabs (hors ménage), réparti également sur les nuits du séjour ;
- ADR = revenu / nuits vendues ; RevPAR = revenu / nuits de la fenêtre.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

DECALAGE_AN = 364


@dataclass(frozen=True)
class Sejour:
    listing_id: str
    arrivee: date
    nuits: int
    revenu: float | None
    annule: bool
    reserve_le: date | None
    annule_le: date | None          # None : pas annulé, ou date inconnue (1970 chez PriceLabs)
    canal: str

    def dates_nuits(self):
        return (self.arrivee + timedelta(days=i) for i in range(self.nuits))


def _jour(texte) -> date | None:
    if not texte:
        return None
    try:
        j = datetime.fromisoformat(str(texte).replace("Z", "+00:00")).date()
    except ValueError:
        return None
    return None if j.year < 2000 else j


def _nombre(texte) -> float | None:
    try:
        return float(str(texte).replace(",", "."))
    except (TypeError, ValueError):
        return None


def normaliser(brut: dict) -> Sejour | None:
    """Ne garde que les champs utiles : ni nom de voyageur ni code de confirmation."""
    arrivee, nuits = _jour(brut.get("check_in")), brut.get("no_of_days")
    if arrivee is None or not isinstance(nuits, int) or nuits <= 0:
        return None
    return Sejour(listing_id=str(brut.get("listing_id")), arrivee=arrivee, nuits=nuits,
                  revenu=_nombre(brut.get("rental_revenue")),
                  annule=brut.get("booking_status") == "cancelled",
                  reserve_le=_jour(brut.get("booked_date")), annule_le=_jour(brut.get("cancelled_on")),
                  canal=str(brut.get("booking_channel") or "?"))


@dataclass(frozen=True)
class Fenetre:
    cle: str
    libelle: str
    debut: date
    fin: date
    futur: bool

    @property
    def jours(self) -> int:
        return (self.fin - self.debut).days + 1

    def an_dernier(self) -> "Fenetre":
        d = timedelta(days=DECALAGE_AN)
        return Fenetre(self.cle, self.libelle, self.debut - d, self.fin - d, self.futur)


def fenetres(jour: date) -> list[Fenetre]:
    v = lambda n: jour - timedelta(days=n)
    f = lambda n: jour + timedelta(days=n)
    return [Fenetre("p7", "7 derniers jours", v(7), v(1), False),
            Fenetre("p30", "30 derniers jours", v(30), v(1), False),
            Fenetre("f30", "30 prochains jours", jour, f(29), True),
            Fenetre("f90", "90 prochains jours", jour, f(89), True)]


@dataclass
class Mesure:
    nuits_vendues: int = 0
    revenu: float = 0.0
    nuits_fenetre: int = 0

    @property
    def occupation(self) -> float | None:
        return 100 * self.nuits_vendues / self.nuits_fenetre if self.nuits_fenetre else None

    @property
    def adr(self) -> float | None:
        return self.revenu / self.nuits_vendues if self.nuits_vendues else None

    @property
    def revpar(self) -> float | None:
        return self.revenu / self.nuits_fenetre if self.nuits_fenetre else None

    def __add__(self, o: "Mesure") -> "Mesure":
        return Mesure(self.nuits_vendues + o.nuits_vendues, self.revenu + o.revenu,
                      self.nuits_fenetre + o.nuits_fenetre)


def _compte(s: Sejour, reference: date | None) -> bool:
    """Le séjour compte-t-il ? Sans référence : non annulé. Avec référence (STLY) : réservé
    avant la référence et pas encore annulé à cette date."""
    if reference is None:
        return not s.annule
    if s.reserve_le is None or s.reserve_le >= reference:
        return False
    if not s.annule:
        return True
    return s.annule_le is not None and s.annule_le >= reference


def mesurer(sejours: list[Sejour], listing_id: str, f: Fenetre, reference: date | None = None) -> Mesure:
    m = Mesure(nuits_fenetre=f.jours)
    for s in sejours:
        if s.listing_id != listing_id or not _compte(s, reference):
            continue
        par_nuit = (s.revenu or 0.0) / s.nuits
        for n in s.dates_nuits():
            if f.debut <= n <= f.fin:
                m.nuits_vendues += 1
                m.revenu += par_nuit
    return m


def debut_activite(sejours: list[Sejour], listing_id: str) -> date | None:
    return min((s.arrivee for s in sejours if s.listing_id == listing_id and not s.annule), default=None)


# ---------- marché (PriceLabs neighborhood_data) ----------
def serie_marche(voisinage: dict, libelle: str, categorie: str | None,
                 bloc: str = "Future Occ/New/Canc") -> dict[date, float]:
    """Série quotidienne d'un indicateur du marché ; catégorie None = moyenne pondérée."""
    b = (voisinage or {}).get(bloc) or {}
    libelles = b.get("Labels") or []
    if libelle not in libelles:
        return {}
    i = libelles.index(libelle)
    i_poids = libelles.index("Total_Available_Listings") if "Total_Available_Listings" in libelles else None
    cats = b.get("Category") or {}
    choisies = [categorie] if categorie is not None else list(cats)
    somme: dict[date, float] = {}
    poids: dict[date, float] = {}

    def serie(c, j):
        y = c["Y_values"][j]
        return y[0] if y and isinstance(y[0], list) else y

    for cle in choisies:
        c = cats.get(cle)
        if not c:
            continue
        valeurs = serie(c, i)
        p = serie(c, i_poids) if (i_poids is not None and categorie is None) else None
        for k, x in enumerate(c.get("X_values") or []):
            if k >= len(valeurs) or not isinstance(valeurs[k], (int, float)):
                continue
            w = p[k] if p and k < len(p) and isinstance(p[k], (int, float)) else 1.0
            jour = _jour(x)
            if jour is None or w <= 0:
                continue
            somme[jour] = somme.get(jour, 0.0) + valeurs[k] * w
            poids[jour] = poids.get(jour, 0.0) + w
    return {j: somme[j] / poids[j] for j in somme}


def moyenne(serie: dict[date, float], f: Fenetre, couverture_min: float = 0.8) -> float | None:
    v = [serie[f.debut + timedelta(days=k)] for k in range(f.jours)
         if f.debut + timedelta(days=k) in serie]
    return sum(v) / len(v) if v and len(v) >= couverture_min * f.jours else None


def annonces_utilisees(voisinage: dict, categorie: str | None) -> int | None:
    cats = ((voisinage or {}).get("Future Occ/New/Canc") or {}).get("Category") or {}
    if categorie is not None:
        return (cats.get(categorie) or {}).get("Listings Used")
    return (voisinage or {}).get("Listings Used")


# ---------- rythme et annulations ----------
@dataclass
class Rythme:
    reservations: int = 0
    nuits: int = 0
    revenu: float = 0.0


def rythme(sejours: list[Sejour], listing_id: str | None, debut: date, fin: date) -> Rythme:
    """Réservations prises entre debut et fin inclus (annulées ensuite comprises)."""
    r = Rythme()
    for s in sejours:
        if (listing_id is None or s.listing_id == listing_id) and s.reserve_le and debut <= s.reserve_le <= fin:
            r.reservations += 1
            r.nuits += s.nuits
            r.revenu += s.revenu or 0.0
    return r


def annulations(sejours: list[Sejour], listing_id: str | None, debut: date, fin: date) -> Rythme:
    r = Rythme()
    for s in sejours:
        if (s.annule and (listing_id is None or s.listing_id == listing_id)
                and s.annule_le and debut <= s.annule_le <= fin):
            r.reservations += 1
            r.nuits += s.nuits
            r.revenu += s.revenu or 0.0
    return r


# ---------- assemblage ----------
@dataclass
class Ligne:
    fenetre: Fenetre
    nous: Mesure
    an_dernier: Mesure | None           # réalisé (passé) ou STLY (futur) ; None si pas encore en activité
    marche: float | None
    marche_an_dernier: float | None


@dataclass
class Bloc:
    nom: str
    lignes: list[Ligne]
    rythme: Rythme
    rythme_an_dernier: Rythme | None
    annulations: Rythme
    annonces_marche: int | None = None
    categorie_marche: str | None = None
    prix_median_marche_30: float | None = None
    debut: date | None = None


@dataclass
class Rapport:
    jour: date
    blocs: list[Bloc]
    consolide: Bloc
    constats: list[str] = field(default_factory=list)
    claude: dict = field(default_factory=dict)
    nb_sejours: int = 0


def calculer_bloc(nom: str, listing_id: str, sejours: list[Sejour], voisinage: dict,
                  categorie: str | None, jour: date) -> Bloc:
    debut = debut_activite(sejours, listing_id)
    occ = serie_marche(voisinage, "Occupancy", categorie)
    occ_ly = serie_marche(voisinage, "Occupancy_LY", categorie)
    occ_stly = serie_marche(voisinage, "Occupancy_STLY", categorie)
    lignes = []
    for f in fenetres(jour):
        ly = f.an_dernier()
        actif_ly = debut is not None and debut <= ly.debut
        an_dernier = (mesurer(sejours, listing_id, ly, reference=jour - timedelta(days=DECALAGE_AN))
                      if f.futur else mesurer(sejours, listing_id, ly)) if actif_ly else None
        lignes.append(Ligne(f, mesurer(sejours, listing_id, f), an_dernier,
                            moyenne(occ, f), moyenne(occ_stly if f.futur else occ_ly, f)))
    s7 = (jour - timedelta(days=7), jour - timedelta(days=1))
    d = timedelta(days=DECALAGE_AN)
    actif_ly = debut is not None and debut <= s7[0] - d
    # Un prix médian n'a de sens qu'à taille égale : pas de comparaison de prix « toutes tailles ».
    prix = {} if categorie is None else (
        serie_marche(voisinage, "Median Booked Price", categorie, bloc="Future Percentile Prices")
        or serie_marche(voisinage, "50th Percentile", categorie, bloc="Future Percentile Prices"))
    return Bloc(nom, lignes, rythme(sejours, listing_id, *s7),
                rythme(sejours, listing_id, s7[0] - d, s7[1] - d) if actif_ly else None,
                annulations(sejours, listing_id, *s7),
                annonces_utilisees(voisinage, categorie), categorie,
                moyenne(prix, fenetres(jour)[2]), debut)


def consolider(blocs: list[Bloc]) -> Bloc:
    lignes = []
    for k, l0 in enumerate(blocs[0].lignes):
        ls = [b.lignes[k] for b in blocs]
        nous = sum((l.nous for l in ls), Mesure())
        ly = sum((l.an_dernier for l in ls), Mesure()) if all(l.an_dernier for l in ls) else None
        m = [l.marche for l in ls if l.marche is not None]
        mly = [l.marche_an_dernier for l in ls if l.marche_an_dernier is not None]
        lignes.append(Ligne(l0.fenetre, nous, ly, sum(m) / len(m) if len(m) == len(ls) else None,
                            sum(mly) / len(mly) if len(mly) == len(ls) else None))

    def total(rs):
        return Rythme(sum(r.reservations for r in rs), sum(r.nuits for r in rs), sum(r.revenu for r in rs))

    rly = [b.rythme_an_dernier for b in blocs]
    return Bloc("Les deux logements", lignes, total([b.rythme for b in blocs]),
                total(rly) if all(rly) else None, total([b.annulations for b in blocs]))


# ---------- constats (règles déterministes : aucun chiffre inventé) ----------
def pct(x: float | None) -> str:
    return "n/d" if x is None else f"{x:.0f} %"


def euros(x: float | None) -> str:
    return "n/d" if x is None else f"{x:,.0f} €".replace(",", " ")


def constats(blocs: list[Bloc], consolide: Bloc, maximum: int = 3) -> list[str]:
    candidats: list[tuple[float, str]] = []
    for b in blocs:
        f30 = next(l for l in b.lignes if l.fenetre.cle == "f30")
        f90 = next(l for l in b.lignes if l.fenetre.cle == "f90")
        occ, mar = f30.nous.occupation, f30.marche
        if occ is not None and mar is not None:
            ecart = occ - mar
            prix = b.prix_median_marche_30
            if ecart >= 20:
                adr = f30.nous.adr
                txt = (f"{b.nom} : {pct(occ)} d'occupation sur les 30 prochains jours contre {pct(mar)} "
                       f"pour le marché (PriceLabs)")
                if adr is not None and prix is not None:
                    txt += f", avec un ADR de {euros(adr)} contre {euros(prix)} de prix médian réservé sur le marché"
                candidats.append((ecart, txt + ". Les prix sont-ils trop bas ?"))
            elif ecart <= -10:
                candidats.append((-ecart * 1.5, f"{b.nom} : {pct(occ)} d'occupation sur les 30 prochains jours "
                                  f"contre {pct(mar)} pour le marché (PriceLabs). Faut-il baisser les prix "
                                  f"des dates encore libres ?"))
        if f90.an_dernier and f90.nous.occupation is not None and f90.an_dernier.occupation is not None:
            d = f90.nous.occupation - f90.an_dernier.occupation
            if abs(d) >= 15:
                sens = "en avance" if d > 0 else "en retard"
                q = " Les prix sont-ils assez hauts ?" if d > 0 else " Faut-il relancer les réservations ?"
                candidats.append((abs(d) * 0.8, f"{b.nom} : {pct(f90.nous.occupation)} réservé sur les 90 "
                                  f"prochains jours contre {pct(f90.an_dernier.occupation)} à la même date l'an "
                                  f"dernier : {sens} de {abs(d):.0f} points.{q}"))
    c = consolide
    if c.rythme_an_dernier and c.rythme_an_dernier.reservations >= 2 \
            and c.rythme.reservations <= 0.5 * c.rythme_an_dernier.reservations:
        candidats.append((30, f"Rythme : {c.rythme.reservations} réservation(s) prise(s) ces 7 derniers jours "
                          f"contre {c.rythme_an_dernier.reservations} sur la même semaine l'an dernier "
                          f"(les deux logements, PriceLabs)."))
    if c.annulations.reservations >= 2:
        candidats.append((20 + c.annulations.reservations, f"Annulations : {c.annulations.reservations} cette "
                          f"semaine, soit {c.annulations.nuits} nuits et {euros(c.annulations.revenu)} de revenu "
                          f"perdu (PriceLabs). Les dates libérées sont-elles bien remises en vente ?"))
    return [t for _, t in sorted(candidats, key=lambda x: -x[0])[:maximum]]
