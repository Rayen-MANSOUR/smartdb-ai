import json
from pathlib import Path

import pandas as pd
import pytest

from data.novatel.cli import build_all, generate
from data.novatel.documents import POLICY, build_documents, contract_doc
from data.novatel.maintenance import FIRMWARE
from data.novatel.render import extract_text, latin1_safe, normalize
from data.novatel.sharepoint import validate_sharepoint, write_sharepoint


@pytest.fixture(scope="module")
def gen(tmp_path_factory):
    out = tmp_path_factory.mktemp("novatel")
    manifest = generate("tiny", 42, out)
    tables, _ = build_all("tiny", 42)
    docs = json.loads((out / "sharepoint" / "manifest.json").read_text(encoding="utf-8"))
    return out, manifest, tables, docs


def test_every_planned_document_exists_for_its_source_rows(gen):
    out, manifest, t, docs = gen
    by = pd.Series([d["type"] for d in docs]).value_counts().to_dict()
    p, subs = t["products"], t["product_substitutions"]
    assert by["contract"] == len(t["contracts"])
    assert by["substitution_procedure"] == int(subs.validated.sum())
    assert by["maintenance_procedure"] == len(t["product_families"])
    assert by["datasheet"] == int(((p.criticality == "A") | (p.lifecycle_status != "active")).sum())
    assert by["audit_report"] <= len(t["suppliers"]) and by["audit_report"] > 0
    assert {"policy", "supply_procedure", "budget"} <= set(by)


def test_every_doc_id_in_postgres_tables_exists_in_the_manifest(gen):
    _, _, t, docs = gen
    ids = {d["doc_id"] for d in docs}
    assert set(t["contracts"].doc_id) <= ids
    assert set(t["product_substitutions"].doc_id.dropna()) <= ids


def test_files_contain_their_facts_with_french_accents(gen):
    out, _, t, docs = gen
    root = out / "sharepoint"
    ds = next(d for d in docs if d["type"] == "datasheet")
    assert "Température de fonctionnement" in extract_text(root / ds["path"])
    c = next(d for d in docs if d["type"] == "contract")
    text = extract_text(root / c["path"])
    row = t["contracts"].set_index("contract_id").loc[c["entities"]["contract_id"][0]]
    assert f"{int(row.sla_delivery_days)} jours" in text  # même valeur que la colonne PostgreSQL
    for pid, price in list(c["facts"]["items"].items())[:3]:
        assert pid in text and f"{price:.2f}".replace(".", ",") in text


def test_contract_layouts_vary_but_facts_stay_identical(gen):
    _, _, t, docs = gen
    sup, prod = t["suppliers"].set_index("supplier_id", drop=False), t["products"].set_index("product_id", drop=False)
    layouts = set()
    for c in t["contracts"].itertuples(index=False):
        items = t["contract_items"][t["contract_items"].contract_id == c.contract_id]
        doc = contract_doc(42, pd.Series(c._asdict()), sup.loc[c.supplier_id], items, prod)
        layouts.add(doc.blocks[0][1].split()[0])
        assert doc.facts["sla_delivery_days"] == c.sla_delivery_days
    assert len(layouts) >= 2  # au moins deux mises en page différentes (utile pour évaluer le RAG)


def test_policy_facts_are_consistent_with_generated_data(gen):
    _, _, t, docs = gen
    d = next(x for x in docs if x["type"] == "policy")
    assert d["facts"] == POLICY
    inv = t["inventory"].merge(t["products"][["product_id"]], on="product_id")
    # le stock de sécurité = 1,5 mois de demande : la procédure de réapprovisionnement l'énonce
    proc = next(x for x in docs if x["type"] == "supply_procedure")
    assert proc["facts"]["safety_stock_months"] == 1.5 and len(inv) > 0


def test_firmware_advisory_matches_installed_assets(gen):
    """S9 : les équipements dont le firmware est inférieur à la version recommandée sont identifiables."""
    _, _, t, docs = gen
    vt = lambda v: tuple(int(x) for x in v.split("."))  # noqa: E731
    a = t["assets"].set_index("asset_id")
    ds = {d["entities"]["product_id"][0]: d["facts"] for d in docs if d["type"] == "datasheet" and d["facts"]["min_firmware"]}
    affected = [aid for aid, r in a.iterrows() if r.product_id in ds and vt(r.firmware_version) < vt(ds[r.product_id]["min_firmware"])]
    assert all(r.firmware_version in sum(FIRMWARE.values(), []) for r in a.itertuples())
    assert len(affected) > 0


def test_supplier_name_variants_are_logged_and_written(gen):
    out, _, _, docs = gen
    anomalies = json.loads((out / "ground_truth" / "anomalies.json").read_text(encoding="utf-8"))
    variants = [a for a in anomalies if a["type"] == "supplier_name_variant"]
    for v in variants:
        d = next(x for x in docs if x["doc_id"] == v["doc_id"])
        assert v["written"] in extract_text(out / "sharepoint" / d["path"]) and v["written"] != v["canonical"]
    assert {a["type"] for a in anomalies} >= {"price_off_contract"}


def test_text_is_deterministic_between_runs(tmp_path):
    generate("tiny", 42, tmp_path / "a")
    generate("tiny", 42, tmp_path / "b")
    ma = json.loads((tmp_path / "a/sharepoint/manifest.json").read_text(encoding="utf-8"))
    mb = json.loads((tmp_path / "b/sharepoint/manifest.json").read_text(encoding="utf-8"))
    assert ma == mb
    for d in ma[:: max(1, len(ma) // 12)]:
        if d["format"] in ("pdf", "docx"):
            assert extract_text(tmp_path / "a/sharepoint" / d["path"]) == extract_text(tmp_path / "b/sharepoint" / d["path"])


def test_latin1_helper_replaces_typographic_characters():
    assert latin1_safe("prix : 10 € – ‘ok’ œuvre") == "prix : 10 EUR - 'ok' oeuvre"
    assert normalize("a\n  b\u00a0c") == "a b c"


# --- le validateur doit détecter des documents corrompus ---
@pytest.fixture()
def written(tmp_path):
    tables, _ = build_all("tiny", 42)
    docs, _ = build_documents(42, tables)
    write_sharepoint(docs, tmp_path)
    return docs, tmp_path, tables


def test_validator_accepts_intact_documents(written):
    docs, out, t = written
    assert validate_sharepoint(docs, out, t) == []


def test_validator_detects_missing_file(written):
    docs, out, t = written
    (out / next(d.path for d in docs if d.type == "contract")).unlink()
    assert any("fichier absent" in e for e in validate_sharepoint(docs, out, t))


def test_validator_detects_fact_not_in_the_file(written):
    docs, out, t = written
    next(d for d in docs if d.type == "datasheet").checks.append("valeur-absente-du-document")
    assert any("faits absents" in e for e in validate_sharepoint(docs, out, t))


def test_validator_detects_document_differing_from_postgres(written):
    docs, out, t = written
    next(d for d in docs if d.type == "contract").facts["sla_delivery_days"] += 1
    assert any("diffère de PostgreSQL" in e for e in validate_sharepoint(docs, out, t))


def test_validator_detects_unknown_entity_and_missing_procedure(written):
    docs, out, t = written
    next(d for d in docs if d.type == "datasheet").entities["product_id"] = ["REF-9999"]
    assert any("inconnu" in e for e in validate_sharepoint(docs, out, t))
    docs2 = [d for d in docs if d.type != "substitution_procedure"]
    assert any("validée sans procédure" in e for e in validate_sharepoint(docs2, out, t))


def test_docx_and_pdf_are_valid_files(written):
    docs, out, _ = written
    assert (out / next(d.path for d in docs if d.format == "pdf")).read_bytes()[:4] == b"%PDF"
    assert (out / next(d.path for d in docs if d.format == "docx")).read_bytes()[:2] == b"PK"
    assert isinstance(Path(out / "manifest.json").read_text(encoding="utf-8"), str)
