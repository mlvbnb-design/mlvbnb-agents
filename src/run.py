"""Point d'entrée : python src/run.py <agent> [--dry-run]

Agents : menage | concierge | bot | analyste | operations | proprietaires
Outils : beds24-init (échange le code d'invitation Beds24 contre un refresh token)
"""
from __future__ import annotations

import argparse
import getpass
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common.config import charger_env, ecrire_cle_env  # noqa: E402

PAS_ENCORE = {"operations": 8, "proprietaires": 8}


def cmd_menage(args) -> int:
    from common.config import ConfigManquante
    from data.beds24 import Beds24Erreur
    from data.gmail import GmailErreur
    from menage.agent import executer
    from telegram.alertes import alerter
    try:
        planning, message = executer(dry_run=args.dry_run, jour_de_reference=args.jour)
    except (Beds24Erreur, GmailErreur, ConfigManquante) as e:
        source = "Beds24" if isinstance(e, Beds24Erreur) else "Gmail" if isinstance(e, GmailErreur) else "configuration"
        print(f"ERREUR {source} : {e}", file=sys.stderr)
        if not args.dry_run:
            alerter(f"⚠️ Agent ménage : planning non préparé ({source}).\n{e}")
        return 2
    if not args.dry_run:
        n = len(planning.interventions)
        alerter(f"🧹 Planning ménage de la semaine du {planning.lundi.strftime('%d/%m')} prêt en "
                f"brouillon Gmail : {n} ménage{'s' if n > 1 else ''}"
                + (".\n⚠️ Une note pour vous est en tête du brouillon : à lire puis supprimer avant envoi."
                   if planning.escalade_rom else ". Relisez-le puis envoyez-le à Isabelle."))
        print(f"Brouillon Gmail créé : {message.objet}")
        return 0
    print("=" * 70)
    print("SIMULATION : rien n'est créé ni envoyé")
    print("=" * 70)
    print(f"Objet : {message.objet}\n")
    print(message.corps)
    print("=" * 70)
    print(f"Réservations lues : {planning.nb_reservations_lues} · interventions : "
          f"{len(planning.interventions)} · alertes : {', '.join(planning.codes_alertes) or 'aucune'}")
    return 0


def cmd_beds24_init(_args) -> int:
    from data.beds24 import Beds24, Beds24Erreur
    from common.db import Etat
    code = getpass.getpass("Code d'invitation Beds24 (rien ne s'affiche) : ")
    try:
        refresh = Beds24.echanger_code_invitation(code)
    except Beds24Erreur as e:
        print(f"ERREUR : {e}", file=sys.stderr)
        return 2
    ecrire_cle_env("BEDS24_REFRESH_TOKEN", refresh)
    client = Beds24(refresh, Etat())
    client._jeton(forcer=True)
    print("OK : refresh token enregistré dans .env (droits 600) et jeton d'accès vérifié.")
    print(f"Crédits Beds24 restants sur la fenêtre de 5 min : {client.credits_restants}")
    return 0


def cmd_bot(_args) -> int:
    from common.config import env
    from common.db import Etat
    from data.telegram_api import Telegram
    from telegram.bot import Bot

    def planning_texte() -> str:
        from menage.agent import executer
        _planning, message = executer(dry_run=True)
        return f"{message.objet}\n\n{message.corps}"

    def verifier_gmail() -> str | None:
        from data.gmail import GmailErreur
        from menage.agent import gmail_depuis_env
        try:
            gmail_depuis_env()._jeton_acces()
            return None
        except GmailErreur as e:
            return str(e)
        except Exception as e:   # noqa: BLE001 : signalé à Rom, jamais bloquant pour le bot
            return f"vérification impossible ({type(e).__name__})"

    from concierge.validation import Validation
    from data.beds24 import Beds24
    etat = Etat()
    bot = Bot(Telegram(env("TELEGRAM_BOT_TOKEN", obligatoire=True)),
              int(env("TELEGRAM_ALLOWED_CHAT_ID", obligatoire=True)), etat,
              calculer_planning=planning_texte,
              validation=Validation(etat, Beds24(env("BEDS24_REFRESH_TOKEN"), etat)),
              verifier_gmail=verifier_gmail)
    bot.boucle()
    return 0


def cmd_concierge(args) -> int:
    from common.config import env
    from common.db import Etat
    from concierge.agent import Concierge
    from data.beds24 import Beds24
    from data.claude import Claude
    from data.telegram_api import Telegram
    etat = Etat()
    b = Beds24(env("BEDS24_REFRESH_TOKEN"), etat)
    claude = Claude(etat)
    if not args.dry_run:
        c = Concierge(b, claude, etat, Telegram(env("TELEGRAM_BOT_TOKEN", obligatoire=True)),
                      int(env("TELEGRAM_ALLOWED_CHAT_ID", obligatoire=True)))
        c.boucle()
        return 0
    return dry_run_concierge(Concierge(b, claude, etat, None, None, dry_run=True), b, args.jours, args.max)


def cmd_concierge_retraiter(args) -> int:
    """Refait passer un message transmis (ex. après avoir complété la fiche) : la nouvelle
    proposition arrive sur Telegram avec les boutons habituels ; rien ne part sans clic."""
    from common.config import env
    from common.db import Etat
    from concierge.agent import Concierge
    from data.beds24 import Beds24
    from data.claude import Claude
    from data.telegram_api import Telegram
    etat = Etat()
    c = Concierge(Beds24(env("BEDS24_REFRESH_TOKEN"), etat), Claude(etat), etat,
                  Telegram(env("TELEGRAM_BOT_TOKEN", obligatoire=True)),
                  int(env("TELEGRAM_ALLOWED_CHAT_ID", obligatoire=True)))
    t = c.retraiter(args.message_id)
    if t is None:
        print("Rien à refaire : message inconnu, déjà envoyé ou en attente de validation.", file=sys.stderr)
        return 2
    print(f"Nouvelle décision : {t.decision.action} ({t.decision.raison})")
    return 0


def dry_run_concierge(c, b, jours: int, maximum: int) -> int:
    """Rejoue les derniers messages voyageurs des `jours` derniers jours : rien n'est créé ni envoyé."""
    from collections import defaultdict
    from common.config import LOGEMENTS
    msgs = b.messages(LOGEMENTS, age_max_jours=jours)
    par_resa = defaultdict(list)
    for m in msgs:
        par_resa[m.booking_id].append(m)
    groupes = []
    for booking_id, ms in par_resa.items():
        derniers = []
        for m in reversed(ms):           # messages voyageur depuis la dernière réponse de l'hôte
            if m.source == "host" and derniers:
                break
            if m.source == "guest":
                derniers.insert(0, m)
        if derniers:
            groupes.append((derniers[-1].moment, booking_id, derniers, ms))
    groupes.sort(key=lambda g: g[0].timestamp() if g[0] else 0, reverse=True)
    print("=" * 70)
    print(f"SIMULATION concierge : {len(groupes)} conversation(s) sur {jours} jours, "
          f"{min(len(groupes), maximum)} traitée(s). Rien n'est créé ni envoyé.")
    print("=" * 70)
    for _moment, booking_id, derniers, ms in groupes[:maximum]:
        fin = derniers[-1].moment
        contexte = [m for m in ms if m in derniers or (m.moment and fin and m.moment < fin)]
        t = c.traiter(booking_id, derniers, contexte)
        a = t.analyse
        print(f"\n### Réservation {booking_id} · {t.logement}")
        print(f"Voyageur : {t.texte_voyageur[:600]}")
        if a:
            print(f"Catégorie : {a.categorie} · urgence : {a.urgence} · langue : {a.langue} · "
                  f"fiche suffit : {a.fiche_suffit}")
            print(f"Résumé : {a.resume_fr}")
        print(f"DÉCISION : {t.decision.action} ({t.decision.raison})")
        if a and a.reponse and t.decision.action in ("valider", "envoi_auto"):
            print(f"Réponse proposée :\n{a.reponse}")
    tot = c.etat.cx.execute("SELECT COUNT(*), COALESCE(SUM(entree),0), COALESCE(SUM(sortie),0), "
                            "COALESCE(SUM(cache),0) FROM claude_usage WHERE agent='concierge'").fetchone()
    print("\n" + "=" * 70)
    print(f"Beds24 : {b.nb_requetes} requête(s), {b.credits_consommes} crédit(s), "
          f"restants sur 5 min : {b.credits_restants}")
    print(f"Claude (cumul concierge) : {tot[0]} appel(s), {tot[1]} tokens en entrée, "
          f"{tot[2]} en sortie, {tot[3]} lus en cache")
    return 0


def cmd_analyste(args) -> int:
    from common.config import ConfigManquante
    from data.gmail import GmailErreur
    from data.pricelabs import PriceLabsErreur
    from analyste.agent import executer
    from analyste.render import resume_telegram, texte
    from telegram.alertes import alerter
    try:
        rapport, _ = executer(dry_run=args.dry_run, jour=args.jour)
    except (PriceLabsErreur, GmailErreur, ConfigManquante) as e:
        print(f"ERREUR : {e}", file=sys.stderr)
        if not args.dry_run:
            alerter(f"⚠️ Agent analyste : rapport KPI non produit.\n{e}")
        return 2
    if args.dry_run:
        print("SIMULATION : rien n'est créé ni envoyé\n")
        print(texte(rapport))
        return 0
    alerter(resume_telegram(rapport) + "\n\nRapport complet en brouillon Gmail.")
    print("Brouillon Gmail créé et rapport enregistré dans reports/.")
    return 0


def _mois(texte: str) -> tuple[int, int]:
    a, m = texte.split("-")
    if not 1 <= int(m) <= 12:
        raise argparse.ArgumentTypeError("mois attendu au format AAAA-MM")
    return int(a), int(m)


def cmd_finances(args) -> int:
    from common.config import ConfigManquante
    from data.gmail import GmailErreur
    from data.pricelabs import PriceLabsErreur
    from finances.agent import executer
    from finances.charges import ChargesErreur
    from finances.render import resume_telegram, texte
    from telegram.alertes import alerter
    try:
        rapport, _ = executer(dry_run=args.dry_run, mois=args.mois)
    except (PriceLabsErreur, GmailErreur, ConfigManquante, ChargesErreur) as e:
        print(f"ERREUR : {e}", file=sys.stderr)
        if not args.dry_run:
            alerter(f"⚠️ Rapport financier non produit.\n{e}")
        return 2
    if args.dry_run:
        print("SIMULATION : rien n'est créé ni envoyé\n")
        print(texte(rapport))
        return 0
    alerter(resume_telegram(rapport) + "\n\nRapport complet en brouillon Gmail.")
    print("Brouillon Gmail créé et rapport enregistré dans reports/.")
    return 0


def cmd_sauvegarde(_args) -> int:
    from common.config import ConfigManquante
    from data.gmail import GmailErreur
    from sauvegarde import SauvegardeErreur, executer
    from telegram.alertes import alerter
    try:
        nom = executer()
    except (SauvegardeErreur, GmailErreur, ConfigManquante, OSError) as e:
        print(f"ERREUR : {e}", file=sys.stderr)
        alerter(f"⚠️ Sauvegarde quotidienne échouée : {e}")
        return 2
    print(f"Sauvegarde chiffrée déposée sur Google Drive : {nom}")
    return 0


def cmd_sauvegarde_cle(args) -> int:
    """Crée la paire de clés age : la publique reste sur le serveur, la secrète est affichée UNE
    fois pour Rom (à ranger dans son gestionnaire de mots de passe) et n'est écrite nulle part."""
    import subprocess
    from common.config import env
    if env("SAUVEGARDE_CLE_PUBLIQUE") and not args.remplacer:
        print("Une clé existe déjà. --remplacer pour en créer une autre (les anciennes sauvegardes "
              "resteront lisibles uniquement avec l'ancienne clé secrète).", file=sys.stderr)
        return 2
    r = subprocess.run(["age-keygen"], capture_output=True, text=True, timeout=30)
    secrete = next((l for l in r.stdout.splitlines() if l.startswith("AGE-SECRET-KEY-")), None)
    publique = next((l.split(":", 1)[1].strip() for l in (r.stdout + r.stderr).splitlines()
                     if l.startswith("# public key:") or l.startswith("Public key:")), None)
    if r.returncode != 0 or not secrete or not publique:
        print("ERREUR : génération de la clé impossible (age installé ?)", file=sys.stderr)
        return 2
    ecrire_cle_env("SAUVEGARDE_CLE_PUBLIQUE", publique)
    print("\nCLÉ SECRÈTE DE DÉCHIFFREMENT : copiez-la MAINTENANT dans votre gestionnaire de mots de")
    print("passe. Elle n'est enregistrée nulle part ailleurs : sans elle, les sauvegardes sont illisibles.\n")
    print(secrete)
    print("\nClé publique enregistrée sur le serveur (.env). Effacez ensuite cet écran (commande : cls).")
    return 0


def cmd_drive_init(args) -> int:
    from common.config import env
    from data.drive import PORTEE_DRIVE, Drive
    from data.gmail import GmailErreur, autoriser
    from sauvegarde import DOSSIER_DRIVE
    client_id, secret = env("GMAIL_CLIENT_ID"), env("GMAIL_CLIENT_SECRET")
    if not (client_id and secret):
        print("ERREUR : lancer d'abord gmail-init (même identifiant client Google).", file=sys.stderr)
        return 2
    try:
        refresh = autoriser(client_id, secret, port=args.port, portee=PORTEE_DRIVE,
                            nom_permission="fichiers Drive créés par l'application")
        Drive(client_id, secret, refresh).dossier(DOSSIER_DRIVE)
    except GmailErreur as e:
        print(f"ERREUR : {e}", file=sys.stderr)
        return 2
    ecrire_cle_env("DRIVE_REFRESH_TOKEN", refresh)
    print(f"OK : accès Drive enregistré (uniquement les fichiers de l'agent) ; dossier « {DOSSIER_DRIVE} » prêt.")
    return 0


def cmd_gmail_init(args) -> int:
    """Autorisation Google : à lancer via `ssh -t -L 8765:127.0.0.1:8765 fn-vps ...`."""
    from common.config import env
    from data.gmail import Gmail, GmailErreur, autoriser
    client_id, secret = env("GMAIL_CLIENT_ID"), env("GMAIL_CLIENT_SECRET")
    if client_id and secret and not args.nouveau_client:
        print("Client Google déjà enregistré : renouvellement de l'autorisation seulement.")
    else:
        client_id = input("Identifiant client (Client ID, se termine par .apps.googleusercontent.com) : ").strip()
        secret = getpass.getpass("Code secret du client (Client secret, rien ne s'affiche) : ").strip()
    if not client_id.endswith(".apps.googleusercontent.com") or not secret:
        print("ERREUR : identifiant ou code secret manquant ou mal copié.", file=sys.stderr)
        return 2
    try:
        refresh = autoriser(client_id, secret, port=args.port)
        Gmail(client_id, secret, refresh)._jeton_acces()   # vérifie que l'accès fonctionne
    except GmailErreur as e:
        print(f"ERREUR : {e}", file=sys.stderr)
        return 2
    for cle, valeur in (("GMAIL_CLIENT_ID", client_id), ("GMAIL_CLIENT_SECRET", secret),
                        ("GMAIL_REFRESH_TOKEN", refresh)):
        ecrire_cle_env(cle, valeur)
    print("OK : accès Gmail (brouillons uniquement) enregistré dans .env (droits 600).")
    return 0


def cmd_concierge_eval(_args) -> int:
    from common.db import Etat
    from concierge.evaluation import evaluer
    from data.claude import Claude
    return evaluer(Claude(Etat()))


def cmd_secret_init(args) -> int:
    """Saisie masquée d'un secret, écrit directement dans .env (jamais affiché)."""
    autorises = {"ANTHROPIC_API_KEY", "PRICELABS_API_KEY", "WIFI_LE_PETIT_MAGNY",
                 "WIFI_LE_MOULIN_HAUT", "MENAGE_DESTINATAIRE_EMAIL", "CODES_INTERDITS"}
    if args.nom not in autorises:
        print(f"Nom non prévu. Possibles : {', '.join(sorted(autorises))}", file=sys.stderr)
        return 2
    valeur = getpass.getpass(f"{args.nom} (rien ne s'affiche) : ").strip()
    if not valeur:
        print("Valeur vide : rien n'est modifié.", file=sys.stderr)
        return 1
    ecrire_cle_env(args.nom, valeur)
    if args.nom == "ANTHROPIC_API_KEY":
        import anthropic
        try:
            anthropic.Anthropic(api_key=valeur, max_retries=1).models.retrieve("claude-opus-5-5")
            print("Clé vérifiée : accès au modèle claude-opus-5-5 confirmé.")
        except anthropic.APIError as e:
            print(f"ATTENTION : clé enregistrée mais vérification échouée ({type(e).__name__}).")
            return 2
    print(f"OK : {args.nom} enregistré dans .env (droits 600).")
    return 0


def cmd_telegram_init(_args) -> int:
    """Enregistre le token du bot et l'identifiant de chat de Rom, sans rien afficher de secret."""
    import time
    from data.telegram_api import Telegram, TelegramErreur
    token = getpass.getpass("Token du bot Telegram donné par @BotFather (rien ne s'affiche) : ").strip()
    tg = Telegram(token)
    try:
        bot = tg.moi()
    except TelegramErreur as e:
        print(f"ERREUR : token refusé par Telegram ({e})", file=sys.stderr)
        return 2
    print(f"Bot reconnu : @{bot['username']}")
    # On ignore les anciens messages : seul un /start envoyé maintenant compte.
    anciens = tg.mises_a_jour(attente_s=0)
    offset = anciens[-1]["update_id"] + 1 if anciens else None
    print(f"Ouvrez Telegram et envoyez /start à @{bot['username']} (vous avez 5 minutes)...")
    fin = time.time() + 300
    while time.time() < fin:
        for u in tg.mises_a_jour(offset=offset, attente_s=25):
            offset = u["update_id"] + 1
            msg = u.get("message") or {}
            chat = msg.get("chat") or {}
            if chat.get("type") == "private" and (msg.get("text") or "").startswith("/start"):
                prenom = (msg.get("from") or {}).get("first_name", "?")
                rep = input(f"Message /start reçu de « {prenom} ». Est-ce bien vous ? (o/n) ")
                if rep.strip().lower() not in ("o", "oui", "y"):
                    print("Ignoré. Renvoyez /start depuis votre compte.")
                    continue
                ecrire_cle_env("TELEGRAM_BOT_TOKEN", token)
                ecrire_cle_env("TELEGRAM_ALLOWED_CHAT_ID", str(chat["id"]))
                tg.mises_a_jour(offset=offset, attente_s=0)   # acquitte les messages lus
                tg.envoyer(chat["id"], "✅ Bot MLVBNB relié. Je ne répondrai qu'à ce compte.")
                print("OK : token et identifiant de chat enregistrés dans .env (droits 600).")
                return 0
    print("Aucun /start reçu en 5 minutes. Relancez la commande.", file=sys.stderr)
    return 1


def main(argv: list[str] | None = None) -> int:
    charger_env()
    p = argparse.ArgumentParser(prog="run.py", description="Agents MLVBNB")
    sub = p.add_subparsers(dest="agent", required=True)

    m = sub.add_parser("menage", help="planning de ménage de la semaine suivante")
    m.add_argument("--dry-run", action="store_true", help="afficher sans rien créer")
    m.add_argument("--jour", type=date.fromisoformat, default=None,
                   help="faire comme si on était ce jour (AAAA-MM-JJ) ; planning de la semaine suivante")
    m.set_defaults(func=cmd_menage)

    b = sub.add_parser("beds24-init", help="enregistrer l'accès Beds24 à partir du code d'invitation")
    b.set_defaults(func=cmd_beds24_init)

    bt = sub.add_parser("bot", help="bot Telegram (tourne en continu)")
    bt.set_defaults(func=cmd_bot)

    t = sub.add_parser("telegram-init", help="relier le bot Telegram à votre compte")
    t.set_defaults(func=cmd_telegram_init)

    c = sub.add_parser("concierge", help="concierge : relevé des messages voyageurs (en continu)")
    c.add_argument("--dry-run", action="store_true",
                   help="rejouer les derniers messages réels sans rien créer ni envoyer")
    c.add_argument("--jours", type=int, default=7, help="dry-run : messages des N derniers jours")
    c.add_argument("--max", type=int, default=10, help="dry-run : nombre maximum de conversations")
    c.set_defaults(func=cmd_concierge)

    a = sub.add_parser("analyste", help="rapport KPI du lundi (brouillon Gmail à Rom)")
    a.add_argument("--dry-run", action="store_true", help="calculer et afficher, sans rien créer")
    a.add_argument("--jour", type=date.fromisoformat, default=None, help="date du rapport (AAAA-MM-JJ)")
    a.set_defaults(func=cmd_analyste)

    fi = sub.add_parser("finances", help="rapport financier du mois écoulé (brouillon Gmail à Rom)")
    fi.add_argument("--dry-run", action="store_true", help="calculer et afficher, sans rien créer")
    fi.add_argument("--mois", type=_mois, default=None, help="mois du rapport (AAAA-MM), défaut : mois écoulé")
    fi.set_defaults(func=cmd_finances)

    cr = sub.add_parser("concierge-retraiter", help="refaire passer un message transmis (fiche complétée)")
    cr.add_argument("message_id", type=int)
    cr.set_defaults(func=cmd_concierge_retraiter)

    sv = sub.add_parser("sauvegarde", help="sauvegarde chiffrée vers Google Drive")
    sv.set_defaults(func=cmd_sauvegarde)
    sk = sub.add_parser("sauvegarde-cle", help="créer la clé de chiffrement des sauvegardes (une fois)")
    sk.add_argument("--remplacer", action="store_true")
    sk.set_defaults(func=cmd_sauvegarde_cle)
    di = sub.add_parser("drive-init", help="autoriser le dépôt des sauvegardes sur Google Drive (une fois)")
    di.add_argument("--port", type=int, default=8765)
    di.set_defaults(func=cmd_drive_init)

    g = sub.add_parser("gmail-init", help="autoriser la création de brouillons Gmail (une fois)")
    g.add_argument("--port", type=int, default=8765)
    g.add_argument("--nouveau-client", action="store_true",
                   help="ressaisir l'identifiant et le code secret du client Google")
    g.set_defaults(func=cmd_gmail_init)

    ev = sub.add_parser("concierge-eval", help="mesurer le classement sur 36 messages factices (appels Claude réels)")
    ev.set_defaults(func=cmd_concierge_eval)

    s = sub.add_parser("secret-init", help="saisir un secret (clé API, wifi...) sans l'afficher")
    s.add_argument("nom")
    s.set_defaults(func=cmd_secret_init)

    for nom, etape in PAS_ENCORE.items():
        s = sub.add_parser(nom, help=f"(étape {etape}, pas encore disponible)")
        s.add_argument("--dry-run", action="store_true")
        s.set_defaults(func=lambda a, e=etape: print(f"Pas encore disponible (étape {e}).") or 1)

    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
