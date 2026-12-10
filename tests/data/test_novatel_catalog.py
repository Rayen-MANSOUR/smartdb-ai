import json
import os
from pathlib import Path

import psycopg
import pytest
from dotenv import load_dotenv

from agents.discovery_agent import _catalog_view, catalog_json
from data.novatel.catalog import SHARED_KEYS, build_catalog, introspect_postgres, load_manifests
from data.novatel.cli import generate
from mcp_servers.storage_server import _catalog, _load

load_dotenv()
ROOT = Path(__file__).resolve().parents[2]
PG_URL = os.getenv("POSTGRES_URL", "postgresql://smartdb:smartdb@localhost:5432/telecom")


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    """Catalogue construit sur une base de travail (schéma seul) et des fichiers tiny : indépendant de la base `telecom`."""
    out = tmp_path_factory.mktemp("cat")
    generate("tiny", 42, out)
    base, scratch = PG_URL.rpartition("/")[0], "novatel_scratch_catalog"
    try:
        admin = psycopg.connect(PG_URL, autocommit=True, connect_timeout=3)
    except psycopg.OperationalError:
        pytest.skip("PostgreSQL indisponible")
    try:
        admin.execute(f"DROP DATABASE IF EXISTS {scratch}")
        admin.execute(f"CREATE DATABASE {scratch}")
        with psycopg.connect(f"{base}/{scratch}", autocommit=True) as c:
            for f in ("001_base.sql", "002_novatel.sql"):
                c.execute((ROOT / "data" / "sql" / f).read_text(encoding="utf-8"))
        pg = introspect_postgres(f"{base}/{scratch}")
        yield build_catalog(pg, *load_manifests(out)), pg
    finally:
        admin.execute(f"DROP DATABASE IF EXISTS {scratch} WITH (FORCE)")
        admin.close()


def v1_catalog() -> list[dict]:
    """Catalogue V1 figé (copie du commit a4452e1) : sert de contrat de compatibilité, sans dépendre de l'historique git."""
    return json.loads((ROOT / "tests" / "data" / "fixtures" / "catalog_v1.json").read_text(encoding="utf-8"))


def test_every_v1_source_is_kept_with_the_same_identity(built):
    cat = {s["source_id"]: s for s in built[0]}
    for old in v1_catalog():
        new = cat[old["source_id"]]
        assert (new["type"], new["storage"], new["location"]) == (old["type"], old["storage"], old["location"])
        assert set(old["columns"]) <= set(new["columns"])  # additif : on n'a retiré aucune colonne


def test_all_relations_point_to_existing_sources_and_columns(built):
    cat = {s["source_id"]: s for s in built[0]}
    for s in cat.values():
        for r in s["relations"]:
            assert r["column"] in s["columns"] or s["type"] == "document_collection", (s["source_id"], r)
            target, col = r["references"].split(".")
            assert col in cat[target]["columns"], (s["source_id"], r)


def test_join_keys_are_real_join_columns(built):
    cat = {s["source_id"]: s for s in built[0]}
    for s in cat.values():
        assert set(s["join_keys"]) <= set(s["columns"]) | set(SHARED_KEYS)
    # V1 listait toute colonne finissant par _id ; order_id et incident_id ne servent à aucune jointure
    assert "order_id" not in cat["pg_orders"]["join_keys"] and "incident_id" not in cat["pg_incidents"]["join_keys"]
    assert {"po_number", "product_id", "supplier_id", "contract_id"} <= set(cat["pg_orders"]["join_keys"])
    assert "po_number" in cat["erp_invoices"]["join_keys"]


def test_foreign_keys_come_from_the_database(built):
    cat, pg = built
    by = {s["source_id"]: s for s in cat}
    fk = {(t, c, f"pg_{rt}.{rc}") for t, i in pg.items() for c, rt, rc in i["fks"]}
    seen = {(s["source_id"].removeprefix("pg_"), r["column"], r["references"])
            for s in cat if s["storage"] == "postgres" for r in s["relations"]}
    assert fk == seen and len(fk) > 15
    assert by["pg_work_order_parts"]["primary_key"] == ["wo_id", "product_id"]


def test_every_source_is_exposed_with_its_mcp_server_and_capabilities(built):
    servers = {"postgres": "database", "minio": "storage", "sharepoint": "sharepoint", "erp": "erp"}
    for s in built[0]:
        assert s["queryable"] is True and s["mcp_server"] == servers[s["storage"]] and s["capabilities"], s["source_id"]
    assert {s["type"] for s in built[0]} == {"postgres_table", "csv", "excel", "parquet", "document_collection", "api"}


def test_documents_and_api_expose_their_entities(built):
    by = {s["source_id"]: s for s in built[0]}
    assert {"supplier_id", "contract_id", "product_id"} <= set(by["docs_contracts"]["entities"])
    assert "sla_delivery_days" in by["docs_contracts"]["key_facts"]
    assert by["docs_contracts"]["document_count"] == 12 and by["erp_purchase_orders"]["location"].endswith("/purchase-orders")
    assert by["pg_contracts"]["sensitivity"] == "confidential" and by["pg_products"]["sensitivity"] == "internal"


def test_discovery_agent_sees_documents_and_erp_through_the_registry():
    seen = {s["source_id"] for s in _catalog_view()}
    assert seen == {s["source_id"] for s in _catalog()}
    assert {"docs_contracts", "erp_purchase_orders", "pg_suppliers", "consumption_2025"} <= seen


def test_discovery_prompt_stays_small_enough_for_the_token_budget():
    """Groq gratuit : 8000 tokens/minute. Le catalogue envoyé au LLM doit rester bien en dessous."""
    assert len(catalog_json()) / 3.2 < 3500


# --- le catalogue versionné (data/catalog.json) doit correspondre à la réalité : base, fichiers, colonnes ---
def test_committed_catalog_matches_live_postgres():
    try:
        live = introspect_postgres(PG_URL)
    except psycopg.OperationalError:
        pytest.skip("PostgreSQL indisponible")
    for s in _catalog():
        if s["storage"] == "postgres":
            assert s["columns"] == list(live[s["name"]]["columns"]), s["source_id"]


def test_committed_catalog_matches_files_in_minio():
    try:
        sources = [s for s in _catalog() if s["storage"] == "minio"]
        frames = {s["source_id"]: _load(s) for s in sources}
    except Exception as e:  # MinIO arrêté ou données non chargées
        pytest.skip(f"MinIO indisponible : {e}")
    for s in sources:
        assert list(frames[s["source_id"]].columns) == s["columns"], s["source_id"]
