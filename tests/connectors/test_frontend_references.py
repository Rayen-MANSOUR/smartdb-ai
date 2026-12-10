"""Assistant Streamlit : affichage des références, avertissements et ouverture des originaux (API simulée)."""
import httpx
import pytest
from streamlit.testing.v1 import AppTest

from frontend import components as c

DOC = {"source_type": "sharepoint", "source_id": "docs_contracts", "document_id": "DOC-CTR-9", "title": "Contrat CTR-9", "page": 2,
       "path": "Achats/Contrats/CTR-9_SUP-001.pdf", "version": "2024-01-01 → 2025-12-31"}
ERP = {"source_type": "erp", "source_id": "erp_invoices", "endpoint": "/erp/v1/invoices", "query": "payment_status=overdue"}
SQL = {"source_type": "postgres", "source_id": "pg_suppliers", "table": "suppliers", "query": "SELECT 1"}


def test_reference_labels():
    assert c.reference_label(DOC) == "Contrat CTR-9 (DOC-CTR-9) · p.2"
    assert c.reference_label({**DOC, "page": None, "section": "Clause 4"}).endswith("§ Clause 4")
    assert c.reference_label({**DOC, "page": None, "sheet": "budget"}).endswith("feuille budget")
    assert c.reference_label(ERP) == "ERP (simulé) · /erp/v1/invoices?payment_status=overdue"
    assert c.reference_label(SQL) == "PostgreSQL · suppliers"


def test_split_and_openable_path():
    docs, others = c.split_references([DOC, ERP, SQL])
    assert docs == [DOC] and others == [ERP, SQL]
    assert c.openable_path(DOC) == "Achats/Contrats/CTR-9_SUP-001.pdf"
    for bad in ("../secret.pdf", "/etc/passwd", "a/../../b.pdf", r"C:\x.pdf", "Achats/run.exe", "", "noext"):
        assert c.openable_path({"path": bad}) is None, bad
    assert c.openable_path({}) is None


def test_verdict_message_covers_new_findings():
    base = {"ok": False, "ungrounded": [], "checked": 0}
    lvl, txt = c.verdict_message({**base, "unknown_documents": ["DOC-X"], "unverified_pages": ["DOC-CTR-9 p.7"]})
    assert lvl == "warning" and "DOC-X" in txt and "p.7" in txt
    assert c.verdict_message({"ok": True, "ungrounded": [], "checked": 2})[0] == "success"   # ancienne forme acceptée


RESPONSE = {"answer": "Le contrat DOC-CTR-9 prévoit 2 % par semaine.",
            "sources": [{"source_id": "docs_contracts", "storage": "sharepoint"}],
            "agents": ["document"], "steps": [], "duration_s": 1.2, "references": [DOC, ERP, SQL],
            "verdict": {"ok": True, "ungrounded": [], "checked": 1, "warnings": ["Un passage de document a été tronqué."]}}


def _page():
    from frontend.views import assistant
    assistant.render()


@pytest.fixture()
def api(monkeypatch):
    monkeypatch.setattr(httpx, "post", lambda *a, **k: httpx.Response(200, json=RESPONSE))
    monkeypatch.setattr(httpx, "get", lambda *a, **k: httpx.Response(200, json=[], request=httpx.Request("GET", "http://x")))
    from frontend.views import assistant
    monkeypatch.setattr(assistant, "_original", lambda path: b"%PDF-1.4 contenu")


def test_assistant_shows_references_warnings_and_open_button(api):
    at = AppTest.from_function(_page, default_timeout=60).run()
    at.text_area[0].set_value("Que dit le contrat ?").run()
    next(b for b in at.button if b.label == "Analyser").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert any("tronqué" in w.value for w in at.warning)
    assert any("Références (3)" in e.label for e in at.expander)
    md = " ".join(m.value for m in at.markdown)
    assert "Contrat CTR-9 (DOC-CTR-9) · p.2" in md and "/erp/v1/invoices" in md


def test_assistant_without_references_renders_like_before(monkeypatch):
    monkeypatch.setattr(httpx, "post", lambda *a, **k: httpx.Response(200, json={**RESPONSE, "references": [], "verdict": None}))
    monkeypatch.setattr(httpx, "get", lambda *a, **k: httpx.Response(200, json=[], request=httpx.Request("GET", "http://x")))
    at = AppTest.from_function(_page, default_timeout=60).run()
    at.text_area[0].set_value("Combien ?").run()
    next(b for b in at.button if b.label == "Analyser").click().run()
    assert not at.exception and not any("Références" in e.label for e in at.expander)
