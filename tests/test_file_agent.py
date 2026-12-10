"""Tests du File Agent (les tests LLM appellent l'API ; ignorés sans clé)."""
import asyncio

import pytest
from fastmcp import Client

from agents.file_agent import _prompt, _toolbox, answer
from llm.config import load_config

try:
    load_config()
    HAS_KEY = True
except RuntimeError:
    HAS_KEY = False


def test_prompt_includes_sources():
    assert "safety_stock" in _prompt("q ?", ["safety_stock"])
    assert _prompt("q ?", None) == "q ?"


def test_toolbox_has_only_storage_tools():
    async def names():
        async with Client(_toolbox()) as c:
            return {t.name for t in await c.list_tools()}
    ns = asyncio.run(names())
    assert ns and all(n.startswith("storage_") for n in ns)


@pytest.mark.skipif(not HAS_KEY, reason="clé LLM absente")
def test_aggregate_on_excel():
    r = asyncio.run(answer("Quel est le stock de sécurité le plus élevé ?", ["safety_stock"]))
    assert any(t["tool"] == "storage_query_file" for t in r["trace"])
    assert not any(t["tool"].startswith("db_") for t in r["trace"])


@pytest.mark.skipif(not HAS_KEY, reason="clé LLM absente")
def test_two_files_comparison():
    r = asyncio.run(answer("Quelle est la consommation totale 2026 par rapport à 2025 ?",
                           ["consumption_2025", "consumption_2026"]))
    assert sum(t["tool"] == "storage_query_file" for t in r["trace"]) >= 2
