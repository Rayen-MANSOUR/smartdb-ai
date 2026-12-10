"""Phase 4.1 (e) : non-régression des erreurs ms-08 / ms-10 / ms-11, sans LLM.

Les réponses viennent des résultats réellement enregistrés (`evaluation/results/multisource/…-phase4-local.json`) ; les résultats
d'outils sont reconstitués à partir de la requête SQL citée dans la réponse. Aucune règle ne dépend d'un identifiant de scénario."""
import asyncio
import json
from pathlib import Path

import pytest

from agents import analytics_agent, critic_agent, database_agent, discovery_agent, supervisor

RUN = (Path(__file__).resolve().parents[2] / "evaluation" / "results" / "multisource"
       / "groq__openai-gpt-oss-120b__v2-small-phase4-local.json")


@pytest.fixture(scope="module")
def recorded():
    return {r["id"]: r for r in json.loads(RUN.read_text(encoding="utf-8"))}


def sql_trace(query: str, result: str) -> list[dict]:
    return [{"tool": "db_execute_sql", "args": {"query": query}, "result": result, "status": "ok"}]


REVENUE_SQL = ("SELECT EXTRACT(YEAR FROM order_date) AS year, SUM(quantity * unit_price) AS revenue FROM orders "
               "WHERE supplier_id = 'SUP-001' GROUP BY year ORDER BY year DESC LIMIT 1")


# ---- ms-11 : mesure inventée ------------------------------------------------------------------------------------------------------
def test_recorded_invented_measure_is_flagged_by_the_critic(recorded):
    """La réponse enregistrée reprend un vrai résultat SQL (chiffre « justifié ») : seul l'avertissement de mesure dérivée l'expose."""
    r = recorded["ms-11"]
    trace = sql_trace(REVENUE_SQL, '{"rows": [{"year": 2026, "revenue": 23951399.92}]}')
    verdict = critic_agent.verify(r["answer"], trace, [], r["question"])
    assert verdict["ungrounded"] == []                       # le chiffre vient bien d'un outil
    assert any("Mesure dérivée" in w and "quantity * unit_price" in w for w in verdict["warnings"])
    assert "Mesure dérivée" in critic_agent.annotate_full(r["answer"], verdict)


def test_derived_measure_not_flagged_when_question_names_the_columns():
    w = critic_agent.sql_measure_warnings(sql_trace(REVENUE_SQL, "{}"), "Somme de quantity fois unit_price pour SUP-001 ?")
    assert w == []


@pytest.mark.parametrize("sql", [
    "SELECT COUNT(*) FROM orders WHERE supplier_id = 'SUP-001'",
    "SELECT AVG(unit_price) FROM orders",
    "SELECT SUM(quantity) FROM orders",
    "SELECT supplier_id, COUNT(*) FROM orders GROUP BY 1",
])
def test_plain_aggregates_raise_no_measure_warning(sql):
    assert critic_agent.sql_measure_warnings(sql_trace(sql, "{}"), "Combien ?") == []


def test_unparsable_sql_never_breaks_the_critic():
    assert critic_agent.sql_measure_warnings(sql_trace("SELECT SUM((( FROM", "{}"), "q") == []


def test_numbers_not_in_tool_results_are_still_ungrounded():
    v = critic_agent.verify("Le total est 123456,78 €.", sql_trace("SELECT COUNT(*) FROM orders", '{"rows": [{"count": 8000}]}'), [], "q")
    assert not v["ok"] and "123456,78" in v["ungrounded"]


# ---- invariants des prompts (pas d'exemple propre à un scénario ; règles génériques présentes) ----------------------------------------
@pytest.mark.parametrize("prompt", [database_agent.SYSTEM_PROMPT, discovery_agent.SYSTEM_PROMPT, analytics_agent.SYSTEM_PROMPT])
def test_prompts_do_not_embed_benchmark_specific_examples(prompt):
    low = prompt.lower()
    assert "chiffre d'affaires" not in low and "sup-0" not in low and "ref-0" not in low


def test_database_prompt_carries_the_generic_fidelity_rules():
    p = database_agent.SYSTEM_PROMPT
    assert "ne renomme jamais une autre mesure" in p              # ms-11
    assert "valeur de statut" in p and "définition retenue" in p   # ms-10 : champ matérialisé d'abord, sinon définition énoncée
    assert "devise" in p


# ---- ms-10 : l'interprétation retenue doit rester visible ---------------------------------------------------------------------------
def test_recorded_ambiguous_answer_is_grounded_but_exposes_its_definition(recorded):
    """710 vient d'un vrai résultat : le Critic ne peut pas le contredire. La définition (SQL) doit au moins être citée dans la réponse."""
    r = recorded["ms-10"]
    trace = sql_trace("SELECT COUNT(*) AS late_orders FROM orders WHERE supplier_id = 'SUP-001'", '{"rows": [{"late_orders": 710}]}')
    assert critic_agent.verify(r["answer"], trace, [], r["question"])["ungrounded"] == []
    assert "actual_delivery" in r["answer"] and "expected_delivery" in r["answer"]


# ---- ms-08 : routage ----------------------------------------------------------------------------------------------------------------
def plan(*sources, join_keys=()):
    st = {"pg_": "postgres", "docs_": "sharepoint", "erp_": "erp"}
    return {"sources": [{"source_id": s, "storage": next((v for k, v in st.items() if s.startswith(k)), "minio")} for s in sources],
            "join_keys": list(join_keys), "notes": ""}


def test_erp_plus_sql_contract_table_goes_to_analytics_alone():
    """Plan réellement choisi par Discovery pour ms-08 : ERP + table pg_contracts → Analytics seul (cohérent, pas de document)."""
    p = plan("erp_purchase_orders", "pg_contracts", join_keys=["supplier_id"])
    assert supervisor.route({"plan": p}) == ["analytics"]


def test_erp_plus_contract_documents_uses_erp_and_document_agents():
    """Même question si Discovery choisit les contrats SharePoint : l'ERP et les documents sont interrogés (en parallèle)."""
    p = plan("erp_purchase_orders", "docs_contracts")
    assert sorted(supervisor.route({"plan": p})) == ["document", "erp"]


def test_recorded_ms08_answer_is_correct_and_cited(recorded):
    r = recorded["ms-08"]
    assert r["correct"] and r["source_ok"] and r["citation_ok"]
    assert r["plan_sources"] == ["erp_purchase_orders", "pg_contracts"]


# ---- ms-08 (2e campagne) : l'agent Analytics a moyenné le SLA de TOUTES les versions d'un contrat ----------------------------------
def test_analytics_agent_filters_versioned_records_and_gets_the_reference_date(monkeypatch):
    seen = {}

    async def fake_run(prompt, **kw):
        seen.update(prompt=prompt, system=kw["system_prompt"])
        return {"answer": "x", "trace": []}

    monkeypatch.setattr(analytics_agent, "run_agent", fake_run)
    monkeypatch.setattr(analytics_agent, "get_registry", lambda: type("R", (), {"toolset": lambda s, n: None})())
    asyncio.run(analytics_agent.answer("SLA du contrat en vigueur ?", ["erp_purchase_orders", "pg_contracts"], ["supplier_id"]))
    assert "Date de référence des données" in seen["prompt"] and "pg_contracts" in seen["prompt"]
    assert "JAMAIS de moyenne" in seen["system"] and "toutes les versions" in seen["system"]


def test_discovery_prompt_does_not_refuse_a_whole_multi_part_question():
    p = discovery_agent.SYSTEM_PROMPT
    assert "plusieurs volets" in p and "ne renvoie [] que si AUCUN volet" in p


# ---- ms-03 / ADV-AUD-901 (2e et 3e campagnes) : doc_type="audit" (nom documenté) ne trouvait aucun `audit_report` --------------------
@pytest.mark.parametrize("wanted, expected", [("audit_report", True), ("audit", True), ("Audit", True), ("contract", False),
                                              ("aud", False)])
def test_document_type_filter_accepts_the_common_name(wanted, expected):
    from connectors.sharepoint.mock_connector import _type_matches
    assert _type_matches("audit_report", wanted) is expected


def test_composite_types_match_on_one_word():
    from connectors.sharepoint.mock_connector import _type_matches
    assert _type_matches("maintenance_procedure", "procedure") and _type_matches("maintenance_procedure", "maintenance")
    assert not _type_matches("datasheet", "procedure") and not _type_matches(None, "audit")


def test_search_and_listing_with_a_one_word_type_find_composite_types(library):
    """Reproduction : un mot du type (« audit » pour `audit_report`) renvoyait 0 résultat ; ici « procedure » pour
    `maintenance_procedure` (jeu de test du connecteur)."""
    assert library.search(None, "procedure", None, None, None, False, 50)
    docs, total = library.list_documents(None, None, "procedure", None, 50, 0)
    assert total > 0 and all(d.type == "maintenance_procedure" for d in docs)
    assert library.list_documents(None, None, "proc", None, 50, 0)[1] == 0      # pas de correspondance partielle de mot
