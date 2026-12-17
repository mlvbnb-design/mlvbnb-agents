"""Client Beds24 API V2 : jetons, quota de crédits, nouvelles tentatives, lecture des réservations.

Spécification : https://beds24.com/api/v2/apiV2.yaml (vérifiée le 2026-12-05).
- Jeton d'accès : en-tête `token`, obtenu via GET /authentication/token (en-tête `refreshToken`).
- Code d'invitation : GET /authentication/setup (en-tête `code`) -> refreshToken.
- Quota : l'API renvoie X-Five-Min-Limit-Remaining, X-Five-Min-Limit-Resets-In, X-Request-Cost
  (la spécification écrit X-FiveMinCreditLimit-* et X-RequestCost : les deux sont acceptés).
- Dates : `departure` = jour du départ (PriceLabs, lui, met la dernière nuit dans check_out).

Ce module ne contient AUCUNE écriture de réservation. Seules les données utiles sont
conservées : ni nom, ni e-mail, ni téléphone du voyageur.
"""
from __future__ import annotations

import json
import time
from collections import deque
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Callable, Iterable

import requests

from common.config import Logement, logement_par_room

BASE_URL = "https://api.beds24.com/v2"
STATUTS_RESERVES = {"confirmed", "new"}
MARGE_JETON_S = 300          # on renouvelle le jeton 5 min avant son expiration
SEUIL_CREDITS = 20           # en dessous, on attend la fin de la fenêtre de 5 min
BUDGET_MAISON = 60           # crédits / 5 min que s'autorise chaque processus si Beds24 ne dit rien
TENTATIVES = 3


class Beds24Erreur(RuntimeError):
    """Erreur d'accès à Beds24 (réseau, authentification, réponse invalide)."""


@dataclass(frozen=True)
class Reservation:
    id: int
    room_id: int
    logement: Logement
    arrivee: date
    depart: date
    statut: str
    canal: str
    nb_voyageurs: int
    annulee_le: datetime | None = None

    @property
    def reservee(self) -> bool:
        return self.statut in STATUTS_RESERVES


def _date(v: str | None) -> date | None:
    return date.fromisoformat(v[:10]) if v else None


def _datetime(v: str | None) -> datetime | None:
    if not v:
        return None
    try:
        d = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def normaliser(brute: dict[str, Any]) -> Reservation | None:
    """Réservation Beds24 -> Reservation. None si le logement n'est pas l'un des nôtres."""
    logement = logement_par_room(int(brute.get("roomId") or 0))
    if logement is None:
        return None
    canal = (brute.get("channel") or brute.get("apiSource") or "direct").lower()
    statut = (brute.get("status") or "").lower()
    annulee = _datetime(brute.get("cancelTime"))
    if statut == "cancelled" and annulee is None:
        annulee = _datetime(brute.get("modifiedTime"))
    return Reservation(
        id=int(brute["id"]),
        room_id=logement.beds24_room_id,
        logement=logement,
        arrivee=_date(brute.get("arrival")),
        depart=_date(brute.get("departure")),
        statut=statut,
        canal=canal,
        nb_voyageurs=int(brute.get("numAdult") or 0) + int(brute.get("numChild") or 0),
        annulee_le=annulee,
    )


class Beds24:
    def __init__(self, refresh_token: str, etat, session: requests.Session | None = None,
                 attendre: Callable[[float], None] = time.sleep,
                 horloge: Callable[[], float] = time.time):
        if not refresh_token:
            raise Beds24Erreur("BEDS24_REFRESH_TOKEN absent du .env (lancer : run.py beds24-init)")
        self._refresh = refresh_token
        self._etat = etat
        self._session = session or requests.Session()
        self._attendre = attendre
        self._horloge = horloge
        self.credits_restants: int | None = None
        self.credits_consommes = 0
        self.nb_requetes = 0
        self._fenetre: deque[tuple[float, int]] = deque()

    # ---------- jetons ----------
    def _jeton(self, forcer: bool = False) -> str:
        cache = self._etat.lire("beds24.jeton")
        if cache and not forcer:
            c = json.loads(cache)
            if c["expire"] - MARGE_JETON_S > self._horloge():
                return c["jeton"]
        donnees = self._appel("GET", "/authentication/token",
                              en_tetes={"refreshToken": self._refresh}, avec_jeton=False)
        if not donnees.get("token"):
            raise Beds24Erreur("Renouvellement du jeton Beds24 refusé")
        expire = self._horloge() + int(donnees.get("expiresIn") or 3600)
        self._etat.ecrire("beds24.jeton", json.dumps({"jeton": donnees["token"], "expire": expire}))
        return donnees["token"]

    @staticmethod
    def echanger_code_invitation(code: str, session: requests.Session | None = None) -> str:
        """Code d'invitation (valable 24 h) -> refresh token. Ne journalise rien."""
        s = session or requests.Session()
        r = s.request("GET", f"{BASE_URL}/authentication/setup",
                      headers={"code": code.strip(), "deviceName": "mlvbnb-agents"}, timeout=30)
        if r.status_code != 200:
            raise Beds24Erreur(f"Échange du code d'invitation refusé (HTTP {r.status_code})")
        refresh = (r.json() or {}).get("refreshToken")
        if not refresh:
            raise Beds24Erreur("Réponse Beds24 sans refreshToken")
        return refresh

    # ---------- requêtes ----------
    @staticmethod
    def _en_tete(r: requests.Response, *noms: str) -> str | None:
        return next((r.headers[n] for n in noms if r.headers.get(n) is not None), None)

    def _quota(self, r: requests.Response) -> None:
        # Noms réellement renvoyés (constaté le 2026-12-05) puis noms de la spécification.
        restants = self._en_tete(r, "X-Five-Min-Limit-Remaining", "X-FiveMinCreditLimit-Remaining")
        cout = self._en_tete(r, "X-Request-Cost", "X-RequestCost")
        maintenant = self._horloge()
        if cout is not None:
            try:
                c = int(float(cout))
                self.credits_consommes += c
                self._fenetre.append((maintenant, c))
            except ValueError:
                pass
        while self._fenetre and self._fenetre[0][0] < maintenant - 300:
            self._fenetre.popleft()
        if restants is not None and restants.lstrip("-").isdigit():
            self.credits_restants = int(restants)
        else:
            # Beds24 n'envoie pas toujours le reste du quota (constaté sur /bookings et
            # /bookings/messages) : on s'impose un budget maison sur 5 minutes glissantes.
            utilises = sum(c for _, c in self._fenetre)
            self.credits_restants = BUDGET_MAISON - utilises
            if self.credits_restants < SEUIL_CREDITS and self._fenetre:
                self._attendre(min(300.0, self._fenetre[0][0] + 300 - maintenant) + 1)
                return
        if self.credits_restants is not None and self.credits_restants < SEUIL_CREDITS:
            reset = self._en_tete(r, "X-Five-Min-Limit-Resets-In", "X-FiveMinCreditLimit-ResetsIn") or "60"
            self._attendre(min(float(reset) if reset.replace(".", "").isdigit() else 60, 300) + 1)

    def _appel(self, methode: str, chemin: str, params: dict | None = None,
               en_tetes: dict | None = None, avec_jeton: bool = True, corps: Any = None) -> dict:
        """GET : jusqu'à 3 tentatives. Écriture : une seule, sauf refus certain avant traitement
        (401 jeton expiré, 429 quota) ; une erreur réseau ou 5xx est ambiguë -> on n'insiste pas."""
        lecture = methode == "GET"
        derniere_erreur = ""
        jeton_renouvele = False
        for tentative in range(TENTATIVES):
            h = dict(en_tetes or {})
            if avec_jeton:
                h["token"] = self._jeton()
            try:
                r = self._session.request(methode, BASE_URL + chemin, params=params,
                                          headers=h, timeout=30,
                                          **({"json": corps} if corps is not None else {}))
            except requests.RequestException as e:
                derniere_erreur = f"réseau ({type(e).__name__})"
                if not lecture:
                    raise Beds24Erreur(f"{methode} {chemin} : {derniere_erreur}, envoi incertain")
                self._attendre(2 ** tentative * 2)
                continue
            self.nb_requetes += 1
            self._quota(r)
            if r.status_code == 401 and avec_jeton and not jeton_renouvele:
                self._jeton(forcer=True)
                jeton_renouvele = True
                continue
            if r.status_code >= 500 and not lecture:
                raise Beds24Erreur(f"{methode} {chemin} : HTTP {r.status_code}, envoi incertain")
            if r.status_code == 429 or r.status_code >= 500:
                derniere_erreur = f"HTTP {r.status_code}"
                self._attendre(2 ** tentative * 5)
                continue
            if r.status_code >= 400:
                raise Beds24Erreur(f"{methode} {chemin} : HTTP {r.status_code}")
            try:
                donnees = r.json()
            except ValueError:
                raise Beds24Erreur(f"{methode} {chemin} : réponse non JSON")
            if isinstance(donnees, dict) and donnees.get("success") is False:
                raise Beds24Erreur(f"{methode} {chemin} : success=false")
            return donnees
        raise Beds24Erreur(f"{methode} {chemin} : échec après {TENTATIVES} tentatives ({derniere_erreur})")

    def _pages(self, chemin: str, params: dict) -> Iterable[dict]:
        page = 1
        while True:
            p = dict(params)
            if page > 1:
                p["page"] = page
            donnees = self._appel("GET", chemin, params=p)
            yield from donnees.get("data") or []
            if not (donnees.get("pages") or {}).get("nextPageExists"):
                return
            page += 1
            if page > 50:
                raise Beds24Erreur(f"{chemin} : plus de 50 pages, arrêt par sécurité")

    # ---------- lecture des réservations ----------
    def reservations(self, logements: Iterable[Logement], depart_du: date, depart_au: date,
                     statuts: Iterable[str] = ("confirmed", "new", "request")) -> list[Reservation]:
        params = {
            "roomId": [l.beds24_room_id for l in logements],
            "departureFrom": depart_du.isoformat(),
            "departureTo": depart_au.isoformat(),
            "status": list(statuts),
        }
        resultat = []
        for brute in self._pages("/bookings", params):
            r = normaliser(brute)
            if r is not None:
                resultat.append(r)
        return resultat

    def reservation(self, booking_id: int) -> tuple[Reservation | None, str]:
        """Une réservation et le prénom du voyageur (seule donnée personnelle utilisée)."""
        for brute in self._pages("/bookings", {"id": [booking_id]}):
            return normaliser(brute), (brute.get("firstName") or "").strip()
        return None, ""

    # ---------- messages voyageurs ----------
    def messages(self, logements: Iterable[Logement] | None = None, booking_id: int | None = None,
                 age_max_jours: int = 2) -> list[MessageBeds24]:
        params: dict[str, Any] = {"maxAge": age_max_jours}
        if booking_id is not None:
            params["bookingId"] = [booking_id]
        if logements is not None:
            params["roomId"] = [l.beds24_room_id for l in logements]
        res = []
        for m in self._pages("/bookings/messages", params):
            if logements is not None and logement_par_room(int(m.get("roomId") or 0)) is None:
                continue
            res.append(MessageBeds24(id=int(m["id"]), booking_id=int(m.get("bookingId") or 0),
                                     room_id=int(m.get("roomId") or 0),
                                     source=(m.get("source") or "").lower(),
                                     moment=_datetime(m.get("time")),
                                     texte=m.get("message") or "", lu=bool(m.get("read"))))
        return sorted(res, key=lambda m: (m.moment or datetime.min.replace(tzinfo=timezone.utc), m.id))

    # ---------- les DEUX SEULES écritures autorisées (garde-fou n°3 du brief) ----------
    def envoyer_message(self, booking_id: int, texte: str) -> None:
        """Envoie un message au voyageur (réservations Airbnb / Booking.com uniquement)."""
        r = self._appel("POST", "/bookings/messages", corps=[{"bookingId": booking_id, "message": texte}])
        _verifier_ecriture(r)

    def marquer_lu(self, message_ids: list[int]) -> None:
        r = self._appel("POST", "/bookings/messages", corps=[{"id": i, "read": True} for i in message_ids])
        _verifier_ecriture(r)


@dataclass(frozen=True)
class MessageBeds24:
    id: int
    booking_id: int
    room_id: int
    source: str          # guest | host | internalNote | system
    moment: datetime | None
    texte: str
    lu: bool


def _verifier_ecriture(reponse: Any) -> None:
    """POST /bookings/messages renvoie une liste de résultats {success, ...} par élément."""
    elements = reponse if isinstance(reponse, list) else [reponse]
    if not elements or any(isinstance(e, dict) and e.get("success") is False for e in elements):
        raise Beds24Erreur("Beds24 a refusé l'écriture du message")
