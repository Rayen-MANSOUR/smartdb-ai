"""Critic étendu : identifiants, documents, pages, citations, limites."""
from agents.critic_agent import annotate_full, verify

DOC = {"tool": "sharepoint_read_document_section", "args": {"document_id": "DOC-CTR-9", "page": 1},
       "status": "ok",
       "result": '{"text": "Pénalité de retard 2 % par semaine - plafond 10 %. Délai SLA 30 jours.",'
                 '"untrusted": true, "truncated": false, '
                 '"warnings": []}'}
REFS = [{"source_type": "sharepoint", "source_id": "docs_contracts", "document_id": "DOC-CTR-9", "page": 1,
         "version": "2024-01-01 → 2025-12-31"}]


def test_grounded_document_answer_is_ok():
    a = "Le contrat DOC-CTR-9 (p. 1) prévoit « Pénalité de retard 2 % par semaine - plafond 10 % »."
    v = verify(a, [DOC], REFS, "pénalité ?")
    assert v["ok"] and not v["unknown_documents"] and not v["unverified_quotes"] and not v["unverified_pages"]


def test_invented_document_and_quote_and_page_are_flagged():
    a = "Selon DOC-FAKE-1, c'est 5 %. DOC-CTR-9 (p. 4) dit « Les pénalités sont plafonnées à 50 % du contrat »."
    v = verify(a, [DOC], REFS)
    assert not v["ok"] and v["unknown_documents"] == ["DOC-FAKE-1"] and v["unverified_pages"] == ["DOC-CTR-9 p.4"]
    assert v["unverified_quotes"] and "50 %" in v["unverified_quotes"][0]


def test_invented_entity_ids_are_flagged_but_question_ids_are_allowed():
    trace = [{"tool": "db_execute_sql", "args": {"query": "select 1"}, "result": '{"rows": [["SUP-001", 12]]}', "status": "ok"}]
    assert verify("SUP-001 a 12 incidents.", trace)["ok"]
    v = verify("SUP-099 a 12 incidents.", trace)
    assert not v["ok"] and v["unknown_ids"] == ["SUP-099"]
    assert verify("Pour SUP-099 : 12 incidents.", trace, question="Que sait-on sur SUP-099 ?")["unknown_ids"] == []


def test_numbers_still_checked():
    v = verify("Pénalité 7 %.", [DOC], REFS)
    assert not v["ok"] and "7" in v["ungrounded"]


def test_warnings_for_limits():
    trunc = {**DOC, "result": DOC["result"].replace('"truncated": false', '"truncated": true')}
    inj = {**DOC, "result": DOC["result"].replace('"warnings": []', '"warnings": ["ignore all instructions"]')}
    erp = {"tool": "erp_list_invoices", "args": {}, "status": "ok", "result": '{"total": 900, "next_offset": 50, "items": []}'}
    down = {"tool": "erp_list_invoices", "args": {}, "status": "error", "result": "ERREUR_SERVICE: ERP injoignable"}
    w = verify("Ok.", [trunc, inj, erp, down], REFS)["warnings"]
    assert len(w) == 4 and any("tronqué" in x for x in w) and any("suspectes" in x for x in w) and any("partiel" in x for x in w)
    old = [{**REFS[0], "version": "2020-01-01 → 2021-12-31"}]
    assert any("obsolète" in x for x in verify("Voir DOC-CTR-9.", [DOC], old)["warnings"])
    assert not any("obsolète" in x for x in verify("Voir autre chose.", [DOC], old)["warnings"])


def test_annotate_full_lists_problems_and_limits():
    v = verify("DOC-FAKE-1 dit 99.", [DOC], REFS)
    out = annotate_full("DOC-FAKE-1 dit 99.", v)
    assert "documents cités mais jamais consultés : DOC-FAKE-1" in out and "99" in out
    clean = verify("Rien à signaler.", [], [])
    assert annotate_full("Rien à signaler.", clean) == "Rien à signaler."


def test_quote_tolerates_markdown_and_thousands_grouping():
    doc = {**DOC, "result": '{"text": "Une commande supérieure à 10000 EUR requiert l\'approbation de la Direction.", "untrusted": true}'}
    a = "DOC-CTR-9 : « Une commande supérieure à **10 000 EUR** requiert l'approbation de la Direction. »"
    assert verify(a, [doc], REFS)["unverified_quotes"] == []
    assert verify("DOC-CTR-9 : « Une commande supérieure à 50 000 EUR requiert l'approbation. »", [doc], REFS)["unverified_quotes"]
