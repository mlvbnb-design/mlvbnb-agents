"""Mise en forme du rapport financier : HTML (compatible Gmail, styles en ligne), texte, Telegram.
Structure calquée sur le tableau 2025 de Rom."""
from __future__ import annotations

from html import escape

from common.timeutil import MOIS
from .calcul import CANAUX, TARIF_MENAGE, BLANCHISSERIE, Colonne, Rapport

MOIS_TITRE = [m.capitalize() for m in MOIS]
TD = 'style="padding:3px 6px;border-bottom:1px solid #e3e3e3;text-align:right;white-space:nowrap"'
TDG = 'style="padding:3px 6px;border-bottom:1px solid #e3e3e3;text-align:left;white-space:nowrap"'
TH = 'style="padding:4px 6px;border-bottom:2px solid #333;text-align:right;font-weight:600"'
GRAS = "font-weight:600;background:#f4f4f4"


def euros(x: float | None, signe: bool = False) -> str:
    if x is None:
        return "n/d"
    t = f"{x:+,.0f} €" if signe else f"{x:,.0f} €"
    return t.replace(",", " ").replace("-", "−")


def pct(x: float | None) -> str:
    return "n/d" if x is None else f"{x:.0f} %"


def nombre(x: float | None, dec: int = 1) -> str:
    return "n/d" if x is None else f"{x:.{dec}f}".replace(".", ",")


def entier(x: float | None) -> str:
    return "n/d" if x is None else f"{x:.0f}"


def nom_mois(m) -> str:
    return f"{MOIS[m[1] - 1]} {m[0]}"


def objet(r: Rapport) -> str:
    return f"Rapport financier MLVBNB : {nom_mois(r.mois)}"


def _ecart(a: float, b: float) -> str:
    if not b:
        return ""
    return f" ({(a - b) / b * 100:+.0f} % vs {euros(b)})".replace("-", "−")


def _ligne(libelle: str, valeurs: list[str], total: str = "", moyen: str = "", style: str = "") -> str:
    st = f' style="{style}"' if style else ""
    cases = "".join(f"<td {TD}>{v}</td>" for v in [*valeurs, total, moyen])
    return f"<tr{st}><td {TDG}>{escape(libelle)}</td>{cases}</tr>"


def _serie(r: Rapport, f, fmt=euros, total=True, moyenne=True) -> tuple[list[str], str, str]:
    v = [f(c) for c in r.colonnes]
    nums = [x for x in v if x is not None]
    t = fmt(sum(nums)) if total and nums else ""
    m = fmt(sum(nums) / len(nums)) if moyenne and nums else ""
    return [fmt(x) for x in v], t, m


def _tableau(r: Rapport) -> str:
    entete = "".join(f"<th {TH}>{MOIS_TITRE[c.mois[1] - 1][:4]}.</th>" for c in r.colonnes)
    h = [f'<table style="border-collapse:collapse;font-size:12px;margin:6px 0 4px">'
         f"<tr><th {TH.replace('right', 'left')}></th>{entete}<th {TH}>Total</th><th {TH}>Moyen</th></tr>"]

    def ligne(lib, f, fmt=euros, total=True, moyenne=True, style=""):
        v, t, m = _serie(r, f, fmt, total, moyenne)
        h.append(_ligne(lib, v, t, m, style))

    def section(titre):
        h.append(f'<tr><td colspan="{len(r.colonnes) + 3}" style="padding:10px 6px 3px;font-weight:700;'
                 f'font-size:13px;border-bottom:1px solid #999">{escape(titre)}</td></tr>')

    section("Synthèse")
    ligne("Total revenus", lambda c: c.total_revenus, style=GRAS)
    ligne("Total dépenses", lambda c: c.total_depenses, style=GRAS)
    ligne("NET (revenus − dépenses)", lambda c: c.net, style=GRAS)
    tres = r.tresorerie
    h.append(_ligne("Trésorerie cumulée depuis janvier", [euros(x) for x in tres]))
    ligne("% occupation", lambda c: c.occupation, pct, total=False)
    for canal in CANAUX:
        if any(c.nuits_canal[canal] for c in r.colonnes):
            ligne(f"Nuits {canal}", lambda c, k=canal: c.nuits_canal[k], entier)
    ligne("Nuits louées", lambda c: c.nuits, entier)
    ligne("Prix moyen par nuit (ménage inclus)", lambda c: c.prix_nuit, total=False)
    ligne("RevPAR", lambda c: c.revpar, total=False)
    ligne("Nombre de séjours (arrivées)", lambda c: c.sejours, entier)
    ligne("Durée moyenne (nuits)", lambda c: c.duree_moyenne, nombre, total=False)
    ligne("Réservé en moyenne (jours avant l'arrivée)", lambda c: c.delai_moyen, entier, total=False)

    section("Revenus (au mois d'encaissement)")
    for canal in CANAUX:
        ligne(canal, lambda c, k=canal: c.revenus[k])
    ligne("TOTAL", lambda c: c.total_revenus, style=GRAS)

    section("Dépenses courantes")
    if r.postes is None:
        h.append(_ligne("Calendrier des charges absent", ["n/d"] * len(r.colonnes)))
    for nom in r.courant.fixes:
        ligne(nom, lambda c, k=nom: c.fixes.get(k, 0.0))
    ligne("TOTAL", lambda c: c.total_fixes, style=GRAS)

    section("Dépenses variables")
    ligne("Commission (Airbnb, Booking)", lambda c: c.commission)
    ligne("Ménage (estimé)", lambda c: c.menage)
    ligne("Blanchisserie (estimé)", lambda c: c.blanchisserie)
    for nom in r.courant.variables:
        ligne(nom, lambda c, k=nom: c.variables.get(k, 0.0))
    ligne("TOTAL", lambda c: c.total_variables, style=GRAS)
    h.append("</table>")
    return "\n".join(h)


def _par_logement(r: Rapport) -> str:
    h = [f'<table style="border-collapse:collapse;font-size:13px;margin:6px 0">'
         f"<tr><th {TH.replace('right', 'left')}>Logement</th><th {TH}>Encaissé</th><th {TH}>Nuits</th>"
         f"<th {TH}>Occupation</th><th {TH}>Prix moyen / nuit</th><th {TH}>Départs</th>"
         f"<th {TH}>Ménage + linge</th></tr>"]
    for nom, c in r.par_logement:
        h.append(f"<tr><td {TDG}>{escape(nom)}</td><td {TD}>{euros(c.total_revenus)}</td><td {TD}>{c.nuits}</td>"
                 f"<td {TD}>{pct(c.occupation)}</td><td {TD}>{euros(c.prix_nuit)}</td><td {TD}>{c.departs}</td>"
                 f"<td {TD}>{euros(c.menage + c.blanchisserie)}</td></tr>")
    h.append("</table>")
    return "\n".join(h)


def points_cles(r: Rapport) -> list[str]:
    c, ly = r.courant, r.an_dernier
    cumul = sum(x.total_revenus for x in r.colonnes)
    p = [f"Revenus encaissés : {euros(c.total_revenus)}{_ecart(c.total_revenus, ly.total_revenus)}.",
         f"Dépenses : {euros(c.total_depenses)}, dont {euros(c.commission)} de commissions et "
         f"{euros(c.menage + c.blanchisserie)} de ménage et linge (estimés).",
         f"Résultat du mois : {euros(c.net, signe=True)} ; trésorerie cumulée depuis janvier : "
         f"{euros(r.tresorerie[-1], signe=True)}.",
         f"Occupation : {pct(c.occupation)} (même mois l'an dernier : {pct(ly.occupation)}), "
         f"prix moyen par nuit {euros(c.prix_nuit)} (l'an dernier : {euros(ly.prix_nuit)}).",
         f"Revenus encaissés depuis janvier : {euros(cumul)}{_ecart(cumul, r.an_dernier_cumul)}."]
    if r.postes is None:
        p.insert(0, f"⚠️ Calendrier des charges {r.mois[0]} absent (finances/charges-{r.mois[0]}.csv) : "
                    "dépenses fixes non comptées.")
    return p


def _blanchisserie_txt() -> str:
    actuel = BLANCHISSERIE[0][1]
    return (f"{euros(actuel['le-petit-magny'])} (Petit Magny) et {euros(actuel['le-moulin-haut'])} (Moulin Haut) "
            f"par départ depuis le {BLANCHISSERIE[0][0].strftime('%d/%m/%Y')}, "
            f"{euros(BLANCHISSERIE[1][1]['le-petit-magny'])} avant (moyenne 2025)")


def html(r: Rapport) -> str:
    points = "".join(f"<li style='margin:3px 0'>{escape(x)}</li>" for x in points_cles(r))
    corps = [
        '<div style="font-family:Arial,Helvetica,sans-serif;color:#222;max-width:1100px">',
        f'<h1 style="font-size:20px;margin:0 0 6px">{escape(objet(r))}</h1>',
        f'<p style="font-size:13px;color:#555;margin:0 0 10px">Calculé à partir de {r.nb_resas} réservations '
        f"PriceLabs et de votre calendrier des charges. Rapport en lecture seule : rien n'est payé ni modifié.</p>",
        '<h2 style="font-size:17px;margin:12px 0 4px">Points clés du mois</h2>',
        f'<ul style="font-size:14px;margin:0 0 8px 18px;padding:0">{points}</ul>',
        f'<h2 style="font-size:17px;margin:16px 0 4px">Par logement ({escape(nom_mois(r.mois))})</h2>',
        _par_logement(r),
        f'<h2 style="font-size:17px;margin:16px 0 4px">Année {r.mois[0]}</h2>',
        _tableau(r),
        '<h2 style="font-size:17px;margin:18px 0 4px">Méthode</h2>',
        '<p style="font-size:12px;color:#555;margin:0">'
        "Revenus = montant payé par le voyageur, ménage inclus, compté au mois où l'argent arrive : "
        "Airbnb et réservations directes au mois d'arrivée, Booking.com le mois suivant. "
        "Commissions : au même mois que le revenu. Réservations annulées : non comptées (une annulation "
        "payée quand même n'apparaît donc pas). "
        f"Ménage estimé à {euros(TARIF_MENAGE)} par départ ; blanchisserie estimée à {_blanchisserie_txt()}. "
        "Dépenses courantes et autres dépenses variables : votre fichier finances/charges-AAAA.csv. "
        "Occupation, prix moyen par nuit et RevPAR : nuits réellement passées dans le mois.</p>",
        "</div>",
    ]
    return "<!DOCTYPE html>\n<html lang='fr'><head><meta charset='utf-8'><title>" + escape(objet(r)) \
        + "</title></head><body>\n" + "\n".join(corps) + "\n</body></html>\n"


def texte(r: Rapport) -> str:
    l = [objet(r), "", "POINTS CLÉS"] + [f"- {x}" for x in points_cles(r)] + ["", "PAR LOGEMENT"]
    for nom, c in r.par_logement:
        l.append(f"- {nom} : encaissé {euros(c.total_revenus)}, {c.nuits} nuits ({pct(c.occupation)}), "
                 f"{c.departs} départs")
    l += ["", "Le tableau complet de l'année est dans la partie HTML de ce message."]
    return "\n".join(l)


def resume_telegram(r: Rapport) -> str:
    return "\n".join([f"💶 Rapport financier : {nom_mois(r.mois)}", *[f"• {x}" for x in points_cles(r)]])
