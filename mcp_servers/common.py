"""Socle commun des serveurs MCP : création (auth, /health, /ready, logs d'appels) et lancement Streamable HTTP.

Variables : MCP_AUTH_TOKEN (jeton Bearer attendu ; absent = pas d'authentification, développement local seulement),
MCP_HOST (défaut 127.0.0.1 ; 0.0.0.0 dans Docker, où le port reste interne au réseau), LOG_LEVEL.
"""
import asyncio
import logging
import os
import time
from collections.abc import Callable

import psycopg
from botocore.exceptions import BotoCoreError
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.server.auth import StaticTokenVerifier
from fastmcp.server.middleware import Middleware
from starlette.responses import JSONResponse

from observability import configure_logging, log_event, request_context

log = logging.getLogger("mcp.server")


def _request_id_from(context) -> str | None:
    """request_id transmis par le client dans les métadonnées de l'appel d'outil (absent : None)."""
    try:
        meta = context.fastmcp_context.request_context.meta
        value = meta.get("request_id") if isinstance(meta, dict) else getattr(meta, "request_id", None)
        return str(value)[:64] if value else None
    except AttributeError:
        return None


# Reconnu par le client (mcp_clients) : la source de données est en panne, ce n'est pas une erreur de requête.
SOURCE_DOWN_PREFIX = "SOURCE_INDISPONIBLE"


def source_down(exc: BaseException) -> str | None:
    """Nom de la source (PostgreSQL / MinIO) si l'exception, ou l'une de ses causes, est une panne de connexion ; sinon None."""
    seen = 0
    while exc is not None and seen < 6:
        if isinstance(exc, psycopg.OperationalError) and not isinstance(exc, psycopg.errors.QueryCanceled):
            return "PostgreSQL"
        if isinstance(exc, BotoCoreError):  # EndpointConnectionError, ConnectTimeoutError, ReadTimeoutError…
            return "MinIO"
        exc, seen = exc.__cause__ or exc.__context__, seen + 1
    return None


class CallLogger(Middleware):
    """Une ligne JSON par appel d'outil : nom, durée, statut, taille des arguments. Jamais leur contenu (peut contenir des données)."""

    def __init__(self, server: str):
        self.server = server

    async def on_call_tool(self, context, call_next):
        start = time.perf_counter()
        rid = _request_id_from(context)
        status = "ok"
        with request_context(rid):
            try:
                return await call_next(context)
            except Exception as e:
                down = source_down(e)
                status = f"source_down:{down}" if down else f"error:{type(e).__name__}"
                if down:  # message sans détail interne (hôte, identifiants) : la cause reste dans les logs du serveur
                    raise ToolError(f"{SOURCE_DOWN_PREFIX}: {down} est injoignable") from e
                raise
            finally:
                log_event(log, "tool_call", server=self.server, tool=context.message.name,
                          args_chars=len(str(context.message.arguments or {})), status=status,
                          duration_ms=round((time.perf_counter() - start) * 1000, 1))


def create_server(name: str, ready_check: Callable[[], None] | None = None) -> FastMCP:
    """FastMCP avec authentification interservices (si MCP_AUTH_TOKEN), routes /health (liveness) et /ready (dépendances)."""
    token = os.getenv("MCP_AUTH_TOKEN")
    auth = StaticTokenVerifier(tokens={token: {"client_id": "smartdb-agents", "scopes": []}}) if token else None
    server = FastMCP(name, auth=auth)
    server.add_middleware(CallLogger(name))

    @server.custom_route("/health", methods=["GET"])
    async def health(request):
        return JSONResponse({"status": "ok", "server": name})

    @server.custom_route("/ready", methods=["GET"])
    async def ready(request):
        if ready_check is not None:
            try:
                await asyncio.to_thread(ready_check)  # appel bloquant : hors de la boucle d'évènements
            except Exception as e:  # PostgreSQL/MinIO indisponible : on le dit, sans détail interne
                log_event(log, "not_ready", level=logging.WARNING, server=name, error_type=type(e).__name__)
                return JSONResponse({"status": "unavailable", "server": name, "error": type(e).__name__}, status_code=503)
        return JSONResponse({"status": "ready", "server": name})

    return server


def serve(server: FastMCP, default_port: int) -> None:
    """Lance le serveur en Streamable HTTP sans état (une session perdue n'empêche pas la suivante)."""
    configure_logging()
    port = int(os.getenv("MCP_PORT", default_port))
    host = os.getenv("MCP_HOST", "127.0.0.1")
    if not os.getenv("MCP_AUTH_TOKEN"):
        log_event(log, "auth_disabled", level=logging.WARNING, server=server.name)
    log_event(log, "starting", server=server.name, host=host, port=port, path="/mcp")
    server.run(transport="http", host=host, port=port, path="/mcp", stateless_http=True, show_banner=False)
