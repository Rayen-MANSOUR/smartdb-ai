# Plan d'ingénierie des données — phase 1

**Statut (2026-12-07) : phase 1 terminée (1.1 à 1.9, benchmark V2 21/21 sur NovaTel small) ; phase 2 Docker validée (pile complète testée en `tiny`).**

| Étape | État | Commit |
|---|---|---|
| 1.1 Audit et conception | fait | a4452e1 |
| 1.2 Référentiels et schéma | fait | 6f3476f |
| 1.3 Flux commerciaux | fait | f8f1429 |
| 1.4 Maintenance | fait | da41113 |
| 1.5 Fichiers MinIO + bascule de la base `telecom` (échelle `small`) | fait | 7d31050 et suivant |
| 1.6 Documents SharePoint (PDF, Word, Excel) + manifeste | fait | commit suivant |
| 1.7 API ERP simulée (données + service FastAPI) | fait | commit suivant |
| 1.8 Catalogue V2 (relations explicites, Parquet, documents, ERP) | fait | commit suivant |
| 1.9 Validation globale | fait | Benchmark V2 21/21 (V1 : 20/21), rapport qualité |

Commande de génération : `uv run python -m data.novatel --scale small --load --upload` (⚠ `--load` remplace les données PostgreSQL ; `--upload` envoie `files/` dans le bucket `datalake` et `sharepoint/` dans le bucket `sharepoint`). Sauvegarde V1 avant bascule : `data/generated/backup_v1_telecom.sql` (non versionnée).

## 1. Décisions techniques proposées

| # | Décision | Raison | Alternative écartée |
|---|---|---|---|
| D1 | **Nouveau générateur V2** dans `data/novatel/` ; le générateur V1 reste intact et utilisable | Contrainte de la tâche ; comparaison V1/V2 ; aucun risque de régression | Modifier `synthetic_data_generator.py` |
| D2 | **Évolution additive** du schéma : aucune table ni colonne supprimée ou renommée | Les agents, 21 questions et tests restent valides | Refonte complète |
| D3 | **Graine globale 42 + sous-graines par module** (`numpy.random.SeedSequence.spawn`) | Reproductibilité robuste : ajouter un module ne décale pas les autres | Un seul `default_rng` (état actuel) |
| D4 | **Date de référence `as_of_date`** fixée dans la configuration | Supprime les dates futures incohérentes (audit n°1, 14) | « Aujourd'hui » dynamique |
| D5 | **Modèle générateur → noyau de vérité en mémoire → écrivains** : le noyau (DataFrames cohérents) est produit une fois, puis exporté vers PG, MinIO, SharePoint, ERP | Garantit la cohérence entre sources par construction | Générer chaque source séparément |
| D6 | **Cohérence par construction, vérifiée par tests** (invariants du §6 de `data_model.md`) | Un benchmark n'a de valeur que si les données sont correctes | Vérification manuelle |
| D7 | **Parquet écrit via DuckDB** (`COPY ... TO ... (FORMAT parquet)`) | DuckDB est déjà une dépendance ; évite d'ajouter `pyarrow` | Ajouter `pyarrow` |
| D8 | **Documents** : `fpdf2` (PDF) et `python-docx` (Word), dans un groupe de dépendances **optionnel** `datagen` | Seules dépendances nouvelles ; pures Python, légères ; pas nécessaires à l'exécution de l'application | `reportlab` (plus lourd) |
| D9 | **Génération de texte sans LLM** : modèles de phrases + variables ; contenus vérifiables dans `manifest.json` | Déterministe, gratuit, pas de quota Groq, vérité terrain exacte | Texte produit par un LLM (non reproductible, risque d'incohérence) |
| D10 | **ERP simulé en FastAPI** (déjà installé), lecture seule, données issues du même noyau | Aucune nouvelle dépendance ; sera exposé par un serveur MCP en phase 3 | Mock JSON statique |
| D11 | **Bruit contrôlé** : anomalies injectées, comptées dans `ground_truth/anomalies.json` | Rend les scénarios réalistes et les réponses vérifiables | Données parfaitement propres |
| D12 | **Pas de Faker** : listes de noms et villes écrites à la main (fictifs) | Pas de dépendance ; contrôle total des libellés (noms d'équipements crédibles : `RRU-5G-3500`) | `Faker` |
| D13 | **SharePoint simulé = dossier local + `manifest.json`**, publié aussi dans MinIO (bucket `sharepoint`) pour l'usage Docker | Un seul mécanisme d'accès pour les agents ; imite SharePoint sans compte Microsoft | API Microsoft Graph réelle |
| D14 | **Schéma versionné** : `data/sql/` avec migrations numérotées (`001_base.sql` = existant, `002_novatel.sql`, …) | Corrige l'audit n°12 ; initialisation Docker idempotente | Un seul fichier modifié |

## 2. Organisation proposée du code

```
data/
  synthetic_data_generator.py      ✅ V1, inchangé
  database_init.sql                ✅ V1, inchangé (devient 001_base.sql par copie)
  novatel/                         ➕
    config.py                      échelles, graine, as_of_date
    reference.py                   fournisseurs, familles, produits, entrepôts, sites
    commerce.py                    contrats, commandes, stock
    maintenance.py                 équipements, interventions, incidents
    documents.py                   PDF/DOCX/XLSX + manifest.json
    erp.py                         données ERP
    writers.py                     PG, MinIO, dossier SharePoint
    validate.py                    invariants (§6)
    cli.py                         python -m data.novatel --scale small --seed 42
  sql/                             ➕ 001_base.sql, 002_novatel.sql
tests/data/                        ➕ tests des invariants (échelle tiny)
```

## 3. Étapes proposées

| Étape | Contenu | Livrable vérifiable |
|---|---|---|
| **1.2** Référentiels et schéma | Migration `002_novatel.sql`, config des échelles, fournisseurs / familles / produits / entrepôts / sites | Tables créées ; tests d'intégrité référentielle |
| **1.3** Flux transactionnels | Contrats, prix, commandes (statuts complets), stock avec bilan, fiabilité dérivée | Invariants 2–6 verts ; `reliability_score` corrélé |
| **1.4** Maintenance | Équipements, interventions, pièces, incidents liés, substitutions | Invariants 1, 2, 8 verts |
| **1.5** Fichiers MinIO | Parquet et Excel, extension de `upload_to_minio` (le script V1 reste) | Fichiers présents ; schéma documenté |
| **1.6** Documents | PDF/DOCX/XLSX + manifeste ; vérité terrain des faits | Invariant 7 vert (faits document = faits PG) |
| **1.7** API ERP | Service FastAPI + données courantes | Tests des 5 endpoints ; recoupement `po_number` |
| **1.8** Catalogue V2 | `catalog.json` enrichi (relations, domaines, formats) | Agents V1 inchangés et fonctionnels |
| **1.9** Validation globale | Rapport de qualité automatique, comparaison des échelles, non-régression : 21 questions V1 rejouées | Rapport `docs/data_quality_report.md` |

Chaque étape : tests, ruff vert, commit séparé sur `develop/v2-production`. Les étapes 1.2 et 1.3 sont les plus critiques (tout le reste en dépend).

## 4. Stratégie de tests

- **Échelle `tiny` en CI** (secondes) : tous les invariants du modèle.
- **Déterminisme** : générer deux fois avec la même graine → empreintes SHA-256 identiques de chaque fichier de données (les PDF contiennent des métadonnées de date : fixées).
- **Indépendance des modules** : changer la graine d'un module ne modifie pas les autres.
- **Non-régression V1** : les 21 questions du benchmark actuel rejouées sur les données V2 à l'échelle `small`. Les identifiants cités dans le jeu (`SUP-003`, `REF-0072`, catégorie `Routeur`) existent ; les valeurs attendues sont recalculées.
- **Vérité terrain documentaire** : chaque fait du manifeste est retrouvé dans le texte extrait du PDF/DOCX.

## 5. Impacts sur l'existant (à traiter après validation, hors tâche 1.1)

| Élément | Impact | Quand |
|---|---|---|
| `storage_server._load` | Ajouter `parquet` | Étape 1.8 |
| `discovery_agent` | Catalogue plus grand ⇒ prompt plus long | Phase 4 (agent planificateur) |
| `create_readonly_role.sql` | `GRANT` à rejouer après chaque migration | Étape 1.2 |
| `docker-compose.yml` | Exécuter les migrations ; service ERP | Phase 2 |
| `evaluation/` | Nouveau jeu 150 questions, distinct du jeu V1 | Phase 8 |

Aucune de ces modifications n'est faite dans la tâche 1.1.

## 6. Risques

| Risque | Probabilité | Mitigation |
|---|---|---|
| Cohérence inter-sources difficile à garantir | Moyenne | Noyau unique en mémoire (D5) + invariants testés |
| Génération lente à grande échelle | Moyenne | Vectorisation numpy ; `large` optionnel, hors CI |
| Documents trop uniformes (peu réalistes pour le RAG) | Moyenne | Plusieurs gabarits par type, variations de structure et de formulation, 2–3 mises en page de contrat |
| Dérive entre PG et ERP | Faible | Même noyau ; écarts volontaires uniquement via le journal d'anomalies |
| Jeu V1 cassé par le nouveau schéma | Faible | Évolution additive (D2) + test de non-régression |
| Sur-ingénierie | Moyenne | Livrer par étapes ; l'étape 1.2–1.3 suffit déjà pour de nombreux scénarios |

## 7. Questions à valider avant l'implémentation

1. **Échelle par défaut** : `small` pour le développement et `medium` pour le benchmark, ou autre ?
2. **Dépendances** : accord pour ajouter `fpdf2` et `python-docx` dans un groupe optionnel `datagen` (rien d'autre) ?
3. **ERP et PG** : confirmer que les commandes ouvertes existent aux deux endroits (recoupement volontaire sur `po_number`), plutôt que seulement dans l'ERP.
4. **Bruit contrôlé** : accord pour injecter des anomalies tracées (écarts de prix, de facture, d'ETA) ?
5. **Langue** : documents en français (recommandé : cohérent avec les questions et l'interface) ?
6. **SharePoint** : dossier local + copie MinIO (D13), ou dossier local uniquement ?
7. **Migration du jeu actuel** : le générateur V2 remplace-t-il les données courantes (même base `telecom`), ou coexistent-elles dans un schéma séparé (`novatel`) ? Recommandation : même base, schéma `public`, par migration additive.

## 8. Ce qui n'est pas prévu dans cette phase

Indexation vectorielle des documents (phase 5), serveurs MCP pour documents et ERP (phase 3), contrôle d'accès (phase 7), nouvelle interface (phase 9).
