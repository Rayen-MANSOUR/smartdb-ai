"""Storage et Analytics MCP réels (MinIO + PostgreSQL) servis en Streamable HTTP, avec les mêmes garde-fous qu'en local."""
import asyncio

import httpx
import pytest

from mcp_clients import McpRegistry, McpSourceDown, McpToolError, load_settings
from mcp_servers.analytics_server import mcp as analytics_mcp
from mcp_servers.storage_server import mcp as storage_mcp
from tests.mcp.conftest import Running, free_port


@pytest.fixture()
def storage_server():
    r = Running(storage_mcp.http_app(path="/mcp", stateless_http=True), free_port()).start()
    yield r
    r.stop()


@pytest.fixture()
def analytics_server():
    r = Running(analytics_mcp.http_app(path="/mcp", stateless_http=True), free_port()).start()
    yield r
    r.stop()


def call(running, server, tool, args=None, **env):
    async def go():
        reg = McpRegistry(load_settings({"MCP_TRANSPORT": "http", f"MCP_{server.upper()}_URL": f"{running.url}/mcp",
                                         "MCP_MAX_RETRIES": "0", **env}))
        try:
            ts = reg.toolset(server)
            return await ts.call(tool, args or {}) if tool else [t["function"]["name"] for t in await ts.list_tools()]
        finally:
            await reg.aclose()
    return asyncio.run(go())


def test_storage_tools_and_query_over_http(storage_server):
    assert set(call(storage_server, "storage", None)) == {"storage_list_sources", "storage_describe_source", "storage_query_file"}
    sources = call(storage_server, "storage", "storage_list_sources", {"storage": "minio"})
    assert any(s["source_id"] == "consumption_2025" for s in sources)
    out = call(storage_server, "storage", "storage_query_file",
               {"source_id": "consumption_2025", "query": "SELECT SUM(quantity) AS total FROM data"})
    assert out["columns"] == ["total"] and out["rows"][0][0] > 0


@pytest.mark.parametrize("bad", ["DELETE FROM data", "DROP TABLE data", "SELECT * FROM read_csv('/etc/passwd')",
                                 "COPY data TO 'x.csv'", "SELECT 1; SELECT 2"])
def test_storage_sql_guardrails_apply_remotely(storage_server, bad):
    with pytest.raises(McpToolError):
        call(storage_server, "storage", "storage_query_file", {"source_id": "consumption_2025", "query": bad})


def test_storage_unknown_source_and_postgres_source_are_errors(storage_server):
    with pytest.raises(McpToolError, match="inconnue"):
        call(storage_server, "storage", "storage_describe_source", {"source_id": "nope"})
    with pytest.raises(McpToolError, match="PostgreSQL"):
        call(storage_server, "storage", "storage_describe_source", {"source_id": "pg_orders"})


def test_minio_down_is_not_ready_and_tool_fails_cleanly(storage_server, monkeypatch):
    monkeypatch.setenv("MINIO_ENDPOINT", "http://127.0.0.1:1")
    assert httpx.get(f"{storage_server.url}/health").status_code == 200
    assert httpx.get(f"{storage_server.url}/ready", timeout=20).status_code == 503
    with pytest.raises(McpSourceDown, match="MinIO est injoignable"):
        call(storage_server, "storage", "storage_describe_source", {"source_id": "consumption_2025"})


def test_analytics_cross_query_over_http(analytics_server):
    assert set(call(analytics_server, "analytics", None)) == {"analytics_cross_query", "analytics_column_stats", "analytics_correlation"}
    out = call(analytics_server, "analytics", "analytics_cross_query", {
        "sources": {"c": "consumption_2025", "p": "pg_products"},
        "query": "SELECT count(DISTINCT c.product_id) AS n FROM c JOIN p USING (product_id)"})
    assert out["rows"][0][0] > 0
    stats = call(analytics_server, "analytics", "analytics_column_stats", {"source_id": "consumption_2025", "column": "quantity"})
    assert stats


@pytest.mark.parametrize("bad", ["DELETE FROM c", "SELECT * FROM read_csv('x')", "DROP TABLE c"])
def test_analytics_sql_guardrails_apply_remotely(analytics_server, bad):
    with pytest.raises(McpToolError):
        call(analytics_server, "analytics", "analytics_cross_query", {"sources": {"c": "consumption_2025"}, "query": bad})


def test_analytics_invalid_alias_and_too_many_sources(analytics_server):
    with pytest.raises(McpToolError):
        call(analytics_server, "analytics", "analytics_cross_query", {"sources": {"Bad Alias!": "consumption_2025"}, "query": "SELECT 1"})
    with pytest.raises(McpToolError):
        call(analytics_server, "analytics", "analytics_cross_query",
             {"sources": {f"s{i}": "consumption_2025" for i in range(9)}, "query": "SELECT 1"})


def test_concurrent_calls_to_two_servers(storage_server, analytics_server):
    async def go():
        reg = McpRegistry(load_settings({"MCP_TRANSPORT": "http", "MCP_STORAGE_URL": f"{storage_server.url}/mcp",
                                         "MCP_ANALYTICS_URL": f"{analytics_server.url}/mcp"}))
        try:
            ts = reg.toolset("storage", "analytics")
            names = {t["function"]["name"] for t in await ts.list_tools()}
            res = await asyncio.gather(*(ts.call("storage_describe_source", {"source_id": "consumption_2025"}) for _ in range(4)),
                                       *(ts.call("analytics_column_stats", {"source_id": "consumption_2025", "column": "quantity"})
                                         for _ in range(4)))
            return names, res
        finally:
            await reg.aclose()

    names, res = asyncio.run(go())
    assert {"storage_query_file", "analytics_correlation"} <= names and len(res) == 8
