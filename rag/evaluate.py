"""Évaluation de la récupération documentaire SANS LLM : recherche actuelle du connecteur, lexicale (BM25), dense (e5) et hybride (RRF).

    uv run python -m rag.evaluate --models onnx/model.onnx,onnx/model_qint8_avx512_vnni.onnx --tag v1
Sorties : docs/benchmarks/rag/retrieval_eval_<tag>.json et .md. Le jeu de référence (rag/eval_dataset.py) vient du manifest,
jamais de l'index.
Règle de méthode : on choisit une configuration sur `dev` et on rapporte `test` ; les deux sont toujours publiés."""
import argparse
import json
import statistics as st
import time
from dataclasses import replace
from pathlib import Path

from rag import eval_dataset as ds
from rag import metrics
from rag.config import RagConfig
from rag.embeddings import E5Embedder
from rag.ingestion import sync
from rag.retrieval import Retriever
from rag.store import Filters, VectorStore

KS = (1, 3, 5, 10)
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "benchmarks" / "rag"


def score_query(q: ds.Query, ranked_passages: list[tuple[str, str]], latency_ms: float) -> dict:
    ranked: list[str] = []
    for d, _ in ranked_passages:
        if d not in ranked:
            ranked.append(d)
    return {"qid": q.qid, "category": q.category, "kind": q.kind, "split": q.split, "latency_ms": latency_ms, "top_docs": ranked[:5],
            "recall": {k: metrics.recall_at_k(ranked, q.gold, k) for k in KS},
            "precision": {k: metrics.precision_at_k(ranked, q.gold, k) for k in KS},
            "ndcg": {k: metrics.ndcg_at_k(ranked, q.gold, k) for k in KS}, "mrr": metrics.reciprocal_rank(ranked, q.gold),
            "answer": {k: metrics.answer_at_k(ranked_passages, q.gold, q.answer_forms, k) for k in KS}}


def aggregate(rows: list[dict]) -> dict:
    pos = [r for r in rows if r["kind"] != "negative"]
    out = {"all": metrics.summarize(pos, KS)}
    for split in ("dev", "test"):
        out[split] = metrics.summarize([r for r in pos if r["split"] == split], KS)
    out["by_category"] = {c: metrics.summarize([r for r in pos if r["category"] == c], KS) for c in sorted({r["category"] for r in pos})}
    out["by_kind"] = {k: metrics.summarize([r for r in pos if r["kind"] == k], KS) for k in sorted({r["kind"] for r in pos})}
    return out


def run_variant(name: str, search, queries: list[ds.Query]) -> dict:
    """`search(query) -> [(document_id, texte)]` classé."""
    rows, neg = [], []
    for q in queries:
        t = time.perf_counter()
        passages = search(q)
        ms = (time.perf_counter() - t) * 1000
        rows.append(score_query(q, passages, ms))
    return {"variant": name, **aggregate(rows), "rows": rows, "negatives": neg}


def make_search(retriever: Retriever, mode: str, k: int = 30, doc_types: dict | None = None):
    def search(q: ds.Query):
        flt = Filters(types=[doc_types[q.gold[0]]]) if doc_types and q.gold else None
        return [(r.document_id, r.payload["text"]) for r in retriever.search(q.text, mode=mode, k=k, filters=flt)]
    return search


def negative_scores(retriever: Retriever, queries: list[ds.Query], positives: list[ds.Query]) -> dict:
    """Score brut du meilleur passage (cosinus, BM25) : questions SANS réponse vs AVEC réponse (aide à fixer un seuil d'abstention)."""
    def top(qs, mode, key):
        vals = []
        for q in qs:
            r = retriever.search(q.text, mode=mode, k=1)
            vals.append(r[0].scores.get(key, 0.0) if r else 0.0)
        return vals

    def stats(v):
        return {"min": round(min(v), 3), "median": round(st.median(v), 3), "max": round(max(v), 3)} if v else {}
    neg = [q for q in queries if q.kind == "negative"]
    out = {}
    for mode, key in (("dense", "dense"), ("lexical", "lexical")):
        out[key] = {"negatives": stats(top(neg, mode, key)), "positives": stats(top(positives[::5], mode, key))}
    return out


def main(args) -> dict:
    queries = ds.build()
    positives = [q for q in queries if q.kind != "negative"]
    from connectors.sharepoint.mock_connector import MinioSharePoint
    lib = MinioSharePoint()
    doc_types = {m["doc_id"]: m["type"] for m in json.loads((ds.data_dir() / "sharepoint" / "manifest.json").read_text(encoding="utf-8"))}
    results, index_info = [], {}

    def connector_search(q: ds.Query):
        out = []
        for h in lib.search(q.text, None, None, None, None, True, 10):
            out += [(h.document.document_id, s.get("text", "")) for s in h.snippets] or [(h.document.document_id, "")]
        return out
    results.append(run_variant("baseline : search_documents du connecteur (mots-clés + contenu)", connector_search, queries))
    for model_file in args.models.split(","):
        cfg = RagConfig(qdrant_url=":memory:", model_file=model_file, collection=f"eval_{abs(hash(model_file)) % 10**6}")
        t = time.perf_counter()
        emb = E5Embedder(cfg)
        load_s = time.perf_counter() - t
        store = VectorStore(cfg, dim=emb.dim)
        rep = sync(lib, emb, store, cfg)
        short = "int8" if "qint8" in model_file else "O4" if "O4" in model_file else "fp32"
        index_info[short] = {"model_load_s": round(load_s, 2), "index_s": rep.seconds, "passages": rep.chunks_total,
                             "passages_per_s": round(rep.chunks_total / max(rep.seconds, 1e-9), 1)}
        ret = Retriever(store, emb, cfg)
        modes = ("lexical", "dense", "hybrid") if model_file == args.models.split(",")[0] else ("dense", "hybrid")
        for mode in modes:
            results.append(run_variant(f"{mode} [{short}]", make_search(ret, mode), queries))
        results.append(run_variant(f"hybrid + filtre de type OUTILLÉ [{short}] (borne haute : l'agent choisit le bon type)",
                                   make_search(ret, "hybrid", doc_types=doc_types), queries))
        for k in (10, 60):                                   # grille de fusion : constante RRF x poids de la liste dense (choix sur dev)
            for w in (1.0, 0.5, 0.25):
                if (k, w) != (60, 1.0):
                    ret_k = Retriever(store, emb, replace(cfg, rrf_k=k, dense_weight=w))
                    results.append(run_variant(f"hybrid rrf_k={k} poids dense={w} [{short}]", make_search(ret_k, "hybrid"), queries))
        for b in (1.0, 6.0):                                 # poids des identifiants dans la requête (le défaut, 3.0, est mesuré plus haut)
            for mode, kw in (("lexical", {}), ("hybrid", {"rrf_k": 10, "dense_weight": 0.5})):
                ret_b = Retriever(store, emb, replace(cfg, id_boost=b, **kw))
                results.append(run_variant(f"{mode} id_boost={b}{' rrf_k=10 poids dense=0.5' if kw else ''} [{short}]",
                                           make_search(ret_b, mode), queries))
        index_info[short]["abstention_scores"] = negative_scores(ret, queries, positives)
    report = {"queries": len(queries), "positives": len(positives), "negatives": len(queries) - len(positives),
              "index": index_info, "results": results}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"retrieval_eval_{args.tag}.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return report


def table(report: dict, split: str) -> str:
    lines = ["| Variante | R@1 | R@3 | R@5 | P@5 | MRR | nDCG@5 | Rép.@5 | ms |", "|---|---|---|---|---|---|---|---|---|"]
    for r in report["results"]:
        s = r[split]
        ans = s["answer"][5]
        lines.append(f"| {r['variant']} | {s['recall'][1]:.3f} | {s['recall'][3]:.3f} | {s['recall'][5]:.3f} | {s['precision'][5]:.3f} | "
                     f"{s['mrr']:.3f} | {s['ndcg'][5]:.3f} | {ans if ans is None else format(ans, '.3f')} | {s['latency_ms']['mean']} |")
    return "\n".join(lines)


def markdown(report: dict, tag: str) -> str:
    cfg = RagConfig()
    out = [f"# Évaluation de la récupération documentaire (sans LLM) — `{tag}`", "",
           f"{report['positives']} requêtes avec réponse dans le corpus + {report['negatives']} sans réponse ; jeu dev/test par hachage "
           "(config choisie sur dev, test rapporté). Défauts retenus : "
           f"modèle `{cfg.model_file}`, RRF k={cfg.rrf_k}, poids dense {cfg.dense_weight}, poids des identifiants {cfg.id_boost}.", ""]
    for split in ("dev", "test"):
        out += [f"## {split}", "", table(report, split), ""]
    heads = [r["variant"].split(" (")[0] for r in report["results"][:4]]
    out += ["## Par catégorie (jeu complet) : MRR / Recall@5", "", "| Catégorie | " + " | ".join(heads) + " |", "|---|" + "---|" * 4]
    for c in sorted(report["results"][1]["by_category"]):
        cells = [f"{r['by_category'][c]['mrr']:.2f} / {r['by_category'][c]['recall'][5]:.2f}" for r in report["results"][:4]]
        out.append(f"| {c} | " + " | ".join(cells) + " |")
    out += ["", "## Index", "", "```json", json.dumps(report["index"], ensure_ascii=False, indent=1), "```", ""]
    return "\n".join(out)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--models", default="onnx/model.onnx,onnx/model_qint8_avx512_vnni.onnx")
    p.add_argument("--tag", default="v1")
    args = p.parse_args()
    rep = main(args)
    (OUT / f"retrieval_eval_{args.tag}.md").write_text(markdown(rep, args.tag), encoding="utf-8")
    for split in ("dev", "test"):
        print(f"\n### {split}\n" + table(rep, split))
    print("\nindex :", json.dumps(rep["index"], ensure_ascii=False))
