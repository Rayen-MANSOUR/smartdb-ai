"""SharePoint MCP Server : bibliothèque documentaire (simulée dans MinIO) en lecture seule.

Le contenu des documents est une DONNÉE NON FIABLE : chaque extrait porte `untrusted: true`, un avis et d'éventuels
`warnings` (instructions suspectes détectées). Aucun outil n'écrit, ne télécharge vers l'extérieur ni n'exécute quoi que ce soit.
Les identifiants de documents sont validés ; les chemins ne viennent que du manifest. Remplaçable par Microsoft Graph plus tard
(interface `DocumentLibrary`) sans changer ces outils.
"""
from typing import Annotated

from fastmcp.exceptions import ToolError
from pydantic import Field

from connectors.exceptions import ConnectorError, SourceUnavailable
from connectors.sharepoint.mock_connector import MinioSharePoint
from mcp_servers.common import SOURCE_DOWN_PREFIX, create_server, serve

_lib: MinioSharePoint | None = None


def library() -> MinioSharePoint:
    global _lib
    if _lib is None:
        _lib = MinioSharePoint()
    return _lib


def _ready() -> None:
    if not library().health():
        raise RuntimeError("bibliothèque indisponible")


mcp = create_server("sharepoint", ready_check=_ready)

DocId = Annotated[str, Field(description="Identifiant du manifest, ex. DOC-CTR-2023-001", min_length=1, max_length=80)]
Limit = Annotated[int, Field(ge=1, le=50)]
Day = Annotated[str | None, Field(description="Date AAAA-MM-JJ", max_length=10)]


def _guard(fn, *a, **k):
    """Erreurs du connecteur -> messages lisibles par le modèle ; panne de stockage -> signal « source indisponible »."""
    try:
        return fn(*a, **k)
    except SourceUnavailable as e:
        raise ToolError(f"{SOURCE_DOWN_PREFIX}: SharePoint (MinIO) est injoignable") from e
    except ConnectorError as e:
        raise ToolError(str(e)) from e


def _doc(d) -> dict:
    return {**d.model_dump(), "provenance": d.provenance().compact()}


@mcp.tool
def list_libraries() -> list[dict]:
    """Bibliothèques documentaires (Achats, Maintenance, SupplyChain…) : nombre de documents, types et domaines."""
    return [lib.model_dump() for lib in _guard(library().list_libraries)]


@mcp.tool
def list_documents(library_name: str | None = None, folder: str | None = None, doc_type: str | None = None,
                   domain: str | None = None, limit: Limit = 20, offset: Annotated[int, Field(ge=0)] = 0) -> dict:
    """Liste paginée des documents (métadonnées seulement). Filtres : bibliothèque, dossier, type (contract, audit_report, policy,
    datasheet, maintenance_procedure, substitution_procedure, supply_procedure, budget ; un mot du type suffit : « audit »), domaine."""
    docs, total = _guard(library().list_documents, library_name, folder, doc_type, domain, limit, offset)
    return {"total": total, "offset": offset, "documents": [_doc(d) for d in docs]}


@mcp.tool
def search_documents(query: str | None = None, doc_type: str | None = None, domain: str | None = None, entity_id: str | None = None,
                     valid_on: Day = None, search_content: bool = False, limit: Limit = 10) -> list[dict]:
    """Recherche par mots-clés (titre, type, chemin, entités), type, domaine, entité (SUP-001, CTR-…, REF-…), date de validité
    (YYYY-MM-DD). search_content=true cherche aussi dans le texte et renvoie des extraits avec page/section."""
    hits = _guard(library().search, query, doc_type, domain, entity_id, valid_on, search_content, limit)
    return [{"document": _doc(h.document), "score": h.score, "matched_in": h.matched_in, "snippets": h.snippets} for h in hits]


@mcp.tool
def get_document_metadata(document_id: DocId) -> dict:
    """Métadonnées d'un document : type, domaine, entités liées, validité, taille, version."""
    return _doc(_guard(library().get_metadata, document_id))


@mcp.tool
def read_document(document_id: DocId, max_chars: Annotated[int, Field(ge=200, le=24000)] = 6000) -> dict:
    """Début du document + plan (pages, sections ou feuilles). Pour la suite, utiliser read_document_section."""
    passage, outline = _guard(library().read, document_id, max_chars)
    return {**passage.model_dump(), "outline": outline}


@mcp.tool
def read_document_section(document_id: DocId, section: str | None = None, page: Annotated[int | None, Field(ge=1)] = None,
                          sheet: str | None = None, offset: Annotated[int, Field(ge=0)] = 0,
                          max_chars: Annotated[int, Field(ge=200, le=24000)] = 6000) -> dict:
    """Lit une partie : exactement un critère parmi section (titre, sous-chaîne), page (PDF), sheet (Excel).
    Si `truncated`, relancer avec offset=next_offset."""
    return _guard(library().read_section, document_id, section, page, sheet, offset, max_chars).model_dump()


@mcp.tool
def find_in_document(document_id: DocId, keyword: Annotated[str, Field(min_length=2, max_length=100)],
                     max_snippets: Annotated[int, Field(ge=1, le=10)] = 5) -> list[dict]:
    """Extraits d'un document contenant un mot-clé (avec page / section) : évite de lire tout le document."""
    return _guard(library().find_in_document, document_id, keyword, max_snippets)


@mcp.tool
def find_documents_by_entity(entity_id: Annotated[str, Field(min_length=2, max_length=60)], doc_type: str | None = None,
                             limit: Limit = 20, valid_on: Day = None) -> list[dict]:
    """Documents qui mentionnent une entité (fournisseur SUP-001, contrat, produit REF-…, famille…). valid_on (AAAA-MM-JJ) ne garde
    que les documents valides ce jour-là : à utiliser pour « en vigueur », « actuel » ou une date donnée (contrats successifs)."""
    return [_doc(d) for d in _guard(library().find_by_entity, entity_id, doc_type, limit, valid_on)]


if __name__ == "__main__":
    serve(mcp, 8005)
