"""Boucle ReAct : budget de contexte (erreur 413 du fournisseur) et réponse finale à la limite d'itérations."""
import asyncio
import json
from types import SimpleNamespace as NS

from agents import react_agent
from agents.context import reference_date, with_reference_date
from agents.react_agent import FINAL_NUDGE, estimate_tokens, fit_budget, run_agent


def msgs(n_tools: int, size: int = 6000):
    out = [{"role": "system", "content": "sys"}, {"role": "user", "content": "q"}]
    for i in range(n_tools):
        out += [{"role": "assistant", "content": ""}, {"role": "tool", "tool_call_id": str(i), "content": f"R{i}" + "x" * size}]
    return out


def test_old_results_are_shortened_until_under_budget_and_the_latest_is_kept():
    m = msgs(4)
    assert estimate_tokens(m, None) > 6000
    cut = fit_budget(m, None, budget=6000)
    tools = [x for x in m if x["role"] == "tool"]
    assert cut >= 1 and estimate_tokens(m, None) <= 6000     # on s'arrête dès que le budget est respecté
    assert "abrégé" in tools[0]["content"] and tools[0]["content"].startswith("R0")
    assert len(tools[-1]["content"]) == 6002      # le plus récent n'est jamais touché


def test_nothing_is_cut_when_already_small():
    m = msgs(2, size=300)
    assert fit_budget(m, None) == 0 and all("abrégé" not in x["content"] for x in m)


class LoopLLM:
    """Appelle toujours un outil tant qu'il a des outils ; répond quand on lui retire les outils (consigne finale)."""

    def __init__(self):
        self.seen = []

    def chat(self, messages, tools=None, **kw):
        self.seen.append((len(messages), tools is not None, estimate_tokens(messages, tools)))
        if tools:
            return NS(content="", tool_calls=[NS(id=f"c{len(self.seen)}", function=NS(name="x_big", arguments="{}"))])
        assert messages[-1]["content"] == FINAL_NUDGE
        return NS(content="Réponse partielle : ce qui a été obtenu.", tool_calls=None)


class BigTools:
    async def list_tools(self):
        return [{"type": "function", "function": {"name": "x_big", "parameters": {"type": "object", "properties": {}}}}]

    async def call(self, name, args):
        return {"rows": ["y" * 5000]}


def test_iteration_limit_yields_a_final_answer_and_every_request_stays_under_budget():
    llm = LoopLLM()
    r = asyncio.run(run_agent("q", gateway=llm, verbose=False, toolset=BigTools(), max_iterations=5))
    assert r["answer"].startswith("Réponse partielle") and r["incomplete"] is True and len(r["trace"]) == 5
    assert llm.seen[-1][1] is False                       # dernier appel sans outils
    assert all(tokens <= react_agent.PROMPT_TOKEN_BUDGET + 1500 for _, _, tokens in llm.seen), llm.seen   # marge : dernier résultat intact


def test_iteration_limit_falls_back_to_the_historical_message_if_the_provider_fails():
    class Boom(LoopLLM):
        def chat(self, messages, tools=None, **kw):
            if not tools:
                raise RuntimeError("quota")
            return super().chat(messages, tools, **kw)
    r = asyncio.run(run_agent("q", gateway=Boom(), verbose=False, toolset=BigTools(), max_iterations=2))
    assert r["answer"].startswith("Limite d'itérations atteinte") and r["incomplete"] is True


def test_reference_date_comes_from_the_catalog_and_can_be_overridden(monkeypatch):
    monkeypatch.delenv("REFERENCE_DATE", raising=False)
    assert reference_date() == "2026-12-01"
    assert "2026-12-01" in with_reference_date("Question ?") and with_reference_date("Q").startswith("Q")
    monkeypatch.setenv("REFERENCE_DATE", "2025-03-04")
    assert "2025-03-04" in with_reference_date("Q")
    json.dumps(with_reference_date("Q"))
