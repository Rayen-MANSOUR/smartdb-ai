# Dépannage

| Symptôme | Cause probable | Action |
|---|---|---|
| Réponse « le serveur MCP « database » est indisponible » | conteneur arrêté ou en redémarrage | `docker compose ps` puis `docker compose start mcp-database` ; la reprise est automatique au prochain appel |
| « jeton interservices refusé » | `MCP_AUTH_TOKEN` différent entre serveur et client | même valeur dans `.env` pour tous les services, puis `docker compose up -d` |
| « PostgreSQL est injoignable » / « MinIO est injoignable » | la source est arrêtée | `docker compose start postgres minio` ; `curl` sur `/ready` du serveur concerné (depuis le réseau Docker) |
| « Limite d'itérations atteinte » | le modèle boucle | consulter les logs `mcp_call` du `request_id` ; reformuler la question |
| Erreur 429 de l'API | quota du fournisseur LLM | attendre ou changer `LLM_PROVIDER` / `LLM_MODEL` |
| `docker compose up` : port déjà utilisé | un autre projet occupe 5432, 9000, 8000, 8501… | `POSTGRES_PORT=15432 MINIO_PORT=19000 BACKEND_PORT=18000 FRONTEND_PORT=18501 docker compose up -d` |
| Le Data Explorer affiche une erreur ERP | l'ERP n'est pas lancé | `uv run uvicorn erp_api.app:app --port 8100` (hors Docker) |

## Vérifier l'architecture

```powershell
docker compose exec backend python -m mcp_clients.smoke       # santé, outils, appels réels, refus SQL
docker compose logs mcp-database --tail 20                    # un JSON par appel d'outil
```

Suivre une question : chercher son `request_id` dans les logs du backend (`mcp.client`) et des serveurs (`mcp.server`).

```powershell
docker compose logs backend mcp-database mcp-storage mcp-analytics | Select-String '"request_id": "abc123'
```

## Sans Docker (développement)

```powershell
$env:MCP_AUTH_TOKEN="dev"; $env:MCP_TRANSPORT="http"
uv run python -m mcp_servers.database_server    # 8001   (un terminal par serveur)
uv run python -m mcp_servers.storage_server     # 8002
uv run python -m mcp_servers.analytics_server   # 8003
uv run python -m mcp_clients.smoke
```

Avec `MCP_TRANSPORT=local` (défaut), aucun serveur à lancer : les outils tournent dans le processus.

## Windows / Git Bash

Les chemins `/tmp/...` passés à `docker compose cp` sont convertis par Git Bash ; préfixer la commande avec `MSYS_NO_PATHCONV=1`.

## Phase 4 : documents et ERP

| Symptôme | Cause probable | Que faire |
|---|---|---|
| `SOURCE_INDISPONIBLE: SharePoint (MinIO) est injoignable` | MinIO arrêté ou `MINIO_ENDPOINT` faux dans le conteneur `mcp-sharepoint` | `docker compose ps minio` ; `docker compose logs mcp-sharepoint` |
| `SOURCE_INDISPONIBLE: l'ERP est injoignable` | API ERP arrêtée, ou `ERP_API_URL` faux (hors Docker : `http://127.0.0.1:8100`) | démarrer `uvicorn erp_api.app:app --port 8100` avec `ERP_DATA_DIR` |
| `ERP : clé d'API refusée` | `ERP_API_KEY` du serveur MCP différente de celle de l'API ERP | aligner les deux variables |
| `document inconnu : DOC-…` | identifiant absent du manifest (ou documents non envoyés dans MinIO) | `uv run python -m data.novatel --scale small --upload` (régénère les fichiers de façon déterministe, seed 42, puis les envoie dans MinIO ; ne touche pas PostgreSQL sans `--load`) ; vérifier `sharepoint/manifest.json` |
| `source … sans mcp_server : régénérer data/catalog.json` | catalogue d'avant la phase 4 | `uv run python -m data.novatel --out data/generated/novatel_small --catalog-only` |
| `erp_price_lists n'a pas d'export global` | l'API ne liste les prix que par fournisseur | utiliser `erp_get_supplier_prices` |
| `… lignes, au-delà de la limite de 50000` (Analytics ERP) | jeu ERP trop gros pour un croisement complet | filtrer d'abord via l'agent ERP |
| Réponse suivie de « Vérification des sources : documents cités mais jamais consultés » | le modèle a cité un document sans l'avoir lu | c'est le Critic ; relancer ou consulter le document dans le SharePoint Explorer |
| « Limites : Un document contient des instructions suspectes » | le contenu d'un document ressemble à une consigne | normal pour les documents piégés ; l'instruction a été ignorée |
| Le benchmark s'arrête avec « Quota LLM atteint » | limite de 200 000 tokens/jour du plan gratuit Groq | relancer plus tard : la reprise est automatique |
| Discovery échoue (« token limit ») | catalogue trop gros pour 8000 tokens/minute | vérifier `test_discovery_prompt_stays_small_enough_for_the_token_budget` |
