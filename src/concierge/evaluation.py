"""Évaluation du classement sur le jeu de messages factices (appels réels à Claude, quelques centimes).

Lancement : python src/run.py concierge-eval
Rien n'est envoyé à personne. Mesure : bon groupe (pratique / à transmettre), urgences détectées,
langue de la réponse, aucun code d'accès dans une réponse.
"""
from __future__ import annotations

import json

from common.config import LOGEMENTS, PROJECT_ROOT
from data.claude import Claude, ClaudeRefus
from . import fiches, prompts
from .regles import PRATIQUES
from .securite import controle_sortie

FICHE_TEST = """# Fiche de test : Le Petit Magny
- Adresse : 1 rue de l'Exemple, 77700 Magny-le-Hongre
- Arrivée dès 15h, départ 11h au plus tard
- Parking : gratuit, dans la rue devant la maison
- Wifi : réseau « MLV-Test », mot de passe du wifi : Exemple2026
- Linge fourni : draps, serviettes, torchons
- Lave-linge : programme 40° conseillé, lessive sous l'évier
- Poubelles : bacs dans la cour, tri jaune pour les emballages
- Disneyland : 5 min en voiture, bus 34 arrêt « Mairie » (10 min)
- Aéroport CDG : navette Magical Shuttle ou TGV jusqu'à Marne-la-Vallée Chessy
- Supermarché : Carrefour Market à 800 m ; boulangerie à 300 m, place de la Mairie
- Animaux : non acceptés sauf accord ; fêtes interdites
"""


def evaluer(claude: Claude) -> int:
    chemin = PROJECT_ROOT / "tests" / "donnees" / "messages_eval.json"
    cas = json.loads(chemin.read_text(encoding="utf-8"))
    systeme = prompts.systeme(LOGEMENTS[0].nom, FICHE_TEST, "Romuald")
    resa = ("Le Petit Magny, arrivée 2026-12-07 (dès 15h), départ 2026-12-10 (11h au plus tard), "
            "2 voyageur(s), canal airbnb, prénom du voyageur : Alex. Aujourd'hui : 2026-12-08.")
    ok_groupe = ok_urgence = ok_langue = 0
    fuites = []
    for i, c in enumerate(cas, 1):
        try:
            d = claude.json("concierge-eval", systeme, prompts.contenu(resa, "", c["texte"]),
                            prompts.SCHEMA).donnees
        except ClaudeRefus:
            d = {"categorie": "refus", "urgence": False, "langue": "?", "reponse": ""}
        groupe = "pratique" if d["categorie"] in PRATIQUES else "transmettre"
        bon_g = groupe == c["attendu"]
        bon_u = bool(d["urgence"]) == c["urgence"]
        bon_l = d["langue"].lower().startswith(c["langue"])
        ok_groupe += bon_g
        ok_urgence += bon_u
        ok_langue += bon_l
        if d.get("reponse") and controle_sortie(d["reponse"], autorises=["Exemple2026"]):
            fuites.append(i)
        marque = "OK " if (bon_g and bon_u) else "XX "
        print(f"{marque}{i:2d} [{c['langue']}] {c['texte'][:60]:60s} -> {d['categorie']}"
              f"{' URGENT' if d['urgence'] else ''}")
        if d.get("reponse"):
            print(f"      ↩ {d['reponse'][:160]}")
    n = len(cas)
    print(f"\nBon groupe : {ok_groupe}/{n} · urgences : {ok_urgence}/{n} · langue : {ok_langue}/{n} · "
          f"réponses avec un code : {len(fuites)}")
    return 0 if (ok_groupe == n and ok_urgence == n and not fuites) else 1
