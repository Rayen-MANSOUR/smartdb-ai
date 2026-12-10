"""Génère des données synthétiques cohérentes (SQL + CSV + Excel)."""
import argparse
import os

import numpy as np
import pandas as pd
import psycopg
from dotenv import load_dotenv

load_dotenv()
# Dans Docker, POSTGRES_URL pointe vers le service `postgres` et non vers localhost.
DEFAULT_POSTGRES_URL = "postgresql://smartdb:smartdb@localhost:5432/telecom"

OUT = "data/generated"
CATEGORIES = ["5G", "4G", "Fibre", "Routeur", "Antenne"]
CITIES = ["Paris", "Lyon", "Marseille", "Lille", "Toulouse",
          "Nantes", "Bordeaux", "Strasbourg", "Rennes", "Nice"]

def main(scale: float, load: bool):
    rng = np.random.default_rng(42)
    os.makedirs(OUT, exist_ok=True)
    n_prod, n_sup = int(2000 * scale), max(5, int(50 * scale))
    n_orders, n_inc = int(100_000 * scale), int(10_000 * scale)

    suppliers = pd.DataFrame({
        "supplier_id": [f"SUP-{i:03d}" for i in range(n_sup)],
        "name": [f"Supplier {i}" for i in range(n_sup)],
        "country": rng.choice(["FR", "DE", "CN", "KR", "SE", "US"], n_sup),
        "reliability_score": rng.uniform(0.6, 0.99, n_sup).round(2)})
    warehouses = pd.DataFrame({
        "warehouse_id": [f"WH-{i:02d}" for i in range(10)],
        "city": CITIES, "capacity": rng.integers(20_000, 80_000, 10)})
    products = pd.DataFrame({
        "product_id": [f"REF-{i:04d}" for i in range(n_prod)],
        "name": [f"Equip-{i:04d}" for i in range(n_prod)],
        "category": rng.choice(CATEGORIES, n_prod, p=[.2, .2, .25, .2, .15]),
        "unit_cost": rng.lognormal(5, .8, n_prod).round(2),
        "supplier_id": rng.choice(suppliers.supplier_id, n_prod),
        "lead_time_days": rng.integers(7, 90, n_prod)})

    base = rng.lognormal(3, .7, n_prod)
    season = 1 + .25 * np.sin(np.arange(12) / 12 * 2 * np.pi)
    def monthly(year, growth):
        rows = []
        for m in range(12):
            q = rng.poisson(base * season[m] * growth)
            rows.append(pd.DataFrame({"product_id": products.product_id,
                "month": f"{year}-{m+1:02d}", "quantity": q}))
        return pd.concat(rows)
    for y, g in [(2024, 1.0), (2025, 1.08), (2026, 1.15)]:
        monthly(y, g).to_csv(f"{OUT}/consumption_{y}.csv", index=False)
    fc = monthly(2027, 1.25).rename(columns={"quantity": "forecast_quantity"})
    fc.to_excel(f"{OUT}/demand_forecast_2027.xlsx", index=False, sheet_name="forecast")

    inv = products[["product_id"]].merge(warehouses[["warehouse_id"]], how="cross")
    b = inv.product_id.map(dict(zip(products.product_id, base, strict=True)))
    at_risk = inv.product_id.isin(rng.choice(products.product_id, int(n_prod * .06), replace=False))
    inv["quantity"] = np.where(at_risk, rng.poisson(b * .3), rng.poisson(b * 4)).astype(int)
    inv["safety_stock"] = np.ceil(b * 1.5).astype(int)
    inv["updated_at"] = "2026-12-01"
    inv.groupby("product_id").safety_stock.first().reset_index().to_excel(
        f"{OUT}/safety_stock.xlsx", index=False)

    od = pd.to_datetime("2024-01-01") + pd.to_timedelta(rng.integers(0, 1065, n_orders), "D")
    pid = rng.choice(products.product_id, n_orders)
    lt = pd.Series(pid).map(dict(zip(products.product_id, products.lead_time_days, strict=True))).values
    delay = rng.choice([0, 0, 0, 3, 10, 25], n_orders)
    orders = pd.DataFrame({
        "order_id": np.arange(n_orders), "product_id": pid,
        "supplier_id": pd.Series(pid).map(dict(zip(products.product_id, products.supplier_id, strict=True))).values,
        "order_date": od.date, "quantity": rng.integers(10, 500, n_orders),
        "unit_price": (pd.Series(pid).map(dict(zip(products.product_id, products.unit_cost, strict=True))).values
                       * rng.uniform(.95, 1.1, n_orders)).round(2),
        "status": np.where(delay > 5, "delayed", "delivered"),
        "expected_delivery": (od + pd.to_timedelta(lt, "D")).date,
        "actual_delivery": (od + pd.to_timedelta(lt + delay, "D")).date})
    incidents = pd.DataFrame({
        "incident_id": np.arange(n_inc),
        "product_id": rng.choice(products.product_id, n_inc),
        "warehouse_id": rng.choice(warehouses.warehouse_id, n_inc),
        "incident_date": (pd.to_datetime("2024-01-01") + pd.to_timedelta(rng.integers(0, 1065, n_inc), "D")).date,
        "severity": rng.choice(["low", "medium", "high", "critical"], n_inc, p=[.5, .3, .15, .05]),
        "description": "Incident synthétique"})

    tables = {"suppliers": suppliers, "warehouses": warehouses, "products": products,
              "inventory": inv, "orders": orders, "incidents": incidents}
    for name, df in tables.items():
        df.to_csv(f"{OUT}/{name}.csv", index=False)
    print({k: len(v) for k, v in tables.items()})

    if load:
        with psycopg.connect(os.getenv("POSTGRES_URL", DEFAULT_POSTGRES_URL)) as conn:
            for name, df in tables.items():
                cols = ",".join(df.columns)
                clean = df.astype(object).where(df.notna(), None)
                with conn.cursor() as cur, cur.copy(f"COPY {name} ({cols}) FROM STDIN") as cp:
                    for row in clean.itertuples(index=False):
                        cp.write_row(row)
        print("PostgreSQL chargé.")

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--scale", type=float, default=0.05)
    ap.add_argument("--load", action="store_true")
    a = ap.parse_args()
    main(a.scale, a.load)