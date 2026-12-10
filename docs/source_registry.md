# Source Registry

`connectors/registry.py` offre une **vue unique** sur `data/catalog.json`. Il n'y a pas de second catalogue : le registre se construit
à partir du fichier produit par `data/novatel/catalog.py` (introspection de PostgreSQL + manifests générés).

## Champs ajoutés à chaque source (phase 4)

| Champ | Exemple | Rôle |
|---|---|---|
| `mcp_server` | `database`, `storage`, `sharepoint`, `erp` | quel serveur MCP lit la source, donc quel agent |
| `capabilities` | `["document_search", "document_read", "entity_lookup"]` | ce qu'on peut y faire (informatif) |
| `queryable` | `true` | exposée aux agents ; **désormais vrai pour les 37 sources** (documents et ERP inclus) |
| `sensitivity` | `confidential` / `internal` | utilisée par les permissions du connecteur |
| `join_keys`, `relations` | `supplier_id` → `pg_suppliers.supplier_id` | croisements entre sources hétérogènes |
| `entities`, `document_count`, `document_formats` | (collections de documents) | ce que contient une collection |

Les champs existants (`source_id`, `type`, `storage`, `location`, `domain`, `description`, `columns`, `owner`, `refresh`, `as_of`…) sont
inchangés : l'API `/sources` reste compatible.

## Contenu actuel (échelle small)

| Serveur MCP | Sources | Agent |
|---|---|---|
| `database` | 15 tables PostgreSQL (`pg_*`) | Database |
| `storage` | 11 fichiers du datalake | File |
| `sharepoint` | 6 collections de documents (`docs_contracts`, `docs_audits`, `docs_policies`, `docs_datasheets`, `docs_substitution_procedures`, `docs_procedures`) | Document |
| `erp` | 5 jeux de données (`erp_purchase_orders`, `erp_shipments`, `erp_goods_receipts`, `erp_invoices`, `erp_price_lists`) | ERP |

## API

```python
from connectors.registry import get_source_registry
reg = get_source_registry()
reg.get("docs_contracts").agent            # 'document'
reg.find(storage="sharepoint", domain="achats")
reg.shared_keys("docs_contracts", "pg_suppliers")   # ['supplier_id']
reg.agents_for(["pg_suppliers", "docs_audits"])     # ['database', 'document']
reg.discovery_view()                        # vue compacte envoyée au LLM de découverte
```

## Budget de tokens

Le fournisseur LLM gratuit limite à 8000 tokens/minute. La vue de découverte est envoyée en JSON compact et ne contient que
`source_id, storage, description, columns, join_keys`. Un test (`test_discovery_prompt_stays_small_enough_for_the_token_budget`)
impose moins de 3500 tokens estimés pour les 37 sources.

## Procédure : ajouter une source

1. **Source d'un type déjà géré** (une table, un fichier, une collection de documents, un jeu de données ERP) : ajouter l'entrée au
   générateur (`data/novatel/catalog.py`) puis régénérer le catalogue **sans toucher aux données** :
   `uv run python -m data.novatel --out data/generated/novatel_small --catalog-only`. Le test `test_registry.py` vérifie la cohérence.
2. **Nouveau type de système** : écrire un connecteur (`connectors/<système>/` : interface + implémentation + tests), un serveur MCP
   (`mcp_servers/<nom>_server.py`, port interne), l'ajouter à `mcp_clients/config.py` (`DEFAULT_URLS`), à `mcp_clients/local.py`
   (`MODULES`), à `docker-compose.yml` (service + healthcheck + `MCP_<NOM>_URL` du backend), à `AGENT_OF_SERVER` du registre, puis un agent
   et le routage du Supervisor. Aucun autre code existant n'est modifié.
3. Ajouter les tests (connecteur, serveur, routage) et, si la source est sensible, `sensitivity: confidential`.
