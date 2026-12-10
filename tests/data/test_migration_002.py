"""La migration 002 doit être additive et idempotente. Nécessite PostgreSQL (docker compose up -d)."""
import os
from pathlib import Path

import psycopg
import pytest
from dotenv import load_dotenv

load_dotenv()
SQL = Path(__file__).resolve().parents[2] / "data" / "sql"
URL = os.getenv("POSTGRES_URL", "postgresql://smartdb:smartdb@localhost:5432/telecom")


@pytest.fixture(scope="module")
def conn():
    try:
        c = psycopg.connect(URL, connect_timeout=3)
    except psycopg.OperationalError:
        pytest.skip("PostgreSQL indisponible")
    yield c
    c.close()


def test_base_schema_is_identical_to_v1_init():
    assert (SQL / "001_base.sql").read_text(encoding="utf-8") == (SQL.parent / "database_init.sql").read_text(encoding="utf-8")


def test_migration_is_idempotent_and_keeps_v1_columns(conn):
    script = (SQL / "002_novatel.sql").read_text(encoding="utf-8")
    conn.execute(script)
    conn.execute(script)  # deuxième passage : ne doit pas échouer
    conn.commit()
    cols = {r[0] for r in conn.execute("SELECT column_name FROM information_schema.columns WHERE table_name='orders'")}
    assert {"order_id", "product_id", "supplier_id", "status", "actual_delivery"} <= cols  # V1 conservé
    assert {"po_number", "contract_id", "warehouse_id", "currency"} <= cols  # ajouts
    tables = {r[0] for r in conn.execute("SELECT table_name FROM information_schema.tables WHERE table_schema='public'")}
    assert {"contracts", "contract_items", "product_substitutions", "sites", "assets", "work_orders", "work_order_parts",
            "failure_codes", "product_families"} <= tables


def test_readonly_role_can_read_new_tables_but_not_write(conn):
    ro = psycopg.connect(os.getenv("POSTGRES_READONLY_URL", "postgresql://agent_ro:agent_ro_pw@localhost:5432/telecom"))
    try:
        ro.execute("SELECT count(*) FROM contracts")
        with pytest.raises(psycopg.Error):
            ro.execute("INSERT INTO sites (site_id, city, region, kind) VALUES ('X','x','x','nro')")
    finally:
        ro.close()
