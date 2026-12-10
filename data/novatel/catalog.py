"""Catalogue V2 : toutes les sources (tables PostgreSQL, fichiers du datalake, documents SharePoint, API ERP).

Compatible V1 : mêmes champs (`source_id`, `type`, `storage`, `location`, `domain`, `description`, `columns`, `join_keys`, `access`),
mêmes `source_id` pour les sources existantes (`pg_<table>`, `consumption_2025`...). Champs ajoutés : `relations` (jointures explicites),
`queryable` (exposée aux agents), `mcp_server` et `capabilities` (Source Registry : quel serveur MCP lit la source, et quoi y faire), `owner`, `sensitivity`, `refresh`, `as_of`, `column_types`, `primary_key`, `entities` (documents).
`join_keys` ne contient plus que les colonnes qui participent réellement à une relation.
"""
import json
from pathlib import Path

import psycopg

from data.novatel.config import AS_OF_DATE

OWNERS = {"supply_chain": "Supply Chain", "achats": "Achats", "maintenance": "Maintenance"}
CONFIDENTIAL = {"pg_contracts", "pg_contract_items", "price_history", "supplier_scorecards", "budget_achats_2026", "docs_contracts",
                "docs_audits", "erp_invoices", "erp_price_lists"}

# Clés partagées entre sources : colonne -> source cible (pour les fichiers, documents et API, qui n'ont pas de clés étrangères SQL).
SHARED_KEYS = {"product_id": "pg_products", "supplier_id": "pg_suppliers", "warehouse_id": "pg_warehouses", "asset_id": "pg_assets",
               "site_id": "pg_sites", "contract_id": "pg_contracts", "po_number": "pg_orders", "family_code": "pg_product_families"}

# Source Registry : serveur MCP qui lit chaque type de stockage, et ce qu'on peut y faire (informatif pour Discovery et le Supervisor)
MCP_SERVER = {"postgres": "database", "minio": "storage", "sharepoint": "sharepoint", "erp": "erp"}
CAPABILITIES = {
    "postgres": ["sql_select", "join", "aggregate"],
    "minio": ["file_query", "aggregate", "cross_source_join"],
    "sharepoint": ["document_search", "document_read", "entity_lookup"],
    "erp": ["list", "filter", "paginate", "cross_source_join"],
}

PG = {  # table -> (domaine, description)
    "suppliers": ("achats", "Fournisseurs : pays, niveau (tier), risque, délais de paiement, score de fiabilité mesuré sur les livraisons"),
    "warehouses": ("supply_chain", "Entrepôts : ville, région, capacité, type (central ou régional)"),
    "product_families": ("supply_chain", "Familles d'équipements télécoms (5G, 4G, Fibre, Routeur, Antenne)"),
    "products": ("supply_chain", "Équipements : catégorie, famille, coût unitaire, fournisseur, délai d'approvisionnement, cycle de vie, criticité"),
    "inventory": ("supply_chain", "Stock actuel par produit et entrepôt : quantité, stock de sécurité, stock réservé, point de commande"),
    "orders": ("achats", "Commandes fournisseurs : quantité, prix, statut (pending, shipped, delivered, delayed, cancelled), dates prévue et réelle"),
    "contracts": ("achats", "Contrats fournisseurs : période, délai de livraison contractuel (SLA), pénalités de retard, Incoterm, statut"),
    "contract_items": ("achats", "Prix négociés par contrat et par produit, quantité minimale"),
    "product_substitutions": ("maintenance", "Règles de substitution entre produits : compatibilité, conditions, validée ou non"),
    "sites": ("maintenance", "Sites réseau (pylône, shelter, NRO) : ville, région, date de mise en service"),
    "assets": ("maintenance", "Équipements installés sur les sites : produit, numéro de série, firmware, statut"),
    "failure_codes": ("maintenance", "Codes de panne par famille d'équipements"),
    "work_orders": ("maintenance", "Interventions de maintenance préventives et correctives : dates, statut, code de panne, équipe"),
    "work_order_parts": ("maintenance", "Pièces consommées par intervention, avec l'entrepôt de prélèvement"),
    "incidents": ("maintenance", "Incidents : pannes terrain, retards de livraison, défauts qualité, dommages de stock ; gravité et statut"),
}

FILES = [  # (source_id, clé relative, type, domaine, description)
    ("consumption_2024", "datalake/supply_chain/consumption_2024.csv", "csv", "supply_chain", "Consommation mensuelle réelle par produit en 2024"),
    ("consumption_2025", "datalake/supply_chain/consumption_2025.csv", "csv", "supply_chain", "Consommation mensuelle réelle par produit en 2025"),
    ("consumption_2026", "datalake/supply_chain/consumption_2026.csv", "csv", "supply_chain",
     "Consommation mensuelle réelle par produit en 2026 (janvier à novembre)"),
    ("demand_forecast_2027", "datalake/supply_chain/demand_forecast_2027.xlsx", "excel", "supply_chain",
     "Prévisions mensuelles de consommation par produit pour 2027"),
    ("safety_stock", "datalake/supply_chain/safety_stock.xlsx", "excel", "supply_chain",
     "Stock de sécurité par produit (somme des stocks de sécurité de tous les entrepôts)"),
    ("consumption_history", "datalake/supply_chain/consumption_history.parquet", "parquet", "supply_chain",
     "Historique 2022-2026 de la consommation mensuelle par produit, source `supply` (approvisionnement) ou `maintenance` (pièces posées)"),
    ("demand_forecast_v2", "datalake/supply_chain/demand_forecast_v2.parquet", "parquet", "supply_chain",
     "Prévisions 2027 version 2 avec intervalle bas/haut et version du modèle"),
    ("price_history", "datalake/procurement/price_history.parquet", "parquet", "achats",
     "Prix négocié en vigueur chaque mois, par produit et fournisseur"),
    ("supplier_scorecards", "datalake/procurement/supplier_scorecard_*.xlsx", "excel", "achats",
     "Scorecards fournisseurs trimestrielles (2024T1 à 2026T3) : livraisons, taux de livraison à l'heure, défauts, scores"),
    ("network_alarms", "datalake/maintenance/network_alarms.parquet", "parquet", "maintenance",
     "Alarmes réseau horodatées par équipement et site (gros volume) ; des rafales précèdent les pannes"),
    ("budget_achats_2026", "sharepoint/Achats/Budget/Budget_achats_2026.xlsx", "excel", "achats",
     "Budget achats 2026 par famille d'équipements et par trimestre"),
]

DOCS = [  # (source_id, types du manifeste, dossier, domaine, description)
    ("docs_contracts", ["contract"], "Achats/Contrats", "achats", "Contrats fournisseurs PDF : SLA, pénalités, Incoterm, grille de prix"),
    ("docs_audits", ["audit_report"], "Achats/Audits", "achats", "Rapports d'audit fournisseurs (Word) : constats, note, classement"),
    ("docs_policies", ["policy"], "Achats", "achats", "Politique d'achats : seuils d'approbation, mono-source, audit, retards"),
    ("docs_datasheets", ["datasheet"], "Maintenance/FichesTechniques", "maintenance",
     "Fiches techniques PDF : caractéristiques, MTBF, températures, avis firmware, fin de vie, remplacement recommandé"),
    ("docs_substitution_procedures", ["substitution_procedure"], "Maintenance/Procedures", "maintenance",
     "Procédures de substitution validées (Word) : produit remplacé, remplaçant, compatibilité, conditions"),
    ("docs_procedures", ["maintenance_procedure", "supply_procedure"], "Maintenance/Procedures + SupplyChain/Reglements", "maintenance",
     "Procédures de remplacement par famille et procédure de réapprovisionnement"),
]

ERP = [  # (source_id, endpoint, domaine, description)
    ("erp_purchase_orders", "purchase-orders", "achats",
     "ERP : commandes avec ETA courante (révisée si l'échéance est dépassée) ; statut delivered + late_days au lieu de delayed"),
    ("erp_shipments", "shipments", "supply_chain", "ERP : expéditions (transporteur, suivi, ETA)"),
    ("erp_goods_receipts", "goods-receipts", "supply_chain", "ERP : réceptions de marchandises (quantités reçues)"),
    ("erp_invoices", "invoices", "achats", "ERP : factures fournisseurs (quantité et prix facturés, échéance, statut de paiement)"),
    ("erp_price_lists", "price-lists", "achats", "ERP : prix catalogue en vigueur par fournisseur (contrat actif)"),
]


def introspect_postgres(url: str) -> dict[str, dict]:
    with psycopg.connect(url) as conn:
        cols = conn.execute("""SELECT table_name, column_name, data_type FROM information_schema.columns
                               WHERE table_schema = 'public' ORDER BY table_name, ordinal_position""").fetchall()
        pks = conn.execute("""SELECT tc.table_name, kcu.column_name FROM information_schema.table_constraints tc
                              JOIN information_schema.key_column_usage kcu USING (constraint_name, table_schema)
                              WHERE tc.constraint_type = 'PRIMARY KEY' AND tc.table_schema = 'public'
                              ORDER BY tc.table_name, kcu.ordinal_position""").fetchall()
        fks = conn.execute("""SELECT c.conrelid::regclass::text, a.attname, c.confrelid::regclass::text, af.attname
                              FROM pg_constraint c
                              JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = ANY(c.conkey)
                              JOIN pg_attribute af ON af.attrelid = c.confrelid AND af.attnum = ANY(c.confkey)
                              WHERE c.contype = 'f' AND c.connamespace = 'public'::regnamespace
                              ORDER BY 1, 2""").fetchall()
    out: dict[str, dict] = {}
    for t, c, ty in cols:
        out.setdefault(t, {"columns": {}, "pk": [], "fks": []})["columns"][c] = ty
    for t, c in pks:
        out[t]["pk"].append(c)
    for t, c, rt, rc in fks:
        out[t]["fks"].append((c, rt, rc))
    return out


def _shared_relations(source_id: str, columns: list[str]) -> list[dict]:
    """Relations d'une source non relationnelle : toute colonne portant un identifiant commun référence sa source de vérité."""
    return [{"column": c, "references": f"{SHARED_KEYS[c]}.{c}"} for c in columns if c in SHARED_KEYS and SHARED_KEYS[c] != source_id]


def build_catalog(pg: dict[str, dict], files_manifest: dict, docs_manifest: list[dict], erp_columns: dict[str, list[str]],
                  erp_base: str = "erp://erp/v1") -> list[dict]:
    as_of = AS_OF_DATE.isoformat()
    entries: list[dict] = []

    def base(source_id, type_, storage, location, domain, description, columns, **extra) -> dict:
        return {"source_id": source_id, "name": extra.pop("name", source_id), "type": type_, "storage": storage, "location": location,
                "domain": domain, "description": description, "columns": columns, "join_keys": [], "relations": [], "access": "read_only",
                "queryable": extra.pop("queryable", True), "mcp_server": MCP_SERVER[storage],
                "capabilities": CAPABILITIES[storage], "owner": OWNERS[domain],
                "sensitivity": "confidential" if source_id in CONFIDENTIAL else "internal", "refresh": "static", "as_of": as_of, **extra}

    for table in sorted(pg):
        info = pg[table]
        domain, desc = PG.get(table, ("supply_chain", ""))
        rels = [{"column": c, "references": f"pg_{rt}.{rc}"} for c, rt, rc in info["fks"]]
        entries.append(base(f"pg_{table}", "postgres_table", "postgres", f"telecom.public.{table}", domain, desc, list(info["columns"]),
                            name=table, column_types=info["columns"], primary_key=info["pk"], relations=rels))

    for source_id, location, type_, domain, desc in FILES:
        rel = location.split("/", 1)[1]
        key = rel if rel in files_manifest else next((k for k in files_manifest if k.startswith(rel.split("*")[0]) and "*" in rel), None)
        columns = files_manifest[key]["columns"] if key else _columns_from_docs(docs_manifest, source_id)
        name = location.rsplit("/", 1)[1]
        extra = {"multi_file": True} if "*" in location else {}
        entries.append(base(source_id, type_, "minio", location, domain, desc, columns, name=name,
                            relations=_shared_relations(source_id, columns), **extra))

    for source_id, types, folder, domain, desc in DOCS:
        mine = [d for d in docs_manifest if d["type"] in types]
        ents: dict[str, set] = {}
        for d in mine:
            for k, v in d["entities"].items():
                ents.setdefault(k, set()).update(v)
        facts = sorted({k for d in mine for k in d["facts"]})
        entries.append(base(source_id, "document_collection", "sharepoint", f"sharepoint/{folder}", domain, desc, [],
                            access="document_search", document_count=len(mine), document_formats=sorted({d["format"] for d in mine}),
                            entities=sorted(ents), key_facts=facts,
                            relations=[{"column": k, "references": f"{SHARED_KEYS[k]}.{k}"} for k in sorted(ents) if k in SHARED_KEYS]))

    for source_id, endpoint, domain, desc in ERP:
        columns = erp_columns[source_id.removeprefix("erp_")]
        entries.append(base(source_id, "api", "erp", f"{erp_base}/{endpoint}", domain, desc, columns, access="api_read_only",
                            relations=_shared_relations(source_id, columns)))

    # join_keys = colonnes réellement engagées dans une relation (sortante ou entrante)
    incoming: dict[str, set] = {}
    for e in entries:
        for r in e["relations"]:
            src, col = r["references"].split(".")
            incoming.setdefault(src, set()).add(col)
    for e in entries:
        e["join_keys"] = sorted({r["column"] for r in e["relations"]} | (incoming.get(e["source_id"], set()) & set(e["columns"])))
    return entries


def _columns_from_docs(docs_manifest: list[dict], source_id: str) -> list[str]:
    return {"budget_achats_2026": ["family_code", "year", "quarter", "budget_eur"]}.get(source_id, [])


def load_manifests(out: Path) -> tuple[dict, list[dict], dict[str, list[str]]]:
    files = json.loads((out / "manifest.json").read_text(encoding="utf-8"))["files"]
    docs = json.loads((out / "sharepoint" / "manifest.json").read_text(encoding="utf-8"))
    erp = {p.stem: p.read_text(encoding="utf-8").splitlines()[0].split(",") for p in (out / "erp").glob("*.csv")}
    return files, docs, erp


def write_catalog(out: Path, pg_url: str, dest: Path) -> list[dict]:
    files, docs, erp = load_manifests(out)
    catalog = build_catalog(introspect_postgres(pg_url), files, docs, erp)
    dest.write_text(json.dumps(catalog, indent=2, ensure_ascii=False), encoding="utf-8")
    return catalog
