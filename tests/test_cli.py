import sys

import pytest

import smartdb_ai


def test_aide_ne_necessite_aucun_service(monkeypatch, capsys):
    # Si main() tentait d'importer le superviseur (donc LangGraph, MCP, bases), l'import lèverait ImportError.
    monkeypatch.setitem(sys.modules, "agents.supervisor", None)

    with pytest.raises(SystemExit) as sortie:
        smartdb_ai.main(["--help"])

    assert sortie.value.code == 0
    assert "question" in capsys.readouterr().out


def test_question_par_defaut_et_affichage(monkeypatch, capsys):
    questions = []

    async def faux_ask(question: str) -> dict:
        questions.append(question)
        return {"plan": {"sources": [{"source_id": "postgres"}]}, "answer": "Réponse test", "verdict": {"ok": True}}

    faux_module = type(sys)("agents.supervisor")
    faux_module.ask = faux_ask
    monkeypatch.setitem(sys.modules, "agents.supervisor", faux_module)

    smartdb_ai.main([])
    smartdb_ai.main(["Combien", "de", "contrats ?"])

    assert questions == [smartdb_ai.QUESTION_PAR_DEFAUT, "Combien de contrats ?"]
    sortie = capsys.readouterr().out
    assert "sources : ['postgres']" in sortie
    assert "Réponse test" in sortie
    assert "critic : {'ok': True}" in sortie
