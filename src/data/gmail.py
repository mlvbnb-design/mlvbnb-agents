"""Client Gmail minimal : création de BROUILLONS uniquement (garde-fou n°1 du brief).

Ce module ne contient volontairement aucune fonction d'envoi. La portée OAuth demandée est
`gmail.compose` (création de brouillons) ; elle permettrait techniquement l'envoi, c'est donc le
code (et un test) qui garantit qu'aucun envoi n'existe.
"""
from __future__ import annotations

import base64
import time
from email.message import EmailMessage
from typing import Callable

import requests

TOKEN_URL = "https://oauth2.googleapis.com/token"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
DRAFTS_URL = "https://gmail.googleapis.com/gmail/v1/users/me/drafts"
PORTEE = "https://www.googleapis.com/auth/gmail.compose"


class GmailErreur(RuntimeError):
    pass


def construire_message(destinataire: str, objet: str, texte: str, copie: str | None = None,
                       html: str | None = None) -> str:
    m = EmailMessage()
    m["To"] = destinataire
    if copie:
        m["Cc"] = copie
    m["Subject"] = objet
    m.set_content(texte)
    if html:
        m.add_alternative(html, subtype="html")
    return base64.urlsafe_b64encode(m.as_bytes()).decode("ascii")


class AccesGoogle:
    """Renouvellement du jeton d'accès OAuth Google (commun à Gmail et Drive)."""
    COMMANDE_INIT = "gmail-init"

    def __init__(self, client_id: str, client_secret: str, refresh_token: str,
                 session: requests.Session | None = None, horloge: Callable[[], float] = time.time):
        if not (client_id and client_secret and refresh_token):
            raise GmailErreur(f"Accès Google absent du .env (lancer : run.py {self.COMMANDE_INIT})")
        self._id, self._secret, self._refresh = client_id, client_secret, refresh_token
        self._session = session or requests.Session()
        self._horloge = horloge
        self._jeton: str | None = None
        self._expire = 0.0

    def _jeton_acces(self) -> str:
        if self._jeton and self._expire - 60 > self._horloge():
            return self._jeton
        try:
            r = self._session.post(TOKEN_URL, data={
                "client_id": self._id, "client_secret": self._secret,
                "refresh_token": self._refresh, "grant_type": "refresh_token"}, timeout=30)
        except requests.RequestException as e:
            raise GmailErreur(f"Google injoignable ({type(e).__name__})")
        if r.status_code != 200:
            code = (r.json() if r.content else {}).get("error", f"HTTP {r.status_code}")
            raise GmailErreur(f"renouvellement de l'accès Google refusé ({code}) : relancer run.py {self.COMMANDE_INIT}")
        d = r.json()
        self._jeton = d["access_token"]
        self._expire = self._horloge() + int(d.get("expires_in", 3600))
        return self._jeton


class Gmail(AccesGoogle):
    def creer_brouillon(self, destinataire: str, objet: str, texte: str,
                        copie: str | None = None, html: str | None = None) -> str:
        """Crée un brouillon et renvoie son identifiant. N'envoie rien."""
        brut = construire_message(destinataire, objet, texte, copie, html)
        try:
            r = self._session.post(DRAFTS_URL, json={"message": {"raw": brut}},
                                   headers={"Authorization": f"Bearer {self._jeton_acces()}"}, timeout=30)
        except requests.RequestException as e:
            raise GmailErreur(f"Gmail injoignable ({type(e).__name__})")
        if r.status_code not in (200, 201):
            raise GmailErreur(f"création du brouillon refusée (HTTP {r.status_code})")
        return r.json().get("id", "")


# ---------- autorisation initiale (une seule fois, via un tunnel SSH) ----------
def autoriser(client_id: str, client_secret: str, port: int = 8765,
              afficher: Callable[[str], None] = print, portee: str = PORTEE,
              nom_permission: str = "gérer les brouillons") -> str:
    """Flux OAuth « application de bureau » avec PKCE et redirection locale.
    Le serveur écoute sur 127.0.0.1:port ; Rom ouvre l'URL dans le navigateur de son PC,
    la redirection revient au serveur par le tunnel `ssh -L port:127.0.0.1:port`."""
    import hashlib
    import secrets
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from urllib.parse import parse_qs, urlencode, urlparse

    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    etat = secrets.token_urlsafe(16)
    redirection = f"http://127.0.0.1:{port}"
    url = AUTH_URL + "?" + urlencode({
        "client_id": client_id, "redirect_uri": redirection, "response_type": "code",
        "scope": portee, "access_type": "offline", "prompt": "consent",
        "code_challenge": challenge, "code_challenge_method": "S256", "state": etat,
        "login_hint": "mlvbnb@gmail.com"})
    recu: dict[str, str] = {}

    class Gestion(BaseHTTPRequestHandler):
        def do_GET(self):
            q = parse_qs(urlparse(self.path).query)
            if "code" in q or "error" in q:
                recu.update({k: v[0] for k, v in q.items()})
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write("<h2>C'est bon : vous pouvez fermer cet onglet et revenir au terminal.</h2>"
                             .encode("utf-8"))

        def log_message(self, *args):
            pass

    serveur = HTTPServer(("127.0.0.1", port), Gestion)
    serveur.timeout = 600
    afficher("Ouvrez ce lien dans le navigateur de votre PC et connectez-vous avec mlvbnb@gmail.com :\n")
    afficher(url + "\n")
    while not recu:
        serveur.handle_request()
    serveur.server_close()
    if recu.get("error") or recu.get("state") != etat:
        raise GmailErreur(f"autorisation refusée ou invalide ({recu.get('error', 'état incorrect')})")
    r = requests.post(TOKEN_URL, data={
        "client_id": client_id, "client_secret": client_secret, "code": recu["code"],
        "code_verifier": verifier, "grant_type": "authorization_code", "redirect_uri": redirection},
        timeout=30)
    if r.status_code != 200:
        raise GmailErreur(f"échange du code refusé (HTTP {r.status_code})")
    d = r.json()
    if portee not in d.get("scope", ""):
        raise GmailErreur(f"la permission « {nom_permission} » n'a pas été accordée (case à cocher)")
    if not d.get("refresh_token"):
        raise GmailErreur("Google n'a pas fourni d'accès durable (refresh token)")
    return d["refresh_token"]
