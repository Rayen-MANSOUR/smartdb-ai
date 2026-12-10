"""Analytics Agent (les tests LLM appellent l'API ; ignorés sans clé)."""
import asyncio

import pytest
from fastmcp import Client

from agents.analytics_agent import _prompt, _toolbox, answer
from llm.config import load_config

try:
    load_config()
    HAS_KEY = True
except RuntimeError:
    HAS_KEY = False


def test_prompt():
    p = _prompt("q ?", ["a", "b"], ["product_id"])
    assert "a, b" in p and "product_id" in p and _prompt("q ?", None, None) == "q ?"


def test_toolbox_has_only_analytics_tools():
    async def names():
        async with Client(_toolbox()) as c:
            return {t.name for t in await c.list_tools()}
    ns = asyncio.run(names())
    assert ns == {"analytics_cross_query", "analytics_column_stats", "analytics_correlation"}


@pytest.mark.skipif(not HAS_KEY, reason="clé LLM absente")
def test_cross_file_comparison_uses_tools():
    r = asyncio.run(answer("Quels produits ont consommé en 2025 plus du double de leur stock de sécurité ? Donne le nombre.",
                           ["consumption_2025", "safety_stock"], ["product_id"]))
    assert any(t["tool"] == "analytics_cross_query" for t in r["trace"])
