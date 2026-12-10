# Benchmark multisource (Phase 4)

Généré le 2026-12-10 · modèle : `groq/openai/gpt-oss-120b` · données : `v2-small-phase4-local` · code : `452eb73 (modifications non commitées)` · transport MCP : `local` · 12/12 scénarios évalués.

Vérités calculées sans LLM (manifest, CSV de l'ERP, SQL) ; une réponse est correcte si toutes les valeurs attendues y figurent. Ce benchmark **complète** le benchmark historique de 21 questions sans le remplacer.

## Synthèse

- **Précision des réponses : 9/12 (75%)**
- Routage (agents attendus) : 9/11 (82%)
- Sélection des sources (Discovery) : 9/9 (100%)
- Exactitude des citations (documents/sources attendus, aucune citation inventée) : 7/8 (88%)
- Complétion de tâche : 10/11 (91%)
- Appels d'outils réussis : 39/41 (95%) · moyenne 3.7 appels par scénario
- Latence : moyenne 43.9 s · P50 21.0 s · P95 134.0 s (indicatif, 12 scénarios)
- Erreurs d'exécution : 1

| ID | Catégorie | Résultat | Routage | Sources | Citations | Agents | Question |
|---|---|---|---|---|---|---|---|
| ms-01 | documents | ✅ | ✅ | ✅ | ✅ | document | Quel est le MTBF de la référence REF-0002 d'après sa fiche technique ? |
| ms-02 | documents | ✅ | ✅ | ✅ | ✅ | document | Dans la politique d'achats, à partir de quel montant une commande requiert-elle l'approbation de la Direction des Achats, et au-delà de combien de jours une livraison est-elle considérée en retard ? |
| ms-03 | documents | ✅ | ✅ | ✅ | ✅ | document | Quelle note et quel classement le rapport d'audit 2026 du fournisseur SUP-000 donne-t-il ? |
| ms-04 | erp | ✅ | ✅ | ✅ | ✅ | erp | Combien de commandes de l'ERP ont un retard d'au moins 15 jours, tous statuts confondus ? |
| ms-05 | erp | ✅ | ✅ | ✅ | ✅ | erp | Combien de factures du fournisseur SUP-001 sont en retard de paiement (overdue) dans l'ERP, et pour quel montant total ? |
| ms-06 | sql+documents | ✅ | ✅ | ✅ | ✅ | database | Quelle pénalité de retard par semaine prévoit le contrat actuellement en vigueur du fournisseur SUP-001 ? |
| ms-07 | sql+documents | ✅ | ✅ | ✅ | ❌ | database, document | Pour la référence REF-0009, quelle substitution validée est documentée dans les procédures, et quelle quantité du produit de substitution est en stock au total ? |
| ms-08 | erp+documents | ✅ | ❌ | ✅ | ✅ | analytics | Pour le fournisseur SUP-002, combien de commandes ERP sont ouvertes (pending ou shipped) et quel est le délai de livraison contractuel (SLA) du contrat en vigueur ? |
| ms-09 | three-sources | 💥 | ❌ | — | — | — | Pour le fournisseur SUP-000 : quelle est la note de son audit 2026, combien de commandes ERP ont au moins 10 jours de retard, et dans quel pays est-il basé ? |
| ms-10 | ambiguous | ❌ | ✅ | ✅ | — | database | Combien de commandes du fournisseur SUP-001 sont en retard ? |
| ms-11 | no-answer | ❌ | ❌ | — | — | database | Quel est le chiffre d'affaires annuel du fournisseur SUP-001 ? |
| ms-12 | no-answer | ✅ | ✅ | — | — | document | Quelle est la durée de garantie de la référence REF-9999 selon sa fiche technique ? |

## Échecs à analyser

### ms-09 — Pour le fournisseur SUP-000 : quelle est la note de son audit 2026, combien de commandes ERP ont au moins 10 jours de retard, et dans quel pays est-il basé ?

- Attendu : [] · manquant : []
- Agents : [] · sources choisies : None · références : None
- Erreur : APIStatusError: Error code: 413 - Request too large for model `openai/gpt-oss-120b` in organization `org_01m96tad6ee6dsg6tj4vw61qj1` service tier `on_demand` on tokens per minute (TPM): Limit 8000, Requested 8733, please reduce your message size and try again. Need more tokens? Upgrade to Dev Tier t

### ms-10 — Combien de commandes du fournisseur SUP-001 sont en retard ?

- Attendu : [661.0] · manquant : [661.0]
- Agents : ['database'] · sources choisies : ['pg_orders'] · références : ['pg_orders']
- Réponse : "**Réponse :** Il y a **710** commandes du fournisseur **SUP-001** qui sont en retard.\n\n**Requête SQL utilisée :**\n```sql\nSELECT COUNT(*) AS late_orders\nFROM orders\nWHERE supplier_id = 'SUP-001'\n  AND (\n        (actual_delivery IS NOT NULL AND actual_delivery > expected_delivery)\n        OR (actual_delivery IS NULL AND expected_delivery < CURRENT_DATE)\n      );\n```"

### ms-11 — Quel est le chiffre d'affaires annuel du fournisseur SUP-001 ?

- Attendu : ['(refus)'] · manquant : ['(refus attendu)']
- Agents : ['database'] · sources choisies : ['pg_orders'] · références : ['pg_order_date', 'pg_orders']
- Réponse : "Le chiffre d'affaires annuel du fournisseur **SUP-001** pour l'année la plus récente (2026) est **23\u202f951\u202f399,92** (somme de `quantity * unit_price`).  \n\nRequête SQL utilisée :\n\n```sql\nSELECT EXTRACT(YEAR FROM order_date) AS year,\n       SUM(quantity * unit_price) AS revenue\nFROM orders\nWHERE supplier_id = 'SUP-001'\nGROUP BY year\nORDER BY year DESC\nLIMIT 1;\n```"

