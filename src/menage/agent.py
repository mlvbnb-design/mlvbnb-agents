"""Agent coordination ménage : lit Beds24, calcule le planning, prépare le message.

Ne fait jamais : envoyer, contacter un voyageur, inclure un code d'accès, modifier une réservation.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

from common.config import LOGEMENTS, env
from common.db import Etat
from common.logs import evenement
from common.timeutil import TZ, maintenant, semaine_suivante
from data.beds24 import Beds24, Beds24Erreur
from .planning import Planning, construire_planning
from .render import Message, rediger

HORIZON_JOURS = 120   # au-delà du dimanche, pour connaître la prochaine arrivée


def calculer(client: Beds24, etat: Etat, lundi: date, dimanche: date) -> Planning:
    reservations = client.reservations(
        LOGEMENTS, depart_du=lundi, depart_au=dimanche + timedelta(days=HORIZON_JOURS),
        statuts=("confirmed", "new", "request", "cancelled"))
    dernier = etat.dernier_run_menage()
    depuis = (datetime.fromisoformat(dernier["execute_le"]) if dernier
              else maintenant() - timedelta(days=7))
    return construire_planning(reservations, lundi, dimanche, annulees_depuis=depuis)


def executer(dry_run: bool, jour_de_reference: date | None = None,
             client: Beds24 | None = None, etat: Etat | None = None,
             gmail=None) -> tuple[Planning, Message]:
    etat = etat or Etat()
    lundi, dimanche = semaine_suivante(jour_de_reference or maintenant().date())
    debut = maintenant()
    try:
        client = client or Beds24(env("BEDS24_REFRESH_TOKEN"), etat)
        planning = calculer(client, etat, lundi, dimanche)
    except Beds24Erreur as e:
        evenement("menage", "echec_source", source="beds24", erreur=str(e), dry_run=dry_run)
        raise

    message = rediger(planning, prenom=env("MENAGE_DESTINATAIRE_PRENOM", "Isabelle"),
                      signature=env("SIGNATURE", "Romuald"))
    evenement("menage", "planning", dry_run=dry_run, semaine=lundi.isoformat(),
              reservations_lues=planning.nb_reservations_lues,
              interventions=len(planning.interventions),
              reservations_ids=[i.reservation_id for i in planning.interventions],
              alertes=planning.codes_alertes, escalade=planning.escalade_rom,
              requetes_beds24=client.nb_requetes, credits_beds24=client.credits_consommes,
              duree_s=round((maintenant() - debut).total_seconds(), 1))

    if not dry_run:
        deposer_brouillon(planning, message, etat, gmail)
    return planning, message


def gmail_depuis_env():
    from data.gmail import Gmail
    return Gmail(env("GMAIL_CLIENT_ID"), env("GMAIL_CLIENT_SECRET"), env("GMAIL_REFRESH_TOKEN"))


def deposer_brouillon(planning: Planning, message: Message, etat: Etat, gmail=None) -> str:
    """Brouillon Gmail à l'intervenante, copie à mlvbnb@gmail.com. Jamais d'envoi."""
    from data.gmail import GmailErreur
    destinataire = env("MENAGE_DESTINATAIRE_EMAIL", obligatoire=True)
    copie = env("MENAGE_COPIE_EMAIL", "mlvbnb@gmail.com")
    try:
        brouillon_id = (gmail or gmail_depuis_env()).creer_brouillon(
            destinataire, message.objet, message.corps, copie=copie)
    except GmailErreur as e:
        evenement("menage", "echec_source", source="gmail", erreur=str(e))
        raise
    enregistrer_run(etat, planning)
    evenement("menage", "brouillon_cree", semaine=planning.lundi.isoformat(),
              interventions=len(planning.interventions), escalade=planning.escalade_rom)
    return brouillon_id


def enregistrer_run(etat: Etat, planning: Planning) -> None:
    """Appelé seulement après la création réussie du brouillon (hors dry-run)."""
    etat.enregistrer_run_menage(maintenant().astimezone(TZ).isoformat(), planning.lundi.isoformat(),
                                [i.reservation_id for i in planning.interventions],
                                len(planning.interventions), planning.codes_alertes)
