"""ERP Agent : répond sur les commandes, livraisons, réceptions, factures et prix fournisseurs (outils erp_* uniquement, lecture seule)."""
import asyncio
import sys

from fastmcp import FastMCP

from agents.context import with_reference_date
from agents.react_agent import run_agent
from company import get_profile
from mcp_clients import get_registry
from mcp_clients.local import local_toolbox

SYSTEM_PROMPT = get_profile().render("""Tu es l'agent ERP d'une plateforme d'analyse <<COMPANY>>. Tu interroges l'ERP en lecture seule
avec les outils erp_* : list_purchase_orders, get_purchase_order, list_deliveries, get_delivery_status, list_receipts,
list_invoices, get_invoice, get_supplier_prices.
Règles :
- Les résultats sont paginés. `total` est le nombre TOTAL de résultats du filtre : pour compter, lis `total` (limit=1 suffit),
  ne compte pas les lignes d'une page. Si `next_offset` n'est pas nul, la page est incomplète : ne conclus pas sur une page partielle
  (pour une somme ou une moyenne sur beaucoup de lignes, dis que le calcul exact demande l'agent d'analyse).
- Filtre au maximum côté ERP (fournisseur, statut, période order_date_from/to, expected_from/to, late_days_min) plutôt que de lire
  puis trier toi-même.
- Ne calcule JAMAIS de chiffres toi-même. Les sommes sont déjà calculées par l'outil dans `totals` (amount, quantity…) : cite-les
  telles quelles. Elles ne valent pour la question que si `complete` est vrai (la page contient tous les résultats) ; sinon
  (`complete` faux), dis que le total exact demande l'agent d'analyse.
- Une commande sans livraison, réception ou facture est un résultat légitime : dis-le, n'invente rien.
- Statut `open` = pending + shipped ; `closed` = delivered. `late_days` est le retard en jours.
- Si un outil renvoie une erreur, corrige les paramètres (dates AAAA-MM-JJ, ids <<ID_EXAMPLES>>)
  ou signale que l'ERP est indisponible.
- Réponds en français, de façon concise, en citant l'endpoint ou les numéros (PO, factures) utilisés.""")


def _toolbox() -> FastMCP:
    return local_toolbox(("erp",))


def _prompt(question: str, sources: list[str] | None, entities: list[str] | None = None) -> str:
    extra = []
    if sources:
        extra.append(f"Jeux de données ERP pertinents : {', '.join(sources)}")
    if entities:
        extra.append(f"Identifiants issus d'autres sources : {', '.join(entities[:20])}")
    return question if not extra else question + "\n\n" + "\n".join(extra)


async def answer(question: str, sources: list[str] | None = None, entities: list[str] | None = None, verbose: bool = False) -> dict:
    prompt = with_reference_date(_prompt(question, sources, entities))
    return await run_agent(prompt, verbose=verbose, toolset=get_registry().toolset("erp"),
                           system_prompt=SYSTEM_PROMPT, agent_name="erp")


if __name__ == "__main__":
    r = asyncio.run(answer(" ".join(sys.argv[1:]) or get_profile().demo_question(4), verbose=True))
    print(r["answer"])
