"""Tests réels contre l'API (ignorés si la clé est absente)."""
import asyncio
import json

import pytest
from fastmcp import Client

from llm.config import load_config
from llm.gateway import LLMGateway, mcp_tool_to_openai
from mcp_servers.database_server import mcp

try:
    load_config()
    HAS_KEY = True
except RuntimeError:
    HAS_KEY = False

pytestmark = pytest.mark.skipif(not HAS_KEY, reason="clé LLM absente")


def test_simple_chat():
    msg = LLMGateway().chat([{"role": "user", "content": "Réponds uniquement par le mot: ok"}])
    assert "ok" in msg.content.lower()


def test_tool_calling_with_mcp_tools():
    async def run():
        async with Client(mcp) as c:
            tools = [mcp_tool_to_openai(t) for t in await c.list_tools()]
            msg = LLMGateway().chat(
                [{"role": "user", "content": "Combien de commandes dans la table orders ? Utilise un outil."}],
                tools=tools)
            assert msg.tool_calls, "le modèle n'a appelé aucun outil"
            call = msg.tool_calls[0]
            res = await c.call_tool(call.function.name, json.loads(call.function.arguments))
            return call.function.name, res.data
    name, data = asyncio.run(run())
    assert name in {"execute_sql", "list_tables", "describe_table", "sample_rows"}
