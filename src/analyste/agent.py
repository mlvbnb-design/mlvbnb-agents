"""Agent analyste KPI : chaque lundi 9h, rapport HTML dans reports/ + brouillon Gmail à Rom.
Lecture seule (PriceLabs), jamais d'envoi, jamais de modification de prix."""
from __future__ import annotations

from datetime import date, timedelta

from common.config import LOGEMENTS, PROJECT_ROOT, env
from common.db import Etat
from common.logs import evenement
from common.timeutil import maintenant
from data.pricelabs import PriceLabs
from . import kpi, render

HISTORIQUE_JOURS = 365 + 120     # l'an dernier + séjours longs à cheval
HORIZON_JOURS = 100


def usage_claude(etat: Etat, jour: date) -> dict:
    debut = (jour - timedelta(days=7)).isoformat()
    r = etat.cx.execute("SELECT COUNT(*) n, COALESCE(SUM(entree),0) e, COALESCE(SUM(sortie),0) s, "
                        "COALESCE(SUM(cache),0) c FROM claude_usage WHERE le >= ? AND le < ?",
                        (debut, jour.isoformat())).fetchone()
    return {"appels": r[0], "entree": r[1], "sortie": r[2], "cache": r[3]}


def calculer(client: PriceLabs, etat: Etat, jour: date) -> kpi.Rapport:
    bruts = client.reservations((jour - timedelta(days=HISTORIQUE_JOURS)).isoformat(),
                                (jour + timedelta(days=HORIZON_JOURS)).isoformat())
    ids = {l.pricelabs_listing_id for l in LOGEMENTS}
    sejours = [s for s in map(kpi.normaliser, bruts) if s and s.listing_id in ids]
    blocs = [kpi.calculer_bloc(l.nom, l.pricelabs_listing_id, sejours, client.voisinage(l.pricelabs_listing_id),
                               l.categorie_marche, jour) for l in LOGEMENTS]
    consolide = kpi.consolider(blocs)
    return kpi.Rapport(jour, blocs, consolide, kpi.constats(blocs, consolide), usage_claude(etat, jour),
                       len(sejours))


def executer(dry_run: bool, jour: date | None = None, client: PriceLabs | None = None,
             etat: Etat | None = None, gmail=None) -> tuple[kpi.Rapport, str]:
    jour = jour or maintenant().date()
    client = client or PriceLabs(env("PRICELABS_API_KEY", obligatoire=True))
    etat = etat or Etat()
    rapport = calculer(client, etat, jour)
    page = render.html(rapport)
    evenement("analyste", "rapport", dry_run=dry_run, jour=jour.isoformat(), sejours=rapport.nb_sejours,
              constats=len(rapport.constats), requetes_pricelabs=client.nb_requetes)
    if dry_run:
        return rapport, page
    dossier = PROJECT_ROOT / "reports"
    dossier.mkdir(exist_ok=True)
    (dossier / f"kpi-{jour.isoformat()}.html").write_text(page, encoding="utf-8")
    if gmail is None:
        from menage.agent import gmail_depuis_env
        gmail = gmail_depuis_env()
    gmail.creer_brouillon(env("RAPPORT_DESTINATAIRE_EMAIL", "mlvbnb@gmail.com"), render.objet(rapport),
                          render.texte(rapport), html=page)
    etat.ecrire("analyste.dernier_rapport", jour.isoformat())
    etat.ecrire("analyste.dernier_resume", render.resume_telegram(rapport))
    evenement("analyste", "brouillon_cree", jour=jour.isoformat())
    return rapport, page
