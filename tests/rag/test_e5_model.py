"""Vrai modèle multilingual-e5-small (ONNX, CPU). Ignoré si le modèle n'est pas dans le cache local (aucun téléchargement en test)."""
import math

import pytest

from rag.config import RagConfig


def _cached() -> bool:
    try:
        from huggingface_hub import try_to_load_from_cache
        cfg = RagConfig()
        return all(isinstance(try_to_load_from_cache(cfg.model_repo, f), str) for f in (cfg.model_file, "onnx/tokenizer.json"))
    except Exception:  # noqa: BLE001
        return False


pytestmark = pytest.mark.skipif(not _cached(), reason="modèle e5 absent du cache local (uv run python -m rag.model --download)")


@pytest.fixture(scope="module")
def emb():
    from rag.embeddings import E5Embedder
    return E5Embedder(RagConfig())


def cos(a, b):
    return sum(x * y for x, y in zip(a, b, strict=True))


def test_vectors_are_384d_unit_norm_and_deterministic(emb):
    v = emb.embed_query("pénalité de retard")
    assert len(v) == emb.dim == 384 and math.isclose(math.sqrt(sum(x * x for x in v)), 1.0, rel_tol=1e-4)
    assert emb.embed_query("pénalité de retard") == v


def test_batching_does_not_change_vectors(emb):
    texts = [f"Contrat fournisseur numéro {i}. Pénalité de retard." for i in range(20)]
    together = emb.embed_passages(texts)
    alone = [emb.embed_passages([t])[0] for t in texts[:3]]
    assert all(cos(a, b) > 0.9999 for a, b in zip(together[:3], alone, strict=True))


def test_french_semantic_relevance_and_cross_language(emb):
    q = emb.embed_query("combien de temps de garantie pour le matériel ?")
    good, bad = emb.embed_passages(["Garantie constructeur : 3 ans sur le matériel.", "Procédure de remplacement d'une station de base."])
    assert cos(q, good) > cos(q, bad)
    en = emb.embed_query("warranty duration of the hardware")
    assert cos(en, good) > cos(en, bad)


def test_token_counter_is_the_models_tokenizer(emb):
    assert emb.count_tokens("Bonjour") >= 1 and emb.count_tokens("mot " * 50) > emb.count_tokens("mot " * 5)
