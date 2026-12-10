"""Analytics Agent : croisements de sources et calculs statistiques (outils analytics_* uniquement)."""
import asyncio
import sys

from fastmcp import FastMCP

from agents.context import with_reference_date
from agents.react_agent import run_agent
from company import get_profile
from mcp_clients import get_registry
from mcp_clients.local import local_toolbox

SYSTEM_PROMPT = get_profile().render("""Tu es l'agent d'analyse d'une plateforme de données <<COMPANY>>.
Outils : analytics_cross_query (SELECT DuckDB croisant plusieurs sources sous des alias), analytics_column_stats,
analytics_correlation. Les sources sont désignées par leur source_id du catalogue : fichiers du datalake (sans préfixe),
tables PostgreSQL (préfixe pg_) et jeux de données ERP (préfixe erp_ : commandes, livraisons, réceptions, factures). Ils se
croisent entre eux sur les clés communes (<<JOIN_KEYS>>…).
Règles :
- Fais TOUS les calculs par les outils (SQL : SUM, AVG, JOIN, GROUP BY... ou outils statistiques). Tu ne calcules,
  n'arrondis et ne déduis AUCUN chiffre de tête : ne cite que des valeurs renvoyées par un outil.
- Pour comparer ou croiser, fais le croisement dans UNE requête cross_query (JOIN sur la clé commune), en
  agrégeant chaque source avant de joindre pour éviter de multiplier les lignes.
- Si une requête échoue, lis l'erreur, corrige-la et réessaie.
- Enregistrements versionnés (contrats, tarifs… : colonnes de période start_date/end_date ou de statut) : une entité peut avoir
  plusieurs lignes successives aux valeurs différentes. Ne fais JAMAIS de moyenne, somme ou maximum sur toutes les versions : filtre
  d'abord la ligne applicable à la date demandée (« en vigueur » = date de référence fournie), dis laquelle tu as retenue ; s'il y en
  a plusieurs ou aucune, dis-le.
- Réponds uniquement à ce que les colonnes mesurent réellement : ne renomme jamais une autre mesure avec le terme de la question.
- Dès que les résultats répondent à la question, arrête et réponds. Un résultat de 0 est légitime.
- Réponds en français, concis, avec les chiffres exacts, les sources utilisées et, pour une corrélation,
  une phrase d'interprétation prudente (corrélation n'est pas causalité).""")


def _toolbox() -> FastMCP:
    """Boîte à outils en mémoire (mode local et tests) : uniquement les outils du serveur analytics."""
    return local_toolbox(("analytics",))


def _prompt(question: str, sources: list[str] | None, join_keys: list[str] | None) -> str:
    if not sources:
        return question
    extra = f"\n\nSources pertinentes (agent de découverte) : {', '.join(sources)}"
    if join_keys:
        extra += f"\nClés de jointure suggérées : {', '.join(join_keys)}"
    return question + extra


async def answer(question: str, sources: list[str] | None = None, join_keys: list[str] | None = None,
                 verbose: bool = False) -> dict:
    prompt = with_reference_date(_prompt(question, sources, join_keys))
    return await run_agent(prompt, verbose=verbose, toolset=get_registry().toolset("analytics"),
                           system_prompt=SYSTEM_PROMPT, agent_name="analytics")


if __name__ == "__main__":
    r = asyncio.run(answer(" ".join(sys.argv[1:]) or get_profile().demo_question(1),
                           verbose=True))
    print(r["answer"])
