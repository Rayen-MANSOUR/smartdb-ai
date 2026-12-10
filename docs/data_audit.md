# Audit des données — état actuel (V1) de SmartDB-AI

Audit réalisé le 2026-12-07 sur la branche `develop/v2-production` (commit `02e5da1`). Rien n'a été modifié dans le code : ce document décrit l'existant.

Légende utilisée dans tous les documents de la phase 1 : **✅ Existant** · **🔧 À modifier** · **➕ Proposé (nouveau)**.

## 1. Inventaire PostgreSQL ✅

Base `telecom` (PostgreSQL 16, Docker). Schéma défini dans `data/database_init.sql`. Volumes constatés dans la base en cours (échelle `--scale 0.05`) :

| Table | Lignes | Clé primaire | Clés étrangères | Colonnes (type) |
|---|---|---|---|---|
| `suppliers` | 5 | `supplier_id` | — | supplier_id TEXT, name TEXT, country TEXT, reliability_score NUMERIC(3,2) |
| `warehouses` | 10 | `warehouse_id` | — | warehouse_id TEXT, city TEXT, capacity INT |
| `products` | 100 | `product_id` | `supplier_id → suppliers` | product_id, name, category (TEXT), unit_cost NUMERIC(10,2), supplier_id, lead_time_days INT |
| `inventory` | 1 000 | (`product_id`, `warehouse_id`) | → products, → warehouses | quantity INT, safety_stock INT, updated_at DATE |
| `orders` | 5 000 | `order_id` BIGINT | → products, → suppliers | order_date, quantity, unit_price NUMERIC(10,2), status TEXT, expected_delivery, actual_delivery (DATE) |
| `incidents` | 500 | `incident_id` BIGINT | → products, → warehouses | incident_date DATE, severity TEXT, description TEXT |

Index : `orders(product_id)`, `inventory(product_id)`. Rôle lecture seule `agent_ro` (`data/create_readonly_role.sql`, timeout 5 s, `default_transaction_read_only`).

À l'échelle 1.0 le générateur produit 2 000 produits, 50 fournisseurs, 100 000 commandes, 10 000 incidents, 20 000 lignes de stock.

## 2. Inventaire des fichiers (MinIO, bucket `datalake`) ✅

| Fichier | Format | Schéma | Lien avec PostgreSQL |
|---|---|---|---|
| `supply_chain/consumption_2024.csv`, `_2025.csv`, `_2026.csv` | CSV | product_id, month (`YYYY-MM`, texte), quantity | `product_id → products` |
| `supply_chain/demand_forecast_2027.xlsx` (feuille `forecast`) | Excel | product_id, month, forecast_quantity | `product_id → products` |
| `supply_chain/safety_stock.xlsx` | Excel | product_id, safety_stock | `product_id → products` ; **doublon** de `inventory.safety_stock` |

Le générateur écrit aussi `data/generated/{suppliers,warehouses,products,inventory,orders,incidents}.csv` (copie des tables PostgreSQL), **non téléversés** dans MinIO — ce sont des artefacts locaux.

Aucun document (PDF/Word), aucune API, aucun fichier Parquet n'existe aujourd'hui.

## 3. Catalogue ✅

`data/catalog.py` produit `data/catalog.json` : 11 sources (5 fichiers MinIO + 6 tables PostgreSQL). Chaque entrée : `source_id`, `name`, `type` (`csv` | `excel` | `postgres_table`), `storage`, `location`, `domain`, `description`, `columns`, `join_keys`, `access`. Il est lu par le Storage MCP, l'Analytics MCP et le Discovery Agent.

## 4. Composants qui dépendent des données

| Composant | Dépendance | Impact d'un changement de données |
|---|---|---|
| `mcp_servers/storage_server.py` | `catalog.json` ; `_load` ne gère que `csv` et `excel` | **Parquet et documents non supportés** |
| `mcp_servers/analytics_server.py` | `source_id` du catalogue (fichier ou table PG) | Réutilisable tel quel pour de nouvelles sources tabulaires |
| `mcp_servers/database_server.py` | schéma `public`, rôle `agent_ro` | Toute nouvelle table doit recevoir `GRANT SELECT` (le `GRANT ... ON ALL TABLES` n'est pas rejoué automatiquement) |
| `agents/discovery_agent.py` | catalogue complet injecté dans le prompt | Au-delà de ~40 sources, le prompt devient trop gros : il faudra regrouper ou chercher dans le catalogue |
| `evaluation/test_dataset.json` | 21 questions ; vérité terrain **recalculée à l'exécution** par requête | Robuste à un changement de valeurs, **pas** à un renommage de table/colonne/fichier ni à la disparition d'identifiants cités (`SUP-003`, `REF-0072`, catégorie `Routeur`) |

## 5. Données métier disponibles

Le jeu actuel permet de répondre à : volumes de commandes, retards, statut, prix moyens, fiabilité fournisseurs, capacités d'entrepôts, produits sous seuil de sécurité, consommation annuelle, prévisions 2027, croisement fichier ↔ PostgreSQL sur `product_id`.

Il ne permet **pas** de répondre à des questions sur : contrats, clauses, prix négociés, substitutions, caractéristiques techniques, équipements installés, interventions de maintenance, causes d'incident, commandes en cours côté ERP, factures.

## 6. Incohérences et limitations constatées

Chaque point est vérifié dans le code ou dans la base.

### Cohérence interne des données

1. **Commandes livrées dans le futur** : 225 commandes ont `actual_delivery` postérieure au 2026-12-07 et un statut `delivered`/`delayed`. Cause : dates générées jusqu'au 2026-11-30 + délai de livraison, sans notion de « date du jour ».
2. **Statuts pauvres** : `status` ne prend que `delivered` et `delayed`, calculé par `delay > 5`. Aucune commande `pending`, `shipped`, `cancelled`, `partially_delivered`. Impossible de modéliser « commandes en cours ».
3. **Scores de fiabilité arbitraires** : `reliability_score` est tiré au hasard (0,60–0,99) et n'a **aucun lien** avec les retards réels dans `orders`. Un croisement « score déclaré vs retard observé » donnerait des résultats absurdes.
4. **Consommation indépendante des flux** : la consommation (`consumption_*.csv`) n'a pas de lien avec les commandes ni le stock. Les quantités commandées, consommées et en stock ne se réconcilient pas (pas de bilan stock = stock initial + réceptions − consommation).
5. **Délais indépendants** : `lead_time_days` est tiré au hasard, sans lien avec le fournisseur (un même fournisseur peut avoir 7 et 90 jours).
6. **Stock de sécurité identique pour tous les entrepôts** d'un produit (`safety_stock` = fonction du produit seul) et dupliqué dans `safety_stock.xlsx` — cohérent par construction, mais rien ne l'impose.
7. **Incidents vides de sens** : les 500 incidents ont la **même description** (`Incident synthétique`, 1 valeur distincte), pas de type, de cause, de statut, de date de résolution, ni de lien avec une commande, un équipement ou une intervention.
8. **Noms et catégories factices** : produits `Equip-0001`…, fournisseurs `Supplier 0`…, la `category` n'a aucun lien avec le nom. Impossible de rédiger des fiches techniques ou contrats crédibles à partir de ces libellés.
9. **Date de mise à jour constante** : `inventory.updated_at` vaut `2026-12-01` partout (chaîne codée en dur).
10. **Mois en texte** : `month` vaut `YYYY-MM` en chaîne ; pas de type date, jointure temporelle par comparaison de texte.

### Schéma et générateur

11. **Pas de contraintes métier** : aucun `CHECK` (quantités ≥ 0, statuts valides, gravité valide), peu de `NOT NULL`, pas d'index sur `incidents` ni sur les dates des commandes.
12. **Chargement non idempotent** : `--load` fait un `COPY` sans vidage préalable ; relancer échoue (clés primaires) ou duplique. Le schéma n'est pas versionné.
13. **Reproductibilité fragile** : une seule graine globale (`default_rng(42)`) consommée séquentiellement. Ajouter ou réordonner un tirage décale **toutes** les données suivantes. La graine n'est pas un paramètre. Les valeurs dépendent aussi de `--scale`.
14. **Pas de date de référence** : la « date du jour » est implicite (constantes dispersées), donc dérive si le code est relancé plus tard.
15. **Pas d'identifiant commun aux documents** : seuls `product_id`, `supplier_id`, `warehouse_id` existent ; il n'y a rien pour relier un contrat, un équipement installé ou une intervention.
16. **Échelle** : à 0,05 on n'a que 5 fournisseurs et 100 produits : trop peu pour des scénarios de croisement variés.
17. **Credentials en dur dans les scripts/SQL** (mot de passe `agent_ro_pw`, `minioadmin`) : acceptable en dev local, à externaliser avant toute démonstration publique. Pas de `.env.example` dans le dépôt.

### Catalogue et accès

18. **`join_keys` trompeuses** : calculées par « colonne finissant par `_id` ». `order_id` et `incident_id` sont listées alors qu'elles ne servent à aucune jointure ; aucune relation explicite (source A.colonne → source B.colonne).
19. **Catalogue statique** : `domain` vaut toujours `supply_chain`, pas de propriétaire, de fraîcheur, de niveau de confidentialité, d'échelle ni de version.
20. **Formats** : `_load` ne lit pas Parquet ; pas de gestion de sources non tabulaires (PDF, DOCX) ni d'API.
21. **`location`** `telecom.public.<table>` et `datalake/<clé>` : convention informelle, non utilisée pour résoudre l'accès.

## 7. Ce qu'il faut conserver, modifier, compléter

| Élément | Décision | Raison |
|---|---|---|
| Tables `suppliers`, `warehouses`, `products`, `inventory`, `orders`, `incidents` | **Conserver** les noms et colonnes existants ; **compléter** par des colonnes additives | Le Database Agent, les 21 questions et les tests en dépendent |
| Identifiants `SUP-nnn`, `REF-nnnn`, `WH-nn` | **Conserver** | Ancre commune déjà utilisée dans les fichiers |
| 5 fichiers `supply_chain/*` | **Conserver** (mêmes noms, mêmes colonnes) ; **ajouter** de nouveaux fichiers | Idem |
| Rôle `agent_ro`, validation SQL, plafond 200 lignes | **Conserver** | Sécurité déjà testée |
| `data/synthetic_data_generator.py` | **Conserver intact** (générateur « V1 ») ; **créer** un générateur V2 séparé | Contrainte de la tâche ; permet la comparaison V1/V2 |
| `orders.status`, incidents, fiabilité, stock | **Modifier** dans le générateur V2 (cohérence, voir `data_model.md`) | Points 1–7 |
| `catalog.py` / `catalog.json` | **Compléter** (relations explicites, domaine, format Parquet, documents, API) | Points 18–21 |
| `storage_server._load` | **Compléter** plus tard (Parquet) — hors périmètre de cette tâche | Point 20 |
| `evaluation/test_dataset.json` (21 questions) | **Conserver** comme jeu de non-régression V1 ; le benchmark V2 (150 questions) sera un jeu distinct | Comparabilité |

## 8. Données manquantes pour un environnement d'entreprise réaliste

Contrats fournisseurs et clauses (SLA, pénalités) · prix négociés / historique de prix · équipements et familles avec caractéristiques techniques · fiches techniques · règles de substitution et compatibilité · parc d'équipements installés par site réseau · interventions de maintenance préventive/corrective et pièces consommées · causes de panne · commandes ouvertes et expéditions (ERP) · réceptions et factures · budget d'achats · politique d'achat et rapports d'audit fournisseurs · profondeur temporelle cohérente et date de référence.

Le détail de la cible est dans [data_model.md](data_model.md) ; le calendrier de mise en œuvre dans [data_engineering_plan.md](data_engineering_plan.md).
