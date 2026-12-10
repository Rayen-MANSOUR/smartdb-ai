"""Serveurs MCP HTTP réels (uvicorn, port libre, thread) pour tester la couche cliente sans Docker ni PostgreSQL."""
import asyncio
import socket
import threading
import time

import httpx
import pytest
import uvicorn
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route

from mcp_servers.common import create_server

TOKEN = "token-de-test"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Running:
    def __init__(self, app, port: int):
        self.port, self.url = port, f"http://127.0.0.1:{port}"
        self.server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", lifespan="on"))
        self.thread = threading.Thread(target=self.server.run, daemon=True)

    def start(self):
        self.thread.start()
        for _ in range(100):
            if self.server.started:
                return self
            time.sleep(0.05)
        raise RuntimeError("serveur de test non démarré")

    def stop(self):
        self.server.should_exit = True
        self.thread.join(5)


def make_demo_server(token: str | None = TOKEN, ready_ok: bool = True):
    def ready():
        if not ready_ok:
            raise ConnectionError("PostgreSQL indisponible")

    srv = create_server("demo", ready_check=ready)

    @srv.tool
    def add(a: int, b: int) -> int:
        """Additionne deux entiers."""
        return a + b

    @srv.tool
    async def slow(seconds: float) -> str:
        """Dort puis répond."""
        await asyncio.sleep(seconds)
        return "fini"

    @srv.tool
    def boom() -> str:
        """Échoue toujours."""
        raise ValueError("Requête refusée : test")

    return srv


@pytest.fixture()
def demo(monkeypatch):
    """Serveur de démonstration protégé par jeton ; retourne l'objet Running (stop()/start() pour simuler un redémarrage)."""
    monkeypatch.setenv("MCP_AUTH_TOKEN", TOKEN)
    srv = make_demo_server()
    port = free_port()
    app = srv.http_app(path="/mcp", stateless_http=True)
    running = Running(app, port).start()
    running.make_app = lambda: make_demo_server().http_app(path="/mcp", stateless_http=True)
    yield running
    running.stop()


@pytest.fixture()
def garbage_server():
    """Faux serveur qui répond n'importe quoi sur /mcp (réponse MCP invalide)."""
    async def junk(request):
        return PlainTextResponse("ceci n'est pas du MCP", status_code=200)

    running = Running(Starlette(routes=[Route("/mcp", junk, methods=["GET", "POST", "DELETE"])]), free_port()).start()
    yield running
    running.stop()


def restart(running: Running) -> Running:
    """Arrête puis relance un serveur sur le même port (redémarrage de conteneur)."""
    running.stop()
    return Running(running.make_app(), running.port).start()


def wait_http_ok(url: str, tries: int = 50):
    for _ in range(tries):
        try:
            if httpx.get(url, timeout=1).status_code == 200:
                return
        except httpx.HTTPError:
            time.sleep(0.1)
    raise RuntimeError(url)
