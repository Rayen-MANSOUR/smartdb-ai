"""Portabilité : avec un autre profil d'entreprise, plus aucun prompt d'agent ne doit parler de NovaTel.

Le test tourne dans un sous-processus neuf : le profil est lu à l'import des agents, il ne se change pas dans le processus de test."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from company.profile import load_profile
from company.validate import check_profile

ROOT = Path(__file__).resolve().parents[2]

AGENTS_ATTENDUS = {"analytics_agent", "database_agent", "discovery_agent", "document_agent", "erp_agent", "file_agent", "react_agent"}
TERMES_NOVATEL = ["NovaTel", "télécoms", "SUP-", "REF-", "consumption_2025"]

SCRIPT = r"""
import importlib, json, pkgutil

import agents

prompts = {}
for module in pkgutil.iter_modules(agents.__path__):
    mod = importlib.import_module(f"agents.{module.name}")
    if isinstance(getattr(mod, "SYSTEM_PROMPT", None), str):
        prompts[module.name] = mod.SYSTEM_PROMPT

from agents import critic_agent

texte = "Salarié EMP-0001, service DEP-01, congé LV-2025-0001, fournisseur SUP-001, produit REF-0001, commande PO-2025-000123."
verdict = critic_agent.verify(texte, [], [], "")
print(json.dumps({"prompts": prompts, "unknown_ids": verdict["unknown_ids"]}))
"""


@pytest.fixture(scope="module")
def sortie_acme() -> dict:
    env = {**os.environ, "COMPANY_PROFILE": "acme_rh", "PYTHONIOENCODING": "utf-8", "PYTHONPATH": str(ROOT)}
    done = subprocess.run([sys.executable, "-c", SCRIPT], cwd=ROOT, env=env, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=180)
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout.strip().splitlines()[-1])


def test_tous_les_agents_sont_importes_avec_le_profil_acme(sortie_acme):
    assert AGENTS_ATTENDUS <= set(sortie_acme["prompts"])


@pytest.mark.parametrize("terme", TERMES_NOVATEL)
def test_aucun_prompt_ne_contient_le_vocabulaire_novatel(sortie_acme, terme):
    fautifs = [agent for agent, prompt in sortie_acme["prompts"].items() if terme in prompt]
    assert not fautifs, f"« {terme} » reste dans : {fautifs}"


def test_seul_lagent_erp_parle_de_fournisseur(sortie_acme):
    """Le connecteur d'achats a son propre vocabulaire (fournisseur, commande, facture) : l'agent ERP est exempté."""
    fautifs = [agent for agent, prompt in sortie_acme["prompts"].items() if agent != "erp_agent" and "fournisseur" in prompt.lower()]
    assert not fautifs, f"« fournisseur » reste dans : {fautifs}"


def test_aucun_jeton_de_gabarit_ne_reste(sortie_acme):
    fautifs = [agent for agent, prompt in sortie_acme["prompts"].items() if "<<" in prompt or ">>" in prompt]
    assert not fautifs, f"jeton non remplacé dans : {fautifs}"


def test_les_prompts_portent_le_nom_et_les_identifiants_dacme(sortie_acme):
    assert "Acme RH" in sortie_acme["prompts"]["database_agent"]
    assert "EMP-0001" in sortie_acme["prompts"]["document_agent"]
    assert "EMP-0001" in sortie_acme["prompts"]["erp_agent"]
    assert "employees" in sortie_acme["prompts"]["react_agent"]


def test_le_critic_verifie_les_identifiants_dacme_et_plus_ceux_de_novatel(sortie_acme):
    # Aucun résultat d'outil : tout identifiant reconnu comme tel est « inconnu ». SUP-, REF- et PO- ne sont plus reconnus.
    assert sortie_acme["unknown_ids"] == ["DEP-01", "EMP-0001", "LV-2025-0001"]


@pytest.mark.parametrize("profil", ["acme_rh", "novatel"])
def test_les_packs_fournis_passent_le_controle_sans_erreur(profil):
    rapport = check_profile(load_profile(profil))
    assert rapport.errors == []


def test_le_pack_acme_est_complet():
    assert check_profile(load_profile("acme_rh")).warnings == []
