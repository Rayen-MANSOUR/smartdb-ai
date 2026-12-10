# Rapport de migration vers l'architecture MCP distribuée

Phase 3 de SmartDB AI V2 · branche `develop/v2-production` · modèle `groq/openai/gpt-oss-120b` · données NovaTel `small` (graine 42).

## Ce qui a changé

| Avant | Après |
|---|---|
| Serveurs MCP importés dans le processus de l'API | 3 serveurs indépendants (`mcp-database`, `mcp-storage`, `mcp-analytics`), un conteneur chacun |
| Les agents importent `mcp_servers.*` | Les agents passent par `mcp_clients` (registre, sessions, timeouts, retries, reconnexion) |
| Le backend détient les identifiants PostgreSQL et MinIO | Le backend n'en a plus ; seuls les serveurs MCP (et le Data Explorer) en ont |
| Aucune authentification entre composants | Jeton Bearer interservices (`MCP_AUTH_TOKEN`) |
| Pas de log d'appel d'outil | Un log JSON par appel, côté client et serveur, relié par `request_id` |
| Panne d'une source : message d'erreur brut renvoyé au modèle, qui réessayait (jusqu'à 8 appels, 78 s) | `SOURCE_INDISPONIBLE` : un appel, réponse claire en 6 à 11 s |

Le comportement des agents (prompts, routage, boucle ReAct, Critic, formats de l'API) est inchangé. `MCP_TRANSPORT=local` (défaut) conserve l'exécution en mémoire : les 201 tests historiques passent sans modification.

## Non-régression : benchmark de 21 questions

Même modèle, mêmes données, mêmes questions, mêmes critères. Une seule exécution de chaque (le LLM n'est pas déterministe).

| Mesure | Avant (`v2-small`, code 479fce5) | Après (`v2-small-mcp-http`, code ca24a1c) | Écart |
|---|---|---|---|
| Answer Accuracy | 21/21 (100 %) | 21/21 (100 %) | = |
| Routing Accuracy | 20/21 (cross-05) | 20/21 (cross-05) | = |
| Tool Success Rate | non mesuré | 97,1 % (33/34) | — |
| Appels d'outils moyens | 1,7 | 1,6 | -0,1 |
| Taux d'erreur d'exécution | 0 % | 0 % | = |
| Critic : réponses signalées | 0 | 0 | = |
| Latence moyenne | 16,4 s | 19,0 s | +2,6 s |
| Latence P50 | 14,5 s | 19,4 s | +4,9 s |
| Latence P95 | 30,9 s | 30,9 s | = |

Par catégorie, durée moyenne : database 14,8 → 15,8 s · file 19,6 → 21,2 s · cross 22,2 → 26,5 s · hors périmètre 5,7 → 11,5 s.

Fichiers : `evaluation/results/groq__openai-gpt-oss-120b__v2-small.json` (avant, conservé) et `…__v2-small-mcp-http.json` (après) ; rapports dans `docs/benchmarks/`.

### Analyse

- **Aucune régression de qualité** : mêmes réponses correctes, même routage, même seule question mal routée (cross-05, présente avant la migration).
- **Le seul appel d'outil en erreur** (1 sur 34, question cross-04) n'est pas une panne : les trois serveurs étaient sains pendant tout le run et la question a abouti (réponse correcte, 2 appels). Il s'agit d'une erreur renvoyée par un outil, sans doute une requête du modèle corrigée ensuite ; la cause exacte n'a pas été conservée dans les résultats (seul le statut l'est).
- **La latence plus haute n'est pas attribuable au transport MCP.** Les 3 questions hors périmètre n'appellent aucun outil MCP (le Discovery Agent conclut qu'aucune source ne correspond) ; elles ont pourtant pris 5,8 s de plus en moyenne (5,7 → 11,5 s). Cet écart vient de la latence de l'API du fournisseur LLM, variable selon l'heure et la charge. Le surcoût réel du transport, mesuré sans LLM, est de quelques millisecondes (ci-dessous). Avec 1,6 appel d'outil par question, il pèse moins de 10 ms sur ~19 s.
- Les moyennes sur 21 questions et un seul passage ont une incertitude de plusieurs secondes : P50 et P95 sont indicatifs.

### Surcoût du transport (sans LLM)

`docs/benchmarks/mcp_transport_overhead.md` · 50 appels par outil, serveurs MCP en processus séparés (HTTP sur la boucle locale).

| Appel | local moy. | http moy. | surcoût | http P95 |
|---|---|---|---|---|
| `SELECT count(*)` sur `orders` | 25,6 ms | 26,1 ms | +0,5 ms | 43,2 ms |
| SUM sur un fichier MinIO | 78,6 ms | 78,8 ms | +0,2 ms | 90,6 ms |
| JOIN fichier + table PostgreSQL | 102,8 ms | 107,8 ms | +5,1 ms | 139,1 ms |

Le **premier appel** vers un serveur coûte 0,7 à 1,2 s de plus (ouverture de la session, handshake) ; les suivants réutilisent la session. Le serveur à session réutilisée est donc le bon choix : sans pool, chaque question paierait ce coût par agent.

## Pannes testées

Sur la pile Docker (échelle `tiny`, projet `smartdbtest`) avec une vraie question posée à `/ask` :

| Scénario | Résultat observé |
|---|---|
| `mcp-database` arrêté | réponse « Je ne peux pas répondre : le serveur MCP « database » est indisponible. » en 12,9 s, sans appel au LLM |
| `mcp-database` redémarré | question suivante réussie sans intervention (2,2 s) |
| PostgreSQL arrêté | 1 appel d'outil, réponse « la base PostgreSQL n'est pas joignable… » en 6,4 s (avant correction : 6 appels, 28,5 s) |
| MinIO arrêté | 1 appel d'outil, réponse « MinIO ne répond pas… » en 10,7 s (avant correction : 8 appels, 78 s, « limite d'itérations ») |
| Retour à la normale | réponses correctes (2,5 s) |

Les autres cas (timeout d'outil, redémarrage pendant une requête, jeton invalide, paramètres invalides, réponse MCP invalide, concurrence) sont couverts par `tests/mcp/` (voir ci-dessous).

## Tests

- `tests/mcp/` : 58 tests. Unitaires sans réseau (configuration, registre, collisions de noms, boucles asyncio) ; intégration contre de vrais serveurs MCP Streamable HTTP (découverte, appels, jeton, timeout non rejoué, redémarrage, serveur arrêté puis relancé, 36 appels concurrents, réponse MCP invalide, propagation de `request_id`, absence du jeton dans les logs) ; sécurité SQL distante (10 requêtes destructives refusées pour la base, 5 pour le stockage, 3 pour l'analytique) ; pannes PostgreSQL et MinIO.
- `python -m mcp_clients.smoke` : contrôle de bout en bout sans LLM (exécuté dans le conteneur backend : tout OK).
- Suite complète : 292 réussis, 13 ignorés (tests qui appellent le LLM), 0 échec ; `ruff check .` sans erreur.

## Décisions techniques

| Décision | Justification |
|---|---|
| Streamable HTTP sans état | tous les outils sont sans état ; un serveur redémarré ne casse pas la session suivante |
| Sessions réutilisées et liées à la boucle asyncio | évite 0,7–1,2 s de handshake par appel ; recréées si la boucle change |
| Retry uniquement sur erreurs réseau, jamais sur timeout d'outil | un outil expiré a pu s'exécuter ; tous les outils étant en lecture, le retry réseau est sans risque |
| `SOURCE_INDISPONIBLE` côté serveur | seul le serveur sait que PostgreSQL ou MinIO est tombé ; le client distingue ainsi « requête fautive » (le modèle corrige) de « source en panne » (le modèle doit s'arrêter) |
| Mode local conservé | tests rapides sans réseau ; comparaison avant/après possible |
| Jeton partagé (pas mTLS) | suffisant pour la démonstration ; limites documentées |
| `data/catalog_reader.py` | l'API et le Discovery Agent ne dépendent plus d'un serveur MCP pour lire le catalogue |
| Benchmark : la vérité reste calculée en local | l'oracle des réponses attendues ne dépend pas du transport testé |

## Limites et points non vérifiés

- **Le benchmark « après » a été exécuté avec les trois serveurs en processus locaux** (HTTP sur `127.0.0.1`), pas dans les conteneurs : le réseau Docker ajoute un saut supplémentaire non mesuré. Les conteneurs ont été validés par questions réelles, pannes et `smoke`, mais pas par un second benchmark complet (quota LLM gratuit).
- Le code évalué est `ca24a1c` plus des modifications non commitées au moment du run (instrumentation du benchmark et documentation) ; elles ne touchent ni les agents ni les serveurs.
- Un seul passage par configuration : pas d'intervalle de confiance.
- **La CI GitHub (job `docker-stack` et étape des serveurs hors Docker) n'a pas encore été exécutée** : elle n'est validée que syntaxiquement (YAML) et par les mêmes commandes lancées à la main.
- Jeton partagé et trafic non chiffré sur le réseau interne ; pas de limitation de débit par client.
- Les ports MCP ne sont pas publiés ; pour les déboguer depuis l'hôte, passer par `docker compose exec`.
- Langfuse n'est pas intégré : les logs JSON portent les champs nécessaires (phase 6).
- SharePoint, ERP et RAG ne sont pas exposés en MCP (hors périmètre de cette phase).
