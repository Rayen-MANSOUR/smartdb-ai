# Référence des outils MCP

Les noms ci-dessous sont ceux **vus par le modèle** (préfixe de serveur) ; entre parenthèses, le nom d'origine sur le serveur. Les schémas JSON complets sont découverts dynamiquement (`tools/list`).

## mcp-database (`db_`)

| Outil | Paramètres | Retour |
|---|---|---|
| `db_list_tables` (`list_tables`) | — | liste des tables du schéma `public` |
| `db_describe_table` (`describe_table`) | `table: str` | colonnes : nom, type, nullable ; erreur si table inconnue |
| `db_sample_rows` (`sample_rows`) | `table: str`, `n: int = 5` (borné à 20) | `{columns, rows, truncated}` |
| `db_execute_sql` (`execute_sql`) | `query: str` | `{columns, rows, truncated}` ; SELECT seul, 200 lignes max, délai 5 s |

## mcp-storage (`storage_`)

| Outil | Paramètres | Retour |
|---|---|---|
| `storage_list_sources` (`list_sources`) | `storage: str \| None` (`minio` ou `postgres`) | sources du catalogue : id, type, description, colonnes, clés de jointure |
| `storage_describe_source` (`describe_source`) | `source_id: str` | emplacement, nombre de lignes, types, aperçu de 3 lignes |
| `storage_query_file` (`query_file`) | `source_id: str`, `query: str` | résultat d'un SELECT DuckDB sur la table `data` ; 200 lignes max |

## mcp-analytics (`analytics_`)

| Outil | Paramètres | Retour |
|---|---|---|
| `analytics_cross_query` (`cross_query`) | `sources: dict[alias, source_id]` (5 max), `query: str` | résultat d'un SELECT DuckDB croisant fichiers et tables PostgreSQL |
| `analytics_column_stats` (`column_stats`) | `source_id: str`, `column: str` | statistiques descriptives d'une colonne numérique |
| `analytics_correlation` (`correlation`) | `source_id: str`, `column_a: str`, `column_b: str` | corrélation de Pearson |

## Erreurs renvoyées par les serveurs

| Message | Signification |
|---|---|
| `Requête refusée : …` | SQL non autorisé (écriture, plusieurs instructions, DDL, `INTO`…) |
| `Input should be a valid …` | paramètre invalide (validation du schéma) |
| `Table inconnue : …` / `Source inconnue : …` | identifiant absent |
| `SOURCE_INDISPONIBLE: PostgreSQL est injoignable` (ou `MinIO`) | la source de données est en panne |

## Routes HTTP de chaque serveur

| Route | Authentification | Réponse |
|---|---|---|
| `POST /mcp` | Bearer (`MCP_AUTH_TOKEN`) | protocole MCP Streamable HTTP |
| `GET /health` | non | `{"status":"ok","server":"…"}` |
| `GET /ready` | non | `{"status":"ready"}` ou `503 {"status":"unavailable","error":"OperationalError"}` |

## Variables d'environnement

| Variable | Défaut | Rôle |
|---|---|---|
| `MCP_TRANSPORT` | `local` | `local` ou `http` (client) |
| `MCP_DATABASE_URL`, `MCP_STORAGE_URL`, `MCP_ANALYTICS_URL` | `http://127.0.0.1:800{1,2,3}/mcp` | URL des serveurs (client) |
| `MCP_<NOM>_URL` / `MCP_<NOM>_PREFIX` | — | nouveau serveur / préfixe de ses outils |
| `MCP_AUTH_TOKEN` | — | jeton Bearer (serveur : exigé s'il est défini ; client : envoyé) |
| `MCP_CONNECT_TIMEOUT` / `MCP_REQUEST_TIMEOUT` | 10 / 60 s | délais client |
| `MCP_MAX_RETRIES` | 2 | retries sur erreurs réseau |
| `MCP_HOST` / `MCP_PORT` | `127.0.0.1` / 8001-8003 | écoute du serveur (Docker : `0.0.0.0`) |
| `LOG_LEVEL` | `INFO` | niveau des logs JSON |
