"""Tests réels de l'agent ReAct (appellent l'API LLM ; ignorés sans clé)."""
import asyncio

import pytest

from agents.react_agent import run_agent
from llm.config import load_config

try:
    load_config()
    HAS_KEY = True
except RuntimeError:
    HAS_KEY = False

pytestmark = pytest.mark.skipif(not HAS_KEY, reason="clé LLM absente")


def test_agent_uses_database_tool():
    r = asyncio.run(run_agent("Combien de couples produit-entrepôt sont sous le seuil de sécurité ?", verbose=False))
    assert any(t["tool"] == "db_execute_sql" for t in r["trace"])
    assert "60" in r["answer"]


def test_agent_uses_storage_tool():
    r = asyncio.run(run_agent("Quelle est la quantité totale consommée en 2025 ?", verbose=False))
    assert any(t["tool"] == "storage_query_file" for t in r["trace"])
    assert "34" in r["answer"]
