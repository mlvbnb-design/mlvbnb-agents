"""Google Drive, portée `drive.file` : l'agent ne voit et ne touche QUE les fichiers qu'il a
lui-même créés (le dossier de sauvegardes), jamais le reste du Drive de Rom."""
from __future__ import annotations

import json

import requests

from .gmail import AccesGoogle, GmailErreur

PORTEE_DRIVE = "https://www.googleapis.com/auth/drive.file"
API = "https://www.googleapis.com/drive/v3/files"
UPLOAD = "https://www.googleapis.com/upload/drive/v3/files?uploadType=multipart&fields=id,name"
TYPE_DOSSIER = "application/vnd.google-apps.folder"


class Drive(AccesGoogle):
    COMMANDE_INIT = "drive-init"

    def _req(self, methode: str, url: str, **kw) -> requests.Response:
        kw.setdefault("timeout", 120)
        en_tetes = {"Authorization": f"Bearer {self._jeton_acces()}", **kw.pop("headers", {})}
        try:
            r = self._session.request(methode, url, headers=en_tetes, **kw)
        except requests.RequestException as e:
            raise GmailErreur(f"Google Drive injoignable ({type(e).__name__})")
        if r.status_code not in (200, 204):
            raise GmailErreur(f"Google Drive a refusé la requête (HTTP {r.status_code})")
        return r

    def lister(self, requete: str) -> list[dict]:
        r = self._req("GET", API, params={"q": requete, "fields": "files(id,name,createdTime)",
                                          "orderBy": "createdTime desc", "pageSize": 200, "spaces": "drive"})
        return r.json().get("files", [])

    def dossier(self, nom: str) -> str:
        """Identifiant du dossier (créé par l'agent) ; le crée s'il n'existe pas."""
        trouves = self.lister(f"name = '{nom}' and mimeType = '{TYPE_DOSSIER}' and trashed = false")
        if trouves:
            return trouves[0]["id"]
        r = self._req("POST", API, params={"fields": "id"}, json={"name": nom, "mimeType": TYPE_DOSSIER})
        return r.json()["id"]

    def deposer(self, nom: str, contenu: bytes, dossier_id: str) -> str:
        limite = "mlvbnb-limite-7f3a"
        meta = json.dumps({"name": nom, "parents": [dossier_id]})
        corps = (f"--{limite}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{meta}\r\n"
                 f"--{limite}\r\nContent-Type: application/octet-stream\r\n\r\n").encode() \
            + contenu + f"\r\n--{limite}--\r\n".encode()
        r = self._req("POST", UPLOAD, data=corps, timeout=600,
                      headers={"Content-Type": f"multipart/related; boundary={limite}"})
        return r.json()["id"]

    def supprimer(self, fichier_id: str) -> None:
        self._req("DELETE", f"{API}/{fichier_id}")
