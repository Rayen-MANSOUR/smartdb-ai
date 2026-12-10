"""Connecteur ERP : contre l'API simulée réelle (ASGI, données « tiny ») et contre des transports simulés pour les pannes."""
import asyncio

import httpx
import pytest

from connectors.erp.connector import MAX_LIMIT, ApiErpConnector, clean_filters
from connectors.exceptions import AccessDenied, InvalidInput, InvalidResponse, NotFound, SourceUnavailable
from data.novatel.cli import generate
from erp_api.app import create_app, load_data

KEY = "k-test"


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    out = tmp_path_factory.mktemp("erp_conn")
    generate("tiny", 42, out)
    return create_app(out / "erp", KEY), load_data(out / "erp")


def conn(world, key=KEY, **kw):
    return ApiErpConnector("http://erp", key, transport=httpx.ASGITransport(app=world[0]), **kw)


def run(coro):
    return asyncio.run(coro)


def test_pagination_and_totals(world):
    c = conn(world)
    p1 = run(c.purchase_orders(limit=10))
    assert p1.total == len(world[1]["purchase_orders"]) and len(p1.items) == 10 and p1.next_offset == 10
    rows, total = run(c.fetch_all("purchase-orders"))
    assert len(rows) == total == p1.total and len({r["po_number"] for r in rows}) == total
    rows, total = run(c.fetch_all("purchase-orders", max_items=30))
    assert len(rows) == 30 and total > 30   # tronqué, et on le sait


def test_filters_and_provenance(world):
    c = conn(world)
    po = world[1]["purchase_orders"]
    page = run(c.purchase_orders(limit=500, supplier_id="SUP-001", late_days_min=5, order_date_from="2025-01-01"))
    exp = po[(po.supplier_id == "SUP-001") & (po.late_days.fillna(0) >= 5) & (po.order_date >= "2025-01-01")]
    assert page.total == len(exp)
    assert page.provenance.source_id == "erp_purchase_orders" and page.provenance.endpoint == "/erp/v1/purchase-orders"
    assert "supplier_id=SUP-001" in page.provenance.query and "late_days_min=5" in page.provenance.query


def test_other_endpoints_and_price_list(world):
    c = conn(world)
    inv = run(c.invoices(payment_status="overdue", limit=5))
    assert all(r["payment_status"] == "overdue" for r in inv.items)
    assert run(c.shipments(status="delivered", limit=5)).provenance.source_id == "erp_shipments"
    assert run(c.goods_receipts(limit=5)).provenance.source_id == "erp_goods_receipts"
    sup = world[1]["price_lists"].supplier_id.iloc[0]
    pl = run(c.price_list(sup, limit=5))
    assert pl.extra["contract_id"] and pl.provenance.entity_ids == [sup] and pl.provenance.source_id == "erp_price_lists"
    with pytest.raises(NotFound):
        run(c.price_list("SUP-999"))


@pytest.mark.parametrize("filters", [{"status": "tout"}, {"supplier_id": "x; DROP"}, {"order_date_from": "2025-13-01"},
                                     {"late_days_min": -1}, {"late_days_min": "5"}, {"inconnu": "x"}, {"po_number": "../x"}])
def test_invalid_filters_never_reach_the_api(world, filters):
    with pytest.raises(InvalidInput):
        run(conn(world).purchase_orders(**filters))


@pytest.mark.parametrize("limit,offset", [(0, 0), (MAX_LIMIT + 1, 0), (10, -1), ("10", 0)])
def test_invalid_pagination(world, limit, offset):
    with pytest.raises(InvalidInput):
        run(conn(world).purchase_orders(limit=limit, offset=offset))


def test_invalid_supplier_in_price_list_path(world):
    with pytest.raises(InvalidInput):
        run(conn(world).price_list("../../admin"))


def test_wrong_api_key(world):
    with pytest.raises(AccessDenied, match="clé"):
        run(conn(world, key="mauvaise").purchase_orders())


def test_clean_filters_drops_empty_values():
    assert clean_filters("invoices", {"supplier_id": "", "payment_status": None, "po_number": "PO-2025-000001"}) == {
        "po_number": "PO-2025-000001"}


def mock(handler, **kw):
    return ApiErpConnector("http://erp", "k", transport=httpx.MockTransport(handler), retries=kw.pop("retries", 2), **kw)


def test_retries_on_server_error_then_succeeds():
    calls = []

    def h(req):
        calls.append(1)
        return httpx.Response(503) if len(calls) < 3 else httpx.Response(200, json={"total": 0, "items": []})
    assert run(mock(h).purchase_orders()).total == 0 and len(calls) == 3


def test_gives_up_after_limited_retries_with_readable_error():
    calls = []

    def h(req):
        calls.append(1)
        raise httpx.ConnectError("refusé http://secret-host:1")
    with pytest.raises(SourceUnavailable, match="injoignable") as e:
        run(mock(h, retries=1).purchase_orders())
    assert len(calls) == 2 and "secret-host" not in str(e.value)


def test_timeout_is_reported_as_unavailable():
    def h(req):
        raise httpx.ReadTimeout("lent")
    with pytest.raises(SourceUnavailable):
        run(mock(h, retries=0).shipments())


def test_client_errors_are_not_retried():
    calls = []

    def h(req):
        calls.append(1)
        return httpx.Response(404, json={"detail": "Aucune liste de prix en vigueur pour SUP-9."})
    with pytest.raises(NotFound, match="liste de prix"):
        run(mock(h).price_list("SUP-9"))
    assert len(calls) == 1


@pytest.mark.parametrize("body", [
    "pas du json", {"total": "3", "items": []}, {"total": 1}, {"total": 1, "items": ["x"]},
    {"total": 1, "items": [{"po_number": "PO-1"}]}, [1, 2],
])
def test_invalid_responses_are_rejected(body):
    def h(req):
        if isinstance(body, str):
            return httpx.Response(200, content=body)
        return httpx.Response(200, json=body)
    with pytest.raises(InvalidResponse):
        run(mock(h).purchase_orders())


def test_health(world):
    assert run(conn(world).health()) is True
    assert run(mock(lambda r: (_ for _ in ()).throw(httpx.ConnectError("x"))).health()) is False


def test_totals_are_computed_by_the_connector_and_flagged_complete(world):
    c = conn(world)
    inv = world[1]["invoices"]
    exp = inv[(inv.supplier_id == "SUP-001") & (inv.payment_status == "overdue")]
    page = run(c.invoices(supplier_id="SUP-001", payment_status="overdue", limit=500))
    assert page.complete and page.totals["amount"] == pytest.approx(round(float(exp.amount.sum()), 2)) and page.total == len(exp)
    partial = run(c.invoices(limit=5))
    assert not partial.complete and partial.next_offset == 5                    # une page partielle ne vaut pas un total
    second = run(c.invoices(limit=500, offset=500))
    assert not second.complete                                                 # offset > 0 : jamais présenté comme total


def test_totals_ignore_non_additive_and_non_numeric_columns():
    from connectors.erp.connector import _totals
    rows = [{"amount": 10.5, "unit_price": 3, "quantity": 2, "status": "x"}, {"amount": "n/a", "quantity": True}, {"amount": 4.25}]
    assert _totals(rows) == {"amount": 14.75, "quantity": 2.0}
