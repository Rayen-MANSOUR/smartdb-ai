"""Storage MCP Server : catalogue des sources + requêtes DuckDB sur les fichiers MinIO (S3)."""
import io
import json
import os
import tempfile
from pathlib import Path

import boto3
import duckdb
import pandas as pd
from botocore.config import Config
from dotenv import load_dotenv

from data.catalog_reader import load_catalog
from mcp_servers.common import create_server, serve
from security.sql_guardrails import MAX_ROWS, SQLValidationError, validate_select

load_dotenv()

MAX_FILE_BYTES = 20 * 1024 * 1024


_catalog = load_catalog  # alias historique, utilisé par les outils et par analytics_server


def _file_source(source_id: str) -> dict:
    for s in _catalog():
        if s["source_id"] == source_id:
            if s["storage"] != "minio":
                raise ValueError(f"'{source_id}' est dans PostgreSQL : utiliser le Database MCP Server.")
            return s
    raise ValueError(f"Source inconnue : {source_id}")


def _s3():
    return boto3.client(
        "s3",
        endpoint_url=os.environ["MINIO_ENDPOINT"],
        aws_access_key_id=os.environ["MINIO_ACCESS_KEY"],
        aws_secret_access_key=os.environ["MINIO_SECRET_KEY"],
        region_name="us-east-1",
        config=Config(connect_timeout=5, read_timeout=30, retries={"max_attempts": 1}),  # source en panne : échec rapide
    )


def _parse(raw: bytes, type_: str) -> pd.DataFrame:
    if type_ == "csv":
        return pd.read_csv(io.BytesIO(raw))
    if type_ == "parquet":  # lu par DuckDB : évite d'ajouter pyarrow comme dépendance
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "data.parquet"
            path.write_bytes(raw)
            return duckdb.connect(":memory:").execute("SELECT * FROM read_parquet(?)", [path.as_posix()]).df()
    return pd.read_excel(io.BytesIO(raw))


def _load(source: dict) -> pd.DataFrame:
    """Charge une source fichier. Un `location` contenant `*` désigne plusieurs fichiers de même schéma, concaténés."""
    bucket, key = source["location"].split("/", 1)
    s3 = _s3()
    keys = [key]
    if "*" in key:
        prefix, suffix = key.split("*", 1)
        keys = sorted(o["Key"] for o in s3.list_objects_v2(Bucket=bucket, Prefix=prefix).get("Contents", []) if o["Key"].endswith(suffix))
        if not keys:
            raise ValueError(f"Aucun fichier ne correspond à {source['location']}.")
    frames, total = [], 0
    for k in keys:
        obj = s3.get_object(Bucket=bucket, Key=k)
        total += obj["ContentLength"]
        if total > MAX_FILE_BYTES:
            raise ValueError("Fichier trop volumineux.")
        frames.append(_parse(obj["Body"].read(), source["type"]))
    return frames[0] if len(frames) == 1 else pd.concat(frames, ignore_index=True)


def _ready() -> None:
    _s3().list_buckets()


mcp = create_server("storage", ready_check=_ready)


@mcp.tool
def list_sources(storage: str | None = None) -> list[dict]:
    """Catalogue des sources (id, type, description, colonnes). storage: 'minio' ou 'postgres' pour filtrer."""
    return [
        {k: s[k] for k in ("source_id", "type", "storage", "description", "columns", "join_keys")}
        for s in _catalog() if storage is None or s["storage"] == storage
    ]


@mcp.tool
def describe_source(source_id: str) -> dict:
    """Détail d'une source fichier : types des colonnes, nombre de lignes, aperçu de 3 lignes."""
    src = _file_source(source_id)
    df = _load(src)
    return {
        "source_id": source_id,
        "location": src["location"],
        "rows": len(df),
        "dtypes": {c: str(t) for c, t in df.dtypes.items()},
        "preview": json.loads(df.head(3).to_json(orient="records", date_format="iso")),
    }


@mcp.tool
def query_file(source_id: str, query: str) -> dict:
    """Exécute un SELECT DuckDB sur un fichier du datalake. La table s'appelle `data`.
    Exemple : SELECT product_id, SUM(quantity) FROM data GROUP BY 1. 200 lignes max."""
    src = _file_source(source_id)
    try:
        safe = validate_select(query, dialect="duckdb")
    except SQLValidationError as e:
        raise ValueError(f"Requête refusée : {e}") from e
    df = _load(src)
    con = duckdb.connect(":memory:")
    try:
        con.register("data", df)
        con.execute("SET enable_external_access=false")  # pas de read_csv('...'), httpfs, etc.
        cur = con.execute(safe)
        cols = [d[0] for d in cur.description]
        rows = cur.fetchmany(MAX_ROWS + 1)
    finally:
        con.close()
    return {
        "columns": cols,
        "rows": json.loads(pd.DataFrame(rows[:MAX_ROWS], columns=cols).to_json(orient="values", date_format="iso")),
        "truncated": len(rows) > MAX_ROWS,
    }


if __name__ == "__main__":
    serve(mcp, 8002)
