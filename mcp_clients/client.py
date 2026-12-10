"""Connexion à UN serveur MCP distant (Streamable HTTP) : session réutilisée, timeouts, reconnexion, retries bornés, logs."""
import asyncio
import logging
import time
from typing import Any

import httpx
from fastmcp import Client
from fastmcp.exceptions import ToolError

from mcp_clients.config import McpSettings, ServerConfig
from mcp_clients.exceptions import (
    McpAuthError,
    McpError,
    McpProtocolError,
    McpSourceDown,
    McpTimeout,
    McpToolError,
    McpUnavailable,
)
from observability import current_request_id, log_event

log = logging.getLogger("mcp.client")
BACKOFF_S = 0.2


def classify(exc: BaseException, server: str, tool: str | None = None) -> McpError:
    """Traduit une exception de transport/protocole en erreur MCP typée (jamais de secret dans le message)."""
    if isinstance(exc, McpError):
        return exc
    if isinstance(exc, ToolError):
        if "SOURCE_INDISPONIBLE" in str(exc):
            return McpSourceDown(str(exc).split("SOURCE_INDISPONIBLE:", 1)[1].strip(), server, tool)
        return McpToolError(str(exc), server, tool)
    text = str(exc).lower()
    timed_out = isinstance(exc, (TimeoutError, asyncio.TimeoutError, httpx.TimeoutException)) or "timed out" in text
    if timed_out or getattr(exc, "code", None) == -32001:
        return McpTimeout(f"le serveur MCP « {server} » n'a pas répondu à temps", server, tool)
    if "401" in text or "unauthor" in text or "403" in text:
        return McpAuthError(f"jeton interservices refusé par « {server} »", server, tool)
    if isinstance(exc, (httpx.TransportError, ConnectionError, OSError)) or any(
            s in text for s in ("connect", "refused", "reset", "closed", "disconnected", "unreachable", "502", "503", "504")):
        return McpUnavailable(f"le serveur MCP « {server} » est indisponible", server, tool)
    return McpProtocolError(f"réponse invalide du serveur MCP « {server} » ({type(exc).__name__})", server, tool)


class McpConnection:
    """Un serveur distant. La session est ouverte à la demande, partagée par les appels concurrents, et rouverte après une panne."""

    def __init__(self, cfg: ServerConfig, settings: McpSettings):
        self.cfg, self.settings = cfg, settings
        self._client: Client | None = None
        self._lock = asyncio.Lock()

    async def _session(self) -> Client:
        async with self._lock:
            if self._client is None:
                client = Client(self.cfg.url, auth=self.settings.token, timeout=self.settings.request_timeout,
                                init_timeout=self.settings.connect_timeout)
                try:
                    await asyncio.wait_for(client.__aenter__(), self.settings.connect_timeout + 1)
                except BaseException as e:
                    await self._discard(client)
                    err = classify(e, self.cfg.name)
                    if isinstance(err, McpProtocolError) and await self._token_rejected():
                        err = McpAuthError(f"jeton interservices refusé par « {self.cfg.name} » (MCP_AUTH_TOKEN)", self.cfg.name)
                    raise err from e
                self._client = client
            return self._client

    async def _token_rejected(self) -> bool:
        """Le client MCP masque le code HTTP d'un refus d'authentification : on le relit par une requête directe."""
        try:
            async with httpx.AsyncClient(timeout=self.settings.connect_timeout) as http:
                headers = {"Authorization": f"Bearer {self.settings.token}"} if self.settings.token else {}
                return (await http.post(self.cfg.url, json={}, headers=headers)).status_code in (401, 403)
        except httpx.HTTPError:
            return False

    @staticmethod
    async def _discard(client: Client | None) -> None:
        if client is not None:
            try:
                await asyncio.wait_for(client.__aexit__(None, None, None), 2)
            except BaseException:  # noqa: S110 - la session est déjà cassée : on ne remonte rien
                pass

    async def _reset(self) -> None:
        async with self._lock:
            client, self._client = self._client, None
        await self._discard(client)

    async def _run(self, op: str, tool: str | None, fn, *, retry_timeouts: bool, retries: int | None = None) -> Any:
        """Exécute fn(client) avec retries bornés. Les erreurs d'outil (McpToolError) et d'authentification ne sont jamais retentées."""
        attempts = (self.settings.max_retries if retries is None else retries) + 1
        for attempt in range(1, attempts + 1):
            start = time.perf_counter()
            try:
                result = await fn(await self._session())
            except BaseException as e:
                if isinstance(e, asyncio.CancelledError | KeyboardInterrupt):
                    raise
                err = classify(e, self.cfg.name, tool)
                retry = (err.retryable or (retry_timeouts and isinstance(err, McpTimeout))) and attempt < attempts
                fatal = not retry and not isinstance(err, McpToolError)  # une erreur d'outil est « normale » : le modèle se corrige
                log_event(log, "mcp_call", level=logging.ERROR if fatal else logging.WARNING, server=self.cfg.name, tool=tool, op=op,
                          status="retry" if retry else "error", error_type=type(err).__name__, attempt=attempt,
                          duration_ms=round((time.perf_counter() - start) * 1000, 1))
                if isinstance(err, McpUnavailable | McpTimeout | McpProtocolError):
                    await self._reset()  # session probablement morte : la suivante repart d'une connexion propre
                if not retry:
                    raise err from e
                await asyncio.sleep(BACKOFF_S * 2 ** (attempt - 1))
                continue
            log_event(log, "mcp_call", server=self.cfg.name, tool=tool, op=op, status="ok", attempt=attempt,
                      duration_ms=round((time.perf_counter() - start) * 1000, 1))
            return result
        raise McpUnavailable(f"le serveur MCP « {self.cfg.name} » est indisponible", self.cfg.name, tool)  # pragma: no cover

    async def list_tools(self) -> list:
        return await self._run("list_tools", None, lambda c: c.list_tools(), retry_timeouts=True)

    async def call_tool(self, name: str, args: dict | None = None, *, idempotent: bool = True) -> Any:
        """Appelle un outil et retourne `.data`. `idempotent=False` désactive tout retry (outil qui écrirait)."""
        meta = {"request_id": current_request_id()} if current_request_id() else None
        timeout = self.settings.request_timeout

        async def go(client: Client):
            try:
                res = await asyncio.wait_for(client.call_tool(name, args or {}, timeout=timeout, meta=meta), timeout + 1)
            except ToolError:
                raise
            if res.is_error:
                raise McpToolError(str(res.content[0].text) if res.content else "erreur d'outil", self.cfg.name, name)
            return res.data

        return await self._run("call_tool", name, go, retry_timeouts=False, retries=None if idempotent else 0)

    async def ping(self) -> bool:
        """Santé HTTP du serveur (route /health, sans session MCP)."""
        base = self.cfg.url.rsplit("/", 1)[0]
        try:
            async with httpx.AsyncClient(timeout=self.settings.connect_timeout) as http:
                return (await http.get(f"{base}/health")).status_code == 200
        except httpx.HTTPError:
            return False

    async def aclose(self) -> None:
        await self._reset()
