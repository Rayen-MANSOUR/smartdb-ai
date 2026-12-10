"""Modèles communs : la provenance d'une information, identique pour toutes les sources."""
from typing import Literal

from pydantic import BaseModel, Field

SourceType = Literal["postgres", "datalake", "sharepoint", "erp", "analytics"]


class Provenance(BaseModel):
    """D'où vient une information. Produite par les outils (jamais par le LLM) et transmise telle quelle à l'API et au Critic."""

    source_type: SourceType
    source_id: str                          # id du catalogue : docs_contracts, erp_invoices, pg_orders, consumption_2025…
    tool: str | None = None                 # outil MCP qui a produit l'information
    document_id: str | None = None          # doc_id du manifest SharePoint
    title: str | None = None
    path: str | None = None                 # chemin dans la bibliothèque (affichage)
    page: int | None = None                 # PDF
    section: str | None = None              # titre de section Word
    sheet: str | None = None                # feuille Excel
    table: str | None = None                # table PostgreSQL ou numéro de tableau dans un document
    query: str | None = None                # requête SQL exécutée
    endpoint: str | None = None             # endpoint ERP : /erp/v1/invoices
    entity_ids: list[str] = Field(default_factory=list)  # identifiants métier concernés (SUP-003, PO-2024-000013…)
    version: str | None = None              # version / période de validité du document

    def key(self) -> tuple:
        """Clé de dédoublonnage : une même référence n'est listée qu'une fois."""
        return (self.source_type, self.source_id, self.document_id, self.page, self.section, self.sheet, self.table, self.query,
                self.endpoint)

    def compact(self) -> dict:
        return self.model_dump(exclude_none=True, exclude_defaults=True) | {"source_type": self.source_type, "source_id": self.source_id}
