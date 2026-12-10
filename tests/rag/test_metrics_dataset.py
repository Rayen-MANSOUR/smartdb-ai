"""Métriques de récupération et jeu de référence : valeurs calculées à la main, indépendance vis-à-vis de l'index. Sans LLM."""
import math

import pytest

from rag import eval_dataset as ds
from rag import metrics as m

GOLD = ["d2", "d5"]
RANKED = ["d1", "d2", "d3", "d4", "d5"]


def test_recall_precision_mrr_ndcg_by_hand():
    assert m.recall_at_k(RANKED, GOLD, 1) == 0.0 and m.recall_at_k(RANKED, GOLD, 2) == 0.5 and m.recall_at_k(RANKED, GOLD, 5) == 1.0
    assert m.precision_at_k(RANKED, GOLD, 2) == 0.5 and m.precision_at_k(RANKED, GOLD, 5) == 0.4
    assert m.precision_at_k(["d2"], GOLD, 5) == pytest.approx(0.2)            # places vides = non pertinentes
    assert m.reciprocal_rank(RANKED, GOLD) == 0.5 and m.reciprocal_rank(["x"], GOLD) == 0.0
    dcg = 1 / math.log2(3) + 1 / math.log2(6)
    ideal = 1 / math.log2(2) + 1 / math.log2(3)
    assert m.ndcg_at_k(RANKED, GOLD, 5) == pytest.approx(dcg / ideal)
    assert m.ndcg_at_k(["d2", "d5"], GOLD, 5) == pytest.approx(1.0)


def test_empty_gold_never_divides_by_zero():
    assert m.recall_at_k(RANKED, [], 5) == 0.0 and m.ndcg_at_k(RANKED, [], 5) == 0.0 and m.reciprocal_rank(RANKED, []) == 0.0


def test_answer_at_k_needs_gold_document_and_answer_text():
    passages = [("d1", "texte 197000 heures"), ("d2", "rien"), ("d2", "MTBF 197000 heures")]
    assert m.answer_at_k(passages, ["d2"], ["197000"], 2) == 0.0           # le bon document est là mais sans la valeur
    assert m.answer_at_k(passages, ["d2"], ["197000"], 3) == 1.0
    assert m.answer_at_k(passages, ["d9"], ["197000"], 3) == 0.0           # la valeur est dans un autre document : faux
    assert m.answer_at_k(passages, [], ["197000"], 3) is None and m.answer_at_k(passages, ["d2"], [], 3) is None


def test_summarize_means_and_latency():
    row = {"recall": {1: 1.0, 3: 1.0}, "precision": {1: 1.0, 3: 1 / 3}, "ndcg": {1: 1.0, 3: 1.0}, "mrr": 1.0,
           "answer": {1: 1.0, 3: None}, "latency_ms": 10.0}
    s = m.summarize([row, {**row, "mrr": 0.5, "latency_ms": 30.0}], ks=(1, 3))
    assert s["queries"] == 2 and s["mrr"] == 0.75 and s["answer"] == {1: 1.0, 3: None} and s["latency_ms"]["mean"] == 20.0


def test_value_forms_cover_french_formats():
    assert ds.value_forms(1.5) == ["1,5", "1.5"] and ds.value_forms(3.0) == ["3"] and ds.value_forms(197000)[:2] == ["197000", "197 000"]
    assert ds.value_forms("B (note") == ["B (note"] and ds.value_forms(None) == []


MANIFEST = [
    {"doc_id": "DOC-DS-REF-0001", "type": "datasheet", "entities": {"product_id": ["REF-0001"]},
     "facts": {"mtbf_hours": 150000, "warranty_years": 2, "max_temp_c": 55}},
    {"doc_id": "DOC-CTR-A", "type": "contract", "entities": {"supplier_id": ["SUP-000"], "contract_id": ["CTR-A"]},
     "facts": {"sla_delivery_days": 54, "late_penalty_pct_per_week": 1.5, "payment_terms_days": 45}},
    {"doc_id": "DOC-CTR-B", "type": "contract", "entities": {"supplier_id": ["SUP-000"], "contract_id": ["CTR-B"]},
     "facts": {"sla_delivery_days": 60, "late_penalty_pct_per_week": 0.5, "payment_terms_days": 30}},
    {"doc_id": "DOC-AUD-2026-SUP-000", "type": "audit_report", "entities": {"supplier_id": ["SUP-000"]},
     "facts": {"audit_score": 87, "rating": "B", "audit_date": "2026-05-15", "supplier_name_written": "Veltrion Networks"}},
    {"doc_id": "DOC-SUB-000", "type": "substitution_procedure", "entities": {"product_id": ["REF-0009"]},
     "facts": {"product_id": "REF-0009", "substitute_product_id": "REF-0147"}},
    {"doc_id": "DOC-PROC-FAM-4G-ENB", "type": "maintenance_procedure", "entities": {"family_code": ["FAM-4G-ENB"]},
     "facts": {"estimated_duration_hours": 4}},
    {"doc_id": "DOC-POL", "type": "policy", "entities": {}, "facts": {"po_approval_threshold_eur": 10000, "late_delivery_threshold_days": 5,
                                                                    "single_source_max_share_pct": 60}},
]


def test_dataset_is_built_from_the_manifest_only_and_is_deterministic():
    a = ds.build(MANIFEST, {"REF-0001": {"name": "CBL-FO-1"}})
    b = ds.build(MANIFEST, {"REF-0001": {"name": "CBL-FO-1"}})
    assert [q.__dict__ for q in a] == [q.__dict__ for q in b]
    by = {}
    for q in a:
        by.setdefault(q.category, []).append(q)
    assert [q.gold for q in by["datasheet_id"]] == [["DOC-DS-REF-0001"]] * 2 and "REF-0001" in by["datasheet_id"][0].text
    assert "CBL-FO-1" in by["datasheet_name"][0].text and "REF-" not in by["datasheet_name"][0].text    # requête sans identifiant
    assert by["contract_supplier"][0].gold == ["DOC-CTR-A", "DOC-CTR-B"] and "Veltrion Networks" in by["contract_supplier"][0].text
    assert "SUP-000" not in by["contract_supplier"][0].text
    assert by["maintenance_semantic"][0].gold == ["DOC-PROC-FAM-4G-ENB"] and "station de base 4g" in by["maintenance_semantic"][0].text
    assert all(q.gold == [] for q in by["negative"]) and len(by["negative"]) == 8
    assert {q.split for q in a} <= {"dev", "test"}


def test_questions_never_contain_the_expected_answer_for_value_questions():
    for q in ds.build(MANIFEST, {"REF-0001": {"name": "CBL-FO-1"}}):
        if q.category in ("datasheet_id", "contract_id", "policy") and q.answer_forms:
            assert not any(f in q.text for f in q.answer_forms if len(f) > 2), q.text


def test_real_dataset_covers_all_documents_it_targets():
    try:
        qs = ds.build()
    except FileNotFoundError:
        pytest.skip("données NovaTel non générées")
    assert len(qs) > 150 and {q.split for q in qs} == {"dev", "test"}
    assert sum(1 for q in qs if q.kind == "negative") == 8
    assert all(q.gold and q.answer_forms for q in qs if q.kind != "negative")
