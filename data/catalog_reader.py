"""Lecture du catalogue de sources, partagée par l'API, le Discovery Agent et les serveurs MCP.

Le catalogue est celui du profil d'entreprise actif (company.get_profile()) ; CATALOG_PATH reste le catalogue par défaut (NovaTel).

Module neutre : il n'importe aucun serveur MCP, pour que l'API et les agents n'en dépendent pas.
"""
from pathlib import Path

from company import get_profile

CATALOG_PATH = Path(__file__).resolve().parent / "catalog.json"


def load_catalog() -> list[dict]:
    return get_profile().load_catalog()
