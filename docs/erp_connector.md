# Connecteur ERP (API simulée)

Le connecteur appelle l'**API ERP simulée** déjà existante (`erp_api/`, FastAPI, lecture seule, clé `X-API-Key`). Il n'y a pas de
second ERP. `ApiErpConnector` implémente `ErpConnector` ; un autre ERP s'ajouterait par une nouvelle implémentation.

## Endpoints et outils MCP

| Endpoint | Filtres | Outil MCP |
|---|---|---|
| `/erp/v1/purchase-orders` | `status` (open/closed/cancelled/all), `supplier_id`, `product_id`, `po_number`, **`order_date_from/to`, `expected_from/to`, `late_days_min`** | `erp_list_purchase_orders`, `erp_get_purchase_order` |
| `/erp/v1/shipments` | `po_number`, `status` | `erp_list_deliveries`, `erp_get_delivery_status` |
| `/erp/v1/goods-receipts` | `po_number`, `warehouse_id` | `erp_list_receipts` |
| `/erp/v1/invoices` | `supplier_id`, `po_number`, `payment_status` | `erp_list_invoices`, `erp_get_invoice` |
| `/erp/v1/price-lists/{supplier_id}` | — | `erp_get_supplier_prices` |

Les filtres en gras sont **ajoutés en phase 4**. Ils sont optionnels et validés (dates `AAAA-MM-JJ`, `late_days_min` entier 0–3650) : sans
eux, le comportement est identique à avant (test de non-régression). Ils permettent de filtrer côté ERP au lieu de tout télécharger.

## Robustesse

| Sujet | Comportement |
|---|---|
| Délais | `ERP_TIMEOUT` (10 s) par appel |
| Retries | `ERP_MAX_RETRIES` (2), avec attente croissante, **uniquement** pour les erreurs réseau et les 5xx ; jamais pour un 4xx |
| Paramètres | validés **avant** l'appel (noms, formats, énumérations) : `InvalidInput` |
| Réponse | validée **après** (`total` entier, `items` liste, colonnes minimales) : `InvalidResponse` |
| Pagination | `limit` ≤ 500 (outils : ≤ 100), `total`, `next_offset` ; `fetch_all` plafonné à 5000 lignes |
| Erreurs | 401 → `AccessDenied` ; 404 → `NotFound` ; réseau/5xx → `SourceUnavailable` (sans nom d'hôte) |
| Sécurité | URL de base issue de la configuration uniquement ; clé jamais journalisée |

## ERP dans l'analyse

`analytics_cross_query` accepte `erp_purchase_orders`, `erp_shipments`, `erp_goods_receipts` et `erp_invoices` comme n'importe quelle source :
on peut les joindre à PostgreSQL et aux fichiers (`po_number`, `supplier_id`, `product_id`…) et laisser DuckDB calculer (aucune arithmétique par le
LLM). Garde-fous : au-delà de 50 000 lignes la source est **refusée** (jamais tronquée silencieusement) ; `erp_price_lists` n'a pas d'export
global (l'API est par fournisseur) : utiliser `erp_get_supplier_prices`.

## Configuration

| Variable | Défaut | Rôle |
|---|---|---|
| `ERP_API_URL` | `http://127.0.0.1:8100` (Docker : `http://erp:8100`) | URL de l'API ERP |
| `ERP_API_KEY` | `dev-erp-key` | clé (à surcharger hors poste local) |
| `ERP_TIMEOUT`, `ERP_MAX_RETRIES` | 10, 2 | délais et retries |
