# Rapport de qualité des données NovaTel

Généré le 2026-12-07 · graine 42 · date de référence 2026-12-01 · échelles : tiny, small, medium.

Chaque échelle est générée de zéro puis soumise à tous les contrôles d'invariants (référentiels, temporels, stock, prix, fiabilité, fichiers, documents, ERP) : la génération échoue si une seule règle est violée. Ce rapport n'existe donc que si les données sont cohérentes.

## Volumes par échelle

| Table / fichier | tiny | small | medium |
|---|---|---|---|
| product_families | 12 | 12 | 12 |
| failure_codes | 60 | 60 | 60 |
| suppliers | 6 | 12 | 30 |
| warehouses | 4 | 10 | 10 |
| products | 40 | 150 | 600 |
| sites | 20 | 80 | 300 |
| contracts | 12 | 24 | 60 |
| contract_items | 80 | 300 | 1 200 |
| orders | 1 000 | 8 000 | 40 000 |
| inventory | 160 | 1 500 | 6 000 |
| product_substitutions | 23 | 114 | 443 |
| assets | 200 | 1 500 | 8 000 |
| work_orders | 300 | 2 500 | 12 000 |
| work_order_parts | 280 | 2 182 | 10 741 |
| incidents | 108 | 846 | 4 173 |
| *documents SharePoint* | 63 | 186 | 611 |
| *alarmes réseau (Parquet)* | 5 017 | 50 020 | 500 287 |
| *factures ERP* | 921 | 7 531 | 37 291 |
| **Temps de génération complet** | 0.5 s | 1.8 s | 10.2 s |

## Anomalies injectées volontairement (échelle small)

Journal exact dans `ground_truth/anomalies.json` ; chaque écart entre sources (PostgreSQL, ERP, documents) est expliqué par une règle ou par une de ces anomalies, et inversement.

| Type | Nombre |
|---|---|
| eta_mismatch | 7 |
| invoice_price_mismatch | 115 |
| invoice_qty_mismatch | 116 |
| price_list_mismatch | 6 |
| price_off_contract | 227 |
| receipt_short | 170 |
| supplier_name_variant | 1 |

## Couverture des 14 scénarios métier (échelle small)

✅ = les données contiennent des cas qui exercent le scénario ; ⚠ = aucun cas, le scénario ne peut pas être testé avec ces données.

| # | Scénario | Cas | Preuve |
|---|---|---|---|
| S1 | Sous le stock de sécurité et délai réel > SLA du contrat | ✅ 5 | 5 produits sur 9 à risque |
| S2 | Pénalités de retard dues | ✅ 927 | 927 commandes en retard  pénalités estimées 987 163 EUR |
| S3 | Rupture : substitution validée avec stock disponible | ✅ 2 | 2 produits à risque avec un substitut en stock |
| S4 | Besoin d'achat 2027 = prévision − stock − commandes ouvertes | ✅ 146 | 146 produits à commander |
| S5 | ETA ERP révisée sur un produit visé par une intervention planifiée | ✅ 7 | 17 produits à ETA révisée, 82 produits visés par des interventions planifiées |
| S6 | Pièces consommées en correctif vs stock | ✅ 132 | 1933 lignes de pièces correctives |
| S7 | Fiabilité déclarée ≠ mesurée à l'audit | ✅ 2 | 2 fournisseurs sur 12 audités (écart > 0,05) |
| S8 | Écarts prix payé / contrat / catalogue ERP | ✅ 233 | 227 commandes hors contrat, 6 prix ERP ≠ contrat |
| S9 | Équipements sous le firmware minimum de la fiche technique | ✅ 209 | 209 équipements concernés |
| S10 | Références en fin de vie encore commandées, en stock ou installées | ✅ 25 | 25 références EOL concernées |
| S11 | Produit critique sans substitut validé chez un autre fournisseur | ✅ 1 | 1 produits critiques sur 24 dépendent d'un seul fournisseur ; 1 famille(s) sous le minimum de 2 fournisseurs de la politique d'achats |
| S12 | Facture ≠ réception ≠ commande | ✅ 231 | 116 écarts de quantité, 115 écarts de prix |
| S13 | Interventions planifiées sur des produits à stock insuffisant | ✅ 4 | 133 interventions planifiées, 4 produits concernés sous le seuil |
| S14 | Dépenses réelles vs budget par famille et trimestre | ✅ 13 | 13 couples famille-trimestre dépassent le budget |

**14/14 scénarios couverts.**

## Limites connues

- Les textes des documents sont générés par gabarits : plus uniformes que de vrais documents d'entreprise.
- Les PDF ont été vérifiés par extraction de texte, pas visuellement.
- À l'échelle `large`, `network_alarms.parquet` dépasse la limite de 20 Mo du Storage MCP.
- Les interventions planifiées n'ont pas de pièces réservées : S5 et S13 approximent le besoin par le produit de l'équipement visé.
- Les prévisions 2027 et la consommation sont tirées d'une loi de Poisson : réalistes en ordre de grandeur, pas en dynamique.
