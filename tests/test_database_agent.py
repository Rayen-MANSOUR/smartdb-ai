"""Tests réels du Database Agent (appellent l'API LLM ; ignorés sans clé)."""
import asyncio

import pytest

from agents.database_agent import _prompt, _toolbox, answer
from llm.config import load_config

try:
    load_config()
    HAS_KEY = True
except RuntimeError:
    HAS_KEY = False


def test_prompt_includes_tables():
    assert "orders" in _prompt("q ?", ["orders"])
    assert _prompt("q ?", None) == "q ?"


def test_toolbox_has_only_db_tools():
    from fastmcp import Client

    async def names():
        async with Client(_toolbox()) as c:
            return {t.name for t in await c.list_tools()}
    ns = asyncio.run(names())
    assert ns and all(n.startswith("db_") for n in ns)


@pytest.mark.skipif(not HAS_KEY, reason="clé LLM absente")
def test_join_question():
    r = asyncio.run(answer("Quel fournisseur a le plus de produits au catalogue ?", ["suppliers", "products"]))
    sql = [t for t in r["trace"] if t["tool"] == "db_execute_sql"]
    assert sql and "join" in str(sql[-1]["args"]).lower()
    assert len(r["trace"]) <= 6  # pas d'exploration inutile grâce aux tables fournies
