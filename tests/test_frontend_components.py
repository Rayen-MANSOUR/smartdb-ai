import httpx
import pytest

from frontend import components as c


def test_verdict_messages():
    assert c.verdict_message(None)[0] == "info"
    assert c.verdict_message({"ok": True, "ungrounded": [], "checked": 3}) == (
        "success", "3 chiffre(s) vérifié(s) dans les résultats des outils.")
    level, text = c.verdict_message({"ok": False, "ungrounded": ["99", "1 500"], "checked": 4})
    assert level == "warning" and "99, 1 500" in text


def test_agents_label():
    assert c.agents_label(["database", "analytics"]) == "Base de données, Analytique"
    assert c.agents_label([]) == "aucun"


def test_ask_success(monkeypatch):
    monkeypatch.setattr(httpx, "post", lambda *a, **k: httpx.Response(200, json={"answer": "ok"}))
    assert c.ask("question ?")["answer"] == "ok"


def test_ask_api_error_shows_detail(monkeypatch):
    monkeypatch.setattr(httpx, "post", lambda *a, **k: httpx.Response(429, json={"detail": "Quota atteint"}))
    with pytest.raises(c.ApiError, match="429.*Quota atteint"):
        c.ask("question ?")


def test_ask_unreachable_api(monkeypatch):
    def boom(*a, **k):
        raise httpx.ConnectError("refused")
    monkeypatch.setattr(httpx, "post", boom)
    with pytest.raises(c.ApiError, match="injoignable"):
        c.ask("question ?")


def test_get_sources_unreachable(monkeypatch):
    def boom(*a, **k):
        raise httpx.ConnectError("refused")
    monkeypatch.setattr(httpx, "get", boom)
    assert c.get_sources() == []
