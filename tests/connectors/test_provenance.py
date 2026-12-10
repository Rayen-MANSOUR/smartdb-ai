"""Provenance déduite des résultats d'outils."""
from connectors.provenance import extract, merge


def test_sharepoint_read_gives_used_reference():
    data = {"text": "x", "provenance": {"source_type": "sharepoint", "source_id": "docs_contracts", "document_id": "DOC-1", "page": 2}}
    used, seen = extract("sharepoint_read_document_section", {"document_id": "DOC-1"}, data)
    assert used[0]["document_id"] == "DOC-1" and used[0]["page"] == 2 and used[0]["tool"] == "read_document_section" and not seen


def test_search_hits_with_snippets_are_used_others_retrieved():
    prov = lambda i: {"source_type": "sharepoint", "source_id": "docs_audits", "document_id": i}  # noqa: E731
    data = [{"document": {"provenance": prov("A")}, "snippets": [{"unit": "p.1", "text": "t"}]},
            {"document": {"provenance": prov("B")}, "snippets": []}]
    used, seen = extract("sharepoint_search_documents", {}, data)
    assert [u["document_id"] for u in used] == ["A"] and [s["document_id"] for s in seen] == ["B"]


def test_erp_provenance_list_and_dict():
    p = {"source_type": "erp", "source_id": "erp_invoices", "endpoint": "/erp/v1/invoices", "query": "po_number=PO-1"}
    assert extract("erp_get_invoice", {}, {"items": [], "provenance": p})[0][0]["endpoint"] == "/erp/v1/invoices"
    assert len(extract("erp_get_purchase_order", {}, {"provenance": [p, p]})[0]) == 2


def test_sql_provenance_lists_tables():
    sql = "SELECT s.name FROM suppliers s JOIN public.contracts c ON c.supplier_id = s.supplier_id"
    used, _ = extract("db_execute_sql", {"query": sql}, {})
    assert {u["source_id"] for u in used} == {"pg_suppliers", "pg_contracts"} and used[0]["source_type"] == "postgres"


def test_storage_and_analytics_provenance():
    assert extract("storage_query_file", {"source_id": "safety_stock", "query": "SELECT 1"}, {})[0][0]["source_type"] == "datalake"
    used, _ = extract("analytics_cross_query", {"sources": {"p": "erp_purchase_orders", "i": "pg_suppliers"}, "query": "select 1"}, {})
    assert {u["source_id"] for u in used} == {"erp_purchase_orders", "pg_suppliers"} and used[0]["source_type"] == "analytics"


def test_malformed_blocks_never_raise():
    assert extract("erp_list_invoices", {}, {"provenance": {"nope": 1}}) == ([], [])
    assert extract("sharepoint_search_documents", "pas du json", ["x", 3]) == ([], [])
    assert extract("unknown_tool", "{}", None) == ([], [])


def test_merge_dedupes_keeping_order():
    a = {"source_type": "erp", "source_id": "erp_invoices", "endpoint": "/e", "query": "q"}
    assert merge([a, dict(a), {**a, "query": "q2"}]) == [a, {**a, "query": "q2"}]
