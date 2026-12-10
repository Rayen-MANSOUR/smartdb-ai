# Contexte métier — NovaTel Networks (entreprise fictive)

> NovaTel Networks est **entièrement fictive**. Aucun nom, chiffre ou document ne provient d'une entreprise réelle. Toutes les données seront générées (graine fixe) ou rédigées par modèles de texte.

## 1. L'entreprise

NovaTel Networks est un intégrateur et mainteneur d'infrastructures de télécommunications en France. Elle déploie et entretient pour des opérateurs des sites mobiles (4G, 5G), des réseaux fibre et du matériel d'accès (routeurs, antennes). Elle achète le matériel à des équipementiers, le stocke dans des entrepôts régionaux et le pose ou le remplace lors d'interventions sur sites.

Périmètre initial : **Supply Chain**, **Achats**, **Maintenance**. Les autres fonctions (finance, RH, commercial) sont hors périmètre ; seul un budget achats simplifié est utilisé.

## 2. Domaines et responsabilités

| Domaine | Mission | Décisions typiques | Sources principales |
|---|---|---|---|
| Supply Chain | Garantir la disponibilité du matériel au bon endroit | Réapprovisionner, transférer entre entrepôts, ajuster les stocks de sécurité | PostgreSQL (stock, commandes), MinIO (consommation, prévisions), ERP (commandes ouvertes) |
| Achats | Sécuriser prix, délais et qualité fournisseur | Négocier, choisir un fournisseur, appliquer des pénalités | Contrats (SharePoint), prix (ERP/PG), audits fournisseurs (SharePoint) |
| Maintenance | Maintenir le parc installé en service | Planifier une intervention, choisir une pièce de remplacement | Interventions et parc (PG), fiches techniques et procédures (SharePoint) |

## 3. Utilisateurs types (persona)

Ils serviront au contrôle d'accès de la phase 7 (RBAC) ; ils sont déjà pris en compte dans la conception.

| Persona | Question typique |
|---|---|
| Responsable Supply Chain | « Quels produits risquent la rupture dans 30 jours et que prévoit le contrat fournisseur ? » |
| Acheteur | « Quels fournisseurs dépassent les délais de leur contrat et quelles pénalités s'appliquent ? » |
| Responsable Maintenance | « Pour cette panne, quelle pièce de remplacement validée est en stock ? » |
| Direction | « Quel est le risque fournisseur global ? » (vue consolidée) |

## 4. Indicateurs métier (KPI)

Taux de rupture (produits sous stock de sécurité) · couverture de stock en jours · OTIF (livraison à l'heure et complète) · retard moyen par fournisseur · écart prix payé / prix contractuel · coût des pénalités · MTBF/MTTR par famille · taux de panne par fournisseur · part de commandes mono-source · écart prévision / consommation.

## 5. Glossaire

| Terme | Définition |
|---|---|
| Référence (`product_id`) | Article du catalogue d'achat (ex. `REF-0072`) |
| Équipement installé (`asset_id`) | Exemplaire physique d'une référence posé sur un site, avec numéro de série |
| Site (`site_id`) | Emplacement réseau (pylône, shelter, NRO) où sont installés des équipements |
| Entrepôt (`warehouse_id`) | Lieu de stockage régional |
| Stock de sécurité | Quantité minimale à conserver pour absorber l'aléa de demande et de délai |
| Lead time | Délai entre commande et livraison |
| SLA contractuel | Délai de livraison maximal promis par le fournisseur dans le contrat |
| Substitution | Remplacement validé d'une référence par une autre (même fonction, compatibilité vérifiée) |
| Bon d'intervention (`wo_id`) | Ordre de travail de maintenance |
| Fin de vie (EOL) | Référence que le fabricant cesse de produire |

## 6. Relations entre les domaines

```
Fournisseur ──signe──▶ Contrat ──fixe──▶ prix / SLA / pénalités
     │                                     │
     └──livre──▶ Commande ──alimente──▶ Stock (entrepôt) ──approvisionne──▶ Intervention ──sur──▶ Équipement installé (site)
                    ▲                          ▲                                   │
              Prévision & consommation   Stock de sécurité                  Pièces consommées, cause de panne
```

Une question d'entreprise réaliste traverse presque toujours **deux domaines et au moins deux sources** : c'est ce que l'assistant doit savoir faire.

## 7. Rôle de chaque source

Chaque donnée a **une source de vérité** pour éviter les contradictions artificielles :

| Source | Source de vérité pour | Type de contenu |
|---|---|---|
| PostgreSQL (`telecom`) | Référentiels (produits, fournisseurs, entrepôts, sites), historique transactionnel (commandes, stock, interventions, incidents) | Tables relationnelles |
| MinIO (`datalake`) | Séries temporelles volumineuses et exports analytiques (consommation, prévisions, historique de prix, alarmes réseau) | CSV, Excel, Parquet |
| SharePoint simulé | Connaissance non structurée : contrats, fiches techniques, procédures, rapports d'audit, politique d'achat | PDF, Word, Excel |
| API ERP simulée | **État courant** des flux : commandes ouvertes, expéditions et dates prévues, réceptions, factures, prix catalogue en vigueur | JSON via HTTP |

Règle de lecture : pour l'**état présent** d'une commande ouverte, l'ERP fait foi ; pour l'**historique** (commandes closes), PostgreSQL fait foi. Les deux se recoupent volontairement sur `po_number` pour permettre des croisements et détecter des écarts.

## 8. Scénarios métier de croisement

Chaque scénario nomme les sources et la clé de jointure. Ils seront la base du benchmark V2 (phase 8) ; au moins deux questions de test seront dérivées de chacun.

| # | Scénario | Sources croisées | Clés |
|---|---|---|---|
| S1 | Produits sous stock de sécurité dont le délai réel dépasse le SLA du contrat | PG (`inventory`, `orders`) + contrat PDF/`contracts` | `product_id`, `supplier_id`, `contract_id` |
| S2 | Pénalités de retard dues : commandes en retard × clause de pénalité du contrat | PG (`orders`) + contrat PDF | `po_number`, `contract_id` |
| S3 | Pièce en rupture : quelle substitution validée, et est-elle en stock ? | Procédure DOCX + PG (`inventory`, `product_substitutions`) | `product_id`, `sub_id` |
| S4 | Besoin d'achat 2027 : prévision − (stock + commandes ouvertes) | MinIO (prévision Parquet) + PG (stock) + ERP (commandes ouvertes) | `product_id` |
| S5 | Commandes ouvertes dont l'ETA ERP dépasse la date de besoin d'une intervention planifiée | ERP + PG (`work_orders`) | `product_id`, `wo_id` |
| S6 | Pièces les plus consommées en maintenance corrective et couverture par le stock du site | PG (`work_order_parts`, `inventory`) + fiche technique (MTBF) | `product_id`, `site_id` |
| S7 | Fiabilité déclarée vs fiabilité mesurée vs conclusions de l'audit fournisseur | PG (`suppliers`, `orders`) + rapport d'audit DOCX | `supplier_id` |
| S8 | Écart entre prix payé, prix contractuel et prix catalogue ERP | PG (`orders`) + `contract_items` + ERP (price-lists) | `product_id`, `contract_id` |
| S9 | Équipements installés concernés par un avis du fabricant (firmware, limite thermique) dans la fiche technique | Fiche technique PDF + PG (`assets`, `sites`) | `product_id`, `asset_id`, `site_id` |
| S10 | Références en fin de vie (EOL) encore commandées, en stock ou installées | Fiche technique PDF + PG + ERP | `product_id` |
| S11 | Risque de dépendance : produits critiques sans substitut validé chez un autre fournisseur | PG (`products`, `product_substitutions`) + politique d'achat PDF | `product_id`, `supplier_id` |
| S12 | Facture ≠ réception ≠ commande : écarts de facturation | ERP (invoices, receipts) + PG (`orders`) | `po_number` |
| S13 | Consommation maintenance vs consommation globale : le stock d'un site couvre-t-il 3 mois d'interventions prévues ? | MinIO (consommation) + PG (`work_orders`, `inventory`) | `product_id`, `site_id` |
| S14 | Dépenses réelles vs budget achats par famille | Excel budget (SharePoint) + PG (`orders`) | `family_code`, année |

## 9. Hors périmètre (explicite)

Données personnelles réelles, tarifs ou documents d'opérateurs réels, coordonnées GPS réelles de sites existants (les sites seront des villes + codes fictifs), temps réel.
