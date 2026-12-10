from pydantic import BaseModel, Field

from connectors.models import Provenance


class ErpPage(BaseModel):
    """Une page de résultats ERP, avec la provenance (endpoint + filtres réellement envoyés)."""

    endpoint: str
    total: int
    limit: int
    offset: int
    items: list[dict]
    next_offset: int | None = None
    provenance: Provenance
    extra: dict = Field(default_factory=dict)   # ex. contract_id / valid_from / valid_to d'une liste de prix
    # Sommes calculées par le connecteur (jamais par le LLM) sur les lignes de CETTE page, pour les colonnes additives.
    totals: dict[str, float] = Field(default_factory=dict)
    complete: bool = True                       # vrai si la page contient TOUS les résultats : alors `totals` est le total exact
