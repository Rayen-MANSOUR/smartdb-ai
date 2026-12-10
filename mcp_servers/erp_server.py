"""ERP MCP Server : lecture seule de l'ERP simulé (commandes, livraisons, réceptions, factures, prix fournisseurs).

Aucun outil d'écriture. L'URL de l'ERP vient uniquement de la configuration (ERP_API_URL) ; les paramètres des outils sont validés
par le connecteur avant tout appel. Chaque réponse porte sa provenance (endpoint + filtres) et la pagination (`next_offset`).
Remplaçable par un autre ERP via l'interface `ErpConnector`.
"""
from typing import Annotated, Literal

from fastmcp.exceptions import ToolError
from pydantic import Field

from connectors.erp.connector import ApiErpConnector
from connectors.erp.models import ErpPage
from connectors.exceptions import ConnectorError, SourceUnavailable
from mcp_servers.common import SOURCE_DOWN_PREFIX, create_server, serve

_erp: ApiErpConnector | None = None
TOOL_MAX = 100


def erp() -> ApiErpConnector:
    global _erp
    if _erp is None:
        _erp = ApiErpConnector()
    return _erp


def _ready() -> None:
    import asyncio
    if not asyncio.run(erp().health()):
        raise RuntimeError("ERP indisponible")


mcp = create_server("erp", ready_check=_ready)

Limit = Annotated[int, Field(ge=1, le=TOOL_MAX, description="Lignes par page (100 max)")]
Offset = Annotated[int, Field(ge=0)]
Po = Annotated[str, Field(description="Numéro de commande, ex. PO-2025-000123", min_length=2, max_length=40)]
Supplier = Annotated[str | None, Field(description="ex. SUP-001", max_length=40)]
Day = Annotated[str | None, Field(description="AAAA-MM-JJ", max_length=10)]


async def _guard(coro):
    try:
        return await coro
    except SourceUnavailable as e:
        raise ToolError(f"{SOURCE_DOWN_PREFIX}: l'ERP est injoignable") from e
    except ConnectorError as e:
        raise ToolError(str(e)) from e


def _out(p: ErpPage) -> dict:
    return {"total": p.total, "offset": p.offset, "next_offset": p.next_offset, "items": p.items, "extra": p.extra,
            "totals": p.totals, "complete": p.complete, "provenance": p.provenance.compact()}


@mcp.tool
async def list_purchase_orders(status: Literal["open", "closed", "cancelled", "all"] = "open", supplier_id: Supplier = None,
                               product_id: Supplier = None, order_date_from: Day = None, order_date_to: Day = None,
                               expected_from: Day = None, expected_to: Day = None,
                               late_days_min: Annotated[int | None, Field(ge=0, le=3650)] = None,
                               limit: Limit = 50, offset: Offset = 0) -> dict:
    """Commandes d'achat (colonnes : po_number, supplier_id, product_id, quantity, unit_price, order_date, expected_delivery,
    eta, status, late_days, warehouse_id, contract_id). `total` = nombre total de résultats (pas seulement la page).
    Pour compter ou agréger, lire `total` ou utiliser analytics_cross_query sur erp_purchase_orders."""
    return _out(await _guard(erp().purchase_orders(limit=limit, offset=offset, status=status, supplier_id=supplier_id,
                                                   product_id=product_id, order_date_from=order_date_from,
                                                   order_date_to=order_date_to, expected_from=expected_from,
                                                   expected_to=expected_to, late_days_min=late_days_min)))


@mcp.tool
async def get_purchase_order(po_number: Po) -> dict:
    """Une commande et tout son cycle : livraisons, réceptions, factures (par numéro de commande)."""
    order = await _guard(erp().purchase_orders(limit=1, po_number=po_number))
    if not order.items:
        raise ToolError(f"Commande introuvable : {po_number}")
    ship = await _guard(erp().shipments(limit=20, po_number=po_number))
    rec = await _guard(erp().goods_receipts(limit=20, po_number=po_number))
    inv = await _guard(erp().invoices(limit=20, po_number=po_number))
    return {"order": order.items[0], "shipments": ship.items, "receipts": rec.items, "invoices": inv.items,
            "provenance": [p.provenance.compact() for p in (order, ship, rec, inv)]}


@mcp.tool
async def list_deliveries(status: Literal["in_transit", "delivered"] | None = None,
                          po_number: Annotated[str | None, Field(max_length=40)] = None, limit: Limit = 50, offset: Offset = 0) -> dict:
    """Livraisons (shipment_id, po_number, carrier, tracking_number, shipped_date, eta, delivered_date, status)."""
    return _out(await _guard(erp().shipments(limit=limit, offset=offset, status=status, po_number=po_number)))


@mcp.tool
async def get_delivery_status(po_number: Po) -> dict:
    """Statut de livraison d'une commande : expédition(s), ETA, retard, réception."""
    order = await _guard(erp().purchase_orders(limit=1, po_number=po_number))
    if not order.items:
        raise ToolError(f"Commande introuvable : {po_number}")
    ship = await _guard(erp().shipments(limit=20, po_number=po_number))
    rec = await _guard(erp().goods_receipts(limit=20, po_number=po_number))
    o = order.items[0]
    return {"po_number": po_number, "order_status": o["status"], "expected_delivery": o.get("expected_delivery"), "eta": o.get("eta"),
            "late_days": o.get("late_days"), "shipments": ship.items, "receipts": rec.items,
            "provenance": [p.provenance.compact() for p in (order, ship, rec)]}


@mcp.tool
async def list_receipts(po_number: Annotated[str | None, Field(max_length=40)] = None,
                        warehouse_id: Annotated[str | None, Field(max_length=40)] = None, limit: Limit = 50, offset: Offset = 0) -> dict:
    """Réceptions en entrepôt (receipt_id, po_number, warehouse_id, receipt_date, quantity_received)."""
    return _out(await _guard(erp().goods_receipts(limit=limit, offset=offset, po_number=po_number, warehouse_id=warehouse_id)))


@mcp.tool
async def list_invoices(supplier_id: Supplier = None, po_number: Annotated[str | None, Field(max_length=40)] = None,
                        payment_status: Literal["paid", "open", "overdue"] | None = None, limit: Limit = 50, offset: Offset = 0) -> dict:
    """Factures (invoice_id, po_number, supplier_id, invoice_date, quantity_billed, unit_price_billed, amount, currency, due_date,
    payment_status, paid_date)."""
    return _out(await _guard(erp().invoices(limit=limit, offset=offset, supplier_id=supplier_id, po_number=po_number,
                                            payment_status=payment_status)))


@mcp.tool
async def get_invoice(po_number: Po) -> dict:
    """Factures d'une commande (écart quantité/prix facturés vs commandés : comparer avec la commande)."""
    return _out(await _guard(erp().invoices(limit=20, po_number=po_number)))


@mcp.tool
async def get_supplier_prices(supplier_id: Annotated[str, Field(description="ex. SUP-001", min_length=2, max_length=40)],
                              limit: Limit = 100, offset: Offset = 0) -> dict:
    """Liste de prix en vigueur d'un fournisseur (contract_id, validité, product_id, price, currency)."""
    return _out(await _guard(erp().price_list(supplier_id, limit=limit, offset=offset)))


if __name__ == "__main__":
    serve(mcp, 8006)
