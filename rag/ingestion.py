"""Ingestion : SharePoint simulé -> passages -> embeddings locaux + BM25 -> Qdrant, de façon incrémentale.

    uv run python -m rag.ingestion            # synchronise (ajoute / met à jour / supprime) ; --rebuild : repart d'un index vide
    uv run python -m rag.ingestion --dry-run  # montre ce qui changerait

Aucun appel LLM. Documents lus via le connecteur (contrôles d'accès, taille, extraction sans exécution) ; la vérité de génération
(`facts` du manifest) n'est jamais lue ni indexée ; les passages ressemblant à un secret sont écartés ; le contenu reste une donnée
non fiable (les avertissements d'injection sont conservés dans le payload)."""
import argparse
import time
from dataclasses import asdict, dataclass, field

from connectors.exceptions import ConnectorError
from connectors.sharepoint.mock_connector import MinioSharePoint
from connectors.sharepoint.safety import detect_injection
from rag import sparse
from rag.chunking import Chunk, chunk_document
from rag.config import RagConfig
from rag.embeddings import Embedder, get_embedder
from rag.store import VectorStore


@dataclass
class SyncReport:
    documents: int = 0
    unchanged: int = 0
    added_docs: list[str] = field(default_factory=list)
    updated_docs: list[str] = field(default_factory=list)
    deleted_docs: list[str] = field(default_factory=list)
    chunks_upserted: int = 0
    chunks_deleted: int = 0
    chunks_total: int = 0
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    seconds: float = 0.0
    dry_run: bool = False


def sync(library: MinioSharePoint | None = None, embedder: Embedder | None = None, store: VectorStore | None = None,
         config: RagConfig | None = None, *, rebuild: bool = False, dry_run: bool = False) -> SyncReport:
    cfg = config or RagConfig()
    lib = library or MinioSharePoint()
    store = store or VectorStore(cfg)
    embedder = embedder or get_embedder(cfg)
    start = time.perf_counter()
    report = SyncReport(dry_run=dry_run)
    if rebuild and not dry_run and store.client.collection_exists(store.name):
        store.client.delete_collection(store.name)
    if not dry_run:
        store.ensure()
    known = store.existing()
    live: set[str] = set()
    for info in lib.all_documents():
        report.documents += 1
        try:
            info, units = lib.iter_units(info.document_id)
        except ConnectorError as e:                        # un document illisible ne bloque pas l'indexation des autres
            report.errors.append(f"{info.document_id} : {type(e).__name__}: {e}")
            live.add(info.document_id)                     # on garde l'ancienne version indexée plutôt que de la supprimer sur une panne
            continue
        live.add(info.document_id)
        chunks, warns = chunk_document(info, units, max_tokens=cfg.chunk_tokens, overlap=cfg.chunk_overlap,
                                       count=embedder.count_tokens, index_version=cfg.index_version)
        report.warnings += warns
        for c in chunks:
            c.payload["warnings"] = detect_injection(c.text)       # signalé, jamais exécuté
        old = known.get(info.document_id)
        new_ids = {c.chunk_id for c in chunks}
        new_hash = chunks[0].payload["doc_hash"] if chunks else None
        if old and new_hash and old["doc_hash"] == new_hash and old["ids"] == new_ids:
            report.unchanged += 1
            continue
        (report.updated_docs if old else report.added_docs).append(info.document_id)
        todo = [c for c in chunks if not old or c.chunk_id not in old["ids"]]
        stale = sorted(old["ids"] - new_ids) if old else []
        report.chunks_upserted += len(todo)
        report.chunks_deleted += len(stale)
        if not dry_run:
            _write(store, embedder, todo)
            store.delete(stale)
    for doc_id, old in known.items():                      # document supprimé de la bibliothèque : ses passages sont obsolètes
        if doc_id not in live:
            report.deleted_docs.append(doc_id)
            report.chunks_deleted += len(old["ids"])
            if not dry_run:
                store.delete(sorted(old["ids"]))
    report.chunks_total = store.count() if not dry_run else report.chunks_total
    report.seconds = round(time.perf_counter() - start, 2)
    return report


def _write(store: VectorStore, embedder: Embedder, chunks: list[Chunk]) -> None:
    if not chunks:
        return
    dense = embedder.embed_passages([c.embed_text for c in chunks])
    store.upsert([c.chunk_id for c in chunks], dense, [sparse.encode_document(c.embed_text) for c in chunks],
                 [c.payload for c in chunks])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--rebuild", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args()
    r = sync(rebuild=a.rebuild, dry_run=a.dry_run)
    d = asdict(r)
    for k in ("added_docs", "updated_docs", "deleted_docs"):
        d[k] = len(d[k])
    print(d)
