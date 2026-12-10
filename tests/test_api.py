"""API : superviseur simulé, aucun appel LLM."""
import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient
from openai import RateLimitError

from agents import supervisor
from backend.main import app

client = TestClient(app)

STATE = {
    "answer": "Il y a 60 couples.",
    "plan": {"sources": [{"source_id": "pg_inventory", "reason": "stock", "storage": "postgres"}]},
    "results": {"database": {"answer": "x", "trace": [
        {"tool": "db_execute_sql", "args": {"query": "SELECT 1"}, "result": "r" * 1000}]}},
    "verdict": {"ok": True, "ungrounded": [], "checked": 1},
}


def fake_ask(state):
    async def ask(q):
        return state
    return ask


def test_health():
    assert client.get("/health").json() == {"status": "ok"}


def test_sources_lists_catalog():
    data = client.get("/sources").json()
    assert len(data) >= 11 and {"source_id", "columns", "storage"} <= set(data[0])


def test_ask_ok(monkeypatch):
    monkeypatch.setattr(supervisor, "ask", fake_ask(STATE))
    r = client.post("/ask", json={"question": "Combien de couples ?"})
    body = r.json()
    assert r.status_code == 200 and body["answer"] == "Il y a 60 couples."
    assert body["agents"] == ["database"] and body["verdict"]["ok"]
    assert body["sources"][0]["source_id"] == "pg_inventory"
    assert len(body["steps"][0]["result"]) == 300  # résultat tronqué


def test_ask_without_agents(monkeypatch):
    monkeypatch.setattr(supervisor, "ask", fake_ask({"answer": "Je ne peux pas répondre : x", "plan": {"sources": []}}))
    body = client.post("/ask", json={"question": "Quel temps fait-il ?"}).json()
    assert body["agents"] == [] and body["steps"] == [] and body["verdict"] is None


@pytest.mark.parametrize("payload", [{}, {"question": "ab"}, {"question": "x" * 1001}])
def test_ask_validation(payload):
    assert client.post("/ask", json=payload).status_code == 422


def test_rate_limit_maps_to_429(monkeypatch):
    async def boom(q):
        raise RateLimitError("limit", response=httpx.Response(429, request=httpx.Request("POST", "http://x")), body=None)
    monkeypatch.setattr(supervisor, "ask", boom)
    assert client.post("/ask", json={"question": "Une question"}).status_code == 429


def test_timeout_maps_to_504(monkeypatch):
    async def slow(q):
        await asyncio.sleep(1)
    monkeypatch.setattr(supervisor, "ask", slow)
    monkeypatch.setattr("backend.routes.REQUEST_TIMEOUT_S", 0.05)
    assert client.post("/ask", json={"question": "Une question"}).status_code == 504


def test_ask_exposes_references_and_new_verdict_fields_additively(monkeypatch):
    ref = {"source_type": "sharepoint", "source_id": "docs_contracts", "document_id": "DOC-CTR-9", "page": 1, "tool": "read_document"}
    state = {**STATE, "references": [ref], "verdict": {"ok": False, "ungrounded": [], "checked": 0, "unknown_documents": ["DOC-X"],
                                                       "warnings": ["limite"]}}
    monkeypatch.setattr(supervisor, "ask", fake_ask(state))
    body = client.post("/ask", json={"question": "Que dit le contrat ?"}).json()
    assert body["references"][0]["document_id"] == "DOC-CTR-9" and body["references"][0]["page"] == 1
    assert body["verdict"]["unknown_documents"] == ["DOC-X"] and body["verdict"]["warnings"] == ["limite"]
    # ancien état (sans références) : champs optionnels vides, réponse inchangée
    monkeypatch.setattr(supervisor, "ask", fake_ask(STATE))
    old = client.post("/ask", json={"question": "Combien de couples ?"}).json()
    assert old["references"] == [] and old["verdict"]["warnings"] == [] and old["answer"] == "Il y a 60 couples."
