"""Bot Telegram de Rom : commandes, refus des inconnus. Long polling, aucun port ouvert.

Les boutons de validation des réponses voyageurs arrivent avec le concierge (étape 4).
"""
from __future__ import annotations

import time
from datetime import datetime, timedelta
from typing import Callable

from common.db import Etat
from common.logs import evenement
from common.timeutil import court, maintenant
from data.telegram_api import Telegram, TelegramErreur
from .alertes import heures_calmes
from .guard import expediteur_autorise

RETARD_MAX_MIN = 10

AIDE = (
    "Commandes disponibles :\n"
    "/statut : état des agents\n"
    "/planning : planning ménage de la semaine prochaine, calculé à l'instant\n"
    "/rapport : dernier rapport KPI\n"
    "/pause : arrêter toute réponse automatique aux voyageurs\n"
    "/reprise : réactiver les réponses automatiques\n"
    "/aide : cette liste"
)


class Bot:
    def __init__(self, tg: Telegram, chat_autorise: int, etat: Etat,
                 calculer_planning: Callable[[], str] | None = None, validation=None,
                 horloge: Callable[[], datetime] = maintenant,
                 verifier_gmail: Callable[[], str | None] | None = None):
        self.tg = tg
        self.verifier_gmail = verifier_gmail   # None si l'accès marche, sinon le problème
        self.chat = chat_autorise
        self.etat = etat
        self.calculer_planning = calculer_planning
        self.validation = validation
        self.maintenant = horloge

    # ---------- surveillance ----------
    def surveiller(self) -> list[str]:
        """Alerte si le concierge ne relève plus depuis 10 min ; message du matin à 8h."""
        envoyes = []
        maintenant_ = self.maintenant()
        releve = self.etat.lire("concierge.dernier_releve")
        alerte_active = self.etat.lire("surveillance.concierge_en_panne") == "1"
        if releve:
            retard = (maintenant_ - datetime.fromisoformat(releve)).total_seconds() / 60
            if retard > RETARD_MAX_MIN and not alerte_active:
                envoyes.append(f"⚠️ Concierge : aucun relevé des messages depuis {int(retard)} min. "
                               "Les messages voyageurs ne sont plus surveillés.")
                self.etat.ecrire("surveillance.concierge_en_panne", "1")
            elif retard <= RETARD_MAX_MIN and alerte_active:
                envoyes.append("✅ Concierge reparti : le relevé des messages fonctionne de nouveau.")
                self.etat.ecrire("surveillance.concierge_en_panne", "0")

        jour = maintenant_.date().isoformat()
        if maintenant_.hour >= 8 and self.etat.lire("bot.message_matin") != jour:
            envoyes.append(self.message_du_matin())
            self.etat.ecrire("bot.message_matin", jour)

        for texte in envoyes:
            self.tg.envoyer(self.chat, texte, silencieux=heures_calmes(maintenant_))
        return envoyes

    def message_du_matin(self) -> str:
        hier = (self.maintenant().date() - timedelta(days=1)).isoformat()
        lignes = self.etat.cx.execute(
            "SELECT statut, COUNT(*) n FROM messages WHERE substr(recu_le, 1, 10)=? GROUP BY statut",
            (hier,)).fetchall()
        compte = {r["statut"]: r["n"] for r in lignes}
        total = sum(compte.values())
        en_panne = self.etat.lire("surveillance.concierge_en_panne") == "1"
        detail = ", ".join(f"{n} {s.replace('_', ' ')}" for s, n in sorted(compte.items()))
        attente = self.etat.cx.execute(
            "SELECT COUNT(*) FROM messages WHERE statut='en_attente_validation'").fetchone()[0]
        sauvegarde = self.etat.lire("sauvegarde.derniere")
        sauvegarde_ok = sauvegarde is not None and sauvegarde >= hier
        probleme_gmail = self.verifier_gmail() if self.verifier_gmail else None
        debut = ("⚠️ Un problème est en cours (voir alerte)."
                 if en_panne or (sauvegarde and not sauvegarde_ok) or probleme_gmail
                 else "☀️ Tout fonctionne.")
        if sauvegarde is None:
            ligne_sauvegarde = ""
        elif sauvegarde_ok:
            ligne_sauvegarde = f"\nSauvegarde : OK ({sauvegarde})."
        else:
            ligne_sauvegarde = f"\n⚠️ Dernière sauvegarde réussie : {sauvegarde}."
        return (f"{debut}\nHier : {total} message(s) voyageur traité(s)"
                + (f" ({detail})" if detail else "") + "."
                + (f"\n{attente} réponse(s) attendent votre validation." if attente else "")
                + ligne_sauvegarde
                + (f"\n⚠️ Accès Gmail en panne : {probleme_gmail}" if probleme_gmail else ""))

    # ---------- envoi ----------
    def dire(self, texte: str) -> None:
        self.tg.envoyer(self.chat, texte, silencieux=heures_calmes())

    # ---------- commandes ----------
    def cmd_statut(self) -> str:
        pause = self.etat.lire("concierge.pause") == "1"
        depuis = self.etat.lire("concierge.pause_depuis")
        run = self.etat.dernier_run_menage()
        lignes = [
            f"Réponses automatiques : {'⏸ EN PAUSE' + (f' depuis {depuis}' if depuis else '') if pause else '▶️ actives (phase 1 : tout passe par vous)'}",
            self._ligne_concierge(),
            "Ménage : " + (f"dernier brouillon le {run['execute_le'][:16].replace('T', ' à ')}"
                           if run else "aucun brouillon créé pour l'instant"),
            "Rapport KPI : " + (f"dernier le {self.etat.lire('analyste.dernier_rapport')}"
                                if self.etat.lire("analyste.dernier_rapport") else "aucun pour l'instant"),
            "Rapport financier : " + (f"dernier pour {self.etat.lire('finances.dernier_rapport')}"
                                      if self.etat.lire("finances.dernier_rapport") else "aucun pour l'instant"),
            "Sauvegarde : " + (f"dernière réussie le {self.etat.lire('sauvegarde.derniere')}"
                               if self.etat.lire("sauvegarde.derniere") else "aucune pour l'instant"),
            f"Bot : en ligne depuis {self.etat.lire('bot.demarre_le') or '?'}",
        ]
        return "\n".join(lignes)

    def _ligne_concierge(self) -> str:
        releve = self.etat.lire("concierge.dernier_releve")
        if not releve:
            return "Concierge : pas encore démarré"
        attente = self.etat.cx.execute(
            "SELECT COUNT(*) FROM messages WHERE statut='en_attente_validation'").fetchone()[0]
        return (f"Concierge : dernier relevé {releve[11:16]}, {attente} réponse(s) à valider, "
                f"crédits Beds24 restants : {self.etat.lire('concierge.credits_beds24') or '?'}")

    def cmd_pause(self) -> str:
        self.etat.ecrire("concierge.pause", "1")
        self.etat.ecrire("concierge.pause_depuis", maintenant().strftime("%d/%m %H:%M"))
        return "⏸ Pause activée : aucune réponse automatique ne partira jusqu'à /reprise."

    def cmd_reprise(self) -> str:
        self.etat.ecrire("concierge.pause", "0")
        return "▶️ Reprise : les réponses automatiques autorisées peuvent de nouveau partir."

    def cmd_planning(self) -> str:
        if not self.calculer_planning:
            return "Planning indisponible."
        try:
            return ("Planning calculé à l'instant (rien n'est envoyé à Isabelle) :\n\n"
                    + self.calculer_planning())
        except Exception as e:  # l'erreur est remontée à Rom, sans planter le bot
            evenement("bot", "echec_planning", erreur=type(e).__name__)
            return f"⚠️ Impossible de calculer le planning : {e}"

    def cmd_rapport(self) -> str:
        resume = self.etat.lire("analyste.dernier_resume")
        if not resume:
            return "Pas encore de rapport KPI : le premier arrive lundi à 9h."
        jour = self.etat.lire("analyste.dernier_rapport") or "?"
        return f"{resume}\n\nRapport complet : brouillon Gmail du {jour}."

    COMMANDES = {"/statut": "cmd_statut", "/pause": "cmd_pause", "/reprise": "cmd_reprise",
                 "/planning": "cmd_planning", "/rapport": "cmd_rapport"}

    # ---------- traitement ----------
    def traiter(self, update: dict) -> str | None:
        """Renvoie la réponse envoyée (ou None si l'update est ignoré)."""
        if not expediteur_autorise(update, self.chat):
            evenement("bot", "refus_inconnu",
                      type="message" if "message" in update else "callback" if "callback_query" in update else "autre")
            return None
        if "callback_query" in update:
            return self.traiter_clic(update["callback_query"])
        texte = ((update["message"] or {}).get("text") or "").strip()
        commande = texte.split()[0].split("@")[0].lower() if texte else ""
        if self.validation and self.validation.edition_en_cours():
            if commande == "/annuler":
                reponse = self.validation.annuler_edition()
            elif texte and not texte.startswith("/"):
                reponse = self.validation.texte_de_rom(texte)
            else:
                reponse = None
            if reponse:
                self.dire(reponse)
                return reponse
        methode = self.COMMANDES.get(commande)
        reponse = getattr(self, methode)() if methode else AIDE
        evenement("bot", "commande", commande=commande if methode else "aide")
        self.dire(reponse)
        return reponse

    def traiter_clic(self, cb: dict) -> str | None:
        data = cb.get("data") or ""
        action, _, ident = data.partition(":")
        if not self.validation or action not in ("env", "mod", "ign") or not ident.isdigit():
            self.tg.appel("answerCallbackQuery", callback_query_id=cb["id"])
            return None
        self.tg.appel("answerCallbackQuery", callback_query_id=cb["id"], text="Pris en compte")
        reponse = self.validation.clic(action, int(ident))
        evenement("bot", "clic", action=action, message=int(ident))
        statut = (self.etat.message(int(ident)) or {"statut": ""})["statut"]
        if statut in ("envoye", "ignore_par_rom", "erreur_envoi"):
            etiquette = {"envoye": "✅ Envoyé", "ignore_par_rom": "🗑 Ignoré",
                         "erreur_envoi": "⚠️ Échec d'envoi"}[statut]
            msg = cb.get("message") or {}
            try:
                self.tg.appel("editMessageReplyMarkup", chat_id=self.chat, message_id=msg.get("message_id"),
                              reply_markup={"inline_keyboard": [[{"text": etiquette, "callback_data": "noop"}]]})
            except TelegramErreur:
                pass
        self.dire(reponse)
        return reponse

    def boucle(self, arreter: Callable[[], bool] = lambda: False) -> None:
        self.etat.ecrire("bot.demarre_le", maintenant().strftime("%d/%m/%Y %H:%M"))
        evenement("bot", "demarrage")
        self.dire(f"🤖 Bot MLVBNB démarré ({court(maintenant().date())} "
                  f"{maintenant().strftime('%H:%M')}). /aide pour les commandes.")
        offset = self.etat.lire("telegram.offset")
        offset = int(offset) if offset else None
        while not arreter():
            try:
                updates = self.tg.mises_a_jour(offset=offset, attente_s=25)
            except TelegramErreur as e:
                evenement("bot", "erreur_telegram", erreur=str(e))
                time.sleep(15)
                continue
            for u in updates:
                offset = u["update_id"] + 1
                self.etat.ecrire("telegram.offset", str(offset))   # avant traitement : jamais rejoué
                try:
                    self.traiter(u)
                except Exception as e:
                    evenement("bot", "erreur_traitement", erreur=type(e).__name__)
            self.etat.ecrire("bot.dernier_releve", maintenant().isoformat(timespec="seconds"))
            try:
                self.surveiller()
            except Exception as e:
                evenement("bot", "erreur_surveillance", erreur=type(e).__name__)
