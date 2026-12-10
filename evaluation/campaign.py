"""Campagne d'évaluation finale reproductible (Phase 4.1) : orchestre les suites existantes sans les modifier.

    uv run python -m evaluation.campaign --estimate                    # estimation de tokens, sans appel LLM
    uv run python -m evaluation.campaign --tag v2-small-phase4-final   # lance (ou reprend) toutes les étapes dans l'ordre
    uv run python -m evaluation.campaign --tag … --stages injection    # une étape seulement

Règles :
- une campagne = un commit. Le manifeste `evaluation/results/campaign/<tag>.json` fige le commit ; une reprise avec un autre commit est
  refusée (ouvrir une nouvelle campagne avec un autre --tag) : les résultats de versions différentes du code ne sont jamais mélangés ;
- chaque étape écrit dans ses propres fichiers (`<tag>-local`, `<tag>-http`) : local et distribué ne sont jamais mélangés ;
- sauvegarde après chaque question/scénario/cas (dans les suites) ; une étape incomplète (quota) arrête la campagne avec le code 75 ;
  relancer la même commande après renouvellement du quota reprend où elle s'est arrêtée ;
- les résultats antérieurs ne sont jamais écrasés (--fresh n'est jamais passé) ;
- le modèle et le fournisseur sont ceux de la configuration (.env) : la campagne n'en change pas."""
import argparse
import json
import math
import os
import socket
import subprocess
import sys
from datetime import date
from pathlib import Path

from evaluation.benchmark import ROOT, slug

CAMPAIGN_DIR = ROOT / "evaluation" / "results" / "campaign"
RESULTS = ROOT / "evaluation" / "results"
EXIT_QUOTA = 75
MCP_PORTS = {"DATABASE": 8001, "STORAGE": 8002, "ANALYTICS": 8003, "SHAREPOINT": 8005, "ERP": 8006}
DAILY_QUOTA = 200_000     # tokens/jour, plan gratuit Groq (fenêtre glissante) ; 8000 tokens/minute

# étape -> (module, fichier de résultats (relatif à evaluation/results), suffixe de tag, nombre d'éléments attendus, distribué ?)
STAGES = {
    "multisource": ("evaluation.multisource", "multisource/{slug}.json", "-local", 12, False),
    "historic": ("evaluation.benchmark", "{slug}.json", "-local", 21, False),
    "injection": ("evaluation.injection", "injection/{slug}.json", "-local", 4, False),
    "multisource-http": ("evaluation.multisource", "multisource/{slug}.json", "-http", 12, True),
    "historic-http": ("evaluation.benchmark", "{slug}.json", "-http", 21, True),
}


# ---------------------------------------------------------------- estimation (sans LLM)
def _tokens(text: str) -> int:
    return int(len(text) / 3.2)    # même approximation que agents.react_agent.estimate_tokens


def base_tokens() -> dict[str, int]:
    """Contexte fixe d'un tour d'agent (prompt système + schémas d'outils), mesuré sur les vrais prompts et outils."""
    import asyncio

    os.environ["MCP_TRANSPORT"] = "local"
    from agents import analytics_agent, database_agent, discovery_agent, document_agent, erp_agent, file_agent
    from mcp_clients import get_registry
    prompts = {"database": (database_agent, "database"), "file": (file_agent, "storage"), "analytics": (analytics_agent, "analytics"),
               "document": (document_agent, "sharepoint"), "erp": (erp_agent, "erp")}

    async def measure() -> dict[str, int]:
        out = {}
        for name, (mod, server) in prompts.items():
            ts = get_registry().toolset(server)
            out[name] = _tokens(mod.SYSTEM_PROMPT) + _tokens(json.dumps(await ts.list_tools(), ensure_ascii=False))
        out["discovery"] = _tokens(discovery_agent.SYSTEM_PROMPT) + _tokens(discovery_agent.catalog_json())
        return out

    return asyncio.run(measure())


def estimate_item(base: dict[str, int], agents: list[str], n_tools: int, avg_result: int = 450, completion: int = 120) -> int:
    """discovery + pour chaque agent : (outils+1) tours, chacun rejouant le contexte fixe et les résultats déjà obtenus ; + fusion."""
    total = base["discovery"] + 150
    agents = [a for a in agents if a in base] or ([] if not agents else ["database"])
    per_agent = math.ceil(n_tools / len(agents)) if agents else 0
    for a in agents:
        total += sum(base[a] + avg_result * k + completion for k in range(per_agent + 1))
    if len(agents) > 1:
        total += 1500
    return total


def _load(path: Path) -> list[dict]:
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    return data["cases"] if isinstance(data, dict) else data


def estimate() -> dict:
    base = base_tokens()
    sources = {
        "multisource": _load(RESULTS / "multisource" / "groq__openai-gpt-oss-120b__v2-small-phase4-local.json"),
        "historic": _load(RESULTS / "groq__openai-gpt-oss-120b__v2-small.json"),
    }
    report = {"base_tokens_per_turn": base, "stages": {}}
    for name, records in sources.items():
        per = [estimate_item(base, r.get("agents", []), r.get("n_tools", 0)) for r in records if not r.get("error")]
        report["stages"][name] = {"items": len(per), "per_item_avg": round(sum(per) / len(per)) if per else 0, "total": sum(per)}
    inj = estimate_item(base, ["document"], 4)
    report["stages"]["injection"] = {"items": 4, "per_item_avg": inj, "total": 4 * inj}
    for name in ("multisource", "historic"):     # le transport ne change pas la consommation de tokens
        report["stages"][name + "-http"] = dict(report["stages"][name])
    report["total"] = sum(s["total"] for s in report["stages"].values())
    report["days_at_quota"] = math.ceil(report["total"] / DAILY_QUOTA)
    return report


def print_estimate(rep: dict) -> None:
    print("Contexte fixe par tour (tokens estimés) :", rep["base_tokens_per_turn"])
    for name, s in rep["stages"].items():
        print(f"  {name:18} {s['items']:>3} éléments · ~{s['per_item_avg']:>6} tokens/élément · ~{s['total']:>7} tokens")
    print(f"TOTAL estimé : ~{rep['total']} tokens ≈ {rep['total'] / DAILY_QUOTA:.1f} jour(s) de quota ({DAILY_QUOTA}/jour). "
          "Estimation à ±40 % : la consommation réelle est enregistrée (`tokens`) dans chaque résultat dès la première reprise.")


# ---------------------------------------------------------------- orchestration
def head() -> tuple[str, bool]:
    sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    code = ["agents", "connectors", "mcp_servers", "mcp_clients", "backend", "evaluation", "llm", "data/novatel",
            ":(exclude)evaluation/results"]
    dirty = bool(subprocess.run(["git", "status", "--porcelain", "--", *code], cwd=ROOT, capture_output=True, text=True).stdout.strip())
    return sha, dirty


def completed(stage: str, tag: str, config) -> tuple[int, int]:
    module, rel, suffix, expected, _ = STAGES[stage]
    path = RESULTS / rel.format(slug=slug(config.provider, config.model, tag + suffix))
    if not path.exists():
        return 0, expected
    if stage == "injection":
        return sum(1 for c in _load(path) if not c.get("error")), expected
    return sum(1 for r in _load(path) if not r.get("error")), expected


def ports_up() -> list[str]:
    down = []
    for name, port in MCP_PORTS.items():
        try:
            socket.create_connection(("127.0.0.1", port), timeout=2).close()
        except OSError:
            down.append(f"{name}:{port}")
    return down


def run_stage(stage: str, tag: str) -> int:
    module, _, suffix, _, distributed = STAGES[stage]
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    if distributed:
        env.update(MCP_TRANSPORT="http", MCP_AUTH_TOKEN=os.getenv("MCP_AUTH_TOKEN", "dev-mcp-token"))
        env.update({f"MCP_{n}_URL": f"http://127.0.0.1:{p}/mcp" for n, p in MCP_PORTS.items()})
    else:
        env["MCP_TRANSPORT"] = "local"
    cmd = [sys.executable, "-m", module, "--tag", tag + suffix]
    print(f"\n=== {stage} : {' '.join(cmd[2:])}", flush=True)
    return subprocess.run(cmd, cwd=ROOT, env=env).returncode


def main(args) -> int:
    if args.estimate:
        rep = estimate()
        print_estimate(rep)
        return 0
    if not args.tag:
        print("--tag est obligatoire (ex. v2-small-phase4-final)")
        return 2
    from llm.config import load_config
    config = load_config()
    sha, dirty = head()
    if dirty and not args.allow_dirty:
        print(f"Modifications non commitées dans le code ({sha}+) : commitez avant la campagne "
              "(ou --allow-dirty : résultats non reproductibles).")
        return 2
    manifest_path = CAMPAIGN_DIR / f"{args.tag}.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    if manifest and manifest["commit"] != sha:
        print(f"La campagne « {args.tag} » a été commencée au commit {manifest['commit']} ; le code est maintenant à {sha}. "
              "Ne mélangez pas les versions : utilisez un nouveau --tag.")
        return 2
    manifest = manifest or {"tag": args.tag, "commit": sha, "model": f"{config.provider}/{config.model}",
                            "started": date.today().isoformat(), "stages": {}}
    stages = args.stages.split(",") if args.stages else list(STAGES)
    for stage in stages:
        if stage not in STAGES:
            print(f"étape inconnue : {stage} (choix : {', '.join(STAGES)})")
            return 2
        if STAGES[stage][4] and (down := ports_up()):
            print(f"Étape {stage} : serveurs MCP injoignables ({', '.join(down)}). Lancez d'abord :\n"
                  "  docker compose -f docker-compose.yml -f docker-compose.eval.yml up -d\n"
                  "puis, après la campagne : docker compose up -d")
            return 2
        done, expected = completed(stage, args.tag, config)
        if done < expected:
            run_stage(stage, args.tag)
            done, expected = completed(stage, args.tag, config)
        manifest["stages"][stage] = {"done": done, "expected": expected, "complete": done == expected, "updated": date.today().isoformat()}
        CAMPAIGN_DIR.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        if done < expected:
            print(f"\nÉtape {stage} incomplète ({done}/{expected}) — quota ou erreurs. Relancez la même commande plus tard.")
            return EXIT_QUOTA
    print("\nCampagne complète :", json.dumps(manifest["stages"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--tag", default="")
    p.add_argument("--stages", default="", help=f"étapes séparées par des virgules ({', '.join(STAGES)}) ; défaut : toutes")
    p.add_argument("--estimate", action="store_true")
    p.add_argument("--allow-dirty", action="store_true")
    sys.exit(main(p.parse_args()))
