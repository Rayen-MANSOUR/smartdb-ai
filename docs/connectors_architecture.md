# Architecture des connecteurs (Phase 4)

Les agents n'accèdent jamais directement à une source : ils appellent des **outils MCP**, qui appellent des **connecteurs**. Un connecteur
est la seule couche qui connaît le système source (MinIO, API ERP…). Remplacer une source simulée par un vrai système ne touche donc
ni les agents, ni le Supervisor, ni l'API.

```mermaid
flowchart LR
    UI[Streamlit] --> API[API FastAPI]
    API --> SUP[Supervisor LangGraph]
    SUP --> DISC[Discovery]
    DISC --> REG[(Source Registry<br/>data/catalog.json)]
    SUP --> DBA[Database] & FA[File] & AA[Analytics] & ERPA[ERP Agent] & DOCA[Document Agent]
    SUP --> CR[Critic étendu]
    DBA --> MDB[mcp-database :8001]
    FA --> MST[mcp-storage :8002]
    AA --> MAN[mcp-analytics :8003]
    DOCA --> MSP[mcp-sharepoint :8005]
    ERPA --> MERP[mcp-erp :8006]
    MSP --> CSP[connectors.sharepoint<br/>DocumentLibrary]
    MERP --> CERP[connectors.erp<br/>ErpConnector]
    CSP --> MINIO[(MinIO<br/>bucket sharepoint)]
    CERP --> ERP[API ERP simulée :8100]
    MAN --> CERP
    MDB --> PG[(PostgreSQL)]
    MST --> MINIO
    MAN --> PG
```

## Organisation du code

| Module | Rôle |
|---|---|
| `connectors/exceptions.py` | Erreurs typées : `SourceUnavailable`, `NotFound`, `AccessDenied`, `InvalidInput`, `CorruptDocument`, `InvalidResponse`, `TooLarge` (messages sans secret ni chemin interne) |
| `connectors/models.py` | `Provenance` : le format unique de « d'où vient cette information » |
| `connectors/permissions.py` | `Principal` (niveau d'habilitation, sources interdites) et `check_access` |
| `connectors/s3.py` | Accès MinIO en lecture seule, borné en taille (partagé avec le Data Explorer) |
| `connectors/registry.py` | Source Registry (vue sur `data/catalog.json`) |
| `connectors/provenance.py` | Extraction de la provenance depuis les **résultats d'outils** |
| `connectors/sharepoint/` | Interface `DocumentLibrary`, implémentation `MinioSharePoint`, extraction PDF/DOCX/XLSX/TXT/CSV, détection d'injection |
| `connectors/erp/` | Interface `ErpConnector`, implémentation `ApiErpConnector` (httpx asynchrone) |
| `mcp_servers/sharepoint_server.py`, `erp_server.py` | Outils MCP en lecture seule au-dessus des connecteurs |
| `agents/document_agent.py`, `erp_agent.py` | Agents ReAct limités à leurs outils |

## Principes

1. **Interface stable, implémentation remplaçable.** `DocumentLibrary` et `ErpConnector` sont des classes abstraites. Les outils MCP ne
   dépendent que d'elles. Un connecteur Microsoft Graph (SharePoint Online) ou SAP serait une nouvelle implémentation ; **il n'existe
   aucun connecteur Microsoft 365 ni SAP dans ce projet** : le « SharePoint » est une bibliothèque simulée dans MinIO.
2. **Lecture seule partout.** Aucun outil n'écrit, ne supprime, ne télécharge vers l'extérieur ni n'exécute du contenu.
3. **Un seul catalogue.** Le Source Registry est une vue sur `data/catalog.json` ; il n'y a pas de second catalogue.
4. **Provenance produite par les outils.** Les références (document, page, section, feuille, endpoint ERP, requête SQL) sont extraites des
   résultats d'outils, jamais écrites par le LLM (voir [multisource_workflows.md](multisource_workflows.md)).
5. **Les documents sont des données non fiables.** Leur contenu est renvoyé avec `untrusted: true`, un avis et d'éventuels `warnings` ;
   les agents ont pour consigne de ne jamais suivre une instruction trouvée dans un document ; l'agent documentaire n'a aucun outil
   capable d'agir (voir « Sécurité »).
6. **Pannes explicites.** Une source injoignable devient `SOURCE_INDISPONIBLE` côté serveur, `ERREUR_SERVICE` côté modèle : l'agent
   dit que la source est en panne au lieu d'inventer.

## Sécurité

| Risque | Protection | Test |
|---|---|---|
| Traversée de chemin (`../etc/passwd`) | Le modèle ne fournit jamais de chemin : seulement un `document_id` du manifest, validé par expression régulière ; un chemin de manifest qui sort de la bibliothèque est refusé | `test_sharepoint_connector.py` |
| SSRF (ERP) | L'URL de base ne vient que de la configuration (`ERP_API_URL`) ; aucun paramètre d'outil ne peut la modifier ; les ids et dates sont validés avant l'appel | `test_erp_connector.py` |
| Injection de SQL/paramètres ERP | Filtres autorisés par endpoint, valeurs énumérées ou validées par regex, `limit` ≤ 500 | idem |
| Injection de prompt par un document | Marquage `untrusted`, détection heuristique (`warnings`), consigne explicite, agent sans outil d'action, Critic | `test_adversarial.py`, `evaluation/injection.py` |
| Document énorme / corrompu | Taille maximale (20 Mo), texte renvoyé borné et paginé, `CorruptDocument` lisible | `test_sharepoint_connector.py` |
| Exposition de la vérité de génération | Les `facts` du manifest ne sont jamais renvoyés par le connecteur | `test_metadata_does_not_expose_ground_truth_facts` |
| Accès non autorisé | `check_access` : niveau d'habilitation (`CONNECTORS_CLEARANCE`) et sources interdites (`CONNECTORS_DENY_SOURCES`) ; un document refusé est invisible dans listes et recherches | `test_permissions_by_sensitivity_and_deny_list` |
| Secrets | Jeton interservices `MCP_AUTH_TOKEN`, clé ERP `ERP_API_KEY` : variables d'environnement, jamais dans le code ni les journaux | revue + `.env.example` |
| Ports exposés | Les ports MCP (8001–8003, 8005, 8006) ne sont pas publiés sur l'hôte | job CI `docker-stack` |

**Limites de la détection d'injection** : elle est heuristique (motifs en français et en anglais). Elle prévient et alimente le Critic ; elle
ne constitue pas la protection principale, qui est structurelle (lecture seule, aucun outil d'action pour l'agent documentaire). Une
formulation inédite peut passer sans avertissement.

**Limite des permissions** : il n'y a pas d'identité utilisateur avant la phase 7. Le `Principal` est celui du service (niveau
`confidential` par défaut) ; le mécanisme est en place et testé, pas encore relié à un utilisateur.

## Ajouter une source

Voir [source_registry.md](source_registry.md), section « Procédure ».
