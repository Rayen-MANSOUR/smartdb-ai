import asyncio

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

from mcp_servers.database_server import mcp


def call(tool, args=None):
    async def run():
        async with Client(mcp) as c:
            return await c.call_tool(tool, args or {})
    return asyncio.run(run())


def test_list_tables():
    names = call("list_tables").data
    assert {"suppliers", "warehouses", "products", "inventory", "orders", "incidents"} <= set(names)


def test_count_orders():
    res = call("execute_sql", {"query": "SELECT count(*) AS n FROM orders"}).data
    assert res["rows"][0][0] > 0


def test_row_limit():
    res = call("execute_sql", {"query": "SELECT * FROM orders"}).data
    assert len(res["rows"]) == 200 and res["truncated"]


@pytest.mark.parametrize("q", [
    "DROP TABLE orders",
    "DELETE FROM orders",
    "SELECT 1; DROP TABLE orders",
    "SELECT * INTO x FROM orders",
])
def test_write_blocked(q):
    with pytest.raises(ToolError):
        call("execute_sql", {"query": q})
