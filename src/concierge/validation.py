"""Validation par Rom (boutons Telegram) et envoi au voyageur : au plus une fois.

Chaque envoi passe par la transition atomique `... -> envoi_en_cours`. Un seul appel peut la
gagner : deux clics, un redémarrage ou un rejeu Telegram ne peuvent pas produire deux envois.
Si l'envoi échoue ou reste incertain, rien n'est retenté automatiquement : Rom est prévenu.
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Callable

from common.db import Etat
from common.logs import evenement
from common.timeutil import maintenant
from data.beds24 import Beds24, Beds24Erreur

CLE_EDITION = "concierge.edition_en_cours"


def envoyer(etat: Etat, beds24: Beds24, msg_id: int, texte: str,
            horloge: Callable[[], datetime] = maintenant) -> str:
    """Suppose le statut déjà passé à `envoi_en_cours` par l'appelant."""
    ligne = etat.message(msg_id)
    try:
        beds24.envoyer_message(ligne["booking_id"], texte)
    except Beds24Erreur as e:
        etat.transition(msg_id, "envoi_en_cours", "erreur_envoi", brouillon=None)
        evenement("concierge", "echec_envoi", message=msg_id, booking=ligne["booking_id"], erreur=str(e))
        return (f"⚠️ Envoi échoué ou incertain ({e}).\n"
                "Vérifiez dans Beds24 si le message est parti avant de répondre vous-même.")
    recu = datetime.fromisoformat(ligne["recu_le"])
    delai = int((horloge() - recu).total_seconds())
    etat.transition(msg_id, "envoi_en_cours", "envoye", brouillon=None, delai_s=delai)
    try:
        beds24.marquer_lu(json.loads(ligne["groupe"]))
    except Beds24Erreur:
        pass   # sans gravité : le message est parti
    evenement("concierge", "envoye", message=msg_id, booking=ligne["booking_id"],
              categorie=ligne["categorie"], delai_s=delai)
    return "✅ Envoyé au voyageur."


class Validation:
    """Branchée dans le bot : traite les clics et le texte de Rom en mode « Modifier »."""

    def __init__(self, etat: Etat, beds24: Beds24):
        self.etat = etat
        self.b = beds24

    def clic(self, action: str, msg_id: int) -> str:
        ligne = self.etat.message(msg_id)
        if ligne is None:
            return "Message inconnu."
        if ligne["statut"] != "en_attente_validation":
            return f"Déjà traité ({ligne['statut'].replace('_', ' ')})."
        if action == "env":
            if not self.etat.transition(msg_id, "en_attente_validation", "envoi_en_cours"):
                return "Déjà traité."
            evenement("concierge", "valide", message=msg_id, decision="envoye_tel_quel")
            return envoyer(self.etat, self.b, msg_id, ligne["brouillon"])
        if action == "ign":
            if self.etat.transition(msg_id, "en_attente_validation", "ignore_par_rom", brouillon=None):
                evenement("concierge", "valide", message=msg_id, decision="ignore")
                return "🗑 Ignoré : rien n'est envoyé."
            return "Déjà traité."
        if action == "mod":
            self.etat.ecrire(CLE_EDITION, str(msg_id))
            return ("✏️ Tapez maintenant votre réponse : elle sera envoyée telle quelle au voyageur.\n"
                    "Tapez /annuler pour revenir aux boutons.")
        return "Action inconnue."

    def edition_en_cours(self) -> int | None:
        v = self.etat.lire(CLE_EDITION)
        return int(v) if v else None

    def annuler_edition(self) -> str:
        self.etat.ecrire(CLE_EDITION, "")
        return "Modification annulée : la proposition reste en attente."

    def texte_de_rom(self, texte: str) -> str:
        msg_id = self.edition_en_cours()
        self.etat.ecrire(CLE_EDITION, "")
        if msg_id is None:
            return ""
        if not self.etat.transition(msg_id, "en_attente_validation", "envoi_en_cours"):
            return "Ce message a déjà été traité : rien n'est envoyé."
        evenement("concierge", "valide", message=msg_id, decision="modifie")
        return envoyer(self.etat, self.b, msg_id, texte.strip())
