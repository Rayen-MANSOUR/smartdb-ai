"""Configuration du registre MCP : uniquement des variables d'environnement.

    MCP_TRANSPORT=local|http        local = serveurs en mémoire (tests, dev) ; http = serveurs distants (Docker)
    MCP_<NOM>_URL                   URL Streamable HTTP d'un serveur (ex. MCP_DATABASE_URL=http://mcp-database:8001/mcp)
    MCP_<NOM>_PREFIX                préfixe des outils vus par le modèle (défaut : db pour database, sinon le nom)
    MCP_AUTH_TOKEN                  jeton interservices (Bearer)
    MCP_CONNECT_TIMEOUT / MCP_REQUEST_TIMEOUT / MCP_MAX_RETRIES

Ajouter un serveur = ajouter MCP_<NOM>_URL (aucun code à modifier).
"""
import os
import re
from dataclasses import dataclass, field

DEFAULT_URLS = {  # serveurs connus ; hors Docker ils écoutent sur localhost
    "database": "http://127.0.0.1:8001/mcp",
    "storage": "http://127.0.0.1:8002/mcp",
    "analytics": "http://127.0.0.1:8003/mcp",
    "sharepoint": "http://127.0.0.1:8005/mcp",
    "erp": "http://127.0.0.1:8006/mcp",
}
DEFAULT_PREFIXES = {"database": "db"}  # préfixes historiques : db_execute_sql, storage_query_file, analytics_cross_query


@dataclass(frozen=True)
class ServerConfig:
    name: str
    url: str
    prefix: str


@dataclass(frozen=True)
class McpSettings:
    transport: str = "local"
    servers: dict[str, ServerConfig] = field(default_factory=dict)
    token: str | None = None
    connect_timeout: float = 10.0
    request_timeout: float = 60.0
    max_retries: int = 2


def load_settings(env: dict | None = None) -> McpSettings:
    env = os.environ if env is None else env
    transport = env.get("MCP_TRANSPORT", "local").lower()
    if transport not in ("local", "http"):
        raise ValueError(f"MCP_TRANSPORT invalide : {transport!r} (attendu : local ou http)")
    names = dict.fromkeys(DEFAULT_URLS)
    for key in env:
        m = re.fullmatch(r"MCP_([A-Z0-9_]+)_URL", key)
        if m:
            names[m.group(1).lower()] = None
    servers = {}
    for n in names:
        url = env.get(f"MCP_{n.upper()}_URL") or DEFAULT_URLS.get(n)
        servers[n] = ServerConfig(n, url, env.get(f"MCP_{n.upper()}_PREFIX") or DEFAULT_PREFIXES.get(n, n))
    return McpSettings(
        transport=transport, servers=servers, token=env.get("MCP_AUTH_TOKEN") or None,
        connect_timeout=float(env.get("MCP_CONNECT_TIMEOUT", 10)), request_timeout=float(env.get("MCP_REQUEST_TIMEOUT", 60)),
        max_retries=int(env.get("MCP_MAX_RETRIES", 2)),
    )
