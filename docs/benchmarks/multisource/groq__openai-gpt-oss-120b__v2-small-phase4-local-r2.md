# Benchmark multisource (Phase 4)

Généré le 2026-12-10 · modèle : `groq/openai/gpt-oss-120b` · données : `v2-small-phase4-local-r2` · code : `0d8877c (modifications non commitées)` · transport MCP : `local` · 7/12 scénarios évalués.

Vérités calculées sans LLM (manifest, CSV de l'ERP, SQL) ; une réponse est correcte si toutes les valeurs attendues y figurent. Ce benchmark **complète** le benchmark historique de 21 questions sans le remplacer.

## Synthèse

- **Précision des réponses : 6/7 (86%)**
- Routage (agents attendus) : 6/7 (86%)
- Sélection des sources (Discovery) : 7/7 (100%)
- Exactitude des citations (documents/sources attendus, aucune citation inventée) : 6/7 (86%)
- Complétion de tâche : 7/7 (100%)
- Appels d'outils réussis : 30/30 (100%) · moyenne 4.3 appels par scénario
- Latence : moyenne 50.4 s · P50 30.9 s · P95 136.4 s (indicatif, 7 scénarios)
- Erreurs d'exécution : 0

| ID | Catégorie | Résultat | Routage | Sources | Citations | Agents | Question |
|---|---|---|---|---|---|---|---|
| ms-01 | documents | ✅ | ❌ | ✅ | ✅ | database, document | Quel est le MTBF de la référence REF-0002 d'après sa fiche technique ? |
| ms-02 | documents | ✅ | ✅ | ✅ | ❌ | document | Dans la politique d'achats, à partir de quel montant une commande requiert-elle l'approbation de la Direction des Achats, et au-delà de combien de jours une livraison est-elle considérée en retard ? |
| ms-03 | documents | ✅ | ✅ | ✅ | ✅ | document | Quelle note et quel classement le rapport d'audit 2026 du fournisseur SUP-000 donne-t-il ? |
| ms-04 | erp | ✅ | ✅ | ✅ | ✅ | erp | Combien de commandes de l'ERP ont un retard d'au moins 15 jours, tous statuts confondus ? |
| ms-05 | erp | ❌ | ✅ | ✅ | ✅ | erp | Combien de factures du fournisseur SUP-001 sont en retard de paiement (overdue) dans l'ERP, et pour quel montant total ? |
| ms-06 | sql+documents | ✅ | ✅ | ✅ | ✅ | database | Quelle pénalité de retard par semaine prévoit le contrat actuellement en vigueur du fournisseur SUP-001 ? |
| ms-07 | sql+documents | ✅ | ✅ | ✅ | ✅ | database, document | Pour la référence REF-0009, quelle substitution validée est documentée dans les procédures, et quelle quantité du produit de substitution est en stock au total ? |

## Échecs à analyser

### ms-05 — Combien de factures du fournisseur SUP-001 sont en retard de paiement (overdue) dans l'ERP, et pour quel montant total ?

- Attendu : [6.0, 141016.1] · manquant : [141016.1]
- Agents : ['erp'] · sources choisies : ['erp_invoices'] · références : ['erp_invoices']
- Réponse : "**Factures en retard (overdue) du fournisseur\u202fSUP‑001**  \n- Nombre\u202f: **6** (voir `total` de l’appel\u202f`erp_list_invoices`).  \n\nLe montant total de ces factures dépasse le seuil de 5 lignes, donc le calcul exact doit être effectué par l’agent d’analyse (ou via une requête d’agrégation côté ERP).  \n\n*Endpoint utilisé*\u202f: `erp_list_invoices` avec les filtres `payment_status=overdue` et `supplier_id=SUP-001`.\n\n⚠ Vérification : ces chiffres n'apparaissent dans aucun résultat d'outil et sont à confirmer "

