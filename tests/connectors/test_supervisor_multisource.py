"""Supervisor : routage vers 5 agents, deux étapes pour documents dépendants, références et Critic (agents simulés, sans LLM)."""
import asyncio

import pytest

from agents import supervisor


def plan(*sources, join_keys=()):
    st = {"pg_": "postgres", "docs_": "sharepoint", "erp_": "erp"}
    return {"sources": [{"source_id": s, "storage": next((v for k, v in st.items() if s.startswith(k)), "minio")} for s in sources],
            "join_keys": list(join_keys), "notes": ""}


class Spy:
    """Remplace les agents ; enregistre appels, ordre et arguments."""

    def __init__(self, monkeypatch, p):
        self.calls = []
        monkeypatch.setattr(supervisor, "discover", lambda q: p)
        monkeypatch.setattr(supervisor.database_agent, "answer", self.agent("database", "SUP-001 a 3 retards"))
        monkeypatch.setattr(supervisor.file_agent, "answer", self.agent("file", "fichier"))
        monkeypatch.setattr(supervisor.erp_agent, "answer", self.agent("erp", "ERP : SUP-002 et SUP-001, 5 commandes"))
        monkeypatch.setattr(supervisor.analytics_agent, "answer", self.agent("analytics", "analyse"))
        monkeypatch.setattr(supervisor.document_agent, "answer", self.agent("document", "Voir DOC-CTR-9 p.1", docs=True))
        msg = type("M", (), {"content": "fusion"})()
        monkeypatch.setattr(supervisor, "LLMGateway", lambda: type("G", (), {"chat": lambda s, m: msg})())

    def agent(self, name, text, docs=False):
        async def fake(q, sources=None, *extra, **kw):
            self.calls.append((name, sources, extra[0] if docs and extra else None))
            return {"answer": text, "trace": []}
        return fake

    def names(self):
        return [c[0] for c in self.calls]


def ask(spy_plan, monkeypatch):
    spy = Spy(monkeypatch, spy_plan)
    return asyncio.run(supervisor.ask("Question ?")), spy


def test_erp_only(monkeypatch):
    out, spy = ask(plan("erp_purchase_orders"), monkeypatch)
    assert spy.calls == [("erp", ["erp_purchase_orders"], None)]
    # agents simulés sans trace : le Critic ne peut rien confirmer. Le chiffre « 5 » n'est justifié par aucun outil : il est retiré
    # de la réponse publiée (validation bloquante) et les identifiants non retrouvés restent signalés.
    assert out["verdict"]["withheld"] == ["5"] and "5 commandes" not in out["answer"].split("⚠ Vérification")[0]
    assert "identifiants absents" in out["answer"]


def test_documents_only(monkeypatch):
    out, spy = ask(plan("docs_policies"), monkeypatch)
    assert spy.calls == [("document", ["docs_policies"], [])] and out["answer"].startswith("Voir DOC-CTR-9 p.1")
    assert "jamais consultés" in out["answer"]


def test_two_erp_datasets_with_join_key_go_to_analytics(monkeypatch):
    _, spy = ask(plan("erp_purchase_orders", "erp_invoices", join_keys=["po_number"]), monkeypatch)
    assert spy.names() == ["analytics"] and spy.calls[0][1] == ["erp_purchase_orders", "erp_invoices"]


def test_postgres_and_erp_without_key_run_in_parallel(monkeypatch):
    _, spy = ask(plan("pg_suppliers", "erp_invoices"), monkeypatch)
    assert sorted(spy.names()) == ["database", "erp"]


def test_postgres_and_erp_with_key_go_to_analytics(monkeypatch):
    _, spy = ask(plan("pg_suppliers", "erp_invoices", join_keys=["supplier_id"]), monkeypatch)
    assert spy.names() == ["analytics"]


def test_dependent_documents_run_after_data_with_entities_from_answers(monkeypatch):
    out, spy = ask(plan("erp_purchase_orders", "docs_contracts", join_keys=["supplier_id"]), monkeypatch)
    assert spy.names() == ["erp", "document"]                      # séquentiel : le document vient APRÈS
    assert spy.calls[1][2] == ["SUP-002", "SUP-001"] and "fusion" == out["answer"].split("\n")[0]
    assert set(out["results"]) == {"erp", "document"}


def test_independent_documents_run_in_parallel_with_data(monkeypatch):
    _, spy = ask(plan("pg_orders", "docs_policies"), monkeypatch)   # aucune clé commune : indépendants
    assert sorted(spy.names()) == ["database", "document"]
    assert all(c[2] in (None, []) for c in spy.calls)               # aucun identifiant transmis


def test_three_kinds_of_sources(monkeypatch):
    _, spy = ask(plan("pg_suppliers", "erp_invoices", "docs_audits", join_keys=["supplier_id"]), monkeypatch)
    assert spy.names() == ["analytics", "document"] and spy.calls[1][2] == []   # analytics répond sans ids : barrière puis document


def test_handoff_entities_dedupe_cap_and_ignore_document_answers():
    res = {"database": {"answer": "SUP-001, SUP-001, REF-0072 ; CTR-2023-003 ; FAM-4G-ENB"},
           "document": {"answer": "SUP-999"}}
    assert supervisor.handoff_entities(res) == ["SUP-001", "REF-0072", "CTR-2023-003", "FAM-4G-ENB"]
    many = {"erp": {"answer": " ".join(f"SUP-{i:03d}" for i in range(40))}}
    assert len(supervisor.handoff_entities(many)) == supervisor.MAX_HANDOFF_IDS


def test_no_source_still_refuses(monkeypatch):
    p = plan()
    p["notes"] = "rien"
    out, spy = ask(p, monkeypatch)
    assert spy.calls == [] and "Je ne peux pas répondre" in out["answer"]


def test_references_come_from_tool_provenance_only():
    doc = {"source_type": "sharepoint", "source_id": "docs_contracts", "document_id": "DOC-CTR-9", "page": 1,
           "title": "Contrat CTR-9"}
    other = {"source_type": "sharepoint", "source_id": "docs_audits", "document_id": "DOC-AUD-1", "title": "Audit SUP-001"}
    erp = {"source_type": "erp", "source_id": "erp_invoices", "endpoint": "/erp/v1/invoices", "query": "a=b"}
    trace = [{"tool": "sharepoint_search_documents", "provenance": [], "retrieved": [doc, other]},
             {"tool": "erp_list_invoices", "provenance": [erp, dict(erp)], "retrieved": []}]
    refs = supervisor.collect_references("Selon DOC-CTR-9 et 3 factures.", trace)
    assert [r.get("document_id") or r["source_id"] for r in refs] == ["erp_invoices", "DOC-CTR-9"]  # non cité : absent ; dédoublonné
    assert supervisor.collect_references("rien", trace) == [erp]


def test_critic_node_flags_invented_document(monkeypatch):
    state = {"question": "q", "answer": "Le contrat DOC-GHOST-1 dit 5 jours.",
             "results": {"document": {"answer": "x", "trace": [{"tool": "sharepoint_search_documents", "args": {}, "result": "[]",
                                                               "provenance": [], "retrieved": []}]}}}
    out = asyncio.run(supervisor.critic_node(state))
    assert out["verdict"]["ok"] is False and out["verdict"]["unknown_documents"] == ["DOC-GHOST-1"] and "jamais consultés" in out["answer"]


@pytest.mark.parametrize("storage", ["postgres", "minio", "erp", "sharepoint"])
def test_every_storage_has_a_route(storage):
    p = {"sources": [{"source_id": "x", "storage": storage}], "join_keys": []}
    assert supervisor.route({"plan": p})[0] in {"database", "file", "erp", "document"}
