# SmartDB AI

Plateforme multi-agents qui répond en français à des questions sur les données d'une entreprise : base PostgreSQL, fichiers
CSV/Excel d'un datalake, **documents** d'une bibliothèque SharePoint *simulée* (PDF, Word, Excel), **ERP** simulé (API), et
croisements entre ces sources avec références vérifiables. L'entreprise de référence est **NovaTel** (télécoms fictive,
**100 % synthétique**) ; une autre entreprise s'ajoute par un *pack* de configuration
([Passer d'une entreprise à l'autre](#passer-dune-entreprise-à-lautre)).

> Principe directeur : **le LLM comprend et rédige, il ne calcule jamais.** Tous les chiffres viennent d'outils
> Python/SQL déterministes, et un Critic vérifie qu'aucun chiffre de la réponse n'a été inventé.

## Architecture

```mermaid
flowchart LR
    UI[Streamlit] --> API[FastAPI /ask]
    API --> SUP{{Supervisor<br/>LangGraph}}
    SUP --> DISC[Discovery Agent<br/>choisit les sources]
    DISC --> DB[Database Agent]
    DISC --> FILE[File Agent]
    DISC --> ANA[Analytics Agent]
    DISC --> ERPA[ERP Agent]
    DISC --> DOC[Document Agent]
    DB --> MCP1[(MCP database)]
    FILE --> MCP2[(MCP storage)]
    ANA --> MCP3[(MCP analytics)]
    ERPA --> MCP4[(MCP erp)]
    DOC --> MCP5[(MCP sharepoint)]
    MCP1 --> PG[(PostgreSQL)]
    MCP2 --> S3[(MinIO / S3)]
    MCP3 --> PG
    MCP3 --> S3
    MCP3 --> ERP[(API ERP simulée)]
    MCP4 --> ERP
    MCP5 --> S3
    DB & FILE & ANA & ERPA & DOC --> SYN[Synthèse] --> CRI[Critic<br/>chiffres, ids, documents, citations] --> API
    DISC & DB & FILE & ANA & ERPA & DOC & SYN -.-> GW[LLM Gateway<br/>API compatible OpenAI]

    classDef llm fill:#fff1d6,stroke:#c77700,color:#000
    classDef det fill:#dcecfb,stroke:#1f6fb2,color:#000
    class DISC,DB,FILE,ANA,ERPA,DOC,SYN llm
    class SUP,CRI,MCP1,MCP2,MCP3,MCP4,MCP5 det
```

**Ambre : utilise le LLM** (Discovery, les cinq agents, la synthèse). **Bleu : déterministe, sans LLM** (routage du Supervisor,
Critic, outils MCP). Les agents ne calculent rien : leurs chiffres viennent des outils MCP. La synthèse n'appelle le LLM que si
plusieurs agents ont répondu ; avec un seul agent, sa réponse est reprise telle quelle.

| Composant | Nature | Rôle |
|---|---|---|
| **Discovery Agent** | LLM | Lit le **Source Registry** (37 sources pour NovaTel : tables, fichiers, collections de documents, jeux de données ERP) et choisit le minimum nécessaire (les `source_id` sont validés). |
| **Database Agent** | LLM + outils | Questions sur PostgreSQL : outils `list_tables`, `describe_table`, `sample_rows`, `execute_sql`. |
| **File Agent** | LLM + outils | Questions sur un fichier du datalake : DuckDB sur CSV/Excel lus dans MinIO. |
| **Analytics Agent** | LLM + outils | Croisements (`cross_query` : JOIN entre fichiers et/ou tables), statistiques, corrélations. |
| **ERP Agent** | LLM + outils | Commandes, livraisons, réceptions, factures, prix fournisseurs (API ERP simulée, lecture seule, pagination). |
| **Document Agent** | LLM + outils | Contrats, audits, politiques, fiches techniques, procédures : recherche, lecture par page/section/feuille, citations. Le contenu des documents est une **donnée non fiable**, jamais une consigne. |
| **Supervisor** | Déterministe | Graphe LangGraph : route selon le plan de découverte ; agents en parallèle si indépendants, en deux étapes si les documents dépendent des données (identifiants transmis mécaniquement par regex). |
| **Synthèse** | LLM | Étape du graphe qui fusionne les réponses de plusieurs agents ; avec un seul agent, sa réponse est reprise sans appel LLM. |
| **Critic** | Déterministe | Contrôle sans LLM : nombres, identifiants, documents cités, pages, citations textuelles, limites (passage tronqué, résultat partiel, document périmé). |
| **Outils MCP** | Déterministe | Requêtes SQL, lecture de fichiers et de documents, appels ERP : tous les chiffres viennent d'ici. |
| **LLM Gateway** | — | Client OpenAI-compatible (Groq ou OpenRouter), modèle configurable, retries sur quota et appels d'outils mal formés. |

Les outils sont des serveurs **MCP** (FastMCP) ; chaque agent n'a accès qu'à ses propres outils. Sous Docker Compose, les cinq serveurs
(`mcp-database`, `mcp-storage`, `mcp-analytics`, `mcp-sharepoint`, `mcp-erp`) sont des **conteneurs indépendants** joints en Streamable HTTP avec un jeton
interservices, sur des ports internes non publiés ; les agents passent par la couche cliente `mcp_clients` (registre, sessions,
timeouts, retries, reconnexion). Hors Docker, `MCP_TRANSPORT=local` (défaut) garde les serveurs dans le processus.
Détails : [docs/architecture.md](docs/architecture.md), [docs/mcp_architecture.md](docs/mcp_architecture.md),
[docs/mcp_api_reference.md](docs/mcp_api_reference.md), [docs/troubleshooting.md](docs/troubleshooting.md).

**Phase 4 (connecteurs multisources)** : [connectors_architecture.md](docs/connectors_architecture.md) ·
[source_registry.md](docs/source_registry.md) · [sharepoint_connector.md](docs/sharepoint_connector.md) ·
[erp_connector.md](docs/erp_connector.md) · [multisource_workflows.md](docs/multisource_workflows.md) ·
[multisource_integration_report.md](docs/multisource_integration_report.md).

> **Honnêteté sur les intégrations** : le « SharePoint » est une bibliothèque simulée dans MinIO et l'« ERP » une API simulée du projet.
> Aucune intégration Microsoft 365, SAP ou autre système réel n'existe ; les connecteurs sont écrits derrière des interfaces
> (`DocumentLibrary`, `ErpConnector`) pour qu'un vrai système puisse les remplacer plus tard.

## Stack

Python 3.11 · uv · LangGraph · FastMCP · PostgreSQL 16 · MinIO (S3, via boto3) · DuckDB · SQLGlot ·
FastAPI · Streamlit · pytest. Modèle par défaut : `openai/gpt-oss-120b` (open source) via Groq.

## Démarrage rapide

Prérequis : Docker et une clé API gratuite [Groq](https://console.groq.com).

### Option 1 : tout en Docker (recommandé)

```powershell
copy .env.example .env        # puis renseignez GROQ_API_KEY
docker compose up --build
```

Les conteneurs MCP démarrent après le chargement des données et le backend après leur santé. Un service `seed` génère l'entreprise fictive NovaTel (échelle `NOVATEL_SCALE`, `small` par défaut ; `tiny|small|medium|large`), charge PostgreSQL et MinIO, puis s'arrête. Il ne refait rien aux démarrages suivants. Ensuite démarrent l'ERP simulé, l'API et l'interface.

| Service | URL |
|---|---|
| Interface | <http://localhost:8501> |
| API (docs) | <http://localhost:8000/docs> |
| ERP simulé | <http://localhost:8100/docs> (clé `X-API-Key`, `dev-erp-key` par défaut) |
| Console MinIO | <http://localhost:9001> |

Les ports hôtes se changent via `POSTGRES_PORT`, `MINIO_PORT`, `BACKEND_PORT`, `FRONTEND_PORT`, `ERP_PORT`. Pour repartir de zéro : `docker compose down -v`. Les identifiants du compose sont des valeurs de développement local.

### Option 2 : développement local

```powershell
uv sync
docker compose up -d postgres minio erp    # bases + API ERP (port 8100)
copy .env.example .env                     # variables localhost + GROQ_API_KEY
uv run python -m data.novatel --scale small --out data/generated/novatel_small --load --upload --catalog
uv run uvicorn backend.main:app --port 8000
uv run streamlit run frontend/app.py       # http://localhost:8501
```

`--load` remplace les données existantes. Sous Windows, définir `$env:PYTHONUTF8=1` avant la CLI et Streamlit (sinon erreur d'encodage de la console). En ligne de commande : `uv run python -m agents.supervisor "Quel fournisseur a le plus de produits ?"`.

## NovaTel Data Explorer

L'interface Streamlit est multipage ; les pages d'exploration **n'appellent jamais le LLM**, ne modifient ni ne régénèrent aucune donnée.

| Page | Contenu |
|---|---|
| Dashboard | état des services (PostgreSQL, MinIO, ERP, API) et volumes des quatre sources |
| AI Assistant | l'assistant à agents (inchangé) |
| Database Explorer | tables, schéma (clés, références), recherche, filtres, pagination, éditeur SELECT sécurisé, export CSV |
| SharePoint Explorer | manifest.json du bucket `sharepoint` : recherche par nom/type/domaine/entité, aperçu PDF, texte Word, feuilles Excel, métadonnées, téléchargement |
| Data Lake Explorer | fichiers CSV/Excel/JSON/Parquet du bucket `datalake` : colonnes, types, statistiques, filtres, graphiques, téléchargement |
| ERP Explorer | commandes, livraisons, réceptions, factures, tarifs fournisseur, via l'API ERP |
| Data Quality | anomalies injectées (ground truth), contrôles inter-sources, rapport de génération |
| Entity Explorer | vue 360° d'un produit ou d'un fournisseur dans PostgreSQL, datalake, SharePoint et ERP |

Variables utilisées (voir `.env.example`) : `POSTGRES_READONLY_URL` (rôle `agent_ro`, lecture seule), `MINIO_*`, `ERP_API_URL`,
`ERP_API_KEY`, `NOVATEL_DATA_DIR` (dossier contenant `manifest.json` et `ground_truth/`). Sous Docker Compose, tout est préconfiguré.
Réglages facultatifs : `EXPLORER_PREVIEW_MAX_MB` (aperçu des fichiers, 20 par défaut), `EXPLORER_SQL_MAX_ROWS` (1000).

Garde-fous : SQL validé par SQLGlot (un seul SELECT) puis exécuté dans une transaction en lecture seule avec délai limité ;
noms de tables et de colonnes contrôlés contre le schéma ; fichiers au-delà de la limite proposés au téléchargement sans aperçu ;
chaque service indisponible produit un message d'erreur sur la page concernée sans bloquer les autres.

## Exemples

| Question | Chemin | Réponse |
|---|---|---|
| Quel fournisseur a le plus de produits au catalogue ? | Database Agent (JOIN + GROUP BY) | SUP-001, 19 produits |
| Quelle est la consommation totale en 2025 ? | File Agent (DuckDB sur le CSV) | 34 428 |
| Combien de produits ont consommé en 2025 plus que leur stock de sécurité ? | Analytics Agent (JOIN fichier/fichier) | 100 |
| Quel est le MTBF de REF-0002 d'après sa fiche technique ? | Document Agent (fiche PDF) | 197 000 h, avec référence `DOC-DS-REF-0002` p.1 |
| Combien de commandes de l'ERP ont ≥ 15 jours de retard ? | ERP Agent (`total` de l'API) | 459 |
| Pour SUP-000 : note d'audit, retards ERP (≥ 10 jours), pays | Trois sources (document + ERP + PostgreSQL) | 87, 63, DE |
| Quel temps fait-il à Paris ? | Aucune source → refus | « Je ne peux pas répondre… » |

## Sécurité et fiabilité

- **Lecture seule** : les agents utilisent le compte PostgreSQL `agent_ro` (`SELECT` uniquement, `default_transaction_read_only`,
  `statement_timeout` 5 s).
- **Validation SQL** (SQLGlot, [security/sql_guardrails.py](security/sql_guardrails.py), appliquée par les serveurs `database`,
  `storage` et `analytics` et par l'explorateur) : une seule instruction non vide, `SELECT` uniquement. Sont refusés :
  - les écritures et commandes (`INSERT`, `UPDATE`, `DELETE`, `DROP`, `COPY`, `SET ROLE`, `DO`…) et `SELECT INTO` ;
  - les verrous de lignes `FOR UPDATE` / `FOR SHARE` ;
  - les fonctions `pg_sleep`, `pg_sleep_for`, `pg_read_file`, `pg_read_binary_file`, `pg_ls_dir`, `pg_stat_file`, `lo_import`, `lo_export`,
    `lo_get`, `lo_put`, `set_config`, `pg_terminate_backend`, `pg_cancel_backend`, `pg_reload_conf`, `dblink`, `dblink_exec`,
    `query_to_xml`, et côté DuckDB `read_csv`, `read_parquet`, `read_json`, `read_text`, `glob` ;
  - les catalogues `pg_shadow`, `pg_authid`, `pg_user_mapping`, `pg_user_mappings`, `pg_file_settings`, `pg_hba_file_rules` ;
  - l'accès direct à un fichier (`FROM 'x.csv'` : nom de table contenant `/` ou `\`, ou finissant par `.csv`, `.parquet`, `.json`, `.xlsx`).

  Cas couverts par `tests/test_security.py`. C'est une validation **syntaxique** : elle s'ajoute au rôle `agent_ro` et à la transaction
  en lecture seule, elle ne les remplace pas.
- **DuckDB sans accès externe** : `enable_external_access=false` (pas de `read_csv('...')` sur le disque).
- **Limites** : 200 lignes par résultat, 20 Mo par fichier, 8 itérations par agent, 180 s par requête API.
- **Documents non fiables** : contenu marqué `untrusted`, détection d'instructions suspectes, agent documentaire sans outil d'action,
  identifiants de documents validés (pas de chemin fourni par le modèle), bucket adversaire séparé pour tester les injections.
- **ERP** : lecture seule, URL de base issue de la configuration uniquement, paramètres validés avant l'appel, retries limités.
- **Anti-hallucination** : calculs par outils, nombres de la réponse recoupés avec les résultats d'outils (le Critic annote
  la réponse d'un avertissement si un chiffre n'est trouvé nulle part).
- Aucun secret dans le dépôt (`.env` ignoré). L'API FastAPI n'a **pas d'authentification** : à usage local uniquement. Seuls les
  échanges entre services sont protégés : jeton interservices des serveurs MCP (`MCP_AUTH_TOKEN`) et clé `X-API-Key` de l'ERP simulé.

## Passer d'une entreprise à l'autre

Ce qui dépend du métier (identifiants, glossaire, métriques, indices de sources, catalogue, date de référence) est décrit dans un
**pack** : `companies/<id>/company.yaml` et son catalogue de sources. NovaTel (`companies/novatel/`) est le pack de référence ;
`companies/acme_rh/` est un second pack, RH, **de démonstration** : son catalogue décrit des sources qui n'ont pas de données, il
sert à vérifier que les prompts et le Critic ne dépendent plus de NovaTel (`tests/company/test_portability.py`).

Le pack actif se choisit par `COMPANY_PROFILE` : un identifiant (`acme_rh`) ou le chemin d'un fichier YAML ; défaut `novatel`.
Docker Compose transmet la variable au backend et aux serveurs MCP. Le pack est lu une fois au démarrage du processus.

```powershell
uv run python -m company check [profil]      # erreurs, avertissements, et stratégie documentaire en information
uv run python -m company show [profil]       # résumé : entités, regex, glossaire, métriques, catalogue
uv run python -m company draft catalog.json --id mon_entreprise --out companies/mon_entreprise/company.yaml
uv run python -m knowledge.strategy [profil] # stratégie documentaire conseillée d'après le champ corpus_audit du pack
```

- `check` signale en **erreur** une source de métrique absente du catalogue, un exemple d'identifiant qui ne correspond pas à son motif,
  des noms d'entités en double ; en **avertissement** une clé de jointure absente du catalogue, l'absence d'entité, de glossaire et de
  métriques, ou de date de référence.
- `draft` produit un squelette valide à partir d'un `catalog.json` (indices de sources, clés de jointure communes) ; entités, glossaire,
  métriques et questions de démonstration restent à écrire. Il n'écrase jamais un fichier existant.
- `knowledge.strategy` conseille `direct`, `metadata` ou `rag` selon la taille du corpus (audit `rag/audit.py`). **Cette stratégie est
  informative** : aucun agent ne la lit encore, et `rag` n'étant pas branché, il se replie sur `metadata` en le disant.

Champs du pack, étapes d'onboarding et **limites actuelles** : [docs/company_pack.md](docs/company_pack.md).

## Tests et évaluation

```powershell
uv run python -m pytest tests                       # sans appel LLM (PostgreSQL et MinIO chargés requis)
$env:RUN_LLM_TESTS=1; uv run python -m pytest tests # + tests qui appellent le vrai modèle (consomment du quota)
uv run python -m evaluation.benchmark               # 21 questions, écrit docs/benchmark_results.md
uv run python -m evaluation.multisource             # 12 scénarios multisources (documents, ERP, croisements), vérités sans LLM
uv run python -m evaluation.adversarial             # une fois : bucket séparé de documents piégés
uv run python -m evaluation.injection               # 4 cas d'injection de prompt avec le vrai modèle
docker compose exec backend python -m mcp_clients.smoke   # architecture MCP distribuée : santé, outils, appels, refus SQL
uv run python -m evaluation.mcp_overhead            # surcoût du transport HTTP, sans LLM (serveurs MCP démarrés)
```

`tests/mcp/` démarre de vrais serveurs MCP en Streamable HTTP (connexion, découverte, appels, timeouts, redémarrage, concurrence,
sécurité SQL, pannes PostgreSQL/MinIO) ; les tests unitaires du registre n'ont besoin d'aucun réseau.

Le benchmark compare les réponses à une **vérité calculée en SQL à chaque lancement** (donc toujours juste si les données
sont régénérées) : précision globale et par catégorie, bon agent choisi, alertes du Critic, durée. Il sauvegarde après
chaque question et reprend où il s'est arrêté si le quota du fournisseur est atteint.

## Limites connues

- Le plan gratuit de Groq limite à 200 000 tokens/jour : quelques questions suffisent à l'épuiser.
- Pas de mémoire de conversation : chaque question est indépendante.
- Le Critic détecte les chiffres inventés, pas un chiffre réel attribué à la mauvaise chose (d'où le benchmark).
- `query_file` lit un seul fichier à la fois ; les croisements passent par l'Analytics Agent.
- **Le RAG est construit mais pas branché aux agents.** Le dossier `rag/` va jusqu'à l'évaluation sans LLM (découpage avec provenance,
  embeddings e5 locaux, index Qdrant, recherche lexicale / dense / hybride : [docs/phase5_report.md](docs/phase5_report.md)), mais
  aucun agent ni serveur MCP ne l'utilise. Le Document Agent s'appuie toujours sur les mots-clés, les métadonnées et les entités ; le
  serveur Knowledge, l'agent et l'intégration (étapes 7 à 9 de la phase 5) ne sont pas écrits. Le service Qdrant est défini dans
  `docker-compose.yml`, mais aucun agent ne l'interroge.
- **Pas d'authentification** sur l'API et l'interface : pas de comptes ni de rôles (voir aussi la ligne sur les permissions ci-dessous).
- **SharePoint et ERP simulés** : aucune intégration réelle (Microsoft 365, SAP…) ; seules les interfaces `DocumentLibrary` et
  `ErpConnector` sont prévues pour les remplacer.
- **Packs d'entreprise** : le pack ne crée pas les données. Le générateur et le chargement (`data/novatel`, service `seed`) sont propres
  à NovaTel, et le connecteur ERP parle d'achats. Détail dans [docs/company_pack.md](docs/company_pack.md#limites-actuelles).
- Pas d'OCR : un PDF scanné sans texte n'est pas lisible.
- Les permissions par utilisateur ne sont pas reliées à une identité (phase 7) : le mécanisme (`connectors/permissions.py`) est testé.
- La détection d'injection est heuristique ; la protection principale est structurelle (lecture seule, aucun outil d'action).

## Structure

```
agents/          discovery, database, file, analytics, erp, document, critic, supervisor (+ boucle ReAct partagée)
company/         profil d'entreprise : modèles, chargement du pack, contrôle (python -m company check | show | draft)
companies/       packs d'entreprise : novatel/ (référence), acme_rh/ (démonstration)
knowledge/       stratégie documentaire (direct / metadata / rag) d'après l'audit du corpus
connectors/      interfaces et implémentations (SharePoint simulé, ERP), Source Registry, provenance, permissions
mcp_servers/     database, storage, analytics, sharepoint, erp (outils MCP)
mcp_clients/     couche cliente MCP : registre, sessions, timeouts, retries, mode local ou HTTP
observability/   journaux JSON structurés, identifiant de requête propagé aux appels MCP
rag/             audit du corpus, découpage, embeddings e5 (ONNX), index Qdrant, recherche hybride, évaluation (non branché aux agents)
security/        garde-fous SQL
llm/             configuration et gateway
backend/         API FastAPI          frontend/   interface Streamlit (views/ pages, explorer/ accès aux données)
erp_api/         API ERP simulée
data/            génération, chargement, catalogue
evaluation/      jeu de questions, métriques, benchmark
tests/           tests unitaires et d'intégration
```
