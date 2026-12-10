"""Database MCP Server : accès PostgreSQL en lecture seule (compte agent_ro)."""
import os

import psycopg
from dotenv import load_dotenv
from psycopg import sql as pgsql

from mcp_servers.common import create_server, serve
from security.sql_guardrails import MAX_ROWS, SQLValidationError, validate_select

load_dotenv()


def _connect(connect_timeout: int = 5):
    return psycopg.connect(os.environ["POSTGRES_READONLY_URL"], options="-c statement_timeout=5000", connect_timeout=connect_timeout)


def _ready() -> None:
    with _connect(connect_timeout=2) as conn:
        conn.execute("SELECT 1")


mcp = create_server("database", ready_check=_ready)


def _rows(cur, limit: int = MAX_ROWS) -> dict:
    cols = [d.name for d in cur.description]
    data = cur.fetchmany(limit + 1)
    truncated = len(data) > limit
    return {
        "columns": cols,
        "rows": [[str(v) if v is not None and not isinstance(v, (int, float, str, bool)) else v for v in r]
                 for r in data[:limit]],
        "truncated": truncated,
    }


@mcp.tool
def list_tables() -> list[str]:
    """Liste les tables du schéma public."""
    with _connect() as conn:
        cur = conn.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema='public' ORDER BY 1")
        return [r[0] for r in cur.fetchall()]


@mcp.tool
def describe_table(table: str) -> list[dict]:
    """Colonnes (nom, type, nullable) d'une table."""
    with _connect() as conn:
        cur = conn.execute(
            "SELECT column_name, data_type, is_nullable FROM information_schema.columns "
            "WHERE table_schema='public' AND table_name=%s ORDER BY ordinal_position", (table,))
        cols = [{"name": n, "type": t, "nullable": nl == "YES"} for n, t, nl in cur.fetchall()]
    if not cols:
        raise ValueError(f"Table inconnue : {table}")
    return cols


@mcp.tool
def sample_rows(table: str, n: int = 5) -> dict:
    """Quelques lignes d'une table (n <= 20)."""
    n = max(1, min(n, 20))
    if table not in list_tables():
        raise ValueError(f"Table inconnue : {table}")
    with _connect() as conn:
        cur = conn.execute(pgsql.SQL("SELECT * FROM {} LIMIT {}").format(
            pgsql.Identifier(table), pgsql.Literal(n)))
        return _rows(cur, n)


@mcp.tool
def execute_sql(query: str) -> dict:
    """Exécute un SELECT (lecture seule, 200 lignes max, timeout 5 s)."""
    try:
        safe = validate_select(query)
    except SQLValidationError as e:
        raise ValueError(f"Requête refusée : {e}") from e
    with _connect() as conn:
        conn.read_only = True
        return _rows(conn.execute(safe))


if __name__ == "__main__":
    serve(mcp, 8001)
