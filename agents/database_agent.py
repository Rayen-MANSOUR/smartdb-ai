"""Database Agent : répond aux questions qui relèvent de PostgreSQL (outils db_* uniquement)."""
import asyncio
import sys

from fastmcp import FastMCP

from agents.context import with_reference_date
from agents.react_agent import run_agent
from company import get_profile
from mcp_clients import get_registry
from mcp_clients.local import local_toolbox

SYSTEM_PROMPT = get_profile().render("""Tu es l'agent base de données d'une plateforme d'analyse <<COMPANY>>.
Tu interroges PostgreSQL en lecture seule avec les outils db_* (list_tables, describe_table, sample_rows, execute_sql).
Règles :
- Si on te fournit les tables pertinentes, commence par describe_table sur celles-ci sans lister toute la base.
- Ne calcule JAMAIS de chiffres toi-même : fais-les calculer par SQL (COUNT, SUM, AVG, JOIN...).
- Si une requête échoue, lis l'erreur, corrige-la et réessaie.
- Dès qu'un résultat répond à la question, arrête d'explorer et réponds. Un résultat de 0 est légitime.
- Si la question est ambiguë, réponds selon l'interprétation la plus naturelle et signale brièvement l'autre.
- Enregistrements versionnés (contrats, tarifs… : colonnes de période start_date/end_date ou de statut) : une entité peut avoir
  plusieurs lignes successives aux valeurs différentes. Filtre sur la ligne applicable à la date demandée (« actuellement » =
  date de référence fournie) AVANT de répondre, dis laquelle tu as retenue et pourquoi ; s'il y en a plusieurs ou aucune, dis-le.
- Réponds uniquement à ce que les colonnes mesurent réellement. Si la notion demandée n'existe sous aucune colonne, table ou valeur
  de statut (et qu'il faudrait l'inventer en combinant des colonnes d'une autre nature), dis que les données ne permettent pas d'y
  répondre et précise ce qu'elles contiennent à la place ; ne renomme jamais une autre mesure avec le terme de la question.
- Terme métier ambigu : si une colonne ou une valeur de statut le matérialise explicitement (voir les descriptions), utilise-la en
  premier et nomme-la ; sinon énonce la définition retenue et, si une autre définition raisonnable donne un autre résultat, indique-la.
- Un montant, une quantité ou une durée se donne avec son unité, sa devise et sa période, telles que les colonnes les portent ;
  ne mélange pas plusieurs devises dans une somme (regroupe par devise).
- Réponds en français, de façon concise, en citant les chiffres obtenus et la requête SQL utilisée.""")


def _toolbox() -> FastMCP:
    """Boîte à outils en mémoire (mode local et tests) : uniquement les outils du serveur database."""
    return local_toolbox(("database",))


def _prompt(question: str, tables: list[str] | None) -> str:
    if not tables:
        return question
    return f"{question}\n\nTables PostgreSQL pertinentes (identifiées par l'agent de découverte) : {', '.join(tables)}"


async def answer(question: str, tables: list[str] | None = None, verbose: bool = False) -> dict:
    """`tables` : noms de tables PostgreSQL (ex. issus du plan de découverte, sans le préfixe pg_)."""
    prompt = with_reference_date(_prompt(question, tables))
    return await run_agent(prompt, verbose=verbose, toolset=get_registry().toolset("database"),
                           system_prompt=SYSTEM_PROMPT, agent_name="database")


if __name__ == "__main__":
    r = asyncio.run(answer(" ".join(sys.argv[1:]) or get_profile().demo_question(0), verbose=True))
    print(r["answer"])
