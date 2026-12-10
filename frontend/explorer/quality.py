"""Contrôle qualité vivant : confronte les sources réelles (PostgreSQL, ERP, MinIO) au manifest et aux anomalies de référence.

Distinction centrale : une anomalie *injectée* est listée dans ground_truth/anomalies.json (donnée métier volontairement
incohérente, à retrouver par les agents) ; une *erreur de génération* est un écart entre les sources et le manifest, qui
n'est expliqué par aucune anomalie injectée. Les contrôles ci-dessous ne modifient rien.
"""
import json
import math
from collections import Counter

from frontend.explorer import db, erp, sharepoint, storage
from frontend.explorer.settings import DATALAKE_BUCKET, SHAREPOINT_BUCKET, ExplorerError, data_dir

ANOMALY_LABELS = {
    "price_off_contract": "Commande payée à un prix différent du contrat (PG)",
    "receipt_short": "Réception inférieure à la quantité commandée (ERP)",
    "invoice_qty_mismatch": "Facture sur une quantité différente de la réception (ERP)",
    "invoice_price_mismatch": "Facture à un prix différent de la commande (ERP)",
    "eta_mismatch": "ETA de l'ERP différente de la livraison attendue de PostgreSQL",
    "price_list_mismatch": "Tarif ERP différent du prix contractuel",
    "supplier_name_variant": "Nom de fournisseur écrit autrement dans un document",
}


def load_reference() -> tuple[dict, list[dict]]:
    """(manifest de génération, anomalies injectées) lus dans NOVATEL_DATA_DIR."""
    d = data_dir()
    try:
        manifest = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
        anomalies = json.loads((d / "ground_truth" / "anomalies.json").read_text(encoding="utf-8"))
    except FileNotFoundError as e:
        raise ExplorerError(f"Données de référence absentes dans {d} (variable NOVATEL_DATA_DIR) : {e.filename}") from e
    return manifest, anomalies


def injected_summary(anomalies: list[dict]) -> list[dict]:
    c = Counter(a["type"] for a in anomalies)
    return [{"type": t, "description": ANOMALY_LABELS.get(t, t), "nombre": n} for t, n in sorted(c.items())]


def _res(check: str, ok: bool | None, detail: str) -> dict:
    return {"contrôle": check, "résultat": {True: "✅ OK", False: "❌ Écart", None: "⏭️ Non vérifié"}[ok], "détail": detail}


def check_counts(manifest: dict) -> list[dict]:
    """Volumes PostgreSQL, ERP et fichiers du datalake = volumes annoncés par le manifest de génération."""
    out = []
    try:
        counts = db.table_counts()
        pg_tables = {t: v for t, v in manifest["tables"].items() if t in counts}  # le manifest cite aussi des fichiers (consumption…)
        bad = {t: (counts[t], v["rows"]) for t, v in pg_tables.items() if counts[t] != v["rows"]}
        out.append(_res("PostgreSQL : lignes par table = manifest", not bad,
                        f"{len(pg_tables)} tables comparées" + (f" · écarts (réel, attendu) : {bad}" if bad else "")))
    except ExplorerError as e:
        out.append(_res("PostgreSQL : lignes par table = manifest", None, str(e)))
    try:
        totals = {t: erp.page(ep, {}, limit=1)["total"] for t, ep in (("purchase_orders", "purchase-orders"), ("shipments", "shipments"),
                                                                       ("goods_receipts", "goods-receipts"), ("invoices", "invoices"))}
        bad = {t: (n, manifest["erp"][t]) for t, n in totals.items() if n != manifest["erp"][t]}
        out.append(_res("ERP : volumes = manifest", not bad, f"{totals}" + (f" · écarts : {bad}" if bad else "")))
    except ExplorerError as e:
        out.append(_res("ERP : volumes = manifest", None, str(e)))
    try:
        keys = {o["key"]: o["size"] for o in storage.list_objects(DATALAKE_BUCKET)}
        missing = [k for k in manifest["files"] if k not in keys]
        found = len(manifest["files"]) - len(missing)
        out.append(_res("Datalake : fichiers du manifest présents dans MinIO", not missing,
                        f"{found}/{len(manifest['files'])} fichiers" + (f" · absents : {missing[:5]}" if missing else "")))
    except ExplorerError as e:
        out.append(_res("Datalake : fichiers du manifest présents dans MinIO", None, str(e)))
    try:
        docs, objs = sharepoint.load_manifest(), {o["key"] for o in storage.list_objects(SHAREPOINT_BUCKET)}
        missing = [d["path"] for d in docs if d["path"] not in objs]
        out.append(_res("SharePoint : documents du manifest présents dans MinIO", not missing,
                        f"{len(docs) - len(missing)}/{len(docs)} documents" + (f" · absents : {missing[:5]}" if missing else "")))
    except ExplorerError as e:
        out.append(_res("SharePoint : documents du manifest présents dans MinIO", None, str(e)))
    return out


def check_references() -> list[dict]:
    """Intégrité référentielle inter-sources : produits et fournisseurs cités par les documents et l'ERP existent dans PostgreSQL."""
    out = []
    try:
        products = set(db.run_select("SELECT product_id FROM products", 10**6)[0].product_id)
        suppliers = set(db.run_select("SELECT supplier_id FROM suppliers", 10**6)[0].supplier_id)
    except ExplorerError as e:
        return [_res("Références documents -> PostgreSQL", None, str(e))]
    try:
        unknown = Counter()
        for d in sharepoint.load_manifest():
            ent = d.get("entities") or {}
            for key, known in (("product_id", products), ("supplier_id", suppliers)):
                v = ent.get(key, [])
                unknown[key] += sum(1 for x in (v if isinstance(v, list) else [v]) if x not in known)
        n_bad = sum(unknown.values())
        out.append(_res("Documents SharePoint -> produits/fournisseurs PostgreSQL", not n_bad,
                        "tous les identifiants cités existent" if not n_bad else f"identifiants inconnus : {dict(unknown)}"))
    except ExplorerError as e:
        out.append(_res("Documents SharePoint -> produits/fournisseurs PostgreSQL", None, str(e)))
    try:
        pg_po = set(db.run_select("SELECT po_number FROM orders", 10**6)[0].po_number)
        erp_po, offset = set(), 0
        while True:
            p = erp.page("purchase-orders", {}, limit=500, offset=offset)
            erp_po |= {i["po_number"] for i in p["items"]}
            offset += 500
            if offset >= p["total"]:
                break
        diff = "" if erp_po == pg_po else f" · différence : {len(erp_po ^ pg_po)}"
        out.append(_res("ERP -> PostgreSQL : mêmes numéros de commande", erp_po == pg_po,
                        f"{len(erp_po)} commandes ERP, {len(pg_po)} PostgreSQL{diff}"))
    except ExplorerError as e:
        out.append(_res("ERP -> PostgreSQL : mêmes numéros de commande", None, str(e)))
    return out


def _first(items: list[dict]) -> dict | None:
    return items[0] if items else None


def _verify(a: dict) -> bool:
    """Retrouve une anomalie injectée dans les sources réelles (True = l'écart annoncé existe bien)."""
    t, po = a["type"], a.get("po_number")
    close = lambda x, y: x is not None and math.isclose(float(x), float(y), abs_tol=0.01)  # noqa: E731
    if t == "price_off_contract":
        df, _ = db.run_select(f"SELECT unit_price FROM orders WHERE po_number = {db.lit(po)}")
        return not df.empty and close(df.unit_price.iloc[0], a["unit_price"]) and not close(a["unit_price"], a["contract_price"])
    if t == "eta_mismatch":
        o = _first(erp.page("purchase-orders", {"po_number": po}, limit=1)["items"])
        df, _ = db.run_select(f"SELECT expected_delivery FROM orders WHERE po_number = {db.lit(po)}")
        return bool(o) and not df.empty and str(df.expected_delivery.iloc[0]) == a["pg_expected_delivery"] and o["eta"] == a["erp_eta"]
    if t == "receipt_short":
        qty = sum(i["quantity_received"] for i in erp.page("goods-receipts", {"po_number": po}, limit=500)["items"])
        o = _first(erp.page("purchase-orders", {"po_number": po}, limit=1)["items"])
        return bool(o) and qty == a["received"] and o["quantity"] == a["ordered"] and qty < o["quantity"]
    if t == "invoice_qty_mismatch":
        inv = _first(erp.page("invoices", {"po_number": po}, limit=1)["items"])
        return bool(inv) and inv["quantity_billed"] == a["billed"] and a["billed"] != a["received"]
    if t == "invoice_price_mismatch":
        inv = _first(erp.page("invoices", {"po_number": po}, limit=1)["items"])
        return bool(inv) and close(inv["unit_price_billed"], a["billed_price"]) and not close(a["billed_price"], a["order_price"])
    if t == "price_list_mismatch":
        items = erp.price_list(a["supplier_id"], limit=500)["items"]
        return any(i["product_id"] == a["product_id"] and close(i["price"], a["erp_price"]) for i in items) \
            and not close(a["erp_price"], a["contract_price"])
    if t == "supplier_name_variant":
        return any(d["doc_id"] == a["doc_id"] for d in sharepoint.load_manifest())
    return False


def check_injected(anomalies: list[dict], sample: int = 10) -> list[dict]:
    """Pour chaque type d'anomalie injectée, vérifie `sample` cas dans les sources réelles : l'écart annoncé existe-t-il vraiment ?"""
    out = []
    for t in sorted({a["type"] for a in anomalies}):
        cases = [a for a in anomalies if a["type"] == t][:sample]
        try:
            ok = sum(_verify(a) for a in cases)
            out.append(_res(f"Anomalie injectée « {t} » retrouvée dans les sources", ok == len(cases), f"{ok}/{len(cases)} cas vérifiés"))
        except (ExplorerError, KeyError) as e:
            out.append(_res(f"Anomalie injectée « {t} » retrouvée dans les sources", None, str(e)))
    return out
