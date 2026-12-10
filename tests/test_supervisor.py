"""Supervisor : routage déterministe (agents simulés) + cas réels (API LLM, ignorés sans clé)."""
import asyncio

import pytest

from agents import supervisor
from llm.config import load_config

try:
    load_config()
    HAS_KEY = True
except RuntimeError:
    HAS_KEY = False


def plan(*sources):
    return {"sources": [{"source_id": s, "storage": "postgres" if s.startswith("pg_") else "minio"}
                        for s in sources], "join_keys": [], "notes": ""}


def run_with_fake_agents(monkeypatch, sources):
    calls = []

    async def fake_db(q, tables):
        calls.append(("db", tables))
        return {"answer": "réponse db", "trace": []}

    async def fake_file(q, files):
        calls.append(("file", files))
        return {"answer": "réponse file", "trace": []}

    monkeypatch.setattr(supervisor, "discover", lambda q: plan(*sources))
    monkeypatch.setattr(supervisor.database_agent, "answer", fake_db)
    monkeypatch.setattr(supervisor.file_agent, "answer", fake_file)
    return asyncio.run(supervisor.ask("q ?")), calls


def test_routes_postgres_only(monkeypatch):
    out, calls = run_with_fake_agents(monkeypatch, ["pg_orders"])
    assert calls == [("db", ["orders"])] and out["answer"] == "réponse db"


def test_routes_files_only(monkeypatch):
    out, calls = run_with_fake_agents(monkeypatch, ["consumption_2025"])
    assert calls == [("file", ["consumption_2025"])] and out["answer"] == "réponse file"


def test_routes_both_in_parallel(monkeypatch):
    class Msg:
        content = "fusion"
    monkeypatch.setattr(supervisor, "LLMGateway", lambda: type("G", (), {"chat": lambda self, m: Msg()})())
    out, calls = run_with_fake_agents(monkeypatch, ["pg_orders", "safety_stock"])
    assert sorted(c[0] for c in calls) == ["db", "file"] and out["answer"] == "fusion"


def test_routes_cross_source_to_analytics(monkeypatch):
    calls = []

    async def fake_analytics(q, sources, join_keys):
        calls.append((sources, join_keys))
        return {"answer": "réponse analytics", "trace": []}

    p = plan("consumption_2025", "safety_stock")
    p["join_keys"] = ["product_id"]
    monkeypatch.setattr(supervisor, "discover", lambda q: p)
    monkeypatch.setattr(supervisor.analytics_agent, "answer", fake_analytics)
    out = asyncio.run(supervisor.ask("q ?"))
    assert calls == [(["consumption_2025", "safety_stock"], ["product_id"])]
    assert out["answer"] == "réponse analytics"


def test_join_between_postgres_tables_stays_with_database_agent(monkeypatch):
    p = plan("pg_products", "pg_suppliers")
    p["join_keys"] = ["supplier_id"]
    monkeypatch.setattr(supervisor, "discover", lambda q: p)

    async def fake_db(q, tables):
        return {"answer": "réponse db", "trace": []}

    monkeypatch.setattr(supervisor.database_agent, "answer", fake_db)
    out = asyncio.run(supervisor.ask("q ?"))
    assert list(out["results"]) == ["database"]


def test_cross_file_and_postgres_goes_to_analytics():
    p = plan("pg_products", "safety_stock")
    p["join_keys"] = ["product_id"]
    assert supervisor.route({"plan": p}) == ["analytics"]


def test_no_source(monkeypatch):
    out, calls = run_with_fake_agents(monkeypatch, [])
    assert calls == [] and out["answer"].startswith("Je ne peux pas répondre")


def test_critic_flags_invented_number(monkeypatch):
    async def fake_db(q, tables):
        return {"answer": "Il y a 60 couples, soit 99 au total.",
                "trace": [{"tool": "db_execute_sql", "args": {}, "result": '{"rows": [[60]]}'}]}
    monkeypatch.setattr(supervisor, "discover", lambda q: plan("pg_inventory"))
    monkeypatch.setattr(supervisor.database_agent, "answer", fake_db)
    out = asyncio.run(supervisor.ask("q ?"))
    assert out["verdict"]["ungrounded"] == ["99"] and "⚠" in out["answer"]


@pytest.mark.skipif(not HAS_KEY, reason="clé LLM absente")
def test_real_database_question():
    out = asyncio.run(supervisor.ask("Combien de commandes y a-t-il dans la base ?"))
    assert {"database"} == set(out["results"])
    assert out["verdict"]["ok"]


@pytest.mark.skipif(not HAS_KEY, reason="clé LLM absente")
def test_real_out_of_scope_question():
    out = asyncio.run(supervisor.ask("Quel temps fait-il à Paris ?"))
    assert out["results"] == {} and out["answer"].startswith("Je ne peux pas répondre")
