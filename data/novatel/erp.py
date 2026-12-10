"""Données de l'ERP simulé : commandes (avec ETA courante), expéditions, réceptions, factures, listes de prix.

Mêmes identifiants que PostgreSQL (`po_number`, `product_id`, `supplier_id`...). Vocabulaire volontairement différent d'un vrai ERP :
l'ERP ne connaît pas le statut `delayed` (il le calcule avec `late_days`) ; il porte l'ETA *révisée* des commandes ouvertes.
Les écarts avec PostgreSQL ne viennent que de règles explicites ou d'anomalies journalisées.
"""
import numpy as np
import pandas as pd

from data.novatel.config import AS_OF_DATE, module_rng

ETA_ANOMALY_RATE = 0.05
RECEIPT_SHORT_RATE = 0.02
INVOICE_PRICE_ANOMALY_RATE = 0.015
PRICE_LIST_ANOMALY_RATE = 0.03
CARRIERS = ["TransLog", "EuroFret", "RapidCargo", "NordExpress"]
AS_OF = np.datetime64(AS_OF_DATE, "D")


def _iso(arr: np.ndarray) -> np.ndarray:
    """datetime64[D] -> chaînes ISO (None pour NaT)."""
    out = np.datetime_as_string(arr, unit="D").astype(object)
    out[np.isnat(arr)] = None
    return out


def _dates(series: pd.Series) -> np.ndarray:
    return np.array(series.tolist(), dtype="datetime64[D]")


def build_erp(seed: int, t: dict[str, pd.DataFrame]) -> tuple[dict[str, pd.DataFrame], list[dict]]:
    rng = module_rng(seed, "erp")
    o, prod, sup = t["orders"].reset_index(drop=True), t["products"].set_index("product_id"), t["suppliers"].set_index("supplier_id")
    n, anomalies = len(o), []
    od, exp, act = _dates(o.order_date), _dates(o.expected_delivery), _dates(o.actual_delivery)
    status = o.status.to_numpy()
    open_, closed = np.isin(status, ["pending", "shipped"]), np.isin(status, ["delivered", "delayed"])
    overdue = open_ & (exp < AS_OF)

    # --- commandes : l'ETA des commandes ouvertes est révisée quand le délai initial est dépassé
    eta = exp.copy()
    eta[overdue] = AS_OF + rng.integers(2, 22, overdue.sum()).astype("timedelta64[D]")
    shifted = open_ & ~overdue & (rng.random(n) < ETA_ANOMALY_RATE)
    eta[shifted] = exp[shifted] + rng.integers(3, 16, shifted.sum()).astype("timedelta64[D]")
    eta[status == "cancelled"] = np.datetime64("NaT")
    for i in np.flatnonzero(shifted):
        anomalies.append({"type": "eta_mismatch", "po_number": o.po_number[i], "pg_expected_delivery": str(exp[i]), "erp_eta": str(eta[i])})
    late_days = np.where(closed, (act - exp).astype("timedelta64[D]").astype(float), np.nan)
    pos = pd.DataFrame({
        "po_number": o.po_number, "supplier_id": o.supplier_id, "product_id": o.product_id, "quantity": o.quantity,
        "unit_price": o.unit_price, "currency": o.currency, "order_date": _iso(od), "expected_delivery": _iso(exp), "eta": _iso(eta),
        "status": np.where(status == "delayed", "delivered", status), "late_days": late_days, "warehouse_id": o.warehouse_id,
        "contract_id": o.contract_id})

    # --- expéditions : une par commande expédiée ou livrée
    ship = status != "pending"
    ship &= status != "cancelled"
    lead = o.product_id.map(prod.lead_time_days).to_numpy()
    shipped_date = od + np.ceil(lead * 0.3).astype(int).astype("timedelta64[D]")
    s = o[ship]
    shipments = pd.DataFrame({
        "shipment_id": "SHP-" + s.po_number.str[3:], "po_number": s.po_number, "carrier": rng.choice(CARRIERS, len(s)),
        "tracking_number": [f"TRK-{v:08d}" for v in rng.integers(0, 10**8, len(s))], "shipped_date": _iso(shipped_date[ship]),
        "eta": _iso(eta[ship]), "delivered_date": _iso(np.where(closed, act, np.datetime64("NaT"))[ship]),
        "status": np.where(closed[ship], "delivered", "in_transit")})

    # --- réceptions : une par commande livrée ; quelques livraisons partielles (anomalie journalisée)
    r = o[closed].reset_index(drop=True)
    qty = r.quantity.to_numpy().copy()
    short = (qty >= 2) & (rng.random(len(r)) < RECEIPT_SHORT_RATE)
    qty[short] = np.clip(np.round(qty[short] * rng.uniform(0.7, 0.95, short.sum())), 1, qty[short] - 1).astype(int)
    for i in np.flatnonzero(short):
        anomalies.append({"type": "receipt_short", "po_number": r.po_number[i], "ordered": int(r.quantity[i]), "received": int(qty[i])})
    receipts = pd.DataFrame({"receipt_id": "GR-" + r.po_number.str[3:], "po_number": r.po_number, "warehouse_id": r.warehouse_id,
                             "receipt_date": _iso(_dates(r.actual_delivery)), "quantity_received": qty})

    # --- factures : émises 0 à 15 jours après réception (pas encore émises si cela dépasse la date de référence)
    rd = _dates(r.actual_delivery)
    inv_date = rd + rng.integers(0, 16, len(r)).astype("timedelta64[D]")
    has_inv = inv_date <= AS_OF
    billed_qty = np.where(short & (rng.random(len(r)) < 0.7), r.quantity.to_numpy(), qty)  # le fournisseur facture souvent le commandé
    price = r.unit_price.to_numpy().copy()
    bad_price = rng.random(len(r)) < INVOICE_PRICE_ANOMALY_RATE
    price = np.where(bad_price, (price * rng.uniform(1.05, 1.12, len(r))).round(2), price)
    terms = r.supplier_id.map(sup.payment_terms_days).to_numpy().astype(int)
    due = inv_date + terms.astype("timedelta64[D]")
    paid = due + rng.integers(-10, 21, len(r)).astype("timedelta64[D]")
    is_paid = has_inv & (paid <= AS_OF)
    inv_status = np.where(is_paid, "paid", np.where(due < AS_OF, "overdue", "open"))
    keep = np.flatnonzero(has_inv)
    for i in keep:
        if billed_qty[i] != qty[i]:
            anomalies.append({"type": "invoice_qty_mismatch", "po_number": r.po_number[i],
                              "received": int(qty[i]), "billed": int(billed_qty[i])})
        if bad_price[i]:
            anomalies.append({"type": "invoice_price_mismatch", "po_number": r.po_number[i], "order_price": float(r.unit_price[i]),
                              "billed_price": float(price[i])})
    k = r.iloc[keep]
    invoices = pd.DataFrame({
        "invoice_id": "INV-" + k.po_number.str[3:], "po_number": k.po_number, "supplier_id": k.supplier_id,
        "invoice_date": _iso(inv_date[keep]),
        "quantity_billed": billed_qty[keep], "unit_price_billed": price[keep], "amount": (billed_qty[keep] * price[keep]).round(2),
        "currency": "EUR", "due_date": _iso(due[keep]), "payment_status": inv_status[keep],
        "paid_date": _iso(np.where(is_paid, paid, np.datetime64("NaT"))[keep])})

    # --- listes de prix : prix en vigueur à la date de référence (contrat actif) ; quelques écarts journalisés
    c = t["contracts"]
    active = c[(c.status == "active") & (c.start_date <= AS_OF_DATE) & (c.end_date >= AS_OF_DATE)]
    pl = t["contract_items"].merge(active[["contract_id", "supplier_id", "start_date", "end_date"]], on="contract_id")
    drift = rng.random(len(pl)) < PRICE_LIST_ANOMALY_RATE
    list_price = pl.negotiated_price.to_numpy()
    erp_price = np.where(drift, (list_price * rng.uniform(1.05, 1.15, len(pl))).round(2), list_price)
    for i in np.flatnonzero(drift):
        anomalies.append({"type": "price_list_mismatch", "supplier_id": pl.supplier_id[i], "product_id": pl.product_id[i],
                          "contract_price": float(pl.negotiated_price[i]), "erp_price": float(erp_price[i])})
    price_lists = pd.DataFrame({"supplier_id": pl.supplier_id, "contract_id": pl.contract_id, "product_id": pl.product_id,
                                "price": erp_price,
                                "currency": "EUR", "valid_from": pl.start_date.astype(str), "valid_to": pl.end_date.astype(str)})
    return {"purchase_orders": pos, "shipments": shipments, "goods_receipts": receipts, "invoices": invoices,
            "price_lists": price_lists}, anomalies
