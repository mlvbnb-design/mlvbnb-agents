"""Configuration : logements (non secrets, versionnés) et lecture du .env."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = PROJECT_ROOT / ".env"


@dataclass(frozen=True)
class Logement:
    slug: str
    nom: str
    beds24_prop_id: int
    beds24_room_id: int
    pricelabs_listing_id: str
    # Catégorie de taille du marché PriceLabs (nombre de chambres, "0" = studio) ;
    # None = moyenne de toutes les tailles, pondérée par le nombre d'annonces.
    categorie_marche: str | None = None


LOGEMENTS: tuple[Logement, ...] = (
    Logement("le-petit-magny", "Le Petit Magny", 34690, 80434, "34690___80434", "0"),
    Logement("le-moulin-haut", "Le Moulin Haut", 147307, 327433, "147307___327433", "0"),
)


def logement_par_room(room_id: int) -> Logement | None:
    return next((l for l in LOGEMENTS if l.beds24_room_id == room_id), None)


def charger_env() -> None:
    load_dotenv(ENV_FILE, override=False)


def env(nom: str, defaut: str | None = None, obligatoire: bool = False) -> str | None:
    valeur = os.environ.get(nom, "").strip() or defaut
    if obligatoire and not valeur:
        raise ConfigManquante(nom)
    return valeur


class ConfigManquante(RuntimeError):
    def __init__(self, nom: str):
        super().__init__(f"Paramètre manquant dans .env : {nom}")
        self.nom = nom


def dossier_etat() -> Path:
    d = Path(env("MLVBNB_STATE_DIR") or PROJECT_ROOT / "state")
    d.mkdir(parents=True, exist_ok=True)
    return d


def dossier_logs() -> Path:
    d = Path(env("MLVBNB_LOG_DIR") or PROJECT_ROOT / "logs")
    d.mkdir(parents=True, exist_ok=True)
    return d


def ecrire_cle_env(nom: str, valeur: str, fichier: Path = ENV_FILE) -> None:
    """Ajoute ou remplace une clé du .env sans afficher sa valeur ; droits 600."""
    lignes = fichier.read_text(encoding="utf-8").splitlines() if fichier.exists() else []
    nouvelle = f"{nom}={valeur}"
    for i, ligne in enumerate(lignes):
        if ligne.split("=", 1)[0].strip() == nom:
            lignes[i] = nouvelle
            break
    else:
        lignes.append(nouvelle)
    fichier.write_text("\n".join(lignes) + "\n", encoding="utf-8")
    try:
        os.chmod(fichier, 0o600)
    except OSError:
        pass
    os.environ[nom] = valeur
