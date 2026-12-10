"""Configuration et registre : aucun réseau."""
import asyncio

import pytest

from mcp_clients import McpConfigError, McpRegistry, McpToolError, RemoteToolSet, load_settings
from mcp_clients.exceptions import McpUnavailable


def test_defaults_and_overrides():
    s = load_settings({})
    assert s.transport == "local" and s.max_retries == 2 and s.request_timeout == 60
    prefixes = {n: c.prefix for n, c in s.servers.items()}
    assert prefixes == {"database": "db", "storage": "storage", "analytics": "analytics", "sharepoint": "sharepoint", "erp": "erp"}
    s = load_settings({"MCP_TRANSPORT": "HTTP", "MCP_DATABASE_URL": "http://mcp-database:8001/mcp", "MCP_REQUEST_TIMEOUT": "5",
                       "MCP_MAX_RETRIES": "0", "MCP_AUTH_TOKEN": "t"})
    assert s.transport == "http" and s.servers["database"].url == "http://mcp-database:8001/mcp"
    assert s.request_timeout == 5 and s.max_retries == 0 and s.token == "t"


def test_new_server_needs_only_an_env_variable():
    s = load_settings({"MCP_ERP_URL": "http://mcp-erp:8004/mcp", "MCP_ERP_PREFIX": "erp_api"})
    assert s.servers["erp"].url == "http://mcp-erp:8004/mcp" and s.servers["erp"].prefix == "erp_api"
    assert load_settings({"MCP_SHAREPOINT_URL": "http://x/mcp"}).servers["sharepoint"].prefix == "sharepoint"


def test_invalid_transport_is_rejected():
    with pytest.raises(ValueError, match="MCP_TRANSPORT"):
        load_settings({"MCP_TRANSPORT": "grpc"})


def test_unknown_server_is_a_config_error():
    reg = McpRegistry(load_settings({"MCP_TRANSPORT": "http"}))
    with pytest.raises(McpConfigError, match="inconnu"):
        reg.toolset("nope")

    async def go():
        reg.connection("nope")

    with pytest.raises(McpConfigError):
        asyncio.run(go())


class _Tool:
    def __init__(self, name):
        self.name, self.description, self.input_schema = name, "d", {"type": "object", "properties": {}}

    def model_copy(self, update):
        t = _Tool(update.get("name", self.name))
        return t


class _FakeConn:
    def __init__(self, names):
        self.names, self.calls = names, []

    async def list_tools(self):
        return [_Tool(n) for n in self.names]

    async def call_tool(self, name, args):
        self.calls.append((name, args))
        return {"ok": name}


def _registry_with(monkeypatch, **conns):
    reg = McpRegistry(load_settings({"MCP_TRANSPORT": "http"}))
    monkeypatch.setattr(reg, "connection", lambda s: conns[s])
    return reg


def test_tools_are_prefixed_and_routed_to_their_server(monkeypatch):
    db, st = _FakeConn(["list_tables", "execute_sql"]), _FakeConn(["list_sources"])
    reg = _registry_with(monkeypatch, database=db, storage=st)
    ts = RemoteToolSet(reg, ("database", "storage"))

    async def go():
        names = [t["function"]["name"] for t in await ts.list_tools()]
        return names, await ts.call("db_execute_sql", {"q": 1}), await ts.call("storage_list_sources", {})

    names, r1, r2 = asyncio.run(go())
    assert names == ["db_list_tables", "db_execute_sql", "storage_list_sources"]
    assert db.calls == [("execute_sql", {"q": 1})] and st.calls == [("list_sources", {})]
    assert r1 == {"ok": "execute_sql"} and r2 == {"ok": "list_sources"}


def test_name_collision_between_servers_is_detected(monkeypatch):
    reg = McpRegistry(load_settings({"MCP_TRANSPORT": "http", "MCP_STORAGE_PREFIX": "db"}))  # deux serveurs, même préfixe
    monkeypatch.setattr(reg, "connection", lambda s: _FakeConn(["list_tables"]))
    with pytest.raises(McpConfigError, match="collision"):
        asyncio.run(RemoteToolSet(reg, ("database", "storage")).list_tools())


def test_unknown_tool_is_an_error_not_a_crash(monkeypatch):
    reg = _registry_with(monkeypatch, database=_FakeConn(["list_tables"]))
    with pytest.raises(McpToolError, match="inconnu"):
        asyncio.run(RemoteToolSet(reg, ("database",)).call("db_drop_everything", {}))


def test_sessions_follow_the_event_loop():
    reg = McpRegistry(load_settings({"MCP_TRANSPORT": "http"}))

    async def conn():
        return reg.connection("database")

    first = asyncio.run(conn())
    second = asyncio.run(conn())  # nouvelle boucle (ex. un asyncio.run par question) : nouvelle connexion
    assert first is not second


def test_local_transport_returns_in_memory_toolset():
    from mcp_clients.local import LocalToolSet
    reg = McpRegistry(load_settings({"MCP_TRANSPORT": "local"}))
    assert isinstance(reg.toolset("database"), LocalToolSet)


def test_error_hierarchy_flags_retryable():
    assert McpUnavailable("x").retryable and not McpToolError("x").retryable
