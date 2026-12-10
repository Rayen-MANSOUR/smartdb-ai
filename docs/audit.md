# Audit de la V1 de SmartDB-AI (phase 0)

Audit réalisé le 2026-12-07 sur la branche `develop/v2-production`. Il couvre le code, les tests, la qualité mesurée par le benchmark et les corrections apportées avant d'engager la V2. Le détail de l'audit des **données** est dans [data_audit.md](data_audit.md).

## 1. Périmètre audité

Infrastructure (PostgreSQL, MinIO, Docker Compose), serveurs MCP (base, stockage, analytique), passerelle LLM, agents (ReAct, Discovery, Database, File, Analytics, Supervisor, Critic), API FastAPI, interface Streamlit, évaluation, CI.

## 2. Problèmes identifiés et corrections

| # | Problème | Gravité | Correction | Preuve |
|---|---|---|---|---|
| 1 | `httpx` et `pydantic` utilisés mais non déclarés (`httpx` seulement en dépendance de développement) | Moyenne : installation propre cassée | Déclarés comme dépendances d'exécution | `pyproject.toml` |
| 2 | Générateur de données avec URL `localhost` codée en dur | Moyenne : inutilisable dans Docker | `POSTGRES_URL` avec repli sur l'ancienne valeur | commit `3d0b4ac` |
| 3 | Résultats du benchmark écrasés d'un modèle à l'autre | Haute : comparaisons impossibles | Un fichier de résultats et un rapport par modèle (et par version de données), tableau comparatif | `evaluation/results/`, `docs/benchmark_results.md` |
| 4 | Routage : une jointure entre deux tables PostgreSQL partait vers l'Analytics Agent | Moyenne : détour inutile et plus fragile | Les jointures PostgreSQL seules reviennent au Database Agent ; l'Analytics Agent garde les croisements avec un fichier | 2 tests ajoutés |
| 5 | 14 remarques de style (ruff) et configuration extérieure au dépôt | Faible | Configuration dans `pyproject.toml`, `raise ... from`, `zip(strict=True)` | `uvx ruff check .` vert |
| 6 | Fins de ligne incohérentes (Windows/Linux) | Faible | `.gitattributes` (LF) | `.gitattributes` |
| 7 | CI jamais vérifiée sur GitHub (dépôt privé) | Moyenne | Mise à jour pour NovaTel (voir §5) ; **à vérifier dans l'onglet Actions** | `.github/workflows/ci.yml` |
| 8 | **Critic et benchmark lisaient « 0,942 » comme 942** (virgule décimale prise pour un séparateur de milliers) | Haute : faux avertissements et verdicts faux sur toute réponse décimale en français | Un groupe de milliers ne commence jamais par 0 ; 2 tests de régression ; verdicts historiques recalculés sans LLM (`--rescore`) | `agents/critic_agent.py` |
| 9 | **Analytics MCP échouait au-delà de 9 999,99** : les `NUMERIC` PostgreSQL arrivent en `Decimal` et DuckDB en déduisait `DECIMAL(6,2)` | Haute : latent en V1, révélé par les données NovaTel (prix élevés) | Conversion en nombres décimaux au chargement ; test qui échoue sans le correctif | `mcp_servers/analytics_server.py` |

Les points 8 et 9 ont été trouvés **par les mesures** (benchmark et changement de données), pas par la relecture du code. Ils illustrent la valeur du benchmark et des données plus réalistes.

## 3. Référence V1 (benchmark de départ)

21 questions (8 base de données, 5 fichiers, 5 croisements, 3 hors périmètre), modèle `openai/gpt-oss-120b` sur Groq, données synthétiques V1.

| Mesure | Résultat |
|---|---|
| Précision brute (au moment du run) | 19/21 (90 %) |
| **Précision après correction de la mesure (point 8)** | **20/21 (95 %)** |
| Routage vers le bon agent | 20/21 |
| Erreurs d'exécution | 0 |
| Durée moyenne | 15,6 s par question, 2,0 appels d'outils |

Catégories : base de données 8/8, fichiers 5/5, hors périmètre 3/3, croisements 4/5.

Le seul échec restant, **cross-03** (produits Routeur avec un stock de sécurité supérieur à 30), est une vraie limite du système : « Limite d'itérations atteinte sans réponse » après 50 s. Il sera traité avec l'agent planificateur (phase 4).

Réserve de méthode : les 6 premières questions ont été évaluées avant la correction du routage (point 4), les 15 autres après. Aucune question du jeu ne dépend de ce routage. Le jeu est petit (21 questions) : un écart d'une question correspond à 5 points de pourcentage, donc il ne permet pas de conclure finement. Le benchmark V2 de 150 questions est prévu (phase 8).

## 4. Tests

| | Avant phase 0 | Fin de la phase 1 |
|---|---|---|
| Tests automatiques | 98 réussis, 13 ignorés | 201 réussis, 13 ignorés |
| Ruff | 14 remarques | 0 |

Les 13 tests ignorés sont ceux qui appellent le LLM (désactivés sans `RUN_LLM_TESTS=1`) pour ne pas consommer le quota Groq et rester déterministes en CI.

## 5. Intégration continue

Le workflow `.github/workflows/ci.yml` démarre PostgreSQL et MinIO, applique les migrations SQL, génère les données NovaTel à l'échelle `small` (graine 42), charge PostgreSQL et MinIO, vérifie que `data/catalog.json` versionné est à jour, lance ruff puis les tests. Il se déclenche sur `master` et sur `develop/**`.

**Non vérifié** : je n'ai pas accès à l'onglet Actions (dépôt privé). La mise à jour est cohérente avec ce que j'exécute en local, mais seule une exécution sur GitHub le confirmera. Cause possible d'échec à surveiller : l'étape « catalogue à jour » compare le catalogue régénéré à celui versionné.

## 6. Limites connues de la V1 (non traitées en phase 0)

- Quota gratuit de Groq (8 000 tokens/minute, 200 000 par jour et par modèle) : les benchmarks sont lents et parfois interrompus.
- Pas de mémoire de conversation, pas d'authentification sur l'API.
- Le catalogue entier est envoyé au LLM : acceptable jusqu'à une quarantaine de sources (phase 4).
- Limite de 20 Mo par fichier pour le Storage MCP.
- Identifiants de développement en clair dans les scripts et la configuration Docker (`minioadmin`, `agent_ro_pw`, `dev-erp-key`).

## 7. Décision

Aucun problème bloquant : la phase 0 est close et la V2 peut se construire sur cette base. Les deux défauts les plus sérieux (virgule décimale, `Decimal`) sont corrigés et couverts par des tests de régression.
