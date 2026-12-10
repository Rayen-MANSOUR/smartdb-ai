"""Intégration contre un VRAI serveur Qdrant (index de payload, filtres, suppression). Ignoré si QDRANT_URL n'est pas joignable.

    docker compose -f docker-compose.yml -f docker-compose.eval.yml up -d qdrant
    QDRANT_URL=http://127.0.0.1:6333 uv run pytest tests/rag"""
import os
import uuid
from dataclasses import replace

import pytest

from connectors.permissions import Principal
from rag import ingestion
from rag.config import RagConfig
from rag.embeddings import HashEmbedder
from rag.retrieval import Retriever
from rag.store import Filters, VectorStore

URL = os.getenv("QDRANT_URL", "")


def _reachable() -> bool:
    if not URL or URL == ":memory:":
        return False
    try:
        return VectorStore(RagConfig(qdrant_url=URL)).health()
    except Exception:  # noqa: BLE001
        return False


pytestmark = pytest.mark.skipif(not _reachable(), reason="aucun serveur Qdrant joignable (QDRANT_URL)")


@pytest.fixture()
def server(lib):
    cfg = replace(RagConfig(qdrant_url=URL), collection=f"test_{uuid.uuid4().hex[:8]}", chunk_tokens=64, chunk_overlap=8)
    emb = HashEmbedder()
    store = VectorStore(cfg, dim=emb.dim)
    yield cfg, emb, store
    store.client.delete_collection(store.name)


def test_real_server_end_to_end_with_filters_and_incremental_updates(server, lib):
    cfg, emb, store = server
    r1 = ingestion.sync(lib, emb, store, cfg)
    assert len(r1.added_docs) == 7 and store.count() == r1.chunks_total and not r1.errors
    indexed = set(store.client.get_collection(store.name).payload_schema)
    assert {"type", "entity_ids", "valid_from_day", "valid_to_day", "sensitivity"} <= indexed
    ret = Retriever(store, emb, cfg, principal=Principal(clearance="confidential"))
    in_force = ret.search("pénalité de retard", k=10, filters=Filters(entity_ids=["SUP-001"], types=["contract"], valid_on="2026-12-01"))
    assert [r.document_id for r in in_force] == ["DOC-CTR-NEW"]
    assert ret.search("pénalité", k=5, filters=Filters(types=["contract"], valid_on="2019-01-01")) == []
    internal = Retriever(store, emb, cfg, principal=Principal(clearance="internal"))
    assert not internal.search("classement fournisseur note", mode="lexical", k=10, filters=Filters(types=["audit_report"]))
    lib.docs.pop("DOC-DS-REF-0002")
    r2 = ingestion.sync(lib, emb, store, cfg)
    assert r2.deleted_docs == ["DOC-DS-REF-0002"] and r2.unchanged == 6 and "DOC-DS-REF-0002" not in store.existing()
