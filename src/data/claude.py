"""Client Claude (API Anthropic) : sortie JSON structurée, journal des tokens, gestion des refus.

- Modèle : CLAUDE_MODEL (défaut claude-opus-5-5), effort bas (réponses courtes).
- Repli serveur en cas de refus de sécurité (`fallbacks: "default"`, bêta server-side-fallback).
- Chaque appel est compté dans la table `claude_usage` (pour le total du rapport du lundi).
- Aucun contenu de message n'est journalisé.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

import anthropic

from common.config import env
from common.logs import evenement

MODELE_DEFAUT = "claude-opus-5-5"
BETA_FALLBACK = "server-side-fallback-2026-07-01"


class ClaudeErreur(RuntimeError):
    pass


class ClaudeRefus(ClaudeErreur):
    """Le modèle a refusé la demande : on transmet à Rom."""


@dataclass
class Resultat:
    donnees: dict[str, Any]
    modele: str
    tokens_entree: int
    tokens_sortie: int
    tokens_cache: int


class Claude:
    def __init__(self, etat, client: Any | None = None, modele: str | None = None):
        self.etat = etat
        self.modele = modele or env("CLAUDE_MODEL", MODELE_DEFAUT)
        if client is None:
            cle = env("ANTHROPIC_API_KEY")
            if not cle:
                raise ClaudeErreur("ANTHROPIC_API_KEY absent du .env (lancer : run.py secret-init ANTHROPIC_API_KEY)")
            client = anthropic.Anthropic(api_key=cle, timeout=60.0, max_retries=2)
        self.client = client

    def json(self, agent: str, systeme: str, contenu: str, schema: dict,
             max_tokens: int = 2000, effort: str = "low") -> Resultat:
        try:
            r = self.client.beta.messages.create(
                model=self.modele,
                max_tokens=max_tokens,
                system=[{"type": "text", "text": systeme, "cache_control": {"type": "ephemeral"}}],
                messages=[{"role": "user", "content": contenu}],
                output_config={"effort": effort,
                               "format": {"type": "json_schema", "schema": schema}},
                betas=[BETA_FALLBACK],
                fallbacks="default",
            )
        except anthropic.AuthenticationError:
            raise ClaudeErreur("clé API Anthropic refusée")
        except anthropic.PermissionDeniedError:
            raise ClaudeErreur("clé API Anthropic sans permission (plafond de dépense atteint ?)")
        except anthropic.RateLimitError:
            raise ClaudeErreur("limite de débit Anthropic atteinte")
        except anthropic.APIStatusError as e:
            raise ClaudeErreur(f"erreur API Anthropic HTTP {e.status_code}")
        except anthropic.APIConnectionError:
            raise ClaudeErreur("Anthropic injoignable (réseau)")

        u = r.usage
        entree, sortie = u.input_tokens or 0, u.output_tokens or 0
        cache = (getattr(u, "cache_read_input_tokens", 0) or 0)
        ecriture = (getattr(u, "cache_creation_input_tokens", 0) or 0)
        self.etat.noter_usage_claude(agent, r.model, entree + ecriture, sortie, cache)
        evenement(agent, "appel_claude", modele=r.model, entree=entree, sortie=sortie,
                  cache=cache, stop=r.stop_reason, requete=getattr(r, "_request_id", None))

        if r.stop_reason == "refusal":
            raise ClaudeRefus("le modèle a refusé de traiter ce message")
        if r.stop_reason == "max_tokens":
            raise ClaudeErreur("réponse tronquée (max_tokens)")
        texte = next((b.text for b in r.content if getattr(b, "type", "") == "text"), None)
        try:
            donnees = json.loads(texte or "")
        except ValueError:
            raise ClaudeErreur("réponse non JSON")
        return Resultat(donnees, r.model, entree, sortie, cache)
