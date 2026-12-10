"""Couche cliente contre de vrais serveurs MCP Streamable HTTP (uvicorn local, sans PostgreSQL ni Docker)."""
import asyncio
import json
import logging
import time

import httpx
import pytest

from mcp_clients import (
    McpAuthError,
    McpConnection,
    McpProtocolError,
    McpRegistry,
    McpTimeout,
    McpToolError,
    McpUnavailable,
    load_settings,
)
from observability import request_context
from tests.mcp.conftest import TOKEN, Running, free_port, make_demo_server, restart

pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")


def conn_for(running, token=TOKEN, **env):
    s = load_settings({"MCP_TRANSPORT": "http", "MCP_DATABASE_URL": f"{running.url}/mcp", "MCP_AUTH_TOKEN": token or "",
                       "MCP_CONNECT_TIMEOUT": "3", "MCP_REQUEST_TIMEOUT": "5", "MCP_MAX_RETRIES": "2", **env})
    return McpConnection(s.servers["database"], s)


def run(coro):
    return asyncio.run(coro)


def test_discovery_exposes_names_descriptions_and_schemas(demo):
    async def go():
        c = conn_for(demo)
        try:
            return {t.name: t for t in await c.list_tools()}
        finally:
            await c.aclose()

    tools = run(go())
    assert {"add", "slow", "boom"} <= set(tools)
    assert tools["add"].description == "Additionne deux entiers."
    assert tools["add"].input_schema["properties"]["a"]["type"] == "integer"


def test_tool_execution_over_http(demo):
    async def go():
        c = conn_for(demo)
        try:
            return await c.call_tool("add", {"a": 2, "b": 3})
        finally:
            await c.aclose()

    assert run(go()) == 5


def test_invalid_parameters_and_tool_errors_are_typed_and_not_retried(demo, caplog):
    async def go():
        c = conn_for(demo)
        try:
            with pytest.raises(McpToolError, match="integer"):
                await c.call_tool("add", {"a": "x", "b": 1})
            with pytest.raises(McpToolError, match="Requête refusée"):
                await c.call_tool("boom", {})
        finally:
            await c.aclose()

    run(go())


def test_wrong_or_missing_token_is_an_auth_error(demo):
    async def go(token):
        c = conn_for(demo, token=token)
        try:
            await c.list_tools()
        finally:
            await c.aclose()

    for tok in ("mauvais", ""):
        with pytest.raises(McpAuthError, match="jeton"):
            run(go(tok))


def test_health_is_open_and_ready_reports_dependencies(demo, monkeypatch):
    assert httpx.get(f"{demo.url}/health").json() == {"status": "ok", "server": "demo"}
    assert httpx.get(f"{demo.url}/ready").status_code == 200
    assert httpx.post(f"{demo.url}/mcp", json={}).status_code == 401  # l'API MCP, elle, exige le jeton
    srv = make_demo_server(ready_ok=False)
    down = Running(srv.http_app(path="/mcp", stateless_http=True), free_port()).start()
    try:
        r = httpx.get(f"{down.url}/ready")
        assert r.status_code == 503 and r.json()["status"] == "unavailable" and "PostgreSQL" not in r.text
    finally:
        down.stop()


def test_unreachable_server_raises_unavailable_after_bounded_retries():
    s = load_settings({"MCP_TRANSPORT": "http", "MCP_DATABASE_URL": f"http://127.0.0.1:{free_port()}/mcp", "MCP_MAX_RETRIES": "2",
                       "MCP_CONNECT_TIMEOUT": "1"})
    c = McpConnection(s.servers["database"], s)
    start = time.perf_counter()
    with pytest.raises(McpUnavailable, match="indisponible"):
        run(c.list_tools())
    assert time.perf_counter() - start < 10


def test_tool_timeout_is_reported_and_not_retried(demo):
    async def go():
        c = conn_for(demo, MCP_REQUEST_TIMEOUT="1")
        try:
            t0 = time.perf_counter()
            with pytest.raises(McpTimeout):
                await c.call_tool("slow", {"seconds": 5})
            elapsed = time.perf_counter() - t0
            assert await c.call_tool("add", {"a": 1, "b": 1}) == 2  # la connexion est rouverte et reste utilisable
            return elapsed
        finally:
            await c.aclose()

    assert run(go()) < 4  # 1 timeout, pas 3 (un appel d'outil expiré n'est pas rejoué)


def test_reconnects_after_server_restart(demo):
    async def go():
        c = conn_for(demo)
        try:
            assert await c.call_tool("add", {"a": 1, "b": 2}) == 3
            await asyncio.to_thread(restart, demo)  # « docker restart » du conteneur
            return await c.call_tool("add", {"a": 4, "b": 5})
        finally:
            await c.aclose()

    assert run(go()) == 9


def test_server_down_in_the_middle_then_back(demo):
    async def go():
        c = conn_for(demo, MCP_MAX_RETRIES="1")
        try:
            assert await c.call_tool("add", {"a": 1, "b": 1}) == 2
            await asyncio.to_thread(demo.stop)
            with pytest.raises(McpUnavailable):
                await c.call_tool("add", {"a": 1, "b": 1})
            await asyncio.to_thread(lambda: setattr(demo, "server", restart(demo).server))
            return await c.call_tool("add", {"a": 2, "b": 2})
        finally:
            await c.aclose()

    assert run(go()) == 4


def test_concurrent_calls_share_one_session(demo):
    async def go():
        c = conn_for(demo)
        try:
            t0 = time.perf_counter()
            res = await asyncio.gather(*(c.call_tool("add", {"a": i, "b": i}) for i in range(30)),
                                       *(c.call_tool("slow", {"seconds": 0.5}) for _ in range(6)))
            return res, time.perf_counter() - t0
        finally:
            await c.aclose()

    res, elapsed = run(go())
    assert res[:30] == [2 * i for i in range(30)] and res[30:] == ["fini"] * 6
    assert elapsed < 2.5  # les 6 appels lents se chevauchent (0,5 s chacun) au lieu de s'enchaîner (3 s)


def test_invalid_mcp_response_is_a_protocol_error(garbage_server):
    s = load_settings({"MCP_TRANSPORT": "http", "MCP_DATABASE_URL": f"{garbage_server.url}/mcp", "MCP_MAX_RETRIES": "0",
                       "MCP_CONNECT_TIMEOUT": "2"})
    with pytest.raises(McpProtocolError, match="invalide"):
        run(McpConnection(s.servers["database"], s).list_tools())


def test_registry_health_and_toolset_end_to_end(demo):
    async def go():
        reg = McpRegistry(load_settings({"MCP_TRANSPORT": "http", "MCP_DATABASE_URL": f"{demo.url}/mcp", "MCP_AUTH_TOKEN": TOKEN}))
        try:
            health = await reg.health()
            ts = reg.toolset("database")
            names = [t["function"]["name"] for t in await ts.list_tools()]
            return health, names, await ts.call("db_add", {"a": 20, "b": 22})
        finally:
            await reg.aclose()

    health, names, value = run(go())
    assert health["database"] is True and health["storage"] is False  # storage : aucun serveur n'écoute
    assert "db_add" in names and value == 42


def test_request_id_reaches_client_and_server_logs(demo, caplog):
    from observability import configure_logging
    configure_logging()
    for name in ("mcp", "mcp.client", "mcp.server"):  # caplog écoute la racine : on laisse remonter les logs
        logging.getLogger(name).propagate = True

    async def go():
        c = conn_for(demo)
        try:
            with request_context("req-test-123", agent="database"):
                await c.call_tool("add", {"a": 1, "b": 1})
        finally:
            await c.aclose()

    with caplog.at_level(logging.INFO):
        run(go())
    rec = [r for r in caplog.records if r.getMessage() in ("mcp_call", "tool_call") and getattr(r, "tool", None) == "add"]
    assert {r.name for r in rec} == {"mcp.client", "mcp.server"}
    assert all(r.request_id == "req-test-123" for r in rec)
    client = next(r for r in rec if r.name == "mcp.client")
    assert client.agent == "database" and client.status == "ok" and client.duration_ms >= 0
    dumped = json.dumps([r.__dict__ for r in rec], default=str)
    assert TOKEN not in dumped  # le jeton n'est jamais journalisé
