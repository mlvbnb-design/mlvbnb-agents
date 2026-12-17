"""Client PriceLabs Customer API, LECTURE SEULE (garde-fou du brief).

Ce module n'expose que des GET. Les appels d'écriture de l'API (prix, overrides, listings)
n'existent pas ici ; un test vérifie qu'aucune méthode POST/DELETE n'est utilisée.
Limites PriceLabs : 60 requêtes/min, 1000/h.

Constaté sur les vraies données (2026-12-08) :
- `check_out` est la DERNIÈRE NUIT (départ = check_out + 1 jour) ; `no_of_days` = nuits.
- `cancelled_on` vaut parfois 1970-01-01 : date d'annulation inconnue.
- `occupancy_next_30` et consorts sont des chaînes du type « 86 % ».
- `neighborhood_data` : séries quotidiennes (≈180 jours passés + 360 futurs) par catégorie
  de taille (nombre de chambres, -1 = chambre seule) ; chaque série est enveloppée dans une liste.
"""
from __future__ import annotations

import time
from typing import Callable

import requests

BASE_URL = "https://api.pricelabs.co"
PMS = "beds24"


class PriceLabsErreur(RuntimeError):
    pass


class PriceLabs:
    def __init__(self, cle: str, session: requests.Session | None = None,
                 attendre: Callable[[float], None] = time.sleep):
        if not cle:
            raise PriceLabsErreur("Clé PriceLabs absente du .env (run.py secret-init PRICELABS_API_KEY)")
        self._cle = cle
        self._session = session or requests.Session()
        self._attendre = attendre
        self.nb_requetes = 0

    def _get(self, chemin: str, params: dict | None = None) -> dict:
        for essai in range(3):
            try:
                r = self._session.get(f"{BASE_URL}{chemin}", params=params,
                                      headers={"X-API-Key": self._cle}, timeout=300)
            except requests.RequestException as e:
                if essai == 2:
                    raise PriceLabsErreur(f"PriceLabs injoignable ({type(e).__name__})")
                self._attendre(10 * (essai + 1))
                continue
            self.nb_requetes += 1
            if r.status_code == 429 or r.status_code >= 500:
                if essai == 2:
                    raise PriceLabsErreur(f"PriceLabs indisponible (HTTP {r.status_code})")
                self._attendre(30 * (essai + 1))
                continue
            if r.status_code != 200:
                raise PriceLabsErreur(f"PriceLabs a refusé la requête {chemin} (HTTP {r.status_code})")
            return r.json()
        raise PriceLabsErreur("PriceLabs : échec après 3 essais")

    def annonces(self) -> list[dict]:
        return self._get("/v1/listings").get("listings", [])

    def reservations(self, du: str, au: str) -> list[dict]:
        """Réservations (toutes annonces beds24) dont l'arrivée est dans [du, au], toutes pages."""
        tout, decalage = [], 0
        while True:
            d = self._get("/v1/reservation_data", {"pms": PMS, "start_date": du, "end_date": au,
                                                    "limit": 100, "offset": decalage})
            tout += d.get("data", [])
            if not d.get("next_page"):
                return tout
            decalage += 100

    def voisinage(self, listing_id: str) -> dict:
        d = self._get("/v1/neighborhood_data", {"pms": PMS, "listing_id": listing_id})
        d = d.get("data", d)
        return d.get("data", d) if "Future Occ/New/Canc" not in d else d
