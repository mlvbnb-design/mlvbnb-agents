"""Catégories de messages et décision : le CODE décide de ce qui part, jamais le modèle."""
from __future__ import annotations

from dataclasses import dataclass

# Questions pratiques : réponse proposée à Rom (phase 1), envoi automatique possible en phase 2.
PRATIQUES = {
    "horaires_arrivee_depart": "horaires d'arrivée (dès 15h) et de départ (11h au plus tard)",
    "parking": "parking",
    "wifi": "wifi",
    "adresse_acces_quartier": "adresse et accès au quartier",
    "equipements": "fonctionnement des équipements",
    "linge": "linge fourni",
    "livret_accueil": "livret d'accueil",
    "transports": "transports",
    "commerces": "commerces",
    "accuse_reception": "confirmation de réception, remerciement, message de politesse",
}

# Toujours transmis à Rom, jamais de réponse proposée au voyageur.
A_TRANSMETTRE = {
    "arrivee_anticipee_depart_tardif": "arrivée plus tôt ou départ plus tard",
    "remboursement_annulation": "demande de remboursement ou d'annulation",
    "reduction_negociation": "réduction ou négociation",
    "reclamation": "réclamation ou insatisfaction",
    "casse_panne_probleme": "casse, panne ou problème dans le logement",
    "bloque_dehors": "voyageur bloqué dehors",
    "caution": "caution (refus, contestation)",
    "personnes_en_plus": "personnes en plus",
    "animaux": "animaux",
    "fete": "fête",
    "demande_inhabituelle": "demande inhabituelle",
    "ambigu": "message ambigu",
    "ton_agressif": "ton agressif",
    "autre": "tout autre sujet",
}

CATEGORIES = list(PRATIQUES) + list(A_TRANSMETTRE)
CANAUX_ENVOI_API = {"airbnb", "booking"}   # l'API Beds24 n'envoie que vers les plateformes


@dataclass(frozen=True)
class Analyse:
    categorie: str
    urgence: bool
    langue: str
    resume_fr: str
    fiche_suffit: bool
    reponse: str


@dataclass(frozen=True)
class Decision:
    action: str          # "urgent" | "transmettre" | "valider" | "envoi_auto"
    raison: str


def decider(a: Analyse, canal: str, phase: int, categories_auto: set[str], en_pause: bool,
            blocage_sortie: str | None) -> Decision:
    if a.urgence or a.categorie == "bloque_dehors":
        return Decision("urgent", "urgence signalée")
    if a.categorie not in PRATIQUES:
        return Decision("transmettre", A_TRANSMETTRE.get(a.categorie, "catégorie inconnue"))
    if canal not in CANAUX_ENVOI_API:
        return Decision("transmettre", "réservation directe : envoi impossible par l'API")
    if not a.fiche_suffit:
        return Decision("transmettre", "la fiche logement ne contient pas la réponse")
    if blocage_sortie:
        return Decision("transmettre", f"réponse bloquée : {blocage_sortie}")
    if phase >= 2 and a.categorie in categories_auto and not en_pause:
        return Decision("envoi_auto", "question pratique autorisée en automatique")
    return Decision("valider", "phase de validation" if phase < 2 else "catégorie non automatisée")
