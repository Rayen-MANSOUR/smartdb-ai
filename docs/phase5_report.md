# Phase 5 — Agentic RAG : rapport d'avancement

État au 2026-12-10 : **étapes 1 à 6 terminées et testées** (corpus, ingestion, découpage, embeddings, Qdrant, recherche hybride, évaluation
sans LLM). **Étapes 7 à 9 (Knowledge MCP, agent, LangGraph/Docker/Streamlit) non commencées.** Aucun appel LLM, aucune dépense.
Plan et décisions : [phase5_plan.md](phase5_plan.md). Résultats détaillés : `docs/benchmarks/rag/`.

## Étape 1 — Audit du corpus
186 documents (112 DOCX, 73 PDF, 1 XLSX), tous en français, **~29 000 tokens au total** (médiane 134 tokens par document, maximum 454). Chaque
document tient dans 1 à 3 unités (page / section / feuille) ; 13 documents contiennent des tableaux ; 123 portent une période de validité ;
36 sont confidentiels. Aucune injection ni secret détecté ; aucune erreur de lecture. Conséquence : le découpage est surtout structurel (une
unité = un passage), et le vrai défi est de **distinguer des documents quasi identiques** (87 procédures de substitution, 48 fiches, 24 contrats
sur un même gabarit). Outil : `rag/audit.py` ; rapport : `docs/benchmarks/rag/corpus_audit.json`.
Le connecteur reçoit `iter_units` et `all_documents` (même contrôles d'accès, de taille et d'extraction que `read`) : aucune seconde bibliothèque.

## Étapes 2-3 — Ingestion et découpage avec provenance
`rag/chunking.py` : un passage par unité ; une unité longue est découpée par lignes avec chevauchement (≥ la dernière ligne), l'en-tête de tableau
est répété ; un en-tête contextuel (titre, type, version, identifiants) précède le texte indexé. Identifiant de passage déterministe
(document, position, contenu) ; empreinte du document (contenu + métadonnées + version d'index). Provenance conservée dans chaque passage : document,
titre, version, validité, chemin, source du catalogue, sensibilité, page / section / feuille. Les passages ressemblant à un secret ne sont jamais
indexés ; les injections sont signalées dans le payload (contenu non fiable, jamais exécuté) ; `facts` du manifest (vérité de génération) n'est jamais lu.
Résultat réel : **186 documents → 348 passages**.

## Étape 4 — Embeddings locaux et Qdrant
- **Modèle** `intfloat/multilingual-e5-small` en ONNX sur CPU (onnxruntime + tokenizers, ni torch ni GPU), dimension 384. Mesures sur cette machine (16 CPU) :

| Variante | Taille | Passages/s (lot de 32) | Similarité moyenne avec fp32 | Chargement |
|---|---|---|---|---|
| fp32 (`onnx/model.onnx`, **défaut**) | 470 Mo | ~55 | 1,000 | 0,9 s (cache) – 9 s (première lecture) |
| O4 | 235 Mo | ~47 | 1,000 | 0,6 s |
| int8 (`model_qint8_avx512_vnni`) | 118 Mo | ~100 | 0,9955 | 0,3 s |

  RAM ≈ 540 Mo (fp32). Indexation complète des 348 passages : ~18 s (fp32) / ~15 s (int8). int8 est plus rapide mais **moins bon en dense seul** (R@1 0,50 contre 0,58 sur dev) ;
  l'hybride les rend presque équivalents. Défaut : fp32 (qualité) ; int8 reste une option (`RAG_MODEL_FILE`).
- **Qdrant** `v1.20.0` en conteneur indépendant : volume `qdrant_data` (persistance vérifiée : 348 passages après redémarrage du conteneur), healthcheck `/readyz`
  (l'image n'a que bash : `/dev/tcp`), configuration par variables (`QDRANT_VERSION`, `QDRANT_API_KEY`, `QDRANT_LOG_LEVEL`), **réseau dédié `rag`, aucun port publié**
  (`docker-compose.eval.yml` publie 127.0.0.1:6333 le temps d'une évaluation). Collection : vecteur dense `dense` (cosinus) + vecteur creux `bm25` (modificateur IDF) ;
  index de payload sur `document_id`, `type`, `source_id`, `entity_ids`, `sensitivity`, `domain`, `doc_hash`, `valid_from_day`, `valid_to_day`.
- **Mises à jour** (`rag/ingestion.py`, `uv run python -m rag.ingestion [--dry-run|--rebuild]`) : incrémental par empreinte. Vérifié : réindexation sans changement = 0 écriture
  (186 inchangés, 9 s de relecture) ; document modifié = remplacement de ses seuls passages ; document raccourci ou supprimé = passages obsolètes supprimés ; document illisible =
  ancienne version conservée et erreur signalée ; changement de modèle ou de découpage = réindexation totale ; `--rebuild` repart d'un index vide.

## Étape 5 — Recherche hybride et filtres
Lexical (BM25 maison : accents, pluriels, identifiants métier conservés entiers, vecteurs creux hachés CRC32), dense (e5), fusion **RRF côté application** (transparente, testée,
identique en local et sur serveur). Filtres : type, source, entités, document, **validité à une date**, + permissions du `Principal` (sensibilité, sources refusées) **appliquées avant la recherche**
(un passage interdit n'est jamais renvoyé ; l'appelant ne peut pas élargir ses droits). Reranking : **non implémenté** (voir limites).
Mesure sur le serveur réel = mesure en mémoire (identique au millième).

## Étape 6 — Évaluation de la récupération (sans LLM)
Jeu de référence **indépendant de l'index** (`rag/eval_dataset.py`) : 198 requêtes générées par gabarits sur tout le corpus depuis le manifest, le référentiel des familles et le
catalogue produits (190 avec réponse attendue : 8 catégories, dont des requêtes **sans identifiant** ; 8 sans réponse). Découpage dev (90) / test (108) par hachage. Méthode : on choisit
sur **dev**, on rapporte **test**. Métriques : Recall@K, Precision@K, MRR, nDCG, « réponse@K » (un passage du bon document contient la valeur attendue), latence.

Résultats **test** (108 requêtes ; défaut retenu = hybride RRF k=10, poids dense 0,5, poids des identifiants 3, fp32) :

| Méthode | R@1 | R@5 | MRR | nDCG@5 | Réponse@5 | latence moy. |
|---|---|---|---|---|---|---|
| `search_documents` actuel du connecteur (mots-clés + contenu) | 0,595 | 0,657 | 0,638 | 0,637 | 0,600 | ~620 ms |
| Lexical BM25 seul | 0,900 | 0,981 | 0,964 | 0,962 | 0,981 | ~8 ms |
| Dense e5 seul | 0,552 | 0,809 | 0,688 | 0,705 | 0,705 | ~13 ms |
| **Hybride retenu** | **0,909** | **0,986** | **0,968** | **0,967** | **0,991** | ~25 ms |

Sur **dev** : hybride R@1 0,912, MRR 0,971, R@5 0,977. Ce que l'on retient :
1. **Le dense seul est faible ici** (corpus de gabarits quasi identiques, requêtes riches en identifiants) ; le lexical domine ; l'hybride apporte surtout le rappel (R@5) et les questions sans identifiant.
2. **Une fusion à poids égaux dégrade le rang 1** : la pondération (dense 0,5) et k=10, choisis sur dev, rattrapent cet effet.
3. **Défaut trouvé par l'évaluation, corrigé** : une question en langage naturel noyait l'identifiant sous quelques mots courants (« délai », « paiement »). Poids ×3 des identifiants côté requête :
   test R@1 0,82 → 0,91, MRR 0,91 → 0,97 ; ×6 dégrade (0,75) : le compromis est mesuré, pas supposé. Résultats avant correction conservés (`retrieval_eval_v2.json`).
4. **Le connecteur actuel reste meilleur ou égal quand l'identifiant est dans la requête** (R@1 = 1,00 sur `contract_id` et `datasheet_id`) mais s'effondre sans identifiant (0,00 sur les requêtes par nom ;
   0,33–0,50 sur les questions sémantiques) → on le **conserve** pour l'identification précise, le RAG s'y ajoute.
5. Le filtre de type « outillé » (borne haute si l'agent choisit le bon type) améliore peu (dev R@1 0,912 → 0,923) : le gain principal viendra des filtres d'entité et de validité.

Limites mesurées : `contract_supplier` (le fournisseur est désigné par son nom, deux versions de contrat sont pertinentes) : MRR 0,70, R@5 0,71 en hybride alors que le dense seul a R@5 = 1,00 → les entités
devront être résolues et passées en filtre par l'agent. **Seuil d'abstention** : le cosinus dense ne sépare pas les questions sans réponse (0,80–0,89) des autres (0,86–0,91) et le score BM25 se
chevauche depuis le poids des identifiants (négatives jusqu'à 21, positives dès 14) : l'abstention ne pourra pas reposer sur un seuil de score ; elle devra reposer sur des **preuves** (l'identifiant demandé
figure-t-il dans un passage récupéré ? la valeur est-elle dans le texte ?).

## Tests
`uv run python -m pytest tests -q` : **570 réussis, 14 ignorés** (13 LLM + le test du serveur Qdrant, ignoré sans `QDRANT_URL` ; il passe contre le conteneur réel : 45 tests dans `tests/rag`). Les 524 tests précédents sont préservés ; ruff propre.
Nouveaux : découpage / BM25 / métriques / jeu de référence (calculs vérifiés à la main), ingestion incrémentale (ajout, mise à jour, rétrécissement, suppression, panne, version d'index, dry-run, rebuild,
secrets, injection), recherche (3 modes, filtres, validité, permissions, RRF), modèle e5 réel (ignoré si absent du cache), serveur Qdrant réel.

## Limites et points ouverts
- Le **reranker** optionnel n'est ni implémenté ni évalué (aucun modèle multilingue léger vérifié) ; à traiter avec l'agent si l'évaluation le justifie.
- Corpus petit (186 documents, 348 passages) : les écarts de 1-2 points entre configurations sont dans le bruit (108 requêtes de test) ; les conclusions robustes sont les grands écarts (dense seul, connecteur sans identifiant, poids des identifiants).
- La réindexation sans changement relit les 186 documents (9 s) pour comparer les empreintes ; acceptable à cette échelle.
- Le jeu de référence est produit par gabarits : il mesure la récupération sur des formulations réalistes mais limitées ; ce n'est pas un jeu d'utilisateurs réels.
- Non commencé : serveur Knowledge MCP, Knowledge Agent (boucle bornée, abstention, citations, validation numérique), LangGraph, Docker (service MCP, CI avec Qdrant), Streamlit.
