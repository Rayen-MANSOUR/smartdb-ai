"""Flux commerciaux NovaTel : contrats, prix, demande, commandes, stock avec bilan réconcilié.

Cohérence par construction : le stock actuel de chaque couple (produit, entrepôt) est calculé comme
stock d'ouverture + réceptions − consommation sur les 12 derniers mois (voir `stock_balance`).
"""
from datetime import date, timedelta

import numpy as np
import pandas as pd

from data.novatel.config import AS_OF_DATE, Scale, module_rng

HISTORY_START = date(2024, 1, 1)
WINDOW_START = AS_OF_DATE - timedelta(days=365)  # fenêtre du bilan de stock : [2025-12-01, 2026-12-01]
GROWTH = {2024: 1.0, 2025: 1.08, 2026: 1.15}
FORECAST_GROWTH = 1.25
CANCEL_RATE = 0.03
PRICE_ANOMALY_RATE = 0.03
LATE_THRESHOLD_DAYS = 5  # une livraison est « delayed » au-delà de 5 jours de retard
C1 = (date(2023, 7, 1), date(2025, 6, 30))
C2 = (date(2025, 7, 1), date(2027, 12, 31))
C2_TERMINATED_END = date(2026, 6, 30)
INCOTERMS = ["DAP", "DDP", "FCA", "EXW"]
SEASON = 1 + .25 * np.sin(np.arange(12) / 12 * 2 * np.pi)


def history_months() -> list[str]:
    return [f"{y}-{m:02d}" for y in GROWTH for m in range(1, 13) if date(y, m, 1) < AS_OF_DATE]


def build_contracts(sup: pd.DataFrame, prod: pd.DataFrame, seed: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    rng = module_rng(seed, "contracts")
    contracts, items, k = [], [], 0
    for sid, active, base_lead in zip(sup.supplier_id, sup.active, sup._base_lead_days, strict=True):
        mine = prod[prod.supplier_id == sid]
        sla = int(np.clip(base_lead * rng.uniform(1.0, 1.3), 14, 75))
        price = (mine.unit_cost.to_numpy() * rng.uniform(0.88, 0.98, len(mine))).round(2)
        for window, status in [(C1, "expired"), (C2, "active" if active else "terminated")]:
            start, end = window
            if status == "terminated":
                end = C2_TERMINATED_END
            k += 1
            cid = f"CTR-{start.year}-{k:03d}"
            contracts.append({
                "contract_id": cid, "supplier_id": sid, "start_date": start, "end_date": end,
                "sla_delivery_days": sla, "late_penalty_pct_per_week": round(float(rng.choice([0.5, 1.0, 1.5, 2.0])), 2),
                "penalty_cap_pct": float(rng.choice([5.0, 10.0, 15.0])),
                "min_order_value": float(rng.choice([2000, 5000, 10000])), "incoterm": str(rng.choice(INCOTERMS)),
                "status": status, "doc_id": f"DOC-{cid}"})
            for pid, p in zip(mine.product_id, price, strict=True):
                items.append({"contract_id": cid, "product_id": pid, "negotiated_price": max(0.01, float(p)),
                              "min_qty": int(rng.choice([1, 5, 10, 50])), "valid_from": start, "valid_to": end})
            price = (price * rng.uniform(0.97, 1.04, len(mine))).round(2)  # le contrat suivant ajuste les prix
    return pd.DataFrame(contracts), pd.DataFrame(items)


def pick_at_risk(rng: np.random.Generator, prod: pd.DataFrame, contracts: pd.DataFrame, n_risk: int) -> np.ndarray:
    """Produits à risque de rupture. La moitié est choisie parmi ceux dont le délai d'approvisionnement dépasse le SLA du
    contrat de leur fournisseur (cause réaliste de rupture, et cas d'école pour le scénario S1) ; le reste est tiré au hasard."""
    sla = contracts.drop_duplicates("supplier_id").set_index("supplier_id").sla_delivery_days
    late = np.flatnonzero(prod.lead_time_days.to_numpy() > prod.supplier_id.map(sla).to_numpy())
    chosen = list(rng.choice(late, min(len(late), -(-n_risk // 2)), replace=False)) if len(late) else []
    rest = np.setdiff1d(np.arange(len(prod)), chosen)
    chosen += list(rng.choice(rest, n_risk - len(chosen), replace=False))
    flags = np.zeros(len(prod), dtype=bool)
    flags[chosen] = True
    return flags


def build_demand(scale: Scale, seed: int, prod: pd.DataFrame, wh: pd.DataFrame, contracts: pd.DataFrame) -> dict:
    """Demande mensuelle par produit, répartition par entrepôt, produits à risque."""
    rng = module_rng(seed, "demand")
    n_p, n_w = len(prod), len(wh)
    base = rng.lognormal(3, .7, n_p)  # demande mensuelle moyenne
    at_risk = pick_at_risk(rng, prod, contracts, max(1, int(n_p * .06)))
    months = history_months()
    cons = np.stack([rng.poisson(base * SEASON[int(m[5:]) - 1] * GROWTH[int(m[:4])]) for m in months], axis=1)
    forecast = np.stack([np.round(base * SEASON[m] * FORECAST_GROWTH * rng.uniform(0.9, 1.1, n_p)).astype(int) for m in range(12)], axis=1)
    cap = wh.capacity.to_numpy(dtype=float)
    shares = rng.dirichlet(cap / cap.sum() * 8, size=n_p)
    shares = shares / shares.sum(axis=1, keepdims=True)
    in_window = np.array([date(int(m[:4]), int(m[5:]), 1) >= WINDOW_START for m in months])
    cons_wh = np.zeros((n_p, n_w), dtype=np.int64)
    for j in np.flatnonzero(in_window):
        cons_wh += rng.multinomial(cons[:, j], shares)
    return {"base": base, "at_risk": at_risk, "months": months, "cons": cons, "forecast": forecast, "shares": shares, "cons_wh": cons_wh}


def build_orders(scale: Scale, seed: int, sup: pd.DataFrame, prod: pd.DataFrame, wh: pd.DataFrame,
                 contracts: pd.DataFrame, items: pd.DataFrame, d: dict) -> tuple[pd.DataFrame, list[dict]]:
    rng = module_rng(seed, "orders")
    n, n_p = scale.orders, len(prod)
    weights = d["base"] * np.where(d["at_risk"], 0.3, 1.0)  # les produits à risque sont moins réapprovisionnés
    p_idx = np.repeat(np.arange(n_p), rng.multinomial(n, weights / weights.sum()))
    rng.shuffle(p_idx)
    pid = prod.product_id.to_numpy()[p_idx]
    sid = prod.supplier_id.to_numpy()[p_idx]

    # Dates et contrat applicable (un fournisseur résilié ne reçoit plus de commandes après la résiliation).
    n_days = (AS_OF_DATE - HISTORY_START).days
    start = np.datetime64(HISTORY_START, "D")
    od = start + rng.integers(0, n_days, n).astype("timedelta64[D]")
    c = contracts.sort_values("start_date").groupby("supplier_id")
    first, last = c.nth(0).set_index("supplier_id"), c.nth(1).set_index("supplier_id")
    c1_end = np.array(first.end_date.reindex(sid).to_numpy(), dtype="datetime64[D]")
    c2_end = np.array(last.end_date.reindex(sid).to_numpy(), dtype="datetime64[D]")
    too_late = od > c2_end
    span = (c2_end - start).astype(np.int64)
    od = np.where(too_late, start + ((od - start).astype(np.int64) % np.maximum(span, 1)).astype("timedelta64[D]"), od)
    contract_id = np.where(od <= c1_end, first.contract_id.reindex(sid).to_numpy(), last.contract_id.reindex(sid).to_numpy())

    # Quantités : le réapprovisionnement couvre environ 95 % de la consommation de la période.
    cons_total = d["cons"].sum(axis=1)
    expected_orders = n * d["base"] / d["base"].sum()
    avg_qty = 0.95 * cons_total / np.maximum(expected_orders, 1e-9)
    qty = np.maximum(1, np.round(avg_qty[p_idx] * rng.uniform(0.6, 1.4, n))).astype(int)

    # Prix : prix négocié du contrat ±3 %, avec quelques écarts injectés (journal des anomalies).
    neg = items.set_index(["contract_id", "product_id"]).negotiated_price
    contract_price = neg.reindex(pd.MultiIndex.from_arrays([contract_id, pid])).to_numpy()
    price = contract_price * rng.uniform(0.97, 1.03, n)
    anomalous = rng.random(n) < PRICE_ANOMALY_RATE
    price = np.where(anomalous, contract_price * rng.uniform(1.08, 1.20, n), price).round(2)

    # Livraison : fiabilité propre à chaque fournisseur.
    lead = prod.lead_time_days.to_numpy()[p_idx]
    expected = od + lead.astype("timedelta64[D]")
    ontime = sup.set_index("supplier_id")._ontime_rate.reindex(sid).to_numpy()
    late = rng.random(n) > ontime
    delay = np.where(late, rng.choice([2, 4, 7, 10, 15, 25, 40], n, p=[.1, .1, .2, .2, .2, .15, .05]), rng.choice([0, 0, 0, 1, 2], n))
    actual = expected + delay.astype("timedelta64[D]")
    cancelled = rng.random(n) < CANCEL_RATE
    as_of = np.datetime64(AS_OF_DATE, "D")
    closed = (~cancelled) & (actual <= as_of)
    shipped = od + np.ceil(lead * 0.3).astype(int).astype("timedelta64[D]") <= as_of
    status = np.where(cancelled, "cancelled", np.where(closed, np.where(delay > LATE_THRESHOLD_DAYS, "delayed", "delivered"),
                                                      np.where(shipped, "shipped", "pending")))
    actual_out = np.where(closed, actual, np.datetime64("NaT"))

    # Entrepôt de livraison : même répartition que la consommation du produit.
    cs = d["shares"][p_idx].cumsum(axis=1)
    w_idx = np.minimum((rng.random(n)[:, None] > cs).sum(axis=1), len(wh) - 1)

    df = pd.DataFrame({
        "product_id": pid, "supplier_id": sid, "order_date": od, "quantity": qty, "unit_price": price, "status": status,
        "expected_delivery": expected, "actual_delivery": actual_out, "contract_id": contract_id,
        "warehouse_id": wh.warehouse_id.to_numpy()[w_idx], "currency": "EUR", "_contract_price": contract_price,
        "_anomalous": anomalous}).sort_values("order_date", kind="stable").reset_index(drop=True)
    df.insert(0, "order_id", np.arange(n))
    df["po_number"] = [f"PO-{d_.year}-{i:06d}" for i, d_ in zip(df.order_id, df.order_date.dt.date, strict=True)]
    for col in ["order_date", "expected_delivery", "actual_delivery"]:
        df[col] = pd.Series(df[col].to_numpy(dtype="datetime64[D]").astype(object), dtype=object)
    bad = df[df._anomalous]
    anomalies = [{"type": "price_off_contract", "order_id": int(oid), "po_number": po,
                  "contract_price": round(float(cp), 2), "unit_price": float(up)}
                 for oid, po, cp, up in zip(bad.order_id, bad.po_number, bad._contract_price, bad.unit_price, strict=True)]
    return df, anomalies


def build_inventory(seed: int, prod: pd.DataFrame, wh: pd.DataFrame, orders: pd.DataFrame, d: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Stock actuel + bilan : ouverture + réceptions − consommation = stock actuel (fenêtre de 12 mois)."""
    rng = module_rng(seed, "inventory")
    n_p, n_w = len(prod), len(wh)
    pos_p = {p: i for i, p in enumerate(prod.product_id)}
    pos_w = {w: i for i, w in enumerate(wh.warehouse_id)}
    recv = np.zeros((n_p, n_w), dtype=np.int64)
    got = orders[orders.status.isin(["delivered", "delayed"])]
    got = got[got.actual_delivery.map(lambda x: WINDOW_START <= x <= AS_OF_DATE)]
    np.add.at(recv, (got.product_id.map(pos_p).to_numpy(), got.warehouse_id.map(pos_w).to_numpy()), got.quantity.to_numpy())

    dem = d["base"][:, None] * d["shares"]  # demande mensuelle par couple (produit, entrepôt)
    safety = np.ceil(1.5 * dem).astype(int)
    at_risk = d["at_risk"][:, None]
    cover = np.where(at_risk, rng.uniform(0.1, 0.4, (n_p, n_w)), rng.uniform(2.5, 5.0, (n_p, n_w)))
    target = np.round(dem * cover).astype(int)
    target = np.where(at_risk, np.minimum(target, safety - 1), np.maximum(target, safety + 1))  # à risque : toujours sous le seuil
    target = np.maximum(target, 0)
    opening = np.maximum(0, target - recv + d["cons_wh"])
    closing = opening + recv - d["cons_wh"]
    lead = prod.lead_time_days.to_numpy()[:, None]

    grid_p, grid_w = np.meshgrid(np.arange(n_p), np.arange(n_w), indexing="ij")
    f = lambda m: m.ravel()  # noqa: E731
    inv = pd.DataFrame({
        "product_id": prod.product_id.to_numpy()[f(grid_p)], "warehouse_id": wh.warehouse_id.to_numpy()[f(grid_w)],
        "quantity": f(closing), "safety_stock": f(safety), "updated_at": AS_OF_DATE,
        "reserved_quantity": f((closing * rng.uniform(0, 0.1, (n_p, n_w))).astype(int)),
        "reorder_point": f(safety + np.ceil(lead / 30 * dem).astype(int))})
    balance = pd.DataFrame({
        "product_id": inv.product_id, "warehouse_id": inv.warehouse_id, "opening": f(opening), "receipts": f(recv),
        "consumption": f(d["cons_wh"]), "closing": f(closing)})
    return inv, balance


def build_commerce(scale: Scale, seed: int, ref: dict[str, pd.DataFrame]) -> tuple[dict[str, pd.DataFrame], dict]:
    sup, wh, prod = ref["suppliers"].copy(), ref["warehouses"], ref["products"]
    contracts, items = build_contracts(sup, prod, seed)
    d = build_demand(scale, seed, prod, wh, contracts)
    orders, anomalies = build_orders(scale, seed, sup, prod, wh, contracts, items, d)
    inventory, balance = build_inventory(seed, prod, wh, orders, d)

    # Fiabilité fournisseur = taux de livraisons dans les délais réellement observé (+ léger bruit de mesure).
    closed = orders[orders.status.isin(["delivered", "delayed"])]
    observed = closed.assign(ok=closed.status.eq("delivered")).groupby("supplier_id").ok.mean()
    rng = module_rng(seed, "reliability")
    score = observed.reindex(sup.supplier_id).fillna(sup.set_index("supplier_id")._ontime_rate).to_numpy()
    sup["reliability_score"] = np.clip(score + rng.normal(0, 0.01, len(sup)), 0.5, 0.99).round(2)

    months = d["months"]
    cons_long = pd.DataFrame({"product_id": np.tile(prod.product_id, len(months)), "month": np.repeat(months, len(prod)),
                              "quantity": d["cons"].T.ravel()})
    fc_months = [f"2027-{m:02d}" for m in range(1, 13)]
    forecast = pd.DataFrame({"product_id": np.tile(prod.product_id, 12), "month": np.repeat(fc_months, len(prod)),
                             "forecast_quantity": d["forecast"].T.ravel()})
    safety = inventory.groupby("product_id", sort=False).safety_stock.sum().reset_index()
    tables = {"suppliers": sup, "contracts": contracts, "contract_items": items, "orders": orders, "inventory": inventory}
    artifacts = {"stock_balance": balance, "consumption": cons_long, "demand_forecast_2027": forecast, "safety_stock": safety,
                 "anomalies": anomalies, "base_demand": d["base"]}
    return tables, artifacts
