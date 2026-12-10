import duckdb
import pandas as pd
import pytest

from data.novatel.cli import build_all, generate
from data.novatel.config import AS_OF_DATE
from data.novatel.validate import validate_files


@pytest.fixture(scope="module")
def built():
    tables, art = build_all("tiny", 42, with_files=True)
    return tables, art, art["files"]


def test_v1_file_schemas_are_preserved(built):
    _, _, f = built
    for y in (2024, 2025, 2026):
        assert list(f[f"supply_chain/consumption_{y}.csv"].columns) == ["product_id", "month", "quantity"]
    assert list(f["supply_chain/demand_forecast_2027.xlsx"].columns) == ["product_id", "month", "forecast_quantity"]
    assert list(f["supply_chain/safety_stock.xlsx"].columns) == ["product_id", "safety_stock"]


def test_new_files_exist_with_expected_columns(built):
    _, _, f = built
    assert list(f["maintenance/network_alarms.parquet"].columns) == ["alarm_id", "asset_id", "site_id", "ts", "severity", "code"]
    assert list(f["procurement/price_history.parquet"].columns) == ["product_id", "supplier_id", "month", "price"]
    assert {"product_id", "month", "quantity", "source"} == set(f["supply_chain/consumption_history.parquet"].columns)
    assert sum("supplier_scorecard" in k for k in f) == 11  # 2024Q1 .. 2026Q3 (trimestres terminés)


def test_consumption_files_cover_the_right_months(built):
    _, _, f = built
    assert f["supply_chain/consumption_2024.csv"].month.nunique() == 12
    assert f["supply_chain/consumption_2026.csv"].month.nunique() == 11  # décembre 2026 n'est pas terminé
    assert f["supply_chain/demand_forecast_2027.xlsx"].month.nunique() == 12
    h = f["supply_chain/consumption_history.parquet"]
    assert h.month.min() == "2022-01" and h.month.max() == "2026-11"


def test_scorecard_matches_orders_recomputed_independently(built):
    tables, _, f = built
    sc = f["procurement/supplier_scorecard_2025Q3.xlsx"].set_index("supplier_id")
    o = tables["orders"]
    d = pd.to_datetime(o.actual_delivery)
    q = o[o.status.isin(["delivered", "delayed"]) & (d >= "2025-07-01") & (d <= "2025-09-30")]
    for sid, grp in q.groupby("supplier_id"):
        assert sc.loc[sid, "deliveries"] == len(grp)
        assert sc.loc[sid, "on_time_rate"] == pytest.approx((grp.status == "delivered").mean(), abs=0.001)


def test_alarms_precede_corrective_failures(built):
    tables, _, f = built
    al, w = f["maintenance/network_alarms.parquet"], tables["work_orders"]
    corr = w[(w.kind == "corrective") & (w.status != "planned")].iloc[0]
    o = pd.Timestamp(corr.opened_date)
    mine = al[al.asset_id == corr.asset_id]
    assert ((mine.ts >= o - pd.Timedelta(hours=72)) & (mine.ts <= o)).any()
    assert (al.ts <= pd.Timestamp(AS_OF_DATE)).all()


def test_maintenance_consumption_is_separate_from_supply(built):
    _, art, f = built
    h = f["supply_chain/consumption_history.parquet"]
    assert set(h.source) == {"supply", "maintenance"}
    assert h[(h.source == "supply") & (h.month >= "2024-01")].quantity.sum() == art["consumption"].quantity.sum()


def test_content_is_deterministic_and_written_files_are_readable(tmp_path):
    m1 = generate("tiny", 42, tmp_path / "a")
    m2 = generate("tiny", 42, tmp_path / "b")
    assert {k: v["content_sha256"] for k, v in m1["files"].items()} == {k: v["content_sha256"] for k, v in m2["files"].items()}
    base = tmp_path / "a" / "files"
    n = duckdb.sql(f"SELECT count(*) FROM read_parquet('{(base / 'maintenance/network_alarms.parquet').as_posix()}')").fetchall()[0][0]
    assert n == m1["files"]["maintenance/network_alarms.parquet"]["rows"]
    assert pd.read_excel(base / "supply_chain/safety_stock.xlsx").columns.tolist() == ["product_id", "safety_stock"]
    assert pd.read_excel(base / "supply_chain/demand_forecast_2027.xlsx", sheet_name="forecast").shape[1] == 3


def _bad_price(t, a, f):
    f["procurement/price_history.parquet"].loc[0, "price"] = 0.01


def _bad_safety(t, a, f):
    f["supply_chain/safety_stock.xlsx"].loc[0, "safety_stock"] += 5


def _bad_maintenance(t, a, f):
    h = f["supply_chain/consumption_history.parquet"]
    h.loc[h.source == "maintenance", "quantity"] += 1


def _bad_alarm_site(t, a, f):
    al = f["maintenance/network_alarms.parquet"]
    al.loc[0, "site_id"] = next(s for s in t["sites"].site_id if s != al.loc[0, "site_id"])


def _no_alarms_before_failure(t, a, f):
    al = f["maintenance/network_alarms.parquet"]
    corr = t["work_orders"].query("kind == 'corrective' and status != 'planned'").asset_id
    f["maintenance/network_alarms.parquet"] = al[~al.asset_id.isin(corr)].reset_index(drop=True)


@pytest.mark.parametrize("mutation, expected", [
    (lambda t, a, f: None, None),
    (_bad_price, "price_history"),
    (_bad_safety, "safety_stock"),
    (_bad_maintenance, "maintenance"),
    (_bad_alarm_site, "site différent"),
    (_no_alarms_before_failure, "sans alarme"),
])
def test_validator_detects_corruption(built, mutation, expected):
    tables, art, files = built
    files = {k: v.copy() for k, v in files.items()}
    mutation(tables, art, files)
    errors = validate_files(tables, art, files)
    if expected is None:
        assert errors == []
    else:
        assert any(expected in e for e in errors), errors
