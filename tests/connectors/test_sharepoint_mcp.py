"""Serveur MCP SharePoint, appelé via un vrai client FastMCP (en mémoire) sur la bibliothèque de test."""
import asyncio

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

from connectors import s3
from connectors.exceptions import SourceUnavailable
from mcp_servers import sharepoint_server as srv
from mcp_servers.common import SOURCE_DOWN_PREFIX


@pytest.fixture()
def call(library, monkeypatch):
    monkeypatch.setattr(srv, "_lib", library)

    def run(tool, **args):
        async def go():
            async with Client(srv.mcp) as c:
                return (await c.call_tool(tool, args)).data
        return asyncio.run(go())
    return run


def test_tools_exposed_are_read_only_and_complete():
    async def names():
        async with Client(srv.mcp) as c:
            return {t.name for t in await c.list_tools()}
    assert asyncio.run(names()) == {"list_libraries", "list_documents", "search_documents", "get_document_metadata", "read_document",
                                    "read_document_section", "find_in_document", "find_documents_by_entity"}


def test_search_and_metadata_carry_provenance(call):
    hits = call("search_documents", entity_id="SUP-001", doc_type="contract")
    assert hits[0]["document"]["document_id"] == "DOC-CTR-9"
    assert hits[0]["document"]["provenance"]["document_id"] == "DOC-CTR-9"
    meta = call("get_document_metadata", document_id="DOC-CTR-9")
    assert meta["valid_to"] == "2025-12-31" and "facts" not in meta


def test_read_section_with_page_provenance_and_untrusted_marker(call):
    r = call("read_document_section", document_id="DOC-CTR-9", page=1)
    assert r["provenance"]["page"] == 1 and r["untrusted"] is True and "pénalité" in r["text"].lower()
    p = call("read_document", document_id="DOC-POL-V3")
    assert p["warnings"] and p["outline"]


def test_listing_and_entity_tools(call):
    assert call("list_documents", doc_type="contract")["total"] >= 1
    assert {d["document_id"] for d in call("find_documents_by_entity", entity_id="SUP-001")} >= {"DOC-CTR-9", "DOC-PROC-1"}
    assert call("find_in_document", document_id="DOC-CTR-9", keyword="pénalité")


@pytest.mark.parametrize("tool,args", [
    ("get_document_metadata", {"document_id": "../etc/passwd"}),
    ("get_document_metadata", {"document_id": "DOC-NOPE"}),
    ("read_document_section", {"document_id": "DOC-CTR-9"}),
    ("read_document", {"document_id": "DOC-BAD-PDF"}),
    ("read_document", {"document_id": "DOC-CTR-9", "max_chars": 10**9}),   # schéma : borne max
    ("list_documents", {"limit": 10_000}),
    ("find_in_document", {"document_id": "DOC-CTR-9", "keyword": "x"}),
])
def test_invalid_inputs_become_tool_errors(call, tool, args):
    with pytest.raises(ToolError):
        call(tool, **args)


def test_storage_outage_is_reported_as_source_down(call, monkeypatch):
    def boom(*a, **k):
        raise SourceUnavailable("MinIO injoignable : détail interne")
    monkeypatch.setattr(s3, "list_objects", boom)
    srv._lib._cache = None
    monkeypatch.setattr(srv._lib, "_load", boom)
    with pytest.raises(ToolError, match=SOURCE_DOWN_PREFIX) as e:
        call("list_libraries")
    assert "détail interne" not in str(e.value)
