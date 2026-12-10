"""Maintenance NovaTel : parc installé, interventions, pièces consommées, incidents, substitutions.

Les interventions *planifiées* (statut `planned`) sont les seuls événements postérieurs à la date de référence.
"""


import numpy as np
import pandas as pd

from data.novatel.config import AS_OF_DATE, Scale, module_rng

HISTORY_START = np.datetime64("2024-01-01", "D")
AS_OF = np.datetime64(AS_OF_DATE, "D")
FIRMWARE = {  # versions de firmware par famille
    "FAM-5G-RRU": ["3.2.1", "3.4.0", "3.5.2", "4.0.1"], "FAM-5G-AAU": ["2.8.0", "2.9.3", "3.1.0"],
    "FAM-5G-BBU": ["5.1.0", "5.2.4", "5.3.1"],
    "FAM-4G-RRU": ["3.0.2", "3.1.4", "3.3.0"], "FAM-4G-ENB": ["7.4.2", "7.6.0", "7.8.1"], "FAM-FIB-OLT": ["9.2.1", "9.3.0", "9.5.2"],
    "FAM-FIB-ONT": ["1.4.0", "1.5.1", "1.6.0"], "FAM-RTR-CORE": ["12.1.0", "12.3.4", "13.0.2"], "FAM-RTR-EDGE": ["10.2.0", "10.4.1"],
    "FAM-ANT-SEC": ["1.0.0", "1.1.0"], "FAM-ANT-MW": ["2.0.0", "2.1.3"], "FAM-FIB-CBL": ["1.0.0"]}
RISK_FACTOR = {"high": 1.8, "medium": 1.1, "low": 0.7}  # les fournisseurs à risque ont plus de pannes terrain
CORRECTIVE_SHARE = 0.6
PLANNED_SHARE = 0.05
FIELD_INCIDENT_RATE = 0.30
OTHER_INCIDENT_RATE = 0.05  # par rapport au nombre de commandes
SUB_CONDITIONS = {"full": ["Aucune condition particulière", "Compatibilité complète, vérification du firmware recommandée"],
                  "partial": ["Adaptateur de fixation requis", "Mise à jour firmware préalable requise",
                              "Limité aux sites sans contrainte de puissance"]}


def _d(arr: np.ndarray) -> np.ndarray:
    """datetime64[D] → tableau d'objets `date` (None pour NaT)."""
    return pd.Series(np.asarray(arr, dtype="datetime64[D]").astype(object), dtype=object).to_numpy()


def build_substitutions(seed: int, prod: pd.DataFrame) -> pd.DataFrame:
    rng = module_rng(seed, "substitutions")
    rows = []
    for _, grp in prod.groupby("family_code"):
        active = grp[grp.lifecycle_status == "active"]
        for r in grp.itertuples():
            needs = r.lifecycle_status != "active" or r.criticality == "A"
            if not (needs or rng.random() < 0.25):
                continue
            cands = active[active.product_id != r.product_id]
            if cands.empty:
                continue  # famille mono-référence : aucune substitution possible
            # on préfère un autre fournisseur (réduit la dépendance)
            other = cands[cands.supplier_id != r.supplier_id]
            pool = other if (not other.empty and rng.random() < 0.7) else cands
            for sub in pool.product_id.sample(n=min(len(pool), int(rng.integers(1, 3))), random_state=int(rng.integers(0, 2**31))):
                compat = "full" if rng.random() < 0.55 else "partial"
                validated = bool(rng.random() < (0.85 if needs else 0.6))
                rows.append({"product_id": r.product_id, "substitute_product_id": sub, "compatibility": compat,
                             "conditions": str(rng.choice(SUB_CONDITIONS[compat])), "validated": validated,
                             "valid_from": (np.datetime64("2023-01-01", "D") + int(rng.integers(0, 1400))).astype(object)})
    df = pd.DataFrame(rows)
    df.insert(0, "sub_id", [f"SUB-{i:03d}" for i in range(len(df))])
    df["doc_id"] = np.where(df.validated, "DOC-" + df.sub_id, None)
    return df


def build_assets(scale: Scale, seed: int, prod: pd.DataFrame, sites: pd.DataFrame) -> pd.DataFrame:
    rng = module_rng(seed, "assets")
    n = scale.assets
    inst = prod[prod.family_code != "FAM-FIB-CBL"].reset_index(drop=True)  # le câble est un consommable, pas un équipement suivi
    w = np.where(inst.criticality == "A", 1.5, 1.0) * np.where(inst.family_code.eq("FAM-FIB-ONT"), 3.0, 1.0)
    p = rng.choice(len(inst), n, p=w / w.sum())
    s = rng.integers(0, len(sites), n)
    commissioning = sites.commissioning_date.to_numpy(dtype="datetime64[D]")[s]
    span = np.maximum(1, (AS_OF - np.timedelta64(30, "D") - commissioning).astype(np.int64))
    install = commissioning + (rng.random(n) * span).astype(np.int64).astype("timedelta64[D]")
    fam_key = inst.family_code.to_numpy()[p]
    firmware = [str(rng.choice(FIRMWARE[k])) for k in fam_key]
    return pd.DataFrame({
        "asset_id": [f"AST-{i:06d}" for i in range(n)], "product_id": inst.product_id.to_numpy()[p],
        "site_id": sites.site_id.to_numpy()[s],
        "serial_number": [f"SN-{m}-{i:06d}" for i, m in enumerate(inst.mpn.to_numpy()[p])],
        "install_date": _d(install), "firmware_version": firmware,
        "status": rng.choice(["in_service", "spare", "retired"], n, p=[.85, .10, .05])})


def build_work_orders(scale: Scale, seed: int, prod: pd.DataFrame, sup: pd.DataFrame, assets: pd.DataFrame,
                      sites: pd.DataFrame, wh: pd.DataFrame, failure_codes: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    rng = module_rng(seed, "work_orders")
    live = assets[assets.status == "in_service"].reset_index(drop=True)
    n = scale.work_orders
    risk = live.product_id.map(prod.set_index("product_id").supplier_id).map(sup.set_index("supplier_id").risk_rating).map(RISK_FACTOR)
    a_idx = rng.choice(len(live), n, p=(risk / risk.sum()).to_numpy())
    a = live.iloc[a_idx].reset_index(drop=True)
    kind = np.where(rng.random(n) < CORRECTIVE_SHARE, "corrective", "preventive")
    planned = (kind == "preventive") & (rng.random(n) < PLANNED_SHARE / (1 - CORRECTIVE_SHARE))

    lo = np.maximum(a.install_date.to_numpy(dtype="datetime64[D]") + np.timedelta64(1, "D"), HISTORY_START)
    span = np.maximum(1, (AS_OF - lo).astype(np.int64))
    opened = lo + (rng.random(n) * span).astype(np.int64).astype("timedelta64[D]")
    opened = np.where(planned, AS_OF + rng.integers(1, 61, n).astype("timedelta64[D]"), opened)
    duration = np.where(kind == "corrective", rng.integers(0, 11, n), rng.integers(0, 4, n)).astype("timedelta64[D]")
    closed = opened + duration
    still_open = (~planned) & ((closed > AS_OF) | (rng.random(n) < 0.04))
    status = np.where(planned, "planned", np.where(still_open, "open", "closed"))
    closed_out = np.where(status == "closed", closed, np.datetime64("NaT"))

    fam_of = a.product_id.map(prod.set_index("product_id").family_code).to_numpy()
    codes = failure_codes.groupby("family_code").failure_code.apply(list).to_dict()
    fcode = [str(rng.choice(codes[f])) if k == "corrective" else None for f, k in zip(fam_of, kind, strict=True)]
    site_region = a.site_id.map(sites.set_index("site_id").region)
    df = pd.DataFrame({"asset_id": a.asset_id, "site_id": a.site_id, "kind": kind, "opened_date": opened, "closed_date": closed_out,
                       "failure_code": fcode, "status": status, "technician_team": "Équipe " + site_region.astype(str)})
    df = df.sort_values("opened_date", kind="stable").reset_index(drop=True)
    years = pd.to_datetime(df.opened_date).dt.year
    df.insert(0, "wo_id", [f"WO-{y}-{i:06d}" for i, y in enumerate(years)])
    for col in ["opened_date", "closed_date"]:
        df[col] = _d(df[col].to_numpy(dtype="datetime64[D]"))

    # Pièces : de la même famille que l'équipement, prélevées dans l'entrepôt de la région du site.
    by_family = prod.groupby("family_code").product_id.apply(list).to_dict()
    asset_prod = assets.set_index("asset_id").product_id
    region_wh = wh.drop_duplicates("region").set_index("region").warehouse_id.to_dict()
    central = wh[wh.kind == "central"].warehouse_id.iloc[0]
    site_reg = sites.set_index("site_id").region
    parts = []
    for wo, aid, sid, k, st in zip(df.wo_id, df.asset_id, df.site_id, df.kind, df.status, strict=True):
        if st == "planned" or (k == "preventive" and rng.random() > 0.3):
            continue
        base = asset_prod[aid]
        fam = prod.set_index("product_id").family_code[base]
        pool = by_family[fam]
        chosen = {base if rng.random() < 0.6 else str(rng.choice(pool))}
        if k == "corrective" and rng.random() < 0.3:
            chosen.add(str(rng.choice(pool)))
        whid = region_wh.get(site_reg[sid], central)
        parts += [{"wo_id": wo, "product_id": pid, "quantity": int(rng.integers(1, 4)), "warehouse_id": whid} for pid in sorted(chosen)]
    return df, pd.DataFrame(parts)


def build_incidents(scale: Scale, seed: int, prod: pd.DataFrame, wh: pd.DataFrame, orders: pd.DataFrame, assets: pd.DataFrame,
                    wos: pd.DataFrame, sites: pd.DataFrame) -> pd.DataFrame:
    rng = module_rng(seed, "incidents")
    rows = []
    asset_prod = assets.set_index("asset_id").product_id
    region_wh = wh.drop_duplicates("region").set_index("region").warehouse_id.to_dict()
    central = wh[wh.kind == "central"].warehouse_id.iloc[0]
    site_reg = sites.set_index("site_id").region

    # 1) Pannes terrain : un incident pour environ 30 % des interventions correctives.
    corr = wos[(wos.kind == "corrective") & (wos.status != "planned")]
    for r in corr.sample(frac=FIELD_INCIDENT_RATE, random_state=int(rng.integers(0, 2**31))).itertuples():
        sev = str(rng.choice(["low", "medium", "high", "critical"], p=[.25, .4, .25, .1]))
        rows.append({"product_id": asset_prod[r.asset_id], "warehouse_id": region_wh.get(site_reg[r.site_id], central),
                     "incident_date": r.opened_date, "severity": sev, "incident_type": "field_failure",
                     "description": f"Panne terrain sur l'équipement {r.asset_id} (site {r.site_id}), intervention {r.wo_id}.",
                     "status": "closed" if r.status == "closed" else "open", "closed_date": r.closed_date,
                     "wo_id": r.wo_id, "asset_id": r.asset_id})

    # 2) Incidents logistiques : liés à de vraies commandes quand c'est pertinent.
    n_other = max(1, int(len(orders) * OTHER_INCIDENT_RATE))
    delayed = orders[orders.status == "delayed"]
    delivered = orders[orders.status.isin(["delivered", "delayed"])]
    for _ in range(n_other):
        t = rng.choice(["delivery_issue", "quality_defect", "stock_damage"], p=[.4, .35, .25])
        if t == "delivery_issue" and len(delayed):
            o = delayed.iloc[int(rng.integers(0, len(delayed)))]
            desc = f"Retard de livraison de la commande {o.po_number} ({o.supplier_id})."
            date_, pid, wid = o.actual_delivery, o.product_id, o.warehouse_id
        elif t == "quality_defect":
            o = delivered.iloc[int(rng.integers(0, len(delivered)))]
            desc = f"Défaut de qualité constaté à la réception de la commande {o.po_number}."
            date_, pid, wid = o.actual_delivery, o.product_id, o.warehouse_id
        else:
            t = "stock_damage"
            pid = prod.product_id.iloc[int(rng.integers(0, len(prod)))]
            wid = wh.warehouse_id.iloc[int(rng.integers(0, len(wh)))]
            date_ = (HISTORY_START + int(rng.integers(0, (AS_OF - HISTORY_START).astype(int)))).astype(object)
            desc = f"Articles endommagés lors du stockage dans l'entrepôt {wid}."
        sev = str(rng.choice(["low", "medium", "high", "critical"], p=[.5, .3, .15, .05]))
        d0 = np.datetime64(date_, "D")
        is_closed = (AS_OF - d0).astype(int) > 30 and rng.random() < 0.9
        closed = (d0 + int(rng.integers(1, 21))) if is_closed else None
        rows.append({"product_id": pid, "warehouse_id": wid, "incident_date": date_, "severity": sev, "incident_type": t,
                     "description": desc, "status": "closed" if is_closed else "open",
                     "closed_date": closed.astype(object) if closed is not None else None, "wo_id": None, "asset_id": None})
    df = pd.DataFrame(rows).sort_values("incident_date", kind="stable").reset_index(drop=True)
    df.insert(0, "incident_id", np.arange(len(df)))
    return df[["incident_id", "product_id", "warehouse_id", "incident_date", "severity", "description", "incident_type", "status",
               "closed_date", "wo_id", "asset_id"]]


def build_maintenance(scale: Scale, seed: int, ref: dict[str, pd.DataFrame], com: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    prod, sites, wh, sup = ref["products"], ref["sites"], ref["warehouses"], com["suppliers"]
    subs = build_substitutions(seed, prod)
    assets = build_assets(scale, seed, prod, sites)
    wos, parts = build_work_orders(scale, seed, prod, sup, assets, sites, wh, ref["failure_codes"])
    incidents = build_incidents(scale, seed, prod, wh, com["orders"], assets, wos, sites)
    return {"product_substitutions": subs, "assets": assets, "work_orders": wos, "work_order_parts": parts, "incidents": incidents}



