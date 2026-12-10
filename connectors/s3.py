"""Accès MinIO/S3 en lecture seule : liste, téléchargement borné, lecture tabulaire (partagé par connecteurs, MCP, Data Explorer)."""
import io
import json
import os
import tempfile
from pathlib import Path

import boto3
import duckdb
import pandas as pd
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from connectors.config import MAX_FILE_BYTES as PREVIEW_MAX_BYTES
from connectors.exceptions import ConnectorError as ExplorerError
from connectors.exceptions import SourceUnavailable

TABULAR = {".csv", ".xlsx", ".xls", ".json", ".parquet"}


def client():
    endpoint = os.getenv("MINIO_ENDPOINT")
    if not endpoint:
        raise ExplorerError("MINIO_ENDPOINT n'est pas défini (voir .env.example).")
    return boto3.client(
        "s3", endpoint_url=endpoint, aws_access_key_id=os.getenv("MINIO_ACCESS_KEY"),
        aws_secret_access_key=os.getenv("MINIO_SECRET_KEY"), region_name="us-east-1",
        config=Config(connect_timeout=5, read_timeout=30, retries={"max_attempts": 1}),
    )


def _guard(fn):
    try:
        return fn()
    except ClientError as e:
        raise ExplorerError(f"MinIO : {e.response['Error'].get('Message', e)}") from e
    except BotoCoreError as e:
        raise SourceUnavailable(f"MinIO injoignable : {e}") from e


def list_objects(bucket: str, prefix: str = "") -> list[dict]:
    """Tous les objets sous un préfixe : [{key, size, modified}]."""
    def go():
        out, token = [], None
        s3 = client()
        while True:
            kw = {"Bucket": bucket, "Prefix": prefix, **({"ContinuationToken": token} if token else {})}
            r = s3.list_objects_v2(**kw)
            out += [{"key": o["Key"], "size": o["Size"], "modified": o["LastModified"]} for o in r.get("Contents", [])]
            token = r.get("NextContinuationToken")
            if not token:
                return out
    return _guard(go)


def head_size(bucket: str, key: str) -> int:
    return _guard(lambda: client().head_object(Bucket=bucket, Key=key)["ContentLength"])


def get_bytes(bucket: str, key: str, max_bytes: int | None = PREVIEW_MAX_BYTES) -> bytes:
    """Contenu d'un objet ; refuse au-delà de max_bytes (fichiers volumineux : télécharger plutôt que prévisualiser)."""
    size = head_size(bucket, key)
    if max_bytes is not None and size > max_bytes:
        raise ExplorerError(f"Fichier trop volumineux pour l'aperçu ({size / 1e6:.1f} Mo > {max_bytes / 1e6:.0f} Mo).")
    return _guard(lambda: client().get_object(Bucket=bucket, Key=key)["Body"].read())


def get_json(bucket: str, key: str):
    return json.loads(get_bytes(bucket, key).decode("utf-8"))


def tree(objects: list[dict], prefix: str = "") -> tuple[list[str], list[dict]]:
    """Contenu d'un « dossier » : (sous-dossiers, fichiers directs)."""
    folders, files = set(), []
    for o in objects:
        if not o["key"].startswith(prefix):
            continue
        rest = o["key"][len(prefix):]
        if "/" in rest:
            folders.add(rest.split("/", 1)[0])
        elif rest:
            files.append(o)
    return sorted(folders), sorted(files, key=lambda o: o["key"])


def read_table(raw: bytes, name: str) -> pd.DataFrame:
    """CSV, Excel, JSON ou Parquet (lu par DuckDB, comme le Storage MCP : pas de dépendance pyarrow)."""
    ext = Path(name).suffix.lower()
    if ext == ".csv":
        return pd.read_csv(io.BytesIO(raw))
    if ext in (".xlsx", ".xls"):
        return pd.read_excel(io.BytesIO(raw))
    if ext == ".json":
        data = json.loads(raw.decode("utf-8"))
        return pd.json_normalize(data if isinstance(data, list) else [data])
    if ext == ".parquet":
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "data.parquet"
            p.write_bytes(raw)
            return duckdb.connect(":memory:").execute("SELECT * FROM read_parquet(?)", [p.as_posix()]).df()
    raise ExplorerError(f"Format non géré : {ext or name}")


def read_excel_sheets(raw: bytes) -> dict[str, pd.DataFrame]:
    return pd.read_excel(io.BytesIO(raw), sheet_name=None)


def describe_frame(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(colonnes : type / nulls / distincts, statistiques descriptives des colonnes numériques)."""
    cols = pd.DataFrame({"colonne": df.columns, "type": [str(t) for t in df.dtypes],
                         "nulls": df.isna().sum().values, "distincts": [df[c].nunique() for c in df.columns]})
    num = df.select_dtypes("number")
    stats = num.describe().T.reset_index(names="colonne") if not num.empty else pd.DataFrame()
    return cols, stats
