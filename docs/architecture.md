# Architecture de SmartDB AI

Vue d'ensemble de la plateforme. Le détail de la couche MCP est dans [mcp_architecture.md](mcp_architecture.md).

## Avant la phase 3 : MCP dans le processus

Les serveurs MCP étaient des objets Python importés par les agents ; aucun réseau entre un agent et ses outils.

```mermaid
flowchart LR
    UI[Streamlit] -->|HTTP| API[API FastAPI]
    subgraph PROC["Un seul processus (API)"]
        API --> SUP[Superviseur LangGraph]
        SUP --> DISC[Discovery]
        SUP --> DBA[Database Agent]
        SUP --> FA[File Agent]
        SUP --> AA[Analytics Agent]
        SUP --> CR[Critic]
        DBA -.import.-> DBS[(database_server)]
        FA -.import.-> STS[(storage_server)]
        AA -.import.-> ANS[(analytics_server)]
    end
    DBS --> PG[(PostgreSQL)]
    STS --> MINIO[(MinIO)]
    ANS --> PG
    ANS --> MINIO
```

## Depuis la phase 3 : serveurs MCP indépendants

Chaque serveur MCP est un conteneur distinct, joint en Streamable HTTP avec un jeton interservices. Les agents n'importent plus aucun serveur : ils passent par `mcp_clients`.

```mermaid
flowchart LR
    UI[Streamlit<br/>Assistant + Data Explorer] -->|HTTP| API
    subgraph BACK["Conteneur backend (aucun identifiant de base)"]
        API[API FastAPI] --> SUP[Superviseur LangGraph]
        SUP --> AG[Agents Database / File / Analytics]
        AG --> REG[mcp_clients<br/>registre + sessions]
    end
    REG -->|Streamable HTTP + Bearer| MDB[mcp-database :8001]
    REG -->|Streamable HTTP + Bearer| MST[mcp-storage :8002]
    REG -->|Streamable HTTP + Bearer| MAN[mcp-analytics :8003]
    MDB --> PG[(PostgreSQL<br/>rôle agent_ro)]
    MST --> MINIO[(MinIO datalake)]
    MAN --> PG
    MAN --> MINIO
    UI -.lecture seule.-> PG
    UI -.-> MINIO
    UI -.-> ERP[API ERP simulée]
```

Les ports 8001–8003 (et 8005–8006 depuis la phase 4) ne sont **pas publiés** sur l'hôte : seuls l'interface (8501), l'API (8000), l'ERP (8100), PostgreSQL et MinIO le sont (réglables par variables).

## Depuis la phase 4 : connecteurs multisources

Deux serveurs MCP et deux agents s'ajoutent (`mcp-sharepoint` :8005, `mcp-erp` :8006 ; Document Agent, ERP Agent). Les serveurs passent par des
**connecteurs** (`connectors/`) qui isolent le système source. Le schéma complet, les principes et la sécurité sont dans
[connectors_architecture.md](connectors_architecture.md) ; le routage et la provenance dans [multisource_workflows.md](multisource_workflows.md).

```mermaid
flowchart LR
    UI[Streamlit] --> API[API FastAPI]
    API --> SUP[Supervisor]
    SUP --> AG[5 agents + Critic étendu]
    AG --> REG[mcp_clients]
    REG --> M1[mcp-database :8001] & M2[mcp-storage :8002] & M3[mcp-analytics :8003]
    REG --> M5[mcp-sharepoint :8005] & M6[mcp-erp :8006]
    M5 --> SPC[connecteur SharePoint] --> MINIO[(MinIO)]
    M6 --> ERPC[connecteur ERP] --> ERP[API ERP simulée]
    M3 --> ERPC
```

## Composants

| Composant | Rôle |
|---|---|
| `frontend/` | Streamlit multipage : assistant à agents + Data Explorer (aucun LLM dans l'exploration) |
| `backend/` | API FastAPI `/ask`, `/sources`, `/health` ; pose un identifiant de requête |
| `agents/` | Superviseur LangGraph, Discovery, Database, File, Analytics, Critic ; boucle ReAct commune |
| `mcp_clients/` | Couche cliente MCP : configuration, registre, sessions, erreurs typées, mode local |
| `mcp_servers/` | Cinq serveurs d'outils (database, storage, analytics, sharepoint, erp) + socle commun (authentification, santé, logs) |
| `connectors/` | Connecteurs SharePoint simulé et ERP, Source Registry, provenance, permissions |
| `observability/` | Logs JSON et identifiant de requête propagé jusqu'aux serveurs |
| `security/` | Validation SQL (SELECT seul, une instruction) |
| `data/` | Générateur NovaTel, migrations SQL, catalogue de sources |
| `erp_api/` | API ERP simulée (lecture seule) |
| `evaluation/` | Benchmark de 21 questions, métriques, mesure du surcoût MCP |

## Modes d'exécution

| Mode | Variable | Usage |
|---|---|---|
| Local (en mémoire) | `MCP_TRANSPORT=local` (défaut) | tests unitaires, développement sans Docker |
| Distribué | `MCP_TRANSPORT=http` | Docker Compose, CI, production |
