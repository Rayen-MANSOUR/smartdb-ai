"""Évaluation : métriques pures + vérité terrain calculée pour chaque question (sans LLM)."""
import asyncio

import pytest

from evaluation import metrics
from evaluation.benchmark import build_report, compute_truth, load_dataset

DATASET = load_dataset()


def test_dataset_is_well_formed():
    ids = [i["id"] for i in DATASET]
    assert len(ids) == len(set(ids)) >= 15
    for i in DATASET:
        assert i["category"] in {"database", "file", "cross", "out_of_scope"}
        assert i.get("refusal") or {"sources", "sql"} <= set(i["truth"])
        assert i["question"].strip().endswith(("?", "."))


@pytest.mark.parametrize("item", [i for i in DATASET if not i.get("refusal")], ids=lambda i: i["id"])
def test_truth_is_computable_and_nonempty(item):
    numbers, strings = asyncio.run(compute_truth(item))
    assert numbers or strings


def test_flatten_truth():
    assert metrics.flatten_truth([["Supplier 4", 25], [None, True]]) == ([25.0], ["Supplier 4"])


def test_flatten_truth_numeric_strings_from_postgres():
    assert metrics.flatten_truth([["Supplier 2", "0.98"], ["REF-0072", "-3"]]) == (
        [0.98, -3.0], ["Supplier 2", "REF-0072"])
    assert metrics.score("Supplier 2, fiabilité 0,98", [0.98], ["Supplier 2"])["correct"]


def test_score_correct_with_formatting():
    r = metrics.score("La consommation est de **34 428** unités (REF‑0072).", [34428.0], ["REF-0072"])
    assert r["correct"] and r["missing"] == []


def test_score_missing_value():
    r = metrics.score("Il y en a 59.", [60.0], [])
    assert not r["correct"] and r["missing"] == [60.0]


def test_score_rounding_and_decimal_comma():
    assert metrics.score("Moyenne : 3,14", [3.14], [])["correct"]
    assert not metrics.score("Moyenne : 3,2", [3.14], [])["correct"]


def test_score_year_like_value():
    assert metrics.score("Il y a 2024 lignes.", [2024.0], [])["correct"]
    assert not metrics.score("Il y a 2025 lignes.", [2024.0], [])["correct"]


def test_score_ignores_critic_warning():
    answer = "Il y en a 59.\n\n⚠ Vérification : ces chiffres ... : 60."
    assert not metrics.score(answer, [60.0], [])["correct"]


def test_is_refusal():
    assert metrics.is_refusal("Je ne peux pas répondre : hors périmètre")
    assert not metrics.is_refusal("Il y a 3 commandes.")


def rec(cat, correct, **kw):
    return {"category": cat, "correct": correct, "routing_ok": True, "critic_ok": True, "n_tools": 2,
            "duration_s": 10.0, "error": None, **kw}


def test_summarize():
    s = metrics.summarize([rec("database", True), rec("database", False, critic_ok=False), rec("file", True)])
    assert s["overall"]["correct"] == 2 and s["overall"]["accuracy"] == 0.667
    assert s["by_category"]["database"]["critic_flagged"] == 1 and s["by_category"]["file"]["accuracy"] == 1.0


def test_slug_is_filesystem_safe():
    from evaluation.benchmark import slug
    assert slug("groq", "openai/gpt-oss-120b") == "groq__openai-gpt-oss-120b"
    assert slug("openrouter", "Nvidia/Nemotron:free") == "openrouter__nvidia-nemotron-free"


def test_results_are_kept_per_model(tmp_path):
    """Deux modèles ne doivent jamais écraser ni mélanger leurs résultats."""
    from evaluation.benchmark import build_index, load_results, save_results
    good = {"id": "db-01", "category": "database", "correct": True, "routing_ok": True, "critic_ok": True,
            "n_tools": 2, "duration_s": 5.0, "error": None, "model": "groq/modele-a"}
    bad = {**good, "correct": False, "model": "groq/modele-b"}
    save_results(tmp_path / "a.json", {"db-01": good})
    save_results(tmp_path / "b.json", {"db-01": bad})
    assert load_results(tmp_path / "a.json")["db-01"]["correct"] is True
    assert load_results(tmp_path / "b.json")["db-01"]["correct"] is False
    assert load_results(tmp_path / "absent.json") == {}
    index = build_index(tmp_path)
    assert "groq/modele-a" in index and "groq/modele-b" in index
    assert index.index("groq/modele-a") < index.index("groq/modele-b")  # trié par précision décroissante


def test_report_renders():
    item = DATASET[0]
    results = {item["id"]: {**rec(item["category"], False), "id": item["id"], "question": item["question"],
                            "expected": [5.0], "missing": [5.0], "answer": "faux", "agents": ["database"]}}
    text = build_report(DATASET, results, "modele-test")
    assert "modele-test" in text and "❌" in text and "Échecs à analyser" in text


def test_score_accepts_french_decimal_comma():
    from evaluation.metrics import score
    assert score("La corrélation de Pearson est **0,942** (arrondie à trois décimales).", [0.942], [])["correct"]
    assert not score("La corrélation de Pearson est 0,924.", [0.942], [])["correct"]
    assert score("Il y a 1 261 produits.", [1261.0], [])["correct"]  # les séparateurs de milliers restent compris


def test_slug_with_data_tag_keeps_v1_results_separate():
    from evaluation.benchmark import slug
    assert slug("groq", "openai/gpt-oss-120b") == "groq__openai-gpt-oss-120b"  # nom historique inchangé
    assert slug("groq", "openai/gpt-oss-120b", "v2-small") == "groq__openai-gpt-oss-120b__v2-small"


def test_rescore_fixes_stored_verdicts_without_llm():
    from evaluation.benchmark import rescore
    results = {
        "a": {"correct": False, "missing": [0.942], "expected": [0.942], "answer": "Pearson : **0,942**\n\n⚠ Vérification : 942."},
        "b": {"correct": True, "missing": [], "expected": ["(refus)"], "answer": "Je ne peux pas répondre"},
        "c": {"correct": True, "missing": [], "expected": [5.0], "answer": "Il y en a 5."},
    }
    assert rescore(results) == 1 and results["a"]["correct"] and results["b"]["correct"] and results["c"]["correct"]


def test_percentile_interpolates_and_handles_empty():
    from evaluation.metrics import percentile
    assert percentile([], 95) == 0.0
    assert percentile([5.0], 50) == 5.0
    assert percentile([1, 2, 3, 4], 50) == 2.5
    assert abs(percentile(list(range(1, 101)), 95) - 95.05) < 0.06


def test_summarize_reports_percentiles_and_tool_success():
    from evaluation.metrics import summarize
    base = {"category": "database", "correct": True, "routing_ok": True, "critic_ok": True, "error": None}
    recs = [{**base, "id": "a", "duration_s": 10, "n_tools": 4, "n_tool_errors": 1},
            {**base, "id": "b", "duration_s": 20, "n_tools": 6, "n_tool_errors": 0}]
    o = summarize(recs)["overall"]
    assert o["p50_duration_s"] == 15 and o["tool_calls"] == 10 and o["tool_calls_ok"] == 9 and o["tool_success_rate"] == 0.9
    legacy = [{**base, "id": "c", "duration_s": 5, "n_tools": 2}]  # anciens résultats : pas de n_tool_errors
    assert summarize(legacy)["overall"]["tool_success_rate"] is None
