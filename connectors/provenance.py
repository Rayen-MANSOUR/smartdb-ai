"""Provenance d'une réponse : extraite des RÉSULTATS D'OUTILS (jamais du texte du modèle).

Un outil de lecture (read_document, find_in_document, ERP, SQL…) produit des références « utilisées » ; une recherche ou un listing
produit des références « repérées » (retrieved), retenues seulement si la réponse cite le document. Les anciens outils (db_, storage_,
analytics_) n'ont pas de bloc de provenance : on la déduit de l'outil et de ses arguments."""
import json
import re

from connectors.models import Provenance

_USED_DOC_TOOLS = {"read_document", "read_document_section", "get_document_metadata"}
_RETRIEVED_DOC_TOOLS = {"search_documents", "list_documents", "find_documents_by_entity"}
_FROM = re.compile(r"\b(?:from|join)\s+(?:[\w]+\.)?\"?([a-z_][a-z0-9_]*)\"?", re.I)


def split_tool(name: str) -> tuple[str, str]:
    """('sharepoint', 'read_document') ; ('db', 'execute_sql')."""
    server, _, tool = name.partition("_")
    return server, tool


def _prov(d: dict, tool: str) -> dict | None:
    try:
        p = Provenance(**{**d, "tool": d.get("tool") or tool})
    except Exception:  # un bloc mal formé ne doit jamais casser une réponse
        return None
    return p.compact()


def _as_args(args) -> dict:
    if isinstance(args, dict):
        return args
    try:
        v = json.loads(args or "{}")
        return v if isinstance(v, dict) else {}
    except (ValueError, TypeError):
        return {}


def extract(name: str, args, data) -> tuple[list[dict], list[dict]]:
    """(références utilisées, références repérées) d'un appel d'outil réussi."""
    server, tool = split_tool(name)
    args = _as_args(args)
    used: list[dict | None] = []
    seen: list[dict | None] = []
    if server in ("sharepoint", "erp") and isinstance(data, dict):
        block = data.get("provenance")
        for b in block if isinstance(block, list) else [block]:
            if isinstance(b, dict):
                used.append(_prov(b, tool))
        if tool in _RETRIEVED_DOC_TOOLS:
            for h in data.get("documents", []):
                seen.append(_prov(h["provenance"], tool) if isinstance(h, dict) and "provenance" in h else None)
    elif server == "sharepoint" and isinstance(data, list):
        for h in data:
            if not isinstance(h, dict):
                continue
            if tool == "find_in_document" and isinstance(h.get("provenance"), dict):
                used.append(_prov(h["provenance"], tool))
            elif tool == "search_documents" and isinstance(h.get("document"), dict) and "provenance" in h["document"]:
                (used if h.get("snippets") else seen).append(_prov(h["document"]["provenance"], tool))
            elif tool == "find_documents_by_entity" and isinstance(h.get("provenance"), dict):
                seen.append(_prov(h["provenance"], tool))
    elif server == "db" and tool == "execute_sql":
        sql = str(args.get("query", ""))
        for t in dict.fromkeys(m.lower() for m in _FROM.findall(sql)) or ["?"]:
            used.append(Provenance(source_type="postgres", source_id=f"pg_{t}" if t != "?" else "postgres", tool=name,
                                   table=t if t != "?" else None, query=sql[:300]).compact())
    elif server == "storage" and tool in ("query_file", "describe_source"):
        used.append(Provenance(source_type="datalake", source_id=str(args.get("source_id", "?")), tool=name,
                               query=(str(args["query"])[:300] if "query" in args else None)).compact())
    elif server == "analytics":
        srcs = args.get("sources")
        ids = list(srcs.values()) if isinstance(srcs, dict) else [args["source_id"]] if "source_id" in args else []
        for sid in ids:
            kind = "postgres" if str(sid).startswith("pg_") else "erp" if str(sid).startswith("erp_") else "datalake"
            used.append(Provenance(source_type="analytics", source_id=str(sid), tool=name, table=kind,
                                   query=(str(args["query"])[:300] if "query" in args else None)).compact())
    return [p for p in used if p], [p for p in seen if p]


def merge(refs: list[dict]) -> list[dict]:
    """Dédoublonne en gardant l'ordre d'apparition (même clé = même référence)."""
    out, keys = [], set()
    for r in refs:
        k = (r.get("source_type"), r.get("source_id"), r.get("document_id"), r.get("page"), r.get("section"), r.get("sheet"),
             r.get("table"), r.get("query"), r.get("endpoint"))
        if k not in keys:
            keys.add(k)
            out.append(r)
    return out
