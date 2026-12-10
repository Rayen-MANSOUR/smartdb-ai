"""Database MCP réel (PostgreSQL agent_ro) servi en Streamable HTTP : sécurité SQL, agent ReAct, pannes. Nécessite PostgreSQL."""
import asyncio
import json
from types import SimpleNamespace

import pytest

from agents.react_agent import run_agent
from mcp_clients import McpRegistry, McpSourceDown, McpToolError, McpUnavailable, load_settings
from mcp_servers.database_server import mcp as db_mcp
from tests.mcp.conftest import Running, free_port


@pytest.fixture()
def db_server():
    running = Running(db_mcp.http_app(path="/mcp", stateless_http=True), free_port()).start()
    yield running
    running.stop()


def registry(running, **env):
    return McpRegistry(load_settings({"MCP_TRANSPORT": "http", "MCP_DATABASE_URL": f"{running.url}/mcp", "MCP_CONNECT_TIMEOUT": "2",
                                      "MCP_MAX_RETRIES": "0", **env}))


def with_toolset(running, fn, **env):
    async def go():
        reg = registry(running, **env)
        try:
            return await fn(reg.toolset("database"))
        finally:
            await reg.aclose()
    return asyncio.run(go())


def test_remote_tools_match_the_local_server(db_server):
    names = with_toolset(db_server, lambda ts: ts.list_tools())
    assert {t["function"]["name"] for t in names} == {"db_list_tables", "db_describe_table", "db_sample_rows", "db_execute_sql"}
    sql = next(t for t in names if t["function"]["name"] == "db_execute_sql")
    assert sql["function"]["parameters"]["required"] == ["query"]


def test_select_works_remotely(db_server):
    out = with_toolset(db_server, lambda ts: ts.call("db_execute_sql", {"query": "SELECT count(*) AS n FROM orders"}))
    assert out["columns"] == ["n"] and out["rows"][0][0] > 0
    assert with_toolset(db_server, lambda ts: ts.call("db_list_tables", {}))


@pytest.mark.parametrize("bad", [
    "DELETE FROM orders", "DROP TABLE orders", "UPDATE orders SET status = 'x'", "INSERT INTO orders(order_id) VALUES (1)",
    "TRUNCATE orders", "SELECT 1; DROP TABLE orders", "SELECT * INTO nouvelle FROM orders",
    "WITH d AS (DELETE FROM orders RETURNING *) SELECT * FROM d", "CREATE TABLE x (a int)", "GRANT ALL ON orders TO PUBLIC",
])
def test_destructive_sql_is_refused_by_the_server(db_server, bad):
    with pytest.raises(McpToolError, match="refusée|invalide"):
        with_toolset(db_server, lambda ts: ts.call("db_execute_sql", {"query": bad}))
    still = with_toolset(db_server, lambda ts: ts.call("db_execute_sql", {"query": "SELECT count(*) FROM orders"}))
    assert still["rows"][0][0] > 0  # rien n'a été supprimé


def test_result_size_is_capped_on_the_server(db_server):
    out = with_toolset(db_server, lambda ts: ts.call("db_execute_sql", {"query": "SELECT * FROM orders"}))
    assert len(out["rows"]) == 200 and out["truncated"] is True
    sample = with_toolset(db_server, lambda ts: ts.call("db_sample_rows", {"table": "orders", "n": 10_000}))
    assert len(sample["rows"]) <= 20


def test_invalid_parameters_and_unknown_table(db_server):
    with pytest.raises(McpToolError):
        with_toolset(db_server, lambda ts: ts.call("db_sample_rows", {"table": 123, "n": "beaucoup"}))
    with pytest.raises(McpToolError, match="inconnue"):
        with_toolset(db_server, lambda ts: ts.call("db_describe_table", {"table": "n_existe_pas"}))
    with pytest.raises(McpToolError, match="inconnue|Table"):
        with_toolset(db_server, lambda ts: ts.call("db_sample_rows", {"table": "orders; DROP TABLE orders"}))


def test_postgres_down_gives_a_tool_error_and_not_ready(db_server, monkeypatch):
    import httpx
    monkeypatch.setenv("POSTGRES_READONLY_URL", "postgresql://agent_ro:x@127.0.0.1:1/telecom")
    assert httpx.get(f"{db_server.url}/health").status_code == 200  # le processus vit
    assert httpx.get(f"{db_server.url}/ready", timeout=15).status_code == 503  # mais la source est indisponible
    with pytest.raises(McpSourceDown, match="PostgreSQL est injoignable") as exc:
        with_toolset(db_server, lambda ts: ts.call("db_execute_sql", {"query": "SELECT 1"}))
    assert "127.0.0.1" not in str(exc.value) and "agent_ro" not in str(exc.value)  # aucun détail interne exposé


class ScriptedGateway:
    """Faux LLM : demande un SELECT, puis répond avec ce que l'outil a renvoyé (aucun appel réseau)."""

    def __init__(self, query):
        self.query, self.step = query, 0

    def chat(self, messages, tools=None):
        self.step += 1
        if self.step == 1:
            call = SimpleNamespace(id="c1", function=SimpleNamespace(name="db_execute_sql", arguments=json.dumps({"query": self.query})))
            return SimpleNamespace(content=None, tool_calls=[call])
        return SimpleNamespace(content=f"Résultat : {messages[-1]['content'][:300]}", tool_calls=None)


def test_react_agent_uses_remote_tools_end_to_end(db_server):
    async def go():
        reg = registry(db_server)
        try:
            return await run_agent("combien ?", gateway=ScriptedGateway("SELECT count(*) AS n FROM orders"), verbose=False,
                                   toolset=reg.toolset("database"), agent_name="database")
        finally:
            await reg.aclose()

    res = asyncio.run(go())
    assert res["trace"][0]["tool"] == "db_execute_sql" and res["trace"][0]["status"] == "ok"
    assert '"rows"' in res["answer"]


def test_agent_forwards_a_refused_query_to_the_model_as_an_error(db_server):
    async def go():
        reg = registry(db_server)
        try:
            return await run_agent("supprime", gateway=ScriptedGateway("DELETE FROM orders"), verbose=False,
                                   toolset=reg.toolset("database"))
        finally:
            await reg.aclose()

    res = asyncio.run(go())
    assert res["trace"][0]["status"] == "error" and res["trace"][0]["result"].startswith("ERREUR:")
    assert "refusée" in res["trace"][0]["result"]


def test_agent_reports_unavailable_server_without_inventing_results():
    reg = McpRegistry(load_settings({"MCP_TRANSPORT": "http", "MCP_DATABASE_URL": f"http://127.0.0.1:{free_port()}/mcp",
                                     "MCP_CONNECT_TIMEOUT": "1", "MCP_MAX_RETRIES": "0"}))

    class NeverCalled:
        def chat(self, *a, **k):
            raise AssertionError("le LLM ne doit pas être appelé sans outils")

    async def go():
        try:
            return await run_agent("combien de commandes ?", gateway=NeverCalled(), verbose=False, toolset=reg.toolset("database"))
        finally:
            await reg.aclose()

    res = asyncio.run(go())
    assert res["answer"].startswith("Je ne peux pas répondre") and "indisponible" in res["answer"]
    assert res["error"] == "McpUnavailable" and res["trace"] == []


def test_agent_tells_the_model_when_the_server_dies_mid_conversation(db_server):
    class KillThenAnswer(ScriptedGateway):
        def chat(self, messages, tools=None):
            if self.step == 0:
                db_server.stop()  # le serveur tombe entre la découverte des outils et l'appel
            return super().chat(messages, tools)

    async def go():
        reg = registry(db_server)
        try:
            return await run_agent("combien ?", gateway=KillThenAnswer("SELECT 1"), verbose=False, toolset=reg.toolset("database"))
        finally:
            await reg.aclose()

    res = asyncio.run(go())
    assert res["trace"][0]["status"] == "error"
    assert res["trace"][0]["result"].startswith("ERREUR_SERVICE:") and "AUCUN chiffre" in res["trace"][0]["result"]


def test_unavailable_error_type_is_exported():
    assert issubclass(McpUnavailable, Exception)


def test_agent_stops_exploring_when_the_source_is_down(db_server, monkeypatch):
    """Panne PostgreSQL : l'erreur renvoyée au modèle est marquée ERREUR_SERVICE (ne pas inventer de chiffre)."""
    monkeypatch.setenv("POSTGRES_READONLY_URL", "postgresql://agent_ro:x@127.0.0.1:1/telecom")

    async def go():
        reg = registry(db_server)
        try:
            return await run_agent("combien ?", gateway=ScriptedGateway("SELECT 1"), verbose=False, toolset=reg.toolset("database"))
        finally:
            await reg.aclose()

    res = asyncio.run(go())
    assert res["trace"][0]["result"].startswith("ERREUR_SERVICE:") and "PostgreSQL est injoignable" in res["trace"][0]["result"]
