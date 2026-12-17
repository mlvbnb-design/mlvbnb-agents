"""Dates au fuseau Europe/Paris et formats français."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Paris")

JOURS_COURTS = ("lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim.")
JOURS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
MOIS_COURTS = ("janv.", "févr.", "mars", "avr.", "mai", "juin",
               "juil.", "août", "sept.", "oct.", "nov.", "déc.")
MOIS = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet",
        "août", "septembre", "octobre", "novembre", "décembre")


def maintenant() -> datetime:
    return datetime.now(TZ)


def aujourdhui() -> date:
    return maintenant().date()


def semaine_suivante(jour: date) -> tuple[date, date]:
    """Lundi et dimanche de la semaine qui suit celle de `jour`."""
    lundi = jour - timedelta(days=jour.weekday()) + timedelta(days=7)
    return lundi, lundi + timedelta(days=6)


def court(d: date, avec_jour: bool = True) -> str:
    """« mer. 9 déc. » ou « 9 déc. »."""
    base = f"{d.day} {MOIS_COURTS[d.month - 1]}"
    return f"{JOURS_COURTS[d.weekday()]} {base}" if avec_jour else base


def long(d: date) -> str:
    """« mercredi 9 décembre »."""
    return f"{JOURS[d.weekday()]} {d.day} {MOIS[d.month - 1]}"
