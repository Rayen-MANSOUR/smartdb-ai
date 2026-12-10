"""Mode local (MCP_TRANSPORT=local) : les serveurs sont importés et appelés en mémoire, comme avant la migration.

Seul module qui importe `mcp_servers.*` ; il n'est chargé qu'en mode local (tests unitaires, développement sans Docker).
"""
import importlib
import json
from typing import Any

from fastmcp import Client, FastMCP

from llm.gateway import mcp_tool_to_openai
from mcp_clients.config import McpSettings, load_settings
from mcp_clients.exceptions import McpConfigError, McpToolError

MODULES = {"database": "mcp_servers.database_server", "storage": "mcp_servers.storage_server",
           "analytics": "mcp_servers.analytics_server", "sharepoint": "mcp_servers.sharepoint_server",
           "erp": "mcp_servers.erp_server"}


def local_toolbox(servers: tuple[str, ...], settings: McpSettings | None = None) -> FastMCP:
    """FastMCP en mémoire regroupant les serveurs demandés, outils préfixés comme en mode distant (db_, storage_, analytics_)."""
    settings = settings or load_settings({})
    box = FastMCP("local")
    for s in servers:
        if s not in MODULES:
            raise McpConfigError(f"serveur « {s} » indisponible en mode local", s)
        box.mount(importlib.import_module(MODULES[s]).mcp, namespace=settings.servers[s].prefix)
    return box


class LocalToolSet:
    def __init__(self, servers: tuple[str, ...], settings: McpSettings, box: FastMCP | None = None):
        self._box = box or local_toolbox(servers, settings)
        self._client: Client | None = None

    async def _open(self) -> Client:
        if self._client is None:
            self._client = Client(self._box)
            await self._client.__aenter__()
        return self._client

    async def list_tools(self) -> list[dict]:
        return [mcp_tool_to_openai(t) for t in await (await self._open()).list_tools()]

    async def call(self, name: str, args: dict) -> Any:
        from fastmcp.exceptions import ToolError
        try:
            return (await (await self._open()).call_tool(name, args)).data
        except ToolError as e:
            raise McpToolError(str(e), None, name) from e

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.__aexit__(None, None, None)
            self._client = None


def dumps(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, default=str)
