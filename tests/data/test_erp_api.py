import json

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from data.novatel.cli import build_all, generate
from data.novatel.config import AS_OF_DATE
from erp_api.app import MAX_LIMIT, create_app, load_data

KEY = "test-key"
H = {"X-API-Key": KEY}


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    out = tmp_path_factory.mktemp("erp")
    generate("tiny", 42, out)
    tables, _ = build_all("tiny", 42)
    anomalies = json.loads((out / "ground_truth" / "anomalies.json").read_text(encoding="utf-8"))
    return TestClient(create_app(out / "erp", KEY)), tables, anomalies, load_data(out / "erp")


def fetch_all(client, path: str) -> list[dict]:
    """Parcourt toutes les pages, comme un client réel."""
    sep = "&" if "?" in path else "?"
    items, offset = [], 0
    while True:
        page = client.get(f"{path}{sep}limit=500&offset={offset}", headers=H).json()
        items += page["items"]
        offset += 500
        if offset >= page["total"]:
            return items


def test_authentication(env):
    c, *_ = env
    assert c.get("/erp/v1/purchase-orders").status_code == 401
    assert c.get("/erp/v1/purchase-orders", headers={"X-API-Key": "mauvaise"}).status_code == 401
    assert c.get("/erp/v1/purchase-orders", headers=H).status_code == 200
    assert c.get("/health").json()["status"] == "ok"  # contrôle de santé sans clé


def test_api_is_read_only(env):
    c, *_ = env
    assert c.post("/erp/v1/purchase-orders", headers=H, json={}).status_code == 405
    assert c.delete("/erp/v1/invoices", headers=H).status_code == 405


def test_open_orders_match_postgres_statuses(env):
    c, t, *_ = env
    r = {"items": fetch_all(c, "/erp/v1/purchase-orders")}
    r["total"] = len(r["items"])
    pg_open = t["orders"][t["orders"].status.isin(["pending", "shipped"])]
    assert r["total"] == len(pg_open)
    assert {i["po_number"] for i in r["items"]} == set(pg_open.po_number)
    assert all(i["status"] in ("pending", "shipped") for i in r["items"])


def test_pagination_and_limits(env):
    c, *_ = env
    full = c.get("/erp/v1/purchase-orders?status=all&limit=500", headers=H).json()
    p1 = c.get("/erp/v1/purchase-orders?status=all&limit=10&offset=0", headers=H).json()
    p2 = c.get("/erp/v1/purchase-orders?status=all&limit=10&offset=10", headers=H).json()
    assert p1["total"] == full["total"] == 1000 and len(p1["items"]) == 10
    assert p1["items"] + p2["items"] == full["items"][:20]
    assert c.get(f"/erp/v1/purchase-orders?limit={MAX_LIMIT + 1}", headers=H).status_code == 422
    assert c.get("/erp/v1/purchase-orders?status=nimporte", headers=H).status_code == 422


def test_filters(env):
    c, t, *_ = env
    sid = t["suppliers"].supplier_id.iloc[0]
    r = c.get(f"/erp/v1/purchase-orders?status=all&supplier_id={sid}&limit=500", headers=H).json()
    assert r["total"] == int((t["orders"].supplier_id == sid).sum())
    assert c.get("/erp/v1/purchase-orders?status=all&supplier_id=SUP-999", headers=H).json()["total"] == 0


def test_overdue_open_orders_have_a_revised_eta_unlike_postgres(env):
    """S5 : PostgreSQL garde l'échéance initiale, l'ERP porte l'ETA révisée (dans le futur)."""
    c, t, *_ = env
    o = t["orders"].set_index("po_number")
    items = c.get("/erp/v1/purchase-orders?limit=500", headers=H).json()["items"]
    overdue = [i for i in items if o.loc[i["po_number"]].expected_delivery < AS_OF_DATE]
    assert overdue, "le jeu doit contenir des commandes ouvertes en retard"
    for i in overdue:
        assert i["eta"] >= AS_OF_DATE.isoformat() and i["eta"] != i["expected_delivery"]


def test_delayed_status_is_expressed_as_late_days(env):
    c, t, *_ = env
    o = t["orders"].set_index("po_number")
    items = c.get("/erp/v1/purchase-orders?status=closed&limit=500", headers=H).json()["items"]
    for i in items[:200]:
        pg = o.loc[i["po_number"]]
        assert (i["late_days"] > 5) == (pg.status == "delayed")


def test_shipments_and_receipts(env):
    c, t, *_ = env
    po = c.get("/erp/v1/purchase-orders?status=closed&limit=1", headers=H).json()["items"][0]["po_number"]
    sh = c.get(f"/erp/v1/shipments?po_number={po}", headers=H).json()["items"]
    gr = c.get(f"/erp/v1/goods-receipts?po_number={po}", headers=H).json()["items"]
    assert len(sh) == 1 and sh[0]["status"] == "delivered" and len(gr) == 1
    transit = c.get("/erp/v1/shipments?status=in_transit&limit=500", headers=H).json()
    assert transit["total"] == int((t["orders"].status == "shipped").sum())


def test_invoice_discrepancies_are_exactly_the_logged_anomalies(env):
    """S12 : recalculé indépendamment à partir de l'API, l'ensemble des factures ≠ réception est celui du journal."""
    c, t, anomalies, _ = env
    inv = pd.DataFrame(fetch_all(c, "/erp/v1/invoices"))
    gr = pd.DataFrame(fetch_all(c, "/erp/v1/goods-receipts")).set_index("po_number")
    o = t["orders"].set_index("po_number")
    qty = set(inv[inv.quantity_billed.to_numpy() != gr.quantity_received.reindex(inv.po_number).to_numpy()].po_number)
    price = set(inv[inv.unit_price_billed.to_numpy() != o.unit_price.reindex(inv.po_number).to_numpy()].po_number)
    assert qty == {a["po_number"] for a in anomalies if a["type"] == "invoice_qty_mismatch"}
    assert price == {a["po_number"] for a in anomalies if a["type"] == "invoice_price_mismatch"}
    assert len(inv) > 0 and (inv.invoice_date <= AS_OF_DATE.isoformat()).all()


def test_invoice_payment_status_filter(env):
    c, *_ = env
    seen = set()
    for st in ("paid", "open", "overdue"):
        items = fetch_all(c, f"/erp/v1/invoices?payment_status={st}")
        assert all(i["payment_status"] == st for i in items)
        seen |= {i["invoice_id"] for i in items}
    assert len(seen) == len(fetch_all(c, "/erp/v1/invoices"))  # les trois statuts partitionnent les factures


def test_price_lists_follow_active_contracts(env):
    c, t, anomalies, _ = env
    ct = t["contracts"]
    active = ct[ct.status == "active"].supplier_id.iloc[0]
    r = c.get(f"/erp/v1/price-lists/{active}?limit=500", headers=H).json()
    ci = t["contract_items"].set_index(["contract_id", "product_id"]).negotiated_price
    logged = {(a["supplier_id"], a["product_id"]) for a in anomalies if a["type"] == "price_list_mismatch"}
    for i in r["items"]:
        same = ci[(r["contract_id"], i["product_id"])] == i["price"]
        assert same != ((active, i["product_id"]) in logged)
    assert c.get("/erp/v1/price-lists/SUP-999", headers=H).status_code == 404


def test_missing_data_gives_a_clear_error(tmp_path):
    with pytest.raises(FileNotFoundError, match="Données ERP absentes"):
        create_app(tmp_path, KEY)


def test_additive_period_and_lateness_filters(env):
    c, _, _, data = env
    po = data["purchase_orders"]
    allp = fetch_all(c, "/erp/v1/purchase-orders?status=all")
    assert len(allp) == len(po)  # sans nouveau filtre : comportement inchangé
    got = fetch_all(c, "/erp/v1/purchase-orders?status=all&order_date_from=2025-01-01&order_date_to=2025-06-30")
    assert {r["po_number"] for r in got} == set(po[(po.order_date >= "2025-01-01") & (po.order_date <= "2025-06-30")].po_number)
    late = fetch_all(c, "/erp/v1/purchase-orders?status=all&late_days_min=10")
    assert late and all(r["late_days"] >= 10 for r in late)
    assert len(late) == int((po.late_days.fillna(0) >= 10).sum())
    exp = fetch_all(c, "/erp/v1/purchase-orders?status=all&expected_from=2025-03-01&expected_to=2025-03-31")
    assert all("2025-03-01" <= r["expected_delivery"] <= "2025-03-31" for r in exp)


@pytest.mark.parametrize("q", ["order_date_from=hier", "order_date_to=2025-13", "late_days_min=-1", "late_days_min=abc",
                               "expected_from=2025-1-1"])
def test_invalid_new_filters_are_rejected(env, q):
    c, *_ = env
    assert c.get(f"/erp/v1/purchase-orders?{q}", headers=H).status_code == 422
