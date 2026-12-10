# Rapport d'intégration multisource (Phase 4)

Période : décembre 2026 · branche `develop/v2-production` · 15 commits de `6ea2b89` à la fin de la phase (79 fichiers, +4 600 lignes).
**Toutes les données sont fictives. Le « SharePoint » est une bibliothèque simulée dans MinIO et l'« ERP » une API simulée du projet : aucune
intégration Microsoft 365, SAP ou autre système réel n'existe.**

## 1. Ce qui a été construit

| Élément | Où |
|---|---|
| Couche de connecteurs (erreurs typées, provenance, permissions, accès S3 partagé) | `connectors/` |
| Source Registry (vue sur `data/catalog.json`, 37 sources) | `connectors/registry.py`, `data/novatel/catalog.py` |
| Connecteur SharePoint simulé (PDF, DOCX, XLSX, TXT, CSV) | `connectors/sharepoint/` |
| Serveur `mcp-sharepoint` (:8005, 8 outils) | `mcp_servers/sharepoint_server.py` |
| Connecteur ERP asynchrone | `connectors/erp/` |
| Serveur `mcp-erp` (:8006, 8 outils) | `mcp_servers/erp_server.py` |
| Document Agent, ERP Agent | `agents/document_agent.py`, `agents/erp_agent.py` |
| Supervisor à 5 agents (parallèle / deux étapes) | `agents/supervisor.py` |
| Provenance commune + Critic étendu | `connectors/provenance.py`, `agents/critic_agent.py` |
| ERP lisible par Analytics (jointure avec PostgreSQL et fichiers) | `mcp_servers/analytics_server.py` |
| Assistant Streamlit : références, avertissements, ouverture des originaux | `frontend/views/assistant.py`, `frontend/components.py` |
| Docker (2 services), CI, smoke 5 serveurs | `docker-compose.yml`, `.github/workflows/ci.yml`, `mcp_clients/smoke.py` |
| Benchmark multisource, documents adversaires, suite d'injection | `evaluation/multisource*.py`, `adversarial.py`, `injection.py` |

## 2. Décisions (validées avant l'implémentation)

1. **Filtres additifs sur l'API ERP** (`order_date_from/to`, `expected_from/to`, `late_days_min`) : optionnels, validés, comportement par défaut inchangé
   (test de non-régression). Évite de télécharger des milliers de lignes pour un simple compte.
2. **Jeux de données ERP lisibles par Analytics** : `erp_*` jointables avec PostgreSQL et fichiers, calcul par DuckDB (pas d'arithmétique par
   le LLM). Refus explicite au-delà de 50 000 lignes plutôt que troncature silencieuse.
3. **Documents adversaires dans un bucket séparé** (`sharepoint-adversarial`), hors manifest et hors données NovaTel.
4. **Originaux ouverts depuis Streamlit directement via MinIO** (module stockage du Data Explorer, déplacé dans `connectors/s3.py`) : pas de
   nouvel endpoint de téléchargement dans l'API.

Autres choix : routage du Supervisor **déterministe** (pas de LLM) ; identifiants transmis entre étapes **par expressions régulières** sur les réponses ;
provenance **extraite des résultats d'outils** (jamais du texte du modèle) ; le Source Registry est une vue, pas un second catalogue ;
`queryable` vaut désormais vrai pour les 37 sources (documents et ERP exposés à Discovery).

## 3. Résultats réels

### Tests automatiques

`uv run python -m pytest tests -q` : **450 réussis, 13 ignorés** (tests qui appellent le vrai LLM, sans clé ou sans `RUN_LLM_TESTS`) ; `ruff` propre.
Avant la phase 4 : 327 réussis. Les ~125 tests ajoutés couvrent :

- connecteur SharePoint (extraction PDF/DOCX/XLSX/TXT/CSV, recherche, entités, pagination, document corrompu, trop gros, identifiant invalide,
  traversée de chemin, permissions, faits de génération jamais exposés, injection détectée) ;
- connecteur ERP (pagination, filtres, retries, erreurs 401/404/5xx, délai, réponses invalides, injection dans les paramètres) ;
- serveurs MCP SharePoint et ERP (outils exposés, schémas, erreurs, panne = `SOURCE_INDISPONIBLE`) ;
- agents (outils limités, boucle ReAct scriptée, injection ne déclenche pas d'outil d'une autre source) ;
- Supervisor (11 routages dont séquentiel/parallèle, passage d'identifiants, références) ; Critic étendu ; provenance ; registre ;
  ERP dans Analytics ; API (champs additifs) ; Assistant Streamlit (AppTest) ; benchmark (mesures sans LLM) ;
- non-régression : Data Explorer (31 tests inchangés), `/ask` ancien format, ERP sans nouveaux filtres.

### Conteneurs réels (projet Docker `smartdbtest`, ports décalés, échelle tiny, volumes de l'utilisateur intacts)

- `docker compose up --build -d` : 5 serveurs MCP + backend + frontend sains ; `/ready` de `mcp-sharepoint` et `mcp-erp` OK.
- `python -m mcp_clients.smoke` depuis le backend : **17/17 contrôles OK** (santé ×5, appels réels ×7, refus d'entrées dangereuses ×5 : SQL destructif,
  `../../etc/passwd`, injection dans un paramètre ERP).
- Jointure ERP × PostgreSQL via `mcp-analytics` dans un conteneur : OK (après correction : `ERP_API_URL` manquait dans ce conteneur).
- Questions de bout en bout via l'API (vrai LLM) : question de politique d'achats → Document Agent, référence `DOC-POL-ACHATS-V3` p.1 ;
  question croisant ERP et contrats → Analytics, 53 chiffres vérifiés par le Critic.

### Benchmark multisource (`evaluation.multisource`, 12 scénarios)

**Partiel : 2 scénarios sur 12 exécutés** (`ms-01` fiche technique, `ms-04` ERP) : 2/2 corrects, routage, sources et citations OK (2,9 s et 7,9 s).
Les 10 autres n'ont **pas** été exécutés : le quota gratuit Groq (200 000 tokens/jour) était épuisé par les essais de la journée. Les vérités de
tous les scénarios sont calculées et testées (sans LLM) ; seul l'appel au modèle manque.
**Aucun chiffre de précision globale n'est donc annoncé ici.** Reprise automatique : voir « Commandes ».

### Benchmark historique (21 questions, non-régression)

**Non relancé** pour la même raison. Les résultats précédents (`evaluation/results/*.json`) sont intacts. Le non-régression est couverte
côté code par les tests (routage ancien inchangé, `tests/test_supervisor.py` et `tests/test_api.py` passent sans modification de leurs attentes
historiques), mais **la précision réelle du modèle sur les 21 questions après la phase 4 n'est pas mesurée**.

## 4. Problèmes rencontrés

| Problème | Résolution |
|---|---|
| Une collection de contrats contient, pour chaque fournisseur, un contrat expiré et un actif aux valeurs différentes | Piège de version : `valid_on`, consigne de vérification, avertissement du Critic, scénario `ms-06` dédié. Observé en réel : le Database Agent a répondu avec la première ligne (contrat expiré) sans signaler la seconde |
| `ERP_API_URL` absent du conteneur `mcp-analytics` | Ajouté + dépendance `erp` healthy ; vu uniquement grâce au test en conteneur |
| Citation « 10 000 EUR » jugée non retrouvée alors que le document dit « 10000 » | Normalisation tolérante des séparateurs de milliers dans le Critic |
| Le catalogue élargi à 37 sources menaçait la limite de 8000 tokens/minute | JSON compact + vue sans `type` : < 3500 tokens estimés, test dédié |
| Heredocs shell supprimant les antislashs (regex, chemins Windows) | Retour à l'outil d'édition pour les fichiers concernés |
| Quota LLM journalier épuisé | Benchmarks reprenables ; pause de 20 s entre scénarios (`--pause`) |

## 5. Limites

- Les benchmarks complets (21 questions historiques, 10 scénarios multisources restants, 4 cas d'injection) restent à exécuter avec le vrai modèle.
- Détection d'injection heuristique ; la protection principale est structurelle. Le comportement du modèle face aux documents piégés n'est pas encore mesuré.
- Le Critic compare des chaînes : il ne juge ni le sens ni le contexte d'une citation exacte.
- Permissions : mécanisme testé mais non relié à une identité utilisateur (phase 7).
- Pas de recherche sémantique, pas d'OCR, pas de connecteur réel (Graph, SAP).
- `erp_price_lists` n'est pas jointable globalement (API par fournisseur).
- Les jobs CI `tests` et `docker-stack` modifiés n'ont pas été exécutés sur GitHub ; seule la configuration YAML est validée localement.
- Le refactor de `frontend/explorer/sharepoint.py` et `erp.py` sur les connecteurs n'a pas été fait : seul le stockage est partagé (`connectors/s3.py`).
  Le Data Explorer reste inchangé et ses tests passent.

## 6. Commandes

```powershell
uv run python -m pytest tests -q
docker compose up --build -d                                   # 5 serveurs MCP + backend + frontend
docker compose exec backend python -m mcp_clients.smoke        # 17 contrôles
uv run python -m data.novatel --out data/generated/novatel_small --catalog-only   # catalogue seul

# benchmarks (vrai LLM ; reprise automatique si le quota s'épuise ; résultats séparés par --tag)
uv run python -m evaluation.multisource --tag v2-small-phase4
uv run python -m evaluation.benchmark --tag v2-small-phase4    # 21 questions historiques (non-régression)
uv run python -m evaluation.adversarial                         # une fois : bucket sharepoint-adversarial
uv run python -m evaluation.injection --tag v2-small-phase4
```

> **Phase 4.1** : la validation finale (Docker, résilience, contrats, état des campagnes LLM et verdict) est dans [phase4_validation_report.md](phase4_validation_report.md). Les résultats ci-dessus datent d'avant les correctifs 4.1 et sont partiellement obsolètes (ms-05, ms-09).
