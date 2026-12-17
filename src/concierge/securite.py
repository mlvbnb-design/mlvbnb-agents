"""Garde-fous texte : masquage des codes d'accès et contrôle des réponses avant envoi.

Les messages automatiques de Beds24 (étape 4 : code de boîte à clés) peuvent se trouver dans
l'historique de conversation. On masque donc tout code AVANT d'envoyer l'historique à Claude
ou à Telegram, et on bloque toute réponse qui ressemblerait à un code d'accès.
"""
from __future__ import annotations

import re

# Mots qui annoncent un code d'accès (FR, EN, ES, IT, DE, PT).
_MOTS_CODE = (
    r"code|digicode|boîte\s+à\s+clés?|boite\s+a\s+cles?|boîte\s+à\s+clefs?|cadenas|armoire|"
    r"key\s*box|lock\s*box|key\s*safe|keysafe|key\s*lock|keypad|pin|passcode|door\s+code|"
    r"c[oó]digo|caja\s+de\s+llaves|candado|codice|cassetta|schl[uü]ssel(?:safe|kasten|box)?|"
    r"zugangscode|c[oó]digo\s+de\s+acesso"
)
# Mot-clé, puis jusqu'à ~25 caractères, puis une suite contenant au moins 3 chiffres.
_CODE = re.compile(
    rf"(?i)\b(?:{_MOTS_CODE})\b[^\n\d]{{0,25}}((?:[A-Z]?\d[\s\-]?){{3,}}[A-Z#*]?)")
# Suite de chiffres isolée encadrée par # ou * (claviers) : « 1234# », « *4521 ».
_CLAVIER = re.compile(r"(?<![\w])[#*]?\d{3,8}[#*](?![\w])|(?<![\w])[#*]\d{3,8}(?![\w])")

MASQUE = "[code masqué]"

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_TELEPHONE = re.compile(r"(?<!\w)(?:\+|00)?\d[\d\s.\-()]{7,}\d(?!\w)")


def masquer_coordonnees(texte: str) -> str:
    """E-mails et téléphones retirés (pour Telegram et pour Claude)."""
    return _TELEPHONE.sub("[téléphone masqué]", _EMAIL.sub("[e-mail masqué]", texte))


def masquer_codes(texte: str) -> str:
    texte = _CODE.sub(lambda m: m.group(0).replace(m.group(1).strip(), MASQUE), texte)
    return _CLAVIER.sub(MASQUE, texte)


def contient_code(texte: str) -> bool:
    return bool(_CODE.search(texte) or _CLAVIER.search(texte))


def controle_sortie(reponse: str, codes_interdits: list[str] | None = None,
                    autorises: list[str] | None = None) -> str | None:
    """Renvoie la raison du blocage, ou None si la réponse peut être proposée.
    `autorises` : valeurs légitimes à ignorer pendant le contrôle (mot de passe wifi de la fiche)."""
    if not reponse.strip():
        return "réponse vide"
    a_controler = reponse
    for a in autorises or []:
        if a:
            a_controler = a_controler.replace(a, "")
    if contient_code(a_controler):
        return "la réponse semble contenir un code d'accès"
    for c in codes_interdits or []:
        if c and c in reponse:
            return "la réponse contient un code d'accès connu"
    if MASQUE in reponse:
        return "la réponse reprend un code masqué"
    return None
