"""Vue 360° d'une entité (produit ou fournisseur) à travers PostgreSQL, datalake, SharePoint et ERP."""
import pandas as pd

from frontend.explorer import db, erp, sharepoint, storage
from frontend.explorer.settings import DATALAKE_BUCKET, ExplorerError

KINDS = {"Produit": ("products", "product_id"), "Fournisseur": ("suppliers", "supplier_id")}


def list_ids(kind: str) -> pd.DataFrame:
    table, key = KINDS[kind]
    df, _ = db.run_select(f"SELECT {key}, name FROM {table} ORDER BY 1", 10**5)
    return df


def _q(sql_text: str, entity_id: str) -> pd.DataFrame:
    return db.run_select(sql_text.replace("{id}", db.lit(entity_id)), 500)[0]


def postgres_view(kind: str, entity_id: str) -> dict[str, pd.DataFrame]:
    if kind == "Produit":
        return {
            "Fiche produit": _q("SELECT * FROM products WHERE product_id = {id}", entity_id),
            "Stock par entrepôt": _q("SELECT * FROM inventory WHERE product_id = {id}", entity_id),
            "Commandes (500 dernières)": _q("SELECT * FROM orders WHERE product_id = {id} ORDER BY order_date DESC", entity_id),
            "Lignes de contrat": _q("SELECT * FROM contract_items WHERE product_id = {id}", entity_id),
            "Substitutions": _q("SELECT * FROM product_substitutions WHERE product_id = {id}", entity_id),
        }
    return {
        "Fiche fournisseur": _q("SELECT * FROM suppliers WHERE supplier_id = {id}", entity_id),
        "Produits fournis": _q("SELECT * FROM products WHERE supplier_id = {id} ORDER BY 1", entity_id),
        "Contrats": _q("SELECT * FROM contracts WHERE supplier_id = {id}", entity_id),
        "Commandes (500 dernières)": _q("SELECT * FROM orders WHERE supplier_id = {id} ORDER BY order_date DESC", entity_id),
    }


def datalake_rows(entity_id: str, key: str, max_files: int = 30) -> dict[str, pd.DataFrame]:
    """Lignes des fichiers tabulaires du datalake qui mentionnent l'entité (colonne `key`), un fichier à la fois, taille bornée."""
    out = {}
    tabular = [o for o in storage.list_objects(DATALAKE_BUCKET) if o["key"].lower().endswith((".csv", ".xlsx", ".parquet"))]
    for o in tabular[:max_files]:
        try:
            df = storage.read_table(storage.get_bytes(DATALAKE_BUCKET, o["key"]), o["key"])
        except ExplorerError:
            continue  # trop gros : ignoré, signalé par l'absence de résultat
        if key in df.columns:
            sub = df[df[key].astype(str) == entity_id]
            if not sub.empty:
                out[o["key"]] = sub
    return out


def documents(entity_id: str) -> list[dict]:
    return sharepoint.search(sharepoint.load_manifest(), entity=entity_id)


def erp_view(kind: str, entity_id: str) -> dict[str, dict]:
    col = "product_id" if kind == "Produit" else "supplier_id"
    out = {"Commandes d'achat": erp.page("purchase-orders", {col: entity_id}, limit=100)}
    if kind == "Fournisseur":
        out["Factures"] = erp.page("invoices", {"supplier_id": entity_id}, limit=100)
        try:
            out["Tarifs en vigueur"] = erp.price_list(entity_id, limit=100)
        except ExplorerError:
            pass
    return out
