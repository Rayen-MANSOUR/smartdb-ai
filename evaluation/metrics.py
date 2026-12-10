"""Métriques d'évaluation : pures et déterministes (aucun appel LLM)."""
import asyncio
import re
from collections import defaultdict

from openai import RateLimitError

from agents.critic_agent import _DASHES, extract_numbers

REFUSAL_PREFIX = "Je ne peux pas répondre"
_WARNING = "\n\n⚠ Vérification"
_TOLERANCE = 0.006


def strip_warning(answer: str) -> str:
    """Retire l'avertissement du Critic (il ne fait pas partie de la réponse évaluée)."""
    return answer.split(_WARNING)[0]


def normalize_text(s: str) -> str:
    return re.sub(r"\s+", " ", _DASHES.sub("-", s)).casefold().strip()


def flatten_truth(rows: list[list]) -> tuple[list[float], list[str]]:
    """Valeurs attendues (nombres et textes) à retrouver dans la réponse."""
    numbers, strings = [], []
    for row in rows:
        for v in row:
            if isinstance(v, bool) or v is None:
                continue
            if isinstance(v, (int, float)) or re.fullmatch(r"-?\d+(\.\d+)?", str(v)):
                numbers.append(float(v))  # inclut les NUMERIC PostgreSQL, sérialisés en texte ('0.98')
            else:
                strings.append(str(v))
    return numbers, strings


def _number_in(answer: str, found: list[float], expected: float) -> bool:
    if any(abs(f - expected) <= max(_TOLERANCE, 1e-4 * abs(expected)) for f in found):
        return True
    # extract_numbers ignore les années : une valeur attendue de 1900-2100 est cherchée telle quelle
    return expected == int(expected) and bool(re.search(rf"(?<![\d.,]){int(expected)}(?![\d.,]\d|\d)", answer))


def score(answer: str, numbers: list[float], strings: list[str]) -> dict:
    """Correct si TOUTES les valeurs attendues figurent dans la réponse."""
    answer = strip_warning(answer)
    found = [v for _, v in extract_numbers(_DASHES.sub("-", answer))]
    norm = normalize_text(answer)
    missing = [n for n in numbers if not _number_in(answer, found, n)]
    missing += [s for s in strings if normalize_text(s) not in norm]
    return {"correct": not missing, "missing": missing}


def is_refusal(answer: str) -> bool:
    return answer.strip().startswith(REFUSAL_PREFIX)


def percentile(values: list[float], q: float) -> float:
    """Percentile par interpolation linéaire (0 si la liste est vide). Sur ~21 questions, P95 est indicatif."""
    if not values:
        return 0.0
    xs = sorted(values)
    pos = (len(xs) - 1) * q / 100
    lo, hi = int(pos), min(int(pos) + 1, len(xs) - 1)
    return round(xs[lo] + (xs[hi] - xs[lo]) * (pos - lo), 1)


def _tool_stats(ok_records: list[dict]) -> dict:
    """Taux de réussite des appels d'outils, si les résultats enregistrent `n_tool_errors` (None sinon : anciens résultats)."""
    known = [r for r in ok_records if "n_tool_errors" in r]
    if not known or len(known) != len(ok_records):
        return {"tool_calls": None, "tool_calls_ok": None, "tool_success_rate": None}
    total = sum(r["n_tools"] for r in known)
    good = total - sum(r["n_tool_errors"] for r in known)
    return {"tool_calls": total, "tool_calls_ok": good, "tool_success_rate": round(good / total, 3) if total else None}


def summarize(records: list[dict]) -> dict:
    """Agrégats globaux et par catégorie."""
    def agg(rs: list[dict]) -> dict:
        n = len(rs)
        ok = [r for r in rs if not r.get("error")]
        return {
            "n": n,
            "correct": sum(r["correct"] for r in rs),
            "accuracy": round(sum(r["correct"] for r in rs) / n, 3) if n else 0.0,
            "routing_ok": sum(r.get("routing_ok", False) for r in ok),
            "critic_flagged": sum(not r["critic_ok"] for r in ok if r.get("critic_ok") is not None),
            "errors": n - len(ok),
            "avg_duration_s": round(sum(r["duration_s"] for r in ok) / len(ok), 1) if ok else 0.0,
            "avg_tool_calls": round(sum(r["n_tools"] for r in ok) / len(ok), 1) if ok else 0.0,
            "p50_duration_s": percentile([r["duration_s"] for r in ok], 50),
            "p95_duration_s": percentile([r["duration_s"] for r in ok], 95),
            **_tool_stats(ok),
        }
    by_cat = defaultdict(list)
    for r in records:
        by_cat[r["category"]].append(r)
    return {"overall": agg(records), "by_category": {c: agg(rs) for c, rs in by_cat.items()}}


# ---- quota du fournisseur : limite temporaire (par minute) ≠ limite quotidienne ----------------------------------------------------
_DAILY = re.compile(r"per day|\(TPD\)|\(RPD\)", re.I)
_RETRY_IN = re.compile(r"try again in\s+(?:(\d+)h)?(?:(\d+)m(?!s))?(?:([\d.]+)s)?", re.I)


def rate_limit_wait(error: Exception) -> float | None:
    """Secondes à attendre si la limite est temporaire (tokens/requêtes par minute) ; None si elle est quotidienne (arrêt propre)."""
    msg = str(error)
    if _DAILY.search(msg):
        return None
    m = _RETRY_IN.search(msg)
    wait = (int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60 + float(m.group(3) or 0)) if m else 0.0
    return min(max(wait, 10.0) + 3.0, 120.0)


async def run_with_quota(factory, retries: int = 4):
    """Exécute `factory()` ; sur limite TEMPORAIRE attend puis recommence (au plus `retries` fois) ; sur limite quotidienne ou
    après épuisement des essais, relève RateLimitError (la campagne s'arrête proprement et reprend plus tard)."""
    for attempt in range(retries + 1):
        try:
            return await factory()
        except RateLimitError as e:
            wait = rate_limit_wait(e)
            if wait is None or attempt == retries:
                print(f"  limite du fournisseur : {'quotidienne' if wait is None else 'minute (essais épuisés)'} — {str(e)[:160]}")
                raise
            print(f"  limite par minute atteinte, nouvel essai dans {wait:.0f} s ({attempt + 1}/{retries})")
            await asyncio.sleep(wait)
