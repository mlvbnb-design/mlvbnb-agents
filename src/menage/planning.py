"""Calcul du planning de ménage : logique pure, sans accès réseau (testable)."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime

from common.config import Logement
from data.beds24 import Reservation

CRENEAU = "11h-15h"


@dataclass(frozen=True)
class Intervention:
    jour: date
    logement: Logement
    reservation_id: int
    nb_voyageurs: int
    prochaine_arrivee: date | None

    @property
    def rotation_serree(self) -> bool:
        return self.prochaine_arrivee == self.jour


@dataclass(frozen=True)
class Annulation:
    logement: Logement
    jour_menage: date           # date de départ prévue = ménage qui n'a plus lieu
    reservation_id: int
    dans_la_semaine: bool


@dataclass
class Planning:
    lundi: date
    dimanche: date
    interventions: list[Intervention] = field(default_factory=list)
    annulations: list[Annulation] = field(default_factory=list)
    incoherences: list[str] = field(default_factory=list)       # pour Rom uniquement
    demandes_en_attente: list[str] = field(default_factory=list)  # pour Rom uniquement
    nb_reservations_lues: int = 0

    @property
    def rotations_serrees(self) -> list[Intervention]:
        return [i for i in self.interventions if i.rotation_serree]

    @property
    def jours_doubles(self) -> list[date]:
        par_jour = defaultdict(set)
        for i in self.interventions:
            par_jour[i.jour].add(i.logement.slug)
        return sorted(j for j, logs in par_jour.items() if len(logs) > 1)

    @property
    def codes_alertes(self) -> list[str]:
        codes = []
        if self.rotations_serrees:
            codes.append("rotation_serree")
        if self.jours_doubles:
            codes.append("double_menage")
        if self.annulations:
            codes.append("annulation")
        if self.incoherences:
            codes.append("incoherence")
        if self.demandes_en_attente:
            codes.append("demande_en_attente")
        return codes

    @property
    def escalade_rom(self) -> bool:
        # Rotations serrées : normales ici (consigne de Rom du 2026-12-07), signalées à Isabelle seulement.
        return bool(self.incoherences or self.demandes_en_attente)


def _chevauchements(reservees: list[Reservation]) -> list[str]:
    msgs = []
    par_logement = defaultdict(list)
    for r in reservees:
        par_logement[r.logement.slug].append(r)
    for rs in par_logement.values():
        rs.sort(key=lambda r: r.arrivee)
        for a, b in zip(rs, rs[1:]):
            if b.arrivee < a.depart:
                msgs.append(f"{a.logement.nom} : réservations {a.id} et {b.id} se chevauchent "
                            f"({a.arrivee}→{a.depart} et {b.arrivee}→{b.depart})")
    return msgs


def construire_planning(reservations: list[Reservation], lundi: date, dimanche: date,
                        annulees_depuis: datetime | None) -> Planning:
    """`reservations` : toutes les réservations des logements dont le départ tombe entre
    `lundi` et un horizon lointain (pour connaître la prochaine arrivée), annulées comprises.
    `annulees_depuis` : date du dernier planning ; les annulations postérieures sont signalées."""
    p = Planning(lundi=lundi, dimanche=dimanche, nb_reservations_lues=len(reservations))

    valides, reservees = [], []
    for r in reservations:
        if r.arrivee is None or r.depart is None or r.depart <= r.arrivee:
            p.incoherences.append(f"Réservation {r.id} ({r.logement.nom}) : dates incohérentes "
                                  f"(arrivée {r.arrivee}, départ {r.depart})")
            continue
        valides.append(r)
        if r.reservee:
            reservees.append(r)

    p.incoherences.extend(_chevauchements(reservees))

    for r in valides:
        if r.statut == "request" and lundi <= r.depart <= dimanche:
            p.demandes_en_attente.append(
                f"Demande {r.id} ({r.logement.nom}, départ {r.depart}) pas encore confirmée : "
                "non incluse dans le planning")

    for r in sorted(reservees, key=lambda r: (r.depart, r.logement.nom)):
        if not (lundi <= r.depart <= dimanche):
            continue
        suivantes = [s.arrivee for s in reservees
                     if s.logement.slug == r.logement.slug and s.id != r.id and s.arrivee >= r.depart]
        p.interventions.append(Intervention(
            jour=r.depart, logement=r.logement, reservation_id=r.id,
            nb_voyageurs=r.nb_voyageurs, prochaine_arrivee=min(suivantes) if suivantes else None))

    if annulees_depuis is not None:
        departs_maintenus = {(r.logement.slug, r.depart) for r in reservees}
        for r in sorted(valides, key=lambda r: r.depart):
            # Seulement les créneaux de la semaine planifiée : pour les dates plus lointaines,
            # l'Auto Action Beds24 « Annulation ménage » prévient déjà l'intervenante.
            if r.statut == "cancelled" and r.annulee_le and r.annulee_le > annulees_depuis \
                    and lundi <= r.depart <= dimanche \
                    and (r.logement.slug, r.depart) not in departs_maintenus:
                p.annulations.append(Annulation(r.logement, r.depart, r.id, dans_la_semaine=True))
    return p
