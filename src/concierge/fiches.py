"""Fiches logement (knowledge/<slug>.md).

Le mot de passe du wifi n'est pas dans le dépôt : la fiche contient {{WIFI_MOT_DE_PASSE}},
remplacé au moment de l'utilisation par la valeur WIFI_<SLUG> du .env
(ex. WIFI_LE_PETIT_MAGNY). Aucun code d'accès dans les fiches.
"""
from __future__ import annotations

from common.config import PROJECT_ROOT, Logement, env

MARQUE_A_COMPLETER = "À COMPLÉTER"
JOKER_WIFI = "{{WIFI_MOT_DE_PASSE}}"


class FicheIncomplete(RuntimeError):
    pass


def cle_wifi(logement: Logement) -> str:
    return "WIFI_" + logement.slug.upper().replace("-", "_")


def mot_de_passe_wifi(logement: Logement) -> str | None:
    return env(cle_wifi(logement))


def charger(logement: Logement) -> str:
    chemin = PROJECT_ROOT / "knowledge" / f"{logement.slug}.md"
    if not chemin.exists():
        raise FicheIncomplete(f"fiche absente : knowledge/{logement.slug}.md")
    texte = chemin.read_text(encoding="utf-8")
    if MARQUE_A_COMPLETER in texte:
        raise FicheIncomplete(f"fiche {logement.nom} encore à compléter")
    wifi = mot_de_passe_wifi(logement)
    if JOKER_WIFI in texte:
        texte = texte.replace(JOKER_WIFI, wifi or "(non renseigné : transmettre à Romuald)")
    return texte
