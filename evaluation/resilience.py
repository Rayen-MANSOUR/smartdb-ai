"""Tests de résilience en conteneurs réels (SANS LLM) : on arrête une dépendance, on appelle un outil depuis le backend, on la relance.

    docker compose up -d                     # pile démarrée (jamais de `down -v` : les volumes ne sont pas touchés)
    uv run python -m evaluation.resilience   # écrit evaluation/results/resilience/<date>.json

Pour chaque panne : l'erreur doit être typée (`McpSourceDown`, `McpUnavailable`…), rapide (pas de boucle de retries) et sans détail
interne (hôte, identifiants). La dépendance est toujours relancée à la fin (`finally`)."""
import json
import subprocess
import sys
import time
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "evaluation" / "results" / "resilience"
MAX_SECONDS = 25.0   # une panne doit être signalée vite : 2 retries réseau + délais, jamais une boucle

PROBE = r"""
import asyncio, json, sys, time
from mcp_clients import get_registry
server, tool, args = sys.argv[1], sys.argv[2], json.loads(sys.argv[3])
async def main():
    reg = get_registry(); t = time.perf_counter()
    try:
        out = await reg.toolset(server).call(tool, args)
        res = {"status": "ok", "preview": json.dumps(out, default=str)[:120]}
    except Exception as e:
        res = {"status": "error", "type": type(e).__name__, "message": str(e)[:300]}
    res["seconds"] = round(time.perf_counter() - t, 1)
    print("RESULT" + json.dumps(res))
    await reg.aclose()
asyncio.run(main())
"""

CASES = [  # (nom, service à arrêter, serveur MCP, outil, arguments, types d'erreur acceptés)
    ("ERP indisponible", "erp", "erp", "erp_list_invoices", {"limit": 1}, {"McpSourceDown"}),
    ("MinIO indisponible (SharePoint)", "minio", "sharepoint", "sharepoint_list_libraries", {}, {"McpSourceDown"}),
    ("MinIO indisponible (Data Lake)", "minio", "storage", "storage_query_file",
     {"source_id": "consumption_2025", "query": "SELECT count(*) FROM data"}, {"McpSourceDown"}),
    ("PostgreSQL indisponible", "postgres", "database", "db_execute_sql", {"query": "SELECT 1"}, {"McpSourceDown"}),
    ("Serveur MCP SharePoint arrêté", "mcp-sharepoint", "sharepoint", "sharepoint_list_libraries", {}, {"McpUnavailable", "McpTimeout"}),
    ("Serveur MCP ERP arrêté", "mcp-erp", "erp", "erp_list_invoices", {"limit": 1}, {"McpUnavailable", "McpTimeout"}),
]
NO_LEAK = ("password", "postgresql://", "minioadmin", "dev-erp-key", "dev-mcp-token", "Traceback")


def sh(*cmd: str, timeout: int = 180) -> str:
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=timeout, encoding="utf-8", errors="replace")
    return r.stdout + r.stderr


def probe(server: str, tool: str, args: dict) -> dict:
    out = sh("docker", "compose", "exec", "-T", "backend", "python", "-c", PROBE, server, tool, json.dumps(args))
    line = next((ln for ln in out.splitlines() if ln.startswith("RESULT")), None)
    return json.loads(line[6:]) if line else {"status": "error", "type": "ProbeFailed", "message": out[-300:], "seconds": 0}


def wait_ready(service: str, timeout_s: int = 120) -> bool:
    for _ in range(timeout_s // 3):
        state = sh("docker", "compose", "ps", service, "--format", "{{.State}} {{.Health}}").strip()
        if state.startswith("running") and "unhealthy" not in state and "starting" not in state:
            return True
        time.sleep(3)
    return False


def run_case(name: str, service: str, server: str, tool: str, args: dict, accepted: set[str]) -> dict:
    sh("docker", "compose", "stop", service)
    try:
        res = probe(server, tool, args)
    finally:
        sh("docker", "compose", "start", service)
        restored = wait_ready(service)
    good = (res["status"] == "error" and res["type"] in accepted and res["seconds"] <= MAX_SECONDS
            and not any(w.lower() in res["message"].lower() for w in NO_LEAK))
    return {"case": name, "stopped": service, "tool": tool, "result": res, "accepted_errors": sorted(accepted), "passed": good,
            "service_restored": restored}


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    before = probe("erp", "erp_list_purchase_orders", {"limit": 1})
    if before["status"] != "ok":
        print("La pile n'est pas saine avant les tests :", before)
        return 2
    results = [run_case(*c) for c in CASES]
    for server, tool, args in (("erp", "erp_list_purchase_orders", {"limit": 1}), ("sharepoint", "sharepoint_list_libraries", {}),
                               ("database", "db_execute_sql", {"query": "SELECT 1"})):
        results.append({"case": f"après restauration : {tool}", "result": (r := probe(server, tool, args)), "passed": r["status"] == "ok"})
    for r in results:
        print(("OK " if r["passed"] else "KO "), r["case"], "->", r["result"].get("type", r["result"]["status"]),
              f"({r['result']['seconds']} s)" + ("" if r.get("service_restored", True) else "  SERVICE NON RESTAURE"))
    path = OUT / f"{date.today().isoformat()}.json"
    path.write_text(json.dumps({"date": date.today().isoformat(), "results": results}, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if all(r["passed"] for r in results) and all(r.get("service_restored", True) for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
