"""Analytics : jeux de données ERP croisables (déterministes, bornés) — sans PostgreSQL ni MinIO."""
import asyncio

import httpx
import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

from connectors.erp.connector import ApiErpConnector
from data.novatel.cli import generate
from erp_api.app import create_app, load_data
from mcp_servers import analytics_server as an


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    out = tmp_path_factory.mktemp("erp_an")
    generate("tiny", 42, out)
    return create_app(out / "erp", "k"), load_data(out / "erp")


@pytest.fixture()
def call(world, monkeypatch):
    monkeypatch.setattr(an, "ApiErpConnector", lambda: ApiErpConnector("http://erp", "k", transport=httpx.ASGITransport(app=world[0])))

    def run(tool, args):
        async def go():
            async with Client(an.mcp) as c:
                return (await c.call_tool(tool, args)).data
        return asyncio.run(go())
    return run


def test_join_two_erp_datasets_matches_pandas(call, world):
    q = ("SELECT count(*), round(sum(i.amount), 2) FROM i JOIN p USING (po_number) "
         "WHERE p.late_days >= 3 AND i.payment_status = 'paid'")
    r = call("cross_query", {"sources": {"p": "erp_purchase_orders", "i": "erp_invoices"}, "query": q})
    po, inv = world[1]["purchase_orders"], world[1]["invoices"]
    exp = inv.merge(po[po.late_days >= 3][["po_number"]], on="po_number")
    exp = exp[exp.payment_status == "paid"]
    assert len(exp) > 0
    assert r["rows"][0][0] == len(exp) and r["rows"][0][1] == pytest.approx(round(exp.amount.sum(), 2))


def test_column_stats_on_erp(call, world):
    st = call("column_stats", {"source_id": "erp_purchase_orders", "column": "late_days"})
    assert st["sum"] == pytest.approx(world[1]["purchase_orders"].late_days.sum())


def test_too_large_erp_dataset_is_refused_not_truncated(call, monkeypatch):
    monkeypatch.setattr(an, "MAX_ERP_ROWS", 10)
    with pytest.raises(ToolError, match="limite"):
        call("column_stats", {"source_id": "erp_invoices", "column": "amount"})


@pytest.mark.parametrize("sid,msg", [("erp_price_lists", "erp_get_supplier_prices"), ("docs_contracts", "documents")])
def test_unsupported_sources_are_explained(call, sid, msg):
    with pytest.raises(ToolError, match=msg):
        call("column_stats", {"source_id": sid, "column": "x"})
