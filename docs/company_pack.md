# Pack d'entreprise

Un **pack** regroupe ce qui rend la plateforme dépendante d'un métier : identifiants, glossaire, métriques, indices de sources,
catalogue de sources, date de référence. Il remplace des valeurs qui étaient codées en dur dans les agents. Il ne contient ni
données ni connecteurs : voir [Limites actuelles](#limites-actuelles).

- `companies/novatel/` : pack de référence (télécoms fictive).
- `companies/acme_rh/` : pack de démonstration (RH). Son catalogue décrit des sources **sans données** ; il sert à prouver que les prompts
  et le Critic ne dépendent plus de NovaTel (`tests/company/test_portability.py`).

## Sélection du pack

Variable d'environnement `COMPANY_PROFILE` : un identifiant (`companies/<id>/company.yaml`) ou le chemin d'un fichier YAML. Sans valeur :
`novatel`. Docker Compose la transmet au backend et aux serveurs MCP : définissez-la dans `.env` (ligne `COMPANY_PROFILE=acme_rh`) ou dans
l'environnement avant `docker compose up`. Le pack est chargé une fois par processus, à l'import des agents : il faut redémarrer pour
en changer.

Un chemin relatif (`catalog`, `corpus_audit`) est cherché d'abord à côté du YAML, puis à la racine du dépôt.

## Champs de `company.yaml`

| Champ | Défaut | Rôle réel dans le code |
|---|---|---|
| `id`, `name` | obligatoires | `name` remplace `<<COMPANY>>` dans les prompts. |
| `description` | vide | Affichée par `company show`. |
| `language` | `fr` | **Informatif** : aucun agent ne le lit, les prompts sont en français. |
| `reference_date` | aucune | « Aujourd'hui » des données (AAAA-MM-JJ). Sinon : `as_of` le plus récent du catalogue. `REFERENCE_DATE` (variable d'environnement) l'emporte sur les deux. |
| `catalog` | `data/catalog.json` | Catalogue de sources lu par Discovery, le Source Registry et les serveurs MCP (`data/catalog_reader.py`). |
| `database_hint` | vide | Remplace `<<DB_HINT>>` : utilisé par le prompt de l'agent ReAct (tables PostgreSQL). |
| `datalake_hint` | vide | Remplace `<<LAKE_HINT>>` : utilisé par le prompt de l'agent ReAct (fichiers du datalake). |
| `entities` | liste vide | Types d'identifiants métier, voir ci-dessous. |
| `glossary` | liste vide | `name` + `definition` : termes métier. |
| `metrics` | liste vide | `name`, `definition`, `source` (facultative), `unit` (facultative). |
| `join_keys` | liste vide | Clés de jointure usuelles : remplace `<<JOIN_KEYS>>` dans le prompt de l'agent d'analyse. |
| `knowledge_strategy` | `auto` | `auto`, `metadata`, `direct` ou `rag`. **Informatif** : aucun agent ne la lit encore. |
| `corpus_audit` | aucun | Chemin du JSON produit par `rag/audit.py`, pour `knowledge.strategy` et `company check`. |
| `demo_questions` | liste vide | Questions par défaut des commandes `python -m agents.<agent>` (rang 0 : base de données et superviseur, 1 : analyse, 2 : fichiers, 3 : documents, 4 : ERP, 5 : découverte, 6 : agent ReAct ; au-delà de la liste, la première question). |

### Entités

```yaml
entities:
  - name: employee            # identifiant unique dans le pack
    label: salarié            # vocabulaire des prompts
    pattern: 'EMP-\d{4}'      # regex Python, validée au chargement
    example: EMP-0001         # doit correspondre en entier au motif (contrôlé par `check`)
    verify: true              # le Critic vérifie que l'identifiant cité figure dans un résultat d'outil
    handoff: true             # le Supervisor le transmet à l'agent documentaire quand les documents dépendent des données
```

Les regex sont assemblées dans l'ordre du fichier (`entity_regex()`), entourées de `\b`. `label` et `example` alimentent
`<<ENTITY_EXAMPLES>>` (agent documentaire) et `<<ID_EXAMPLES>>` (agent ERP).

### Jetons de prompt

`CompanyProfile.render()` remplace : `<<COMPANY>>` (tous les agents), `<<DB_HINT>>` et `<<LAKE_HINT>>` (agent ReAct),
`<<ENTITY_EXAMPLES>>` (agent documentaire), `<<ID_EXAMPLES>>` (agent ERP), `<<JOIN_KEYS>>` (agent d'analyse).
Le glossaire et les métriques (`semantic_block()`) sont ajoutés au message système de Discovery et à la question envoyée aux agents
database, analytics, document et ERP (pas à l'agent fichiers).

## Format du catalogue

Liste JSON de sources. Champs obligatoires (Source Registry) : `source_id`, `type`, `storage`, `location`, `domain`, `description`,
`mcp_server`. Utiles : `name`, `columns`, `join_keys`, `queryable`, `as_of`, `capabilities`, `owner`, `sensitivity`.

| `storage` | `mcp_server` | Agent | Convention |
|---|---|---|---|
| `postgres` | `database` | Database | `source_id` = `pg_<table>` : le routage retire le préfixe `pg_` pour obtenir le nom de la table |
| `minio` | `storage` | File | fichier CSV / Excel / Parquet du datalake |
| `erp` | `erp` | ERP | jeux de données de l'API ERP |
| `sharepoint` | `sharepoint` | Document | collection de documents |

Un exemple minimal complet : [companies/acme_rh/catalog.json](../companies/acme_rh/catalog.json).

## Ajouter une entreprise

1. **Données et services** : elles doivent exister dans PostgreSQL, MinIO, l'ERP ou la bibliothèque de documents. Le pack ne les crée pas.
2. **Catalogue** : écrire `catalog.json` au format ci-dessus.
3. **Squelette** :
   `uv run python -m company draft chemin/catalog.json --id mon_entreprise --out companies/mon_entreprise/company.yaml`
4. **Compléter** : `description`, `entities` (motif + exemple), `glossary`, `metrics`, `demo_questions`, hints de sources.
   N'écrire que des définitions que l'entreprise a réellement validées : elles sont injectées telles quelles dans les prompts.
5. **Contrôler** : `uv run python -m company check mon_entreprise` jusqu'à zéro erreur ; lire les avertissements.
   `uv run python -m company show mon_entreprise` affiche les regex obtenues.
6. **Documents** (si l'entreprise en a) : `uv run python -m rag.audit --json`, puis renseigner `corpus_audit` et lancer
   `uv run python -m knowledge.strategy mon_entreprise`. Attention : `rag.audit --json` écrit toujours dans
   `docs/benchmarks/rag/corpus_audit.json` (chemin NovaTel) ; copiez le résultat vers le dossier du pack.
7. **Démarrer** : `COMPANY_PROFILE=mon_entreprise` (ou le chemin du YAML) dans `.env` ou dans l'environnement.
8. **Tester** : adapter `tests/company/test_portability.py` (il ne vérifie aujourd'hui que `acme_rh`).

## Contrôles de `company check`

- **Erreurs** (code de sortie 1) : catalogue illisible ; métrique dont la `source` n'est ni un `source_id`, ni un `name`, ni un `storage` du
  catalogue ; exemple d'entité qui ne correspond pas en entier à son motif ; noms d'entités en double. Un motif invalide est refusé
  dès le chargement du pack.
- **Avertissements** : clé de `join_keys` absente des `columns` et `join_keys` du catalogue ; aucune entité ; ni glossaire ni métrique ;
  ni `reference_date` ni `as_of` dans le catalogue ; audit du corpus inutilisable.
- **Information** : stratégie documentaire retenue et ses raisons.

## Stratégie de connaissance

`knowledge.strategy` calcule, d'après l'audit du corpus :

- `direct` si le corpus entier tient dans `KNOWLEDGE_DIRECT_MAX_TOKENS` (6000 par défaut) ;
- `rag` si plus de `KNOWLEDGE_MAX_DOCUMENTS` documents (2000), ou une médiane au-dessus de `KNOWLEDGE_MAX_MEDIAN_TOKENS` (1000), ou si
  moins de `KNOWLEDGE_MIN_ENTITY_RATIO` (0,5) des documents portent des entités (critère ignoré si l'audit ne compte pas les entités) ;
- `metadata` sinon.

Une stratégie imposée par `knowledge_strategy` est respectée. Seules `direct` et `metadata` sont considérées comme branchées : `rag`
se replie sur `metadata`, en le disant. Pour NovaTel : 186 documents, médiane de 134 tokens, soit `metadata`.

## Limites actuelles

- **Le pack ne crée pas de données.** Le générateur, le chargement et le service `seed` (`data/novatel`) sont propres à NovaTel ;
  la base PostgreSQL du compose s'appelle `telecom`. `acme_rh` n'a pas de données.
- **Le RAG n'est pas branché** aux agents (voir [phase5_report.md](phase5_report.md)). `knowledge_strategy` et `corpus_audit` ne servent
  qu'à `company check` et à `knowledge.strategy` : aucun agent ne change de comportement selon la stratégie.
- **Vocabulaire des connecteurs conservé** : le connecteur et l'agent ERP parlent d'achats (fournisseur, commande, livraison, facture) ;
  les prompts de Discovery et de l'agent documentaire citent des types de documents (contrats, audits, politiques, fiches techniques).
  Un ERP d'un autre domaine demande un autre connecteur.
- **Descriptions d'outils MCP** : certaines citent encore des exemples NovaTel (`SUP-001`, `CTR-…`, `REF-…` dans `mcp_servers/erp_server.py`
  et `mcp_servers/sharepoint_server.py`). Le LLM les lit.
- **Identifiants de documents** : le Critic reconnaît toujours le format `DOC-…` de la bibliothèque simulée (motif fixe dans
  `agents/critic_agent.py`), et la bibliothèque SharePoint est lue depuis un `manifest.json` produit par le générateur NovaTel.
- **Langue** : `language` n'est pas utilisé ; les prompts et les messages sont en français.
- **Évaluation** : le jeu de questions, le benchmark et les audits de `evaluation/` et `docs/benchmarks/` sont ceux de NovaTel.
- **Pas d'authentification** sur l'API ni l'interface, quel que soit le pack.
