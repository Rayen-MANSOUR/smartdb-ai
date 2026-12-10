"""Invariants du modèle de données (voir docs/data_model.md §6). Retourne la liste des violations."""
import pandas as pd

from data.novatel.config import AS_OF_DATE
from data.novatel.files import quarters


def validate_reference(t: dict[str, pd.DataFrame]) -> list[str]:
    errors: list[str] = []

    def unique(table: str, col: str) -> None:
        if t[table][col].duplicated().any():
            errors.append(f"{table}.{col} contient des doublons")

    def fk(table: str, col: str, ref_table: str, ref_col: str) -> None:
        missing = set(t[table][col].dropna()) - set(t[ref_table][ref_col])
        if missing:
            errors.append(f"{table}.{col} référence des valeurs absentes de {ref_table}.{ref_col}: {sorted(missing)[:3]}")

    for table, col in [("product_families", "family_code"), ("failure_codes", "failure_code"), ("suppliers", "supplier_id"),
                       ("warehouses", "warehouse_id"), ("products", "product_id"), ("sites", "site_id"),
                       ("products", "mpn"), ("suppliers", "name")]:
        unique(table, col)
    fk("products", "supplier_id", "suppliers", "supplier_id")
    fk("products", "family_code", "product_families", "family_code")
    fk("failure_codes", "family_code", "product_families", "family_code")

    p, s, f = t["products"], t["suppliers"], t["product_families"]
    if set(f.category) != set(p.category) and not set(p.category) <= set(f.category):
        errors.append("products.category incohérente avec product_families.category")
    if not (p.category.to_numpy() == p.family_code.map(f.set_index("family_code").category).to_numpy()).all():
        errors.append("products.category ne correspond pas à la catégorie de sa famille")
    if not set(s.supplier_id) <= set(p.supplier_id):
        errors.append("des fournisseurs n'ont aucun produit")
    if not set(f.family_code) <= set(p.family_code):
        errors.append("des familles n'ont aucun produit")
    if (p.unit_cost <= 0).any() or not p.lead_time_days.between(7, 90).all():
        errors.append("coût ou délai hors bornes")
    if not t["sites"].commissioning_date.map(lambda d: d < AS_OF_DATE).all():
        errors.append("site mis en service après la date de référence")
    if not t["warehouses"].kind.eq("central").any():
        errors.append("aucun entrepôt central")
    return errors


def validate_commerce(ref: dict[str, pd.DataFrame], t: dict[str, pd.DataFrame], art: dict) -> list[str]:
    """Invariants 1-6 et 9 de docs/data_model.md §6 pour contrats, commandes et stock."""
    errors: list[str] = []
    o, inv, ct, ci = t["orders"], t["inventory"], t["contracts"], t["contract_items"]
    prod, sup = ref["products"], t["suppliers"]

    for name, df in {"orders.order_id": o.order_id, "orders.po_number": o.po_number, "contracts": ct.contract_id}.items():
        if df.duplicated().any():
            errors.append(f"doublons dans {name}")
    if inv.duplicated(["product_id", "warehouse_id"]).any():
        errors.append("inventory : doublons (product_id, warehouse_id)")

    # Référentielle
    for col, ref_series in [("product_id", prod.product_id), ("supplier_id", sup.supplier_id), ("contract_id", ct.contract_id),
                            ("warehouse_id", ref["warehouses"].warehouse_id)]:
        if not set(o[col]) <= set(ref_series):
            errors.append(f"orders.{col} référence des valeurs inconnues")
    if not set(ci.product_id) <= set(prod.product_id) or not set(ci.contract_id) <= set(ct.contract_id):
        errors.append("contract_items référence des valeurs inconnues")
    if not set(inv.product_id) <= set(prod.product_id) or len(inv) != len(prod) * len(ref["warehouses"]):
        errors.append("inventory incomplet ou incohérent")
    if not (o.supplier_id.to_numpy() == o.product_id.map(prod.set_index("product_id").supplier_id).to_numpy()).all():
        errors.append("orders.supplier_id différent du fournisseur du produit")
    cmap = ct.set_index("contract_id")
    if not (o.contract_id.map(cmap.supplier_id).to_numpy() == o.supplier_id.to_numpy()).all():
        errors.append("contrat d'une commande appartenant à un autre fournisseur")
    keys = set(zip(ci.contract_id, ci.product_id, strict=True))
    if not all(k in keys for k in zip(o.contract_id, o.product_id, strict=True)):
        errors.append("produit commandé absent des lignes du contrat")

    # Temporelle
    if not (o.contract_id.map(cmap.start_date).le(o.order_date).all() and o.contract_id.map(cmap.end_date).ge(o.order_date).all()):
        errors.append("commande hors période de validité de son contrat")
    if (o.order_date >= AS_OF_DATE).any() or (o.expected_delivery < o.order_date).any():
        errors.append("dates de commande incohérentes")
    done = o[o.status.isin(["delivered", "delayed"])]
    if done.actual_delivery.isna().any() or (done.actual_delivery > AS_OF_DATE).any() or (done.actual_delivery < done.order_date).any():
        errors.append("livraison réelle absente, future ou antérieure à la commande")
    if o[~o.status.isin(["delivered", "delayed"])].actual_delivery.notna().any():
        errors.append("commande non livrée avec une date de livraison réelle")
    late = (pd.to_datetime(done.actual_delivery) - pd.to_datetime(done.expected_delivery)).dt.days > 5
    if not (late.to_numpy() == done.status.eq("delayed").to_numpy()).all():
        errors.append("statut 'delayed' incohérent avec le retard réel (> 5 jours)")
    if (ct.end_date <= ct.start_date).any():
        errors.append("contrat de durée nulle")

    # Prix : contractuel ±5 % sauf anomalies injectées et journalisées
    neg = ci.set_index(["contract_id", "product_id"]).negotiated_price
    ref_price = neg.reindex(pd.MultiIndex.from_arrays([o.contract_id, o.product_id])).to_numpy()
    off = set(o.order_id[(o.unit_price / ref_price - 1).abs() > 0.05])
    if off != {a["order_id"] for a in art["anomalies"] if a["type"] == "price_off_contract"}:
        errors.append("écarts de prix non conformes au journal des anomalies")

    # Stock : bilan recalculé indépendamment à partir des commandes
    from data.novatel.commerce import WINDOW_START
    bal = art["stock_balance"].set_index(["product_id", "warehouse_id"])
    got = done[(done.actual_delivery >= WINDOW_START) & (done.actual_delivery <= AS_OF_DATE)]
    recv = got.groupby(["product_id", "warehouse_id"]).quantity.sum().reindex(bal.index, fill_value=0)
    if not (recv.to_numpy() == bal.receipts.to_numpy()).all():
        errors.append("bilan de stock : réceptions différentes des commandes livrées")
    if not ((bal.opening + bal.receipts - bal.consumption) == bal.closing).all() or (bal.opening < 0).any():
        errors.append("bilan de stock non réconcilié")
    if not (inv.set_index(["product_id", "warehouse_id"]).quantity.reindex(bal.index).to_numpy() == bal.closing.to_numpy()).all():
        errors.append("inventory.quantity différent du stock de clôture du bilan")
    if (inv.quantity < 0).any() or (inv.reserved_quantity > inv.quantity).any():
        errors.append("stock négatif ou réservation supérieure au stock")
    if not (inv.quantity < inv.safety_stock).any():
        errors.append("aucun couple produit-entrepôt sous le stock de sécurité")
    if art["safety_stock"].safety_stock.sum() != inv.safety_stock.sum():
        errors.append("safety_stock par produit différent de la somme du stock de sécurité par entrepôt")

    # Fiabilité mesurée
    obs = done.assign(ok=done.status.eq("delivered")).groupby("supplier_id").ok.mean()
    score = sup.set_index("supplier_id").reliability_score.reindex(obs.index)
    if len(obs) >= 5 and not score.corr(obs) >= 0.9:  # écrit ainsi pour que NaN (score constant) soit aussi rejeté
        errors.append("reliability_score peu corrélé à la ponctualité observée")
    return errors


def validate_maintenance(t: dict[str, pd.DataFrame]) -> list[str]:
    """Invariants de la maintenance : parc, interventions, pièces, incidents, substitutions."""
    errors: list[str] = []
    a, w, parts, inc, subs = t["assets"], t["work_orders"], t["work_order_parts"], t["incidents"], t["product_substitutions"]
    prod, sites, wh = t["products"], t["sites"], t["warehouses"]
    fam = prod.set_index("product_id").family_code

    keys = {"assets": a.asset_id, "work_orders": w.wo_id, "incidents": inc.incident_id, "product_substitutions": subs.sub_id}
    for name, ser in keys.items():
        if ser.duplicated().any():
            errors.append(f"doublons de clé dans {name}")
    if parts.duplicated(["wo_id", "product_id"]).any():
        errors.append("work_order_parts : doublons")

    # Référentielle
    if not set(a.product_id) <= set(prod.product_id) or not set(a.site_id) <= set(sites.site_id):
        errors.append("assets référence un produit ou un site inconnu")
    if not set(w.asset_id) <= set(a.asset_id) or not set(parts.wo_id) <= set(w.wo_id):
        errors.append("interventions ou pièces : référence inconnue")
    if not set(parts.product_id) <= set(prod.product_id) or not set(parts.warehouse_id) <= set(wh.warehouse_id):
        errors.append("work_order_parts : produit ou entrepôt inconnu")
    if not set(inc.product_id) <= set(prod.product_id) or not set(inc.warehouse_id) <= set(wh.warehouse_id):
        errors.append("incidents : produit ou entrepôt inconnu")
    if not set(inc.wo_id.dropna()) <= set(w.wo_id) or not set(inc.asset_id.dropna()) <= set(a.asset_id):
        errors.append("incidents : intervention ou équipement inconnu")
    if not set(w.failure_code.dropna()) <= set(t["failure_codes"].failure_code):
        errors.append("work_orders : code de panne inconnu")

    # Équipements
    sc = a.site_id.map(sites.set_index("site_id").commissioning_date)
    if (a.install_date < sc).any() or (a.install_date >= AS_OF_DATE).any():
        errors.append("équipement installé avant la mise en service du site ou après la date de référence")

    # Interventions
    wa = w.asset_id.map(a.set_index("asset_id").install_date)
    if not (w.site_id.to_numpy() == w.asset_id.map(a.set_index("asset_id").site_id).to_numpy()).all():
        errors.append("intervention sur un site différent de celui de l'équipement")
    if (w.opened_date <= wa).any():
        errors.append("intervention antérieure à l'installation de l'équipement")
    planned, closed, opened = w.status == "planned", w.status == "closed", w.status == "open"
    if not (w[planned].opened_date > AS_OF_DATE).all() or (w[~planned].opened_date > AS_OF_DATE).any():
        errors.append("seules les interventions planifiées peuvent être postérieures à la date de référence")
    if not (w[planned].kind == "preventive").all():
        errors.append("intervention planifiée non préventive")
    if w[closed].closed_date.isna().any() or w[~closed].closed_date.notna().any():
        errors.append("date de clôture incohérente avec le statut")
    if (w[closed].closed_date < w[closed].opened_date).any() or (w[closed].closed_date > AS_OF_DATE).any():
        errors.append("clôture antérieure à l'ouverture ou postérieure à la date de référence")
    if w[opened].opened_date.gt(AS_OF_DATE).any():
        errors.append("intervention ouverte datée dans le futur")
    corrective = w.kind == "corrective"
    if w[corrective].failure_code.isna().any() or w[~corrective].failure_code.notna().any():
        errors.append("code de panne requis (et seulement) pour le correctif")
    code_fam = t["failure_codes"].set_index("failure_code").family_code
    fc = w[corrective]
    if not (fc.failure_code.map(code_fam).to_numpy() == fc.asset_id.map(a.set_index("asset_id").product_id).map(fam).to_numpy()).all():
        errors.append("code de panne d'une autre famille que l'équipement")
    if not (w.asset_id.map(a.set_index("asset_id").status) == "in_service").all():
        errors.append("intervention sur un équipement hors service")

    # Pièces : même famille que l'équipement, jamais sur une intervention planifiée
    pw = parts.merge(w[["wo_id", "asset_id", "status"]], on="wo_id")
    if (pw.status == "planned").any():
        errors.append("pièces consommées sur une intervention planifiée")
    if not (pw.product_id.map(fam).to_numpy() == pw.asset_id.map(a.set_index("asset_id").product_id).map(fam).to_numpy()).all():
        errors.append("pièce d'une autre famille que l'équipement")

    # Incidents
    if (inc.incident_date > AS_OF_DATE).any() or (inc.closed_date.dropna() > AS_OF_DATE).any():
        errors.append("incident daté après la date de référence")
    if (inc.closed_date.notna() != (inc.status == "closed")).any():
        errors.append("incident : statut incohérent avec la date de clôture")
    c = inc.dropna(subset=["closed_date"])
    if (c.closed_date < c.incident_date).any():
        errors.append("incident clos avant sa date")
    ff = inc[inc.incident_type == "field_failure"]
    wo_idx = w.set_index("wo_id")
    if (ff.wo_id.isna() | ff.asset_id.isna()).any() or (inc[inc.incident_type != "field_failure"].wo_id.notna()).any():
        errors.append("lien intervention/équipement incohérent avec le type d'incident")
    elif not ((wo_idx.kind.reindex(ff.wo_id) == "corrective").all()
              and (wo_idx.asset_id.reindex(ff.wo_id).to_numpy() == ff.asset_id.to_numpy()).all()
              and (ff.product_id.to_numpy() == ff.asset_id.map(a.set_index("asset_id").product_id).to_numpy()).all()):
        errors.append("panne terrain non cohérente avec son intervention corrective")
    if inc.description.nunique() < 20 and len(inc) > 100:
        errors.append("descriptions d'incidents trop uniformes")

    # Substitutions
    if (subs.product_id == subs.substitute_product_id).any():
        errors.append("substitution d'un produit par lui-même")
    if not (subs.product_id.map(fam).to_numpy() == subs.substitute_product_id.map(fam).to_numpy()).all():
        errors.append("substitution entre familles différentes")
    if (subs.substitute_product_id.map(prod.set_index("product_id").lifecycle_status) != "active").any():
        errors.append("substitut en fin de vie")
    if (subs.validated != subs.doc_id.notna()).any():
        errors.append("une substitution validée doit avoir une procédure (doc_id), et seulement elle")
    if subs.duplicated(["product_id", "substitute_product_id"]).any():
        errors.append("substitution en doublon")
    return errors


def validate_files(t: dict[str, pd.DataFrame], art: dict, files: dict[str, pd.DataFrame]) -> list[str]:
    """Cohérence des fichiers du datalake avec PostgreSQL (mêmes identifiants, mêmes totaux)."""
    errors: list[str] = []
    prod, inv, o = t["products"], t["inventory"], t["orders"]
    pids = set(prod.product_id)

    yearly = pd.concat([files[f"supply_chain/consumption_{y}.csv"] for y in (2024, 2025, 2026)])
    if len(yearly) != len(art["consumption"]) or yearly.quantity.sum() != art["consumption"].quantity.sum():
        errors.append("fichiers de consommation annuels incohérents avec le noyau de données")
    ss = files["supply_chain/safety_stock.xlsx"].set_index("product_id").safety_stock
    if not (ss.reindex(inv.groupby("product_id").safety_stock.sum().index) == inv.groupby("product_id").safety_stock.sum()).all():
        errors.append("safety_stock.xlsx différent de la somme des stocks de sécurité par entrepôt")

    h = files["supply_chain/consumption_history.parquet"]
    if not set(h.product_id) <= pids:
        errors.append("consumption_history : produit inconnu")
    supply = h[(h.source == "supply") & (h.month >= "2024-01")]
    if supply.quantity.sum() != art["consumption"].quantity.sum():
        errors.append("consumption_history : la part « supply » diffère de la consommation V1")
    wo = t["work_orders"]
    expected_maint = t["work_order_parts"].merge(wo[wo.status != "planned"][["wo_id"]], on="wo_id").quantity.sum()
    if h[h.source == "maintenance"].quantity.sum() != expected_maint:
        errors.append("consumption_history : la part « maintenance » diffère des pièces consommées")
    if h.duplicated(["product_id", "month", "source"]).any():
        errors.append("consumption_history : doublons")

    ph = files["procurement/price_history.parquet"]
    ci = t["contract_items"]
    if not (ph.supplier_id.to_numpy() == ph.product_id.map(prod.set_index("product_id").supplier_id).to_numpy()).all():
        errors.append("price_history : fournisseur différent de celui du produit")
    pairs = set(zip(ci.product_id, ci.negotiated_price, strict=True))
    if not all(x in pairs for x in zip(ph.product_id, ph.price, strict=True)):
        errors.append("price_history : prix absent des contrats")

    sc = pd.concat([v for k, v in files.items() if "supplier_scorecard" in k])
    if not set(sc.supplier_id) <= set(t["suppliers"].supplier_id) or not sc.on_time_rate.between(0, 1).all():
        errors.append("scorecards : fournisseur inconnu ou taux hors bornes")
    done = o[o.status.isin(["delivered", "delayed"])]
    last_q_end = max(end for _, _, end in quarters())
    d = pd.to_datetime(done.actual_delivery)
    if sc.deliveries.sum() != int(((d >= pd.Timestamp("2024-01-01")) & (d <= last_q_end)).sum()):
        errors.append("scorecards : nombre de livraisons différent des commandes livrées")

    al = files["maintenance/network_alarms.parquet"]
    a = t["assets"].set_index("asset_id")
    if al.alarm_id.duplicated().any() or not set(al.asset_id) <= set(a.index):
        errors.append("alarmes : doublons ou équipement inconnu")
    elif not (al.site_id.to_numpy() == al.asset_id.map(a.site_id).to_numpy()).all():
        errors.append("alarmes : site différent de celui de l'équipement")
    elif (al.ts > pd.Timestamp(AS_OF_DATE)).any() or (al.ts < pd.to_datetime(al.asset_id.map(a.install_date))).any():
        errors.append("alarmes : date postérieure à la référence ou antérieure à l'installation")
    else:
        corr = wo[(wo.kind == "corrective") & (wo.status != "planned")]
        op = pd.to_datetime(corr.opened_date)
        first = al.groupby("asset_id").ts.apply(lambda s: s.to_numpy())
        missing = 0
        for aid, o_ in zip(corr.asset_id, op, strict=True):
            ts = first.get(aid)
            if ts is None or not ((ts >= (o_ - pd.Timedelta(hours=72)).to_datetime64()) & (ts <= o_.to_datetime64())).any():
                missing += 1
        if missing:
            errors.append(f"alarmes : {missing} pannes correctives sans alarme dans les 72 h précédentes")
    return errors


def validate_erp(t: dict[str, pd.DataFrame], erp: dict[str, pd.DataFrame], anomalies: list[dict]) -> list[str]:
    """L'ERP ne diffère de PostgreSQL que par des règles explicites ou des anomalies journalisées."""
    errors: list[str] = []
    o = t["orders"].set_index("po_number")
    pos, sh, gr, inv, pl = erp["purchase_orders"], erp["shipments"], erp["goods_receipts"], erp["invoices"], erp["price_lists"]
    logged = {}
    for a in anomalies:
        logged.setdefault(a["type"], set()).add(a.get("po_number") or (a.get("supplier_id"), a.get("product_id")))

    if set(pos.po_number) != set(o.index) or pos.po_number.duplicated().any():
        return ["ERP : l'ensemble des commandes diffère de PostgreSQL"]
    p = pos.set_index("po_number")
    for col in ["supplier_id", "product_id", "quantity", "warehouse_id", "contract_id"]:
        if not (p[col].reindex(o.index).to_numpy() == o[col].to_numpy()).all():
            errors.append(f"ERP : {col} des commandes diffère de PostgreSQL")
    if not (p.order_date.reindex(o.index).to_numpy() == o.order_date.map(str).to_numpy()).all():
        errors.append("ERP : order_date diffère de PostgreSQL")
    if not (p.status.reindex(o.index).to_numpy() == o.status.replace({"delayed": "delivered"}).to_numpy()).all():
        errors.append("ERP : statut incohérent (delayed doit devenir delivered)")

    # ETA : égale à l'échéance initiale, sauf commandes ouvertes en retard (révisée) ou anomalie journalisée
    open_ = p[p.status.isin(["pending", "shipped"])]
    if not (open_.eta >= AS_OF_DATE.isoformat()).all():
        errors.append("ERP : ETA d'une commande ouverte dans le passé")
    diff = p[(p.eta != p.expected_delivery) & p.eta.notna()]
    today = AS_OF_DATE.isoformat()
    not_explained = [i for i in diff.index if not (diff.status[i] in ("pending", "shipped") and diff.expected_delivery[i] < today)
                     and i not in logged.get("eta_mismatch", set())]
    if not_explained:
        errors.append(f"ERP : ETA différente de PostgreSQL sans explication ({not_explained[:2]})")
    closed = p[p.status == "delivered"]
    if closed.late_days.isna().any() or p[p.status != "delivered"].late_days.notna().any():
        errors.append("ERP : late_days incohérent avec le statut")

    # Expéditions et réceptions
    if set(sh.po_number) != set(p[p.status.isin(["shipped", "delivered"])].index) or sh.shipment_id.duplicated().any():
        errors.append("ERP : expéditions incohérentes avec les statuts")
    if set(gr.po_number) != set(closed.index) or gr.receipt_id.duplicated().any():
        errors.append("ERP : réceptions incohérentes avec les commandes livrées")
    g = gr.set_index("po_number")
    if not (g.receipt_date.reindex(o.index[o.status.isin(["delivered", "delayed"])]).map(str).to_numpy()
            == o[o.status.isin(["delivered", "delayed"])].actual_delivery.map(str).to_numpy()).all():
        errors.append("ERP : date de réception différente de la livraison réelle PostgreSQL")
    diff_q = g.index[g.quantity_received != o.quantity.reindex(g.index)]
    if set(diff_q) != logged.get("receipt_short", set()):
        errors.append("ERP : écarts de quantité reçue non conformes au journal des anomalies")

    # Factures
    if inv.invoice_id.duplicated().any() or not set(inv.po_number) <= set(gr.po_number):
        errors.append("ERP : factures en doublon ou sans réception")
    i2 = inv.set_index("po_number")
    if (i2.invoice_date < g.receipt_date.reindex(i2.index)).any() or (inv.invoice_date > AS_OF_DATE.isoformat()).any():
        errors.append("ERP : facture avant la réception ou après la date de référence")
    if not ((inv.quantity_billed * inv.unit_price_billed).round(2) == inv.amount).all():
        errors.append("ERP : montant de facture incohérent")
    qty_diff = set(i2.index[i2.quantity_billed != g.quantity_received.reindex(i2.index)])
    price_diff = set(i2.index[i2.unit_price_billed != o.unit_price.reindex(i2.index)])
    if qty_diff != logged.get("invoice_qty_mismatch", set()) or price_diff != logged.get("invoice_price_mismatch", set()):
        errors.append("ERP : écarts de facturation non conformes au journal des anomalies")
    paid = inv[inv.payment_status == "paid"]
    unpaid = inv[inv.payment_status != "paid"]
    if paid.paid_date.isna().any() or (paid.paid_date > AS_OF_DATE.isoformat()).any() or unpaid.paid_date.notna().any():
        errors.append("ERP : paiements incohérents")

    # Listes de prix
    ci = t["contract_items"].set_index(["contract_id", "product_id"]).negotiated_price
    key = pd.MultiIndex.from_arrays([pl.contract_id, pl.product_id])
    if not key.isin(ci.index).all():
        errors.append("ERP : prix d'un produit absent du contrat")
    else:
        drift = {(s, p_) for s, p_, a, b in zip(pl.supplier_id, pl.product_id, ci.reindex(key).to_numpy(), pl.price, strict=True) if a != b}
        if drift != logged.get("price_list_mismatch", set()):
            errors.append("ERP : écarts de liste de prix non conformes au journal des anomalies")
    return errors
