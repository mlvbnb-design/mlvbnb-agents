"""Sauvegarde quotidienne chiffrée vers Google Drive.

Contenu : .env, fiches logement (knowledge/), base d'état (copie cohérente via l'API de
sauvegarde SQLite) et rapports. Chiffrement `age` avec la CLÉ PUBLIQUE seule : le serveur peut
chiffrer mais pas déchiffrer ; la clé secrète est chez Rom (gestionnaire de mots de passe),
ni sur le serveur ni sur Drive.
"""
from __future__ import annotations

import io
import sqlite3
import subprocess
import tarfile
import tempfile
from datetime import date
from pathlib import Path

from common.config import PROJECT_ROOT, dossier_etat, env
from common.logs import evenement

DOSSIER_DRIVE = "MLVBNB-sauvegardes"
CONSERVER = 30


class SauvegardeErreur(RuntimeError):
    pass


def creer_archive(racine: Path = PROJECT_ROOT, etat: Path | None = None) -> bytes:
    etat = etat or dossier_etat()
    tampon = io.BytesIO()
    with tempfile.TemporaryDirectory() as tmp, tarfile.open(fileobj=tampon, mode="w:gz") as tar:
        for nom in (".env",):
            if (racine / nom).exists():
                tar.add(racine / nom, arcname=nom)
        for dossier in ("knowledge", "reports"):
            if (racine / dossier).is_dir():
                tar.add(racine / dossier, arcname=dossier)
        for base in sorted(etat.glob("*.db")):
            copie = Path(tmp) / base.name
            src, dst = sqlite3.connect(base), sqlite3.connect(copie)
            try:
                src.backup(dst)
            finally:
                src.close()
                dst.close()
            tar.add(copie, arcname=f"state/{base.name}")
    return tampon.getvalue()


def chiffrer(contenu: bytes, cle_publique: str) -> bytes:
    if not cle_publique.startswith("age1"):
        raise SauvegardeErreur("Clé publique de sauvegarde absente ou invalide (run.py sauvegarde-cle)")
    r = subprocess.run(["age", "-r", cle_publique], input=contenu, capture_output=True, timeout=120)
    if r.returncode != 0 or not r.stdout:
        raise SauvegardeErreur("Échec du chiffrement age")
    return r.stdout


def executer(drive=None, jour: date | None = None, etat_kv=None) -> str:
    from common.db import Etat
    from common.timeutil import maintenant
    jour = jour or maintenant().date()
    archive = creer_archive()
    chiffre = chiffrer(archive, env("SAUVEGARDE_CLE_PUBLIQUE", "") or "")
    if drive is None:
        from data.drive import Drive
        drive = Drive(env("GMAIL_CLIENT_ID"), env("GMAIL_CLIENT_SECRET"), env("DRIVE_REFRESH_TOKEN"))
    dossier = drive.dossier(DOSSIER_DRIVE)
    nom = f"mlvbnb-{jour.isoformat()}.tar.gz.age"
    drive.deposer(nom, chiffre, dossier)
    anciens = [f for f in drive.lister(f"'{dossier}' in parents and trashed = false")
               if f["name"].startswith("mlvbnb-") and f["name"].endswith(".age")]
    for f in anciens[CONSERVER:]:
        drive.supprimer(f["id"])
    (etat_kv or Etat()).ecrire("sauvegarde.derniere", jour.isoformat())
    evenement("sauvegarde", "ok", fichier=nom, octets=len(chiffre), supprimes=max(0, len(anciens) - CONSERVER))
    return nom
