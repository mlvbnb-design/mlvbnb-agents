"""Journal d'exécution par agent : une ligne JSON par événement, rotation, aucune donnée personnelle.

Règle : on n'y écrit que des identifiants, dates, compteurs et codes d'alerte,
jamais un nom, un e-mail, un téléphone, un contenu de message ou un secret.
"""
from __future__ import annotations

import json
import logging
from logging.handlers import RotatingFileHandler

from .config import dossier_logs
from .timeutil import maintenant


def journal(agent: str) -> logging.Logger:
    logger = logging.getLogger(f"mlvbnb.{agent}")
    if not logger.handlers:
        h = RotatingFileHandler(dossier_logs() / f"{agent}.log", maxBytes=1_000_000,
                                backupCount=5, encoding="utf-8")
        h.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(h)
        logger.setLevel(logging.INFO)
        logger.propagate = False
    return logger


def evenement(agent: str, nom: str, **champs) -> None:
    ligne = {"t": maintenant().isoformat(timespec="seconds"), "evt": nom, **champs}
    journal(agent).info(json.dumps(ligne, ensure_ascii=False, default=str))
