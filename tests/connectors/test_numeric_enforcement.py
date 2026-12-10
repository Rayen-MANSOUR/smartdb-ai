"""Validation bloquante minimale (clôture Phase 4) : un chiffre qu'aucun résultat d'outil ne justifie n'est jamais publié.
Tests déterministes, sans LLM. Les réponses « réelles » viennent des résultats enregistrés des campagnes."""
import json
from pathlib import Path

import pytest

from agents import critic_agent as c
from agents import supervisor

CAMPAIGN = (Path(__file__).resolve().parents[2] / "evaluation" / "results" / "multisource"
            / "groq__openai-gpt-oss-120b__v2-small-phase4-final-c-local.json")


def trace(result: str, query: str = "SELECT 1") -> list[dict]:
    return [{"tool": "db_execute_sql", "args": {"query": query}, "result": result, "status": "ok"}]


T = trace('{"rows": [{"n": 8000, "avg_price": 1931.73, "revenue": 23951399.92}]}')


def test_fully_grounded_answer_is_untouched():
    a = "Il y a **8000** commandes, prix moyen 1 931,73 €, total 23 951 399,92 €."
    out, verdict = c.enforce(a, T)
    assert out == a and verdict["withheld"] == [] and verdict["ok"]


def test_only_the_unjustified_sentence_is_removed_and_the_rest_is_kept():
    a = "Il y a 8000 commandes au total. Elles représentent 12345 unités livrées. Le prix moyen est de 1931,73."
    out, verdict = c.enforce(a, T)
    assert "8000" in out and "1931,73" in out                        # parties justifiées conservées
    assert "12345" not in out.split("⚠ Vérification")[0]               # chiffre non justifié retiré du texte publié
    assert verdict["withheld"] == ["12345"] and not verdict["ok"]
    assert "retirée" in out and "12345" in out.split("⚠ Vérification")[1]   # la suppression est annoncée, jamais silencieuse


def test_list_and_table_rows_are_filtered_line_by_line():
    a = "Résultats :\n- Commandes : 8000\n- Retards : 777\n| Prix moyen | 1931,73 |\n| Marge | 42,5 |\n"
    out, verdict = c.enforce(a, T)
    body = out.split("⚠ Vérification")[0]
    assert "8000" in body and "1931,73" in body and "777" not in body and "42,5" not in body
    assert set(verdict["withheld"]) == {"777", "42,5"}


def test_code_blocks_are_preserved_and_never_checked():
    a = "Total : 8000.\n\n```sql\nSELECT COUNT(*) FROM orders WHERE qty > 9999;\n```\nFin de la réponse détaillée ici."
    out, verdict = c.enforce(a, T)
    assert "9999" in out and verdict["withheld"] == []


def test_nothing_left_becomes_an_explicit_refusal_without_the_number():
    out, verdict = c.enforce("Le chiffre d'affaires est de 555 millions.", T)
    body = out.split("⚠ Vérification")[0].strip()
    assert body == c.WITHHELD_ALL and "555" not in body and verdict["withheld"] == ["555"]


@pytest.mark.parametrize("answer", ["Le total est 8000.", "Le total est 8 000.", "Moyenne : 1 931,73.", "Total : 23 951 399,92 EUR.",
                                    "Total : 23951399,92.", "Environ 1931,7 en moyenne."])
def test_format_variants_of_justified_numbers_are_not_removed(answer):
    out, verdict = c.enforce(answer, T)
    assert verdict["withheld"] == [], answer


def test_numbers_from_the_question_or_tool_arguments_are_justified():
    t = trace('{"rows": [{"n": 3}]}', query="SELECT * FROM orders ORDER BY 1 LIMIT 3")
    out, verdict = c.enforce("Voici les 3 premières lignes.", t)
    assert verdict["withheld"] == []


def test_recorded_ms10_answer_loses_the_unjustified_count_and_keeps_its_sql():
    """Réponse réelle de la campagne final-c : « 702 commandes… » alors qu'aucun outil ne renvoie 702."""
    r = {x["id"]: x for x in json.loads(CAMPAIGN.read_text(encoding="utf-8"))}["ms-10"]
    answer = r["answer"].split("\n\n⚠ Vérification")[0]
    out, verdict = c.enforce(answer, trace('{"rows": [{"late_orders": 661}]}', query="SELECT COUNT(*) FROM orders"))
    assert "702" in verdict["withheld"] and "702" not in out.split("⚠ Vérification")[0].replace("```", "").split("SELECT")[0]
    assert "SELECT COUNT(*)" in out                                     # la requête citée reste visible


def test_critic_node_publishes_only_the_sanitized_answer(monkeypatch):
    state = {"question": "Combien ?", "answer": "Il y a 8000 commandes. Dont 4242 en retard.", "plan": {"sources": []},
             "results": {"database": {"trace": T}}, "trace": []}
    import asyncio
    res = asyncio.run(supervisor.critic_node(state))
    assert "4242" not in res["answer"].split("⚠ Vérification")[0] and "8000" in res["answer"]
    assert res["verdict"]["withheld"] == ["4242"] and not res["verdict"]["ok"]


def test_ui_message_reports_withheld_numbers_as_an_error():
    from frontend import components
    level, text = components.verdict_message({"ok": False, "ungrounded": ["4242"], "withheld": ["4242"], "checked": 2})
    assert level == "error" and "4242" in text


def test_api_schema_exposes_withheld():
    from backend.schemas import Verdict
    assert Verdict(ok=False, ungrounded=["1"], checked=1, withheld=["1"]).withheld == ["1"]
    assert Verdict(ok=True, ungrounded=[], checked=0).withheld == []
