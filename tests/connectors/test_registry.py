"""Source Registry sur le vrai data/catalog.json."""
import json

import pytest

from connectors.registry import SourceRegistry, get_source_registry
from data.catalog_reader import load_catalog


@pytest.fixture(scope="module")
def reg():
    return get_source_registry()


def test_registry_is_a_view_of_the_single_catalog(reg):
    assert {s.source_id for s in reg.all()} == {e["source_id"] for e in load_catalog()} and len(reg.all()) == 37


def test_servers_and_agents(reg):
    srv = reg.servers()
    assert set(srv) == {"database", "storage", "sharepoint", "erp"}
    assert len(srv["database"]) == 15 and len(srv["storage"]) == 11 and len(srv["sharepoint"]) == 6 and len(srv["erp"]) == 5
    assert reg.get("docs_contracts").agent == "document" and reg.get("erp_invoices").agent == "erp"
    assert reg.get("pg_orders").agent == "database" and reg.get("consumption_2025").agent == "file"
    assert reg.agents_for(["docs_contracts", "pg_suppliers", "erp_purchase_orders"]) == ["database", "erp", "document"]


def test_find_and_shared_keys(reg):
    assert {s.source_id for s in reg.find(storage="sharepoint", domain="achats")} >= {"docs_contracts", "docs_audits", "docs_policies"}
    assert all("document_search" in s.capabilities for s in reg.find(capability="document_search"))
    assert reg.shared_keys("docs_contracts", "pg_suppliers") == ["supplier_id"]
    assert "pg_suppliers" in reg.sources_with_key("supplier_id") and "erp_invoices" in reg.sources_with_key("supplier_id")
    with pytest.raises(KeyError, match="inconnue"):
        reg.get("nope")
    assert "nope" not in reg and "pg_orders" in reg


def test_sensitivity_is_carried_over(reg):
    assert reg.get("docs_contracts").sensitivity == "confidential" and reg.get("docs_policies").sensitivity == "internal"
    assert reg.get("docs_contracts").document_count > 0


def test_discovery_view_is_compact_and_complete(reg):
    view = reg.discovery_view()
    assert len(view) == 37 and set(view[0]) == {"source_id", "storage", "description", "columns", "join_keys"}
    assert len(json.dumps(view, ensure_ascii=False, separators=(",", ":"))) / 3.2 < 3500


def test_old_catalog_without_mcp_server_is_rejected_with_a_clear_message():
    with pytest.raises(ValueError, match="--catalog-only"):
        SourceRegistry([{"source_id": "x", "type": "csv", "storage": "minio", "location": "a/b", "domain": "achats", "description": "d"}])


def test_every_storage_has_a_mcp_client_config(reg):
    from mcp_clients.config import DEFAULT_URLS
    assert set(reg.servers()) <= set(DEFAULT_URLS)
