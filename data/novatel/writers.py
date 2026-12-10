"""Écriture des données générées : PostgreSQL (COPY) et fichiers."""
import pandas as pd
import psycopg

# Ordre de chargement = ordre de dépendance des clés étrangères.
PG_ORDER = ["product_families", "failure_codes", "suppliers", "warehouses", "products", "sites", "contracts",
            "contract_items", "orders", "inventory", "product_substitutions", "assets", "work_orders", "work_order_parts",
            "incidents"]


def exportable(df: pd.DataFrame) -> pd.DataFrame:
    return df[[c for c in df.columns if not c.startswith("_")]]


def load_postgres(tables: dict[str, pd.DataFrame], url: str, truncate: bool = True) -> None:
    """Charge les tables dans PostgreSQL. `truncate` vide d'abord TOUTES les tables du modèle (données V1 comprises)."""
    with psycopg.connect(url) as conn:
        if truncate:
            conn.execute("TRUNCATE " + ", ".join(reversed(PG_ORDER)) + " CASCADE")
        for name in PG_ORDER:
            if name not in tables:
                continue
            df = exportable(tables[name])
            clean = df.astype(object).where(df.notna(), None)
            with conn.cursor() as cur, cur.copy(f"COPY {name} ({','.join(df.columns)}) FROM STDIN") as cp:
                for row in clean.itertuples(index=False):
                    cp.write_row(row)
