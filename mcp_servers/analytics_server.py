"""Analytics MCP Server : calculs déterministes (pandas/DuckDB) sur n'importe quelle source du catalogue."""
import asyncio
import json
import os
import re
from decimal import Decimal

import duckdb
import pandas as pd
import psycopg
from dotenv import load_dotenv
from psycopg import sql as pgsql

from connectors.erp.connector import ApiErpConnector
from mcp_servers.common import create_server, serve
from mcp_servers.storage_server import _catalog, _load, _s3
from security.sql_guardrails import MAX_ROWS, SQLValidationError, validate_select

load_dotenv()


def _ready() -> None:
    _s3().list_buckets()
    with psycopg.connect(os.environ["POSTGRES_READONLY_URL"], connect_timeout=3) as conn:
        conn.execute("SELECT 1")


mcp = create_server("analytics", ready_check=_ready)

MAX_PG_ROWS = 200_000
MAX_ERP_ROWS = 50_000
MAX_SOURCES = 5
_ALIAS = re.compile(r"^[a-z_][a-z0-9_]{0,30}$")


def _erp_dataset(src: dict) -> pd.DataFrame:
    """Jeu de données ERP complet (toutes les pages) pour le croiser avec PostgreSQL ou des fichiers. Refus explicite s'il dépasse
    la limite : un résultat silencieusement tronqué fausserait les agrégats."""
    endpoint = src["location"].rsplit("/", 1)[1]
    if endpoint == "price-lists":
        raise ValueError("erp_price_lists n'a pas d'export global : utiliser l'outil erp_get_supplier_prices (un fournisseur à la fois).")
    rows, total = asyncio.run(ApiErpConnector().fetch_all(endpoint, max_items=MAX_ERP_ROWS))
    if len(rows) < total:
        raise ValueError(f"{src['source_id']} : {total} lignes, au-delà de la limite de {MAX_ERP_ROWS} : filtrer via l'agent ERP.")
    return pd.DataFrame(rows)


def _dataset(source_id: str) -> pd.DataFrame:
    """Charge une source du catalogue (fichier MinIO, table PostgreSQL ou jeu de données ERP, lecture seule)."""
    src = next((s for s in _catalog() if s["source_id"] == source_id), None)
    if src is None:
        raise ValueError(f"Source inconnue : {source_id}")
    if src["storage"] == "minio":
        return _load(src)
    if src["storage"] == "erp":
        return _erp_dataset(src)
    if src["storage"] != "postgres":
        raise ValueError(f"{source_id} est une collection de documents : utiliser l'agent documentaire, pas l'analyse de données.")
    with psycopg.connect(os.environ["POSTGRES_READONLY_URL"], options="-c statement_timeout=5000", connect_timeout=5) as conn:
        conn.read_only = True
        cur = conn.execute(pgsql.SQL("SELECT * FROM {} LIMIT {}").format(
            pgsql.Identifier(src["name"]), pgsql.Literal(MAX_PG_ROWS)))
        df = pd.DataFrame(cur.fetchall(), columns=[d.name for d in cur.description])
    # NUMERIC arrive en `Decimal` : DuckDB en déduirait un DECIMAL(p,s) trop étroit (ex. DECIMAL(6,2)) et échouerait
    # dès qu'une valeur dépasse les premières lignes. On convertit en float64.
    for col in df.columns:
        if df[col].map(lambda v: isinstance(v, Decimal)).any():
            df[col] = pd.to_numeric(df[col].map(lambda v: float(v) if isinstance(v, Decimal) else v))
    return df


def _numeric_column(df: pd.DataFrame, column: str) -> pd.Series:
    if column not in df.columns:
        raise ValueError(f"Colonne inconnue : {column} (colonnes : {', '.join(df.columns)})")
    s = pd.to_numeric(df[column], errors="coerce").dropna()
    if s.empty:
        raise ValueError(f"La colonne {column} n'est pas numérique")
    return s


@mcp.tool
def cross_query(sources: dict[str, str], query: str) -> dict:
    """Exécute un SELECT DuckDB sur PLUSIEURS sources croisées (fichiers et/ou tables PostgreSQL).
    `sources` associe un alias à un source_id du catalogue, ex. {"c": "consumption_2025", "s": "safety_stock"}.
    La requête utilise les alias comme noms de table : SELECT c.product_id, SUM(c.quantity) FROM c JOIN s USING (product_id) ...
    200 lignes max."""
    if not sources or len(sources) > MAX_SOURCES:
        raise ValueError(f"Entre 1 et {MAX_SOURCES} sources attendues")
    bad = [a for a in sources if not _ALIAS.match(a)]
    if bad:
        raise ValueError(f"Alias invalides (minuscules, chiffres, _) : {bad}")
    try:
        safe = validate_select(query, dialect="duckdb")
    except SQLValidationError as e:
        raise ValueError(f"Requête refusée : {e}") from e
    frames = {alias: _dataset(sid) for alias, sid in sources.items()}
    con = duckdb.connect(":memory:")
    try:
        for alias, df in frames.items():
            con.register(alias, df)
        con.execute("SET enable_external_access=false")
        cur = con.execute(safe)
        cols = [d[0] for d in cur.description]
        rows = cur.fetchmany(MAX_ROWS + 1)
    finally:
        con.close()
    return {"columns": cols,
            "rows": json.loads(pd.DataFrame(rows[:MAX_ROWS], columns=cols).to_json(orient="values")),
            "truncated": len(rows) > MAX_ROWS}


@mcp.tool
def column_stats(source_id: str, column: str) -> dict:
    """Statistiques d'une colonne numérique : n, somme, moyenne, médiane, écart-type, min, max, quartiles."""
    s = _numeric_column(_dataset(source_id), column)
    q1, q3 = s.quantile([0.25, 0.75])
    return {"source_id": source_id, "column": column, "n": int(s.size), "sum": float(s.sum()),
            "mean": round(float(s.mean()), 4), "median": float(s.median()),
            "std": round(float(s.std()), 4) if s.size > 1 else 0.0,
            "min": float(s.min()), "q1": float(q1), "q3": float(q3), "max": float(s.max())}


@mcp.tool
def correlation(source_id: str, column_a: str, column_b: str) -> dict:
    """Corrélation de Pearson et de Spearman entre deux colonnes numériques d'une même source."""
    df = _dataset(source_id)
    _numeric_column(df, column_a), _numeric_column(df, column_b)
    pair = df[[column_a, column_b]].apply(pd.to_numeric, errors="coerce").dropna()
    if len(pair) < 3:
        raise ValueError("Pas assez de lignes pour une corrélation")
    return {"source_id": source_id, "n": int(len(pair)),
            "pearson": round(float(pair[column_a].corr(pair[column_b])), 4),
            # Spearman = Pearson sur les rangs (évite la dépendance à scipy)
            "spearman": round(float(pair[column_a].rank().corr(pair[column_b].rank())), 4)}


if __name__ == "__main__":
    serve(mcp, 8003)
