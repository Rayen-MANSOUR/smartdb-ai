"""Retry de la gateway sur appel d'outil mal formé (sans réseau)."""
import httpx
import pytest
from openai import BadRequestError

from llm.config import LLMConfig
from llm.gateway import LLMGateway

CFG = LLMConfig("groq", "m", "http://x", "k")


def bad_request(msg):
    req = httpx.Request("POST", "http://x")
    return BadRequestError(msg, response=httpx.Response(400, request=req), body=None)


class FakeCompletions:
    def __init__(self, errors):
        self.errors, self.calls = list(errors), 0

    def create(self, **kw):
        self.calls += 1
        if self.errors:
            raise self.errors.pop(0)
        return type("R", (), {"choices": [type("C", (), {"message": "ok"})()]})()


def gateway(errors):
    g = LLMGateway(CFG)
    fake = FakeCompletions(errors)
    g._client = type("Cl", (), {"chat": type("Ch", (), {"completions": fake})()})()
    return g, fake


def test_retries_malformed_tool_call():
    g, fake = gateway([bad_request("tool call validation failed: x")] * 2)
    assert g.chat([], tools=[{"type": "function"}]) == "ok" and fake.calls == 3


def test_gives_up_after_max_retries():
    g, fake = gateway([bad_request("tool call validation failed")] * 10)
    with pytest.raises(BadRequestError):
        g.chat([], tools=[{"type": "function"}])
    assert fake.calls == 4


def test_other_400_not_retried():
    g, fake = gateway([bad_request("invalid model")])
    with pytest.raises(BadRequestError):
        g.chat([], tools=[{"type": "function"}])
    assert fake.calls == 1
