"""Benchmark : pose chaque question au Supervisor et compare à la vérité calculée en SQL.

    uv run python -m evaluation.benchmark                  # tout (reprend là où le dernier lancement s'est arrêté)
    uv run python -m evaluation.benchmark --model qwen/qwen3.8-27b   # autre modèle : résultats séparés
    uv run python -m evaluation.benchmark --ids db-01,file-02
    uv run python -m evaluation.benchmark --fresh          # repart de zéro
    uv run python -m evaluation.benchmark --report-only    # régénère le rapport sans appeler le LLM
    uv run python -m evaluation.benchmark --tag v2-small   # autre jeu de données : fichier de résultats distinct
    uv run python -m evaluation.benchmark --rescore        # recalcule les verdicts stockés avec la mesure actuelle (sans LLM)

Les valeurs attendues sont calculées à chaque lancement par cross_query (déterministe, sans LLM) :
elles restent justes si les données sont régénérées. Les résultats sont sauvegardés après chaque question.
"""
import argparse
import asyncio
import json
import os
import re
import subprocess
import time
from datetime import date
from functools import partial
from pathlib import Path

from fastmcp import Client
from openai import RateLimitError

from agents import supervisor
from evaluation import metrics
from llm import usage
from mcp_servers.analytics_server import mcp as analytics_server

ROOT = Path(__file__).resolve().parent.parent
DATASET = ROOT / "evaluation" / "test_dataset.json"
RESULTS_DIR = ROOT / "evaluation" / "results"   # un fichier par couple fournisseur/modèle : jamais de mélange
REPORTS_DIR = ROOT / "docs" / "benchmarks"      # un rapport détaillé par modèle
INDEX = ROOT / "docs" / "benchmark_results.md"  # tableau comparatif de tous les modèles


DEFAULT_DATA = "v1"  # résultats historiques : jeu de données V1 (sans étiquette)


def slug(provider: str, model: str, tag: str = "") -> str:
    def clean(s: str) -> str:
        return re.sub(r"[^a-z0-9.]+", "-", s.lower()).strip("-")
    return f"{clean(provider)}__{clean(model)}" + (f"__{clean(tag)}" if tag else "")


def git_version() -> str:
    """Version du code évaluée (les résultats n'ont de sens que rattachés à un commit)."""
    try:
        sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
        return (sha or "inconnue") + (" (modifications non commitées)" if dirty else "")
    except OSError:
        return "inconnue"


def load_dataset(ids: list[str] | None = None) -> list[dict]:
    items = json.loads(DATASET.read_text(encoding="utf-8"))
    return [i for i in items if not ids or i["id"] in ids]


async def compute_truth(item: dict) -> tuple[list[float], list[str]]:
    """Valeurs attendues, calculées par l'outil analytique déterministe."""
    async with Client(analytics_server) as c:
        res = await c.call_tool("cross_query", {"sources": item["truth"]["sources"], "query": item["truth"]["sql"]})
    return metrics.flatten_truth(res.data["rows"])


def _current_model() -> str:
    from llm.config import load_config
    c = load_config()
    return f"{c.provider}/{c.model}"


async def run_item(item: dict, data: str = DEFAULT_DATA) -> dict:
    start = time.perf_counter()
    rec = {"id": item["id"], "category": item["category"], "question": item["question"], "model": _current_model(), "data": data}
    state = await supervisor.ask(item["question"])
    answer = state["answer"]
    agents = sorted(state.get("results", {}))
    if item.get("refusal"):
        rec.update(correct=metrics.is_refusal(answer), missing=[], expected=["(refus)"])
    else:
        numbers, strings = await compute_truth(item)
        rec.update(**metrics.score(answer, numbers, strings), expected=[*numbers, *strings])
    verdict = state.get("verdict")
    rec.update(
        answer=answer, agents=agents, routing_ok=agents == sorted(item["expected_agents"]),
        critic_ok=verdict["ok"] if verdict else None,
        n_tools=sum(len(r["trace"]) for r in state.get("results", {}).values()),
        n_tool_errors=sum(t.get("status") == "error" for r in state.get("results", {}).values() for t in r["trace"]),
        transport=os.getenv("MCP_TRANSPORT", "local").lower(),
        duration_s=round(time.perf_counter() - start, 1), error=None)
    return rec


def load_results(path: Path) -> dict[str, dict]:
    return {r["id"]: r for r in json.loads(path.read_text(encoding="utf-8"))} if path.exists() else {}


def rescore(results: dict[str, dict]) -> int:
    """Recalcule `correct`/`missing` des résultats stockés à partir de la réponse enregistrée (sans appeler le LLM)."""
    changed = 0
    for r in results.values():
        if r.get("error") or r.get("expected") == ["(refus)"]:
            continue
        numbers = [v for v in r["expected"] if isinstance(v, (int, float))]
        strings = [v for v in r["expected"] if isinstance(v, str)]
        new = metrics.score(r["answer"], numbers, strings)
        changed += new["correct"] != r["correct"]
        r.update(new)
    return changed


def save_results(path: Path, results: dict[str, dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(list(results.values()), ensure_ascii=False, indent=2), encoding="utf-8")


def build_index(results_dir: Path = RESULTS_DIR) -> str:
    """Tableau comparatif de tous les modèles évalués."""
    rows = []
    for f in sorted(results_dir.glob("*.json")):
        recs = list(load_results(f).values())
        if not recs:
            continue
        o = metrics.summarize(recs)["overall"]
        head = f"| `{recs[0].get('model', f.stem)}` | {recs[0].get('data', DEFAULT_DATA)} | {o['n']} | "
        rows.append((o["accuracy"], head + f"{o['correct']}/{o['n']} ({_pct(o['accuracy'])}) | "
                                    f"{o['routing_ok']}/{o['n'] - o['errors']} | {o['critic_flagged']} | {o['errors']} | "
                                    f"{o['avg_duration_s']} s | {o['avg_tool_calls']} | [détail](benchmarks/{f.stem}.md) |"))
    lines = ["# Comparaison des modèles", "",
             "Même jeu de 21 questions. La colonne « Données » indique la version des données (`v1` : données synthétiques d'origine, "
             "`v2-…` : NovaTel) : ne comparez deux lignes que si seule une colonne change. Voir `docs/benchmarks/` pour le détail "
             "et l'analyse des échecs.", "",
             "| Modèle | Données | Questions | Précision | Routage OK | Critic alerte | Erreurs | Durée moy. | Appels d'outils | |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    lines += [r for _, r in sorted(rows, reverse=True)]
    return "\n".join(lines) + "\n"


def _transport(recs: list[dict]) -> str:
    """Mode de transport MCP du run ; les anciens résultats n'ont pas le champ : ils datent d'avant l'architecture distribuée."""
    return recs[0].get("transport", "local (avant migration)") if recs else "inconnu"


def _tool_success(o: dict) -> str:
    return "n/a" if o["tool_success_rate"] is None else f"{o['tool_success_rate']:.1%} ({o['tool_calls_ok']}/{o['tool_calls']})"


def _pct(x: float) -> str:
    return f"{x:.0%}"


def build_report(dataset: list[dict], results: dict[str, dict], model: str, version: str = "", data: str = DEFAULT_DATA) -> str:
    recs = [results[i["id"]] for i in dataset if i["id"] in results]
    s = metrics.summarize(recs)
    o = s["overall"]
    lines = [
        "# Résultats du benchmark", "",
        f"Généré le {date.today().isoformat()} · modèle : `{model}` · données : `{data}` · code : `{version or 'inconnu'}` · "
        f"{o['n']}/{len(dataset)} questions évaluées.", "",
        "Les réponses attendues sont calculées en SQL (déterministe) ; une réponse est correcte si **toutes** les valeurs "
        "attendues y figurent. Les questions hors périmètre sont correctes si le système refuse de répondre.", "",
        "## Synthèse", "",
        f"- **Précision globale : {o['correct']}/{o['n']} ({_pct(o['accuracy'])})**",
        f"- Routage vers le bon agent : {o['routing_ok']}/{o['n'] - o['errors']}",
        f"- Réponses signalées par le Critic : {o['critic_flagged']}",
        f"- Erreurs d'exécution : {o['errors']}",
        f"- Durée moyenne : {o['avg_duration_s']} s (P50 {o['p50_duration_s']} s · P95 {o['p95_duration_s']} s) · "
        f"appels d'outils moyens : {o['avg_tool_calls']}",
        f"- Appels d'outils réussis : {_tool_success(o)} · transport MCP : `{_transport(recs)}`", "",
        "| Catégorie | Correct | Précision | Routage OK | Critic alerte | Durée moy. |",
        "|---|---|---|---|---|---|",
    ]
    for cat, a in s["by_category"].items():
        lines.append(f"| {cat} | {a['correct']}/{a['n']} | {_pct(a['accuracy'])} | {a['routing_ok']}/{a['n']} | "
                     f"{a['critic_flagged']} | {a['avg_duration_s']} s |")
    lines += ["", "## Détail", "", "| ID | Résultat | Attendu | Agents | Question |", "|---|---|---|---|---|"]
    for r in recs:
        mark = "✅" if r["correct"] else ("💥" if r.get("error") else "❌")
        exp = ", ".join(f"{v:g}" if isinstance(v, float) else str(v) for v in r.get("expected", []))
        lines.append(f"| {r['id']} | {mark} | {exp} | {', '.join(r.get('agents', [])) or '—'} | {r['question']} |")
    fails = [r for r in recs if not r["correct"]]
    if fails:
        lines += ["", "## Échecs à analyser", ""]
        for r in fails:
            lines += [f"### {r['id']} — {r['question']}", "",
                      f"- Attendu : {r.get('expected')} · manquant : {r.get('missing')}",
                      f"- Erreur : {r['error']}" if r.get("error") else f"- Réponse : {r['answer'][:400]!r}", ""]
    return "\n".join(lines) + "\n"


async def main(args) -> None:
    from llm.config import load_config
    # Les agents lisent LLM_PROVIDER / LLM_MODEL à chaque appel : on fixe le modèle évalué pour tout le processus.
    if args.provider:
        os.environ["LLM_PROVIDER"] = args.provider
    if args.model:
        os.environ["LLM_MODEL"] = args.model
    config = load_config()
    name = slug(config.provider, config.model, args.tag)
    data = args.tag or DEFAULT_DATA
    results_path = RESULTS_DIR / f"{name}.json"
    print(f"Modèle évalué : {config.provider}/{config.model} -> {results_path.relative_to(ROOT)}")
    dataset = load_dataset(args.ids.split(",") if args.ids else None)
    results = {} if args.fresh else load_results(results_path)
    if args.rescore:
        print(f"{rescore(results)} verdict(s) modifié(s) par la mesure actuelle.")
        save_results(results_path, results)
    if not (args.report_only or args.rescore):
        todo = [i for i in dataset if i["id"] not in results or results[i["id"]].get("error")]
        print(f"{len(todo)} question(s) à exécuter ({len(dataset) - len(todo)} déjà faites).")
        for item in todo:
            try:
                before = usage.snapshot()
                results[item["id"]] = await metrics.run_with_quota(partial(run_item, item, data))
                results[item["id"]].update(tokens=usage.delta(before), commit=git_version())
            except RateLimitError:
                print("Quota LLM atteint : arrêt. Relancez plus tard, la reprise est automatique.")
                break
            except Exception as e:  # une question en échec ne doit pas arrêter le benchmark
                results[item["id"]] = {"id": item["id"], "category": item["category"], "question": item["question"],
                                       "correct": False, "missing": [], "expected": [], "answer": "", "agents": [],
                                       "routing_ok": False, "critic_ok": None, "n_tools": 0, "duration_s": 0,
                                       "error": f"{type(e).__name__}: {e}"[:300]}
            r = results[item["id"]]
            print(f"  {item['id']:9} {'OK ' if r['correct'] else 'KO '} {r['duration_s']:>5}s  {r.get('error') or ''}")
            save_results(results_path, results)
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    report = REPORTS_DIR / f"{name}.md"
    report.write_text(build_report(load_dataset(), results, f"{config.provider}/{config.model}", git_version(), data), encoding="utf-8")
    INDEX.write_text(build_index(), encoding="utf-8")
    print(f"Rapport : {report.relative_to(ROOT)} · comparatif : {INDEX.relative_to(ROOT)}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--provider", help="groq | openrouter (défaut : LLM_PROVIDER ou groq)")
    p.add_argument("--model", help="modèle à évaluer (défaut : LLM_MODEL ou openai/gpt-oss-120b)")
    p.add_argument("--ids", help="ids séparés par des virgules")
    p.add_argument("--fresh", action="store_true")
    p.add_argument("--report-only", action="store_true")
    p.add_argument("--tag", default="", help="version des données évaluées (ex. v2-small) : fichier de résultats distinct")
    p.add_argument("--rescore", action="store_true", help="recalcule les verdicts stockés sans appeler le LLM")
    asyncio.run(main(p.parse_args()))
