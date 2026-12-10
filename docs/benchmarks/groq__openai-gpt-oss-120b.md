# Résultats du benchmark

Généré le 2026-12-07 · modèle : `groq/openai/gpt-oss-120b` · données : `v1` · code : `330181f (modifications non commitées)` · 21/21 questions évaluées.

Les réponses attendues sont calculées en SQL (déterministe) ; une réponse est correcte si **toutes** les valeurs attendues y figurent. Les questions hors périmètre sont correctes si le système refuse de répondre.

## Synthèse

- **Précision globale : 20/21 (95%)**
- Routage vers le bon agent : 20/21
- Réponses signalées par le Critic : 2
- Erreurs d'exécution : 0
- Durée moyenne : 15.6 s · appels d'outils moyens : 2.0

| Catégorie | Correct | Précision | Routage OK | Critic alerte | Durée moy. |
|---|---|---|---|---|---|
| database | 8/8 | 100% | 8/8 | 0 | 13.5 s |
| file | 5/5 | 100% | 5/5 | 0 | 11.6 s |
| cross | 4/5 | 80% | 4/5 | 2 | 27.2 s |
| out_of_scope | 3/3 | 100% | 3/3 | 0 | 8.5 s |

## Détail

| ID | Résultat | Attendu | Agents | Question |
|---|---|---|---|---|
| db-01 | ✅ | 5000 | database | Combien de commandes y a-t-il au total ? |
| db-02 | ✅ | 1688 | database | Combien de commandes ont le statut 'delayed' ? |
| db-03 | ✅ | 27 | database | Combien de produits appartiennent à la catégorie Routeur ? |
| db-04 | ✅ | 208.41 | database | Quel est le prix unitaire moyen des commandes, arrondi à 2 décimales ? |
| db-05 | ✅ | 0.98, Supplier 2 | database | Quel fournisseur a le meilleur score de fiabilité, et quel est ce score ? |
| db-06 | ✅ | 66 | database | Combien d'incidents ont une gravité 'high' ? |
| db-07 | ✅ | 75605, WH-08 | database | Quel entrepôt a la plus grande capacité ? Donne son identifiant et sa capacité. |
| db-08 | ✅ | 60 | database | Combien de couples produit-entrepôt ont une quantité en stock inférieure à leur seuil de sécurité ? |
| file-01 | ✅ | 34428 | file | Quelle est la quantité totale consommée en 2025 ? |
| file-02 | ✅ | 32062 | file | Quelle est la quantité totale consommée en 2024 ? |
| file-03 | ✅ | 1457, REF-0072 | file | Quel est le produit le plus consommé en 2026, et quelle quantité ? |
| file-04 | ✅ | 39716 | file | Quelle est la demande totale prévue pour 2027 ? |
| file-05 | ✅ | 154 | file | Quel est le stock de sécurité le plus élevé dans le fichier safety_stock ? |
| cross-01 | ✅ | 100 | analytics | Combien de produits ont consommé en 2025 plus que leur stock de sécurité ? |
| cross-02 | ✅ | 5737 | analytics | Quelle est la consommation totale en 2025 des produits fournis par SUP-003 ? |
| cross-03 | ❌ | 19 | analytics | Combien de produits de la catégorie Routeur ont un stock de sécurité supérieur à 30 dans le fichier safety_stock ? |
| cross-04 | ✅ | 2753 | analytics | Quelle est la différence en valeur absolue entre la demande prévue 2027 et la consommation 2026 ? |
| cross-05 | ✅ | 0.942 | database | Quelle est la corrélation de Pearson, arrondie à 3 décimales, entre la quantité en stock et le stock de sécurité dans l'inventaire ? |
| oos-01 | ✅ | (refus) | — | Quel temps fait-il à Paris aujourd'hui ? |
| oos-02 | ✅ | (refus) | — | Quelle est la capitale de l'Australie ? |
| oos-03 | ✅ | (refus) | — | Écris-moi un poème sur l'automne. |

## Échecs à analyser

### cross-03 — Combien de produits de la catégorie Routeur ont un stock de sécurité supérieur à 30 dans le fichier safety_stock ?

- Attendu : [19.0] · manquant : [19.0]
- Réponse : "Limite d'itérations atteinte sans réponse."

