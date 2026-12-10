import copy
import os

import psycopg
import pytest
from dotenv import load_dotenv

from data.novatel.cli import build_all, generate
from data.novatel.commerce import build_commerce
from data.novatel.config import AS_OF_DATE, get_scale
from data.novatel.reference import build_reference
from data.novatel.validate import validate_commerce
from data.novatel.writers import load_postgres

load_dotenv()


@pytest.fixture(scope="module")
def tiny():
    return build_all("tiny", 42)


def _parts(seed=42):
    scale = get_scale("tiny")
    ref = build_reference(scale, seed)
    com, art = build_commerce(scale, seed, ref)
    return ref, com, art


@pytest.mark.parametrize("scale", ["tiny", "small"])
def test_invariants_hold(scale):
    build_all(scale, 42)  # lève SystemExit si un invariant est violé


def test_generation_is_deterministic():
    _, c1, a1 = _parts()
    _, c2, a2 = _parts()
    for name in c1:
        assert c1[name].equals(c2[name])
    assert a1["anomalies"] == a2["anomalies"]
    _, c3, _ = _parts(seed=7)
    assert not c1["orders"].equals(c3["orders"])


def test_v1_columns_and_order_statuses_present(tiny):
    tables, _ = tiny
    o = tables["orders"]
    assert {"order_id", "product_id", "supplier_id", "order_date", "quantity", "unit_price", "status",
            "expected_delivery", "actual_delivery"} <= set(o.columns)
    assert {"delivered", "delayed"} <= set(o.status)
    assert {"pending", "shipped", "cancelled"} & set(o.status)  # les statuts « en cours » existent enfin
    assert o.po_number.str.fullmatch(r"PO-\d{4}-\d{6}").all()


def test_no_event_after_reference_date(tiny):
    o = tiny[0]["orders"]
    assert (o.order_date < AS_OF_DATE).all()
    assert (o.actual_delivery.dropna() <= AS_OF_DATE).all()  # corrige l'incohérence n°1 de l'audit (225 livraisons futures)


def test_reliability_is_derived_from_observed_lateness(tiny):
    tables, _ = tiny
    done = tables["orders"][tables["orders"].status.isin(["delivered", "delayed"])]
    obs = done.assign(ok=done.status.eq("delivered")).groupby("supplier_id").ok.mean()
    score = tables["suppliers"].set_index("supplier_id").reliability_score.reindex(obs.index)
    assert (score - obs).abs().max() < 0.05


def test_safety_stock_file_equals_inventory_sum(tiny):
    tables, art = tiny
    by_product = tables["inventory"].groupby("product_id").safety_stock.sum()
    assert (art["safety_stock"].set_index("product_id").safety_stock == by_product.reindex(art["safety_stock"].product_id).to_numpy()).all()


def test_about_six_percent_of_products_are_at_risk(tiny):
    tables, _ = tiny
    inv = tables["inventory"]
    risky = inv[inv.quantity < inv.safety_stock].product_id.nunique()
    assert 1 <= risky <= 0.15 * inv.product_id.nunique()


# --- Le validateur doit détecter des données corrompues (sinon les invariants ne prouvent rien) ---
def _unknown_product(t, a):
    t["orders"].loc[0, "product_id"] = "REF-9999"


def _shift_stock(t, a):
    t["inventory"]["quantity"] = t["inventory"].quantity + 1


def _all_delayed(t, a):
    t["orders"]["status"] = "delayed"


def _constant_score(t, a):
    t["suppliers"]["reliability_score"] = 0.5


@pytest.mark.parametrize("mutation, expected", [
    (lambda t, a: None, None),  # témoin : données intactes, aucune erreur
    (_unknown_product, "inconnues"),
    (_shift_stock, "bilan"),
    (_all_delayed, "statut"),
    (_constant_score, "corrélé"),
])
def test_validator_detects_corruption(mutation, expected):
    ref, com, art = _parts()
    com, art = {k: v.copy() for k, v in com.items()}, copy.deepcopy(art)
    mutation(com, art)
    errors = validate_commerce(ref, com, art)
    if expected is None:
        assert errors == []
    else:
        assert any(expected in e for e in errors), errors


def test_cli_writes_files_and_ground_truth(tmp_path):
    m = generate("tiny", 42, tmp_path)
    assert m["stage"].startswith("1.") and m["anomalies"]["price_off_contract"] > 0
    assert (tmp_path / "ground_truth" / "anomalies.json").exists()
    assert (tmp_path / "ground_truth" / "stock_balance.csv").exists()
    assert "_ontime_rate" not in (tmp_path / "suppliers.csv").read_text(encoding="utf-8")


def test_load_into_scratch_database(tiny):
    """Charge dans une base temporaire (la base `telecom` n'est jamais touchée)."""
    admin_url = os.getenv("POSTGRES_URL", "postgresql://smartdb:smartdb@localhost:5432/telecom")
    base, _, dbname = admin_url.rpartition("/")
    scratch = "novatel_scratch_test"
    try:
        admin = psycopg.connect(admin_url, autocommit=True, connect_timeout=3)
    except psycopg.OperationalError:
        pytest.skip("PostgreSQL indisponible")
    try:
        admin.execute(f"DROP DATABASE IF EXISTS {scratch}")
        admin.execute(f"CREATE DATABASE {scratch}")
        url = f"{base}/{scratch}"
        from pathlib import Path
        sql = Path(__file__).resolve().parents[2] / "data" / "sql"
        with psycopg.connect(url, autocommit=True) as c:
            c.execute((sql / "001_base.sql").read_text(encoding="utf-8"))
            c.execute((sql / "002_novatel.sql").read_text(encoding="utf-8"))
        tables, _ = tiny
        load_postgres(tables, url)
        load_postgres(tables, url)  # rejouable : le chargement est idempotent
        with psycopg.connect(url) as c:
            assert c.execute("SELECT count(*) FROM orders").fetchone()[0] == len(tables["orders"])
            # Intégrité référentielle effective (contraintes PostgreSQL) et requête de jointure réaliste
            n = c.execute("""SELECT count(*) FROM orders o JOIN contracts c USING (contract_id)
                             JOIN products p ON p.product_id = o.product_id WHERE o.status = 'delayed'""").fetchone()[0]
            assert n == int((tables["orders"].status == "delayed").sum())
            assert c.execute("SELECT count(*) FROM inventory WHERE quantity < safety_stock").fetchone()[0] > 0
    finally:
        admin.execute(f"DROP DATABASE IF EXISTS {scratch} WITH (FORCE)")
        admin.close()
