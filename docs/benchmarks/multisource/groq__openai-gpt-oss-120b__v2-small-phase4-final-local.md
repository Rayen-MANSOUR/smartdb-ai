# Benchmark multisource (Phase 4)

Généré le 2026-12-10 · modèle : `groq/openai/gpt-oss-120b` · données : `v2-small-phase4-final-local` · code : `10e0293 (modifications non commitées)` · transport MCP : `local` · 1/12 scénarios évalués.

Vérités calculées sans LLM (manifest, CSV de l'ERP, SQL) ; une réponse est correcte si toutes les valeurs attendues y figurent. Ce benchmark **complète** le benchmark historique de 21 questions sans le remplacer.

## Synthèse

- **Précision des réponses : 1/1 (100%)**
- Routage (agents attendus) : 1/1 (100%)
- Sélection des sources (Discovery) : 1/1 (100%)
- Exactitude des citations (documents/sources attendus, aucune citation inventée) : 0/1 (0%)
- Complétion de tâche : 1/1 (100%)
- Appels d'outils réussis : 2/2 (100%) · moyenne 2.0 appels par scénario
- Latence : moyenne 14.8 s · P50 14.8 s · P95 14.8 s (indicatif, 1 scénarios)
- Erreurs d'exécution : 0

| ID | Catégorie | Résultat | Routage | Sources | Citations | Agents | Question |
|---|---|---|---|---|---|---|---|
| ms-01 | documents | ✅ | ✅ | ✅ | ❌ | document | Quel est le MTBF de la référence REF-0002 d'après sa fiche technique ? |
