# Architecture MCP distribuée

## Principe

Les outils des agents (SQL, fichiers, analyses) sont fournis par trois serveurs MCP indépendants, joints en **Streamable HTTP**. Les agents ne connaissent que `mcp_clients` : ni import de serveur, ni identifiant de base de données dans le backend.

```mermaid
sequenceDiagram
    participant U as Utilisateur
    participant A as API /ask
    participant G as Agent ReAct
    participant R as mcp_clients (registre)
    participant S as mcp-database
    participant P as PostgreSQL
    U->>A: question
    A->>A: request_id = abc123
    A->>G: supervisor.ask
    G->>R: toolset("database").list_tools()
    R->>S: initialize + tools/list (Bearer)
    S-->>R: db_list_tables, db_execute_sql…
    G->>R: call("db_execute_sql", {query})
    R->>S: tools/call (meta.request_id=abc123)
    S->>S: validate_select (SQLGlot)
    S->>P: SELECT… (rôle agent_ro, lecture seule)
    P-->>S: lignes
    S-->>R: résultat (≤ 200 lignes)
    R-->>G: données
    G-->>U: réponse + Critic
```

## Serveurs

| Service | Port interne | Outils | Source |
|---|---|---|---|
| `mcp-database` | 8001 | `list_tables`, `describe_table`, `sample_rows`, `execute_sql` | PostgreSQL (`agent_ro`) |
| `mcp-storage` | 8002 | `list_sources`, `describe_source`, `query_file` | MinIO (datalake) |
| `mcp-analytics` | 8003 | `cross_query`, `column_stats`, `correlation` | MinIO + PostgreSQL |

Chaque serveur (`mcp_servers/common.py`) expose :
- `POST /mcp` : endpoint MCP Streamable HTTP, **sans état** (`stateless_http`) : une session perdue ou un redémarrage n'empêche pas la suivante ;
- `GET /health` : le processus répond (utilisé par les healthchecks Docker, sans authentification, ne révèle rien) ;
- `GET /ready` : les dépendances répondent (PostgreSQL, MinIO) ; `503` sinon, sans détail interne ;
- authentification Bearer (`MCP_AUTH_TOKEN`) vérifiée par FastMCP sur `/mcp` ;
- un log JSON par appel d'outil.

Les outils lisent les sources avec des connexions à délai court (PostgreSQL : `connect_timeout` 5 s, `statement_timeout` 5 s ; MinIO : connexion 5 s, lecture 30 s). Quand la source elle-même est injoignable, le serveur répond `SOURCE_INDISPONIBLE: PostgreSQL est injoignable` (sans hôte ni identifiant).

## Couche cliente (`mcp_clients/`)

| Fichier | Rôle |
|---|---|
| `config.py` | Lit `MCP_TRANSPORT`, `MCP_<NOM>_URL`, `MCP_<NOM>_PREFIX`, `MCP_AUTH_TOKEN`, délais, retries |
| `client.py` | `McpConnection` : une session par serveur, ouverte à la demande, partagée par les appels concurrents, rouverte après une panne |
| `registry.py` | `McpRegistry` (connexions) et `RemoteToolSet` (outils de plusieurs serveurs, préfixés) |
| `local.py` | Mode local : seul module qui importe `mcp_servers.*` (tests, développement) |
| `exceptions.py` | Erreurs typées |
| `smoke.py` | Contrôle de bout en bout sans LLM : `python -m mcp_clients.smoke` |

### Erreurs et retries

| Erreur | Cause | Retry | Ce que voit l'agent |
|---|---|---|---|
| `McpUnavailable` | connexion refusée, coupée, DNS | oui, `MCP_MAX_RETRIES` fois, avec reconnexion et attente 0,2 s × 2ⁿ | `ERREUR_SERVICE` + consigne de ne rien inventer |
| `McpTimeout` | délai dépassé | à la connexion seulement ; **jamais** pour un appel d'outil | idem |
| `McpAuthError` | jeton refusé | non | idem |
| `McpSourceDown` | PostgreSQL ou MinIO injoignable | non | idem |
| `McpToolError` | paramètres invalides, SQL refusé, table inconnue | non | `ERREUR: …` (le modèle corrige sa requête) |
| `McpProtocolError` | réponse MCP invalide | non (la session est recréée) | `ERREUR_SERVICE` |

Tous les outils actuels sont en lecture seule : les retries sont sans risque. `call_tool(..., idempotent=False)` désactive tout retry pour un futur outil qui écrirait.

Si un serveur est injoignable dès la découverte des outils, l'agent répond `Je ne peux pas répondre : le serveur MCP « database » est indisponible.` **sans appeler le LLM** : aucun chiffre n'est inventé.

### Sessions et concurrence

- Une connexion par serveur, liée à la boucle asyncio courante (si la boucle change, par exemple un `asyncio.run` par question, les sessions sont recréées).
- Les appels concurrents partagent la session ; les outils synchrones des serveurs s'exécutent dans un pool de threads.
- La liste des outils est mise en cache 60 s par jeu d'outils.

### Collisions de noms

Les outils vus par le modèle sont préfixés par serveur : `db_execute_sql`, `storage_query_file`, `analytics_cross_query`. Le préfixe se règle avec `MCP_<NOM>_PREFIX`. Deux serveurs qui produiraient le même nom lèvent `McpConfigError` à la découverte (« collision de noms d'outils »).

## Sécurité

| Mesure | Où |
|---|---|
| PostgreSQL en lecture seule (rôle `agent_ro`, transaction `read_only`) | `mcp-database`, `mcp-analytics` |
| SELECT uniquement, une instruction, pas de `INTO`/`COPY`/DDL (SQLGlot) | chaque serveur, **avant** toute exécution : l'agent ne peut pas la contourner |
| DuckDB sans accès externe (`enable_external_access=false`) | `mcp-storage`, `mcp-analytics` |
| 200 lignes maximum par résultat, 20 Mo maximum par fichier | serveurs |
| Délais sur les connexions, les requêtes SQL et les appels MCP | serveurs et clients |
| Jeton interservices Bearer | `MCP_AUTH_TOKEN` partagé serveurs/clients |
| Ports MCP non publiés | `docker-compose.yml` |
| Conteneurs non-root | `Dockerfile` (utilisateur `app`) |
| Le backend n'a plus d'identifiants PostgreSQL/MinIO | `docker-compose.yml` |
| Logs sans contenu de requête ni secret | `observability/logs.py` |

Limites : le jeton est partagé (pas d'identité par service) et transmis en clair sur le réseau Docker interne (pas de TLS) ; adapté à une démonstration, à remplacer par mTLS ou un jeton par service en production.

## Observabilité

Une ligne JSON par évènement, côté client (`mcp.client`) et côté serveur (`mcp.server`), reliées par `request_id` :

```json
{"ts":"…","level":"INFO","logger":"mcp.client","event":"mcp_call","request_id":"e11eaef8115c","agent":"database","server":"database","tool":"execute_sql","op":"call_tool","status":"ok","attempt":1,"duration_ms":28.4}
{"ts":"…","level":"INFO","logger":"mcp.server","event":"tool_call","request_id":"e11eaef8115c","server":"database","tool":"execute_sql","args_chars":45,"status":"ok","duration_ms":5.2}
```

On journalise la taille des arguments, jamais leur contenu. `request_id` est posé à l'entrée de `/ask` et transmis dans les métadonnées de l'appel MCP. Les champs (`request_id`, `agent`, `server`, `tool`, `duration_ms`, `status`) sont ceux qu'un exporteur Langfuse pourra consommer ; il n'est pas implémenté dans cette phase.

## Ajouter un serveur MCP

1. Créer `mcp_servers/<nom>_server.py` avec `mcp = create_server("<nom>", ready_check=…)`, ses outils `@mcp.tool` et `serve(mcp, <port>)` dans `__main__`.
2. Ajouter un service au `docker-compose.yml` (copier `mcp-storage`, changer la commande et `MCP_PORT`).
3. Déclarer l'URL côté clients : `MCP_<NOM>_URL=http://mcp-<nom>:<port>/mcp` (et éventuellement `MCP_<NOM>_PREFIX`). Aucun code du registre à modifier.
4. Donner l'outil à un agent : `get_registry().toolset("<nom>")`.
5. Mode local (facultatif) : ajouter le module dans `mcp_clients/local.py:MODULES`.
6. Tests : modèle `tests/mcp/test_storage_analytics_distributed.py` ; ajouter le serveur à `mcp_clients/smoke.py`.
