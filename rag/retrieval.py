"""Recherche documentaire : lexicale (BM25), dense (e5) ou hybride (fusion RRF), avec filtres de métadonnées et permissions.

La fusion RRF est calculée côté application (rang → 1/(k+rang)) : transparente, testable et identique en mode local et sur serveur.
Un reranker léger (cross-encoder CPU) est optionnel (RAG_RERANK), désactivé tant que l'évaluation ne le justifie pas."""
from __future__ import annotations

from dataclasses import dataclass, field

from connectors.permissions import LEVELS, Principal, default_principal
from rag import sparse
from rag.config import RagConfig
from rag.embeddings import Embedder
from rag.store import Filters, Hit, VectorStore

MODES = ("lexical", "dense", "hybrid")


@dataclass
class Result:
    chunk_id: str
    score: float
    payload: dict
    ranks: dict[str, int] = field(default_factory=dict)        # rang dans chaque liste (explicabilité)
    scores: dict[str, float] = field(default_factory=dict)     # score brut dans chaque liste (cosinus, BM25)

    @property
    def document_id(self) -> str:
        return self.payload["document_id"]


def rrf(lists: dict[str, list[Hit]], k: int = 60, weights: dict[str, float] | None = None) -> list[Result]:
    """Reciprocal Rank Fusion : score = Σ poids × 1/(k + rang) sur les listes où le passage apparaît (poids 1 par défaut)."""
    merged: dict[str, Result] = {}
    for name, hits in lists.items():
        for rank, h in enumerate(hits, 1):
            r = merged.setdefault(h.chunk_id, Result(h.chunk_id, 0.0, h.payload))
            r.score += (weights or {}).get(name, 1.0) / (k + rank)
            r.ranks[name] = rank
            r.scores[name] = h.score
    return sorted(merged.values(), key=lambda r: (-r.score, r.chunk_id))


def permission_filters(principal: Principal, flt: Filters | None = None) -> Filters:
    """Ajoute les permissions du Principal aux filtres : appliquées AVANT la recherche (un passage interdit n'est jamais renvoyé)."""
    flt = flt or Filters()
    allowed = [lvl for lvl, n in LEVELS.items() if n <= LEVELS[principal.clearance]]
    return Filters(types=flt.types, source_ids=flt.source_ids, entity_ids=flt.entity_ids, document_ids=flt.document_ids,
                   valid_on=flt.valid_on, allowed_sensitivities=allowed,
                   denied_sources=sorted({*(flt.denied_sources or []), *principal.denied_sources}) or None)


class Retriever:
    def __init__(self, store: VectorStore, embedder: Embedder, config: RagConfig | None = None, principal: Principal | None = None):
        self.store, self.embedder = store, embedder
        self.config = config or store.config
        self.principal = principal or default_principal()

    def search(self, query: str, *, mode: str | None = None, k: int | None = None, filters: Filters | None = None) -> list[Result]:
        mode = mode or self.config.mode
        if mode not in MODES:
            raise ValueError(f"mode inconnu : {mode!r} (choix : {', '.join(MODES)})")
        k = k or self.config.top_k
        flt = permission_filters(self.principal, filters)
        depth = max(k, self.config.candidates)
        lists: dict[str, list[Hit]] = {}
        if mode in ("lexical", "hybrid"):
            idx, val = sparse.encode_query(query, self.config.id_boost)
            lists["lexical"] = self.store.search_sparse(idx, val, depth, flt)
        if mode in ("dense", "hybrid"):
            lists["dense"] = self.store.search_dense(self.embedder.embed_query(query), depth, flt)
        if len(lists) == 1:
            name, hits = next(iter(lists.items()))
            results = [Result(h.chunk_id, h.score, h.payload, {name: i}, {name: h.score}) for i, h in enumerate(hits, 1)]
        else:
            results = rrf(lists, self.config.rrf_k, {"dense": self.config.dense_weight})
        if self.config.min_score:
            results = [r for r in results if r.score >= self.config.min_score]
        return results[:k]

    def documents(self, results: list[Result], k: int | None = None) -> list[str]:
        """Documents distincts, dans l'ordre du meilleur passage (évaluation au niveau document)."""
        seen: dict[str, None] = {}
        for r in results:
            seen.setdefault(r.document_id, None)
        return list(seen)[:k]
