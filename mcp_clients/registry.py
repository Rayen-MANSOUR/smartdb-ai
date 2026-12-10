"""Registre des serveurs MCP + « boîtes à outils » (ToolSet) que les agents utilisent, en mode distant ou local."""
import asyncio
import time
from typing import Any, Protocol

from llm.gateway import mcp_tool_to_openai
from mcp_clients.client import McpConnection
from mcp_clients.config import McpSettings, load_settings
from mcp_clients.exceptions import McpConfigError, McpToolError

TOOL_CACHE_TTL_S = 60.0


class ToolSet(Protocol):
    """Ce dont un agent a besoin : la liste des outils (format OpenAI) et un moyen de les appeler."""

    async def list_tools(self) -> list[dict]: ...
    async def call(self, name: str, args: dict) -> Any: ...


class RemoteToolSet:
    """Outils d'un ou plusieurs serveurs distants. Les noms sont préfixés (`db_execute_sql`) : deux serveurs ne peuvent pas collisionner."""

    def __init__(self, registry: "McpRegistry", servers: tuple[str, ...]):
        self.registry, self.servers = registry, servers
        self._route: dict[str, tuple[str, str]] = {}  # nom exposé -> (serveur, nom d'origine)
        self._tools: list[dict] | None = None
        self._at = 0.0

    async def list_tools(self) -> list[dict]:
        if self._tools is not None and time.monotonic() - self._at < TOOL_CACHE_TTL_S:
            return self._tools
        listed = await asyncio.gather(*(self.registry.connection(s).list_tools() for s in self.servers))
        tools, route = [], {}
        for server, server_tools in zip(self.servers, listed, strict=True):
            prefix = self.registry.settings.servers[server].prefix
            for t in server_tools:
                exposed = f"{prefix}_{t.name}"
                if exposed in route:
                    raise McpConfigError(f"collision de noms d'outils : « {exposed} » (serveurs {route[exposed][0]} et {server}) ; "
                                         f"changez MCP_<NOM>_PREFIX", server)
                route[exposed] = (server, t.name)
                tools.append(mcp_tool_to_openai(t.model_copy(update={"name": exposed})))
        self._route, self._tools, self._at = route, tools, time.monotonic()
        return tools

    async def call(self, name: str, args: dict) -> Any:
        if self._tools is None:
            await self.list_tools()
        if name not in self._route:
            raise McpToolError(f"outil inconnu : {name}", None, name)
        server, original = self._route[name]
        return await self.registry.connection(server).call_tool(original, args)


class McpRegistry:
    """Connexions aux serveurs, créées à la demande. Les sessions sont liées à la boucle asyncio courante :
    si elle change (ex. un `asyncio.run` par question), les anciennes sont abandonnées et recréées."""

    def __init__(self, settings: McpSettings | None = None):
        self.settings = settings or load_settings()
        self._conns: dict[str, McpConnection] = {}
        self._loop: asyncio.AbstractEventLoop | None = None

    def connection(self, server: str) -> McpConnection:
        if server not in self.settings.servers:
            raise McpConfigError(f"serveur MCP inconnu : « {server} » (connus : {', '.join(self.settings.servers)})", server)
        loop = asyncio.get_running_loop()
        if self._loop is not loop:
            self._conns, self._loop = {}, loop
        if server not in self._conns:
            self._conns[server] = McpConnection(self.settings.servers[server], self.settings)
        return self._conns[server]

    def toolset(self, *servers: str):
        for s in servers:
            if s not in self.settings.servers:
                raise McpConfigError(f"serveur MCP inconnu : « {s} »", s)
        if self.settings.transport == "local":
            from mcp_clients.local import LocalToolSet
            return LocalToolSet(servers, self.settings)
        return RemoteToolSet(self, servers)

    async def health(self) -> dict[str, bool]:
        names = list(self.settings.servers)
        res = await asyncio.gather(*(self.connection(n).ping() for n in names))
        return dict(zip(names, res, strict=True))

    async def aclose(self) -> None:
        conns, self._conns = list(self._conns.values()), {}
        await asyncio.gather(*(c.aclose() for c in conns), return_exceptions=True)


_registry: McpRegistry | None = None


def get_registry() -> McpRegistry:
    global _registry
    if _registry is None:
        _registry = McpRegistry()
    return _registry


def reset_registry() -> None:
    """Pour les tests : oublie le registre global (la configuration est relue de l'environnement)."""
    global _registry
    _registry = None
