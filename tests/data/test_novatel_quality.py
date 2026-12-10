import pytest

from data.novatel.cli import build_all
from data.novatel.documents import build_documents
from data.novatel.quality import MIN_CASES, build_report, scenarios


@pytest.fixture(scope="module")
def small():
    tables, art = build_all("small", 42, with_files=True)
    docs, _ = build_documents(42, tables)
    return tables, art, docs


def test_all_14_business_scenarios_have_data_at_small_scale(small):
    cases = scenarios(*small)
    assert [c[0] for c in cases] == [f"S{i}" for i in range(1, 15)]
    empty = [c[0] for c in cases if c[2] == 0]
    assert empty == [], f"scénarios sans données : {empty}"


def test_core_scenarios_are_not_thin(small):
    """Les scénarios qui structurent le benchmark doivent avoir plusieurs cas, pas un seul."""
    by = {c[0]: c[2] for c in scenarios(*small)}
    for sid in ("S1", "S2", "S4", "S8", "S9", "S10", "S12", "S14"):
        assert by[sid] >= MIN_CASES, (sid, by[sid])


def test_s1_cases_really_have_lead_time_above_sla(small):
    """Vérifie le critère de S1 de façon indépendante : au moins un produit à risque a un délai supérieur au SLA actif."""
    tables, _, _ = small
    inv, prod, ct = tables["inventory"], tables["products"].set_index("product_id"), tables["contracts"]
    sla = ct[ct.status == "active"].set_index("supplier_id").sla_delivery_days
    low = set(inv[inv.quantity < inv.safety_stock].product_id)
    assert any(prod.lead_time_days[p] > sla.get(prod.supplier_id[p], 10**9) for p in low)


def test_report_is_generated_and_states_its_limits():
    text = build_report(["tiny", "small"])
    assert "Couverture des 14 scénarios" in text and "Limites connues" in text and "| S14 |" in text
    assert "Temps de génération" in text
