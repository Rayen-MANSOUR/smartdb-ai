"""Envoi des fichiers générés dans MinIO (bucket `datalake`, clés = chemins relatifs)."""
import os
from pathlib import Path

import boto3
from dotenv import load_dotenv

load_dotenv()
BUCKET = "datalake"


def upload_files(files_dir: Path, bucket: str = BUCKET) -> int:
    s3 = boto3.client("s3", endpoint_url=os.getenv("MINIO_ENDPOINT"), aws_access_key_id=os.getenv("MINIO_ACCESS_KEY"),
                      aws_secret_access_key=os.getenv("MINIO_SECRET_KEY"), region_name="us-east-1")
    if bucket not in [b["Name"] for b in s3.list_buckets()["Buckets"]]:
        s3.create_bucket(Bucket=bucket)
    n = 0
    for path in sorted(p for p in files_dir.rglob("*") if p.is_file()):
        s3.upload_file(str(path), bucket, path.relative_to(files_dir).as_posix())
        n += 1
    return n
