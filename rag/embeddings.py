"""Embeddings denses locaux : multilingual-e5-small en ONNX sur CPU (ni GPU, ni torch, ni API payante).

Convention e5 : préfixe « query: » pour les requêtes, « passage: » pour les passages ; moyenne des tokens puis normalisation L2
(similarité cosinus = produit scalaire). Le modèle est lu depuis RAG_MODEL_DIR s'il est fourni, sinon téléchargé une fois dans le
cache Hugging Face. `HashEmbedder` : substitut déterministe pour les tests (aucun téléchargement)."""
import hashlib
import math
import os
from pathlib import Path
from typing import Protocol

import numpy as np

from rag.config import RagConfig
from rag.sparse import tokenize

DIM = 384
MAX_TOKENS = 512
BATCH = 16


class Embedder(Protocol):
    dim: int
    name: str

    def embed_passages(self, texts: list[str]) -> list[list[float]]: ...
    def embed_query(self, text: str) -> list[float]: ...
    def count_tokens(self, text: str) -> int: ...


class E5Embedder:
    def __init__(self, config: RagConfig | None = None):
        import onnxruntime as ort
        from tokenizers import Tokenizer

        cfg = config or RagConfig()
        self.name = f"{cfg.model_repo}:{cfg.model_file}"
        model_path, tok_path = self._locate(cfg)
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = int(os.getenv("RAG_THREADS", "0")) or 0     # 0 : décision d'ONNX Runtime
        self._session = ort.InferenceSession(str(model_path), opts, providers=["CPUExecutionProvider"])
        self._tok = Tokenizer.from_file(str(tok_path))
        self._tok.enable_truncation(MAX_TOKENS)
        self._tok.enable_padding()
        self._wants_type_ids = any(i.name == "token_type_ids" for i in self._session.get_inputs())
        self.dim = DIM

    @staticmethod
    def _locate(cfg: RagConfig) -> tuple[Path, Path]:
        if cfg.model_dir:
            base = Path(cfg.model_dir)
            return base / cfg.model_file, base / "onnx" / "tokenizer.json"
        from huggingface_hub import hf_hub_download
        return (Path(hf_hub_download(cfg.model_repo, cfg.model_file)), Path(hf_hub_download(cfg.model_repo, "onnx/tokenizer.json")))

    def _encode(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), BATCH):
            enc = self._tok.encode_batch(texts[i:i + BATCH])
            ids = np.array([e.ids for e in enc], dtype=np.int64)
            mask = np.array([e.attention_mask for e in enc], dtype=np.int64)
            feeds = {"input_ids": ids, "attention_mask": mask}
            if self._wants_type_ids:
                feeds["token_type_ids"] = np.zeros_like(ids)
            hidden = self._session.run(None, feeds)[0]
            vec = (hidden * mask[..., None]).sum(1) / mask.sum(1, keepdims=True)
            vec = vec / np.linalg.norm(vec, axis=1, keepdims=True)
            out += vec.astype(float).tolist()
        return out

    def embed_passages(self, texts: list[str]) -> list[list[float]]:
        return self._encode([f"passage: {t}" for t in texts]) if texts else []

    def embed_query(self, text: str) -> list[float]:
        return self._encode([f"query: {text}"])[0]

    def count_tokens(self, text: str) -> int:
        return len(self._tok.encode(text).ids)


class HashEmbedder:
    """Substitut déterministe pour les tests : sacs de mots hachés (le recouvrement lexical produit de la similarité)."""

    name = "hash-embedder"

    def __init__(self, dim: int = 64):
        self.dim = dim

    def _vec(self, text: str) -> list[float]:
        v = [0.0] * self.dim
        for tok in tokenize(text):
            v[int(hashlib.md5(tok.encode()).hexdigest(), 16) % self.dim] += 1.0
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / n for x in v]

    def embed_passages(self, texts: list[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vec(text)

    def count_tokens(self, text: str) -> int:
        return max(1, len(text) // 4)


def get_embedder(config: RagConfig | None = None) -> Embedder:
    return E5Embedder(config)
