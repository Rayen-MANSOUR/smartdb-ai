"""API ERP simulée de NovaTel Networks (lecture seule).

Lancement : `uv run uvicorn erp_api.app:app --port 8100` (données : ERP_DATA_DIR, clé : ERP_API_KEY, en-tête X-API-Key).
Les données viennent des CSV produits par `python -m data.novatel` (dossier `erp/`) : le service n'a pas besoin de PostgreSQL.
"""
import hmac
import os
from pathlib import Path
from typing import Literal

import pandas as pd
from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Query

DEFAULT_DATA_DIR = "data/generated/novatel_small/erp"
DEFAULT_API_KEY = "dev-erp-key"  # clé de développement : à surcharger via ERP_API_KEY hors poste local
MAX_LIMIT = 500
TABLES = ["purchase_orders", "shipments", "goods_receipts", "invoices", "price_lists"]
OPEN = ["pending", "shipped"]


def load_data(data_dir: Path) -> dict[str, pd.DataFrame]:
    missing = [t for t in TABLES if not (data_dir / f"{t}.csv").exists()]
    if missing:
        raise FileNotFoundError(f"Données ERP absentes dans {data_dir} : {missing} (lancez `python -m data.novatel`)")
    return {t: pd.read_csv(data_dir / f"{t}.csv") for t in TABLES}


def _records(df: pd.DataFrame) -> list[dict]:
    return df.astype(object).where(df.notna(), None).to_dict("records")


def _page(df: pd.DataFrame, limit: int, offset: int) -> dict:
    return {"total": len(df), "limit": limit, "offset": offset, "items": _records(df.iloc[offset: offset + limit])}


def create_app(data_dir: Path | None = None, api_key: str | None = None) -> FastAPI:
    data = load_data(Path(data_dir or os.getenv("ERP_DATA_DIR", DEFAULT_DATA_DIR)))
    key = api_key or os.getenv("ERP_API_KEY", DEFAULT_API_KEY)

    def auth(x_api_key: str | None = Header(default=None)) -> None:
        if x_api_key is None or not hmac.compare_digest(x_api_key.encode(), key.encode()):
            raise HTTPException(status_code=401, detail="Clé d'API absente ou invalide (en-tête X-API-Key).")

    app = FastAPI(title="NovaTel ERP (simulé)", version="1.0", description="API ERP fictive, lecture seule.")
    router = APIRouter(prefix="/erp/v1", dependencies=[Depends(auth)])
    Limit, Offset = Query(100, ge=1, le=MAX_LIMIT), Query(0, ge=0)

    def Day():  # noqa: N802 - un objet Query distinct par paramètre
        return Query(None, pattern=r"^\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$", description="AAAA-MM-JJ")

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok", "tables": {t: len(df) for t, df in data.items()}}

    @router.get("/purchase-orders")
    def purchase_orders(status: Literal["open", "closed", "cancelled", "all"] = "open", supplier_id: str | None = None,
                        product_id: str | None = None, po_number: str | None = None,
                        order_date_from: str | None = Day(), order_date_to: str | None = Day(),
                        expected_from: str | None = Day(), expected_to: str | None = Day(),
                        late_days_min: int | None = Query(None, ge=0, le=3650),
                        limit: int = Limit, offset: int = Offset) -> dict:
        df = data["purchase_orders"]
        if status == "open":
            df = df[df.status.isin(OPEN)]
        elif status == "closed":
            df = df[df.status == "delivered"]
        elif status == "cancelled":
            df = df[df.status == "cancelled"]
        for col, val in (("supplier_id", supplier_id), ("product_id", product_id), ("po_number", po_number)):
            if val:
                df = df[df[col] == val]
        # filtres additifs (optionnels) : les dates ISO se comparent comme du texte
        for col, op, val in (("order_date", "ge", order_date_from), ("order_date", "le", order_date_to),
                             ("expected_delivery", "ge", expected_from), ("expected_delivery", "le", expected_to)):
            if val:
                df = df[df[col] >= val] if op == "ge" else df[df[col] <= val]
        if late_days_min is not None:
            df = df[df.late_days.fillna(0) >= late_days_min]
        return _page(df, limit, offset)

    @router.get("/shipments")
    def shipments(po_number: str | None = None, status: Literal["in_transit", "delivered"] | None = None,
                  limit: int = Limit, offset: int = Offset) -> dict:
        df = data["shipments"]
        if po_number:
            df = df[df.po_number == po_number]
        if status:
            df = df[df.status == status]
        return _page(df, limit, offset)

    @router.get("/goods-receipts")
    def goods_receipts(po_number: str | None = None, warehouse_id: str | None = None, limit: int = Limit, offset: int = Offset) -> dict:
        df = data["goods_receipts"]
        if po_number:
            df = df[df.po_number == po_number]
        if warehouse_id:
            df = df[df.warehouse_id == warehouse_id]
        return _page(df, limit, offset)

    @router.get("/invoices")
    def invoices(supplier_id: str | None = None, po_number: str | None = None,
                 payment_status: Literal["paid", "open", "overdue"] | None = None, limit: int = Limit, offset: int = Offset) -> dict:
        df = data["invoices"]
        for col, val in (("supplier_id", supplier_id), ("po_number", po_number), ("payment_status", payment_status)):
            if val:
                df = df[df[col] == val]
        return _page(df, limit, offset)

    @router.get("/price-lists/{supplier_id}")
    def price_list(supplier_id: str, limit: int = Limit, offset: int = Offset) -> dict:
        df = data["price_lists"][data["price_lists"].supplier_id == supplier_id]
        if df.empty:
            raise HTTPException(status_code=404, detail=f"Aucune liste de prix en vigueur pour {supplier_id}.")
        return {"supplier_id": supplier_id, "contract_id": df.contract_id.iloc[0], "valid_from": df.valid_from.iloc[0],
                "valid_to": df.valid_to.iloc[0], **_page(df[["product_id", "price", "currency"]], limit, offset)}

    app.include_router(router)
    return app


def __getattr__(name: str):  # `uvicorn erp_api.app:app` : l'application n'est créée qu'au démarrage, pas à l'import du module
    if name == "app":
        return create_app()
    raise AttributeError(name)
