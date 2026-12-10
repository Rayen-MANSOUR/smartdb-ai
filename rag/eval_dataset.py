"""Jeu de référence de la récupération documentaire, INDÉPENDANT du système de récupération.

Les vérités viennent de la génération des données : `facts` et métadonnées du manifest (jamais indexés), référentiel des familles,
catalogue produits. Les requêtes sont produites par gabarits sur l'ensemble des documents (pas de sélection manuelle de questions
faciles) ; un découpage dev/test déterministe (hachage de la clé de requête) permet de régler sur `dev` et de rapporter sur `test`.

Un document est « pertinent » pour une requête s'il figure dans `gold`. Un passage « porte la réponse » s'il appartient à un document
pertinent et contient une des formes textuelles de la valeur attendue (`answer_forms`)."""
import csv
import hashlib
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from data.novatel.reference import FAMILIES

ROOT = Path(__file__).resolve().parent.parent
PER_CATEGORY_SAMPLE = 24


@dataclass
class Query:
    qid: str
    category: str
    kind: str                       # id | name | semantic | negative
    text: str
    gold: list[str]                 # document_id pertinents ([] : aucune réponse dans le corpus)
    answer_forms: list[str] = field(default_factory=list)
    filters: dict = field(default_factory=dict)
    split: str = "dev"


def data_dir() -> Path:
    return Path(os.getenv("NOVATEL_DATA_DIR", ROOT / "data" / "generated" / "novatel_small"))


def value_forms(v) -> list[str]:
    """Formes sous lesquelles une valeur peut apparaître dans un document français."""
    if v is None:
        return []
    if isinstance(v, str):
        return [v]
    if isinstance(v, float) and not v.is_integer():
        s = f"{v:g}"
        return [s.replace(".", ","), s]
    n = int(v)
    return [str(n), f"{n:,}".replace(",", " "), f"{n:,}".replace(",", "\u202f")] if n >= 1000 else [str(n)]


def _split(key: str) -> str:
    return "test" if int(hashlib.sha1(key.encode()).hexdigest(), 16) % 2 else "dev"


def _sample(items: list, n: int) -> list:
    """Échantillon déterministe, réparti sur toute la liste (pas les n premiers)."""
    if len(items) <= n:
        return items
    step = len(items) / n
    return [items[int(i * step)] for i in range(n)]


def build(manifest: list[dict] | None = None, products: dict[str, dict] | None = None) -> list[Query]:
    d = data_dir()
    manifest = manifest if manifest is not None else json.loads((d / "sharepoint" / "manifest.json").read_text(encoding="utf-8"))
    if products is None:
        with (d / "products.csv").open(encoding="utf-8") as f:
            products = {r["product_id"]: r for r in csv.DictReader(f)}
    by_type: dict[str, list[dict]] = {}
    for m in manifest:
        by_type.setdefault(m["type"], []).append(m)
    families = {code: label for code, label, *_ in FAMILIES}
    names = {m["entities"]["supplier_id"][0]: m["facts"]["supplier_name_written"] for m in by_type.get("audit_report", [])
             if m["facts"].get("supplier_name_written")}
    out: list[Query] = []

    def add(category, kind, text, gold, forms=(), filters=None):
        qid = f"{category}-{len([q for q in out if q.category == category]) + 1:03d}"
        out.append(Query(qid, category, kind, text, list(gold), [f for v in forms for f in value_forms(v)], filters or {}, _split(text)))

    for m in _sample(by_type.get("datasheet", []), PER_CATEGORY_SAMPLE):
        ref, f = m["entities"]["product_id"][0], m["facts"]
        add("datasheet_id", "id", f"Quel est le MTBF garanti de la référence {ref} ?", [m["doc_id"]], [f["mtbf_hours"]])
        add("datasheet_id", "id", f"Durée de garantie constructeur de {ref}", [m["doc_id"]], [f["warranty_years"]])
        model = products.get(ref, {}).get("name")
        if model:
            add("datasheet_name", "name", f"Quelle est la température maximale de fonctionnement du modèle {model} ?", [m["doc_id"]],
                [f["max_temp_c"]])
    for m in by_type.get("contract", []):
        c, f = m["entities"]["contract_id"][0], m["facts"]
        add("contract_id", "id", f"Quelle est la pénalité de retard du contrat {c} ?", [m["doc_id"]], [f["late_penalty_pct_per_week"]])
        add("contract_id", "id", f"Quel est le délai de paiement prévu au contrat {c} ?", [m["doc_id"]], [f["payment_terms_days"]])
    by_supplier: dict[str, list[dict]] = {}
    for m in by_type.get("contract", []):
        by_supplier.setdefault(m["entities"]["supplier_id"][0], []).append(m)
    for sup, ms in sorted(by_supplier.items()):
        if sup in names:
            add("contract_supplier", "name", f"Quel est le délai de livraison contractuel (SLA) du fournisseur {names[sup]} ?",
                [m["doc_id"] for m in ms], [m["facts"]["sla_delivery_days"] for m in ms])
    for m in by_type.get("audit_report", []):
        sup, f = m["entities"]["supplier_id"][0], m["facts"]
        if str(f.get("audit_date", "")).startswith("2026") and sup in names:
            who = names[sup]
            add("audit_name", "name", f"Quelle note d'audit a obtenu le fournisseur {who} en 2026 ?", [m["doc_id"]], [f["audit_score"]])
            add("audit_name", "name", f"Quel est le classement du fournisseur {who} d'après son dernier audit ?", [m["doc_id"]],
                [f"{f['rating']} (note"])
    subs: dict[str, list[dict]] = {}
    for m in by_type.get("substitution_procedure", []):
        subs.setdefault(m["facts"]["product_id"], []).append(m)
    for ref, ms in _sample(sorted(subs.items()), PER_CATEGORY_SAMPLE):
        add("substitution", "id", f"Par quelle référence peut-on remplacer {ref} d'après les procédures de substitution ?",
            [m["doc_id"] for m in ms], [m["facts"]["substitute_product_id"] for m in ms])
    for m in by_type.get("maintenance_procedure", []):
        fam = m["entities"]["family_code"][0]
        add("maintenance_semantic", "semantic",
            f"Quelle est la durée d'intervention estimée pour le remplacement d'une {families[fam].lower()} ?", [m["doc_id"]],
            [m["facts"]["estimated_duration_hours"]])
    policy_questions = [
        ("À partir de quel montant une commande doit-elle être approuvée par la Direction des Achats ?", "po_approval_threshold_eur"),
        ("Au bout de combien de jours une livraison est-elle considérée comme en retard ?", "late_delivery_threshold_days"),
        ("Quelle part maximale des achats d'une famille un seul fournisseur peut-il représenter ?", "single_source_max_share_pct"),
    ]
    for pol in by_type.get("policy", []):
        for question, fact in policy_questions:
            add("policy", "semantic", question, [pol["doc_id"]], [pol["facts"][fact]])
    for sp in by_type.get("supply_procedure", []):
        add("policy", "semantic", "À quelle fréquence la revue des stocks est-elle réalisée ?", [sp["doc_id"]],
            [sp["facts"]["review_frequency_days"]])
    for text in ("Quelle est la durée de garantie de la référence REF-9999 ?", "Quelle est la politique de télétravail de l'entreprise ?",
                 "Quel est le chiffre d'affaires annuel du fournisseur SUP-001 ?", "Comment configurer le pare-feu du routeur de bordure ?",
                 "Quel est le menu de la cantine cette semaine ?", "Quelle est la procédure de congés payés ?",
                 "Quel est le cours de l'action NovaTel ?", "Qui est le directeur général de NovaTel Networks ?"):
        add("negative", "negative", text, [])
    return out


def save(queries: list[Query], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps([q.__dict__ for q in queries], ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    qs = build()
    from collections import Counter
    print(len(qs), dict(Counter(q.category for q in qs)), dict(Counter(q.split for q in qs)))
    save(qs, ROOT / "docs" / "benchmarks" / "rag" / "retrieval_dataset.json")
