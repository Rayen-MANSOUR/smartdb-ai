"""Rapport de qualité des données NovaTel : volumes par échelle, invariants, anomalies, couverture des 14 scénarios métier.

    uv run python -m data.novatel.quality [--scales tiny,small,medium] [--out docs/data_quality_report.md]

Chaque scénario (docs/business_context.md §8) est « couvert » si les données contiennent des cas qui l'exercent : le calcul de
la preuve est fait avec pandas à partir des tables générées, indépendamment des agents.
"""
import argparse
import math
import time
from datetime import date
from pathlib import Path

import pandas as pd

from data.novatel.cli import build_all
from data.novatel.config import AS_OF_DATE, DEFAULT_SEED
from data.novatel.documents import budget_doc, build_documents

MIN_CASES = 3  # en dessous, un scénario est exerçable mais peu discriminant


def _vt(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in v.split("."))


def scenarios(t: dict, art: dict, docs: list) -> list[tuple[str, str, int, str]]:
    """(id, titre, nombre de cas, preuve). Un nombre de cas > 0 signifie que le scénario est exerçable."""
    prod, inv, o, ct = t["products"].set_index("product_id"), t["inventory"], t["orders"], t["contracts"]
    subs, assets, wo, sup = t["product_substitutions"], t["assets"], t["work_orders"], t["suppliers"].set_index("supplier_id")
    erp, anomalies = art["erp"], art["anomalies"]
    by_type = pd.Series([a["type"] for a in anomalies]).value_counts().to_dict()
    below = inv[inv.quantity < inv.safety_stock]
    low_products = set(below.product_id)
    out = []

    active = ct[ct.status == "active"].set_index("supplier_id")
    s1 = [p for p in low_products if prod.supplier_id[p] in active.index and prod.lead_time_days[p] > active.sla_delivery_days[prod.supplier_id[p]]]
    out.append(("S1", "Sous le stock de sécurité et délai réel > SLA du contrat", len(s1), f"{len(s1)} produits sur {len(low_products)} à risque"))

    d = o[o.status == "delayed"].copy()
    c = ct.set_index("contract_id")
    weeks = ((pd.to_datetime(d.actual_delivery) - pd.to_datetime(d.expected_delivery)).dt.days / 7).apply(math.ceil)
    pct = (weeks * d.contract_id.map(c.late_penalty_pct_per_week)).clip(upper=d.contract_id.map(c.penalty_cap_pct))
    total = float((pct / 100 * d.quantity * d.unit_price).sum())
    out.append(("S2", "Pénalités de retard dues", len(d), f"{len(d)} commandes en retard, pénalités estimées {total:,.0f} EUR".replace(",", " ")))

    ok_sub = subs[subs.validated]
    sec = inv.groupby("product_id").apply(lambda g: (g.quantity >= g.safety_stock).any(), include_groups=False)
    s3 = [p for p in low_products if (ok_sub[ok_sub.product_id == p].substitute_product_id.map(sec).fillna(False)).any()]
    out.append(("S3", "Rupture : substitution validée avec stock disponible", len(s3), f"{len(s3)} produits à risque avec un substitut en stock"))

    stock = inv.groupby("product_id").quantity.sum()
    openq = erp["purchase_orders"].query("status in ['pending', 'shipped']").groupby("product_id").quantity.sum()
    need = art["demand_forecast_2027"].groupby("product_id").forecast_quantity.sum() - stock - openq.reindex(stock.index, fill_value=0)
    out.append(("S4", "Besoin d'achat 2027 = prévision − stock − commandes ouvertes", int((need > 0).sum()),
                f"{int((need > 0).sum())} produits à commander"))

    po = erp["purchase_orders"]
    revised = set(po[(po.status.isin(["pending", "shipped"])) & (po.eta != po.expected_delivery)].product_id)
    planned = wo[wo.status == "planned"].asset_id.map(assets.set_index("asset_id").product_id)
    s5 = revised & set(planned)
    out.append(("S5", "ETA ERP révisée sur un produit visé par une intervention planifiée", len(s5),
                f"{len(revised)} produits à ETA révisée, {len(set(planned))} produits visés par des interventions planifiées"))

    parts = t["work_order_parts"].merge(wo[wo.kind == "corrective"][["wo_id"]], on="wo_id")
    out.append(("S6", "Pièces consommées en correctif vs stock", parts.product_id.nunique(), f"{len(parts)} lignes de pièces correctives"))

    audits = [x for x in docs if x.type == "audit_report"]
    gaps = [x.entities["supplier_id"][0] for x in audits if abs(x.facts["on_time_rate"] - sup.reliability_score[x.entities["supplier_id"][0]]) > 0.05]
    out.append(("S7", "Fiabilité déclarée ≠ mesurée à l'audit", len(gaps), f"{len(gaps)} fournisseurs sur {len(audits)} audités (écart > 0,05)"))

    n8 = by_type.get("price_off_contract", 0) + by_type.get("price_list_mismatch", 0)
    out.append(("S8", "Écarts prix payé / contrat / catalogue ERP", n8,
                f"{by_type.get('price_off_contract', 0)} commandes hors contrat, {by_type.get('price_list_mismatch', 0)} prix ERP ≠ contrat"))

    ds = {x.entities["product_id"][0]: x.facts for x in docs if x.type == "datasheet" and x.facts["min_firmware"]}
    s9 = [a for a in assets.itertuples() if a.product_id in ds and _vt(a.firmware_version) < _vt(ds[a.product_id]["min_firmware"])]
    out.append(("S9", "Équipements sous le firmware minimum de la fiche technique", len(s9), f"{len(s9)} équipements concernés"))

    eol = set(prod[prod.lifecycle_status != "active"].index)
    s10 = eol & (set(inv[inv.quantity > 0].product_id) | set(assets.product_id) | set(po[po.status.isin(["pending", "shipped"])].product_id))
    out.append(("S10", "Références en fin de vie encore commandées, en stock ou installées", len(s10), f"{len(s10)} références EOL concernées"))

    fam_sup = prod.groupby("family_code").supplier_id.nunique()
    crit = prod[prod.criticality == "A"]
    alt = ok_sub.assign(own=ok_sub.product_id.map(prod.supplier_id), other=ok_sub.substitute_product_id.map(prod.supplier_id))
    covered = set(alt[alt.own != alt.other].product_id)  # un substitut validé existe chez un autre fournisseur
    s11 = crit[~crit.index.isin(covered)]
    out.append(("S11", "Produit critique sans substitut validé chez un autre fournisseur", len(s11),
                f"{len(s11)} produits critiques sur {len(crit)} dépendent d'un seul fournisseur ; "
                f"{int((fam_sup < 2).sum())} famille(s) sous le minimum de 2 fournisseurs de la politique d'achats"))

    n12 = by_type.get("invoice_qty_mismatch", 0) + by_type.get("invoice_price_mismatch", 0)
    out.append(("S12", "Facture ≠ réception ≠ commande", n12,
                f"{by_type.get('invoice_qty_mismatch', 0)} écarts de quantité, {by_type.get('invoice_price_mismatch', 0)} écarts de prix"))

    s13 = {a for a in wo[wo.status == "planned"].asset_id.map(assets.set_index("asset_id").product_id)} & low_products
    out.append(("S13", "Interventions planifiées sur des produits à stock insuffisant", len(s13),
                f"{(wo.status == 'planned').sum()} interventions planifiées, {len(s13)} produits concernés sous le seuil"))

    bud = budget_doc(DEFAULT_SEED, o, prod.reset_index(), t["product_families"]).table
    sp = o[(o.status != "cancelled") & (pd.to_datetime(o.order_date).dt.year == 2026)].copy()
    sp["family_code"] = sp.product_id.map(prod.family_code)
    sp["q"] = pd.to_datetime(sp.order_date).dt.quarter
    spent = (sp.quantity * sp.unit_price).groupby([sp.family_code, sp.q]).sum()
    b = bud.set_index(["family_code", "quarter"]).budget_eur
    over = [k for k in b.index if k[1] <= 3 and spent.get(k, 0) > b[k]]
    out.append(("S14", "Dépenses réelles vs budget par famille et trimestre", len(over), f"{len(over)} couples famille-trimestre dépassent le budget"))
    return out


def scale_stats(scale: str, seed: int) -> dict:
    t0 = time.time()
    tables, art = build_all(scale, seed, with_files=True)
    docs, doc_anomalies = build_documents(seed, tables)
    return {"scale": scale, "seconds": round(time.time() - t0, 1), "tables": tables, "art": art, "docs": docs,
            "rows": {k: len(v) for k, v in tables.items()}, "files": {k: len(v) for k, v in art["files"].items()},
            "erp": {k: len(v) for k, v in art["erp"].items()}, "anomalies": pd.Series([a["type"] for a in art["anomalies"] + doc_anomalies])
            .value_counts().to_dict()}


def build_report(scales: list[str], seed: int = DEFAULT_SEED) -> str:
    stats = [scale_stats(s, seed) for s in scales]
    ref = stats[min(1, len(stats) - 1)] if len(stats) > 1 else stats[0]
    cases = scenarios(ref["tables"], ref["art"], ref["docs"])
    L = ["# Rapport de qualité des données NovaTel", "",
         f"Généré le {date.today().isoformat()} · graine {seed} · date de référence {AS_OF_DATE.isoformat()} · échelles : {', '.join(scales)}.", "",
         "Chaque échelle est générée de zéro puis soumise à tous les contrôles d'invariants "
         "(référentiels, temporels, stock, prix, fiabilité, fichiers, documents, ERP) : la génération échoue si une seule règle est violée. "
         "Ce rapport n'existe donc que si les données sont cohérentes.", "", "## Volumes par échelle", "",
         "| Table / fichier | " + " | ".join(s["scale"] for s in stats) + " |", "|---|" + "---|" * len(stats)]
    names = list(stats[0]["rows"])
    for n in names:
        L.append(f"| {n} | " + " | ".join(f"{s['rows'][n]:,}".replace(",", " ") for s in stats) + " |")
    L.append("| *documents SharePoint* | " + " | ".join(str(len(s["docs"])) for s in stats) + " |")
    L.append("| *alarmes réseau (Parquet)* | " + " | ".join(f"{s['files']['maintenance/network_alarms.parquet']:,}".replace(",", " ") for s in stats) + " |")
    L.append("| *factures ERP* | " + " | ".join(f"{s['erp']['invoices']:,}".replace(",", " ") for s in stats) + " |")
    L.append("| **Temps de génération complet** | " + " | ".join(f"{s['seconds']} s" for s in stats) + " |")
    L += ["", f"## Anomalies injectées volontairement (échelle {ref['scale']})", "",
          "Journal exact dans `ground_truth/anomalies.json` ; chaque écart entre sources (PostgreSQL, ERP, documents) est expliqué par une règle "
          "ou par une de ces anomalies, et inversement.", "", "| Type | Nombre |", "|---|---|"]
    L += [f"| {k} | {v} |" for k, v in sorted(ref["anomalies"].items())]
    L += ["", f"## Couverture des 14 scénarios métier (échelle {ref['scale']})", "",
          "✅ = au moins 3 cas ; ◐ = 1 ou 2 cas seulement (scénario exerçable mais peu discriminant) ; ⚠ = aucun cas, "
          "le scénario ne peut pas être testé avec ces données.", "",
          "| # | Scénario | Cas | Preuve |", "|---|---|---|---|"]
    for sid, title, n, proof in cases:
        L.append(f"| {sid} | {title} | {'✅' if n >= MIN_CASES else '◐' if n > 0 else '⚠'} {n} | {proof} |")
    covered, thin = sum(n > 0 for _, _, n, _ in cases), [sid for sid, _, n, _ in cases if 0 < n < MIN_CASES]
    L += ["", f"**{covered}/{len(cases)} scénarios couverts**" + (f", dont {len(thin)} avec moins de {MIN_CASES} cas ({', '.join(thin)})." if thin else "."), "", "## Limites connues", "",
          "- Les textes des documents sont générés par gabarits : plus uniformes que de vrais documents d'entreprise.",
          "- Les PDF ont été vérifiés par extraction de texte, pas visuellement.",
          "- À l'échelle `large`, `network_alarms.parquet` dépasse la limite de 20 Mo du Storage MCP.",
          "- Les interventions planifiées n'ont pas de pièces réservées : S5 et S13 approximent le besoin par le produit de l'équipement visé.",
          "- Les prévisions 2027 et la consommation sont tirées d'une loi de Poisson : réalistes en ordre de grandeur, pas en dynamique."]
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--scales", default="tiny,small,medium")
    ap.add_argument("--out", type=Path, default=Path("docs/data_quality_report.md"))
    a = ap.parse_args()
    a.out.write_text(build_report(a.scales.split(",")), encoding="utf-8")
    print("Rapport :", a.out)
