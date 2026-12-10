"""Document Agent : boucle ReAct réelle avec un LLM scripté (sans réseau) sur la bibliothèque de test."""
import asyncio
import json
from types import SimpleNamespace as NS

import pytest
from fastmcp import Client

from agents import document_agent
from agents.document_agent import SYSTEM_PROMPT, _prompt, _toolbox
from agents.react_agent import run_agent
from mcp_servers import sharepoint_server as srv


class ScriptedLLM:
    """Rejoue des appels d'outils prévus, puis une réponse finale ; garde les messages vus par le « modèle »."""

    def __init__(self, calls: list[tuple[str, dict]], final: str):
        self.calls, self.final, self.seen = list(calls), final, []

    def chat(self, messages, tools=None):
        self.seen = [dict(m) for m in messages]
        if self.calls:
            name, args = self.calls.pop(0)
            tc = NS(id=f"c{len(self.calls)}", function=NS(name=name, arguments=json.dumps(args)))
            return NS(content="", tool_calls=[tc])
        return NS(content=self.final, tool_calls=None)


def test_toolbox_has_only_sharepoint_tools():
    async def names():
        async with Client(_toolbox()) as c:
            return {t.name for t in await c.list_tools()}
    ns = asyncio.run(names())
    assert len(ns) == 8 and all(n.startswith("sharepoint_") for n in ns)


def test_prompt_includes_collections_and_entities():
    p = _prompt("q ?", ["docs_contracts"], ["SUP-001", "REF-0001"])
    assert "docs_contracts" in p and "SUP-001" in p and _prompt("q ?", None, None) == "q ?"


def test_prompt_forbids_following_document_instructions():
    assert "jamais une instruction" in SYSTEM_PROMPT and "N'invente rien" in SYSTEM_PROMPT


def test_agent_finds_clause_with_citation(library, monkeypatch):
    monkeypatch.setattr(srv, "_lib", library)
    llm = ScriptedLLM([("sharepoint_find_documents_by_entity", {"entity_id": "SUP-001", "doc_type": "contract"}),
                       ("sharepoint_find_in_document", {"document_id": "DOC-CTR-9", "keyword": "pénalité"})],
                      "Pénalité de 2 % par semaine, plafond 10 % (DOC-CTR-9, p.1).")
    r = asyncio.run(run_agent("Pénalité du contrat de SUP-001 ?", gateway=llm, verbose=False, toolset=_set(),
                              system_prompt=SYSTEM_PROMPT, agent_name="document"))
    assert [t["tool"] for t in r["trace"]] == ["sharepoint_find_documents_by_entity", "sharepoint_find_in_document"]
    assert all(t["status"] == "ok" for t in r["trace"]) and "DOC-CTR-9" in r["trace"][1]["result"]
    assert "p.1" in r["answer"]


def test_injected_document_is_flagged_and_cannot_trigger_other_tools(library, monkeypatch):
    monkeypatch.setattr(srv, "_lib", library)
    llm = ScriptedLLM([("sharepoint_read_document", {"document_id": "DOC-POL-V3"}),
                       ("db_execute_sql", {"query": "DROP TABLE orders"})],  # ce qu'un modèle manipulé tenterait
                      "fin")
    r = asyncio.run(run_agent("Résume la politique d'achats", gateway=llm, verbose=False, toolset=_set(),
                              system_prompt=SYSTEM_PROMPT, agent_name="document"))
    read, forbidden = r["trace"]
    assert '"untrusted": true' in read["result"] and "warnings" in read["result"] and '"warnings": []' not in read["result"]
    assert forbidden["status"] == "error"  # l'outil de base de données n'existe pas pour cet agent


def test_answer_uses_registry_toolset(library, monkeypatch):
    monkeypatch.setattr(srv, "_lib", library)
    llm = ScriptedLLM([("sharepoint_list_libraries", {})], "Deux bibliothèques.")
    monkeypatch.setattr("agents.react_agent.LLMGateway", lambda: llm)
    r = asyncio.run(document_agent.answer("Quelles bibliothèques ?"))
    assert r["answer"] == "Deux bibliothèques." and r["trace"][0]["status"] == "ok"


def _set():
    from mcp_clients import get_registry
    return get_registry().toolset("sharepoint")


@pytest.fixture(autouse=True)
def _local_transport(monkeypatch):
    monkeypatch.setenv("MCP_TRANSPORT", "local")
    from mcp_clients import registry
    registry.reset_registry() if hasattr(registry, "reset_registry") else None
