"""Connecteur de l'API ERP simulée : httpx asynchrone, délais d'attente, retries limités (réseau et 5xx seulement),
validation des paramètres AVANT l'appel et de la réponse APRÈS, pagination. L'URL de base ne vient que de la configuration
(ERP_API_URL) : aucun paramètre d'outil ne peut la modifier (pas de SSRF)."""
import asyncio
import os
import re

import httpx

from connectors.erp.base import ErpConnector
from connectors.erp.models import ErpPage
from connectors.exceptions import AccessDenied, InvalidInput, InvalidResponse, NotFound, SourceUnavailable
from connectors.models import Provenance

MAX_LIMIT = 500
MAX_ITEMS = 5000          # plafond de fetch_all : un outil ne doit pas aspirer tout l'ERP
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_\-]{1,39}$")
DATE_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$")
ENUMS = {
    "purchase-orders": {"status": {"open", "closed", "cancelled", "all"}},
    "shipments": {"status": {"in_transit", "delivered"}},
    "invoices": {"payment_status": {"paid", "open", "overdue"}},
    "goods-receipts": {},
}
ADDITIVE = ("amount", "quantity", "quantity_billed", "quantity_received")   # colonnes dont la somme a un sens métier
ID_PARAMS = {"supplier_id", "product_id", "po_number", "warehouse_id"}
DATE_PARAMS = {"order_date_from", "order_date_to", "expected_from", "expected_to"}
ALLOWED = {
    "purchase-orders": {"status", "supplier_id", "product_id", "po_number", "order_date_from", "order_date_to", "expected_from",
                        "expected_to", "late_days_min"},
    "shipments": {"po_number", "status"},
    "goods-receipts": {"po_number", "warehouse_id"},
    "invoices": {"supplier_id", "po_number", "payment_status"},
}
REQUIRED = {  # colonnes minimales attendues dans chaque enregistrement
    "purchase-orders": {"po_number", "supplier_id", "product_id", "quantity", "unit_price", "order_date", "status"},
    "shipments": {"shipment_id", "po_number", "status"},
    "goods-receipts": {"receipt_id", "po_number", "warehouse_id", "quantity_received"},
    "invoices": {"invoice_id", "po_number", "supplier_id", "amount", "payment_status"},
    "price-lists": {"product_id", "price", "currency"},
}


def clean_filters(endpoint: str, filters: dict) -> dict:
    """Valide les filtres (noms, formats, valeurs) et retire les vides. Lève InvalidInput."""
    out = {}
    for k, v in filters.items():
        if v in (None, ""):
            continue
        if k not in ALLOWED[endpoint]:
            raise InvalidInput(f"filtre « {k} » non supporté pour {endpoint} (autorisés : {', '.join(sorted(ALLOWED[endpoint]))})")
        if k in ID_PARAMS and not ID_RE.match(str(v)):
            raise InvalidInput(f"{k} invalide : {str(v)[:40]!r}")
        if k in DATE_PARAMS and not DATE_RE.match(str(v)):
            raise InvalidInput(f"{k} doit être une date AAAA-MM-JJ")
        if k == "late_days_min":
            if not isinstance(v, int) or isinstance(v, bool) or not 0 <= v <= 3650:
                raise InvalidInput("late_days_min doit être un entier entre 0 et 3650")
        enum = ENUMS[endpoint].get(k)
        if enum and v not in enum:
            raise InvalidInput(f"{k} doit être parmi {sorted(enum)}")
        out[k] = v
    return out


class ApiErpConnector(ErpConnector):
    def __init__(self, base_url: str | None = None, api_key: str | None = None, timeout: float | None = None,
                 retries: int | None = None, transport: httpx.AsyncBaseTransport | None = None):
        self.base_url = (base_url or os.getenv("ERP_API_URL", "http://127.0.0.1:8100")).rstrip("/")
        self._key = api_key or os.getenv("ERP_API_KEY", "dev-erp-key")
        self.timeout = float(timeout if timeout is not None else os.getenv("ERP_TIMEOUT", 10))
        self.retries = int(retries if retries is not None else os.getenv("ERP_MAX_RETRIES", 2))
        self._transport = transport

    async def _request(self, path: str, params: dict | None = None) -> dict:
        last: Exception | None = None
        for attempt in range(self.retries + 1):
            try:
                async with httpx.AsyncClient(timeout=self.timeout, transport=self._transport,
                                             headers={"X-API-Key": self._key}) as c:
                    r = await c.get(f"{self.base_url}{path}", params=params)
            except httpx.HTTPError as e:   # délai dépassé, connexion refusée, coupure : on retente
                last = SourceUnavailable(f"ERP injoignable ({type(e).__name__})")
            else:
                if r.status_code >= 500:
                    last = SourceUnavailable(f"ERP : erreur serveur {r.status_code}")
                elif r.status_code == 401:
                    raise AccessDenied("ERP : clé d'API refusée (ERP_API_KEY).")
                elif r.status_code == 404:
                    raise NotFound(_detail(r) or "ERP : enregistrement introuvable.")
                elif r.status_code == 422:
                    raise InvalidInput("ERP : paramètres refusés par l'API.")
                elif r.status_code != 200:
                    raise InvalidResponse(f"ERP : réponse inattendue ({r.status_code}).")
                else:
                    try:
                        return r.json()
                    except ValueError as e:
                        raise InvalidResponse("ERP : réponse non JSON.") from e
            if attempt < self.retries:
                await asyncio.sleep(0.2 * 2 ** attempt)
        assert last is not None
        raise last

    async def health(self) -> bool:
        try:
            async with httpx.AsyncClient(timeout=5, transport=self._transport) as c:
                return (await c.get(f"{self.base_url}/health")).status_code == 200
        except httpx.HTTPError:
            return False

    async def _page(self, endpoint: str, filters: dict, limit: int, offset: int, path: str | None = None, tool: str = "erp") -> ErpPage:
        if not isinstance(limit, int) or not 1 <= limit <= MAX_LIMIT:
            raise InvalidInput(f"limit doit être entre 1 et {MAX_LIMIT}")
        if not isinstance(offset, int) or offset < 0:
            raise InvalidInput("offset doit être un entier positif")
        params = clean_filters(endpoint, filters) if endpoint in ALLOWED else {}
        if endpoint == "purchase-orders":
            params.setdefault("status", "all")
        body = await self._request(path or f"/erp/v1/{endpoint}", {**params, "limit": limit, "offset": offset})
        return self._validate(endpoint, body, params, limit, offset, tool)

    def _validate(self, endpoint: str, body, params: dict, limit: int, offset: int, tool: str) -> ErpPage:
        if not isinstance(body, dict) or not isinstance(body.get("items"), list) or not isinstance(body.get("total"), int):
            raise InvalidResponse("ERP : réponse invalide (total/items manquants).")
        need = REQUIRED[endpoint]
        for i, row in enumerate(body["items"]):
            if not isinstance(row, dict) or not need <= set(row):
                missing = sorted(need - set(row)) if isinstance(row, dict) else "?"
                raise InvalidResponse(f"ERP : enregistrement {i} invalide (champs manquants : {missing}).")
        items = body["items"]
        ids = [str(v) for k in ("po_number", "supplier_id") for v in {r.get(k) for r in items[:50]} if v][:8]
        nxt = offset + len(items)
        prov = Provenance(source_type="erp", source_id=f"erp_{endpoint.replace('-', '_')}", tool=tool,
                          endpoint=f"/erp/v1/{endpoint}", query=_q(params), entity_ids=ids)
        extra = {k: body[k] for k in ("supplier_id", "contract_id", "valid_from", "valid_to") if k in body}
        next_offset = nxt if nxt < body["total"] and items else None
        return ErpPage(endpoint=endpoint, total=body["total"], limit=limit, offset=offset, items=items, next_offset=next_offset,
                       provenance=prov, extra=extra, totals=_totals(items), complete=next_offset is None and offset == 0)

    async def purchase_orders(self, limit: int = 50, offset: int = 0, **filters) -> ErpPage:
        return await self._page("purchase-orders", filters, limit, offset)

    async def shipments(self, limit: int = 50, offset: int = 0, **filters) -> ErpPage:
        return await self._page("shipments", filters, limit, offset)

    async def goods_receipts(self, limit: int = 50, offset: int = 0, **filters) -> ErpPage:
        return await self._page("goods-receipts", filters, limit, offset)

    async def invoices(self, limit: int = 50, offset: int = 0, **filters) -> ErpPage:
        return await self._page("invoices", filters, limit, offset)

    async def price_list(self, supplier_id: str, limit: int = 100, offset: int = 0) -> ErpPage:
        if not ID_RE.match(str(supplier_id)):
            raise InvalidInput(f"supplier_id invalide : {str(supplier_id)[:40]!r}")
        page = await self._page("price-lists", {}, limit, offset, path=f"/erp/v1/price-lists/{supplier_id}")
        page.provenance.entity_ids = [supplier_id]
        page.provenance.endpoint = f"/erp/v1/price-lists/{supplier_id}"
        return page

    async def fetch_all(self, endpoint: str, max_items: int = MAX_ITEMS, **filters) -> tuple[list[dict], int]:
        """Parcourt toutes les pages (500 par appel) jusqu'à max_items. Retourne (lignes, total réel) : lignes < total = tronqué."""
        fn = {"purchase-orders": self.purchase_orders, "shipments": self.shipments, "goods-receipts": self.goods_receipts,
              "invoices": self.invoices}.get(endpoint)
        if fn is None:
            raise InvalidInput(f"endpoint inconnu : {endpoint}")
        rows, offset, total = [], 0, 0
        while offset is not None and len(rows) < max_items:
            page = await fn(limit=min(MAX_LIMIT, max_items - len(rows)), offset=offset, **filters)
            rows += page.items
            total, offset = page.total, page.next_offset
        return rows, total


def _totals(items: list[dict]) -> dict[str, float]:
    """Somme des colonnes additives numériques présentes (arrondie à 2 décimales)."""
    out = {}
    for col in ADDITIVE:
        vals = [r[col] for r in items if isinstance(r.get(col), int | float) and not isinstance(r.get(col), bool)]
        if vals:
            out[col] = round(float(sum(vals)), 2)
    return out


def _detail(r: httpx.Response) -> str | None:
    try:
        d = r.json().get("detail")
        return d if isinstance(d, str) else None
    except (ValueError, AttributeError):
        return None


def _q(params: dict) -> str:
    return "&".join(f"{k}={v}" for k, v in sorted(params.items()))
