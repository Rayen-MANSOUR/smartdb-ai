"""Documents du SharePoint simulé : contrats, fiches techniques, procédures, audits, politique d'achat, budget.

Chaque document est construit à partir des MÊMES valeurs que PostgreSQL (une seule variable pour la table et pour le texte).
Chaque builder renvoie un `Doc` : blocs de contenu, entités citées, faits (vérité terrain) et `checks` (textes qui doivent
se retrouver dans le fichier écrit). Aucun LLM n'intervient : le résultat est déterministe.
"""
from dataclasses import dataclass, field
from datetime import date

import pandas as pd

from data.novatel.config import AS_OF_DATE, module_rng
from data.novatel.maintenance import FIRMWARE

COMPANY = "NovaTel Networks"
POLICY = {"single_source_max_share_pct": 60, "po_approval_threshold_eur": 10000, "safety_stock_months": 1.5,
          "min_suppliers_critical_family": 2, "late_delivery_threshold_days": 5, "supplier_review_months": 12}
AUDITORS = ["Équipe Qualité Fournisseurs", "Cellule Audit Achats", "Direction Qualité Groupe"]


@dataclass
class Doc:
    doc_id: str
    path: str
    type: str
    domain: str
    title: str
    entities: dict
    facts: dict
    blocks: list = field(default_factory=list)
    checks: list = field(default_factory=list)
    valid_from: date | None = None
    valid_to: date | None = None
    table: pd.DataFrame | None = None  # documents tabulaires (Excel)

    @property
    def format(self) -> str:
        return self.path.rsplit(".", 1)[1]


def num(x: float) -> str:
    return f"{x:g}".replace(".", ",")


def price(x: float) -> str:
    return f"{x:.2f}".replace(".", ",")


def fdate(d: date) -> str:
    return d.strftime("%d/%m/%Y")


def vtuple(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in v.split("."))


# --------------------------------------------------------------------------------------------- contrats
def contract_doc(seed: int, c: pd.Series, sup: pd.Series, items: pd.DataFrame, prod: pd.DataFrame) -> Doc:
    layout = int(c.contract_id.rsplit("-", 1)[1]) % 3
    sla, p, cap = int(c.sla_delivery_days), num(float(c.late_penalty_pct_per_week)), num(float(c.penalty_cap_pct))
    mov, pt = int(c.min_order_value), int(sup.payment_terms_days)
    rows = [(r.product_id, prod.name[r.product_id], price(r.negotiated_price), r.min_qty) for r in items.itertuples()]
    annex = ("table", ["Référence", "Désignation", "Prix unitaire (EUR)", "Quantité minimale"], rows)
    head = f"Entre {COMPANY} (l'Acheteur) et {sup['name']} ({sup.supplier_id}, pays : {sup.country}) (le Fournisseur)."
    term = f"Le présent contrat est conclu du {fdate(c.start_date)} au {fdate(c.end_date)}."
    if layout == 0:
        blocks = [("title", f"CONTRAT D'APPROVISIONNEMENT {c.contract_id}"), ("p", head),
                  ("h1", "Article 1 - Durée"), ("p", term),
                  ("h1", "Article 2 - Délais de livraison"),
                  ("p", f"Le Fournisseur s'engage à livrer les commandes dans un délai maximal de {sla} jours calendaires "
                        "à compter de la date de commande."),
                  ("h1", "Article 3 - Pénalités de retard"),
                  ("p", f"En cas de retard, une pénalité de {p} % du montant de la commande est due par semaine de retard entamée, "
                        f"dans la limite de {cap} % du montant de la commande."),
                  ("h1", "Article 4 - Commande minimale et livraison"),
                  ("p", f"Le montant minimal d'une commande est de {mov} EUR. Les livraisons sont effectuées selon l'Incoterm {c.incoterm}."),
                  ("h1", "Article 5 - Paiement"), ("p", f"Les factures sont payables à {pt} jours."),
                  ("h1", "Annexe 1 - Prix négociés"), annex]
    elif layout == 1:
        blocks = [("title", f"Contrat fournisseur {c.contract_id} - Conditions particulières"), ("p", head),
                  ("table", ["Clause", "Valeur"], [
                      ("Période de validité", f"du {fdate(c.start_date)} au {fdate(c.end_date)}"),
                      ("Délai de livraison contractuel (SLA)", f"{sla} jours"),
                      ("Pénalité de retard", f"{p} % par semaine - plafond {cap} %"),
                      ("Commande minimale", f"{mov} EUR"), ("Incoterm", c.incoterm), ("Délai de paiement", f"{pt} jours")]),
                  ("h1", "Conditions générales"),
                  ("p", "Les conditions générales d'achat de NovaTel Networks s'appliquent pour tout ce qui n'est pas prévu ci-dessus."),
                  ("h1", "Annexe - Grille de prix"), annex]
    else:
        blocks = [("title", f"Accord d'approvisionnement {c.contract_id}"), ("p", head),
                  ("p", f"{term} Nous nous engageons à ce que chaque livraison intervienne au plus tard {sla} jours après la passation "
                        "de la commande."),
                  ("p", f"Tout retard donnera lieu à une pénalité de {p} % par semaine, plafonnée à {cap} % de la valeur de la commande."),
                  ("p", f"Aucune commande inférieure à {mov} EUR ne sera acceptée ; les marchandises sont livrées selon l'Incoterm "
                        f"{c.incoterm}, avec un règlement à {pt} jours."),
                  ("h1", "Tarifs convenus"), annex]
    if c.status == "terminated":
        blocks.insert(2, ("p", f"Ce contrat a été résilié avec effet au {fdate(c.end_date)}."))
    checks = [c.contract_id, sup.supplier_id, f"{sla} jours", f"{p} %", f"{cap} %", f"{mov} EUR", str(c.incoterm), f"{pt} jours",
              fdate(c.start_date), fdate(c.end_date), *[r[0] for r in rows], *[r[2] for r in rows]]
    facts = {"supplier_id": sup.supplier_id, "sla_delivery_days": sla, "late_penalty_pct_per_week": float(c.late_penalty_pct_per_week),
             "penalty_cap_pct": float(c.penalty_cap_pct), "min_order_value": mov, "incoterm": str(c.incoterm), "payment_terms_days": pt,
             "status": c.status, "items": {r[0]: float(r[2].replace(",", ".")) for r in rows}}
    return Doc(c.doc_id, f"Achats/Contrats/{c.contract_id}_{sup.supplier_id}.pdf", "contract", "achats", f"Contrat {c.contract_id}",
               {"supplier_id": [sup.supplier_id], "contract_id": [c.contract_id], "product_id": [r[0] for r in rows]}, facts, blocks,
               checks, c.start_date, c.end_date)


# --------------------------------------------------------------------------------------------- fiches techniques
POWER_W = {  # plage de consommation électrique réaliste par famille (les câbles et antennes passives n'en ont pas)
    "FAM-5G-RRU": (150, 600), "FAM-5G-AAU": (400, 1100), "FAM-5G-BBU": (200, 700), "FAM-4G-RRU": (100, 400), "FAM-4G-ENB": (150, 500),
    "FAM-FIB-OLT": (200, 1200), "FAM-FIB-ONT": (5, 25), "FAM-RTR-CORE": (500, 2500), "FAM-RTR-EDGE": (100, 600)}
SPEC_BANDS = ["700 MHz", "1800 MHz", "2100 MHz", "2600 MHz", "3500 MHz", "26 GHz"]


def datasheet_doc(seed: int, p: pd.Series, fam: pd.Series, sup: pd.Series, subs: pd.DataFrame) -> Doc:
    rng = module_rng(seed, f"doc:DS-{p.product_id}")
    mtbf = int(rng.integers(150, 300) if p.criticality == "A" else rng.integers(60, 180)) * 1000
    tmax, tmin = int(rng.choice([45, 50, 55, 60, 65])), -int(rng.choice([5, 10, 20, 30, 40]))
    warranty = int(rng.choice([2, 3, 5]))
    power_range = POWER_W.get(p.family_code)
    power = int(rng.integers(*power_range)) if power_range else None
    versions = FIRMWARE[p.family_code]
    min_fw = versions[1] if len(versions) > 1 else None
    eol_date = None
    if p.lifecycle_status == "eol":
        eol_date = date(2025, 1, 1) + pd.Timedelta(days=int(rng.integers(0, (AS_OF_DATE - date(2025, 1, 1)).days))).to_pytimedelta()
    elif p.lifecycle_status == "eol_announced":
        eol_date = date(2027, 1, 1) + pd.Timedelta(days=int(rng.integers(0, 540))).to_pytimedelta()
    repl = sorted(subs[(subs.product_id == p.product_id) & subs.validated].substitute_product_id)
    spec = [("Famille", f"{fam.label} ({p.family_code})"), ("Catégorie", p.category), ("Référence fabricant (MPN)", p.mpn),
            ("Fabricant", f"{sup['name']} ({sup.supplier_id})")]
    if power:
        spec.append(("Consommation électrique", f"{power} W"))
    if p.category in ("5G", "4G", "Antenne"):
        spec.append(("Bande de fréquence", str(rng.choice(SPEC_BANDS))))
    if p.family_code in ("FAM-FIB-OLT", "FAM-RTR-CORE", "FAM-RTR-EDGE"):
        spec.append(("Nombre de ports", str(int(rng.choice([8, 16, 24, 48])))))
    if p.family_code == "FAM-FIB-CBL":
        spec.append(("Nombre de fibres", str(int(rng.choice([12, 24, 48, 96, 144])))))
    blocks = [("title", f"Fiche technique {p.product_id} - {p['name']}"), ("table", ["Caractéristique", "Valeur"], spec),
              ("h1", "Environnement"), ("p", f"Température de fonctionnement : de {tmin} °C à {tmax} °C."),
              ("h1", "Fiabilité"), ("p", f"MTBF garanti : {mtbf} heures. Garantie constructeur : {warranty} ans.")]
    checks = [p.product_id, p.mpn, f"{mtbf} heures", f"{tmax} °C", f"{warranty} ans", sup.supplier_id]
    if min_fw:
        blocks += [("h1", "Avis technique"),
                   ("p", f"Les unités exécutant un firmware inférieur à la version {min_fw} doivent être mises à jour lors de leur "
                         "prochaine intervention.")]
        checks.append(f"version {min_fw}")
    blocks.append(("h1", "Cycle de vie"))
    if p.lifecycle_status == "active":
        blocks.append(("p", "Statut : produit actif, commercialisation en cours."))
        checks.append("produit actif")
    elif p.lifecycle_status == "eol_announced":
        blocks.append(("p", f"Statut : fin de commercialisation annoncée pour le {fdate(eol_date)}."))
        checks.append(fdate(eol_date))
    else:
        blocks.append(("p", f"Statut : fin de vie (EOL) depuis le {fdate(eol_date)}. Le produit n'est plus fabriqué."))
        checks.append(fdate(eol_date))
    if p.lifecycle_status != "active":
        if repl:
            blocks.append(("p", "Remplacement recommandé : " + ", ".join(repl) + "."))
            checks += repl
        else:
            blocks.append(("p", "Aucun produit de remplacement validé à ce jour."))
            checks.append("Aucun produit de remplacement validé")
    facts = {"mtbf_hours": mtbf, "max_temp_c": tmax, "min_temp_c": tmin, "warranty_years": warranty, "min_firmware": min_fw,
             "lifecycle_status": p.lifecycle_status, "eol_date": eol_date.isoformat() if eol_date else None, "recommended_replacement": repl}
    return Doc(f"DOC-DS-{p.product_id}", f"Maintenance/FichesTechniques/DS-{p.product_id}.pdf", "datasheet", "maintenance",
               f"Fiche technique {p.product_id}", {"product_id": [p.product_id], "supplier_id": [sup.supplier_id],
                                                  "family_code": [p.family_code]}, facts, blocks, checks)


# --------------------------------------------------------------------------------------------- procédures
def substitution_doc(seed: int, s: pd.Series, prod: pd.DataFrame) -> Doc:
    rng = module_rng(seed, f"doc:{s.sub_id}")
    a, b = prod.loc[s.product_id], prod.loc[s.substitute_product_id]
    compat = "complète" if s.compatibility == "full" else "partielle"
    steps = [["Mettre l'équipement hors tension.", "Déposer l'ancienne référence et conserver les connectiques.",
              "Installer la référence de remplacement.", "Mettre à jour le firmware si nécessaire.", "Valider le service avec le NOC."],
             ["Planifier la fenêtre de maintenance.", "Remplacer l'unité.", "Reprendre la configuration sauvegardée.",
              "Contrôler les alarmes pendant 24 heures."]][int(rng.integers(0, 2))]
    blocks = [("title", f"Procédure de substitution {s.sub_id}"),
              ("p", f"Cette procédure autorise le remplacement de {a.name} ({s.product_id}, MPN {a.mpn}) par {b['name']} "
                    f"({s.substitute_product_id}, MPN {b.mpn})."),
              ("p", f"Niveau de compatibilité : {compat}. Conditions : {s.conditions}."),
              ("p", f"Validée et applicable depuis le {fdate(s.valid_from)}."), ("h1", "Étapes"),
              *[("p", f"{i}. {t}") for i, t in enumerate(steps, 1)]]
    checks = [s.sub_id, s.product_id, s.substitute_product_id, str(s.conditions), fdate(s.valid_from), f"compatibilité : {compat}"]
    return Doc(s.doc_id, f"Maintenance/Procedures/{s.sub_id}_substitution.docx", "substitution_procedure", "maintenance",
               f"Procédure de substitution {s.sub_id}", {"product_id": [s.product_id, s.substitute_product_id], "sub_id": [s.sub_id]},
               {"product_id": s.product_id, "substitute_product_id": s.substitute_product_id, "compatibility": s.compatibility,
                "conditions": str(s.conditions), "valid_from": s.valid_from.isoformat()}, blocks, checks, s.valid_from)


def family_procedure_doc(seed: int, f: pd.Series) -> Doc:
    rng = module_rng(seed, f"doc:PROC-{f.family_code}")
    hours = int(rng.integers(2, 9))
    blocks = [("title", f"Procédure de remplacement - {f.label}"),
              ("p", f"Famille {f.family_code} (catégorie {f.category}). Durée d'intervention estimée : {hours} heures."),
              ("h1", "Prérequis"), ("p", "Habilitation en hauteur et équipement de protection individuelle."),
              ("h1", "Déroulé"), ("p", "1. Consigner le site. 2. Remplacer l'unité défectueuse. 3. Recetter. 4. Clôturer le bon d'intervention.")]
    return Doc(f"DOC-PROC-{f.family_code}", f"Maintenance/Procedures/PROC-{f.family_code}_remplacement.docx", "maintenance_procedure",
               "maintenance", f"Procédure de remplacement {f.family_code}", {"family_code": [f.family_code]},
               {"estimated_duration_hours": hours}, blocks, [f.family_code, f"{hours} heures"])


def reorder_procedure_doc() -> Doc:
    m, d = POLICY["safety_stock_months"], 7
    blocks = [("title", "Procédure de réapprovisionnement"),
              ("p", f"Le stock de sécurité de chaque référence est fixé à {num(m)} mois de demande moyenne."),
              ("p", f"Le point de commande est égal au stock de sécurité augmenté de la demande pendant le délai d'approvisionnement. "
                    f"La revue des stocks est hebdomadaire ({d} jours).")]
    return Doc("DOC-PROC-REAPPRO", "SupplyChain/Reglements/Procedure_reapprovisionnement.docx", "supply_procedure", "supply_chain",
               "Procédure de réapprovisionnement", {}, {"safety_stock_months": m, "review_frequency_days": d}, blocks,
               [f"{num(m)} mois", f"{d} jours"])


def policy_doc() -> Doc:
    P = POLICY
    blocks = [("title", "Politique d'achats - version 3"),
              ("p", f"Aucun fournisseur ne doit représenter plus de {P['single_source_max_share_pct']} % des achats d'une famille."),
              ("p", f"Toute famille d'équipements critiques doit disposer d'au moins {P['min_suppliers_critical_family']} fournisseurs qualifiés."),
              ("p", f"Une commande supérieure à {P['po_approval_threshold_eur']} EUR requiert l'approbation de la Direction des Achats."),
              ("p", f"Une livraison est considérée en retard au-delà de {P['late_delivery_threshold_days']} jours par rapport à la date prévue."),
              ("p", f"Chaque fournisseur est audité au moins tous les {P['supplier_review_months']} mois.")]
    checks = [f"{P['single_source_max_share_pct']} %", f"{P['min_suppliers_critical_family']} fournisseurs",
              f"{P['po_approval_threshold_eur']} EUR", f"{P['late_delivery_threshold_days']} jours", f"{P['supplier_review_months']} mois"]
    return Doc("DOC-POL-ACHATS-V3", "Achats/Politique_achats_v3.pdf", "policy", "achats", "Politique d'achats v3", {}, dict(P), blocks, checks)


# --------------------------------------------------------------------------------------------- audits
def supplier_metrics(orders: pd.DataFrame, incidents: pd.DataFrame, prod: pd.DataFrame, sid: str, end: date) -> dict | None:
    start = end - pd.Timedelta(days=365).to_pytimedelta()
    done = orders[(orders.supplier_id == sid) & orders.status.isin(["delivered", "delayed"])]
    done = done[(done.actual_delivery > start) & (done.actual_delivery <= end)]
    if done.empty:
        return None
    mine = set(prod[prod.supplier_id == sid].product_id)
    inc = incidents[(incidents.incident_type == "quality_defect") & incidents.product_id.isin(mine)]
    defects = int(((inc.incident_date > start) & (inc.incident_date <= end)).sum())
    otr = round(float((done.status == "delivered").mean()), 3)
    q = round(1 - min(1.0, 5 * defects / len(done)), 3)
    score = int(round(100 * (0.6 * otr + 0.4 * q)))
    return {"deliveries": len(done), "on_time_rate": otr, "defects": defects, "quality_score": q, "audit_score": score,
            "rating": "A" if score >= 90 else "B" if score >= 80 else "C"}


def audit_doc(seed: int, sup: pd.Series, orders: pd.DataFrame, incidents: pd.DataFrame, prod: pd.DataFrame) -> tuple[Doc, dict | None] | None:
    rng = module_rng(seed, f"doc:AUD-{sup.supplier_id}")
    audit_date = date(2025, 6, 1) + pd.Timedelta(days=int(rng.integers(0, 480))).to_pytimedelta()
    m = supplier_metrics(orders, incidents, prod, sup.supplier_id, audit_date)
    if m is None:
        return None
    written, anomaly = sup["name"], None
    if rng.random() < 0.10:  # bruit contrôlé : le fournisseur est écrit autrement dans ce document
        written = sup["name"].upper() + " SAS"
        anomaly = {"type": "supplier_name_variant", "doc_id": f"DOC-AUD-{audit_date.year}-{sup.supplier_id}",
                   "supplier_id": sup.supplier_id, "canonical": sup["name"], "written": written}
    findings = []
    if m["on_time_rate"] < 0.85:
        findings.append("Retards de livraison récurrents constatés.")
    if m["defects"] > 0:
        findings.append(f"{m['defects']} défaut(s) de qualité à la réception sur la période.")
    findings = findings or ["Aucun écart significatif constaté."]
    auditor = AUDITORS[int(rng.integers(0, len(AUDITORS)))]
    blocks = [("title", f"Rapport d'audit fournisseur - {written}"),
              ("p", f"Fournisseur : {written} ({sup.supplier_id}). Audit réalisé le {fdate(audit_date)} par {auditor}."),
              ("table", ["Indicateur", "Valeur"], [("Livraisons analysées (12 mois)", m["deliveries"]),
                                                    ("Taux de livraison à l'heure", f"{num(m['on_time_rate'] * 100)} %"),
                                                    ("Score qualité", num(m["quality_score"])), ("Note d'audit", f"{m['audit_score']}/100")]),
              ("h1", "Constats"), *[("p", t) for t in findings],
              ("h1", "Conclusion"), ("p", f"Classement du fournisseur : {m['rating']} (note {m['audit_score']}/100).")]
    checks = [sup.supplier_id, written, fdate(audit_date), f"{num(m['on_time_rate'] * 100)} %", f"{m['audit_score']}/100",
              f"Classement du fournisseur : {m['rating']}"]
    doc = Doc(f"DOC-AUD-{audit_date.year}-{sup.supplier_id}", f"Achats/Audits/AUD-{audit_date.year}-{sup.supplier_id}.docx", "audit_report",
              "achats", f"Audit {sup.supplier_id}", {"supplier_id": [sup.supplier_id]},
              {**m, "audit_date": audit_date.isoformat(), "supplier_name_written": written}, blocks, checks, audit_date)
    return doc, anomaly


# --------------------------------------------------------------------------------------------- budget
def budget_doc(seed: int, orders: pd.DataFrame, prod: pd.DataFrame, fam: pd.DataFrame) -> Doc:
    rng = module_rng(seed, "doc:BUD-2026")
    o = orders[(orders.status != "cancelled")].copy()
    o["family_code"] = o.product_id.map(prod.set_index("product_id").family_code)
    o["spend"] = o.quantity * o.unit_price
    o["q"] = pd.to_datetime(o.order_date).dt.quarter
    o = o[pd.to_datetime(o.order_date).dt.year == 2025]
    actual = o.groupby(["family_code", "q"]).spend.sum()
    rows = []
    for f in fam.family_code:
        for q in (1, 2, 3, 4):
            base = float(actual.get((f, q), 0.0))
            rows.append({"family_code": f, "year": 2026, "quarter": q,
                         "budget_eur": int(max(1000, round(base * rng.uniform(0.95, 1.15) / 100) * 100))})
    df = pd.DataFrame(rows)
    return Doc("DOC-BUD-2026", "Achats/Budget/Budget_achats_2026.xlsx", "budget", "achats", "Budget achats 2026",
               {"family_code": list(fam.family_code)}, {"year": 2026, "total_budget_eur": int(df.budget_eur.sum())}, table=df)


# --------------------------------------------------------------------------------------------- ensemble
def build_documents(seed: int, t: dict[str, pd.DataFrame]) -> tuple[list[Doc], list[dict]]:
    sup, prod, fam = t["suppliers"].set_index("supplier_id", drop=False), t["products"].set_index("product_id", drop=False), t["product_families"]
    docs: list[Doc] = [policy_doc(), reorder_procedure_doc(), budget_doc(seed, t["orders"], prod, fam)]
    anomalies: list[dict] = []
    for c in t["contracts"].itertuples(index=False):
        items = t["contract_items"][t["contract_items"].contract_id == c.contract_id]
        docs.append(contract_doc(seed, pd.Series(c._asdict()), sup.loc[c.supplier_id], items, prod))
    wanted = prod[(prod.criticality == "A") | (prod.lifecycle_status != "active")]
    for _, p in wanted.iterrows():
        docs.append(datasheet_doc(seed, p, fam.set_index("family_code").loc[p.family_code], sup.loc[p.supplier_id], t["product_substitutions"]))
    for _, s in t["product_substitutions"][t["product_substitutions"].validated].iterrows():
        docs.append(substitution_doc(seed, s, prod))
    for _, f in fam.iterrows():
        docs.append(family_procedure_doc(seed, f))
    for _, s in sup.iterrows():
        r = audit_doc(seed, s, t["orders"], t["incidents"], prod)
        if r:
            docs.append(r[0])
            if r[1]:
                anomalies.append(r[1])
    return docs, anomalies
