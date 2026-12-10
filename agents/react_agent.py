"""Agent ReAct unique : boucle LLM <-> outils MCP (base de données + datalake)."""
import asyncio
import json
import os
import sys

from fastmcp import FastMCP

from company import get_profile
from connectors.provenance import extract as extract_provenance
from llm.gateway import LLMGateway
from mcp_clients import McpAuthError, McpError, McpSourceDown, McpTimeout, McpUnavailable, ToolSet, get_registry
from mcp_clients.local import LocalToolSet, local_toolbox
from observability import request_context

MAX_ITERATIONS = 8
MAX_TOOL_CHARS = 6000
# Le plan gratuit du fournisseur refuse une requête de plus de 8000 tokens (413) : on garde le contexte envoyé sous ce budget estimé
# (3,2 caractères par token) en abrégeant les ANCIENS résultats d'outils ; le plus récent reste intact.
PROMPT_TOKEN_BUDGET = int(os.getenv("AGENT_PROMPT_TOKEN_BUDGET", 6000))
OLD_RESULT_KEEP_CHARS = 700
FINAL_NUDGE = ("Limite d'étapes atteinte. Réponds maintenant à la question avec uniquement les informations déjà obtenues par les "
               "outils ; précise ce qui n'a pas pu être vérifié. N'appelle plus aucun outil.")

SYSTEM_PROMPT = get_profile().render("""Tu es un assistant d'analyse de données pour <<COMPANY>>.
Tu disposes d'outils :
- db_* : base <<DB_HINT>>, lecture seule.
- storage_* : <<LAKE_HINT>>, table `data`.
Règles :
- Explore d'abord (list_tables / describe_table / list_sources) avant d'écrire une requête.
- Ne calcule JAMAIS de chiffres toi-même : fais-les calculer par SQL (SUM, COUNT, AVG...).
- Si un outil renvoie une erreur, corrige ta requête et réessaie.
- Dès qu'un résultat répond à la question, arrête d'explorer et réponds. Un résultat de 0 est légitime.
- Si la question est ambiguë, réponds selon l'interprétation la plus naturelle, puis signale brièvement l'autre
  interprétation possible (ex. stock total par produit vs stock par entrepôt) avec son chiffre si tu l'as.
- Réponds en français, de façon concise, en citant les chiffres obtenus et les sources utilisées.""")


SERVICE_DOWN_HINT = ("Cette source est indisponible : n'invente AUCUN chiffre à sa place, dis clairement à l'utilisateur "
                     "qu'elle est injoignable et ce qui n'a pas pu être vérifié.")


def build_toolbox() -> FastMCP:
    """Boîte à outils en mémoire (mode local, tests) : db + storage."""
    return local_toolbox(("database", "storage"))


def _tool_error(e: Exception) -> str:
    if isinstance(e, McpUnavailable | McpTimeout | McpAuthError | McpSourceDown):
        return f"ERREUR_SERVICE: {e}. {SERVICE_DOWN_HINT}"
    return f"ERREUR: {e}"


def estimate_tokens(messages: list[dict], tools: list[dict] | None) -> int:
    return int((len(json.dumps(messages, ensure_ascii=False, default=str)) + len(json.dumps(tools or [], ensure_ascii=False))) / 3.2)


def fit_budget(messages: list[dict], tools: list[dict] | None, budget: int = PROMPT_TOKEN_BUDGET) -> int:
    """Abrège, du plus ancien au plus récent, les résultats d'outils volumineux jusqu'à passer sous le budget. Retourne le nombre
    de résultats abrégés. Le dernier message n'est jamais modifié."""
    cut = 0
    for m in messages[:-1]:
        if estimate_tokens(messages, tools) <= budget:
            break
        if m.get("role") == "tool" and len(m["content"]) > OLD_RESULT_KEEP_CHARS:
            m["content"] = m["content"][:OLD_RESULT_KEEP_CHARS] + " … [ancien résultat abrégé pour tenir dans le contexte]"
            cut += 1
    return cut


async def run_agent(question: str, gateway: LLMGateway | None = None, verbose: bool = True,
                    server: FastMCP | None = None, system_prompt: str = SYSTEM_PROMPT,
                    max_iterations: int = MAX_ITERATIONS, toolset: ToolSet | None = None, agent_name: str = "react") -> dict:
    """Boucle ReAct générique. Les outils viennent de `toolset` (serveurs MCP distants ou locaux selon MCP_TRANSPORT) ;
    `server` (FastMCP en mémoire) reste accepté pour les appels historiques ; par défaut : db + storage."""
    gateway = gateway or LLMGateway()
    if toolset is None:
        toolset = LocalToolSet((), get_registry().settings, box=server) if server else get_registry().toolset("database", "storage")
    messages = [{"role": "system", "content": system_prompt}, {"role": "user", "content": question}]
    trace = []
    try:
        with request_context(agent=agent_name):
            try:
                tools = await toolset.list_tools()
            except McpError as e:  # serveur injoignable dès la découverte : on le dit, on n'invente rien
                return {"answer": f"Je ne peux pas répondre : {e}.", "trace": trace, "error": type(e).__name__}
            for _ in range(max_iterations):
                fit_budget(messages, tools)
                msg = await asyncio.to_thread(gateway.chat, messages, tools)
                if not msg.tool_calls:
                    return {"answer": msg.content, "trace": trace}
                messages.append({
                    "role": "assistant", "content": msg.content or "",
                    "tool_calls": [{"id": c.id, "type": "function",
                                    "function": {"name": c.function.name, "arguments": c.function.arguments}}
                                   for c in msg.tool_calls]})
                for call in msg.tool_calls:
                    name, status, used, seen = call.function.name, "ok", [], []
                    try:
                        args = json.loads(call.function.arguments or "{}")
                        data = await toolset.call(name, args)
                        out = json.dumps(data, ensure_ascii=False, default=str)
                        used, seen = extract_provenance(name, args, data)  # depuis le résultat complet, avant troncature
                    except Exception as e:  # l'erreur est renvoyée au modèle pour qu'il se corrige
                        args, out, status = call.function.arguments, _tool_error(e), "error"
                    trace.append({"tool": name, "args": args, "result": out[:MAX_TOOL_CHARS], "status": status,
                                  "provenance": used, "retrieved": seen})
                    if verbose:
                        print(f"  -> {name}({args})", file=sys.stderr)
                    messages.append({"role": "tool", "tool_call_id": call.id, "content": out[:MAX_TOOL_CHARS]})
    finally:
        if isinstance(toolset, LocalToolSet):  # session en mémoire ouverte par cet appel ; les sessions distantes appartiennent au registre
            await toolset.aclose()
    # Limite atteinte : une dernière réponse SANS outils à partir de ce qui a été obtenu, plutôt qu'aucune réponse.
    messages.append({"role": "user", "content": FINAL_NUDGE})
    fit_budget(messages, None)
    try:
        msg = await asyncio.to_thread(gateway.chat, messages)
        if msg.content:
            return {"answer": msg.content, "trace": trace, "incomplete": True}
    except Exception:  # noqa: BLE001 - quota/erreur fournisseur : on retombe sur le message historique, sans masquer la limite
        pass
    return {"answer": "Limite d'itérations atteinte sans réponse.", "trace": trace, "incomplete": True}


if __name__ == "__main__":
    q = " ".join(sys.argv[1:]) or get_profile().demo_question(6)
    print(asyncio.run(run_agent(q))["answer"])
