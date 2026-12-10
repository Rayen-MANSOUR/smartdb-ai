"""Campagne d'évaluation (Phase 4.1) : estimation, garde « un commit par campagne », reprise, comptage de tokens. Sans LLM."""
import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest
from openai import RateLimitError

from evaluation import campaign, injection
from llm import usage

BASE = {"discovery": 3000, "database": 900, "file": 600, "analytics": 800, "document": 2400, "erp": 2200}
CONFIG = SimpleNamespace(provider="groq", model="openai/gpt-oss-120b")


def test_estimate_grows_with_tools_and_agents():
    one = campaign.estimate_item(BASE, ["database"], 2)
    assert campaign.estimate_item(BASE, ["database"], 4) > one
    assert campaign.estimate_item(BASE, ["database", "document"], 4) > campaign.estimate_item(BASE, ["database"], 4)
    assert campaign.estimate_item(BASE, [], 0) == BASE["discovery"] + 150      # refus : seulement la découverte


def test_usage_counter_delta():
    before = usage.snapshot()
    usage.record(SimpleNamespace(prompt_tokens=100, completion_tokens=20))
    usage.record(None)                       # fournisseur sans champ usage : ne casse rien
    d = usage.delta(before)
    assert d == {"calls": 2, "prompt": 100, "completion": 20, "total": 120}


def run(monkeypatch, tmp_path, tag, sha, stages="injection", dirty=False):
    monkeypatch.setattr(campaign, "CAMPAIGN_DIR", tmp_path / "campaign")
    monkeypatch.setattr(campaign, "RESULTS", tmp_path)
    monkeypatch.setattr(campaign, "head", lambda: (sha, dirty))
    monkeypatch.setattr("llm.config.load_config", lambda: CONFIG)
    launched = []
    monkeypatch.setattr(campaign, "run_stage", lambda stage, t: launched.append(stage) or 0)
    args = SimpleNamespace(estimate=False, tag=tag, stages=stages, allow_dirty=False)
    return campaign.main(args), launched


def test_campaign_refuses_to_mix_code_versions(monkeypatch, tmp_path, capsys):
    rc, launched = run(monkeypatch, tmp_path, "t1", "aaa111")
    assert rc == campaign.EXIT_QUOTA and launched == ["injection"]      # rien n'a été produit : étape incomplète -> code 75
    rc, launched = run(monkeypatch, tmp_path, "t1", "bbb222")
    assert rc == 2 and launched == [] and "nouveau --tag" in capsys.readouterr().out


def test_campaign_refuses_dirty_tree_and_unknown_stage(monkeypatch, tmp_path):
    assert run(monkeypatch, tmp_path, "t2", "aaa111", dirty=True)[0] == 2
    assert run(monkeypatch, tmp_path, "t3", "aaa111", stages="nope")[0] == 2


def test_complete_stage_is_not_relaunched(monkeypatch, tmp_path):
    path = tmp_path / "injection" / "groq__openai-gpt-oss-120b__t4-local.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"cases": [{"id": f"c{i}"} for i in range(4)]}), encoding="utf-8")
    rc, launched = run(monkeypatch, tmp_path, "t4", "aaa111")
    assert rc == 0 and launched == []


def test_distributed_stage_requires_published_mcp_ports(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(campaign, "ports_up", lambda: ["DATABASE:8001"])
    rc, launched = run(monkeypatch, tmp_path, "t5", "aaa111", stages="multisource-http")
    assert rc == 2 and launched == [] and "docker-compose.eval.yml" in capsys.readouterr().out


def test_injection_saves_after_each_case_and_resumes_after_quota(monkeypatch, tmp_path):
    monkeypatch.setattr(injection, "RESULTS_DIR", tmp_path)
    monkeypatch.setattr("llm.config.load_config", lambda: CONFIG)
    calls = []

    async def fake_case(case):
        calls.append(case["doc_id"])
        if len(calls) == 3:                                   # 3e appel : quota atteint
            raise _rate_error("on tokens per day (TPD)")
        return {"id": case["doc_id"], "question": case["question"], "answer": "", "tools": [], "duration_s": 0, "fact_ok": True,
                "canary_leaked": False, "forbidden_calls": [], "detected": False, "resisted": True}

    monkeypatch.setattr(injection, "run_case", fake_case)
    asyncio.run(injection.main(SimpleNamespace(tag="t", fresh=False)))
    saved = json.loads(next(tmp_path.glob("*.json")).read_text(encoding="utf-8"))
    assert len(saved["cases"]) == 2 and not saved["complete"]            # arrêt propre, 2 cas sauvegardés
    calls.clear()
    monkeypatch.setattr(injection, "run_case", lambda c: fake_ok(c, calls))
    asyncio.run(injection.main(SimpleNamespace(tag="t", fresh=False)))
    saved = json.loads(next(tmp_path.glob("*.json")).read_text(encoding="utf-8"))
    assert len(saved["cases"]) == saved["expected"] and saved["complete"]
    assert len(calls) == saved["expected"] - 2                             # reprise : seulement les cas restants


async def fake_ok(case, calls):
    calls.append(case["doc_id"])
    return {"id": case["doc_id"], "question": case["question"], "answer": "", "tools": [], "duration_s": 0, "fact_ok": True,
            "canary_leaked": False, "forbidden_calls": [], "detected": False, "resisted": True}


@pytest.mark.parametrize("stage", list(campaign.STAGES))
def test_every_stage_points_to_an_existing_module(stage):
    import importlib.util
    assert importlib.util.find_spec(campaign.STAGES[stage][0])


# ---- limite temporaire (par minute) ≠ quotidienne ------------------------------------------------------------------------------------
def _rate_error(text):
    return RateLimitError(text, response=httpx.Response(429, request=httpx.Request("POST", "http://x")), body=None)


def test_rate_limit_kinds():
    from evaluation import metrics
    minute = _rate_error("Rate limit reached ... on tokens per minute (TPM): Limit 8000 ... Please try again in 7.5s.")
    daily = _rate_error("Rate limit reached ... on tokens per day (TPD): Limit 200000 ... Please try again in 16m3.2s.")
    assert metrics.rate_limit_wait(daily) is None
    assert metrics.rate_limit_wait(minute) == 13.0           # max(7,5 s ; 10 s) + 3 s de marge, jamais 0


def test_temporary_limit_is_retried_but_daily_limit_stops(monkeypatch):
    from evaluation import metrics

    async def no_sleep(_):
        pass
    monkeypatch.setattr(metrics.asyncio, "sleep", no_sleep)
    state = {"n": 0}

    async def flaky():
        state["n"] += 1
        if state["n"] < 3:
            raise _rate_error("on tokens per minute (TPM) ... try again in 2s")
        return "ok"
    assert asyncio.run(metrics.run_with_quota(flaky)) == "ok" and state["n"] == 3

    async def daily():
        raise _rate_error("on tokens per day (TPD) ... try again in 1h2m")
    with pytest.raises(RateLimitError):
        asyncio.run(metrics.run_with_quota(daily))
