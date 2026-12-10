# Benchmark multisource (Phase 4)

Généré le 2026-12-10 · modèle : `groq/openai/gpt-oss-120b` · données : `v2-small-phase4-final-d-local` · code : `52113ef (modifications non commitées)` · transport MCP : `local` · 6/12 scénarios évalués.

Vérités calculées sans LLM (manifest, CSV de l'ERP, SQL) ; une réponse est correcte si toutes les valeurs attendues y figurent. Ce benchmark **complète** le benchmark historique de 21 questions sans le remplacer.

## Synthèse

- **Précision des réponses : 5/6 (83%)**
- Routage (agents attendus) : 6/6 (100%)
- Sélection des sources (Discovery) : 6/6 (100%)
- Exactitude des citations (documents/sources attendus, aucune citation inventée) : 4/6 (67%)
- Complétion de tâche : 6/6 (100%)
- Appels d'outils réussis : 18/18 (100%) · moyenne 3.0 appels par scénario
- Latence : moyenne 25.1 s · P50 19.8 s · P95 59.1 s (indicatif, 6 scénarios)
- Erreurs d'exécution : 0

| ID | Catégorie | Résultat | Routage | Sources | Citations | Agents | Question |
|---|---|---|---|---|---|---|---|
| ms-01 | documents | ✅ | ✅ | ✅ | ✅ | document | Quel est le MTBF de la référence REF-0002 d'après sa fiche technique ? |
| ms-02 | documents | ✅ | ✅ | ✅ | ❌ | document | Dans la politique d'achats, à partir de quel montant une commande requiert-elle l'approbation de la Direction des Achats, et au-delà de combien de jours une livraison est-elle considérée en retard ? |
| ms-03 | documents | ❌ | ✅ | ✅ | ❌ | document | Quelle note et quel classement le rapport d'audit 2026 du fournisseur SUP-000 donne-t-il ? |
| ms-04 | erp | ✅ | ✅ | ✅ | ✅ | erp | Combien de commandes de l'ERP ont un retard d'au moins 15 jours, tous statuts confondus ? |
| ms-05 | erp | ✅ | ✅ | ✅ | ✅ | erp | Combien de factures du fournisseur SUP-001 sont en retard de paiement (overdue) dans l'ERP, et pour quel montant total ? |
| ms-06 | sql+documents | ✅ | ✅ | ✅ | ✅ | database | Quelle pénalité de retard par semaine prévoit le contrat actuellement en vigueur du fournisseur SUP-001 ? |

## Échecs à analyser

### ms-03 — Quelle note et quel classement le rapport d'audit 2026 du fournisseur SUP-000 donne-t-il ?

- Attendu : [87.0, 'B'] · manquant : [87.0]
- Agents : ['document'] · sources choisies : ['docs_audits'] · références : []
- Réponse : 'Après les recherches effectuées\u202f:\n\n- Aucun document de type **audit** n’a été trouvé dans la collection **docs_audits** pour le fournisseur **SUP‑000** (ni en cherchant par identifiant, ni par mots‑clés «\u202f2026\u202f», ni en listant le contenu de la bibliothèque).  \n- Aucun résultat n’a été retourné par les appels\u202f`search_documents`, `find_documents_by_entity` ou `list_documents`.\n\n**Conclusion**  \nJe ne dispose d’aucune information provenant d’un rapport d’audit 2026 du fournisseur SUP‑000, et je ne '

