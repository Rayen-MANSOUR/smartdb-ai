"""Découpage (provenance, déterminisme, secrets) et encodeur BM25. Sans LLM, sans modèle."""
from connectors.sharepoint.models import Unit
from rag import sparse
from rag.chunking import chunk_document, day_number, split_text
from tests.rag.conftest import corpus, info, page, section


def test_one_chunk_per_small_unit_with_full_provenance():
    i, units = corpus()["DOC-SUB-000"]
    chunks, warns = chunk_document(i, units, max_tokens=256, overlap=32)
    assert warns == [] and [c.ref for c in chunks] == ["DOC-SUB-000#u0c0", "DOC-SUB-000#u1c0"]
    p = chunks[1].payload
    assert (p["document_id"], p["unit_label"], p["unit_kind"], p["type"], p["source_id"]) == ("DOC-SUB-000", "Étapes", "section",
                                                                                              "substitution_procedure", "docs_procedures")
    assert p["entity_ids"] == ["REF-0009"] and p["text"] == chunks[1].text and "Procédure de substitution SUB-000" in chunks[1].embed_text


def test_page_number_and_validity_days_are_kept():
    i, units = corpus()["DOC-CTR-NEW"]
    p = chunk_document(i, units)[0][0].payload
    assert p["page"] == 1 and p["valid_from_day"] == 20250701 and p["valid_to_day"] == 20271231
    assert day_number(None, 99991231) == 99991231 and day_number("pas une date", 0) == 0


def test_long_unit_is_split_with_overlap_and_unique_ids():
    i, units = corpus()["DOC-LONG"]
    chunks, _ = chunk_document(i, units, max_tokens=64, overlap=16)
    assert len(chunks) > 3 and len({c.chunk_id for c in chunks}) == len(chunks)
    assert all(c.payload["n_chunks"] == len(chunks) for c in chunks)
    first, second = chunks[0].text.splitlines(), chunks[1].text.splitlines()
    assert first[-1] in second                                   # chevauchement : la dernière ligne reprend au chunk suivant
    covered = {ln for c in chunks for ln in c.text.splitlines()}
    assert all(f"Ligne {n} :" in " ".join(covered) for n in (0, 30, 59))   # rien n'est perdu


def test_sheet_header_row_is_repeated_in_each_chunk():
    rows = "\n".join(f"FAM-X | 2026 | {q} | {q * 1000}" for q in range(1, 40))
    text = "family_code | year | quarter | budget_eur\n" + rows
    parts = split_text(text, 40, 8, lambda t: len(t) // 4, repeat_first_line=True)
    assert len(parts) > 2 and all(p.splitlines()[0].startswith("family_code") for p in parts)


def test_chunk_ids_are_deterministic_and_change_with_content():
    i, units = corpus()["DOC-CTR-NEW"]
    a = chunk_document(i, units)[0][0]
    b = chunk_document(i, units)[0][0]
    c = chunk_document(i, [page(units[0].text + " Avenant.")])[0][0]
    assert a.chunk_id == b.chunk_id and a.payload["doc_hash"] == b.payload["doc_hash"]
    assert a.chunk_id != c.chunk_id and a.payload["doc_hash"] != c.payload["doc_hash"]


def test_index_version_change_forces_new_hash():
    i, units = corpus()["DOC-CTR-NEW"]
    h1 = chunk_document(i, units, index_version="v1")[0][0].payload["doc_hash"]
    h2 = chunk_document(i, units, index_version="v2")[0][0].payload["doc_hash"]
    assert h1 != h2


def test_secret_like_passages_are_never_chunked():
    i = info("DOC-SECRET", "Notes", "note", "docs_procedures")
    chunks, warns = chunk_document(i, [section("A", "Rien à signaler."), section("B", "api_key = sk-ABCDEFGHIJKLMNOPQRSTUVWXYZ0123")])
    assert [c.payload["unit_label"] for c in chunks] == ["A"] and len(warns) == 1 and "secret" in warns[0]


def test_empty_units_are_skipped():
    i = info("DOC-EMPTY", "Vide", "note", "docs_procedures")
    assert chunk_document(i, [Unit(kind="page", label="p.1", number=1, text="  \n ")])[0] == []


def test_sparse_tokenizer_keeps_business_ids_and_folds_accents():
    toks = sparse.tokenize("Le contrat CTR-2025-006 de SUP-001 : pénalités de retard, fournisseurs réf. REF-0002")
    assert {"ctr-2025-006", "sup-001", "ref-0002"} <= set(toks)
    assert "penalite" in toks and "le" not in toks and "de" not in toks and "fournisseur" in toks


def test_sparse_encoding_is_deterministic_and_aligned():
    idx, val = sparse.encode_document("retard retard retard livraison")
    assert idx == sorted(idx) and len(idx) == len(val) == 2 and all(v > 0 for v in val)
    assert sparse.encode_document("retard retard retard livraison") == (idx, val)
    assert sparse.encode_query("") == ([], [])
    qi, qv = sparse.encode_query("retard retard")
    assert len(qi) == 1 and qv == [1.0]


def test_term_frequency_saturates():
    one = sparse.encode_document("retard x y z")[1]
    many = sparse.encode_document("retard retard retard retard x y z")[1]
    assert max(many) > max(one) and max(many) < 3 * max(one)
