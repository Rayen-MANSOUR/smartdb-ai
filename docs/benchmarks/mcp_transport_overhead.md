# Surcoût du transport MCP (sans LLM)

Généré le 2026-12-07 · 50 appels par outil, mesurés après un appel d'échauffement. « local » = serveurs importés dans le processus (avant la migration) ; « http » = serveurs MCP distants en Streamable HTTP (session réutilisée). Les deux modes lisent la même base PostgreSQL et le même MinIO ; seule la communication change.

| Appel | local moy. | local P95 | http moy. | http P50 | http P95 | surcoût moyen | 1er appel local | 1er appel http |
|---|---|---|---|---|---|---|---|---|
| SELECT count(*) sur orders | 25.6 ms | 39.2 ms | 26.1 ms | 23.2 ms | 43.2 ms | **+0.5 ms** | 210 ms | 919 ms |
| SUM sur consumption_2025 (fichier MinIO) | 78.6 ms | 94.8 ms | 78.8 ms | 73.7 ms | 90.6 ms | **+0.2 ms** | 587 ms | 1309 ms |
| JOIN fichier + table PG | 102.8 ms | 122.6 ms | 107.8 ms | 104.0 ms | 139.1 ms | **+5.1 ms** | 145 ms | 1330 ms |
