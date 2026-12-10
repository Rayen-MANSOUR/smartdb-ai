"""Permissions. Il n'y a pas encore d'identité utilisateur dans l'application (RBAC prévu en phase 7) : cette politique
est un crochet réel (niveau d'habilitation + liste de refus) dont la valeur par défaut est permissive pour la démonstration."""
import os
from dataclasses import dataclass, field

from connectors.exceptions import AccessDenied

LEVELS = {"public": 0, "internal": 1, "confidential": 2}


@dataclass(frozen=True)
class Principal:
    """Qui appelle. `clearance` : niveau maximal de sensibilité accessible."""

    name: str = "assistant"
    clearance: str = "confidential"
    denied_sources: frozenset[str] = field(default_factory=frozenset)


def default_principal() -> Principal:
    """Configuration : CONNECTORS_CLEARANCE (public|internal|confidential) et CONNECTORS_DENY_SOURCES (ids séparés par des virgules)."""
    clearance = os.getenv("CONNECTORS_CLEARANCE", "confidential")
    if clearance not in LEVELS:
        raise ValueError(f"CONNECTORS_CLEARANCE invalide : {clearance!r}")
    deny = frozenset(x.strip() for x in os.getenv("CONNECTORS_DENY_SOURCES", "").split(",") if x.strip())
    return Principal(clearance=clearance, denied_sources=deny)


def check_access(principal: Principal, source_id: str, sensitivity: str = "internal") -> None:
    if source_id in principal.denied_sources:
        raise AccessDenied(f"accès refusé à la source « {source_id} »")
    if LEVELS.get(sensitivity, 2) > LEVELS[principal.clearance]:
        raise AccessDenied(f"accès refusé : la source « {source_id} » est {sensitivity} (habilitation : {principal.clearance})")
