import asyncio

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

from mcp_servers.storage_server import _catalog, mcp


def call(tool, args=None):
    async def run():
        async with Client(mcp) as c:
            return await c.call_tool(tool, args or {})
    return asyncio.run(run())


def test_list_sources_returns_the_whole_catalog():
    assert len(call("list_sources").data) == len(_catalog()) >= 11  # les 11 sources V1 sont conservées


def test_filter_minio():
    expected = [s["source_id"] for s in _catalog() if s["storage"] == "minio"]
    got = [s["source_id"] for s in call("list_sources", {"storage": "minio"}).data]
    assert got == expected and {"consumption_2024", "safety_stock"} <= set(got)


def test_describe_parquet_and_multi_file_sources():
    alarms = call("describe_source", {"source_id": "network_alarms"}).data
    assert alarms["rows"] > 0 and "ts" in alarms["dtypes"]
    cards = call("describe_source", {"source_id": "supplier_scorecards"}).data  # plusieurs fichiers trimestriels concaténés
    assert cards["rows"] > 100 and "quarter" in cards["dtypes"]


def test_query_parquet_returns_iso_timestamps():
    r = call("query_file", {"source_id": "network_alarms", "query": "SELECT ts FROM data ORDER BY ts LIMIT 1"}).data
    assert str(r["rows"][0][0]).startswith("20")  # une date lisible, pas un entier en millisecondes


def test_describe_csv_and_excel():
    assert call("describe_source", {"source_id": "consumption_2024"}).data["rows"] > 0
    assert call("describe_source", {"source_id": "safety_stock"}).data["rows"] > 0


def test_query_aggregate():
    res = call("query_file", {"source_id": "consumption_2024", "query": "SELECT SUM(quantity) AS t FROM data"}).data
    assert res["rows"][0][0] > 0


def test_query_excel():
    res = call("query_file", {"source_id": "demand_forecast_2027", "query": "SELECT count(*) FROM data"}).data
    assert res["rows"][0][0] > 0


@pytest.mark.parametrize("sid,q", [
    ("consumption_2024", "DROP TABLE data"),
    ("consumption_2024", "SELECT * FROM read_csv('data/generated/orders.csv')"),
    ("consumption_2024", "COPY data TO 'x.csv'"),
    ("pg_orders", "SELECT 1"),
    ("inconnu", "SELECT 1"),
])
def test_blocked(sid, q):
    with pytest.raises(ToolError):
        call("query_file", {"source_id": sid, "query": q})
