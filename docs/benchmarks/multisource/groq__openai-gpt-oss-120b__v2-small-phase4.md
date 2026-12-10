# Benchmark multisource (Phase 4)

Généré le 2026-12-08 · modèle : `groq/openai/gpt-oss-120b` · données : `v2-small-phase4` · code : `d570af6 (modifications non commitées)` · transport MCP : `local` · 2/12 scénarios évalués.

Vérités calculées sans LLM (manifest, CSV de l'ERP, SQL) ; une réponse est correcte si toutes les valeurs attendues y figurent. Ce benchmark **complète** le benchmark historique de 21 questions sans le remplacer.

## Synthèse

- **Précision des réponses : 2/2 (100%)**
- Routage (agents attendus) : 2/2 (100%)
- Sélection des sources (Discovery) : 2/2 (100%)
- Exactitude des citations (documents/sources attendus, aucune citation inventée) : 2/2 (100%)
- Complétion de tâche : 2/2 (100%)
- Appels d'outils réussis : 3/3 (100%) · moyenne 1.5 appels par scénario
- Latence : moyenne 5.4 s · P50 5.4 s · P95 7.7 s (indicatif, 2 scénarios)
- Erreurs d'exécution : 0

| ID | Catégorie | Résultat | Routage | Sources | Citations | Agents | Question |
|---|---|---|---|---|---|---|---|
| ms-01 | documents | ✅ | ✅ | ✅ | ✅ | document | Quel est le MTBF de la référence REF-0002 d'après sa fiche technique ? |
| ms-04 | erp | ✅ | ✅ | ✅ | ✅ | erp | Combien de commandes de l'ERP ont un retard d'au moins 15 jours, tous statuts confondus ? |
