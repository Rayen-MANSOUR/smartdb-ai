"""Fichiers du datalake MinIO : exports V1 (mêmes noms et colonnes) + nouveaux fichiers Parquet / Excel.

Tous les fichiers dérivent du même noyau de données que PostgreSQL : aucune valeur n'est tirée indépendamment.
"""
import hashlib
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

from data.novatel.commerce import SEASON, history_months
from data.novatel.config import AS_OF_DATE, Scale, module_rng

FIXED_TIME = pd.Timestamp("2026-12-01").to_pydatetime()
ALARM_CODES = [f"ALM-{i:03d}" for i in range(1, 13)]
ALARM_SEVERITY = ["info", "minor", "major", "critical"]
PRE_HISTORY_GROWTH = {2022: 0.85, 2023: 0.92}
BURST_HOURS = 72  # les alarmes précèdent une panne terrain de 72 h au plus


def quarters() -> list[tuple[str, pd.Timestamp, pd.Timestamp]]:
    out = []
    for y in (2024, 2025, 2026):
        for q in range(1, 5):
            start = pd.Timestamp(y, 3 * q - 2, 1)
            end = start + pd.offsets.QuarterEnd(0)
            if end.date() < AS_OF_DATE:  # seulement les trimestres terminés
                out.append((f"{y}Q{q}", start, end))
    return out


def consumption_history(seed: int, tables: dict, art: dict) -> pd.DataFrame:
    """2022-2026 : approvisionnement (source `supply`) + pièces de maintenance (source `maintenance`, à partir de 2024)."""
    rng = module_rng(seed, "history")
    prod = tables["products"]
    base = art["base_demand"]
    rows = []
    for y, g in PRE_HISTORY_GROWTH.items():
        for m in range(1, 13):
            q = rng.poisson(base * SEASON[m - 1] * g)
            rows.append(pd.DataFrame({"product_id": prod.product_id, "month": f"{y}-{m:02d}", "quantity": q, "source": "supply"}))
    supply = art["consumption"].assign(source="supply")
    wo = tables["work_orders"]
    wo = wo[wo.status != "planned"][["wo_id", "opened_date"]]
    parts = tables["work_order_parts"].merge(wo, on="wo_id")
    parts["month"] = pd.to_datetime(parts.opened_date).dt.strftime("%Y-%m")
    maint = parts.groupby(["product_id", "month"], as_index=False).quantity.sum().assign(source="maintenance")
    out = pd.concat([*rows, supply, maint], ignore_index=True)
    return out.sort_values(["month", "source", "product_id"], kind="stable").reset_index(drop=True)


def forecast_v2(art: dict) -> pd.DataFrame:
    f = art["demand_forecast_2027"]
    return f.assign(model_version="v2.1", lower=np.floor(f.forecast_quantity * 0.85).astype(int),
                    upper=np.ceil(f.forecast_quantity * 1.15).astype(int))


def price_history(tables: dict) -> pd.DataFrame:
    """Prix négocié en vigueur chaque mois (contrat valide au 1er du mois). Absent si aucun contrat n'est valide."""
    items, contracts = tables["contract_items"], tables["contracts"]
    months = pd.DataFrame({"month": history_months()})
    months["_start"] = pd.to_datetime(months.month + "-01").dt.date
    m = items.merge(contracts[["contract_id", "supplier_id"]], on="contract_id").merge(months, how="cross")
    m = m[(m.valid_from <= m._start) & (m._start <= m.valid_to)]
    return m[["product_id", "supplier_id", "month", "negotiated_price"]].rename(columns={"negotiated_price": "price"}) \
        .sort_values(["month", "product_id"]).reset_index(drop=True)


def supplier_scorecards(tables: dict) -> dict[str, pd.DataFrame]:
    o, inc, prod = tables["orders"], tables["incidents"], tables["products"]
    done = o[o.status.isin(["delivered", "delayed"])].copy()
    done["_d"] = pd.to_datetime(done.actual_delivery)
    supplier_of = prod.set_index("product_id").supplier_id
    defects = inc[inc.incident_type == "quality_defect"].assign(supplier_id=lambda d: d.product_id.map(supplier_of))
    defects["_d"] = pd.to_datetime(defects.incident_date)
    out = {}
    for label, start, end in quarters():
        d = done[(done._d >= start) & (done._d <= end)]
        g = d.groupby("supplier_id").agg(deliveries=("order_id", "size"), on_time_rate=("status", lambda s: (s == "delivered").mean()))
        nd = defects[(defects._d >= start) & (defects._d <= end)].groupby("supplier_id").size()
        g["defects"] = nd.reindex(g.index, fill_value=0)
        g["quality_score"] = (1 - np.minimum(1, 5 * g.defects / g.deliveries)).round(3)
        g["on_time_rate"] = g.on_time_rate.round(3)
        g["overall_score"] = (0.6 * g.on_time_rate + 0.4 * g.quality_score).round(3)
        g = g.reset_index()
        g.insert(1, "quarter", label)
        out[f"procurement/supplier_scorecard_{label}.xlsx"] = g[["supplier_id", "quarter", "deliveries", "on_time_rate", "defects",
                                                                  "quality_score", "overall_score"]]
    return out


def network_alarms(scale: Scale, seed: int, tables: dict) -> pd.DataFrame:
    rng = module_rng(seed, "alarms")
    a, w = tables["assets"], tables["work_orders"]
    live = a[a.status == "in_service"].reset_index(drop=True)
    as_of = np.datetime64(AS_OF_DATE, "D").astype("datetime64[s]")
    n_burst_total = int(scale.alarms * 0.2)

    # Alarmes de fond : réparties sur toute la vie de l'équipement.
    n_bg = scale.alarms - n_burst_total
    i = rng.integers(0, len(live), n_bg)
    lo = np.maximum(live.install_date.to_numpy(dtype="datetime64[s]")[i], np.datetime64("2024-01-01", "s"))
    ts_bg = lo + (rng.random(n_bg) * (as_of - lo).astype(np.int64)).astype(np.int64).astype("timedelta64[s]")
    sev_bg = rng.choice(ALARM_SEVERITY, n_bg, p=[.45, .35, .15, .05])
    bg = pd.DataFrame({"asset_id": live.asset_id.to_numpy()[i], "ts": ts_bg, "severity": sev_bg})

    # Rafales : quelques heures avant chaque panne corrective, sur l'équipement concerné.
    corr = w[(w.kind == "corrective") & (w.status != "planned")]
    per = rng.poisson(max(1, n_burst_total / max(len(corr), 1)), len(corr)).clip(min=1)
    rep = np.repeat(np.arange(len(corr)), per)
    opened = pd.to_datetime(corr.opened_date).to_numpy(dtype="datetime64[s]")[rep]
    inst = pd.to_datetime(corr.asset_id.map(a.set_index("asset_id").install_date)).to_numpy(dtype="datetime64[s]")[rep]
    ts_b = np.maximum(opened - (rng.random(len(rep)) * BURST_HOURS * 3600).astype(np.int64).astype("timedelta64[s]"), inst)
    burst = pd.DataFrame({"asset_id": corr.asset_id.to_numpy()[rep], "ts": ts_b,
                          "severity": rng.choice(ALARM_SEVERITY, len(rep), p=[.05, .25, .45, .25])})

    df = pd.concat([bg, burst], ignore_index=True)
    df["site_id"] = df.asset_id.map(a.set_index("asset_id").site_id)
    df["code"] = rng.choice(ALARM_CODES, len(df))
    df = df.sort_values(["ts", "asset_id"], kind="stable").reset_index(drop=True)
    df.insert(0, "alarm_id", [f"ALM-{k:08d}" for k in range(len(df))])
    df["ts"] = df.ts.astype("datetime64[s]")
    return df[["alarm_id", "asset_id", "site_id", "ts", "severity", "code"]]


def build_files(scale: Scale, seed: int, tables: dict, art: dict) -> dict[str, pd.DataFrame]:
    cons = art["consumption"]
    files = {f"supply_chain/consumption_{y}.csv": cons[cons.month.str.startswith(str(y))].reset_index(drop=True)
             for y in (2024, 2025, 2026)}
    files["supply_chain/demand_forecast_2027.xlsx"] = art["demand_forecast_2027"]
    files["supply_chain/safety_stock.xlsx"] = art["safety_stock"]
    files["supply_chain/consumption_history.parquet"] = consumption_history(seed, tables, art)
    files["supply_chain/demand_forecast_v2.parquet"] = forecast_v2(art)
    files["procurement/price_history.parquet"] = price_history(tables)
    files.update(supplier_scorecards(tables))
    files["maintenance/network_alarms.parquet"] = network_alarms(scale, seed, tables)
    return files


def content_hash(df: pd.DataFrame) -> str:
    """Empreinte du contenu (indépendante du format : un xlsx contient des horodatages, pas le DataFrame)."""
    h = pd.util.hash_pandas_object(df.astype(str), index=False).to_numpy()
    return hashlib.sha256(h.tobytes() + ",".join(df.columns).encode()).hexdigest()


def write_files(files: dict[str, pd.DataFrame], out: Path) -> dict:
    manifest = {}
    con = duckdb.connect()
    for rel, df in files.items():
        path = out / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if rel.endswith(".csv"):
            df.to_csv(path, index=False, lineterminator="\n")
        elif rel.endswith(".xlsx"):
            sheet = "forecast" if "demand_forecast" in rel else "Sheet1"
            with pd.ExcelWriter(path, engine="openpyxl") as xw:
                df.to_excel(xw, index=False, sheet_name=sheet)
                xw.book.properties.created = xw.book.properties.modified = FIXED_TIME
        elif rel.endswith(".parquet"):
            con.register("df", df)
            con.execute(f"COPY df TO '{path.as_posix()}' (FORMAT parquet)")
            con.unregister("df")
        else:
            raise ValueError(rel)
        manifest[rel] = {"rows": len(df), "columns": list(df.columns), "content_sha256": content_hash(df)}
    return manifest
