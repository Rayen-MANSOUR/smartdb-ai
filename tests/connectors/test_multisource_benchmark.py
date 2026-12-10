"""Benchmark multisource : mesures déterministes (aucun LLM). Les vérités sont recalculées depuis les données locales."""
import pytest

from evaluation import multisource as ms
from evaluation import multisource_truth as truth

DATA = pytest.mark.skipif(not (truth.data_dir() / "sharepoint" / "manifest.json").exists(), reason="données NovaTel absentes")
ITEM = {"id": "x", "category": "c", "question": "q", "agents": [["document"], ["database"]],
        "sources": [["docs_contracts"], ["pg_contracts"]], "refs": [["DOC-CTR-2025-004"], ["pg_contracts"]]}
REF = {"source_type": "sharepoint", "source_id": "docs_contracts", "document_id": "DOC-CTR-2025-004"}


def state(answer, agents=("document",), plan=("docs_contracts",), refs=(REF,), verdict=None, trace=None):
    return {"answer": answer, "plan": {"sources": [{"source_id": s} for s in plan]}, "references": list(refs),
            "results": {a: {"trace": trace or [{"status": "ok"}]} for a in agents}, "verdict": verdict or {"ok": True}}


def test_scores_all_dimensions_for_a_good_answer():
    r = ms.evaluate(ITEM, state("La pénalité est de 1,5 % par semaine."), [([1.5], [])])
    assert r["correct"] and r["routing_ok"] and r["source_ok"] and r["citation_ok"] and r["task_completed"]
    assert r["n_tools"] == 1 and r["n_tool_errors"] == 0 and r["references"] == ["DOC-CTR-2025-004"]


def test_wrong_number_is_incorrect_and_alternatives_are_accepted():
    assert not ms.evaluate(ITEM, state("La pénalité est de 1 % par semaine."), [([1.5], [])])["correct"]
    assert ms.evaluate(ITEM, state("Il y en a 165."), [([661.0], []), ([165.0], [])])["correct"]


def test_routing_source_and_citation_failures_are_detected():
    r = ms.evaluate(ITEM, state("1,5 %", agents=("erp",), plan=("erp_invoices",), refs=()), [([1.5], [])])
    assert r["correct"] and not r["routing_ok"] and not r["source_ok"] and not r["citation_ok"]


def test_invented_citation_fails_citation_even_if_document_listed():
    bad = {"ok": False, "unknown_documents": ["DOC-X"]}
    assert ms.evaluate(ITEM, state("1,5 %", verdict=bad), [([1.5], [])])["citation_ok"] is False


def test_refusal_items():
    item = {**ITEM, "refusal": True, "agents": [], "sources": [], "refs": []}
    ok = ms.evaluate(item, state("Je ne peux pas répondre : aucune source.", agents=(), plan=(), refs=()), None)
    assert ok["correct"] and ok["routing_ok"] and ok["task_completed"] and ok["source_ok"] is None and ok["citation_ok"] is None
    assert ms.evaluate(item, state("Aucun document ne mentionne cette référence.", agents=("document",), refs=()), None)["correct"]
    invented = ms.evaluate(item, state("Le chiffre d'affaires est de 12 millions.", agents=("database",), refs=()), None)
    assert not invented["correct"] and not invented["task_completed"]


def test_task_not_completed_on_iteration_limit_or_wrongful_refusal():
    assert not ms.evaluate(ITEM, state("Limite d'itérations atteinte sans réponse."), [([1.5], [])])["task_completed"]
    assert not ms.evaluate(ITEM, state("Je ne peux pas répondre : x"), [([1.5], [])])["task_completed"]


def test_summary_metrics_and_latency_percentiles():
    def rec(i, correct, dur, errors=0):
        return {"id": i, "correct": correct, "routing_ok": correct, "source_ok": True, "citation_ok": None if i == 1 else correct,
                "task_completed": True, "duration_s": dur, "n_tools": 4, "n_tool_errors": errors, "error": None}
    s = ms.summarize([rec(1, True, 10), rec(2, False, 20, 1), rec(3, True, 60), {**rec(4, False, 0), "error": "boom"}])
    assert s["n"] == 4 and s["errors"] == 1 and s["correct"] == 2 and s["routing"] == (2, 3) and s["citation"] == (1, 2)
    assert s["tool_success"] == (11, 12) and s["p50_duration_s"] == 20.0 and s["avg_duration_s"] == 30.0


def test_report_contains_every_metric(tmp_path):
    r = {"id": "ms-01", "category": "documents", "question": "q ?", "correct": False, "routing_ok": True, "source_ok": True,
         "citation_ok": False, "task_completed": True, "duration_s": 5.0, "n_tools": 3, "n_tool_errors": 0, "agents": ["document"],
         "plan_sources": ["docs_datasheets"], "references": [], "answer": "faux", "expected": [197000.0], "missing": [197000.0],
         "transport": "local", "error": None}
    text = ms.build_report({"ms-01": r}, "groq/m", "abc123", "v2-small-phase4")
    for needle in ("Précision", "Routage", "Sélection des sources", "citations", "Complétion", "P50", "P95", "abc123", "Échecs à analyser"):
        assert needle in text, needle


@DATA
def test_truths_are_computed_from_data_without_llm():
    for s in truth.SCENARIOS:
        if s.get("refusal"):
            assert s["truth"] is None
            continue
        alts = s["truth"]()
        assert alts and all(nums or strs for nums, strs in alts), s["id"]


@DATA
def test_active_contract_truth_avoids_the_expired_contract_trap():
    active = truth.valid_contract("SUP-001")
    assert active["valid_to"] >= "2026-12-01" and active["facts"]["status"] == "active"
    expired = [d for d in truth.manifest() if d["type"] == "contract" and d["facts"]["supplier_id"] == "SUP-001" and d is not active]
    assert expired and expired[0]["facts"]["late_penalty_pct_per_week"] != active["facts"]["late_penalty_pct_per_week"]


def test_scenario_catalog_is_well_formed():
    ids = [s["id"] for s in truth.SCENARIOS]
    assert len(ids) == len(set(ids)) >= 10
    assert {s["category"] for s in truth.SCENARIOS} >= {"documents", "erp", "sql+documents", "erp+documents", "three-sources",
                                                        "ambiguous", "no-answer"}
