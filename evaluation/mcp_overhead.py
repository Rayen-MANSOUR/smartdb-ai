"""Surcoût du transport MCP, mesuré SANS LLM : mêmes appels d'outils en mémoire (local) puis via Streamable HTTP.

    uv run python -m evaluation.mcp_overhead            # serveurs HTTP déjà démarrés (MCP_*_URL, MCP_AUTH_TOKEN)
Écrit docs/benchmarks/mcp_transport_overhead.md. Le LLM (plusieurs secondes par appel) n'intervient pas : on isole le réseau.
"""
import asyncio
import statistics
import time
from datetime import date
from pathlib import Path

from evaluation.metrics import percentile
from mcp_clients import McpRegistry, load_settings

OUT = Path(__file__).resolve().parent.parent / "docs" / "benchmarks" / "mcp_transport_overhead.md"
CALLS = [
    ("database", "db_execute_sql", {"query": "SELECT count(*) AS n FROM orders"}, "SELECT count(*) sur orders"),
    ("storage", "storage_query_file", {"source_id": "consumption_2025", "query": "SELECT SUM(quantity) AS q FROM data"},
     "SUM sur consumption_2025 (fichier MinIO)"),
    ("analytics", "analytics_cross_query", {"sources": {"c": "consumption_2025", "p": "pg_products"},
                                           "query": "SELECT count(*) AS n FROM c JOIN p USING (product_id)"}, "JOIN fichier + table PG"),
]


async def measure(transport: str, n: int) -> dict[str, dict]:
    env = {"MCP_TRANSPORT": transport}
    import os
    reg = McpRegistry(load_settings({**os.environ, **env}))
    out = {}
    try:
        for server, tool, args, label in CALLS:
            ts = reg.toolset(server)
            t0 = time.perf_counter()
            await ts.list_tools()
            await ts.call(tool, args)
            first = (time.perf_counter() - t0) * 1000  # découverte + première requête (ouverture de session comprise)
            lat = []
            for _ in range(n):
                t = time.perf_counter()
                await ts.call(tool, args)
                lat.append((time.perf_counter() - t) * 1000)
            if hasattr(ts, "aclose"):
                await ts.aclose()
            out[label] = {"first_ms": first, "mean_ms": statistics.mean(lat), "p50_ms": percentile(lat, 50), "p95_ms": percentile(lat, 95)}
    finally:
        await reg.aclose()
    return out


async def main(n: int = 50) -> None:
    local, http = await measure("local", n), await measure("http", n)
    lines = ["# Surcoût du transport MCP (sans LLM)", "",
             f"Généré le {date.today().isoformat()} · {n} appels par outil, mesurés après un appel d'échauffement. "
             "« local » = serveurs importés dans le processus (avant la migration) ; « http » = serveurs MCP distants en Streamable HTTP "
             "(session réutilisée). Les deux modes lisent la même base PostgreSQL et le même MinIO ; seule la communication change.", "",
             "| Appel | local moy. | local P95 | http moy. | http P50 | http P95 | surcoût moyen | 1er appel local | 1er appel http |",
             "|---|---|---|---|---|---|---|---|---|"]
    for label in local:
        a, b = local[label], http[label]
        lines.append(f"| {label} | {a['mean_ms']:.1f} ms | {a['p95_ms']:.1f} ms | {b['mean_ms']:.1f} ms | {b['p50_ms']:.1f} ms | "
                     f"{b['p95_ms']:.1f} ms | **+{b['mean_ms'] - a['mean_ms']:.1f} ms** | "
                     f"{a['first_ms']:.0f} ms | {b['first_ms']:.0f} ms |")
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    asyncio.run(main())
