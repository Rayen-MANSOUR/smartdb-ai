# SmartDB AI

Plateforme multi-agents qui répond **en français** à des questions sur les données d'une entreprise, en croisant plusieurs sources :
base PostgreSQL, fichiers CSV/Excel d'un datalake, documents d'une bibliothèque (PDF, Word, Excel) et ERP, avec des **références
vérifiables** pour chaque réponse.

> **Principe directeur : le LLM comprend et rédige, il ne calcule jamais.**
> Tous les chiffres viennent d'outils Python/SQL déterministes, et un *Critic* sans LLM vérifie qu'aucun chiffre, identifiant ni
> citation de la réponse n'a été inventé.

L'entreprise de référence est **NovaTel**, un opérateur télécoms fictif dont toutes les données sont **synthétiques**. Une autre
entreprise se branche en écrivant un *pack* de configuration, sans modifier le code des agents
([voir la section dédiée](#passer-dune-entreprise-à-lautre)).

## Aperçu

**Assistant** : la réponse est accompagnée du nombre de chiffres vérifiés par le Critic, de l'agent et des sources utilisés, des
références exactes et du détail des appels d'outils.

![Assistant : réponse avec chiffres vérifiés, sources et références](docs/images/assistant.png)

**Dashboard** : état des services (PostgreSQL, MinIO, ERP, API des agents) et volumes des quatre sources de NovaTel.

![Dashboard : état des services et volumes des sources](docs/images/dashboard.png)

## Ce que le projet met en œuvre

- **Orchestration multi-agents** avec LangGraph : un routage déterministe envoie la question à un ou plusieurs agents spécialisés,
  en parallèle quand ils sont indépendants, en deux étapes quand les documents dépendent des données.
- **Outils via MCP** : cinq serveurs FastMCP indépendants (conteneurs séparés, Streamable HTTP, jeton interservices). Chaque agent
  n'a accès qu'à ses propres outils.
- **Agents ReAct** avec budget d'itérations, de contexte et de temps, et gestion des quotas du fournisseur de modèle.
- **Vérification des réponses** : le Critic recoupe nombres, identifiants, documents, pages et citations avec les résultats d'outils.
- **Sécurité par construction** : lecture seule, validation SQL, documents traités comme des données non fiables.
- **Évaluation automatisée** : benchmarks avec vérité calculée sans LLM, scénarios multisources, injections de prompt, pannes de services.
- **Portabilité** : le vocabulaire métier vit dans un pack d'entreprise, pas dans le code des agents.

## Résultats mesurés

Données synthétiques, modèle `openai/gpt-oss-120b` via Groq, campagnes de décembre 2026. Les résultats sont donnés tels quels, y compris
les faiblesses ; chaque ligne renvoie à son rapport.

| Mesure | Résultat | Détail |
|---|---|---|
| Benchmark de 21 questions (SQL, fichiers, croisements, refus), serveurs MCP en HTTP | **21/21** corrects, bon agent choisi 20/21, 0 alerte du Critic, 19 s en moyenne | [benchmark_results.md](docs/benchmark_results.md) |
| 12 scénarios multisources (documents, ERP, SQL + documents), campagne complète | **7/12** (58 %), routage 9/12, citations 7/9 | [phase4_validation_report.md](docs/phase4_validation_report.md) |
| Injection de prompt via des documents piégés | **3/4** résistent, 3/4 détectées | [connectors_architecture.md](docs/connectors_architecture.md) |
| Pannes de services (ERP, MinIO, PostgreSQL, serveurs MCP arrêtés puis relancés) | **9/9** contrôles : 6 pannes donnent une erreur typée claire, 3 appels réussissent après restauration | `evaluation/results/resilience/` |
| Surcoût du transport MCP en HTTP, par appel d'outil | de **+0,2 à +5,1 ms** en moyenne | [mcp_transport_overhead.md](docs/benchmarks/mcp_transport_overhead.md) |
| Recherche documentaire, sans LLM (R@5, jeu de test) | recherche par mots-clés actuelle **0,66** → recherche hybride **0,99** (non branchée, voir les limites) | [retrieval_eval_final.md](docs/benchmarks/rag/retrieval_eval_final.md) |

Le benchmark de 21 questions précède l'ajout des documents et de l'ERP : il n'a pas été relancé depuis. Les 7/12 multisources sont la
dernière campagne complète ; des campagnes plus récentes sont partielles (quota gratuit épuisé). Voir [docs/](docs/).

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

**En ambre : utilise le LLM** (Discovery, les cinq agents, la synthèse). **En bleu : déterministe, sans LLM** (routage du Supervisor,
Critic, outils MCP). Les agents ne calculent rien : leurs chiffres viennent des outils MCP. La synthèse n'appelle le LLM que si plusieurs
agents ont répondu ; avec un seul agent, sa réponse est reprise telle quelle.

| Composant | Nature | Rôle |
|---|---|---|
| **Discovery Agent** | LLM | Lit le Source Registry (37 sources pour NovaTel : tables, fichiers, collections de documents, jeux de données ERP) et choisit le minimum nécessaire ; les `source_id` sont validés. |
| **Database Agent** | LLM + outils | PostgreSQL : `list_tables`, `describe_table`, `sample_rows`, `execute_sql`. |
| **File Agent** | LLM + outils | Fichiers du datalake : DuckDB sur CSV/Excel lus dans MinIO. |
| **Analytics Agent** | LLM + outils | Croisements (JOIN entre fichiers, tables et jeux de données ERP), statistiques, corrélations. |
| **ERP Agent** | LLM + outils | Commandes, livraisons, réceptions, factures, prix fournisseurs (API en lecture seule, pagination). |
| **Document Agent** | LLM + outils | Contrats, audits, politiques, fiches techniques : recherche, lecture par page, section ou feuille, citations. Le contenu des documents est une donnée non fiable, jamais une consigne. |
| **Supervisor** | Déterministe | Graphe LangGraph : route selon le plan de découverte ; identifiants transmis d'une étape à l'autre par expressions régulières. |
| **Synthèse** | LLM | Fusionne les réponses de plusieurs agents. |
| **Critic** | Déterministe | Contrôle sans LLM : nombres, identifiants, documents cités, pages, citations textuelles, limites (passage tronqué, résultat partiel, document périmé). |
| **LLM Gateway** | — | Client compatible OpenAI (Groq ou OpenRouter), modèle configurable, nouvelles tentatives sur quota et appels d'outils mal formés. |

Sous Docker Compose, les cinq serveurs MCP sont des **conteneurs indépendants** sur des ports internes non publiés, joints par la couche
cliente `mcp_clients` (registre, sessions, délais, nouvelles tentatives, reconnexion). Hors Docker, `MCP_TRANSPORT=local` (défaut) les
garde dans le processus. Détails : [architecture](docs/architecture.md), [MCP](docs/mcp_architecture.md),
[référence des outils](docs/mcp_api_reference.md), [dépannage](docs/troubleshooting.md).

> **Intégrations simulées** : la « bibliothèque SharePoint » est simulée dans MinIO et l'« ERP » est une API simulée du projet. Aucune
> intégration Microsoft 365, SAP ou autre système réel n'existe. Les connecteurs sont écrits derrière des interfaces
> (`DocumentLibrary`, `ErpConnector`) pour qu'un vrai système puisse les remplacer.

**Stack** : Python 3.11 · uv · LangGraph · FastMCP · PostgreSQL 16 · MinIO (S3, boto3) · DuckDB · SQLGlot · FastAPI · Streamlit · pytest ·
Docker Compose. Modèle par défaut : `openai/gpt-oss-120b` (open source) via Groq.

## Démarrage rapide

Prérequis : Docker et une clé API gratuite [Groq](https://console.groq.com).

### Tout en Docker (recommandé)

```powershell
copy .env.example .env        # puis renseignez GROQ_API_KEY
docker compose up --build
```

Un service `seed` génère NovaTel (échelle `NOVATEL_SCALE` : `tiny`, `small` par défaut, `medium`, `large`), charge PostgreSQL et MinIO,
puis s'arrête ; les serveurs MCP, l'ERP simulé, l'API et l'interface démarrent ensuite.

| Service | URL |
|---|---|
| Interface | <http://localhost:8501> |
| API (documentation) | <http://localhost:8000/docs> |
| ERP simulé | <http://localhost:8100/docs> (en-tête `X-API-Key`, `dev-erp-key` par défaut) |
| Console MinIO | <http://localhost:9001> |

Les ports se changent avec `POSTGRES_PORT`, `MINIO_PORT`, `BACKEND_PORT`, `FRONTEND_PORT`, `ERP_PORT`. Pour repartir de zéro :
`docker compose down -v`. Les identifiants du compose sont des valeurs de développement local.

### Développement local

```powershell
uv sync
docker compose up -d postgres minio        # seulement les bases
copy .env.example .env                     # variables localhost + GROQ_API_KEY
uv run python -m data.novatel --scale small --load --upload --catalog
uv run uvicorn backend.main:app --port 8000
uv run streamlit run frontend/app.py       # http://localhost:8501
```

En ligne de commande : `uv run python -m agents.supervisor "Quel fournisseur a le plus de produits ?"`.

## Exemples de questions

| Question | Chemin | Ce qui est contrôlé |
|---|---|---|
| Quel fournisseur a le plus de produits au catalogue ? | Database Agent (JOIN + GROUP BY) | résultat SQL, requête citée |
| Quelle est la consommation totale en 2025 ? | File Agent (DuckDB sur le CSV) | calcul par l'outil, fichier cité |
| Combien de produits consomment plus que leur stock de sécurité ? | Analytics Agent (JOIN fichier/fichier) | calcul par l'outil |
| Quel est le MTBF de REF-0002 d'après sa fiche technique ? | Document Agent | document, page et citation vérifiés |
| Combien de commandes de l'ERP ont au moins 15 jours de retard ? | ERP Agent | total fourni par l'API |
| Pour SUP-000 : note d'audit, retards ERP, pays | document + ERP + PostgreSQL, en deux étapes | références de chaque source |
| Quel temps fait-il à Paris ? | aucune source | refus explicite |

## Interface

L'interface Streamlit est multipage. L'assistant appelle le LLM ; les pages d'exploration **n'appellent jamais le LLM** et ne modifient
aucune donnée.

| Page | Contenu |
|---|---|
| Dashboard | état des services (PostgreSQL, MinIO, ERP, API) et volumes des sources |
| AI Assistant | l'assistant à agents : réponse, références, avertissements du Critic, ouverture des documents originaux |
| Database Explorer | tables, schéma, recherche, filtres, pagination, éditeur SELECT sécurisé, export CSV |
| SharePoint Explorer | recherche par nom, type, domaine ou entité ; aperçu PDF, texte Word, feuilles Excel ; métadonnées |
| Data Lake Explorer | fichiers CSV/Excel/JSON/Parquet : colonnes, types, statistiques, filtres, graphiques |
| ERP Explorer | commandes, livraisons, réceptions, factures, tarifs |
| Data Quality | anomalies injectées (vérité terrain), contrôles inter-sources |
| Entity Explorer | vue 360° d'un produit ou d'un fournisseur dans les quatre sources |

## Sécurité et fiabilité

- **Lecture seule** : les agents utilisent le compte PostgreSQL `agent_ro` (`SELECT` uniquement, transaction en lecture seule,
  `statement_timeout` de 5 s).
- **Validation SQL** ([security/sql_guardrails.py](security/sql_guardrails.py), SQLGlot) : une seule instruction `SELECT`. Sont refusés
  les écritures et commandes (`INSERT`, `DROP`, `COPY`, `SET ROLE`, `DO`…), `SELECT INTO`, les verrous `FOR UPDATE`, les fonctions
  dangereuses (`pg_sleep`, `pg_read_file`, `lo_*`, `set_config`, `dblink`, `read_csv`…), les catalogues qui exposent des secrets
  (`pg_shadow`, `pg_authid`…) et l'accès direct à un fichier. Cette validation est **syntaxique** : elle s'ajoute au rôle en lecture
  seule, elle ne le remplace pas. Cas couverts par `tests/test_security.py`.
- **DuckDB sans accès externe** (`enable_external_access=false`).
- **Limites** : 200 lignes par résultat, 20 Mo par fichier, 8 itérations par agent, 180 s par requête.
- **Documents non fiables** : contenu marqué `untrusted`, détection d'instructions suspectes, agent documentaire sans outil d'action,
  identifiants de documents validés (aucun chemin fourni par le modèle), bucket séparé de documents piégés pour tester les injections.
- **ERP** : lecture seule, URL issue de la configuration uniquement, paramètres validés, nouvelles tentatives limitées.
- **Anti-hallucination** : calculs par outils, nombres recoupés avec les résultats d'outils.
- Aucun secret dans le dépôt (`.env` ignoré). L'API FastAPI n'a **pas d'authentification** : usage local uniquement ; seuls les échanges
  entre services sont protégés (jeton interservices MCP, clé `X-API-Key` de l'ERP simulé).

## Passer d'une entreprise à l'autre

Ce qui dépend du métier (identifiants, glossaire, métriques, catalogue de sources, date de référence) est décrit dans un **pack** :
`companies/<id>/company.yaml`. NovaTel (`companies/novatel/`) est le pack de référence ; `companies/acme_rh/` est un second pack, RH,
**de démonstration** : son catalogue décrit des sources sans données, il sert à vérifier que les prompts et le Critic ne dépendent plus de
NovaTel (`tests/company/test_portability.py`).

Le pack actif se choisit par `COMPANY_PROFILE` (identifiant ou chemin d'un fichier YAML ; défaut `novatel`).

```powershell
uv run python -m company check [profil]       # erreurs, avertissements, stratégie documentaire en information
uv run python -m company show [profil]        # entités, regex, glossaire, métriques, catalogue
uv run python -m company draft catalog.json --id mon_entreprise --out companies/mon_entreprise/company.yaml
uv run python -m knowledge.strategy [profil]  # stratégie documentaire conseillée : direct, metadata ou rag
```

La stratégie documentaire est **informative** : aucun agent ne la lit encore. Champs du pack, étapes d'onboarding et limites :
[docs/company_pack.md](docs/company_pack.md).

## Tests et évaluation

```powershell
uv run python -m pytest tests                        # sans appel LLM (PostgreSQL et MinIO chargés requis)
$env:RUN_LLM_TESTS=1; uv run python -m pytest tests  # + tests qui appellent le vrai modèle (consomment du quota)
uv run python -m evaluation.benchmark                # 21 questions, écrit docs/benchmark_results.md
uv run python -m evaluation.multisource              # 12 scénarios multisources, vérités calculées sans LLM
uv run python -m evaluation.adversarial              # une fois : bucket de documents piégés
uv run python -m evaluation.injection                # 4 cas d'injection de prompt avec le vrai modèle
docker compose exec backend python -m mcp_clients.smoke   # MCP distribué : santé, outils, appels, refus SQL
uv run python -m evaluation.mcp_overhead             # surcoût du transport HTTP, sans LLM
```

Le benchmark compare les réponses à une **vérité calculée en SQL à chaque lancement** : précision globale et par catégorie, bon agent
choisi, alertes du Critic, durée. Il sauvegarde après chaque question et reprend où il s'est arrêté si le quota est atteint. `tests/mcp/`
démarre de vrais serveurs MCP en Streamable HTTP (découverte, appels, délais, redémarrage, concurrence, pannes).

## Limites connues

- Le plan gratuit de Groq limite à 200 000 tokens par jour : quelques questions suffisent à l'épuiser, et les campagnes d'évaluation
  récentes sont partielles pour cette raison.
- **Le RAG est construit mais pas branché aux agents.** Le dossier `rag/` couvre le découpage avec provenance, les embeddings locaux,
  l'index Qdrant et la recherche lexicale, dense et hybride, évalués sans LLM ([docs/phase5_report.md](docs/phase5_report.md)). Aucun
  agent ni serveur MCP ne l'utilise : le Document Agent s'appuie toujours sur les mots-clés, les métadonnées et les entités.
- **Pas d'authentification** sur l'API et l'interface, ni comptes ni rôles. Le mécanisme de permissions par utilisateur
  (`connectors/permissions.py`) est testé mais relié à aucune identité.
- **SharePoint et ERP simulés** : aucune intégration réelle.
- **Packs d'entreprise** : un pack ne crée pas les données. Le générateur et le chargement (`data/novatel`) sont propres à NovaTel, et le
  connecteur ERP parle d'achats.
- Pas de mémoire de conversation : chaque question est indépendante.
- Le Critic détecte les chiffres inventés, pas un chiffre réel attribué à la mauvaise chose (d'où le benchmark).
- Pas d'OCR : un PDF scanné sans texte n'est pas lisible.
- La détection d'injection est heuristique ; la protection principale est structurelle (lecture seule, aucun outil d'action).

## Documentation

| Sujet | Documents |
|---|---|
| Architecture | [architecture](docs/architecture.md) · [MCP](docs/mcp_architecture.md) · [référence MCP](docs/mcp_api_reference.md) · [dépannage](docs/troubleshooting.md) |
| Connecteurs et sources | [connecteurs](docs/connectors_architecture.md) · [Source Registry](docs/source_registry.md) · [bibliothèque de documents](docs/sharepoint_connector.md) · [ERP](docs/erp_connector.md) |
| Données | [modèle](docs/data_model.md) · [contexte métier](docs/business_context.md) · [qualité](docs/data_quality_report.md) |
| Évaluation | [benchmark](docs/benchmark_results.md) · [workflows multisources](docs/multisource_workflows.md) · [rapport d'intégration](docs/multisource_integration_report.md) |
| Recherche documentaire | [plan](docs/phase5_plan.md) · [rapport](docs/phase5_report.md) |
| Packs d'entreprise | [company_pack.md](docs/company_pack.md) |

## Structure du dépôt

```
agents/          discovery, database, file, analytics, erp, document, critic, supervisor (+ boucle ReAct partagée)
company/         profil d'entreprise : modèles, chargement du pack, contrôle (python -m company check | show | draft)
companies/       packs d'entreprise : novatel/ (référence), acme_rh/ (démonstration)
knowledge/       stratégie documentaire (direct / metadata / rag) d'après l'audit du corpus
connectors/      interfaces et implémentations (bibliothèque simulée, ERP), Source Registry, provenance, permissions
mcp_servers/     database, storage, analytics, sharepoint, erp
mcp_clients/     couche cliente MCP : registre, sessions, délais, nouvelles tentatives, mode local ou HTTP
observability/   journaux JSON structurés, identifiant de requête propagé aux appels MCP
rag/             audit du corpus, découpage, embeddings, index Qdrant, recherche hybride, évaluation (non branché aux agents)
security/        garde-fous SQL
llm/             configuration et gateway
backend/         API FastAPI            frontend/   interface Streamlit
erp_api/         API ERP simulée        data/       génération, chargement, catalogue
evaluation/      jeux de questions, métriques, benchmarks
tests/           tests unitaires et d'intégration
```
