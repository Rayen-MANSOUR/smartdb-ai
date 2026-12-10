"""Data Discovery Agent : choisit, dans le catalogue, les sources utiles pour une question."""
import json
import sys

from company import get_profile
from connectors.registry import get_source_registry
from data.catalog_reader import load_catalog as _catalog  # catalogue unique, partagé avec les serveurs MCP
from llm.gateway import LLMGateway

SYSTEM_PROMPT = get_profile().render("""Tu es l'agent de découverte de données d'une plateforme d'analyse <<COMPANY>>.
On te donne une question et le catalogue des sources. Choisis UNIQUEMENT les sources nécessaires pour y répondre
(le minimum), en t'appuyant sur les descriptions et les colonnes.
Réponds par un objet JSON strict, sans texte autour :
{"sources": [{"source_id": "...", "reason": "pourquoi, en une phrase"}],
 "join_keys": ["colonnes communes à utiliser pour croiser les sources, [] si une seule source"],
 "notes": "ambiguïté ou limite éventuelle, sinon chaîne vide"}
Si aucune source ne convient, renvoie "sources": [] et explique-le dans notes. C'est le cas quand la NOTION demandée n'est mesurée
par aucune colonne ni aucun document : ne choisis pas une source seulement parce qu'elle contient un mot proche ou parce qu'une
autre grandeur pourrait s'y substituer (une grandeur de nature différente n'est pas la notion demandée).
Question en plusieurs volets : choisis les sources de TOUS les volets qu'une source permet de traiter (une collection de documents
couvre les rapports, audits, contrats, politiques et fiches qu'elle décrit, même sans colonnes) ; ne renvoie [] que si AUCUN volet
n'est couvert, et signale dans notes le volet non couvert plutôt que de tout refuser.
N'invente jamais de source_id : utilise exactement ceux du catalogue.
Types de sources (champ storage) : postgres (tables), minio (fichiers), sharepoint (collections de documents : contrats, audits,
politiques, fiches techniques, procédures — pour les clauses, règles, procédures, constats ; pas de chiffres de masse),
erp (commandes, livraisons, réceptions, factures, prix en vigueur). Pour une question qui croise chiffres et documents
(ex. des éléments en retard ET les clauses du document qui les encadre), choisis les sources de chaque type et indique les clés
de jointure.""")


def _catalog_view() -> list[dict]:
    """Vue compacte du Source Registry : tables, fichiers, collections de documents et jeux de données ERP."""
    return get_source_registry().discovery_view()


def catalog_json() -> str:
    return json.dumps(_catalog_view(), ensure_ascii=False, separators=(",", ":"))


def _validate(plan: dict, known: dict[str, dict]) -> list[str]:
    errors = []
    if not isinstance(plan.get("sources"), list):
        return ["'sources' doit être une liste"]
    for s in plan["sources"]:
        if not isinstance(s, dict) or s.get("source_id") not in known:
            errors.append(f"source_id inconnu : {s.get('source_id') if isinstance(s, dict) else s}")
    return errors


def discover(question: str, gateway: LLMGateway | None = None, max_attempts: int = 2) -> dict:
    gateway = gateway or LLMGateway()
    known = {s["source_id"]: s for s in _catalog()}
    semantic = get_profile().semantic_block()
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT + (f"\n\n{semantic}" if semantic else "")},
        {"role": "user", "content": f"Catalogue :\n{catalog_json()}\n\nQuestion : {question}"},
    ]
    for _ in range(max_attempts):
        msg = gateway.chat(messages, response_format={"type": "json_object"})
        try:
            plan = json.loads(msg.content)
            errors = _validate(plan, known)
        except (json.JSONDecodeError, TypeError):
            plan, errors = None, ["réponse non JSON"]
        if not errors:
            # Enrichissement déterministe : stockage et colonnes viennent du catalogue, pas du LLM
            for s in plan["sources"]:
                meta = known[s["source_id"]]
                s.update(storage=meta["storage"], type=meta["type"], columns=meta["columns"])
            plan.setdefault("join_keys", [])
            plan.setdefault("notes", "")
            return plan
        messages += [{"role": "assistant", "content": msg.content or ""},
                     {"role": "user", "content": "Réponse invalide : " + "; ".join(errors) + ". Corrige."}]
    raise RuntimeError(f"Discovery impossible : {errors}")


if __name__ == "__main__":
    print(json.dumps(discover(" ".join(sys.argv[1:]) or get_profile().demo_question(5)),
                     ensure_ascii=False, indent=2))
