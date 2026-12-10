"""Index Qdrant (complément documentaire : la source de vérité reste le SharePoint simulé). Vecteurs denses (cosinus) et creux (BM25,
modificateur IDF), filtres sur les métadonnées, mises à jour incrémentales et suppression des passages obsolètes."""
from __future__ import annotations

from dataclasses import dataclass

from qdrant_client import QdrantClient, models

from rag.config import RagConfig

DENSE, SPARSE = "dense", "bm25"
INDEXED_FIELDS = {"document_id": "keyword", "type": "keyword", "source_id": "keyword", "entity_ids": "keyword",
                  "sensitivity": "keyword", "domain": "keyword", "doc_hash": "keyword", "valid_from_day": "integer",
                  "valid_to_day": "integer"}


@dataclass
class Hit:
    chunk_id: str
    score: float
    payload: dict


@dataclass
class Filters:
    """Filtres de récupération. `max_sensitivity` / `denied_sources` appliquent les permissions du Principal AVANT la recherche."""

    types: list[str] | None = None
    source_ids: list[str] | None = None
    entity_ids: list[str] | None = None
    document_ids: list[str] | None = None
    valid_on: str | None = None                  # AAAA-MM-JJ : ne garde que les documents valides ce jour-là
    allowed_sensitivities: list[str] | None = None
    denied_sources: list[str] | None = None


def build_filter(f: Filters | None) -> models.Filter | None:
    if f is None:
        return None
    must, must_not = [], []
    for key, vals in (("type", f.types), ("source_id", f.source_ids), ("entity_ids", f.entity_ids), ("document_id", f.document_ids),
                      ("sensitivity", f.allowed_sensitivities)):
        if vals:
            must.append(models.FieldCondition(key=key, match=models.MatchAny(any=list(vals))))
    if f.denied_sources:
        must_not.append(models.FieldCondition(key="source_id", match=models.MatchAny(any=list(f.denied_sources))))
    if f.valid_on:
        day = int(f.valid_on.replace("-", ""))
        must += [models.FieldCondition(key="valid_from_day", range=models.Range(lte=day)),
                 models.FieldCondition(key="valid_to_day", range=models.Range(gte=day))]
    return models.Filter(must=must or None, must_not=must_not or None) if (must or must_not) else None


class VectorStore:
    def __init__(self, config: RagConfig | None = None, client: QdrantClient | None = None, dim: int = 384):
        self.config = config or RagConfig()
        self.dim = dim
        if client is not None:
            self.client = client
        elif self.config.qdrant_url == ":memory:":
            self.client = QdrantClient(":memory:")
        else:
            self.client = QdrantClient(url=self.config.qdrant_url, api_key=self.config.qdrant_api_key, timeout=30)

    @property
    def name(self) -> str:
        return self.config.collection

    def health(self) -> bool:
        try:
            self.client.get_collections()
            return True
        except Exception:  # noqa: BLE001 - toute indisponibilité = non sain
            return False

    def ensure(self) -> None:
        if self.client.collection_exists(self.name):
            return
        self.client.create_collection(
            self.name, vectors_config={DENSE: models.VectorParams(size=self.dim, distance=models.Distance.COSINE)},
            sparse_vectors_config={SPARSE: models.SparseVectorParams(modifier=models.Modifier.IDF)})
        if self.config.qdrant_url == ":memory:":      # le mode local n'a pas d'index de payload (avertissement inutile)
            return
        for fld, kind in INDEXED_FIELDS.items():
            schema = models.PayloadSchemaType.KEYWORD if kind == "keyword" else models.PayloadSchemaType.INTEGER
            self.client.create_payload_index(self.name, fld, schema)

    def count(self) -> int:
        return self.client.count(self.name, exact=True).count if self.client.collection_exists(self.name) else 0

    def existing(self) -> dict[str, dict]:
        """{document_id: {"doc_hash": ..., "ids": {point ids}}} : état de l'index pour la synchronisation incrémentale."""
        out: dict[str, dict] = {}
        if not self.client.collection_exists(self.name):
            return out
        offset = None
        while True:
            points, offset = self.client.scroll(self.name, limit=256, offset=offset, with_payload=["document_id", "doc_hash"],
                                                with_vectors=False)
            for p in points:
                d = out.setdefault(p.payload["document_id"], {"doc_hash": p.payload.get("doc_hash"), "ids": set()})
                d["ids"].add(str(p.id))
            if offset is None:
                return out

    def upsert(self, ids: list[str], dense: list[list[float]], sparse: list[tuple[list[int], list[float]]], payloads: list[dict]) -> None:
        points = [models.PointStruct(id=i, vector={DENSE: d, SPARSE: models.SparseVector(indices=s[0], values=s[1])}, payload=p)
                  for i, d, s, p in zip(ids, dense, sparse, payloads, strict=True)]
        for i in range(0, len(points), 128):
            self.client.upsert(self.name, points[i:i + 128], wait=True)

    def delete(self, ids: list[str]) -> None:
        if ids:
            self.client.delete(self.name, models.PointIdsList(points=list(ids)), wait=True)

    def search_dense(self, vector: list[float], limit: int, flt: Filters | None = None) -> list[Hit]:
        r = self.client.query_points(self.name, query=vector, using=DENSE, query_filter=build_filter(flt), limit=limit,
                                     with_payload=True)
        return [Hit(str(p.id), p.score, p.payload) for p in r.points]

    def search_sparse(self, indices: list[int], values: list[float], limit: int, flt: Filters | None = None) -> list[Hit]:
        if not indices:
            return []
        r = self.client.query_points(self.name, query=models.SparseVector(indices=indices, values=values), using=SPARSE,
                                     query_filter=build_filter(flt), limit=limit, with_payload=True)
        return [Hit(str(p.id), p.score, p.payload) for p in r.points]
