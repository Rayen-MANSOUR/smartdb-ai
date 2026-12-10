import hashlib
import json

import pytest

from data.novatel.cli import generate
from data.novatel.config import SCALES, get_scale, module_rng
from data.novatel.reference import build_reference, products, suppliers
from data.novatel.validate import validate_reference


@pytest.mark.parametrize("name", list(SCALES))
def test_reference_respects_invariants_at_every_scale(name):
    scale = get_scale(name)
    tables = build_reference(scale, 42)
    assert validate_reference(tables) == []
    assert len(tables["products"]) == scale.products
    assert len(tables["suppliers"]) == scale.suppliers


def test_same_seed_gives_identical_data_and_other_seed_differs():
    a, b = build_reference(get_scale("tiny"), 42), build_reference(get_scale("tiny"), 42)
    c = build_reference(get_scale("tiny"), 7)
    for name in a:
        assert a[name].equals(b[name])
    assert not a["products"].equals(c["products"])


def test_modules_are_independent():
    """Changer la graine d'un module n'affecte pas les autres : les sous-graines dépendent du nom du module."""
    x = module_rng(42, "sites").random(3)
    assert (module_rng(42, "sites").random(3) == x).all()
    assert (module_rng(42, "warehouses").random(3) != x).any()
    tiny = get_scale("tiny")
    sup = suppliers(tiny, 42)
    assert products(tiny, 42, sup).equals(products(tiny, 42, sup))


def test_cli_output_is_reproducible_and_hides_latent_columns(tmp_path):
    m1 = generate("tiny", 42, tmp_path / "a")
    m2 = generate("tiny", 42, tmp_path / "b")
    assert m1["tables"] == m2["tables"]
    header = (tmp_path / "a" / "suppliers.csv").read_text(encoding="utf-8").splitlines()[0]
    assert "_ontime_rate" not in header and "_base_lead_days" not in header
    manifest = json.loads((tmp_path / "a" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["seed"] == 42 and manifest["as_of_date"] == "2026-12-01"
    digest = hashlib.sha256((tmp_path / "a" / "products.csv").read_bytes()).hexdigest()
    assert manifest["tables"]["products"]["sha256"] == digest


def test_v1_identifiers_format_is_kept():
    t = build_reference(get_scale("small"), 42)
    assert t["products"].product_id.str.fullmatch(r"REF-\d{4}").all()
    assert t["suppliers"].supplier_id.str.fullmatch(r"SUP-\d{3}").all()
    assert t["warehouses"].warehouse_id.str.fullmatch(r"WH-\d{2}").all()
    assert {"5G", "4G", "Fibre", "Routeur", "Antenne"} == set(t["products"].category)


def test_validation_detects_broken_reference():
    t = build_reference(get_scale("tiny"), 42)
    t["products"].loc[0, "supplier_id"] = "SUP-999"
    assert any("supplier_id" in e for e in validate_reference(t))
