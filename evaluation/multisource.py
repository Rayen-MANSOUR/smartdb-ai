"""Benchmark multisource (Phase 4) : documents, ERP, croisements SQL+documents, ERP+documents, 3 sources, ambigu, sans réponse.

    uv run python -m evaluation.multisource                        # tout (reprend là où le dernier lancement s'est arrêté)
    uv run python -m evaluation.multisource --ids ms-01,ms-04      # quelques scénarios
    uv run python -m evaluation.multisource --tag v2-small-phase4  # étiquette des données/configuration : résultats distincts
    uv run python -m evaluation.multisource --report-only          # régénère le rapport sans appeler le LLM
    uv run python -m evaluation.multisource --rescore              # recalcule les verdicts stockés (vérités recalculées, sans LLM)

Complémentaire du benchmark historique (`evaluation.benchmark`, 21 questions) : il ne le remplace pas et n'écrit jamais dans ses
fichiers. Résultats : evaluation/results/multisource/<modèle>[__<tag>].json ; rapport : docs/benchmarks/multisource/<…>.md.
Les vérités viennent de `evaluation.multisource_truth` (manifest, CSV de l'ERP, SQL direct) : jamais d'un LLM ni des agents.
"""
import argparse
import asyncio
import json
import os
import re
import time
from datetime import date
from functools import partial
from pathlib import Path

from openai import RateLimitError

from agents import supervisor
from evaluation import metrics
from evaluation import multisource_truth as truth
from evaluation.benchmark import ROOT, git_version, slug
from llm import usage

RESULTS_DIR = ROOT / "evaluation" / "results" / "multisource"
REPORTS_DIR = ROOT / "docs" / "benchmarks" / "multisource"
NO_ANSWER = re.compile(r"\b(?:aucun[e]?|introuvable|n'existe pas|pas (?:d'|de )information|ne (?:trouve|dispose|figure)|non disponible|"
                       r"pas disponible|impossible)\b", re.I)


def is_no_answer(answer: str) -> bool:
    """Refus explicite, ou constat clair d'absence d'information (sans nombre inventé en réponse)."""
    text = metrics.strip_warning(answer)
    return metrics.is_refusal(text) or bool(NO_ANSWER.search(text))


def best_score(answer: str, alternatives: list) -> dict:
    """Correct si au moins une alternative est entièrement retrouvée ; sinon on garde la moins éloignée pour le diagnostic."""
    scored = [(metrics.score(answer, nums, strs), (nums, strs)) for nums, strs in alternatives]
    ok = next((s for s, _ in scored if s["correct"]), None)
    best, exp = ok and (ok, next(e for s, e in scored if s is ok)) or min(scored, key=lambda x: len(x[0]["missing"]))
    return {**best, "expected": [*exp[0], *exp[1]]}


def _covers(have: set[str], needed: list[str]) -> bool:
    return all(n in have for n in needed)


def evaluate(item: dict, state: dict, alternatives: list | None) -> dict:
    """Métriques d'une réponse. Pur et déterministe (testé sans LLM)."""
    answer = state["answer"]
    results = state.get("results", {})
    agents = sorted(results)
    plan_ids = {s["source_id"] for s in state.get("plan", {}).get("sources", [])}
    refs = state.get("references", [])
    ref_ids = {r["document_id"] for r in refs if r.get("document_id")} | {r["source_id"] for r in refs}
    verdict = state.get("verdict") or {}
    refusal = bool(item.get("refusal"))
    rec = {}
    if refusal:
        correct = is_no_answer(answer)
        rec.update(correct=correct, missing=[] if correct else ["(refus attendu)"], expected=["(refus)"])
    else:
        rec.update(best_score(answer, alternatives or []))
    routing = (not agents) if refusal else sorted(agents) in [sorted(a) for a in item["agents"]]
    rec["routing_ok"] = routing or (refusal and is_no_answer(answer))
    rec["source_ok"] = None if refusal or not item["sources"] else any(_covers(plan_ids, alt) for alt in item["sources"])
    cited = bool(item["refs"]) and not refusal
    rec["citation_ok"] = (any(_covers(ref_ids, alt) for alt in item["refs"]) and not verdict.get("unknown_documents")
                          and not verdict.get("unverified_quotes") and not verdict.get("unverified_pages")) if cited else None
    n_tools = sum(len(r["trace"]) for r in results.values())
    n_err = sum(t.get("status") == "error" for r in results.values() for t in r["trace"])
    rec["task_completed"] = bool(answer.strip()) and not answer.startswith("Limite d'itérations") and (
        rec["correct"] if refusal else not metrics.is_refusal(answer))
    rec.update(answer=answer, agents=agents, plan_sources=sorted(plan_ids),
               references=[r.get("document_id") or r["source_id"] for r in refs], critic_ok=verdict.get("ok"),
               warnings=verdict.get("warnings", []), n_tools=n_tools, n_tool_errors=n_err)
    return rec


async def run_item(item: dict, tag: str) -> dict:
    from evaluation.benchmark import _current_model
    start = time.perf_counter()
    state = await supervisor.ask(item["question"])
    alternatives = item["truth"]() if item.get("truth") else None
    rec = {"id": item["id"], "category": item["category"], "question": item["question"], "model": _current_model(), "data": tag,
           **evaluate(item, state, alternatives)}
    rec.update(transport=os.getenv("MCP_TRANSPORT", "local").lower(), duration_s=round(time.perf_counter() - start, 1), error=None)
    return rec


def _rate(rs: list[dict], key: str) -> tuple[int, int]:
    known = [r[key] for r in rs if r.get(key) is not None and not r.get("error")]
    return sum(bool(v) for v in known), len(known)


def summarize(recs: list[dict]) -> dict:
    ok = [r for r in recs if not r.get("error")]
    out = {"n": len(recs), "errors": len(recs) - len(ok), "correct": sum(r["correct"] for r in recs)}
    for name, key in (("routing", "routing_ok"), ("source_selection", "source_ok"), ("citation", "citation_ok"),
                      ("task_completion", "task_completed")):
        out[name] = _rate(recs, key)
    calls = sum(r["n_tools"] for r in ok)
    out.update(tool_calls=calls, tool_success=(calls - sum(r["n_tool_errors"] for r in ok), calls),
               avg_duration_s=round(sum(r["duration_s"] for r in ok) / len(ok), 1) if ok else 0.0,
               p50_duration_s=metrics.percentile([r["duration_s"] for r in ok], 50),
               p95_duration_s=metrics.percentile([r["duration_s"] for r in ok], 95),
               avg_tool_calls=round(calls / len(ok), 1) if ok else 0.0)
    return out


def _frac(t: tuple[int, int]) -> str:
    return "n/a" if t[1] == 0 else f"{t[0]}/{t[1]} ({t[0] / t[1]:.0%})"


def build_report(results: dict[str, dict], model: str, version: str, data: str) -> str:
    recs = [results[s["id"]] for s in truth.SCENARIOS if s["id"] in results]
    o = summarize(recs)
    cfg = recs[0].get("transport", "?") if recs else "?"
    lines = [
        "# Benchmark multisource (Phase 4)", "",
        f"Généré le {date.today().isoformat()} · modèle : `{model}` · données : `{data}` · code : `{version}` · transport MCP : `{cfg}` · "
        f"{o['n']}/{len(truth.SCENARIOS)} scénarios évalués.", "",
        "Vérités calculées sans LLM (manifest, CSV de l'ERP, SQL) ; une réponse est correcte si toutes les valeurs attendues y figurent. "
        "Ce benchmark **complète** le benchmark historique de 21 questions sans le remplacer.", "",
        "## Synthèse", "",
        f"- **Précision des réponses : {o['correct']}/{o['n']} ({o['correct'] / o['n']:.0%})**" if o["n"] else "- Aucun résultat",
        f"- Routage (agents attendus) : {_frac(o['routing'])}",
        f"- Sélection des sources (Discovery) : {_frac(o['source_selection'])}",
        f"- Exactitude des citations (documents/sources attendus, aucune citation inventée) : {_frac(o['citation'])}",
        f"- Complétion de tâche : {_frac(o['task_completion'])}",
        f"- Appels d'outils réussis : {_frac(o['tool_success'])} · moyenne {o['avg_tool_calls']} appels par scénario",
        f"- Latence : moyenne {o['avg_duration_s']} s · P50 {o['p50_duration_s']} s · P95 {o['p95_duration_s']} s "
        f"(indicatif, {o['n']} scénarios)",
        f"- Erreurs d'exécution : {o['errors']}", "",
        "| ID | Catégorie | Résultat | Routage | Sources | Citations | Agents | Question |", "|---|---|---|---|---|---|---|---|"]
    mark = {True: "✅", False: "❌", None: "—"}
    for r in recs:
        res = "💥" if r.get("error") else mark[r["correct"]]
        lines.append(f"| {r['id']} | {r['category']} | {res} | {mark[r.get('routing_ok')]} | {mark[r.get('source_ok')]} | "
                     f"{mark[r.get('citation_ok')]} | {', '.join(r.get('agents', [])) or '—'} | {r['question']} |")
    fails = [r for r in recs if not r["correct"]]
    if fails:
        lines += ["", "## Échecs à analyser", ""]
        for r in fails:
            lines += [f"### {r['id']} — {r['question']}", "", f"- Attendu : {r.get('expected')} · manquant : {r.get('missing')}",
                      f"- Agents : {r.get('agents')} · sources choisies : {r.get('plan_sources')} · références : {r.get('references')}",
                      f"- Erreur : {r['error']}" if r.get("error") else f"- Réponse : {r['answer'][:500]!r}", ""]
    return "\n".join(lines) + "\n"


def load_results(path: Path) -> dict[str, dict]:
    return {r["id"]: r for r in json.loads(path.read_text(encoding="utf-8"))} if path.exists() else {}


def save_results(path: Path, results: dict[str, dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(list(results.values()), ensure_ascii=False, indent=2), encoding="utf-8")


def rescore(results: dict[str, dict]) -> int:
    """Recalcule `correct` depuis la réponse enregistrée et les vérités actuelles (sans LLM)."""
    changed = 0
    by_id = {s["id"]: s for s in truth.SCENARIOS}
    for r in results.values():
        item = by_id.get(r["id"])
        if not item or r.get("error"):
            continue
        new = ({"correct": is_no_answer(r["answer"])} if item.get("refusal") else best_score(r["answer"], item["truth"]()))
        changed += new["correct"] != r["correct"]
        r.update(new)
    return changed


async def main(args) -> None:
    from llm.config import load_config
    if args.provider:
        os.environ["LLM_PROVIDER"] = args.provider
    if args.model:
        os.environ["LLM_MODEL"] = args.model
    config = load_config()
    name = slug(config.provider, config.model, args.tag)
    path = RESULTS_DIR / f"{name}.json"
    print(f"Modèle évalué : {config.provider}/{config.model} -> {path.relative_to(ROOT)}")
    dataset = [s for s in truth.SCENARIOS if not args.ids or s["id"] in args.ids.split(",")]
    results = {} if args.fresh else load_results(path)
    if args.rescore:
        print(f"{rescore(results)} verdict(s) modifié(s).")
        save_results(path, results)
    if not (args.report_only or args.rescore):
        todo = [i for i in dataset if i["id"] not in results or results[i["id"]].get("error")]
        print(f"{len(todo)} scénario(s) à exécuter ({len(dataset) - len(todo)} déjà faits).")
        for item in todo:
            try:
                before = usage.snapshot()
                results[item["id"]] = await metrics.run_with_quota(partial(run_item, item, args.tag or "v2-small"))
                results[item["id"]].update(tokens=usage.delta(before), commit=git_version())
            except RateLimitError:
                print("Quota LLM atteint : arrêt. Relancez plus tard, la reprise est automatique.")
                break
            except Exception as e:  # un scénario en échec ne doit pas arrêter le benchmark
                results[item["id"]] = {"id": item["id"], "category": item["category"], "question": item["question"], "correct": False,
                                       "missing": [], "expected": [], "answer": "", "agents": [], "routing_ok": False, "source_ok": None,
                                       "citation_ok": None, "task_completed": False, "n_tools": 0, "n_tool_errors": 0, "duration_s": 0,
                                       "error": f"{type(e).__name__}: {e}"[:300]}
            r = results[item["id"]]
            print(f"  {item['id']:6} {'OK ' if r['correct'] else 'KO '} {r['duration_s']:>5}s  {r.get('error') or ''}")
            save_results(path, results)
            await asyncio.sleep(args.pause)   # laisse la fenêtre de tokens par minute du fournisseur se vider
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    report = REPORTS_DIR / f"{name}.md"
    report.write_text(build_report(results, f"{config.provider}/{config.model}", git_version(), args.tag or "v2-small"), encoding="utf-8")
    print(f"Rapport : {report.relative_to(ROOT)}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--provider")
    p.add_argument("--model")
    p.add_argument("--ids", help="ids séparés par des virgules")
    p.add_argument("--fresh", action="store_true")
    p.add_argument("--report-only", action="store_true")
    p.add_argument("--rescore", action="store_true")
    p.add_argument("--pause", type=float, default=20.0, help="secondes entre deux scénarios (quota de tokens par minute)")
    p.add_argument("--tag", default="", help="étiquette données/configuration (ex. v2-small-phase4) : fichier de résultats distinct")
    asyncio.run(main(p.parse_args()))
