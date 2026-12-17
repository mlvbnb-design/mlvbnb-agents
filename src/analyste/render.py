"""Mise en forme du rapport KPI : HTML simple (compatible Gmail, styles en ligne) + texte."""
from __future__ import annotations

from html import escape

from common.timeutil import court
from .kpi import Bloc, Rapport, Rythme, euros, pct

SOURCE_NOUS = "PriceLabs, réservations Beds24 (revenu hors ménage)"
TD = 'style="padding:4px 8px;border-bottom:1px solid #ddd;text-align:right"'
TDG = 'style="padding:4px 8px;border-bottom:1px solid #ddd;text-align:left"'
TH = 'style="padding:4px 8px;border-bottom:2px solid #333;text-align:right;font-weight:600"'


def objet(r: Rapport) -> str:
    return f"Rapport KPI MLVBNB : semaine du {court(r.jour, avec_jour=False)}"


def _categorie(b: Bloc) -> str:
    noms = {"0": "studios", "-1": "chambres", "1": "1 chambre"}
    if b.categorie_marche is None:
        return "toutes tailles"
    return noms.get(b.categorie_marche, f"{b.categorie_marche} chambres")


def _source_marche(b: Bloc) -> str:
    n = f"{b.annonces_marche} annonces, " if b.annonces_marche else ""
    return f"PriceLabs, annonces comparables à proximité ({n}{_categorie(b)})"


def _fen(l) -> str:
    f = l.fenetre
    return f"{f.libelle} ({court(f.debut, avec_jour=False)} → {court(f.fin, avec_jour=False)})"


def _lien_ly(l) -> str:
    return "même date l'an dernier" if l.fenetre.futur else "réalisé l'an dernier"


def _rythme(r: Rythme | None) -> str:
    if r is None:
        return "n/d"
    return f"{r.reservations} résa · {r.nuits} nuits · {euros(r.revenu)}"


def _tableau(b: Bloc) -> str:
    entetes = ["Fenêtre", "Occupation", "An dernier", "Marché", "Marché an dernier",
               "ADR", "ADR an dernier", "RevPAR", "Revenu", "Revenu an dernier"]
    h = [f'<table style="border-collapse:collapse;font-size:13px;margin:6px 0 4px">',
         "<tr>" + "".join(f"<th {TH}>{escape(e)}</th>" for e in entetes) + "</tr>"]
    for l in b.lignes:
        ly = l.an_dernier
        cellules = [pct(l.nous.occupation), pct(ly.occupation if ly else None), pct(l.marche),
                    pct(l.marche_an_dernier), euros(l.nous.adr), euros(ly.adr if ly else None),
                    euros(l.nous.revpar), euros(l.nous.revenu), euros(ly.revenu if ly else None)]
        h.append(f"<tr><td {TDG}>{escape(_fen(l))}</td>"
                 + "".join(f"<td {TD}>{escape(c)}</td>" for c in cellules) + "</tr>")
    h.append("</table>")
    return "\n".join(h)


def _bloc_html(b: Bloc) -> str:
    p = [f'<h2 style="font-size:17px;margin:22px 0 4px">{escape(b.nom)}</h2>', _tableau(b),
         '<p style="font-size:13px;margin:6px 0">'
         f"<b>Rythme</b> (réservations prises les 7 derniers jours) : {escape(_rythme(b.rythme))} ; "
         f"même semaine l'an dernier : {escape(_rythme(b.rythme_an_dernier))}.<br>"
         f"<b>Annulations</b> de la semaine écoulée : {escape(_rythme(b.annulations))}.</p>"]
    if b.prix_median_marche_30 is not None:
        p.append(f'<p style="font-size:13px;margin:4px 0">Prix médian réservé sur le marché, 30 prochains '
                 f"jours : {escape(euros(b.prix_median_marche_30))} ({escape(_source_marche(b))}).</p>")
    sources = [f"Nos chiffres : {SOURCE_NOUS}."]
    if b.annonces_marche is not None or b.categorie_marche is not None:
        sources.append(f"Marché : {_source_marche(b)}.")
    p.append(f'<p style="font-size:11px;color:#666;margin:2px 0">{escape(" ".join(sources))}</p>')
    return "\n".join(p)


def html(r: Rapport) -> str:
    constats = "".join(f"<li style='margin:4px 0'>{escape(c)}</li>" for c in r.constats) \
        or "<li>Rien de notable cette semaine.</li>"
    corps = [
        '<div style="font-family:Arial,Helvetica,sans-serif;color:#222;max-width:980px">',
        f'<h1 style="font-size:20px;margin:0 0 6px">{escape(objet(r))}</h1>',
        f'<p style="font-size:13px;color:#555;margin:0 0 12px">Calculé le {escape(court(r.jour))} à partir '
        f"de {r.nb_sejours} réservations PriceLabs. Aucune modification de prix : l'agent propose, vous "
        f"décidez.</p>",
        '<h2 style="font-size:17px;margin:12px 0 4px">Constats</h2>',
        f'<ol style="font-size:14px;margin:0 0 8px 18px;padding:0">{constats}</ol>',
        *[_bloc_html(b) for b in r.blocs],
        _bloc_html(r.consolide),
        '<h2 style="font-size:17px;margin:22px 0 4px">Méthode</h2>',
        '<p style="font-size:12px;color:#555;margin:0">'
        "Passé : nuits réalisées. Futur : nuits réservées à ce jour, comparées à ce qui était réservé "
        "à la même date l'an dernier (décalage de 364 jours, même jour de la semaine). "
        "ADR = revenu / nuits vendues ; RevPAR = revenu / nuits de la fenêtre, blocages compris. "
        "Marché du logement consolidé : moyenne des deux marchés. n/d = donnée non disponible.</p>",
    ]
    if r.claude:
        c = r.claude
        corps.append('<h2 style="font-size:17px;margin:22px 0 4px">API Claude (7 derniers jours)</h2>'
                     f'<p style="font-size:13px;margin:0">{c["appels"]} appels · {c["entree"]:,} tokens '
                     f'en entrée · {c["sortie"]:,} en sortie · {c["cache"]:,} lus en cache. Coût exact : '
                     f"console Anthropic.</p>".replace(",", " "))
    corps.append("</div>")
    return "<!DOCTYPE html>\n<html lang='fr'><head><meta charset='utf-8'><title>" + escape(objet(r)) \
        + "</title></head><body>\n" + "\n".join(corps) + "\n</body></html>\n"


def texte(r: Rapport) -> str:
    l = [objet(r), "", "CONSTATS"]
    l += [f"{i}. {c}" for i, c in enumerate(r.constats, 1)] or ["Rien de notable cette semaine."]
    for b in [*r.blocs, r.consolide]:
        l += ["", b.nom.upper()]
        for x in b.lignes:
            ly = x.an_dernier
            l.append(f"- {_fen(x)} : occupation {pct(x.nous.occupation)} ({_lien_ly(x)} "
                     f"{pct(ly.occupation if ly else None)}, marché {pct(x.marche)}), ADR {euros(x.nous.adr)}, "
                     f"RevPAR {euros(x.nous.revpar)}, revenu {euros(x.nous.revenu)}")
        l.append(f"- Rythme 7 jours : {_rythme(b.rythme)} (l'an dernier : {_rythme(b.rythme_an_dernier)})")
        l.append(f"- Annulations de la semaine : {_rythme(b.annulations)}")
    l += ["", f"Sources : {SOURCE_NOUS} ; marché : PriceLabs (annonces comparables à proximité).",
          "La version complète (tableaux) est dans la partie HTML de ce message."]
    return "\n".join(l)


def resume_telegram(r: Rapport) -> str:
    c = next(l for l in r.consolide.lignes if l.fenetre.cle == "f30")
    p = next(l for l in r.consolide.lignes if l.fenetre.cle == "p30")
    t = [f"📊 Rapport KPI du {court(r.jour, avec_jour=False)}",
         f"30 derniers jours : {pct(p.nous.occupation)} d'occupation, ADR {euros(p.nous.adr)}, "
         f"revenu {euros(p.nous.revenu)}.",
         f"30 prochains jours : {pct(c.nous.occupation)} réservé (marché {pct(c.marche)})."]
    if r.constats:
        t += ["", "Constats :"] + [f"{i}. {x}" for i, x in enumerate(r.constats, 1)]
    return "\n".join(t)
