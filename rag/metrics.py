"""Métriques de récupération (pures, déterministes, sans LLM). Pertinence binaire au niveau document ; la liste classée est la liste
des documents distincts dans l'ordre de leur meilleur passage."""
import math
import statistics as st


def recall_at_k(ranked: list[str], gold: list[str], k: int) -> float:
    return len(set(ranked[:k]) & set(gold)) / len(gold) if gold else 0.0


def precision_at_k(ranked: list[str], gold: list[str], k: int) -> float:
    """Précision sur les k premières places (une place vide compte comme non pertinente)."""
    return len(set(ranked[:k]) & set(gold)) / k if k else 0.0


def reciprocal_rank(ranked: list[str], gold: list[str]) -> float:
    for i, d in enumerate(ranked, 1):
        if d in gold:
            return 1.0 / i
    return 0.0


def ndcg_at_k(ranked: list[str], gold: list[str], k: int) -> float:
    dcg = sum(1.0 / math.log2(i + 1) for i, d in enumerate(ranked[:k], 1) if d in gold)
    ideal = sum(1.0 / math.log2(i + 1) for i in range(1, min(len(gold), k) + 1))
    return dcg / ideal if ideal else 0.0


def answer_at_k(passages: list[tuple[str, str]], gold: list[str], forms: list[str], k: int) -> float | None:
    """1 si l'un des k premiers passages (document, texte) appartient à un document pertinent ET contient une forme de la réponse.
    None si la requête n'a pas de réponse attendue mesurable."""
    if not gold or not forms:
        return None
    return float(any(d in gold and any(f in t for f in forms) for d, t in passages[:k]))


def summarize(rows: list[dict], ks: tuple[int, ...] = (1, 3, 5, 10)) -> dict:
    """Moyennes sur des lignes {recall: {k: v}, precision: {k: v}, mrr, ndcg: {k: v}, answer: {k: v|None}, latency_ms}."""
    if not rows:
        return {"queries": 0}
    out: dict = {"queries": len(rows), "mrr": round(st.mean(r["mrr"] for r in rows), 4)}
    for name in ("recall", "precision", "ndcg"):
        out[name] = {k: round(st.mean(r[name][k] for r in rows), 4) for k in ks}
    ans = {k: [r["answer"][k] for r in rows if r["answer"][k] is not None] for k in ks}
    out["answer"] = {k: round(st.mean(v), 4) if v else None for k, v in ans.items()}
    lat = sorted(r["latency_ms"] for r in rows)
    p95 = lat[min(len(lat) - 1, int(0.95 * len(lat)))]
    out["latency_ms"] = {"mean": round(st.mean(lat), 1), "p50": round(lat[len(lat) // 2], 1), "p95": round(p95, 1)}
    return out
