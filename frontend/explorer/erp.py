"""Client de l'API ERP simulée (lecture seule)."""
import httpx

from frontend.explorer.settings import ExplorerError, erp_key, erp_url

ENDPOINTS = {  # libellé -> (chemin, filtres proposés)
    "Commandes d'achat": ("purchase-orders", ["status", "supplier_id", "product_id", "po_number"]),
    "Livraisons": ("shipments", ["po_number", "status"]),
    "Réceptions": ("goods-receipts", ["po_number", "warehouse_id"]),
    "Factures": ("invoices", ["supplier_id", "po_number", "payment_status"]),
}
CHOICES = {"status": {"purchase-orders": ["all", "open", "closed", "cancelled"], "shipments": ["in_transit", "delivered"]},
           "payment_status": {"invoices": ["paid", "open", "overdue"]}}


def _get(path: str, params: dict | None = None) -> dict:
    try:
        r = httpx.get(f"{erp_url()}{path}", params={k: v for k, v in (params or {}).items() if v not in (None, "")},
                      headers={"X-API-Key": erp_key()}, timeout=15)
    except httpx.HTTPError as e:
        raise ExplorerError(f"ERP injoignable ({erp_url()}) : {e}") from e
    if r.status_code == 401:
        raise ExplorerError("ERP : clé d'API refusée (variable ERP_API_KEY).")
    if r.status_code == 404:
        raise ExplorerError(r.json().get("detail", "Introuvable."))
    if r.status_code != 200:
        raise ExplorerError(f"ERP : erreur {r.status_code}.")
    return r.json()


def health() -> dict:
    try:
        r = httpx.get(f"{erp_url()}/health", timeout=5)
        r.raise_for_status()
        return r.json()
    except httpx.HTTPError as e:
        raise ExplorerError(f"ERP injoignable ({erp_url()}) : {e}") from e


def page(endpoint: str, filters: dict, limit: int = 50, offset: int = 0) -> dict:
    """{total, limit, offset, items}. Pour les commandes, status='all' par défaut pour tout voir."""
    f = dict(filters)
    if endpoint == "purchase-orders":
        f.setdefault("status", "all")
    return _get(f"/erp/v1/{endpoint}", {**f, "limit": limit, "offset": offset})


def price_list(supplier_id: str, limit: int = 100, offset: int = 0) -> dict:
    return _get(f"/erp/v1/price-lists/{supplier_id}", {"limit": limit, "offset": offset})
