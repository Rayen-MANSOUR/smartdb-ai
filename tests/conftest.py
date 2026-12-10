"""Les tests qui appellent le vrai LLM consomment le quota de l'API (200 000 tokens/jour sur Groq gratuit).
Ils ne tournent que sur demande : RUN_LLM_TESTS=1 uv run python -m pytest tests"""
import os

import pytest


def pytest_collection_modifyitems(config, items):
    if os.getenv("RUN_LLM_TESTS") == "1":
        return
    skip = pytest.mark.skip(reason="appelle le LLM : lancer avec RUN_LLM_TESTS=1")
    for item in items:
        if any("clé LLM absente" in str(m.kwargs.get("reason", "")) for m in item.iter_markers("skipif")):
            item.add_marker(skip)
