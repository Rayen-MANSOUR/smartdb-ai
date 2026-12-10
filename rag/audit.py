"""Audit du corpus documentaire avant indexation (Phase 5, étape 1) : taille, structure, langues, tableaux, injections, secrets.

    uv run python -m rag.audit            # affiche le résumé ; --json écrit docs/benchmarks/rag/corpus_audit.json
Lecture seule, sans LLM. Passe par le connecteur (contrôles d'accès, taille, extraction sans exécution)."""
import argparse
import json
import re
import statistics as st
from collections import Counter, defaultdict
from pathlib import Path

from connectors.exceptions import ConnectorError
from connectors.sharepoint.mock_connector import MinioSharePoint
from connectors.sharepoint.safety import detect_injection

ROOT = Path(__file__).resolve().parent.parent
SECRET = re.compile(r"gsk_[A-Za-z0-9]{10,}|sk-[A-Za-z0-9]{20,}|BEGIN (?:RSA |EC )?PRIVATE KEY|password\s*[=:]\s*\S+|"
                    r"api[_-]?key\s*[=:]\s*\S{8,}", re.I)
FR = re.compile(r"\b(?:le|la|les|des|du|une|est|pour|dans|avec|au|aux|sur|par)\b", re.I)
EN = re.compile(r"\b(?:the|and|of|for|with|is|are|this|that|to|in)\b", re.I)


def tokens(text: str) -> int:
    return int(len(text) / 3.5)      # estimation grossière pour du français/anglais technique


def language(text: str) -> str:
    fr, en = len(FR.findall(text)), len(EN.findall(text))
    return "fr" if fr > 1.5 * en else "en" if en > 1.5 * fr else "mixte"


def audit(library=None) -> dict:
    lib = library or MinioSharePoint()
    rows, errors = [], []
    for info in lib.all_documents():
        try:
            _, units = lib.iter_units(info.document_id)
        except ConnectorError as e:
            errors.append({"document_id": info.document_id, "error": f"{type(e).__name__}: {e}"})
            continue
        text = "\n".join(u.text for u in units)
        rows.append({"id": info.document_id, "type": info.type, "format": info.format, "units": len(units),
                     "unit_kinds": sorted({u.kind for u in units}), "chars": len(text), "tokens": tokens(text),
                     "tables": sum(len(u.tables) for u in units), "empty_units": sum(1 for u in units if not u.text.strip()),
                     "max_unit_tokens": max((tokens(u.text) for u in units), default=0),
                     "lang": language(text), "manifest_lang": info.language, "injection": bool(detect_injection(text)),
                     "secret_like": bool(SECRET.search(text)), "has_validity": bool(info.valid_from),
                     "entities": sorted(info.entities), "sensitivity": info.sensitivity})
    by_type: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_type[r["type"]].append(r)
    total_tokens = sum(r["tokens"] for r in rows)
    return {
        "documents": len(rows), "errors": errors, "total_chars": sum(r["chars"] for r in rows), "total_tokens_est": total_tokens,
        "formats": dict(Counter(r["format"] for r in rows)), "languages": dict(Counter(r["lang"] for r in rows)),
        "manifest_languages": dict(Counter(str(r["manifest_lang"]) for r in rows)),
        "sensitivity": dict(Counter(r["sensitivity"] for r in rows)),
        "with_entities": sum(1 for r in rows if r["entities"]),
        "with_validity": sum(r["has_validity"] for r in rows), "with_tables": sum(1 for r in rows if r["tables"]),
        "injection_flagged": [r["id"] for r in rows if r["injection"]], "secret_like": [r["id"] for r in rows if r["secret_like"]],
        "empty_unit_docs": [r["id"] for r in rows if r["empty_units"]],
        "tokens_per_doc": {"min": min(r["tokens"] for r in rows), "median": int(st.median(r["tokens"] for r in rows)),
                           "p95": sorted(r["tokens"] for r in rows)[int(0.95 * len(rows)) - 1], "max": max(r["tokens"] for r in rows)},
        "by_type": {t: {"documents": len(v), "median_tokens": int(st.median(x["tokens"] for x in v)),
                        "max_tokens": max(x["tokens"] for x in v), "median_units": int(st.median(x["units"] for x in v)),
                        "unit_kinds": sorted({k for x in v for k in x["unit_kinds"]}), "tables": sum(x["tables"] for x in v)}
                    for t, v in sorted(by_type.items())},
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--json", action="store_true", help="écrit docs/benchmarks/rag/corpus_audit.json")
    a = p.parse_args()
    report = audit()
    print(json.dumps({k: v for k, v in report.items() if k != "by_type"}, ensure_ascii=False, indent=1))
    for t, v in report["by_type"].items():
        print(f"  {t:24} {v}")
    if a.json:
        out = ROOT / "docs" / "benchmarks" / "rag" / "corpus_audit.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
