"""CLI : python -m data.novatel --scale small --seed 42 [--out data/generated/novatel]"""
import argparse
import hashlib
import json
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv

from data.novatel.commerce import build_commerce
from data.novatel.config import AS_OF_DATE, DEFAULT_SEED, SCALES, get_scale
from data.novatel.documents import build_documents
from data.novatel.erp import build_erp
from data.novatel.files import build_files, write_files
from data.novatel.maintenance import build_maintenance
from data.novatel.reference import build_reference
from data.novatel.sharepoint import validate_sharepoint, write_sharepoint
from data.novatel.validate import validate_commerce, validate_erp, validate_files, validate_maintenance, validate_reference
from data.novatel.writers import exportable, load_postgres

load_dotenv()
DEFAULT_PG_URL = "postgresql://smartdb:smartdb@localhost:5432/telecom"


def build_all(scale_name: str, seed: int, with_files: bool = False) -> tuple[dict, dict]:
    """Construit toutes les tables PostgreSQL et les artefacts (fichiers, vérité terrain), puis valide les invariants."""
    scale = get_scale(scale_name)
    ref = build_reference(scale, seed)
    errors = validate_reference(ref)
    commerce, art = build_commerce(scale, seed, ref)
    maint = build_maintenance(scale, seed, ref, commerce)
    tables = {**ref, **commerce, **maint}
    errors += validate_commerce(ref, commerce, art)
    errors += validate_maintenance(tables)
    if with_files:
        art["files"] = build_files(scale, seed, tables, art)
        errors += validate_files(tables, art, art["files"])
        art["erp"], erp_anomalies = build_erp(seed, tables)
        errors += validate_erp(tables, art["erp"], erp_anomalies)
        art["anomalies"] = art["anomalies"] + erp_anomalies
    if errors:
        raise SystemExit("Données incohérentes :\n- " + "\n- ".join(errors))
    return tables, art


def generate(scale_name: str, seed: int, out: Path) -> dict:
    tables, art = build_all(scale_name, seed, with_files=True)
    out.mkdir(parents=True, exist_ok=True)
    (out / "ground_truth").mkdir(exist_ok=True)
    files = {}

    def write(name: str, df, sub: str = "") -> None:
        path = out / sub / f"{name}.csv"
        exportable(df).to_csv(path, index=False, lineterminator="\n")
        files[f"{sub}{name}" if not sub else f"{sub}/{name}"] = {"rows": len(df), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}

    for name, df in tables.items():
        write(name, df)
    for name in ["consumption", "demand_forecast_2027", "safety_stock"]:
        write(name, art[name])
    write("stock_balance", art["stock_balance"], "ground_truth")

    file_manifest = write_files(art["files"], out / "files")
    erp_manifest = {}
    for name, df in art["erp"].items():
        (out / "erp").mkdir(exist_ok=True)
        df.to_csv(out / "erp" / f"{name}.csv", index=False, lineterminator="\n")
        erp_manifest[name] = len(df)
    docs, doc_anomalies = build_documents(seed, tables)
    doc_manifest = write_sharepoint(docs, out / "sharepoint")
    doc_errors = validate_sharepoint(docs, out / "sharepoint", tables)
    if doc_errors:
        raise SystemExit("Documents incohérents :\n- " + "\n- ".join(doc_errors))
    anomalies = art["anomalies"] + doc_anomalies
    (out / "ground_truth" / "anomalies.json").write_text(json.dumps(anomalies, indent=2, ensure_ascii=False), encoding="utf-8")
    by_type = pd.Series([d["type"] for d in doc_manifest]).value_counts().to_dict()
    manifest = {"scale": scale_name, "seed": seed, "as_of_date": AS_OF_DATE.isoformat(), "stage": "1.7-erp",
                "anomalies": pd.Series([x["type"] for x in anomalies]).value_counts().to_dict(),
                "documents": {"count": len(doc_manifest), "by_type": by_type}, "erp": erp_manifest, "files": file_manifest, "tables": files}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def main() -> None:
    ap = argparse.ArgumentParser(description="Générateur NovaTel (étape 1.4 : référentiels, flux commerciaux, maintenance)")
    ap.add_argument("--scale", choices=list(SCALES), default="small")
    ap.add_argument("--seed", type=int, default=DEFAULT_SEED)
    ap.add_argument("--out", type=Path, default=Path("data/generated/novatel"))
    ap.add_argument("--load", action="store_true", help="vide puis charge PostgreSQL (POSTGRES_URL) : REMPLACE les données existantes")
    ap.add_argument("--upload", action="store_true", help="envoie les fichiers dans MinIO (bucket datalake), écrase les mêmes clés")
    ap.add_argument("--catalog", action="store_true", help="régénère data/catalog.json (introspection de PostgreSQL + fichiers générés)")
    ap.add_argument("--catalog-only", action="store_true",
                    help="régénère seulement data/catalog.json à partir des données déjà générées dans --out (ne régénère PAS les données)")
    ap.add_argument("--once", action="store_true", help="ne fait rien si --out contient déjà un manifest.json (démarrages Docker répétés)")
    a = ap.parse_args()
    if a.once and (a.out / "manifest.json").exists():
        print(f"Données déjà présentes dans {a.out} : rien à faire (--once).")
        return
    if a.catalog_only:
        import os as _os

        from data.novatel.catalog import write_catalog
        cat = write_catalog(a.out, _os.getenv("POSTGRES_URL", DEFAULT_PG_URL), Path("data/catalog.json"))
        print(f"Catalogue : {len(cat)} sources ({sum(e['queryable'] for e in cat)} exposées aux agents).")
        return
    m = generate(a.scale, a.seed, a.out)
    if a.load:
        import os
        tables, _ = build_all(a.scale, a.seed)
        load_postgres(tables, os.getenv("POSTGRES_URL", DEFAULT_PG_URL))
        print("PostgreSQL chargé.")
    if a.catalog:
        import os as _os

        from data.novatel.catalog import write_catalog
        cat = write_catalog(a.out, _os.getenv("POSTGRES_URL", DEFAULT_PG_URL), Path("data/catalog.json"))
        print(f"Catalogue : {len(cat)} sources ({sum(e['queryable'] for e in cat)} interrogeables).")
    if a.upload:
        from data.novatel.upload import upload_files
        print(f"{upload_files(a.out / 'files')} fichiers envoyés dans MinIO (bucket datalake).")
        print(f"{upload_files(a.out / 'sharepoint', 'sharepoint')} documents envoyés dans MinIO (bucket sharepoint).")
    print({k: v["rows"] for k, v in m["tables"].items()}, "->", a.out)


if __name__ == "__main__":
    main()
