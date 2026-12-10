# Phase 5 — Agentic RAG : plan (à valider avant toute implémentation)

Statut : **plan seulement**. Rien n'est implémenté, aucun Qdrant ni embedding n'a été ajouté. Les points marqués **DÉCISION** attendent la validation de l'utilisateur.

## 1. Pourquoi (ce que la Phase 4 a montré)

Les documents (186 fichiers : contrats, audits, politiques, fiches, procédures) sont aujourd'hui trouvés par mots-clés, entités et type (`search_documents`, `find_documents_by_entity`). Cela suffit quand la question cite un identifiant (`SUP-000`, `REF-0002`), mais échoue ou coûte cher quand :
- la question est formulée sans identifiant (« quelle est la règle pour les substitutions de composants ? ») ;
- la réponse est dispersée dans un long document (le budget de contexte est de 8 000 tokens/min : lire sans cibler est impossible) ;
- plusieurs documents se contredisent ou se succèdent (versions).
L'Agentic RAG vise la **récupération sémantique de passages**, avec une boucle de recherche pilotée par l'agent, **sans remplacer** les connecteurs, le Source Registry, la provenance ni le Critic.

## 2. Périmètre

Inclus : indexation des documents du connecteur SharePoint en passages (chunks) avec métadonnées ; recherche sémantique (+ lexicale) ; agent qui reformule, récupère, juge la pertinence, relance si insuffisant, cite ; évaluation de la récupération sans LLM.
Exclus : nouvelles sources, refonte du Supervisor/Critic, SQL/ERP (restent déterministes), changement de modèle, tout service payant sans accord.

## 3. Architecture proposée

```
documents (MinIO `sharepoint`, manifest) ──> ingestion hors ligne : extraction (connecteur existant) → découpage → embeddings → index
                                                                                         │
agent RAG (outil MCP `rag_*`) ──> recherche hybride (vecteur + mots-clés) ──> passages + provenance (document_id, version, page/section, chunk_id)
        └─ boucle : reformuler → récupérer → noter → (relancer | répondre | refuser) ; plafond d'étapes
```
- Nouveau serveur MCP `rag` (6ᵉ serveur, même socle : Streamable HTTP, jeton Bearer, ports internes) exposant 3 outils en lecture seule : `rag_search(query, filters, k)`, `rag_get_chunk(chunk_id)`, `rag_neighbors(chunk_id)`. Les permissions `Principal` et la sensibilité des documents sont appliquées **à la récupération**, pas seulement à l'affichage.
- Ingestion réutilisant `connectors/sharepoint/extract.py` ; passages 300–500 tokens avec chevauchement, découpage par section quand elle existe ; métadonnées = celles du manifest (type, entités, validité, version) afin de filtrer **avant** la recherche vectorielle (contrat valide à une date, fournisseur donné).
- Provenance au niveau du passage (extension de `Provenance` : `chunk_id`, offsets) ; le Critic existant continue de vérifier citations, pages et chiffres sur le texte récupéré ; les documents restent des **données non fiables** (même détection d'injection, même agent sans outil d'action).
- Intégration : une collection documentaire devient interrogeable par `rag_*` en plus des outils actuels ; Discovery/Supervisor inchangés dans leur principe (le Document Agent choisit l'outil).

## 4. DÉCISIONS à valider

| # | Décision | Option recommandée | Alternatives |
|---|---|---|---|
| D1 | Modèle d'embeddings | **local**, multilingue (famille `multilingual-e5-small`/`bge-m3`), exécuté dans le conteneur d'ingestion : gratuit, données non envoyées à un tiers | API payante (coût et confidentialité à valider) |
| D2 | Base vectorielle | **Qdrant** en conteneur Compose (volume dédié, filtres de métadonnées natifs, déjà envisagé dans la feuille de route) | pgvector (PostgreSQL existant, moins de composants), index en fichier |
| D3 | Recherche | **hybride** vecteur + BM25/mots-clés (les identifiants `SUP-…` se retrouvent mal par vecteur seul) | vecteur seul |
| D4 | Rapport avec `search_documents` | **extension** : on garde les outils actuels, `rag_*` s'y ajoute | remplacement |
| D5 | Boucle agentique | plafond de 3 récupérations, jugement de pertinence **déterministe d'abord** (score, couverture des entités demandées) puis LLM seulement en cas de doute | boucle entièrement pilotée par le LLM |
| D6 | Budget LLM | évaluation de la récupération **sans LLM** ; LLM limité à un petit jeu de bout en bout, avec le modèle actuel | campagnes complètes |
| D7 | Ordre avec la Phase 6 | Phase 5 d'abord, comme prévu ; les défauts de planification (§15 du rapport) peuvent peser sur l'agent RAG | inverser |

## 5. Étapes (chacune testée avant la suivante, commits séparés)

1. **Conception des données de test (sans LLM)** : jeu de questions → passages attendus, calculé depuis le manifest (`facts`), indépendant du LLM.
2. **Ingestion** : découpage + métadonnées + embeddings + index ; reproductible (seed, versions épinglées), idempotente, sans toucher aux volumes existants (nouveau volume).
3. **Serveur MCP `rag`** + client + registre (variables `MCP_RAG_URL`, tests de transport, de pannes et de sécurité, comme les 5 autres serveurs) ; Docker Compose + CI.
4. **Évaluation de la récupération (sans LLM)** : recall@k, MRR, précision du filtrage par validité/entité, taux de passages cités vérifiables ; comparaison avec `search_documents` actuel sur le même jeu.
5. **Agent RAG** (boucle bornée) intégré au Document Agent ; provenance au passage ; vérification Critic.
6. **Sécurité** : injection dans les passages, contrôle d'accès à la récupération, limites de taille, aucun chemin fourni par le modèle.
7. **Évaluation de bout en bout** (petit jeu, LLM), documentation, rapport de validation Phase 5 avec statuts « technique » et « fonctionnel » séparés.

## 6. Critères d'acceptation

- L'index se reconstruit à l'identique depuis les documents ; aucune donnée existante modifiée ou supprimée.
- La récupération dépasse la recherche actuelle sur les questions **sans identifiant**, et ne la dégrade pas sur celles **avec identifiant** (mesuré sans LLM).
- Toute réponse documentaire cite des passages vérifiables (document, version, page/section, `chunk_id`) ; la validation numérique bloquante et la vérification des citations restent actives.
- Les 6 serveurs MCP sont sains en Docker ; smoke et tests déterministes ajoutés ; ruff propre ; CI à jour.
- Les résultats LLM, mesurés avec le modèle actuel, sont rapportés tels quels (pas de critère modifié).

## 7. Risques

| Risque | Parade |
|---|---|
| Embeddings locaux lourds dans l'image | ingestion hors ligne dans un conteneur dédié ; modèle petit ; mesure de taille avant adoption |
| Passages hors contexte ou contrats expirés remontés | filtres de validité/entité avant la recherche ; métadonnées dans chaque passage |
| Contenu hostile dans les passages | mêmes protections que Phase 4 + tests d'injection au niveau passage |
| Quota LLM insuffisant | évaluation de récupération sans LLM ; bout en bout limité (D6) |
| Dérive entre index et documents | empreinte (hash) des documents indexés, vérifiée au démarrage et en CI |

## 8. Prérequis non bloquants

Aucun dépendant de la Phase 4 n'est bloquant. Les réserves de la Phase 4 (§15–16 du rapport de validation) restent ouvertes et sont suivies en Phases 6 et 8.
