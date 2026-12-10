# Comparaison des modèles

Même jeu de 21 questions. La colonne « Données » indique la version des données (`v1` : données synthétiques d'origine, `v2-…` : NovaTel) : ne comparez deux lignes que si seule une colonne change. Voir `docs/benchmarks/` pour le détail et l'analyse des échecs.

| Modèle | Données | Questions | Précision | Routage OK | Critic alerte | Erreurs | Durée moy. | Appels d'outils | |
|---|---|---|---|---|---|---|---|---|---|
| `groq/openai/gpt-oss-120b` | v2-small-mcp-http | 21 | 21/21 (100%) | 20/21 | 0 | 0 | 19.0 s | 1.6 | [détail](benchmarks/groq__openai-gpt-oss-120b__v2-small-mcp-http.md) |
| `groq/openai/gpt-oss-120b` | v2-small | 21 | 21/21 (100%) | 20/21 | 0 | 0 | 16.4 s | 1.7 | [détail](benchmarks/groq__openai-gpt-oss-120b__v2-small.md) |
| `groq/openai/gpt-oss-120b` | v1 | 21 | 20/21 (95%) | 20/21 | 2 | 0 | 15.6 s | 2.0 | [détail](benchmarks/groq__openai-gpt-oss-120b.md) |
