import os
from pathlib import Path

import pandas as pd
import psycopg
import pytest
from dotenv import load_dotenv

from data.novatel.cli import build_all
from data.novatel.commerce import build_commerce
from data.novatel.config import AS_OF_DATE, get_scale
from data.novatel.maintenance import build_maintenance
from data.novatel.reference import build_reference
from data.novatel.validate import validate_maintenance
from data.novatel.writers import load_postgres

load_dotenv()


@pytest.fixture(scope="module")
def tiny():
    return build_all("tiny", 42)[0]


@pytest.fixture(scope="module")
def small():
    return build_all("small", 42)[0]


def _tables(seed=42):
    scale = get_scale("tiny")
    ref = build_reference(scale, seed)
    com, _ = build_commerce(scale, seed, ref)
    return {**ref, **com, **build_maintenance(scale, seed, ref, com)}


def test_deterministic_and_seed_sensitive():
    a, b, c = _tables(), _tables(), _tables(seed=7)
    for name in ["assets", "work_orders", "work_order_parts", "incidents", "product_substitutions"]:
        assert a[name].equals(b[name])
    assert not a["work_orders"].equals(c["work_orders"])


def test_incidents_have_meaningful_content(small):
    inc = small["incidents"]
    assert inc.description.nunique() > 0.5 * len(inc)  # V1 : une seule description pour 500 incidents
    assert {"field_failure", "delivery_issue", "quality_defect", "stock_damage"} == set(inc.incident_type)
    assert len(inc) > 0 and inc.severity.isin(["low", "medium", "high", "critical"]).all()


def test_only_planned_work_orders_are_in_the_future(small):
    w = small["work_orders"]
    assert (w[w.status == "planned"].opened_date > AS_OF_DATE).all()
    assert (w[w.status != "planned"].opened_date <= AS_OF_DATE).all()
    assert (w.status == "planned").sum() > 0  # nécessaire aux scénarios S5 et S13


def test_field_failures_link_incident_workorder_and_asset(small):
    inc, w, a = small["incidents"], small["work_orders"].set_index("wo_id"), small["assets"].set_index("asset_id")
    ff = inc[inc.incident_type == "field_failure"]
    assert len(ff) > 0
    assert (w.loc[ff.wo_id].kind == "corrective").all()
    assert (a.loc[ff.asset_id].product_id.to_numpy() == ff.product_id.to_numpy()).all()


def test_scenario_data_exists_for_eol_and_substitution(small):
    p, subs, a = small["products"], small["product_substitutions"], small["assets"]
    eol = p[p.lifecycle_status != "active"].product_id
    assert a.product_id.isin(eol).any()  # S10 : équipements installés en fin de vie
    assert subs[subs.validated].product_id.isin(eol).any()  # S3 : un substitut validé existe pour des produits EOL
    assert (~p.product_id.isin(subs.product_id)).any()  # S11 : certains produits n'ont aucune substitution


def test_riskier_suppliers_have_more_field_failures_per_asset(small):
    a, w, p, s = small["assets"], small["work_orders"], small["products"], small["suppliers"]
    corr = w[w.kind == "corrective"].merge(a[["asset_id", "product_id"]], on="asset_id")
    risk = lambda d: d.product_id.map(p.set_index("product_id").supplier_id).map(s.set_index("supplier_id").risk_rating)  # noqa: E731
    live = a[a.status == "in_service"]
    rate = (risk(corr).value_counts() / risk(live).value_counts()).dropna()
    if {"high", "low"} <= set(rate.index):
        assert rate["high"] > rate["low"]


def _mut_asset_before_site(t):
    t["assets"].loc[0, "install_date"] = pd.Timestamp("2000-01-01").date()


def _mut_wo_other_site(t):
    other = next(s for s in t["sites"].site_id if s != t["work_orders"].loc[0, "site_id"])
    t["work_orders"].loc[0, "site_id"] = other


def _mut_part_other_family(t):
    fam = t["products"].set_index("product_id").family_code
    wo_asset = t["work_orders"].set_index("wo_id").asset_id.map(t["assets"].set_index("asset_id").product_id)
    row = t["work_order_parts"].iloc[0]
    other = next(p for p in t["products"].product_id if fam[p] != fam[wo_asset[row.wo_id]])
    t["work_order_parts"].loc[0, "product_id"] = other


def _mut_incident_future(t):
    t["incidents"].loc[0, "incident_date"] = pd.Timestamp("2030-01-01").date()


def _mut_self_substitution(t):
    t["product_substitutions"].loc[0, "substitute_product_id"] = t["product_substitutions"].loc[0, "product_id"]


def _mut_unvalidated_doc(t):
    t["product_substitutions"]["doc_id"] = None


@pytest.mark.parametrize("mutation, expected", [
    (lambda t: None, None),
    (_mut_asset_before_site, "mise en service"),
    (_mut_wo_other_site, "site différent"),
    (_mut_part_other_family, "autre famille"),
    (_mut_incident_future, "après la date de référence"),
    (_mut_self_substitution, "par lui-même"),
    (_mut_unvalidated_doc, "doc_id"),
])
def test_validator_detects_corruption(mutation, expected):
    t = {k: v.copy() for k, v in _tables().items()}
    mutation(t)
    errors = validate_maintenance(t)
    if expected is None:
        assert errors == []
    else:
        assert any(expected in e for e in errors), errors


def test_load_everything_into_scratch_database(tiny):
    admin_url = os.getenv("POSTGRES_URL", "postgresql://smartdb:smartdb@localhost:5432/telecom")
    base = admin_url.rpartition("/")[0]
    scratch = "novatel_scratch_maint"
    try:
        admin = psycopg.connect(admin_url, autocommit=True, connect_timeout=3)
    except psycopg.OperationalError:
        pytest.skip("PostgreSQL indisponible")
    try:
        admin.execute(f"DROP DATABASE IF EXISTS {scratch}")
        admin.execute(f"CREATE DATABASE {scratch}")
        url = f"{base}/{scratch}"
        sql = Path(__file__).resolve().parents[2] / "data" / "sql"
        with psycopg.connect(url, autocommit=True) as c:
            c.execute((sql / "001_base.sql").read_text(encoding="utf-8"))
            c.execute((sql / "002_novatel.sql").read_text(encoding="utf-8"))
        load_postgres(tiny, url)
        load_postgres(tiny, url)  # idempotent
        with psycopg.connect(url) as c:
            for name in ["assets", "work_orders", "work_order_parts", "incidents", "product_substitutions"]:
                assert c.execute(f"SELECT count(*) FROM {name}").fetchone()[0] == len(tiny[name])
            # Jointure complète panne terrain -> intervention -> équipement -> produit -> fournisseur
            n = c.execute("""SELECT count(*) FROM incidents i JOIN work_orders w USING (wo_id) JOIN assets a ON a.asset_id = w.asset_id
                             JOIN products p ON p.product_id = a.product_id JOIN suppliers s ON s.supplier_id = p.supplier_id
                             WHERE i.incident_type = 'field_failure'""").fetchone()[0]
            assert n == int((tiny["incidents"].incident_type == "field_failure").sum())
    finally:
        admin.execute(f"DROP DATABASE IF EXISTS {scratch} WITH (FORCE)")
        admin.close()
