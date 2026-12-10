"""Contexte commun transmis aux agents : la date de référence des données (« aujourd'hui » pour l'entreprise) et son glossaire.

Sans date, un agent ne peut pas répondre à « le contrat actuellement en vigueur » : il ne sait pas quel jour on est. La date vient du
profil d'entreprise (date fixée, sinon `as_of` le plus récent du catalogue), surchargeable par REFERENCE_DATE ; elle n'est jamais codée
pour une question ou un fournisseur."""
import os

from company import get_profile


def reference_date() -> str:
    env = os.getenv("REFERENCE_DATE")
    if env:
        return env
    profile = get_profile()
    return profile.reference_date or profile.default_reference_date()


def with_reference_date(prompt: str) -> str:
    day = reference_date()
    semantic = get_profile().semantic_block()
    parts = [prompt]
    if day:
        parts.append(f"Date de référence des données (aujourd'hui) : {day}.")
    if semantic:
        parts.append(semantic)
    return "\n\n".join(parts)
