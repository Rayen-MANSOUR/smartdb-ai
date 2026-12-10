"""Tests réels du Discovery Agent (appellent l'API LLM ; ignorés sans clé)."""
import pytest

from agents.discovery_agent import _validate, discover
from llm.config import load_config

try:
    load_config()
    HAS_KEY = True
except RuntimeError:
    HAS_KEY = False


def test_validate_rejects_unknown_source():
    assert _validate({"sources": [{"source_id": "nope"}]}, {"orders": {}})
    assert not _validate({"sources": [{"source_id": "orders"}]}, {"orders": {}})


@pytest.mark.skipif(not HAS_KEY, reason="clé LLM absente")
@pytest.mark.parametrize("question,expected", [
    ("Quelle est la consommation totale en 2025 ?", {"consumption_2025"}),
    ("Quelles commandes sont en retard de livraison ?", {"pg_orders"}),
    ("Quels sont les produits du fournisseur le moins fiable ?", {"pg_suppliers", "pg_products"}),
])
def test_discover_picks_expected_sources(question, expected):
    plan = discover(question)
    ids = {s["source_id"] for s in plan["sources"]}
    assert expected <= ids, ids
    assert len(ids) <= len(expected) + 1  # reste minimal
