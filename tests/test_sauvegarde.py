import io
import sqlite3
import tarfile
from datetime import date

import pytest

import sauvegarde
from common.db import Etat
from data.drive import Drive


def test_archive_contient_env_fiches_base_et_rapports(tmp_path):
    racine, etat = tmp_path / "racine", tmp_path / "etat"
    (racine / "knowledge").mkdir(parents=True)
    (racine / "reports").mkdir()
    etat.mkdir()
    (racine / ".env").write_text("CLE=valeur")
    (racine / "knowledge" / "le-petit-magny.md").write_text("fiche")
    (racine / "reports" / "kpi.html").write_text("<html>")
    with sqlite3.connect(etat / "mlvbnb.db") as cx:
        cx.execute("CREATE TABLE t(x)")
        cx.execute("INSERT INTO t VALUES (42)")
    brut = sauvegarde.creer_archive(racine, etat)
    with tarfile.open(fileobj=io.BytesIO(brut)) as tar:
        noms = set(tar.getnames())
        assert {".env", "knowledge/le-petit-magny.md", "reports/kpi.html", "state/mlvbnb.db"} <= noms
        copie = tmp_path / "copie.db"
        copie.write_bytes(tar.extractfile("state/mlvbnb.db").read())
    with sqlite3.connect(copie) as cx:
        assert cx.execute("SELECT x FROM t").fetchone()[0] == 42


def test_chiffrement_refuse_sans_cle_publique():
    with pytest.raises(sauvegarde.SauvegardeErreur):
        sauvegarde.chiffrer(b"x", "")


class DriveFactice:
    def __init__(self, existants):
        self.fichiers = [{"id": f"id{i}", "name": n} for i, n in enumerate(existants)]
        self.supprimes, self.deposes = [], []

    def dossier(self, nom):
        return "dossier"

    def deposer(self, nom, contenu, dossier):
        self.deposes.append((nom, contenu))
        self.fichiers.insert(0, {"id": "nouveau", "name": nom})

    def lister(self, q):
        return list(self.fichiers)

    def supprimer(self, i):
        self.supprimes.append(i)


def test_depot_chiffre_et_conservation_des_30_dernieres(monkeypatch):
    monkeypatch.setattr(sauvegarde, "creer_archive", lambda: b"archive-en-clair")
    monkeypatch.setattr(sauvegarde, "chiffrer", lambda c, k: b"CHIFFRE:" + c)
    d = DriveFactice([f"mlvbnb-2026-11-{j:02d}.tar.gz.age" for j in range(30, 0, -1)] + ["autre.pdf"])
    etat = Etat(":memory:")
    nom = sauvegarde.executer(drive=d, jour=date(2026, 12, 8), etat_kv=etat)
    assert nom == "mlvbnb-2026-12-08.tar.gz.age"
    assert d.deposes[0][1].startswith(b"CHIFFRE:")                 # jamais d'archive en clair
    assert d.supprimes == ["id29"]                                  # la plus ancienne seulement
    assert etat.lire("sauvegarde.derniere") == "2026-12-08"


def test_drive_sans_acces_message_clair():
    from data.gmail import GmailErreur
    with pytest.raises(GmailErreur, match="drive-init"):
        Drive("", "", "")


def test_message_du_matin_signale_une_sauvegarde_en_retard():
    from datetime import datetime
    from common.timeutil import TZ
    from telegram.bot import Bot

    class Tg:
        def envoyer(self, *a, **k): pass

    b = Bot(Tg(), 1, Etat(":memory:"), horloge=lambda: datetime(2026, 12, 8, 9, tzinfo=TZ))
    b.etat.ecrire("sauvegarde.derniere", "2026-12-08")
    assert "Sauvegarde : OK" in b.message_du_matin()
    b.etat.ecrire("sauvegarde.derniere", "2026-12-05")
    m = b.message_du_matin()
    assert m.startswith("⚠️") and "2026-12-05" in m
