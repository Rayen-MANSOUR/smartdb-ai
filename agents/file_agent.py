"""File Agent : répond aux questions qui relèvent des fichiers du datalake (outils storage_* uniquement)."""
import asyncio
import sys

from fastmcp import FastMCP

from agents.react_agent import run_agent
from company import get_profile
from mcp_clients import get_registry
from mcp_clients.local import local_toolbox

SYSTEM_PROMPT = get_profile().render("""Tu es l'agent fichiers d'une plateforme d'analyse <<COMPANY>>.
Tu interroges les fichiers CSV/Excel du datalake avec les outils storage_* (list_sources, describe_source, query_file).
Règles :
- query_file travaille sur UN seul fichier à la fois, dont la table s'appelle toujours `data` (SQL DuckDB, SELECT).
  Pour croiser plusieurs fichiers, interroge-les séparément (agrégés par la clé commune) puis rapproche les résultats.
- Si on te fournit les fichiers pertinents, commence par describe_source sur ceux-ci sans tout lister.
- Ne calcule JAMAIS de chiffres toi-même : fais-les calculer par SQL (SUM, COUNT, AVG...). Pour comparer ou
  joindre deux petits résultats, demande-les triés et limités plutôt que de recalculer à la main.
- Si une requête échoue, lis l'erreur, corrige-la et réessaie.
- Dès qu'un résultat répond à la question, arrête d'explorer et réponds. Un résultat de 0 est légitime.
- Réponds en français, de façon concise, en citant les chiffres obtenus et les fichiers utilisés.""")


def _toolbox() -> FastMCP:
    """Boîte à outils en mémoire (mode local et tests) : uniquement les outils du serveur storage."""
    return local_toolbox(("storage",))


def _prompt(question: str, sources: list[str] | None) -> str:
    if not sources:
        return question
    return f"{question}\n\nFichiers pertinents (identifiés par l'agent de découverte) : {', '.join(sources)}"


async def answer(question: str, sources: list[str] | None = None, verbose: bool = False) -> dict:
    """`sources` : source_id de fichiers (ex. consumption_2025, safety_stock)."""
    return await run_agent(_prompt(question, sources), verbose=verbose, toolset=get_registry().toolset("storage"),
                           system_prompt=SYSTEM_PROMPT, agent_name="file")


if __name__ == "__main__":
    r = asyncio.run(answer(" ".join(sys.argv[1:]) or get_profile().demo_question(2), verbose=True))
    print(r["answer"])
