"""Lecture du calendrier des charges saisi par Rom : finances/charges-AAAA.csv.

Format (ouvrable dans Excel) : séparateur « ; », une ligne par poste,
colonnes Poste ; Type (fixe | variable) ; Janvier … Décembre. Case vide = 0.
"""
from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from pathlib import Path

from common.config import PROJECT_ROOT

DOSSIER = PROJECT_ROOT / "finances"
TYPES = ("fixe", "variable")


class ChargesErreur(ValueError):
    pass


@dataclass(frozen=True)
class Poste:
    nom: str
    type: str                 # « fixe » ou « variable »
    montants: tuple[float, ...]   # 12 mois


def chemin(annee: int, dossier: Path | None = None) -> Path:
    return (dossier or DOSSIER) / f"charges-{annee}.csv"


def _texte(brut: bytes) -> str:
    try:
        return brut.decode("utf-8-sig")
    except UnicodeDecodeError:
        return brut.decode("cp1252")      # Excel « CSV (séparateur : point-virgule) » sous Windows


def _montant(case: str, poste: str, mois: int) -> float:
    t = re.sub(r"[\s  €]", "", case or "").replace(",", ".")
    if t in ("", "-"):
        return 0.0
    try:
        return float(t)
    except ValueError:
        raise ChargesErreur(f"montant illisible « {case} » pour « {poste} », mois {mois}") from None


def lire(annee: int, dossier: Path | None = None) -> list[Poste] | None:
    """Postes de l'année, ou None si le fichier n'existe pas encore."""
    f = chemin(annee, dossier)
    if not f.exists():
        return None
    lignes = list(csv.reader(io.StringIO(_texte(f.read_bytes())), delimiter=";"))
    if not lignes or len(lignes[0]) < 14 or lignes[0][0].strip().lower() != "poste":
        raise ChargesErreur(f"{f.name} : en-tête attendu « Poste;Type;Janvier;…;Décembre »")
    postes = []
    for n, l in enumerate(lignes[1:], start=2):
        if not any(c.strip() for c in l):
            continue
        nom, typ = l[0].strip(), (l[1].strip().lower() if len(l) > 1 else "")
        if typ not in TYPES:
            raise ChargesErreur(f"{f.name}, ligne {n} : type « {typ} » (attendu : fixe ou variable)")
        cases = (l[2:14] + [""] * 12)[:12]
        postes.append(Poste(nom, typ, tuple(_montant(c, nom, m) for m, c in enumerate(cases, 1))))
    return postes
