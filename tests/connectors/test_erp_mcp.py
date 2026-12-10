"""Serveur MCP ERP via un client FastMCP en mémoire, sur l'API ERP simulée réelle (ASGI)."""
import asyncio

import httpx
import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

from connectors.erp.connector import ApiErpConnector
from data.novatel.cli import generate
from erp_api.app import create_app, load_data
from mcp_servers import erp_server as srv
from mcp_servers.common import SOURCE_DOWN_PREFIX


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    out = tmp_path_factory.mktemp("erp_mcp")
    generate("tiny", 42, out)
    return create_app(out / "erp", "k"), load_data(out / "erp")


@pytest.fixture()
def call(world, monkeypatch):
    monkeypatch.setattr(srv, "_erp", ApiErpConnector("http://erp", "k", transport=httpx.ASGITransport(app=world[0])))

    def run(tool, **args):
        async def go():
            async with Client(srv.mcp) as c:
                return (await c.call_tool(tool, args)).data
        return asyncio.run(go())
    return run


def test_tools_are_read_only_and_complete():
    async def names():
        async with Client(srv.mcp) as c:
            return {t.name for t in await c.list_tools()}
    assert asyncio.run(names()) == {"list_purchase_orders", "get_purchase_order", "list_deliveries", "get_delivery_status",
                                    "list_receipts", "list_invoices", "get_invoice", "get_supplier_prices"}


def test_list_orders_total_pagination_provenance(call, world):
    r = call("list_purchase_orders", status="all", limit=20)
    assert r["total"] == len(world[1]["purchase_orders"]) and len(r["items"]) == 20 and r["next_offset"] == 20
    assert r["provenance"]["source_id"] == "erp_purchase_orders" and r["provenance"]["endpoint"].endswith("purchase-orders")
    late = call("list_purchase_orders", status="all", late_days_min=15, limit=100)
    assert late["total"] == int((world[1]["purchase_orders"].late_days.fillna(0) >= 15).sum())


def test_purchase_order_cycle(call, world):
    po = world[1]["invoices"].po_number.iloc[0]
    r = call("get_purchase_order", po_number=po)
    assert r["order"]["po_number"] == po and r["invoices"] and r["receipts"] is not None and len(r["provenance"]) == 4
    d = call("get_delivery_status", po_number=po)
    assert d["order_status"] and "late_days" in d


def test_other_listings(call, world):
    assert call("list_invoices", payment_status="overdue", limit=5)["items"]
    assert call("list_deliveries", status="delivered", limit=5)["provenance"]["source_id"] == "erp_shipments"
    assert call("list_receipts", limit=5)["items"]
    sup = world[1]["price_lists"].supplier_id.iloc[0]
    assert call("get_supplier_prices", supplier_id=sup, limit=5)["extra"]["contract_id"]


@pytest.mark.parametrize("tool,args", [
    ("get_purchase_order", {"po_number": "PO-INEXISTANT"}),
    ("get_supplier_prices", {"supplier_id": "SUP-999"}),
    ("list_purchase_orders", {"limit": 10_000}),
    ("list_purchase_orders", {"status": "tout"}),
    ("list_purchase_orders", {"order_date_from": "demain"}),
    ("list_invoices", {"supplier_id": "x; DROP TABLE"}),
    ("get_delivery_status", {"po_number": "../x"}),
])
def test_invalid_inputs_become_tool_errors(call, tool, args):
    with pytest.raises(ToolError):
        call(tool, **args)


def test_erp_down_is_source_down(monkeypatch):
    def boom(req):
        raise httpx.ConnectError("http://secret:1")
    monkeypatch.setattr(srv, "_erp", ApiErpConnector("http://erp", "k", retries=0, transport=httpx.MockTransport(boom)))

    async def go():
        async with Client(srv.mcp) as c:
            await c.call_tool("list_invoices", {})
    with pytest.raises(ToolError, match=SOURCE_DOWN_PREFIX) as e:
        asyncio.run(go())
    assert "secret" not in str(e.value)
