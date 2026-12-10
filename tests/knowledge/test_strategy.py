import json
from pathlib import Path

import pytest

from company.profile import load_profile
from company.validate import check_profile
from knowledge.strategy import CorpusProfile, decide, main, recommend

AUDIT_NOVATEL = Path(__file__).resolve().parents[2] / "docs" / "benchmarks" / "rag" / "corpus_audit.json"

PETIT = CorpusProfile(documents=5, total_tokens=800, median_tokens=150, p95_tokens=300, max_tokens=400, with_entities=5)
GROS = CorpusProfile(documents=5000, total_tokens=3_000_000, median_tokens=600, p95_tokens=1500, max_tokens=4000, with_entities=5000)


@pytest.fixture(autouse=True)
def seuils_par_defaut(monkeypatch):
    for nom in ("KNOWLEDGE_DIRECT_MAX_TOKENS", "KNOWLEDGE_MAX_DOCUMENTS", "KNOWLEDGE_MAX_MEDIAN_TOKENS", "KNOWLEDGE_MIN_ENTITY_RATIO"):
        monkeypatch.delenv(nom, raising=False)


@pytest.fixture(scope="module")
def novatel() -> CorpusProfile:
    return CorpusProfile.from_audit(json.loads(AUDIT_NOVATEL.read_text(encoding="utf-8")))


def test_le_profil_se_construit_depuis_laudit_de_novatel(novatel):
    assert novatel.documents == 186
    assert novatel.median_tokens == 134
    assert novatel.total_tokens == 29322
    assert novatel.p95_tokens == 320 and novatel.max_tokens == 454
    assert novatel.with_entities is None     # l'audit enregistré ne compte pas les entités : le critère est alors ignoré


def test_le_corpus_novatel_donne_metadata(novatel):
    strategie, raisons = recommend(novatel)
    assert strategie == "metadata"
    assert raisons and "186 documents" in raisons[0]
    assert decide(novatel, "auto")[0] == "metadata"


def test_un_petit_corpus_donne_direct():
    strategie, raisons = recommend(PETIT)
    assert strategie == "direct"
    assert "800 tokens" in raisons[0]


def test_un_gros_corpus_donne_rag_puis_se_replie_sur_metadata_tant_que_rag_nest_pas_branche():
    strategie, raisons = recommend(GROS)
    assert strategie == "rag" and any("5000 documents" in r for r in raisons)

    retenue, raisons = decide(GROS, "auto")
    assert retenue == "metadata"
    assert any("repli sur metadata" in r for r in raisons)

    assert decide(GROS, "auto", available=("direct", "metadata", "rag"))[0] == "rag"


@pytest.mark.parametrize("corpus, fragment", [
    (CorpusProfile(100, 50_000, 1200, 2000, 3000, 100), "document médian de 1200 tokens"),
    (CorpusProfile(100, 50_000, 300, 500, 900, 10), "seulement 10 documents sur 100 portent des entités"),
    (CorpusProfile(2001, 50_000, 300, 500, 900, 2001), "2001 documents"),
])
def test_chaque_critere_suffit_a_recommander_rag(corpus, fragment):
    strategie, raisons = recommend(corpus)
    assert strategie == "rag"
    assert any(fragment in r for r in raisons)


def test_les_seuils_sont_inclusifs_cote_metadata_et_direct():
    assert recommend(CorpusProfile(2000, 50_000, 1000, 1500, 2000, 2000))[0] == "metadata"
    assert recommend(CorpusProfile(10, 6000, 600, 900, 1000, 10))[0] == "direct"
    assert recommend(CorpusProfile(10, 6001, 600, 900, 1000, 10))[0] == "metadata"


def test_les_seuils_se_reglent_par_variables_denvironnement(monkeypatch, novatel):
    monkeypatch.setenv("KNOWLEDGE_DIRECT_MAX_TOKENS", "50000")
    assert recommend(novatel)[0] == "direct"

    monkeypatch.setenv("KNOWLEDGE_DIRECT_MAX_TOKENS", "100")
    monkeypatch.setenv("KNOWLEDGE_MAX_MEDIAN_TOKENS", "100")
    assert recommend(novatel)[0] == "rag"


def test_un_seuil_non_numerique_est_refuse(monkeypatch, novatel):
    monkeypatch.setenv("KNOWLEDGE_MAX_DOCUMENTS", "beaucoup")
    with pytest.raises(ValueError, match="KNOWLEDGE_MAX_DOCUMENTS"):
        recommend(novatel)


def test_la_strategie_imposee_par_le_pack_est_respectee(novatel):
    strategie, raisons = decide(novatel, "direct")
    assert strategie == "direct" and "imposée par le pack" in raisons[0]
    assert decide(PETIT, "metadata")[0] == "metadata"
    assert decide(None, "metadata")[0] == "metadata"     # imposée : l'audit n'est pas nécessaire


def test_rag_impose_mais_non_branche_se_replie_sur_metadata_en_le_disant(novatel):
    strategie, raisons = decide(novatel, "rag")
    assert strategie == "metadata"
    assert raisons[0] == "stratégie imposée par le pack : rag"
    assert "« rag » n'est pas branchée : repli sur metadata" in raisons[-1]


def test_aucun_repli_possible_leve_une_erreur(novatel):
    with pytest.raises(ValueError, match="aucun repli"):
        decide(novatel, "rag", available=("direct",))


def test_une_strategie_inconnue_leve_une_erreur(novatel):
    with pytest.raises(ValueError, match="Stratégie inconnue"):
        decide(novatel, "vectoriel")


def test_auto_sans_audit_leve_une_erreur():
    with pytest.raises(ValueError, match="sans audit"):
        decide(None, "auto")


def test_un_audit_incomplet_est_refuse():
    with pytest.raises(ValueError, match="champ manquant"):
        CorpusProfile.from_audit({"documents": 3})


def test_with_entities_est_lu_quand_laudit_le_fournit():
    rapport = {"documents": 3, "total_tokens_est": 90, "with_entities": 2, "tokens_per_doc": {"median": 30, "p95": 40, "max": 45}}
    assert CorpusProfile.from_audit(rapport) == CorpusProfile(3, 90, 30, 40, 45, 2)


# ---- commandes et company check -----------------------------------------------------------------------------------------------------
def test_commande_strategy_sur_le_pack_novatel(capsys):
    assert main(["novatel"]) == 0
    sortie = capsys.readouterr().out
    assert "186 documents" in sortie and "Recommandation : metadata" in sortie and "Décision : metadata" in sortie


def test_commande_strategy_sans_corpus_audit_en_auto_echoue_proprement(capsys):
    assert main(["acme_rh"]) == 1
    assert "ERREUR" in capsys.readouterr().out


def test_company_check_affiche_la_strategie_en_information():
    infos = check_profile(load_profile("novatel")).infos
    assert len(infos) == 1 and infos[0].startswith("Stratégie de connaissance : metadata")


def test_company_check_signale_labsence_daudit_en_information_pas_en_erreur():
    rapport = check_profile(load_profile("acme_rh"))
    assert rapport.errors == [] and rapport.warnings == []
    assert len(rapport.infos) == 1 and "corpus_audit" in rapport.infos[0]
