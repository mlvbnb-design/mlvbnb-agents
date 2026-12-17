"""Mise en forme du planning : message pour l'intervenante (vouvoiement, consigne de Rom du
2026-12-07, qui remplace le tutoiement du brief) + bloc pour Rom."""
from __future__ import annotations

from dataclasses import dataclass

from common.timeutil import MOIS, court
from .planning import CRENEAU, Planning

SEPARATEUR_ROM = "----- FIN DE LA NOTE POUR ROM (à supprimer avant envoi) -----"


@dataclass
class Message:
    objet: str
    corps: str


def _periode(p: Planning) -> str:
    if p.lundi.month == p.dimanche.month:
        return f"du {p.lundi.day} au {p.dimanche.day} {MOIS[p.dimanche.month - 1]}"
    return (f"du {p.lundi.day} {MOIS[p.lundi.month - 1]} "
            f"au {p.dimanche.day} {MOIS[p.dimanche.month - 1]}")


def au(nom: str) -> str:
    """« Le Moulin Haut » -> « au Moulin Haut »."""
    if nom.startswith("Le "):
        return "au " + nom[3:]
    if nom.startswith("La "):
        return "à la " + nom[3:]
    return "à " + nom


def phrase(texte: str) -> str:
    """Termine par un point, sans doubler celui d'une abréviation (« déc. »)."""
    return texte if texte.endswith(".") else texte + "."


def note_pour_rom(p: Planning) -> list[str]:
    lignes = []
    lignes += [f"- Donnée incohérente : {m}" for m in p.incoherences]
    lignes += [f"- {m}" for m in p.demandes_en_attente]
    return lignes


def rediger(p: Planning, prenom: str, signature: str) -> Message:
    objet = f"Planning ménage {_periode(p)}"
    l: list[str] = []

    rom = note_pour_rom(p)
    if rom:
        l += ["NOTE POUR ROM :", *rom, SEPARATEUR_ROM, ""]

    l += [f"Bonjour {prenom},", ""]

    if not p.interventions:
        l += [f"Pas de ménage prévu la semaine {_periode(p)}."]
    else:
        n = len(p.interventions)
        l += [f"Voici le planning ménage de la semaine {_periode(p)} : "
              f"{n} ménage{'s' if n > 1 else ''}, créneau {CRENEAU} à chaque fois.", ""]
        for i in p.interventions:
            suite = (f"prochaine arrivée {court(i.prochaine_arrivee, avec_jour=False)}"
                     if i.prochaine_arrivee else "pas d'arrivée prévue pour l'instant")
            if i.rotation_serree:
                suite = "arrivée le jour même à 15h, logement à finir avant"
            voy = f"{i.nb_voyageurs} voyageur{'s' if i.nb_voyageurs > 1 else ''}"
            l.append(phrase(f"- {court(i.jour).capitalize()} : {i.logement.nom} ({voy}), {suite}"))

    points = []
    if p.rotations_serrees:
        jours = ", ".join(f"{court(i.jour)} ({i.logement.nom})" for i in p.rotations_serrees)
        points.append(f"Attention, rotation serrée {jours} : les voyageurs suivants arrivent à 15h.")
    for j in p.jours_doubles:
        points.append(f"Le {court(j)}, il y a les deux logements à faire.")
    for a in p.annulations:
        points.append(phrase(f"Réservation annulée : plus de ménage {au(a.logement.nom)} "
                             f"le {court(a.jour_menage)}"))
    if points:
        l += ["", *points]

    if p.interventions:
        l += ["", "Les codes d'accès arrivent comme d'habitude par Beds24 la veille.",
              "Pouvez-vous me confirmer que c'est bon pour vous et l'équipe ? Répondez simplement OK."]
    l += ["", "Merci !", signature]
    return Message(objet=objet, corps="\n".join(l))
