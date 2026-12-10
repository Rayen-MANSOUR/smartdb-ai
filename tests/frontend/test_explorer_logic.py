"""Logique de l'explorateur sans service externe : recherche, lecture de fichiers, extraction de documents, garde-fous."""
import io
import json

import duckdb
import pandas as pd
import pytest

from frontend.explorer import db, quality, sharepoint, storage
from frontend.explorer.settings import ExplorerError, data_dir

DOCS = [
    {"doc_id": "D1", "path": "Achats/Contrats/CTR-1_SUP-003.pdf", "type": "contract", "format": "pdf", "domain": "achats",
     "title": "Contrat CTR-1", "entities": {"supplier_id": ["SUP-003"], "product_id": ["REF-0001", "REF-0002"]}},
    {"doc_id": "D2", "path": "Maintenance/Procedures/P1.docx", "type": "maintenance_procedure", "format": "docx", "domain": "maintenance",
     "title": "Procédure routeurs", "entities": {"family_code": ["RTR"]}},
    {"doc_id": "D3", "path": "Achats/Politique.pdf", "type": "policy", "format": "pdf", "domain": "achats",
     "title": "Politique", "entities": {}},
]


def test_sharepoint_search_filters():
    ids = lambda **kw: [d["doc_id"] for d in sharepoint.search(DOCS, **kw)]  # noqa: E731
    assert ids() == ["D1", "D2", "D3"]
    assert ids(text="routeurs") == ["D2"]
    assert ids(text="ctr-1") == ["D1"]
    assert ids(types=["policy"]) == ["D3"]
    assert ids(domains=["achats"]) == ["D1", "D3"]
    assert ids(entity="sup-003") == ["D1"]
    assert ids(entity="REF-0002", domains=["achats"]) == ["D1"]
    assert ids(entity="REF-0002", domains=["maintenance"]) == []


def test_entity_ids_handles_lists_and_scalars():
    assert sharepoint.entity_ids({"entities": {"a": ["X", "Y"], "b": "Z"}}) == ["X", "Y", "Z"]
    assert sharepoint.entity_ids({"entities": None}) == []


def test_tree_lists_folders_and_files():
    objs = [{"key": k} for k in ("a/b/1.csv", "a/2.csv", "a/b/c/3.csv", "root.csv")]
    assert storage.tree(objs, "") == (["a"], [{"key": "root.csv"}])
    folders, files = storage.tree(objs, "a/")
    assert folders == ["b"] and [f["key"] for f in files] == ["a/2.csv"]


def test_read_table_formats(tmp_path):
    df = pd.DataFrame({"product_id": ["R1", "R2"], "quantity": [3, 5]})
    assert storage.read_table(df.to_csv(index=False).encode(), "x.csv").equals(df)
    assert storage.read_table(json.dumps(df.to_dict("records")).encode(), "x.json").equals(df)
    buf = io.BytesIO()
    df.to_excel(buf, index=False)
    assert storage.read_table(buf.getvalue(), "x.xlsx").equals(df)
    p = tmp_path / "x.parquet"
    con = duckdb.connect(":memory:")
    con.register("d", df)
    con.execute(f"COPY d TO '{p.as_posix()}' (FORMAT PARQUET)")
    assert storage.read_table(p.read_bytes(), "x.parquet")["quantity"].tolist() == [3, 5]
    assert list(storage.read_excel_sheets(buf.getvalue())) == ["Sheet1"]
    with pytest.raises(ExplorerError):
        storage.read_table(b"x", "x.bin")


def test_describe_frame():
    cols, stats = storage.describe_frame(pd.DataFrame({"a": [1, 2, 2], "b": ["x", None, "y"]}))
    assert cols.set_index("colonne").loc["b", "nulls"] == 1
    assert cols.set_index("colonne").loc["a", "distincts"] == 2
    assert stats.colonne.tolist() == ["a"]
    assert storage.describe_frame(pd.DataFrame({"b": ["x"]}))[1].empty


def test_docx_content_keeps_order_and_tables():
    from docx import Document
    d = Document()
    d.add_heading("Titre", 1)
    d.add_paragraph("Un paragraphe.")
    t = d.add_table(rows=2, cols=2)
    for i, v in enumerate(["col1", "col2", "a", "b"]):
        t.cell(i // 2, i % 2).text = v
    buf = io.BytesIO()
    d.save(buf)
    out = sharepoint.docx_content(buf.getvalue())
    assert [k for k, _ in out] == ["heading", "p", "table"]
    assert out[2][1].columns.tolist() == ["col1", "col2"] and out[2][1].iloc[0].tolist() == ["a", "b"]


def test_pdf_text_and_iframe():
    from fpdf import FPDF
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=12)
    pdf.cell(text="Politique achats NovaTel")
    raw = bytes(pdf.output())
    assert "NovaTel" in sharepoint.pdf_text(raw)
    assert sharepoint.pdf_iframe(raw).startswith('<iframe src="data:application/pdf;base64,')


def test_sql_editor_refuses_writes_before_connecting():
    for bad in ("DELETE FROM orders", "DROP TABLE orders", "SELECT 1; SELECT 2", "UPDATE orders SET status='x'"):
        with pytest.raises(ExplorerError, match="refusée"):
            db.run_select(bad)


def test_missing_connection_settings_give_readable_errors(monkeypatch):
    monkeypatch.delenv("POSTGRES_READONLY_URL", raising=False)
    monkeypatch.delenv("MINIO_ENDPOINT", raising=False)
    with pytest.raises(ExplorerError, match="POSTGRES_READONLY_URL"):
        db.list_tables()
    with pytest.raises(ExplorerError, match="MINIO_ENDPOINT"):
        storage.client()


def test_unreachable_services_give_readable_errors(monkeypatch):
    monkeypatch.setenv("POSTGRES_READONLY_URL", "postgresql://u:p@127.0.0.1:1/x")
    with pytest.raises(ExplorerError, match="injoignable"):
        db.list_tables()
    monkeypatch.setenv("MINIO_ENDPOINT", "http://127.0.0.1:1")
    with pytest.raises(ExplorerError, match="MinIO"):
        storage.list_objects("datalake")


def test_to_csv_and_lit():
    assert db.to_csv(pd.DataFrame({"a": [1]})).decode().splitlines() == ["a", "1"]
    assert db.lit("O'Brien") == "'O''Brien'"


def test_reference_files_missing_is_an_explorer_error(monkeypatch, tmp_path):
    monkeypatch.setenv("NOVATEL_DATA_DIR", str(tmp_path))
    assert data_dir() == tmp_path
    with pytest.raises(ExplorerError, match="NOVATEL_DATA_DIR"):
        quality.load_reference()


def test_injected_summary_counts_by_type():
    s = quality.injected_summary([{"type": "receipt_short"}, {"type": "receipt_short"}, {"type": "eta_mismatch"}])
    assert {r["type"]: r["nombre"] for r in s} == {"receipt_short": 2, "eta_mismatch": 1}
    assert all(r["description"] for r in s)
