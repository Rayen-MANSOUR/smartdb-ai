# Workflows multisources

## Cinq agents, un routage déterministe

Discovery (LLM) choisit des sources dans le Source Registry. Le Supervisor route ensuite **sans LLM** d'après le type de stockage de ces sources.

| Sources choisies | Agent(s) | Exécution |
|---|---|---|
| tables PostgreSQL seules | Database | — |
| fichiers seuls | File | — |
| ERP seul | ERP | — |
| documents seuls | Document | — |
| ≥ 2 sources de données + clé de jointure + (fichier ou ERP) | Analytics (`cross_query`, DuckDB) | un seul agent |
| données de types différents, sans clé de jointure | agents concernés | **en parallèle** |
| données **et** documents liés par une clé | agents de données, puis Document | **séquentiel** (étape 2 avec identifiants) |
| données **et** documents sans lien | agents de données + Document | **en parallèle** |

```mermaid
flowchart TD
    Q[Question] --> D[Discovery<br/>Source Registry]
    D -->|plan : sources + clés| R{route}
    R -->|1 type| ONE[Database / File / ERP / Document]
    R -->|sources ≥2 + clé + fichier/ERP| AN[Analytics]
    R -->|types indépendants| PAR[agents en parallèle]
    R -->|données + documents liés| S1[Étape 1 : agents de données]
    S1 -->|identifiants SUP-…, REF-…, CTR-…<br/>extraits des réponses| S2[Étape 2 : Document Agent]
    ONE & AN & PAR & S2 --> F[followup : barrière]
    F --> SY[Synthèse<br/>1 agent : réponse directe ; sinon fusion LLM]
    SY --> C[Critic étendu]
    C --> OUT[Réponse + références + verdict + avertissements]
```

### Passage d'identifiants entre étapes

Quand les documents dépendent des données (ex. « fournisseurs en retard **et** clauses de leur contrat »), l'étape 2 reçoit les identifiants
trouvés à l'étape 1. Ils sont extraits **mécaniquement** (expressions régulières `SUP-…`, `REF-…`, `CTR-…`, `FAM-…`) des *réponses* des agents de
données, dans l'ordre d'apparition, dédoublonnés, plafonnés à 15. Le LLM n'est pas impliqué : il ne peut ni en inventer ni en perdre.

## Provenance commune

Format unique (`connectors/models.py::Provenance`) : `source_type` (postgres, datalake, sharepoint, erp, analytics), `source_id`, `tool`,
`document_id`, `title`, `path`, `page` / `section` / `sheet`, `table`, `query`, `endpoint`, `entity_ids`, `version`.

- Les outils SharePoint et ERP **produisent** le bloc `provenance` dans leur résultat. Pour les anciens outils (`db_`, `storage_`, `analytics_`),
  `connectors/provenance.py` le **déduit** de l'outil et de ses arguments (tables d'un `SELECT` via analyse du `FROM`/`JOIN`).
- Elle est extraite du résultat **complet**, avant la troncature à 6000 caractères.
- Une recherche qui renvoie dix documents ne les cite pas tous : les documents seulement *repérés* ne deviennent références que si la
  réponse les cite (par identifiant ou titre).
- L'API `/ask` ajoute `references` (**additif** : un ancien client l'ignore ; l'ancienne forme de réponse est inchangée).

## Critic étendu (`agents/critic_agent.py::verify`)

Déterministe, sans LLM. Pour chaque réponse :

| Contrôle | Signale |
|---|---|
| Chiffres (existant) | nombres absents des résultats d'outils |
| Identifiants | `SUP-…`, `REF-…`, `PO-…`, `CTR-…` cités mais absents des résultats d'outils **et** de la question |
| Documents | `DOC-…` cités qui n'ont jamais été renvoyés par un outil |
| Pages | « DOC-… p. 4 » alors que seules d'autres pages ont été lues |
| Citations | texte entre guillemets absent des documents lus (comparaison tolérante : casse, ponctuation, markdown, « 10 000 » = « 10000 ») |
| Limites | passage tronqué, résultat ERP partiel (`next_offset`), instruction suspecte ignorée, source en panne, document hors validité |

`ok` est faux si un chiffre, un identifiant, un document, une page ou une citation n'est pas retrouvé ; les `warnings` n'invalident pas la
réponse mais sont affichés. **Observé vs interprété** : le Critic ne peut pas juger une interprétation ; la consigne de synthèse impose de
distinguer ce que dit un document de ce qu'on en déduit, et l'interface montre les extraits cités pour que l'utilisateur puisse vérifier.

**Limites du Critic** : il ne comprend pas le sens (une citation exacte mais hors contexte passe) ; il compare des chaînes, pas des idées ; il
ne vérifie pas qu'un calcul est le bon, seulement que les nombres viennent d'un outil.

## Exemples

| Question | Sources | Agents | Exécution |
|---|---|---|---|
| « Quel est le MTBF de REF-0002 ? » | `docs_datasheets` | Document | simple |
| « Combien de commandes ERP ont ≥ 15 jours de retard ? » | `erp_purchase_orders` | ERP | simple |
| « Commandes ERP en retard × fournisseurs PostgreSQL » | `erp_purchase_orders`, `pg_suppliers` | Analytics | jointure déterministe |
| « Substitution documentée de REF-0009 et son stock » | `docs_substitution_procedures`, `pg_inventory` | Database puis Document | séquentiel |
| « Note d'audit, retards ERP et pays de SUP-000 » | `docs_audits`, `erp_purchase_orders`, `pg_suppliers` | trois sources | parallèle / jointure |
