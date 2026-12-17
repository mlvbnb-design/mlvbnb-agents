"""Agent rapport financier : le 1er de chaque mois à 9h, rapport du mois écoulé.
HTML dans reports/ + brouillon Gmail à Rom + résumé Telegram. Lecture seule, jamais d'envoi."""
from __future__ import annotations

from datetime import date

from common.config import PROJECT_ROOT, env
from common.db import Etat
from common.logs import evenement
from common.timeutil import maintenant
from data.pricelabs import PriceLabs
from . import calcul, charges, render


def mois_ecoule(jour: date) -> calcul.Mois:
    return calcul.precedent((jour.year, jour.month))


def executer(dry_run: bool, mois: calcul.Mois | None = None, client: PriceLabs | None = None,
             etat: Etat | None = None, gmail=None, dossier_charges=None) -> tuple[calcul.Rapport, str]:
    mois = mois or mois_ecoule(maintenant().date())
    client = client or PriceLabs(env("PRICELABS_API_KEY", obligatoire=True))
    postes = charges.lire(mois[0], dossier_charges)
    du, au = calcul.periode_a_charger(mois)
    rapport = calcul.calculer(client.reservations(du.isoformat(), au.isoformat()), mois, postes)
    page = render.html(rapport)
    cle = f"{mois[0]}-{mois[1]:02d}"
    evenement("finances", "rapport", dry_run=dry_run, mois=cle, reservations=rapport.nb_resas,
              charges=postes is not None, requetes_pricelabs=client.nb_requetes)
    if dry_run:
        return rapport, page
    dossier = PROJECT_ROOT / "reports"
    dossier.mkdir(exist_ok=True)
    (dossier / f"finances-{cle}.html").write_text(page, encoding="utf-8")
    if gmail is None:
        from menage.agent import gmail_depuis_env
        gmail = gmail_depuis_env()
    gmail.creer_brouillon(env("RAPPORT_DESTINATAIRE_EMAIL", "mlvbnb@gmail.com"), render.objet(rapport),
                          render.texte(rapport), html=page)
    etat = etat or Etat()
    etat.ecrire("finances.dernier_rapport", cle)
    evenement("finances", "brouillon_cree", mois=cle)
    return rapport, page
