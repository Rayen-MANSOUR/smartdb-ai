"""Générateur de catalogue V1 (11 sources). REMPLACÉ par `python -m data.novatel --catalog` (catalogue V2) ; conservé pour référence."""
import json
import os

import pandas as pd
import psycopg
from dotenv import load_dotenv

load_dotenv()

DESCRIPTIONS = {
    "consumption_2024": "Consommation mensuelle réelle par produit en 2024",
    "consumption_2025": "Consommation mensuelle réelle par produit en 2025",
    "consumption_2026": "Consommation mensuelle réelle par produit en 2026",
    "demand_forecast_2027": "Prévisions mensuelles de consommation par produit pour 2027",
    "safety_stock": "Seuil de stock de sécurité par produit",
    "suppliers": "Fournisseurs : pays et score de fiabilité",
    "warehouses": "Entrepôts : ville et capacité",
    "products": "Équipements télécoms : catégorie, coût unitaire, fournisseur, délai d'approvisionnement",
    "inventory": "Stock actuel par produit et par entrepôt, avec seuil de sécurité",
    "orders": "Commandes fournisseurs : quantités, prix, statut, dates de livraison prévues et réelles",
    "incidents": "Incidents par produit et entrepôt avec niveau de gravité",
}

FILES = {
    "consumption_2024.csv": "supply_chain/consumption_2024.csv",
    "consumption_2025.csv": "supply_chain/consumption_2025.csv",
    "consumption_2026.csv": "supply_chain/consumption_2026.csv",
    "demand_forecast_2027.xlsx": "supply_chain/demand_forecast_2027.xlsx",
    "safety_stock.xlsx": "supply_chain/safety_stock.xlsx",
}

catalog = []

for name, key in FILES.items():
    path = f"data/generated/{name}"
    df = pd.read_csv(path, nrows=5) if name.endswith(".csv") else pd.read_excel(path, nrows=5)
    source_id = name.rsplit(".", 1)[0]
    catalog.append({
        "source_id": source_id,
        "name": name,
        "type": "csv" if name.endswith(".csv") else "excel",
        "storage": "minio",
        "location": f"datalake/{key}",
        "domain": "supply_chain",
        "description": DESCRIPTIONS.get(source_id, ""),
        "columns": list(df.columns),
        "join_keys": [c for c in df.columns if c.endswith("_id")],
        "access": "read_only",
    })

with psycopg.connect(os.getenv("POSTGRES_URL")) as conn:
    rows = conn.execute(
        """SELECT table_name, column_name FROM information_schema.columns
           WHERE table_schema = 'public' ORDER BY table_name, ordinal_position"""
    ).fetchall()

tables = {}
for t, c in rows:
    tables.setdefault(t, []).append(c)

for t, cols in tables.items():
    catalog.append({
        "source_id": f"pg_{t}",
        "name": t,
        "type": "postgres_table",
        "storage": "postgres",
        "location": f"telecom.public.{t}",
        "domain": "supply_chain",
        "description": DESCRIPTIONS.get(t, ""),
        "columns": cols,
        "join_keys": [c for c in cols if c.endswith("_id")],
        "access": "read_only",
    })

with open("data/catalog.json", "w", encoding="utf-8") as f:
    json.dump(catalog, f, indent=2, ensure_ascii=False)

print(len(catalog), "sources cataloguées")