"""Base d'état SQLite partagée par les agents."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from .config import dossier_etat

SCHEMA = """
CREATE TABLE IF NOT EXISTS kv (
    cle TEXT PRIMARY KEY,
    valeur TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS menage_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    execute_le TEXT NOT NULL,          -- ISO, Europe/Paris
    semaine_debut TEXT NOT NULL,
    reservations_ids TEXT NOT NULL,    -- JSON : ids des réservations du planning
    nb_interventions INTEGER NOT NULL,
    alertes TEXT NOT NULL              -- JSON : codes d'alerte
);
CREATE TABLE IF NOT EXISTS claude_usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    le TEXT NOT NULL,
    agent TEXT NOT NULL,
    modele TEXT NOT NULL,
    entree INTEGER NOT NULL,
    sortie INTEGER NOT NULL,
    cache INTEGER NOT NULL
);
-- Un message voyageur = une ligne. La clé primaire (id Beds24) garantit qu'il n'est
-- traité qu'une fois ; le statut ne progresse que par transitions atomiques.
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY,            -- id du message Beds24 (dernier message du groupe)
    groupe TEXT NOT NULL,              -- JSON : ids Beds24 des messages regroupés
    booking_id INTEGER NOT NULL,
    logement TEXT NOT NULL,
    canal TEXT NOT NULL,
    recu_le TEXT NOT NULL,
    statut TEXT NOT NULL,
    categorie TEXT,
    brouillon TEXT,                    -- effacé dès que le message est traité
    telegram_msg_id INTEGER,
    maj_le TEXT NOT NULL,
    delai_s INTEGER
);
CREATE INDEX IF NOT EXISTS messages_booking ON messages(booking_id, statut);
CREATE TABLE IF NOT EXISTS messages_vus (
    id INTEGER PRIMARY KEY             -- tout message voyageur déjà pris en compte
);
"""


class Etat:
    def __init__(self, chemin: Path | str | None = None):
        self.chemin = str(chemin or dossier_etat() / "mlvbnb.db")
        self.cx = sqlite3.connect(self.chemin, timeout=30)
        self.cx.row_factory = sqlite3.Row
        if self.chemin != ":memory:":
            self.cx.execute("PRAGMA journal_mode=WAL")
        self.cx.executescript(SCHEMA)

    # --- clé / valeur ---
    def lire(self, cle: str) -> str | None:
        r = self.cx.execute("SELECT valeur FROM kv WHERE cle=?", (cle,)).fetchone()
        return r["valeur"] if r else None

    def ecrire(self, cle: str, valeur: str) -> None:
        with self.cx:
            self.cx.execute("INSERT INTO kv(cle, valeur) VALUES(?, ?) "
                            "ON CONFLICT(cle) DO UPDATE SET valeur=excluded.valeur", (cle, valeur))

    # --- usage Claude ---
    def noter_usage_claude(self, agent: str, modele: str, entree: int, sortie: int, cache: int) -> None:
        from .timeutil import maintenant
        with self.cx:
            self.cx.execute("INSERT INTO claude_usage(le, agent, modele, entree, sortie, cache) "
                            "VALUES (?, ?, ?, ?, ?, ?)",
                            (maintenant().isoformat(timespec="seconds"), agent, modele, entree, sortie, cache))

    # --- messages voyageurs ---
    def deja_vu(self, message_id: int) -> bool:
        return self.cx.execute("SELECT 1 FROM messages_vus WHERE id=?", (message_id,)).fetchone() is not None

    def marquer_vus(self, ids: list[int]) -> None:
        with self.cx:
            self.cx.executemany("INSERT OR IGNORE INTO messages_vus(id) VALUES (?)", [(i,) for i in ids])

    def creer_message(self, **champs) -> bool:
        """Crée la ligne ; False si ce message existe déjà (jamais deux traitements)."""
        from .timeutil import maintenant
        champs.setdefault("maj_le", maintenant().isoformat(timespec="seconds"))
        cols = ", ".join(champs)
        marques = ", ".join("?" for _ in champs)
        with self.cx:
            cur = self.cx.execute(f"INSERT OR IGNORE INTO messages({cols}) VALUES ({marques})",
                                  tuple(champs.values()))
        return cur.rowcount == 1

    def transition(self, message_id: int, de: str | tuple[str, ...], vers: str, **champs) -> bool:
        """Change le statut seulement s'il vaut `de` : atomique, donc un seul gagnant."""
        from .timeutil import maintenant
        de = (de,) if isinstance(de, str) else de
        champs["maj_le"] = maintenant().isoformat(timespec="seconds")
        sets = ", ".join(f"{k}=?" for k in champs)
        marques = ", ".join("?" for _ in de)
        with self.cx:
            cur = self.cx.execute(
                f"UPDATE messages SET statut=?, {sets} WHERE id=? AND statut IN ({marques})",
                (vers, *champs.values(), message_id, *de))
        return cur.rowcount == 1

    def message(self, message_id: int):
        return self.cx.execute("SELECT * FROM messages WHERE id=?", (message_id,)).fetchone()

    def en_attente_pour(self, booking_id: int) -> list:
        return self.cx.execute("SELECT * FROM messages WHERE booking_id=? AND statut='en_attente_validation'",
                               (booking_id,)).fetchall()

    # --- ménage ---
    def dernier_run_menage(self) -> sqlite3.Row | None:
        return self.cx.execute("SELECT * FROM menage_runs ORDER BY id DESC LIMIT 1").fetchone()

    def enregistrer_run_menage(self, execute_le: str, semaine_debut: str, ids: list[int],
                               nb_interventions: int, alertes: list[str]) -> None:
        with self.cx:
            self.cx.execute(
                "INSERT INTO menage_runs(execute_le, semaine_debut, reservations_ids, "
                "nb_interventions, alertes) VALUES (?, ?, ?, ?, ?)",
                (execute_le, semaine_debut, json.dumps(ids), nb_interventions, json.dumps(alertes)))
