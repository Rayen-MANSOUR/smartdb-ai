import os

import boto3
from dotenv import load_dotenv

load_dotenv()

s3 = boto3.client(
    "s3",
    endpoint_url=os.getenv("MINIO_ENDPOINT"),
    aws_access_key_id=os.getenv("MINIO_ACCESS_KEY"),
    aws_secret_access_key=os.getenv("MINIO_SECRET_KEY"),
    region_name="us-east-1",
)

BUCKET = "datalake"
FILES = {
    "supply_chain/consumption_2024.csv": "consumption_2024.csv",
    "supply_chain/consumption_2025.csv": "consumption_2025.csv",
    "supply_chain/consumption_2026.csv": "consumption_2026.csv",
    "supply_chain/demand_forecast_2027.xlsx": "demand_forecast_2027.xlsx",
    "supply_chain/safety_stock.xlsx": "safety_stock.xlsx",
}

existing = [b["Name"] for b in s3.list_buckets()["Buckets"]]
if BUCKET not in existing:
    s3.create_bucket(Bucket=BUCKET)

for key, local in FILES.items():
    s3.upload_file(f"data/generated/{local}", BUCKET, key)
    print("uploaded", key)