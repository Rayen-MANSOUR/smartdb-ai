"""Explorateur contre les vrais services (PostgreSQL agent_ro, MinIO) et une API ERP FastAPI générée en tiny (sans réseau)."""
import json

import pytest
from fastapi.testclient import TestClient

from data.novatel.cli import build_all, generate
from erp_api.app import create_app
from frontend.explorer import db, entity, erp, quality, sharepoint, storage
from frontend.explorer.settings import ExplorerError


def test_postgres_browse_search_and_describe():
    tables = db.list_tables()
    assert {"orders", "products", "suppliers"} <= set(tables)
    schema = db.describe("orders")
    assert "po_number" in schema.colonne.tolist()
    assert schema.set_index("colonne").loc["order_id", "cle"] == "PK"
    assert schema.set_index("colonne").loc["supplier_id", "reference"] == "suppliers.supplier_id"
    page, total = db.browse("orders", limit=5)
    assert len(page) == 5 and total == db.table_counts()["orders"]
    po = page.po_number.iloc[0]
    found, n = db.browse("orders", search=po)
    assert n == 1 and found.po_number.iloc[0] == po
    filtered, n2 = db.browse("orders", filters={"status": "delivered"})
    assert 0 < n2 <= total and set(filtered.status) == {"delivered"}
    second, _ = db.browse("orders", limit=5, offset=5)
    assert second.order_id.iloc[0] != page.order_id.iloc[0]


def test_postgres_rejects_unknown_table_and_column():
    with pytest.raises(ExplorerError, match="Table inconnue"):
        db.browse("orders; DROP TABLE orders")
    with pytest.raises(ExplorerError, match="Colonne inconnue"):
        db.browse("orders", filters={"nope": "x"})


def test_postgres_select_is_read_only_and_truncated():
    df, truncated = db.run_select("SELECT order_id FROM orders ORDER BY 1", max_rows=3)
    assert len(df) == 3 and truncated
    df, truncated = db.run_select("SELECT 1 AS a")
    assert df.a.iloc[0] == 1 and not truncated
    with pytest.raises(ExplorerError):
        db.run_select("SELECT * FROM orders WHERE order_id = (SELECT 1; DROP TABLE x)")


def test_minio_buckets_and_manifest():
    objs = storage.list_objects("datalake")
    assert any(o["key"].endswith(".csv") for o in objs)
    docs = sharepoint.load_manifest()
    assert docs and {"doc_id", "path", "type", "entities"} <= set(docs[0])
    stored = {o["key"] for o in storage.list_objects("sharepoint")}
    assert all(d["path"] in stored for d in docs)
    csv = next(o for o in objs if o["key"].endswith(".csv"))
    assert not storage.read_table(storage.get_bytes("datalake", csv["key"]), csv["key"]).empty
    with pytest.raises(ExplorerError, match="trop volumineux"):
        storage.get_bytes("datalake", csv["key"], max_bytes=1)


def test_entity_views_cover_postgres_and_documents():
    sup = entity.list_ids("Fournisseur").supplier_id.iloc[0]
    views = entity.postgres_view("Fournisseur", sup)
    assert len(views["Fiche fournisseur"]) == 1
    prod = entity.list_ids("Produit").product_id.iloc[0]
    assert len(entity.postgres_view("Produit", prod)["Fiche produit"]) == 1
    assert all(sup in sharepoint.entity_ids(d) or sup in json.dumps(d["entities"]) for d in entity.documents(sup))


@pytest.fixture(scope="module")
def erp_client(tmp_path_factory):
    out = tmp_path_factory.mktemp("explorer_erp")
    generate("tiny", 42, out)
    tables, _ = build_all("tiny", 42)
    anomalies = json.loads((out / "ground_truth" / "anomalies.json").read_text(encoding="utf-8"))
    return TestClient(create_app(out / "erp", "k")), tables, anomalies


@pytest.fixture()
def erp_online(erp_client, monkeypatch):
    client, tables, _ = erp_client
    monkeypatch.setenv("ERP_API_URL", "http://erp.test")
    monkeypatch.setenv("ERP_API_KEY", "k")
    monkeypatch.setattr(erp.httpx, "get", lambda url, **kw: client.get(url.replace("http://erp.test", ""), **kw))
    return tables


def test_erp_client(erp_online):
    assert erp.health()["tables"]["purchase_orders"] == len(erp_online["orders"])
    first = erp.page("purchase-orders", {}, limit=2)
    assert first["total"] == len(erp_online["orders"]) and len(first["items"]) == 2  # status « all » par défaut
    po = first["items"][0]["po_number"]
    assert erp.page("purchase-orders", {"po_number": po})["total"] == 1
    assert erp.page("invoices", {"po_number": "inexistant"})["total"] == 0
    sup = first["items"][0]["supplier_id"]
    assert erp.price_list(sup)["supplier_id"] == sup
    with pytest.raises(ExplorerError):
        erp.price_list("SUP-INCONNU")


def test_erp_errors_are_readable(erp_online, monkeypatch):
    monkeypatch.setenv("ERP_API_KEY", "mauvaise")
    with pytest.raises(ExplorerError, match="clé d'API"):
        erp.page("invoices", {})
    monkeypatch.setattr(erp.httpx, "get", lambda *a, **k: (_ for _ in ()).throw(erp.httpx.ConnectError("boom")))
    with pytest.raises(ExplorerError, match="injoignable"):
        erp.health()


def test_injected_anomalies_check_against_erp(erp_online, erp_client, monkeypatch):
    """Les anomalies de réception/facturation de la vérité terrain sont retrouvées dans l'ERP ; une anomalie falsifiée est détectée."""
    _, tables, anomalies = erp_client
    orders = tables["orders"].set_index("po_number")
    monkeypatch.setattr(db, "run_select", lambda q, *a, **k: (_fake_select(q, orders), False))
    res = quality.check_injected(anomalies, sample=5)
    assert res and all(r["résultat"].startswith("✅") for r in res), res
    forged = [{"type": "receipt_short", "po_number": next(a["po_number"] for a in anomalies if a["type"] == "receipt_short"),
               "ordered": 999, "received": 1}]
    assert quality.check_injected(forged)[0]["résultat"].startswith("❌")


def _fake_select(query: str, orders):
    import pandas as pd
    po = query.split("po_number = ")[1].strip("'")
    row = orders.loc[po]
    return pd.DataFrame({"unit_price": [row.unit_price], "expected_delivery": [row.expected_delivery]})
