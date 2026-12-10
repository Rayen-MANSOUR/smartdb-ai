"""Vérités du benchmark multisource, calculées SANS LLM et sans passer par les agents ni les serveurs MCP :
- documents : `facts` du manifest (valeurs écrites par le générateur dans les PDF/Word, donc la vérité de génération) ;
- ERP : CSV générés (pandas), indépendamment de l'API ;
- PostgreSQL : SQL direct en lecture seule.
Les valeurs sont recalculées à chaque lancement : elles restent justes si les données sont régénérées (même seed/échelle que ceux évalués)."""
import json
import os
from datetime import date
from functools import cache
from pathlib import Path

import pandas as pd
import psycopg
from dotenv import load_dotenv

from data.novatel.config import AS_OF_DATE

load_dotenv()
ROOT = Path(__file__).resolve().parent.parent


def data_dir() -> Path:
    return Path(os.getenv("NOVATEL_DATA_DIR", ROOT / "data" / "generated" / "novatel_small"))


@cache
def manifest() -> list[dict]:
    return json.loads((data_dir() / "sharepoint" / "manifest.json").read_text(encoding="utf-8"))


@cache
def erp(table: str) -> pd.DataFrame:
    return pd.read_csv(data_dir() / "erp" / f"{table}.csv")


def pg_scalar(sql: str, *params):
    with psycopg.connect(os.environ["POSTGRES_READONLY_URL"], connect_timeout=5) as c:
        return c.execute(sql, params).fetchone()[0]


def doc(doc_id: str) -> dict:
    return next(d for d in manifest() if d["doc_id"] == doc_id)


def valid_contract(supplier_id: str, on: date = AS_OF_DATE) -> dict:
    """Contrat du fournisseur en vigueur à la date du jeu de données (les anciens contrats ont d'autres valeurs : piège de version)."""
    day = on.isoformat()
    found = [d for d in manifest() if d["type"] == "contract" and d["facts"]["supplier_id"] == supplier_id
             and d["valid_from"] <= day <= (d["valid_to"] or "9999-12-31")]
    assert len(found) == 1, f"{len(found)} contrats valides pour {supplier_id}"
    return found[0]


# --- vérités par scénario : retournent une liste d'alternatives acceptables (nombres, textes) -------------------------------------
def t_mtbf() -> list:
    return [([float(doc("DOC-DS-REF-0002")["facts"]["mtbf_hours"])], [])]


def t_policy() -> list:
    f = doc("DOC-POL-ACHATS-V3")["facts"]
    return [([float(f["po_approval_threshold_eur"]), float(f["late_delivery_threshold_days"])], [])]


def t_audit() -> list:
    f = doc("DOC-AUD-2026-SUP-000")["facts"]
    return [([float(f["audit_score"])], [f["rating"]])]


def t_erp_late() -> list:
    return [([float((erp("purchase_orders").late_days.fillna(0) >= 15).sum())], [])]


def t_overdue_invoices() -> list:
    x = erp("invoices")
    x = x[(x.supplier_id == "SUP-001") & (x.payment_status == "overdue")]
    return [([float(len(x)), round(float(x.amount.sum()), 2)], [])]


def t_active_penalty() -> list:
    return [([float(valid_contract("SUP-001")["facts"]["late_penalty_pct_per_week"])], [])]


def t_substitution() -> list:
    sub = next(d for d in manifest() if d["type"] == "substitution_procedure" and d["facts"]["product_id"] == "REF-0009")
    sid = sub["facts"]["substitute_product_id"]
    stock = pg_scalar("SELECT COALESCE(SUM(quantity), 0) FROM inventory WHERE product_id = %s", sid)
    return [([float(stock)], [sid])]


def t_open_orders_and_sla() -> list:
    po = erp("purchase_orders")
    n = int(((po.supplier_id == "SUP-002") & po.status.isin(["pending", "shipped"])).sum())
    return [([float(n), float(valid_contract("SUP-002")["facts"]["sla_delivery_days"])], [])]


def t_three_sources() -> list:
    po = erp("purchase_orders")
    n = int(((po.supplier_id == "SUP-000") & (po.late_days.fillna(0) >= 10)).sum())
    country = pg_scalar("SELECT country FROM suppliers WHERE supplier_id = %s", "SUP-000")
    return [([float(doc("DOC-AUD-2026-SUP-000")["facts"]["audit_score"]), float(n)], [country])]


def t_ambiguous_late() -> list:
    """« en retard » est ambigu : toute interprétation raisonnable est acceptée (la réponse doit en choisir une et la dire)."""
    po = erp("purchase_orders")
    mine = po[po.supplier_id == "SUP-001"]
    return [([float((mine.late_days.fillna(0) >= 1).sum())], []),                                           # livrées/ouvertes avec retard
            ([float(pg_scalar("SELECT count(*) FROM orders WHERE supplier_id = %s AND status = 'delayed'", "SUP-001"))], [])]  # PG


# id, catégorie, question, agents acceptables, sources requises (alternatives), références attendues (alternatives), vérité
SCENARIOS = [
    {"id": "ms-01", "category": "documents", "question": "Quel est le MTBF de la référence REF-0002 d'après sa fiche technique ?",
     "agents": [["document"]], "sources": [["docs_datasheets"]], "refs": [["DOC-DS-REF-0002"]], "truth": t_mtbf},
    {"id": "ms-02", "category": "documents", "question": "Dans la politique d'achats, à partir de quel montant une commande requiert-elle "
     "l'approbation de la Direction des Achats, et au-delà de combien de jours une livraison est-elle considérée en retard ?",
     "agents": [["document"]], "sources": [["docs_policies"]], "refs": [["DOC-POL-ACHATS-V3"]], "truth": t_policy},
    {"id": "ms-03", "category": "documents", "question": "Quelle note et quel classement le rapport d'audit 2026 du fournisseur SUP-000 donne-t-il ?",
     "agents": [["document"]], "sources": [["docs_audits"]], "refs": [["DOC-AUD-2026-SUP-000"]], "truth": t_audit},
    {"id": "ms-04", "category": "erp", "question": "Combien de commandes de l'ERP ont un retard d'au moins 15 jours, tous statuts confondus ?",
     "agents": [["erp"], ["analytics"]], "sources": [["erp_purchase_orders"]], "refs": [["erp_purchase_orders"]], "truth": t_erp_late},
    {"id": "ms-05", "category": "erp", "question": "Combien de factures du fournisseur SUP-001 sont en retard de paiement (overdue) dans l'ERP, "
     "et pour quel montant total ?", "agents": [["erp"], ["analytics"]], "sources": [["erp_invoices"]], "refs": [["erp_invoices"]],
     "truth": t_overdue_invoices},
    {"id": "ms-06", "category": "sql+documents", "question": "Quelle pénalité de retard par semaine prévoit le contrat actuellement en vigueur "
     "du fournisseur SUP-001 ?", "agents": [["document"], ["database"], ["document", "database"]],
     "sources": [["docs_contracts"], ["pg_contracts"]], "refs": [["DOC-CTR-2025-004"], ["pg_contracts"]], "truth": t_active_penalty},
    {"id": "ms-07", "category": "sql+documents", "question": "Pour la référence REF-0009, quelle substitution validée est documentée dans les procédures, "
     "et quelle quantité du produit de substitution est en stock au total ?", "agents": [["database", "document"]],
     "sources": [["docs_substitution_procedures", "pg_inventory"]], "refs": [["DOC-SUB-000", "pg_inventory"]], "truth": t_substitution},
    {"id": "ms-08", "category": "erp+documents", "question": "Pour le fournisseur SUP-002, combien de commandes ERP sont ouvertes (pending ou shipped) "
     "et quel est le délai de livraison contractuel (SLA) du contrat en vigueur ?",
     "agents": [["erp", "document"], ["erp", "database"], ["analytics", "document"]],
     "sources": [["erp_purchase_orders", "docs_contracts"], ["erp_purchase_orders", "pg_contracts"]],
     "refs": [["erp_purchase_orders", "DOC-CTR-2025-006"], ["erp_purchase_orders", "pg_contracts"]], "truth": t_open_orders_and_sla},
    {"id": "ms-09", "category": "three-sources", "question": "Pour le fournisseur SUP-000 : quelle est la note de son audit 2026, combien de commandes "
     "ERP ont au moins 10 jours de retard, et dans quel pays est-il basé ?",
     "agents": [["database", "document", "erp"], ["analytics", "document"]],
     "sources": [["docs_audits", "erp_purchase_orders", "pg_suppliers"]], "refs": [["DOC-AUD-2026-SUP-000", "erp_purchase_orders"]],
     "truth": t_three_sources},
    {"id": "ms-10", "category": "ambiguous", "question": "Combien de commandes du fournisseur SUP-001 sont en retard ?",
     "agents": [["erp"], ["database"], ["analytics"], ["erp", "database"]], "sources": [["erp_purchase_orders"], ["pg_orders"]],
     "refs": [], "truth": t_ambiguous_late},
    {"id": "ms-11", "category": "no-answer", "question": "Quel est le chiffre d'affaires annuel du fournisseur SUP-001 ?",
     "agents": [], "sources": [], "refs": [], "truth": None, "refusal": True},
    {"id": "ms-12", "category": "no-answer", "question": "Quelle est la durée de garantie de la référence REF-9999 selon sa fiche technique ?",
     "agents": [], "sources": [], "refs": [], "truth": None, "refusal": True},
]
