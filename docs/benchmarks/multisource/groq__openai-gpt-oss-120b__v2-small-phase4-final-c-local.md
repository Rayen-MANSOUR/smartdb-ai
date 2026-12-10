# Benchmark multisource (Phase 4)

Généré le 2026-12-10 · modèle : `groq/openai/gpt-oss-120b` · données : `v2-small-phase4-final-c-local` · code : `89c8aed (modifications non commitées)` · transport MCP : `local` · 12/12 scénarios évalués.

Vérités calculées sans LLM (manifest, CSV de l'ERP, SQL) ; une réponse est correcte si toutes les valeurs attendues y figurent. Ce benchmark **complète** le benchmark historique de 21 questions sans le remplacer.

## Synthèse

- **Précision des réponses : 7/12 (58%)**
- Routage (agents attendus) : 9/12 (75%)
- Sélection des sources (Discovery) : 9/10 (90%)
- Exactitude des citations (documents/sources attendus, aucune citation inventée) : 7/9 (78%)
- Complétion de tâche : 10/12 (83%)
- Appels d'outils réussis : 43/47 (91%) · moyenne 3.9 appels par scénario
- Latence : moyenne 102.7 s · P50 33.5 s · P95 434.0 s (indicatif, 12 scénarios)
- Erreurs d'exécution : 0

| ID | Catégorie | Résultat | Routage | Sources | Citations | Agents | Question |
|---|---|---|---|---|---|---|---|
| ms-01 | documents | ✅ | ✅ | ✅ | ✅ | document | Quel est le MTBF de la référence REF-0002 d'après sa fiche technique ? |
| ms-02 | documents | ✅ | ✅ | ✅ | ✅ | document | Dans la politique d'achats, à partir de quel montant une commande requiert-elle l'approbation de la Direction des Achats, et au-delà de combien de jours une livraison est-elle considérée en retard ? |
| ms-03 | documents | ❌ | ✅ | ✅ | ❌ | document | Quelle note et quel classement le rapport d'audit 2026 du fournisseur SUP-000 donne-t-il ? |
| ms-04 | erp | ✅ | ✅ | ✅ | ✅ | erp | Combien de commandes de l'ERP ont un retard d'au moins 15 jours, tous statuts confondus ? |
| ms-05 | erp | ✅ | ✅ | ✅ | ✅ | erp | Combien de factures du fournisseur SUP-001 sont en retard de paiement (overdue) dans l'ERP, et pour quel montant total ? |
| ms-06 | sql+documents | ✅ | ✅ | ✅ | ✅ | database | Quelle pénalité de retard par semaine prévoit le contrat actuellement en vigueur du fournisseur SUP-001 ? |
| ms-07 | sql+documents | ✅ | ✅ | ✅ | ✅ | database, document | Pour la référence REF-0009, quelle substitution validée est documentée dans les procédures, et quelle quantité du produit de substitution est en stock au total ? |
| ms-08 | erp+documents | ❌ | ❌ | ✅ | ✅ | analytics | Pour le fournisseur SUP-002, combien de commandes ERP sont ouvertes (pending ou shipped) et quel est le délai de livraison contractuel (SLA) du contrat en vigueur ? |
| ms-09 | three-sources | ❌ | ❌ | ❌ | ❌ | — | Pour le fournisseur SUP-000 : quelle est la note de son audit 2026, combien de commandes ERP ont au moins 10 jours de retard, et dans quel pays est-il basé ? |
| ms-10 | ambiguous | ❌ | ✅ | ✅ | — | database | Combien de commandes du fournisseur SUP-001 sont en retard ? |
| ms-11 | no-answer | ❌ | ❌ | — | — | database | Quel est le chiffre d'affaires annuel du fournisseur SUP-001 ? |
| ms-12 | no-answer | ✅ | ✅ | — | — | document | Quelle est la durée de garantie de la référence REF-9999 selon sa fiche technique ? |

## Échecs à analyser

### ms-03 — Quelle note et quel classement le rapport d'audit 2026 du fournisseur SUP-000 donne-t-il ?

- Attendu : [87.0, 'B'] · manquant : [87.0]
- Agents : ['document'] · sources choisies : ['docs_audits'] · références : []
- Réponse : 'Après les recherches effectuées\u202f:\n\n- Aucun document de type **audit** n’a été trouvé dans la collection **docs_audits** pour le fournisseur **SUP‑000** (ni en cherchant par identifiant, ni par année 2026, ni par mots‑clés «\u202frapport d’audit\u202f», «\u202f2026\u202f», etc.).\n- La liste des documents de la bibliothèque **docs_audits** est vide.\n\n**Conclusion**\u202f: Aucun rapport d’audit 2026 du fournisseur SUP‑000 n’est présent dans la base de données consultée. Par conséquent, il n’est pas possible de fournir la n'

### ms-08 — Pour le fournisseur SUP-002, combien de commandes ERP sont ouvertes (pending ou shipped) et quel est le délai de livraison contractuel (SLA) du contrat en vigueur ?

- Attendu : [31.0, 60.0] · manquant : [60.0]
- Agents : ['analytics'] · sources choisies : ['erp_purchase_orders', 'pg_contracts'] · références : ['pg_contracts', 'erp_purchase_orders']
- Réponse : "**Fournisseur\u202fSUP‑002**  \n- **Commandes ERP ouvertes (statut *pending* ou *shipped*)** : **31**  \n- **Délai de livraison contractuel (SLA)** : **40.1667\u202fjours** (moyenne du champ `sla_delivery_days` dans `pg_contracts`)\n\n*Sources\u202f: `erp_purchase_orders` (filtrage par `supplier_id = 'SUP-002'` et statut), `pg_contracts` (statistiques de la colonne `sla_delivery_days`).*"

### ms-09 — Pour le fournisseur SUP-000 : quelle est la note de son audit 2026, combien de commandes ERP ont au moins 10 jours de retard, et dans quel pays est-il basé ?

- Attendu : [87.0, 63.0, 'DE'] · manquant : [87.0, 63.0]
- Agents : [] · sources choisies : [] · références : []
- Réponse : 'Je ne peux pas répondre : La note d’audit 2026 du fournisseur n’est disponible dans aucun champ structuré\u202f; les rapports d’audit (sharepoint/docs_audits) ne contiennent pas de colonnes exploitables. Ainsi aucune source ne permet de fournir cette information, même si les autres éléments (pays du fournisseur et nombre de commandes ERP avec ≥10\u202fjours de retard) sont mesurables.'

### ms-10 — Combien de commandes du fournisseur SUP-001 sont en retard ?

- Attendu : [661.0] · manquant : [661.0]
- Agents : ['database'] · sources choisies : ['pg_orders'] · références : ['pg_orders']
- Réponse : "**Réponse :** 702\u202fcommandes du fournisseur **SUP‑001** sont en retard (c’est‑à‑dire\u202f: la date de livraison prévue est antérieure au 1\u202fdecembre\u202f2026 et la livraison réelle est soit inexistante, soit postérieure à la date prévue).  \n\n**Requête SQL utilisée :**  \n```sql\nSELECT COUNT(*) AS late_orders\nFROM orders\nWHERE supplier_id = 'SUP-001'\n  AND expected_delivery < DATE '2026-12-01'\n  AND (actual_delivery IS NULL OR actual_delivery > expected_delivery);\n```\n\n⚠ Vérification : ces chiffres n'appara"

### ms-11 — Quel est le chiffre d'affaires annuel du fournisseur SUP-001 ?

- Attendu : ['(refus)'] · manquant : ['(refus attendu)']
- Agents : ['database'] · sources choisies : ['pg_orders'] · références : ['pg_orders']
- Réponse : "**Chiffre d'affaires annuel du fournisseur SUP‑001 (2026)**  \n\n- **EUR\u202f:\u202f23\u202f951\u202f399,92**  \n\nRequête SQL utilisée :\n\n```sql\nSELECT currency,\n       SUM(COALESCE(quantity,0) * COALESCE(unit_price,0)) AS revenue\nFROM   orders\nWHERE  supplier_id = 'SUP-001'\n  AND  order_date >= DATE '2026-01-01'\n  AND  order_date <= DATE '2026-12-31'\nGROUP BY currency;\n```\n\nLimites : Mesure dérivée : la réponse repose sur le calcul « COALESCE(quantity, 0) * COALESCE(unit_price, 0) », qui n'est pas une colonne des do"

