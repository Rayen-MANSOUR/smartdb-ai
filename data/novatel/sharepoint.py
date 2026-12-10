"""Écriture du SharePoint simulé (dossier local + manifest.json) et vérification des fichiers écrits."""
import json
from pathlib import Path

import pandas as pd

from data.novatel.documents import Doc
from data.novatel.render import FIXED_TIME, extract_text, normalize, render_docx, render_pdf


def write_sharepoint(docs: list[Doc], out: Path) -> list[dict]:
    manifest = []
    for d in docs:
        path = out / d.path
        if d.format == "pdf":
            render_pdf(d.blocks, path, d.title)
        elif d.format == "docx":
            render_docx(d.blocks, path, d.title)
        elif d.format == "xlsx":
            path.parent.mkdir(parents=True, exist_ok=True)
            with pd.ExcelWriter(path, engine="openpyxl") as xw:
                d.table.to_excel(xw, index=False, sheet_name="budget_2026")
                xw.book.properties.created = xw.book.properties.modified = FIXED_TIME
        manifest.append({"doc_id": d.doc_id, "path": d.path, "type": d.type, "format": d.format, "domain": d.domain, "title": d.title,
                         "language": "fr", "entities": d.entities, "facts": d.facts,
                         "valid_from": d.valid_from.isoformat() if d.valid_from else None,
                         "valid_to": d.valid_to.isoformat() if d.valid_to else None})
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    return manifest


def validate_sharepoint(docs: list[Doc], out: Path, t: dict[str, pd.DataFrame]) -> list[str]:
    """Relit chaque fichier écrit et contrôle faits, identifiants et cohérence avec PostgreSQL."""
    errors: list[str] = []
    if len({d.doc_id for d in docs}) != len(docs) or len({d.path for d in docs}) != len(docs):
        errors.append("doc_id ou chemins en doublon")
    for d in docs:
        path = out / d.path
        if not path.exists():
            errors.append(f"{d.doc_id} : fichier absent")
            continue
        if d.format in ("pdf", "docx"):
            text = extract_text(path)
            missing = [c for c in d.checks if normalize(c) not in text]
            if missing:
                errors.append(f"{d.doc_id} : faits absents du fichier : {missing[:3]}")
            if not text:
                errors.append(f"{d.doc_id} : fichier vide")
        else:
            back = pd.read_excel(path)
            if len(back) != len(d.table) or int(back.budget_eur.sum()) != d.facts["total_budget_eur"]:
                errors.append(f"{d.doc_id} : contenu Excel différent")

    ids = {"product_id": set(t["products"].product_id), "supplier_id": set(t["suppliers"].supplier_id),
           "contract_id": set(t["contracts"].contract_id), "sub_id": set(t["product_substitutions"].sub_id),
           "family_code": set(t["product_families"].family_code)}
    for d in docs:
        for key, values in d.entities.items():
            if not set(values) <= ids[key]:
                errors.append(f"{d.doc_id} : {key} inconnu {sorted(set(values) - ids[key])[:2]}")

    by_id = {d.doc_id: d for d in docs}
    for c in t["contracts"].itertuples():  # faits du document == colonnes PostgreSQL
        d = by_id.get(c.doc_id)
        if d is None:
            errors.append(f"contrat {c.contract_id} sans document")
            continue
        f = d.facts
        if (f["sla_delivery_days"], f["late_penalty_pct_per_week"], f["penalty_cap_pct"], f["incoterm"], f["status"]) != \
                (c.sla_delivery_days, float(c.late_penalty_pct_per_week), float(c.penalty_cap_pct), c.incoterm, c.status):
            errors.append(f"{c.contract_id} : le document diffère de PostgreSQL")
    subs = t["product_substitutions"]
    for s in subs[subs.validated].itertuples():
        if s.doc_id not in by_id:
            errors.append(f"substitution {s.sub_id} validée sans procédure")
    return errors
