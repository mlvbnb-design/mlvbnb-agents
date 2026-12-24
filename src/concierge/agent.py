"""Concierge : relève les messages voyageurs Beds24, classe, rédige, puis applique la décision.

Phase 1 : chaque réponse proposée attend un clic de Rom sur Telegram (voir validation.py).
Ne fait jamais : envoyer un code d'accès, promettre quoi que ce soit, modifier une réservation,
contacter l'intervenante, inventer une information absente de la fiche.
"""
from __future__ import annotations

import json
import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Callable

from common.config import LOGEMENTS, env, logement_par_room
from common.db import Etat
from common.logs import evenement
from common.timeutil import TZ, court, maintenant
from data.beds24 import Beds24, Beds24Erreur, MessageBeds24, Reservation
from data.claude import Claude, ClaudeErreur, ClaudeRefus
from . import fiches, prompts
from .regles import PRATIQUES, Analyse, Decision, decider
from .securite import controle_sortie, masquer_codes, masquer_coordonnees

AGENT = "concierge"
INTERVALLE_S = 90
AGE_RELEVE_JOURS = 2
JOURS_APRES_DEPART = 7
TAILLE_HISTORIQUE = 15


def _nettoyer(texte: str) -> str:
    return masquer_coordonnees(masquer_codes(texte)).strip()


def boutons(message_id: int) -> list[list[dict]]:
    return [[{"text": "✅ Envoyer", "callback_data": f"env:{message_id}"},
             {"text": "✏️ Modifier", "callback_data": f"mod:{message_id}"},
             {"text": "🗑 Ignorer", "callback_data": f"ign:{message_id}"}]]


@dataclass
class Traitement:
    """Résultat d'un traitement (affiché en dry-run, testé)."""
    booking_id: int
    logement: str
    analyse: Analyse | None
    decision: Decision
    texte_voyageur: str


class Concierge:
    def __init__(self, beds24: Beds24, claude: Claude, etat: Etat, telegram: Any | None,
                 chat_rom: int | None, dry_run: bool = False,
                 horloge: Callable[[], datetime] = maintenant):
        self.b = beds24
        self.claude = claude
        self.etat = etat
        self.tg = telegram
        self.chat = chat_rom
        self.dry_run = dry_run
        self.maintenant = horloge
        self.phase = int(env("CONCIERGE_PHASE", "1"))
        self.categories_auto = {c.strip() for c in (env("CONCIERGE_AUTO_CATEGORIES", "") or "").split(",")
                                if c.strip() in PRATIQUES}
        self.codes_interdits = [c.strip() for c in (env("CODES_INTERDITS", "") or "").split(",") if c.strip()]
        self.signature = env("SIGNATURE_VOYAGEURS", "Rom")

    # ---------- Telegram ----------
    def _telegram(self, texte: str, urgent: bool = False, silencieux: bool | None = None,
                  avec_boutons: list | None = None) -> int | None:
        if self.dry_run or self.tg is None:
            return None
        from telegram.alertes import heures_calmes
        if silencieux is None:
            silencieux = heures_calmes(self.maintenant()) and not urgent
        r = self.tg.envoyer(self.chat, ("🚨 URGENT\n" if urgent else "") + texte,
                            silencieux=silencieux, boutons=avec_boutons)
        return (r or {}).get("message_id")

    # ---------- relevé ----------
    def initialiser(self) -> int:
        """Premier démarrage : tous les messages existants sont considérés comme déjà vus."""
        if self.etat.lire("concierge.initialise"):
            return 0
        anciens = [m.id for m in self.b.messages(LOGEMENTS, age_max_jours=30) if m.source == "guest"]
        self.etat.marquer_vus(anciens)
        self.etat.ecrire("concierge.initialise", self.maintenant().isoformat(timespec="seconds"))
        evenement(AGENT, "initialisation", messages_existants=len(anciens))
        return len(anciens)

    def releve(self) -> list[Traitement]:
        messages = self.b.messages(LOGEMENTS, age_max_jours=AGE_RELEVE_JOURS)
        par_reservation: dict[int, list[MessageBeds24]] = defaultdict(list)
        for m in messages:
            par_reservation[m.booking_id].append(m)
        resultats = []
        for booking_id, msgs in par_reservation.items():
            nouveaux = [m for m in msgs if m.source == "guest" and not self.etat.deja_vu(m.id)]
            if nouveaux:
                resultats.append(self.traiter(booking_id, nouveaux, msgs))
        self.etat.ecrire("concierge.dernier_releve", self.maintenant().isoformat(timespec="seconds"))
        self.etat.ecrire("concierge.credits_beds24", str(self.b.credits_restants))
        return resultats

    # ---------- nouveau passage d'un message déjà traité (ex. fiche complétée) ----------
    RETRAITABLES = ("transmis", "erreur", "ignore")

    def retraiter(self, message_id: int) -> Traitement | None:
        """Refait l'analyse d'un message transmis / en erreur, avec les fiches actuelles.
        Jamais pour un message déjà envoyé ou en attente de validation."""
        ligne = self.etat.message(message_id)
        if not ligne or ligne["statut"] not in self.RETRAITABLES:
            return None
        ids = json.loads(ligne["groupe"])
        msgs = self.b.messages(booking_id=ligne["booking_id"], age_max_jours=30)
        nouveaux = [m for m in msgs if m.id in ids and m.source == "guest"]
        if not nouveaux:
            return None
        marques = ", ".join("?" for _ in self.RETRAITABLES)
        with self.etat.cx:
            cur = self.etat.cx.execute(f"DELETE FROM messages WHERE id=? AND statut IN ({marques})",
                                       (message_id, *self.RETRAITABLES))
        if cur.rowcount != 1:
            return None
        evenement("concierge", "retraitement", message=message_id, ancien_statut=ligne["statut"])
        return self.traiter(ligne["booking_id"], nouveaux, msgs)

    # ---------- traitement d'un groupe de messages d'une réservation ----------
    def traiter(self, booking_id: int, nouveaux: list[MessageBeds24],
                contexte: list[MessageBeds24]) -> Traitement:
        dernier = nouveaux[-1]
        ids = [m.id for m in nouveaux]
        logement = logement_par_room(dernier.room_id)
        texte_voyageur = _nettoyer("\n".join(m.texte for m in nouveaux))

        if not self.dry_run:
            cree = self.etat.creer_message(
                id=dernier.id, groupe=json.dumps(ids), booking_id=booking_id,
                logement=logement.slug if logement else "?", canal="?",
                recu_le=(dernier.moment or self.maintenant()).isoformat(timespec="seconds"),
                statut="en_cours")
            self.etat.marquer_vus(ids)          # vu tout de suite : jamais traité deux fois
            if not cree:
                return Traitement(booking_id, "?", None, Decision("ignore", "déjà traité"), "")

        # Rom a déjà répondu directement dans Beds24 / la plateforme ?
        if any(m.source == "host" and m.moment and dernier.moment and m.moment > dernier.moment
               for m in contexte):
            return self._clore(dernier.id, booking_id, logement, None,
                               Decision("ignore", "déjà répondu par Rom"), texte_voyageur)

        try:
            resa, prenom = self.b.reservation(booking_id)
        except Beds24Erreur as e:
            return self._erreur(dernier.id, booking_id, logement, f"Beds24 : {e}", texte_voyageur)
        if resa is None:
            return self._clore(dernier.id, booking_id, logement, None,
                               Decision("ignore", "réservation hors de nos logements"), texte_voyageur)
        if resa.depart < self.maintenant().date() - timedelta(days=JOURS_APRES_DEPART):
            return self._clore(dernier.id, booking_id, resa.logement, None,
                               Decision("transmettre", "séjour terminé depuis plus de 7 jours"),
                               texte_voyageur, resa, prenom)
        if not self.dry_run:
            self.etat.cx.execute("UPDATE messages SET canal=? WHERE id=?", (resa.canal, dernier.id))
            self.etat.cx.commit()

        # Contexte pour Claude
        try:
            historique = [m for m in self.b.messages(booking_id=booking_id, age_max_jours=90)
                          if m.id not in ids and m.source in ("guest", "host", "system")]
        except Beds24Erreur:
            historique = [m for m in contexte if m.id not in ids]
        hist_txt = "\n".join(
            f"[{m.moment.astimezone(TZ).strftime('%d/%m %H:%M') if m.moment else '?'}] "
            f"{'Voyageur' if m.source == 'guest' else 'Hôte'} : {_nettoyer(m.texte)}"
            for m in historique[-TAILLE_HISTORIQUE:])
        try:
            fiche = fiches.charger(resa.logement)
            fiche_ok = True
        except fiches.FicheIncomplete as e:
            fiche, fiche_ok = f"(fiche indisponible : {e}. Ne propose aucune réponse.)", False
        reservation_txt = (f"{resa.logement.nom}, arrivée {resa.arrivee.isoformat()} (dès 15h), "
                           f"départ {resa.depart.isoformat()} (11h au plus tard), "
                           f"{resa.nb_voyageurs} voyageur(s), canal {resa.canal}, "
                           f"prénom du voyageur : {prenom or 'inconnu'}. "
                           f"Aujourd'hui : {self.maintenant().date().isoformat()}.")
        try:
            r = self.claude.json(AGENT, prompts.systeme(resa.logement.nom, fiche, self.signature),
                                 prompts.contenu(reservation_txt, hist_txt, texte_voyageur),
                                 prompts.SCHEMA, max_tokens=2000, effort="low")
        except ClaudeRefus:
            return self._clore(dernier.id, booking_id, resa.logement, None,
                               Decision("transmettre", "le modèle a refusé de traiter le message"),
                               texte_voyageur, resa, prenom)
        except ClaudeErreur as e:
            return self._erreur(dernier.id, booking_id, resa.logement, f"Claude : {e}",
                                texte_voyageur, resa, prenom)

        d = r.donnees
        analyse = Analyse(categorie=d["categorie"], urgence=bool(d["urgence"]), langue=d["langue"],
                          resume_fr=_nettoyer(d["resume_fr"]),
                          fiche_suffit=bool(d["fiche_suffit"]) and fiche_ok,
                          reponse=d["reponse"].strip())
        wifi = fiches.mot_de_passe_wifi(resa.logement)
        blocage = controle_sortie(analyse.reponse, self.codes_interdits, autorises=[wifi] if wifi else [])
        decision = decider(analyse, resa.canal, self.phase, self.categories_auto,
                           en_pause=self.etat.lire("concierge.pause") == "1", blocage_sortie=blocage)
        return self._agir(dernier.id, ids, booking_id, resa, prenom, analyse, decision, texte_voyageur)

    # ---------- actions ----------
    def _entete(self, resa: Reservation | None, prenom: str, logement=None) -> str:
        if resa is None:
            return f"🏠 {logement.nom if logement else '?'}"
        return (f"🏠 {resa.logement.nom} · {prenom or 'voyageur'} · "
                f"{court(resa.arrivee, False)} → {court(resa.depart, False)} · {resa.canal}")

    def _agir(self, msg_id: int, ids: list[int], booking_id: int, resa: Reservation, prenom: str,
              a: Analyse, d: Decision, texte_voyageur: str) -> Traitement:
        t = Traitement(booking_id, resa.logement.nom, a, d, texte_voyageur)
        evenement(AGENT, "decision", dry_run=self.dry_run, booking=booking_id, message=msg_id,
                  categorie=a.categorie, urgence=a.urgence, langue=a.langue, action=d.action,
                  raison=d.raison)
        if self.dry_run:
            return t
        entete = self._entete(resa, prenom)
        citation = f"💬 « {texte_voyageur[:1500]} »"
        if d.action in ("urgent", "transmettre"):
            titre = "Urgence voyageur" if d.action == "urgent" else "À traiter par vous"
            self._telegram(f"{titre}\n{entete}\n{citation}\n\n📝 {a.resume_fr}\n➡️ {d.raison}",
                           urgent=d.action == "urgent")
            self.etat.transition(msg_id, "en_cours", "urgent" if d.action == "urgent" else "transmis",
                                 categorie=a.categorie, brouillon=None)
            return t

        # Une seule proposition en attente par réservation : l'ancienne est remplacée.
        for ancienne in self.etat.en_attente_pour(booking_id):
            if self.etat.transition(ancienne["id"], "en_attente_validation", "remplace", brouillon=None):
                self._retirer_boutons(ancienne["telegram_msg_id"], "⤴️ Remplacée par une nouvelle proposition")

        if d.action == "envoi_auto":
            if self.etat.transition(msg_id, "en_cours", "envoi_en_cours", categorie=a.categorie,
                                    brouillon=a.reponse):
                from .validation import envoyer
                envoyer(self.etat, self.b, msg_id, a.reponse, self.maintenant)
                self._telegram(f"🤖 Réponse envoyée automatiquement ({PRATIQUES[a.categorie]})\n"
                               f"{entete}\n{citation}\n\n↩️ {a.reponse}", silencieux=True)
            return t

        tg_id = self._telegram(
            f"Réponse à valider · {PRATIQUES.get(a.categorie, a.categorie)}\n{entete}\n{citation}\n\n"
            f"✍️ Proposition :\n{a.reponse}", avec_boutons=boutons(msg_id))
        self.etat.transition(msg_id, "en_cours", "en_attente_validation", categorie=a.categorie,
                             brouillon=a.reponse, telegram_msg_id=tg_id)
        return t

    def _retirer_boutons(self, tg_msg_id: int | None, note: str) -> None:
        if self.tg is None or not tg_msg_id or self.dry_run:
            return
        try:
            self.tg.appel("editMessageReplyMarkup", chat_id=self.chat, message_id=tg_msg_id,
                          reply_markup={"inline_keyboard": [[{"text": note, "callback_data": "noop"}]]})
        except Exception:
            pass

    def _clore(self, msg_id, booking_id, logement, analyse, d: Decision, texte_voyageur,
               resa=None, prenom="") -> Traitement:
        evenement(AGENT, "decision", dry_run=self.dry_run, booking=booking_id, message=msg_id,
                  action=d.action, raison=d.raison)
        if not self.dry_run:
            statut = "transmis" if d.action == "transmettre" else "ignore"
            if d.action == "transmettre":
                self._telegram(f"À traiter par vous\n{self._entete(resa, prenom, logement)}\n"
                               f"💬 « {texte_voyageur[:1500]} »\n➡️ {d.raison}")
            self.etat.transition(msg_id, "en_cours", statut, brouillon=None)
        return Traitement(booking_id, logement.nom if logement else "?", analyse, d, texte_voyageur)

    def _erreur(self, msg_id, booking_id, logement, erreur: str, texte_voyageur,
                resa=None, prenom="") -> Traitement:
        evenement(AGENT, "erreur", dry_run=self.dry_run, booking=booking_id, message=msg_id, erreur=erreur)
        if not self.dry_run:
            self._telegram(f"⚠️ Message voyageur NON traité (erreur) : à voir vous-même\n"
                           f"{self._entete(resa, prenom, logement)}\n💬 « {texte_voyageur[:1500]} »\n"
                           f"Erreur : {erreur}")
            self.etat.transition(msg_id, "en_cours", "erreur", brouillon=None)
        return Traitement(booking_id, logement.nom if logement else "?", None,
                          Decision("erreur", erreur), texte_voyageur)

    # ---------- boucle du service ----------
    def boucle(self, arreter: Callable[[], bool] = lambda: False) -> None:
        self.initialiser()
        evenement(AGENT, "demarrage", phase=self.phase, auto=sorted(self.categories_auto))
        erreurs, derniere_alerte = 0, 0.0
        while not arreter():
            debut = time.monotonic()
            try:
                self.releve()
                erreurs = 0
            except Exception as e:
                erreurs += 1
                evenement(AGENT, "erreur_releve", erreur=f"{type(e).__name__}: {e}", consecutives=erreurs)
                if erreurs >= 3 and time.monotonic() - derniere_alerte > 3600:
                    self._telegram(f"⚠️ Concierge : le relevé des messages échoue ({erreurs} fois de suite).\n{e}")
                    derniere_alerte = time.monotonic()
            pause = INTERVALLE_S * (2 if erreurs >= 3 else 1)
            time.sleep(max(5.0, pause - (time.monotonic() - debut)))
