# Modèle de données cible — NovaTel Networks

**Statut : validé le 2026-12-07 ; implémentation en cours (étapes 1.2 à 1.6 faites : référentiels, contrats, commandes, stock, maintenance, fichiers, documents).** Légende : **✅ Existant** · **🔧 Modifié** (colonnes ajoutées ou règle de génération changée, noms existants conservés) · **➕ Nouveau**.

Principe directeur : **évolution additive**. Aucune table, colonne ou fichier existant n'est renommé ni supprimé ; les 21 questions V1, les agents et les serveurs MCP continuent de fonctionner.

## 1. Identifiants communs

Un identifiant a un format fixe, une source de vérité unique et apparaît partout où l'entité est mentionnée (tables, fichiers, documents, API).

| Identifiant | Format | Entité | Statut | Présent dans |
|---|---|---|---|---|
| `product_id` | `REF-0000` | Référence catalogue | ✅ | PG, MinIO, SharePoint (fiches techniques, procédures), ERP |
| `supplier_id` | `SUP-000` | Fournisseur | ✅ | PG, SharePoint (contrats, audits), ERP |
| `warehouse_id` | `WH-00` | Entrepôt | ✅ | PG, ERP |
| `order_id` | entier | Commande (clé technique PG) | ✅ | PG |
| `po_number` | `PO-2025-000123` | Numéro de commande métier | ➕ | PG (`orders`), ERP, SharePoint (si cité) |
| `contract_id` | `CTR-2025-007` | Contrat fournisseur | ➕ | PG, SharePoint (nom du PDF), ERP |
| `family_code` | `FAM-5G-RRU` | Famille d'équipements | ➕ | PG, SharePoint (fiches), MinIO (budget) |
| `site_id` | `SITE-0042` | Site réseau | ➕ | PG, MinIO (alarmes), SharePoint |
| `asset_id` | `AST-000123` | Équipement installé | ➕ | PG, MinIO (alarmes) |
| `wo_id` | `WO-2025-004567` | Intervention de maintenance | ➕ | PG, SharePoint (rapports) |
| `sub_id` | `SUB-012` | Règle de substitution / procédure | ➕ | PG, SharePoint (DOCX) |
| `doc_id` | `DOC-CTR-2025-007`, `DOC-DS-REF-0072` | Document SharePoint | ➕ | Manifeste SharePoint, catalogue |
| `month` | `YYYY-MM` | Période mensuelle | ✅ | MinIO |

Règle d'or : tout identifiant cité dans une source **doit exister** dans la source de vérité (voir §6, invariants).

## 2. Schéma relationnel PostgreSQL

```mermaid
erDiagram
    suppliers ||--o{ products : fournit
    suppliers ||--o{ contracts : signe
    contracts ||--o{ contract_items : contient
    products  ||--o{ contract_items : tarifé
    product_families ||--o{ products : regroupe
    products  ||--o{ inventory : "stocké"
    warehouses ||--o{ inventory : contient
    products  ||--o{ orders : commandé
    contracts ||--o{ orders : "encadre"
    suppliers ||--o{ orders : livre
    products  ||--o{ product_substitutions : "est remplacé / remplace"
    sites     ||--o{ assets : héberge
    products  ||--o{ assets : "instance de"
    assets    ||--o{ work_orders : "objet de"
    work_orders ||--o{ work_order_parts : consomme
    products  ||--o{ work_order_parts : "pièce"
    warehouses ||--o{ work_order_parts : "prélevé dans"
    work_orders ||--o{ incidents : "traite"
    warehouses ||--o{ incidents : lieu
```

### 2.1 Tables existantes (🔧 compléments additifs)

| Table | Colonnes existantes (inchangées) | Colonnes ajoutées (nullable ou avec défaut) |
|---|---|---|
| `suppliers` ✅🔧 | supplier_id, name, country, reliability_score | `tier` (strategic/preferred/standard), `payment_terms_days`, `risk_rating` (low/medium/high), `active` BOOL |
| `warehouses` ✅🔧 | warehouse_id, city, capacity | `region`, `kind` (central/regional) |
| `products` ✅🔧 | product_id, name, category, unit_cost, supplier_id, lead_time_days | `family_code` → product_families, `mpn` (réf. fabricant), `lifecycle_status` (active/eol_announced/eol), `criticality` (A/B/C), `uom` |
| `inventory` ✅🔧 | product_id, warehouse_id, quantity, safety_stock, updated_at | `reserved_quantity`, `reorder_point` |
| `orders` ✅🔧 | order_id, product_id, supplier_id, order_date, quantity, unit_price, status, expected_delivery, actual_delivery | `po_number` UNIQUE, `contract_id`, `warehouse_id`, `currency` |
| `incidents` ✅🔧 | incident_id, product_id, warehouse_id, incident_date, severity, description | `incident_type` (stock_damage/quality_defect/delivery_issue/field_failure/…), `status` (open/closed), `closed_date`, `wo_id` (nullable), `asset_id` (nullable) |

Changements de **valeurs** (générateur V2 uniquement) :
- `orders.status` : `delivered`, `delayed`, `pending`, `shipped`, `cancelled` (aujourd'hui seulement les deux premiers). La valeur `delayed` reste utilisée ; `actual_delivery` est NULL tant que la commande n'est pas livrée.
- `orders` : aucune date de livraison réelle postérieure à `as_of_date`.
- `suppliers.reliability_score` **dérivé** du taux de livraison à l'heure réel (+ bruit borné), au lieu d'un tirage libre.
- `products.lead_time_days` cohérent avec le fournisseur (base fournisseur ± dispersion).
- `incidents.description` générée par modèles de phrases selon `incident_type` (plus de texte constant).
- `inventory.updated_at` : date de snapshot = `as_of_date`.

### 2.2 Tables nouvelles (➕)

| Table | Clé | Colonnes principales | Contraintes |
|---|---|---|---|
| `product_families` | `family_code` | label, category (5G/4G/Fibre/Routeur/Antenne), description | — |
| `contracts` | `contract_id` | supplier_id→suppliers, start_date, end_date, sla_delivery_days, late_penalty_pct_per_week, penalty_cap_pct, min_order_value, incoterm, status (active/expired/terminated), doc_id | CHECK end_date > start_date |
| `contract_items` | (`contract_id`, `product_id`) | negotiated_price, min_qty, valid_from, valid_to | prix > 0 |
| `product_substitutions` | `sub_id` | product_id, substitute_product_id, compatibility (full/partial), conditions (texte court), validated BOOL, valid_from, doc_id | product_id ≠ substitute ; même famille ou familles compatibles |
| `sites` | `site_id` | city, region, kind (pylône/shelter/NRO), commissioning_date | — |
| `assets` | `asset_id` | product_id, site_id, serial_number, install_date, firmware_version, status (in_service/spare/retired) | — |
| `work_orders` | `wo_id` | asset_id, site_id, kind (preventive/corrective), opened_date, closed_date, failure_code, status, technician_team | closed ≥ opened |
| `work_order_parts` | (`wo_id`, `product_id`) | quantity, warehouse_id | quantity > 0 |
| `failure_codes` | `failure_code` | label, family_code | — |

Droits : un `GRANT SELECT` à `agent_ro` sur chaque nouvelle table fait partie du script d'initialisation ; le rôle reste en lecture seule.

Index proposés : `orders(order_date)`, `orders(contract_id)`, `incidents(incident_date)`, `work_orders(asset_id)`, `assets(site_id)`.

## 3. Fichiers MinIO (`datalake`)

| Fichier | Format | Contenu | Statut |
|---|---|---|---|
| `supply_chain/consumption_2024.csv`, `_2025.csv`, `_2026.csv` | CSV | product_id, month, quantity | ✅ (même schéma ; valeurs liées au bilan de stock) |
| `supply_chain/demand_forecast_2027.xlsx` | Excel | product_id, month, forecast_quantity | ✅ |
| `supply_chain/safety_stock.xlsx` | Excel | product_id, safety_stock | ✅ (reste cohérent avec `inventory`) |
| `supply_chain/consumption_history.parquet` | Parquet | product_id, month, quantity, source (supply/maintenance) — 2022–2026 | ➕ |
| `supply_chain/demand_forecast_v2.parquet` | Parquet | product_id, month, forecast_quantity, model_version, lower, upper | ➕ |
| `procurement/price_history.parquet` | Parquet | product_id, supplier_id, month, price | ➕ |
| `procurement/supplier_scorecards_q*.xlsx` | Excel | supplier_id, trimestre, otif, qualité, note | ➕ |
| `maintenance/network_alarms.parquet` | Parquet | alarm_id, asset_id, site_id, ts, severity, code — gros volume | ➕ |

Convention de chemin : `<domaine>/<nom>.<ext>`. Le catalogue référence chaque fichier.

## 4. SharePoint simulé

Dossier local `data/generated/sharepoint/` (non versionné), structure imitant un SharePoint, plus un manifeste `manifest.json` (un enregistrement par document).

```
sharepoint/
  Achats/Contrats/CTR-2025-007_SUP-003.pdf          -> contrat fournisseur
  Achats/Audits/AUD-2025-SUP-003.docx               -> rapport d'audit
  Achats/Politique_achats_v3.pdf                    -> politique d'achat
  Achats/Budget/Budget_achats_2026.xlsx             -> budget par famille
  Maintenance/FichesTechniques/DS-REF-0072.pdf      -> fiche technique
  Maintenance/Procedures/SUB-012_substitution.docx  -> procédure de substitution
  Maintenance/Procedures/PROC-FAM-5G-RRU_remplacement.docx
  SupplyChain/Reglements/Procedure_reapprovisionnement.docx
```

Chaque document contient les identifiants communs **dans le texte et dans le nom de fichier** (par exemple, le contrat cite `SUP-003` et la liste de `product_id`).

Manifeste (un objet par document) :

```json
{"doc_id": "DOC-CTR-2025-007", "path": "Achats/Contrats/CTR-2025-007_SUP-003.pdf",
 "type": "contract", "format": "pdf", "domain": "achats",
 "entities": {"supplier_id": ["SUP-003"], "contract_id": ["CTR-2025-007"], "product_id": ["REF-0072","REF-0110"]},
 "facts": {"sla_delivery_days": 21, "late_penalty_pct_per_week": 1.5, "penalty_cap_pct": 10},
 "valid_from": "2025-01-01", "valid_to": "2027-12-31"}
```

Le bloc `facts` contient les **valeurs exactes écrites dans le document** : c'est la vérité terrain du benchmark RAG. Il n'est jamais montré aux agents (seulement au générateur de questions et aux tests). Les valeurs du document et de `contracts` sont générées à partir de la même variable : la cohérence est garantie par construction.

Volume documentaire par échelle : voir §5.

## 5. API ERP simulée (➕ implémentée, étape 1.7)

Service FastAPI `erp_api/app.py` (`uv run uvicorn erp_api.app:app --port 8100`), lecture seule (POST/DELETE → 405), clé statique dans l'en-tête `X-API-Key` (`ERP_API_KEY`, défaut de développement `dev-erp-key`), pagination `limit` (1–500, défaut 100) / `offset`. Les données viennent des CSV `erp/` produits par le générateur ; le service ne dépend pas de PostgreSQL. `/health` est le seul point sans clé.

| Endpoint | Contenu | Filtres |
|---|---|---|
| `GET /erp/v1/purchase-orders` | po_number, supplier_id, product_id, quantity, unit_price, order_date, `expected_delivery` (échéance initiale), `eta` (estimation courante), status, `late_days`, warehouse_id, contract_id | `status` = open (défaut) / closed / cancelled / all, supplier_id, product_id, po_number |
| `GET /erp/v1/shipments` | shipment_id, po_number, carrier, tracking_number, shipped_date, eta, delivered_date, status | po_number, status (in_transit / delivered) |
| `GET /erp/v1/goods-receipts` | receipt_id, po_number, warehouse_id, receipt_date, quantity_received | po_number, warehouse_id |
| `GET /erp/v1/invoices` | invoice_id, po_number, supplier_id, invoice_date, quantity_billed, unit_price_billed, amount, due_date, payment_status (paid / open / overdue), paid_date | supplier_id, po_number, payment_status |
| `GET /erp/v1/price-lists/{supplier_id}` | prix catalogue en vigueur (contrat actif) ; 404 si aucun contrat actif | — |

**Vocabulaire volontairement différent de PostgreSQL** : l'ERP ne connaît pas le statut `delayed` (statut `delivered` + `late_days` > 5) ; l'`eta` des commandes ouvertes dont l'échéance initiale est dépassée est **révisée** dans le futur, alors que PostgreSQL conserve `expected_delivery`.

**Recoupement PG/ERP** : toutes les commandes existent dans les deux sources, liées par `po_number`. Les seuls écarts autorisés sont les règles ci-dessus et les anomalies journalisées dans `ground_truth/anomalies.json` : `eta_mismatch` (5 % des commandes ouvertes non en retard), `receipt_short` (2 % des réceptions partielles), `invoice_qty_mismatch` (facture ≠ quantité reçue, le fournisseur facturant souvent le commandé), `invoice_price_mismatch` (1,5 % des factures), `price_list_mismatch` (3 % des lignes de liste de prix ≠ prix du contrat). Les factures non encore émises (réception récente) n'existent pas.

## 6. Règles de cohérence (invariants vérifiés par des tests)

1. **Référentielle** : tout `product_id`, `supplier_id`, `warehouse_id`, `site_id`, `asset_id`, `contract_id`, `po_number`, `wo_id`, `sub_id` cité dans une source existe dans sa source de vérité (PG pour les référentiels).
2. **Temporelle** : aucune date d'événement > `as_of_date` (sauf prévisions, ETA, fins de contrat et interventions `planned`) ; `closed ≥ opened` ; une commande est livrée après sa date de commande ; un équipement n'est pas intervenu avant son installation.
3. **Stock** : pour chaque (produit, entrepôt) : stock actuel = stock d'ouverture + réceptions − consommation, à l'unité près, sur les 12 derniers mois (transferts entre entrepôts non modélisés à ce stade). Le stock de sécurité est défini **par entrepôt** ; `safety_stock.xlsx` (par produit) en est la somme.
4. **Commandes** : `status = delayed` ⇔ `actual_delivery − expected_delivery > 5 jours` ; `pending/shipped/cancelled` ⇒ `actual_delivery IS NULL`.
5. **Contrats** : tout `orders.contract_id` correspond à un contrat du même fournisseur valide à la date de commande ; `unit_price` = prix du `contract_items` ± 5 %, sauf écarts injectés.
6. **Fiabilité** : `reliability_score` fournisseur corrélé (≥ 0,7) au taux de livraison à l'heure mesuré.
7. **Documents ↔ tables** : chaque fait du manifeste (SLA, pénalité, dates) est identique à la colonne correspondante de PG.
8. **Substitutions** : `product_id ≠ substitute_product_id`, le remplaçant est actif (pas EOL), de la même famille, et une substitution `validated` possède une procédure (`doc_id`).
9. **Unicité** : pas de doublon de clé primaire ; `po_number` unique.
10. **Bruit contrôlé** : un petit nombre d'anomalies délibérées (prix hors contrat, ETA ERP ≠ PG, facture ≠ réception, fournisseur écrit autrement dans un document) sont injectées dans un journal `ground_truth/anomalies.json`. Elles rendent les scénarios S2, S8, S12 intéressants ; leur nombre exact est connu, donc vérifiable.

## 7. Échelles de génération

Une graine globale (défaut `42`) génère une `SeedSequence` ; chaque module (référentiels, commandes, stock, maintenance, documents, ERP) reçoit sa **sous-graine** dérivée de son nom. Ajouter un module ne décale donc jamais les données des autres. Date de référence fixe `as_of_date` (défaut `2026-12-01`).

| Échelle | Usage | Fournisseurs | Produits | Sites | Équipements | Commandes | Interventions | Documents SharePoint | Alarmes |
|---|---|---|---|---|---|---|---|---|---|
| `tiny` | Tests unitaires, CI | 6 | 40 | 20 | 200 | 1 000 | 300 | 63 | 5 k |
| `small` | Développement, démo locale (≈ équivalent de l'actuel `--scale 0.05`) | 12 | 150 | 80 | 1 500 | 8 000 | 2 500 | 186 | 50 k |
| `medium` | Benchmark V2 | 30 | 600 | 300 | 8 000 | 40 000 | 12 000 | 611 | 500 k |
| `large` | Test de performance | 50 | 2 000 | 1 000 | 40 000 | 100 000 | 50 000 | 1 799 | 5 M |

Les nombres de documents sont **mesurés** (ils dépendent des données : un contrat par contrat, une procédure par substitution validée, une fiche par produit critique ou en fin de vie, un audit par fournisseur) ; les autres nombres sont des cibles ; les dimensions exactes seront figées lors de l'implémentation (tâche 1.2) et notées dans le manifeste.

## 8. Catalogue enrichi (➕ implémenté, étape 1.8)

`python -m data.novatel --scale small --catalog` régénère `data/catalog.json` : **37 sources** (15 tables PostgreSQL, 11 fichiers, 6 collections de documents, 5 endpoints ERP), dont **26 interrogeables** par les outils actuels. Les champs V1 sont conservés ; les 11 sources V1 gardent leur `source_id`, leur type et leur emplacement, et aucune colonne n'a été retirée.

Champs ajoutés :
- `relations` : jointures explicites `{"column": "product_id", "references": "pg_products.product_id"}`. Pour PostgreSQL elles viennent des **clés étrangères réelles** de la base (introspection) ; pour fichiers, documents et API, de la table des identifiants communs (§1).
- `join_keys` : désormais seulement les colonnes engagées dans une relation (V1 : toute colonne finissant par `_id`, donc `order_id` ou `incident_id` à tort).
- `queryable` : `true` pour tables et fichiers ; `false` pour documents (`access: document_search`) et API (`access: api_read_only`), tant qu'aucun outil ne sait les lire (phases 3 et 5). Le Discovery Agent ne voit que les sources interrogeables.
- `domain` (supply_chain / achats / maintenance), `owner`, `sensitivity` (internal / confidential, pour le RBAC), `refresh`, `as_of`, `column_types` et `primary_key` (tables), `entities` et `key_facts` (documents), `multi_file` (scorecards trimestrielles lues comme une seule source).
- Nouveaux types : `parquet`, `document_collection`, `api`.

Le Storage MCP lit désormais le Parquet (via DuckDB, sans `pyarrow`) et les sources multi-fichiers. Limite connue : 20 Mo par source, donc `network_alarms` ne passe plus à l'échelle `large` (5 M de lignes).

## 9. Ce qui n'est PAS modélisé (volontairement)

Multi-devise réelle (EUR uniquement), TVA, lignes de commande multiples (une commande = un produit, comme aujourd'hui), géolocalisation GPS, données personnelles. Le modèle reste volontairement simple pour rester lisible et testable.
