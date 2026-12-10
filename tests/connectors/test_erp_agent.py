"""ERP Agent : boucle ReAct avec LLM scripté sur l'API ERP simulée réelle."""
import asyncio

import httpx
import pytest
from fastmcp import Client

from agents import erp_agent
from agents.erp_agent import SYSTEM_PROMPT, _prompt, _toolbox
from agents.react_agent import run_agent
from connectors.erp.connector import ApiErpConnector
from data.novatel.cli import generate
from erp_api.app import create_app
from mcp_clients import get_registry
from mcp_servers import erp_server as srv
from tests.connectors.test_document_agent import ScriptedLLM


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    out = tmp_path_factory.mktemp("erp_agent")
    generate("tiny", 42, out)
    return create_app(out / "erp", "k")


@pytest.fixture(autouse=True)
def _erp(app, monkeypatch):
    monkeypatch.setenv("MCP_TRANSPORT", "local")
    monkeypatch.setattr(srv, "_erp", ApiErpConnector("http://erp", "k", transport=httpx.ASGITransport(app=app)))


def test_toolbox_has_only_erp_tools():
    async def names():
        async with Client(_toolbox()) as c:
            return {t.name for t in await c.list_tools()}
    ns = asyncio.run(names())
    assert len(ns) == 8 and all(n.startswith("erp_") for n in ns)


def test_prompt():
    assert "erp_purchase_orders" in _prompt("q", ["erp_purchase_orders"]) and "SUP-001" in _prompt("q", None, ["SUP-001"])
    assert "total" in SYSTEM_PROMPT and "JAMAIS" in SYSTEM_PROMPT


def test_agent_counts_with_total(app):
    llm = ScriptedLLM([("erp_list_purchase_orders", {"status": "all", "late_days_min": 10, "limit": 1})], "fait")
    r = asyncio.run(run_agent("Combien de commandes en retard de plus de 10 jours ?", gateway=llm, verbose=False,
                              toolset=get_registry().toolset("erp"), system_prompt=SYSTEM_PROMPT, agent_name="erp"))
    assert r["trace"][0]["status"] == "ok" and '"total"' in r["trace"][0]["result"]


def test_agent_gets_readable_error_for_bad_parameters_then_corrects():
    llm = ScriptedLLM([("erp_list_purchase_orders", {"order_date_from": "janvier"}),
                       ("erp_list_purchase_orders", {"order_date_from": "2025-01-01", "limit": 1})], "ok")
    r = asyncio.run(erp_agent_run(llm))
    assert [t["status"] for t in r["trace"]] == ["error", "ok"] and r["trace"][0]["result"].startswith("ERREUR")


async def erp_agent_run(llm):
    return await run_agent("q", gateway=llm, verbose=False, toolset=get_registry().toolset("erp"),
                           system_prompt=SYSTEM_PROMPT, agent_name="erp")


def test_answer_entrypoint(monkeypatch):
    llm = ScriptedLLM([("erp_list_invoices", {"payment_status": "overdue", "limit": 1})], "Voici.")
    monkeypatch.setattr("agents.react_agent.LLMGateway", lambda: llm)
    r = asyncio.run(erp_agent.answer("Factures en retard ?"))
    assert r["answer"] == "Voici." and r["trace"][0]["status"] == "ok"
