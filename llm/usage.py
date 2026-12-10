"""Compteur de tokens du processus (alimenté par LLMGateway) : permet de mesurer la consommation de chaque scénario d'évaluation."""
import threading

_lock = threading.Lock()
_total = {"calls": 0, "prompt": 0, "completion": 0}


def record(usage) -> None:
    """`usage` : champ usage d'une réponse OpenAI-compatible (peut être absent)."""
    with _lock:
        _total["calls"] += 1
        _total["prompt"] += int(getattr(usage, "prompt_tokens", 0) or 0)
        _total["completion"] += int(getattr(usage, "completion_tokens", 0) or 0)


def snapshot() -> dict:
    with _lock:
        return dict(_total)


def delta(since: dict) -> dict:
    now = snapshot()
    d = {k: now[k] - since[k] for k in now}
    return {**d, "total": d["prompt"] + d["completion"]}
