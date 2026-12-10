# Évaluation de la récupération documentaire (sans LLM) — `final`

190 requêtes avec réponse dans le corpus + 8 sans réponse ; jeu dev/test par hachage (config choisie sur dev, test rapporté). Défauts retenus : modèle `onnx/model.onnx`, RRF k=10, poids dense 0.5, poids des identifiants 3.0.

## dev

| Variante | R@1 | R@3 | R@5 | P@5 | MRR | nDCG@5 | Rép.@5 | ms |
|---|---|---|---|---|---|---|---|---|
| baseline : search_documents du connecteur (mots-clés + contenu) | 0.653 | 0.694 | 0.694 | 0.148 | 0.687 | 0.686 | 0.659 | 663.2 |
| lexical [fp32] | 0.912 | 0.971 | 0.971 | 0.209 | 0.970 | 0.961 | 0.965 | 9.4 |
| dense [fp32] | 0.582 | 0.741 | 0.806 | 0.176 | 0.699 | 0.714 | 0.718 | 13.6 |
| hybrid [fp32] | 0.912 | 0.971 | 0.977 | 0.212 | 0.971 | 0.964 | 0.977 | 25.8 |
| hybrid + filtre de type OUTILLÉ [fp32] (borne haute : l'agent choisit le bon type) | 0.923 | 0.971 | 0.982 | 0.214 | 0.979 | 0.973 | 0.977 | 28.1 |
| hybrid rrf_k=10 poids dense=1.0 [fp32] | 0.894 | 0.971 | 0.994 | 0.219 | 0.963 | 0.966 | 0.977 | 26.7 |
| hybrid rrf_k=10 poids dense=0.5 [fp32] | 0.912 | 0.971 | 0.977 | 0.212 | 0.971 | 0.964 | 0.977 | 27.3 |
| hybrid rrf_k=10 poids dense=0.25 [fp32] | 0.935 | 0.971 | 0.971 | 0.209 | 0.982 | 0.970 | 0.965 | 26.8 |
| hybrid rrf_k=60 poids dense=0.5 [fp32] | 0.912 | 0.959 | 0.971 | 0.209 | 0.968 | 0.959 | 0.977 | 27.1 |
| hybrid rrf_k=60 poids dense=0.25 [fp32] | 0.912 | 0.971 | 0.971 | 0.209 | 0.970 | 0.961 | 0.965 | 26.5 |
| lexical id_boost=1.0 [fp32] | 0.900 | 0.947 | 0.947 | 0.205 | 0.955 | 0.941 | 0.941 | 10.0 |
| hybrid id_boost=1.0 rrf_k=10 poids dense=0.5 [fp32] | 0.865 | 0.959 | 0.965 | 0.209 | 0.943 | 0.939 | 0.953 | 25.9 |
| lexical id_boost=6.0 [fp32] | 0.759 | 0.959 | 0.971 | 0.209 | 0.881 | 0.895 | 0.965 | 8.9 |
| hybrid id_boost=6.0 rrf_k=10 poids dense=0.5 [fp32] | 0.876 | 0.971 | 0.977 | 0.212 | 0.953 | 0.951 | 0.977 | 25.7 |
| dense [int8] | 0.500 | 0.735 | 0.818 | 0.179 | 0.657 | 0.684 | 0.706 | 10.0 |
| hybrid [int8] | 0.912 | 0.971 | 0.977 | 0.212 | 0.971 | 0.964 | 0.977 | 20.2 |
| hybrid + filtre de type OUTILLÉ [int8] (borne haute : l'agent choisit le bon type) | 0.923 | 0.971 | 0.982 | 0.214 | 0.979 | 0.974 | 0.977 | 21.9 |
| hybrid rrf_k=10 poids dense=1.0 [int8] | 0.894 | 0.971 | 0.988 | 0.216 | 0.958 | 0.961 | 0.965 | 21.0 |
| hybrid rrf_k=10 poids dense=0.5 [int8] | 0.912 | 0.971 | 0.977 | 0.212 | 0.971 | 0.964 | 0.977 | 20.9 |
| hybrid rrf_k=10 poids dense=0.25 [int8] | 0.923 | 0.971 | 0.971 | 0.209 | 0.976 | 0.966 | 0.965 | 21.2 |
| hybrid rrf_k=60 poids dense=0.5 [int8] | 0.900 | 0.959 | 0.971 | 0.209 | 0.962 | 0.955 | 0.965 | 21.4 |
| hybrid rrf_k=60 poids dense=0.25 [int8] | 0.912 | 0.971 | 0.971 | 0.209 | 0.970 | 0.961 | 0.965 | 24.0 |
| lexical id_boost=1.0 [int8] | 0.900 | 0.947 | 0.947 | 0.205 | 0.955 | 0.941 | 0.941 | 8.9 |
| hybrid id_boost=1.0 rrf_k=10 poids dense=0.5 [int8] | 0.876 | 0.959 | 0.965 | 0.209 | 0.949 | 0.944 | 0.953 | 23.3 |
| lexical id_boost=6.0 [int8] | 0.759 | 0.959 | 0.971 | 0.209 | 0.881 | 0.895 | 0.965 | 9.8 |
| hybrid id_boost=6.0 rrf_k=10 poids dense=0.5 [int8] | 0.876 | 0.971 | 0.977 | 0.212 | 0.951 | 0.950 | 0.977 | 25.3 |

## test

| Variante | R@1 | R@3 | R@5 | P@5 | MRR | nDCG@5 | Rép.@5 | ms |
|---|---|---|---|---|---|---|---|---|
| baseline : search_documents du connecteur (mots-clés + contenu) | 0.595 | 0.648 | 0.657 | 0.139 | 0.638 | 0.637 | 0.600 | 623.5 |
| lexical [fp32] | 0.900 | 0.967 | 0.981 | 0.213 | 0.964 | 0.962 | 0.981 | 9.2 |
| dense [fp32] | 0.552 | 0.752 | 0.809 | 0.179 | 0.688 | 0.705 | 0.705 | 13.9 |
| hybrid [fp32] | 0.909 | 0.971 | 0.986 | 0.215 | 0.968 | 0.967 | 0.991 | 25.7 |
| hybrid + filtre de type OUTILLÉ [fp32] (borne haute : l'agent choisit le bon type) | 0.943 | 0.981 | 0.986 | 0.215 | 0.995 | 0.984 | 0.991 | 27.2 |
| hybrid rrf_k=10 poids dense=1.0 [fp32] | 0.890 | 0.971 | 0.986 | 0.215 | 0.956 | 0.959 | 0.962 | 26.7 |
| hybrid rrf_k=10 poids dense=0.5 [fp32] | 0.909 | 0.971 | 0.986 | 0.215 | 0.968 | 0.967 | 0.991 | 27.1 |
| hybrid rrf_k=10 poids dense=0.25 [fp32] | 0.919 | 0.967 | 0.981 | 0.213 | 0.974 | 0.969 | 0.991 | 28.1 |
| hybrid rrf_k=60 poids dense=0.5 [fp32] | 0.900 | 0.962 | 0.981 | 0.213 | 0.959 | 0.957 | 0.962 | 26.9 |
| hybrid rrf_k=60 poids dense=0.25 [fp32] | 0.900 | 0.957 | 0.981 | 0.213 | 0.960 | 0.959 | 0.981 | 26.9 |
| lexical id_boost=1.0 [fp32] | 0.867 | 0.909 | 0.924 | 0.202 | 0.923 | 0.912 | 0.924 | 10.9 |
| hybrid id_boost=1.0 rrf_k=10 poids dense=0.5 [fp32] | 0.848 | 0.952 | 0.967 | 0.211 | 0.927 | 0.929 | 0.943 | 26.2 |
| lexical id_boost=6.0 [fp32] | 0.748 | 0.957 | 0.981 | 0.213 | 0.873 | 0.893 | 0.981 | 9.1 |
| hybrid id_boost=6.0 rrf_k=10 poids dense=0.5 [fp32] | 0.890 | 0.971 | 0.986 | 0.215 | 0.957 | 0.959 | 0.991 | 26.6 |
| dense [int8] | 0.490 | 0.705 | 0.829 | 0.183 | 0.652 | 0.680 | 0.695 | 10.1 |
| hybrid [int8] | 0.900 | 0.967 | 0.981 | 0.213 | 0.963 | 0.961 | 0.991 | 20.9 |
| hybrid + filtre de type OUTILLÉ [int8] (borne haute : l'agent choisit le bon type) | 0.943 | 0.981 | 0.986 | 0.215 | 0.994 | 0.983 | 0.991 | 21.4 |
| hybrid rrf_k=10 poids dense=1.0 [int8] | 0.881 | 0.967 | 0.986 | 0.215 | 0.954 | 0.955 | 0.971 | 21.9 |
| hybrid rrf_k=10 poids dense=0.5 [int8] | 0.900 | 0.967 | 0.981 | 0.213 | 0.963 | 0.961 | 0.991 | 21.9 |
| hybrid rrf_k=10 poids dense=0.25 [int8] | 0.919 | 0.967 | 0.981 | 0.213 | 0.972 | 0.967 | 0.981 | 21.0 |
| hybrid rrf_k=60 poids dense=0.5 [int8] | 0.890 | 0.957 | 0.981 | 0.213 | 0.954 | 0.954 | 0.981 | 21.8 |
| hybrid rrf_k=60 poids dense=0.25 [int8] | 0.890 | 0.967 | 0.981 | 0.213 | 0.956 | 0.956 | 0.991 | 23.1 |
| lexical id_boost=1.0 [int8] | 0.867 | 0.909 | 0.924 | 0.202 | 0.923 | 0.912 | 0.924 | 8.9 |
| hybrid id_boost=1.0 rrf_k=10 poids dense=0.5 [int8] | 0.819 | 0.938 | 0.981 | 0.213 | 0.912 | 0.923 | 0.971 | 23.2 |
| lexical id_boost=6.0 [int8] | 0.748 | 0.957 | 0.981 | 0.213 | 0.873 | 0.893 | 0.981 | 9.5 |
| hybrid id_boost=6.0 rrf_k=10 poids dense=0.5 [int8] | 0.881 | 0.967 | 0.981 | 0.213 | 0.952 | 0.952 | 0.991 | 24.8 |

## Par catégorie (jeu complet) : MRR / Recall@5

| Catégorie | baseline : search_documents du connecteur | lexical [fp32] | dense [fp32] | hybrid [fp32] |
|---|---|---|---|---|
| audit_name | 0.05 / 0.06 | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 / 1.00 |
| contract_id | 1.00 / 1.00 | 1.00 / 1.00 | 0.60 / 0.65 | 0.99 / 1.00 |
| contract_supplier | 0.00 / 0.00 | 0.68 / 0.62 | 0.58 / 1.00 | 0.70 / 0.71 |
| datasheet_id | 1.00 / 1.00 | 1.00 / 1.00 | 0.65 / 0.83 | 0.97 / 1.00 |
| datasheet_name | 0.00 / 0.00 | 0.90 / 1.00 | 0.81 / 0.96 | 1.00 / 1.00 |
| maintenance_semantic | 0.33 / 0.42 | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 / 1.00 |
| policy | 0.50 / 0.50 | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 / 1.00 |
| substitution | 0.94 / 1.00 | 1.00 / 1.00 | 0.47 / 0.56 | 1.00 / 1.00 |

## Index

```json
{
 "fp32": {
  "model_load_s": 9.07,
  "index_s": 19.27,
  "passages": 348,
  "passages_per_s": 18.1,
  "abstention_scores": {
   "dense": {
    "negatives": {
     "min": 0.799,
     "median": 0.83,
     "max": 0.887
    },
    "positives": {
     "min": 0.855,
     "median": 0.885,
     "max": 0.911
    }
   },
   "lexical": {
    "negatives": {
     "min": 0.914,
     "median": 4.816,
     "max": 20.999
    },
    "positives": {
     "min": 14.405,
     "median": 20.283,
     "max": 39.878
    }
   }
  }
 },
 "int8": {
  "model_load_s": 1.13,
  "index_s": 14.9,
  "passages": 348,
  "passages_per_s": 23.4,
  "abstention_scores": {
   "dense": {
    "negatives": {
     "min": 0.803,
     "median": 0.831,
     "max": 0.887
    },
    "positives": {
     "min": 0.856,
     "median": 0.884,
     "max": 0.913
    }
   },
   "lexical": {
    "negatives": {
     "min": 0.914,
     "median": 4.816,
     "max": 20.999
    },
    "positives": {
     "min": 14.405,
     "median": 20.283,
     "max": 39.878
    }
   }
  }
 }
}
```
