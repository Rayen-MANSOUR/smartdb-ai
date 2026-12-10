"""Configuration du RAG (variables d'environnement, valeurs par défaut sûres : aucun service payant, CPU uniquement)."""
import os
from dataclasses import dataclass


def _int(name: str, default: int) -> int:
    return int(os.getenv(name, default))


@dataclass(frozen=True)
class RagConfig:
    qdrant_url: str = os.getenv("QDRANT_URL", "http://localhost:6333")      # ":memory:" accepté (tests, expériences)
    qdrant_api_key: str | None = os.getenv("QDRANT_API_KEY") or None
    collection: str = os.getenv("RAG_COLLECTION", "novatel_docs")
    model_repo: str = os.getenv("RAG_MODEL_REPO", "intfloat/multilingual-e5-small")
    model_file: str = os.getenv("RAG_MODEL_FILE", "onnx/model.onnx")         # onnx/model_qint8_avx512_vnni.onnx : 4× plus petit
    model_dir: str | None = os.getenv("RAG_MODEL_DIR") or None               # dossier local déjà téléchargé (sinon cache Hugging Face)
    chunk_tokens: int = _int("RAG_CHUNK_TOKENS", 256)
    chunk_overlap: int = _int("RAG_CHUNK_OVERLAP", 32)
    top_k: int = _int("RAG_TOP_K", 5)
    candidates: int = _int("RAG_CANDIDATES", 30)                              # profondeur de chaque liste avant fusion
    rrf_k: int = _int("RAG_RRF_K", 10)                                         # choisi sur dev (rag.evaluate)
    dense_weight: float = float(os.getenv("RAG_DENSE_WEIGHT", "0.5"))        # choisi sur dev ; lexical = 1
    id_boost: float = float(os.getenv("RAG_ID_BOOST", "3.0"))                 # poids des identifiants métier dans la requête lexicale
    mode: str = os.getenv("RAG_MODE", "hybrid")                               # lexical | dense | hybrid
    max_rounds: int = _int("RAG_MAX_ROUNDS", 3)                               # recherches (et reformulations) maximum par question
    rerank: bool = os.getenv("RAG_RERANK", "false").lower() in ("1", "true", "yes")
    min_score: float = float(os.getenv("RAG_MIN_SCORE", "0"))                 # seuil de pertinence (0 : désactivé)

    @property
    def index_version(self) -> str:
        """Change quand le modèle ou le découpage change : tous les passages sont alors réindexés."""
        return f"{self.model_repo}|{self.model_file}|{self.chunk_tokens}|{self.chunk_overlap}|v1"
