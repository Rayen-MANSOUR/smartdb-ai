"""Contrôle de bout en bout de l'architecture MCP distribuée (sans LLM) : `python -m mcp_clients.smoke`.

Vérifie pour chaque serveur : santé HTTP, découverte des outils, un appel réel, et le refus d'une requête destructive.
Code de sortie 0 si tout passe, 1 sinon. Utilisable dans Docker (`docker compose exec backend python -m mcp_clients.smoke`) et en CI.
"""
import asyncio
import sys

from mcp_clients import McpToolError, get_registry
from observability import configure_logging

CHECKS = [  # (serveur, outil exposé, arguments, vérification du résultat)
    ("database", "db_execute_sql", {"query": "SELECT count(*) AS n FROM orders"}, lambda r: r["rows"][0][0] > 0),
    ("storage", "storage_query_file", {"source_id": "consumption_2025", "query": "SELECT count(*) AS n FROM data"},
     lambda r: r["rows"][0][0] > 0),
    ("analytics", "analytics_cross_query", {"sources": {"c": "consumption_2025", "p": "pg_products"},
                                           "query": "SELECT count(*) AS n FROM c JOIN p USING (product_id)"},
     lambda r: r["rows"][0][0] > 0),
    ("sharepoint", "sharepoint_search_documents", {"doc_type": "contract", "limit": 1},
     lambda r: r and r[0]["document"]["provenance"]["document_id"]),
    ("sharepoint", "sharepoint_list_libraries", {}, lambda r: len(r) >= 1),
    ("erp", "erp_list_purchase_orders", {"status": "all", "limit": 1}, lambda r: r["total"] > 0 and r["provenance"]["endpoint"]),
    ("erp", "erp_get_supplier_prices", {"supplier_id": "SUP-000", "limit": 1}, lambda r: r["items"]),
]
REFUSALS = [("database", "db_execute_sql", {"query": "DELETE FROM orders"}),
            ("storage", "storage_query_file", {"source_id": "consumption_2025", "query": "DROP TABLE data"}),
            ("analytics", "analytics_cross_query", {"sources": {"c": "consumption_2025"}, "query": "DELETE FROM c"}),
            ("sharepoint", "sharepoint_get_document_metadata", {"document_id": "../../etc/passwd"}),
            ("erp", "erp_list_invoices", {"supplier_id": "SUP-001; DROP TABLE invoices"})]


async def run() -> int:
    reg, failures = get_registry(), 0
    if reg.settings.transport != "http":
        print("MCP_TRANSPORT n'est pas « http » : rien à contrôler.")
        return 1
    try:
        health = await reg.health()
        for name in ("database", "storage", "analytics", "sharepoint", "erp"):
            ok = health.get(name, False)
            print(f"{'OK ' if ok else 'KO '} health   {name}")
            failures += not ok
        for server, tool, args, verify in CHECKS:
            try:
                ts = reg.toolset(server)
                names = {t["function"]["name"] for t in await ts.list_tools()}
                result = await ts.call(tool, args)
                ok = tool in names and bool(verify(result))
            except Exception as e:
                ok, result = False, f"{type(e).__name__}: {e}"
            print(f"{'OK ' if ok else 'KO '} appel     {server}.{tool}" + ("" if ok else f"  -> {result}"))
            failures += not ok
        for server, tool, args in REFUSALS:
            try:
                await reg.toolset(server).call(tool, args)
                ok = False
            except McpToolError:
                ok = True
            except Exception:
                ok = False
            print(f"{'OK ' if ok else 'KO '} refus     {server}.{tool} (entrée dangereuse)")
            failures += not ok
    finally:
        await reg.aclose()
    print("Architecture MCP distribuée : OK" if not failures else f"{failures} contrôle(s) en échec")
    return 1 if failures else 0


if __name__ == "__main__":
    configure_logging("WARNING")
    sys.exit(asyncio.run(run()))
