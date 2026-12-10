import asyncio

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

from mcp_servers.analytics_server import mcp
from mcp_servers.storage_server import _catalog, _load


def call(tool, args=None):
    async def run():
        async with Client(mcp) as c:
            return await c.call_tool(tool, args or {})
    return asyncio.run(run())


def test_cross_files():
    q = ("SELECT count(*) AS n FROM (SELECT c.product_id, SUM(c.quantity) AS t FROM c "
         "JOIN s USING (product_id) GROUP BY 1)")
    res = call("cross_query", {"sources": {"c": "consumption_2025", "s": "safety_stock"}, "query": q}).data
    # Attendu calculé indépendamment des données : produits présents dans les deux fichiers.
    cat = {x["source_id"]: x for x in _catalog()}
    common = set(_load(cat["consumption_2025"]).product_id) & set(_load(cat["safety_stock"]).product_id)
    assert res["rows"][0][0] == len(common) > 0


def test_cross_file_and_postgres():
    q = "SELECT count(*) FROM inv JOIN s ON inv.product_id = s.product_id WHERE inv.quantity < s.safety_stock"
    res = call("cross_query", {"sources": {"inv": "pg_inventory", "s": "safety_stock"}, "query": q}).data
    assert res["rows"][0][0] >= 0


def test_column_stats_matches_sql():
    st = call("column_stats", {"source_id": "consumption_2025", "column": "quantity"}).data
    tot = call("cross_query", {"sources": {"c": "consumption_2025"}, "query": "SELECT SUM(quantity) FROM c"}).data
    assert st["sum"] == tot["rows"][0][0] and st["min"] <= st["median"] <= st["max"]


def test_correlation_range():
    r = call("correlation", {"source_id": "pg_inventory", "column_a": "quantity", "column_b": "safety_stock"}).data
    assert -1 <= r["pearson"] <= 1 and -1 <= r["spearman"] <= 1


@pytest.mark.parametrize("tool,args", [
    ("cross_query", {"sources": {"c": "consumption_2025"}, "query": "DROP TABLE c"}),
    ("cross_query", {"sources": {"c": "consumption_2025"}, "query": "SELECT * FROM read_csv('data/generated/orders.csv')"}),
    ("cross_query", {"sources": {"C;x": "consumption_2025"}, "query": "SELECT 1"}),
    ("cross_query", {"sources": {"c": "inconnu"}, "query": "SELECT 1"}),
    ("column_stats", {"source_id": "pg_products", "column": "name"}),
    ("column_stats", {"source_id": "consumption_2025", "column": "nope"}),
])
def test_errors(tool, args):
    with pytest.raises(ToolError):
        call(tool, args)


def test_postgres_numeric_larger_than_first_rows_does_not_overflow():
    """Régression : NUMERIC -> Decimal -> DECIMAL(6,2) dans DuckDB échouait au-delà de 9999.99."""
    q = "SELECT max(unit_cost), round(avg(unit_cost), 2) FROM p"
    res = call("cross_query", {"sources": {"p": "pg_products"}, "query": q}).data
    assert res["rows"][0][0] > 0
