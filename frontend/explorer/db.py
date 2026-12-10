"""Accès PostgreSQL en lecture seule pour l'explorateur (rôle `agent_ro`, variable POSTGRES_READONLY_URL)."""
import os

import pandas as pd
import psycopg
from psycopg import sql

from frontend.explorer.settings import SQL_MAX_ROWS, SQL_TIMEOUT_MS, ExplorerError
from security.sql_guardrails import SQLValidationError, validate_select


def _connect() -> psycopg.Connection:
    url = os.getenv("POSTGRES_READONLY_URL")
    if not url:
        raise ExplorerError("POSTGRES_READONLY_URL n'est pas défini (voir .env.example).")
    try:
        con = psycopg.connect(url, connect_timeout=5)
    except psycopg.OperationalError as e:
        raise ExplorerError(f"PostgreSQL injoignable : {str(e).splitlines()[0]}") from e
    con.read_only = True
    con.execute(sql.SQL("SET statement_timeout = {}").format(SQL_TIMEOUT_MS))
    return con


def _frame(cur) -> pd.DataFrame:
    cols = [d.name for d in cur.description]
    return pd.DataFrame(cur.fetchall(), columns=cols)


def _run(query, params=None) -> pd.DataFrame:
    try:
        with _connect() as con, con.cursor() as cur:
            cur.execute(query, params)
            return _frame(cur)
    except psycopg.Error as e:
        raise ExplorerError(f"Erreur PostgreSQL : {str(e).splitlines()[0]}") from e


def list_tables() -> list[str]:
    df = _run("SELECT table_name FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE' ORDER BY 1")
    return df.table_name.tolist()


def _check_table(table: str) -> None:
    if table not in list_tables():  # liste blanche : jamais d'identifiant venant de l'utilisateur sans contrôle
        raise ExplorerError(f"Table inconnue : {table}")


def table_counts() -> dict[str, int]:
    """Nombre exact de lignes par table (une seule requête UNION ; les tables sont celles du catalogue PostgreSQL)."""
    tables = list_tables()
    if not tables:
        return {}
    parts = [sql.SQL("SELECT {} AS t, count(*) AS n FROM {}").format(sql.Literal(t), sql.Identifier(t)) for t in tables]
    df = _run(sql.SQL(" UNION ALL ").join(parts))
    return dict(zip(df.t, df.n.astype(int), strict=True))


def describe(table: str) -> pd.DataFrame:
    _check_table(table)
    # pg_catalog (lisible par tous) : information_schema.table_constraints masque les clés aux rôles qui n'ont que SELECT.
    return _run(
        """SELECT a.attname AS colonne, format_type(a.atttypid, a.atttypmod) AS type,
                  CASE WHEN a.attnotnull THEN 'NO' ELSE 'YES' END AS nullable,
                  CASE WHEN EXISTS (SELECT 1 FROM pg_index i WHERE i.indrelid = a.attrelid AND i.indisprimary
                                    AND a.attnum = ANY(i.indkey)) THEN 'PK' ELSE '' END AS cle,
                  COALESCE((SELECT string_agg(cl.relname || '.' || fa.attname, ', ')
                            FROM pg_constraint c
                            JOIN pg_class cl ON cl.oid = c.confrelid
                            JOIN pg_attribute fa ON fa.attrelid = c.confrelid AND fa.attnum = c.confkey[array_position(c.conkey, a.attnum)]
                            WHERE c.contype = 'f' AND c.conrelid = a.attrelid AND a.attnum = ANY(c.conkey)), '') AS reference
           FROM pg_attribute a
           WHERE a.attrelid = to_regclass(%(t)s) AND a.attnum > 0 AND NOT a.attisdropped
           ORDER BY a.attnum""",
        {"t": table},
    )


def browse(table: str, search: str = "", filters: dict[str, str] | None = None, limit: int = 50,
           offset: int = 0) -> tuple[pd.DataFrame, int]:
    """Page d'une table : recherche plein texte (ILIKE sur la ligne) + filtres « colonne contient valeur ». Retourne (page, total)."""
    _check_table(table)
    cols = describe(table).colonne.tolist()
    where, params = [], []
    if search.strip():
        where.append(sql.SQL("{}::text ILIKE %s").format(sql.Identifier(table)))
        params.append(f"%{search.strip()}%")
    for col, val in (filters or {}).items():
        if val.strip():
            if col not in cols:
                raise ExplorerError(f"Colonne inconnue : {col}")
            where.append(sql.SQL("{}::text ILIKE %s").format(sql.Identifier(col)))
            params.append(f"%{val.strip()}%")
    clause = sql.SQL(" WHERE ") + sql.SQL(" AND ").join(where) if where else sql.SQL("")
    total = int(_run(sql.SQL("SELECT count(*) AS n FROM {}").format(sql.Identifier(table)) + clause, params).n.iloc[0])
    page = _run(sql.SQL("SELECT * FROM {}").format(sql.Identifier(table)) + clause
                + sql.SQL(" ORDER BY 1 LIMIT {} OFFSET {}").format(sql.Literal(int(limit)), sql.Literal(int(offset))), params)
    return page, total


def run_select(query: str, max_rows: int = SQL_MAX_ROWS) -> tuple[pd.DataFrame, bool]:
    """Exécute un SELECT validé (SQLGlot) dans une transaction en lecture seule. Retourne (résultat, tronqué)."""
    try:
        safe = validate_select(query)
    except SQLValidationError as e:
        raise ExplorerError(f"Requête refusée : {e}") from e
    df = _run(sql.SQL("SELECT * FROM ({}) AS q LIMIT {}").format(sql.SQL(safe), sql.Literal(max_rows + 1)))
    return df.head(max_rows), len(df) > max_rows


def lit(value: str) -> str:
    """Littéral SQL texte échappé, pour composer un SELECT passé à run_select."""
    return "'" + str(value).replace("'", "''") + "'"


def to_csv(df: pd.DataFrame) -> bytes:
    return df.to_csv(index=False).encode("utf-8")
