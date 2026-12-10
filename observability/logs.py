"""Logs JSON sans secret : on journalise des *métadonnées* d'appel (outil, durée, statut, taille des arguments), jamais leur contenu."""
import contextlib
import contextvars
import json
import logging
import os
import sys
import time
import uuid

_request_id: contextvars.ContextVar[str | None] = contextvars.ContextVar("request_id", default=None)
_agent: contextvars.ContextVar[str | None] = contextvars.ContextVar("agent", default=None)
_RESERVED = set(logging.LogRecord("", 0, "", 0, "", (), None).__dict__) | {"message", "asctime"}
_SENSITIVE = ("password", "secret", "token", "api_key", "apikey", "authorization", "key")


def new_request_id() -> str:
    return uuid.uuid4().hex[:12]


def current_request_id() -> str | None:
    return _request_id.get()


def current_agent() -> str | None:
    return _agent.get()


@contextlib.contextmanager
def request_context(request_id: str | None = None, agent: str | None = None):
    """Fixe l'identifiant de la requête utilisateur (et l'agent courant) pour tous les logs émis dans le bloc."""
    t1 = _request_id.set(request_id or _request_id.get() or new_request_id())
    t2 = _agent.set(agent or _agent.get())
    try:
        yield _request_id.get()
    finally:
        _request_id.reset(t1)
        _agent.reset(t2)


def _clean(value):
    if isinstance(value, dict):
        return {k: "***" if any(s in str(k).lower() for s in _SENSITIVE) else _clean(v) for k, v in value.items()}
    return value


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        out = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created)) + f".{int(record.msecs):03d}Z",
               "level": record.levelname, "logger": record.name, "event": record.getMessage()}
        out.update(_clean({k: v for k, v in record.__dict__.items() if k not in _RESERVED}))
        if record.exc_info:
            out["error_type"] = record.exc_info[0].__name__
        return json.dumps(out, ensure_ascii=False, default=str)


def configure_logging(level: str | None = None) -> None:
    """Un seul handler JSON sur stderr pour les loggers `mcp.*` et `smartdb.*` (idempotent)."""
    level = (level or os.getenv("LOG_LEVEL", "INFO")).upper()
    for name in ("mcp", "smartdb"):
        lg = logging.getLogger(name)
        lg.setLevel(level)
        if not any(isinstance(h.formatter, JsonFormatter) for h in lg.handlers):
            h = logging.StreamHandler(sys.stderr)
            h.setFormatter(JsonFormatter())
            lg.addHandler(h)
        lg.propagate = False


def log_event(logger: logging.Logger, event: str, level: int = logging.INFO, **fields) -> None:
    """Évènement structuré ; ajoute request_id et agent s'ils sont définis."""
    extra = {k: v for k, v in {"request_id": current_request_id(), "agent": current_agent(), **fields}.items() if v is not None}
    logger.log(level, event, extra=extra)
