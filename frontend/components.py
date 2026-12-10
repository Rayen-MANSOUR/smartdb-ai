"""Logique d'affichage et d'appel API, séparée de Streamlit pour pouvoir être testée."""
import os

import httpx

API_URL = os.getenv("SMARTDB_API_URL", "http://127.0.0.1:8000")
ASK_TIMEOUT_S = 200  # un peu plus que le délai serveur (180 s)

EXAMPLES = [
    "Quel fournisseur a le plus de produits au catalogue ?",
    "Quelle est la consommation totale en 2025 ?",
    "Combien de couples produit-entrepôt sont sous le seuil de sécurité ?",
    "Compare la consommation 2025 au stock de sécurité : combien de produits consomment plus que leur seuil ?",
]

AGENT_LABELS = {"database": "Base de données", "file": "Fichiers", "analytics": "Analytique", "erp": "ERP", "document": "Documents"}

EXAMPLES += [
    "Quelles pénalités de retard prévoit le contrat du fournisseur SUP-001 ?",
    "Combien de commandes ERP ont plus de 10 jours de retard ?",
    "Quels fournisseurs ont des commandes en retard et que prévoit leur contrat ?",
]

SOURCE_LABELS = {"postgres": "PostgreSQL", "datalake": "Datalake", "sharepoint": "SharePoint (simulé)", "erp": "ERP (simulé)",
                  "analytics": "Analytique"}
OPENABLE = {".pdf", ".docx", ".xlsx", ".txt", ".csv"}


class ApiError(Exception):
    pass


def ask(question: str, api_url: str = API_URL) -> dict:
    try:
        r = httpx.post(f"{api_url}/ask", json={"question": question}, timeout=ASK_TIMEOUT_S)
    except httpx.ConnectError as e:
        raise ApiError(f"API injoignable ({api_url}). Lancez : uv run uvicorn backend.main:app --port 8000") from e
    except httpx.TimeoutException as e:
        raise ApiError("L'analyse a pris trop de temps.") from e
    if r.status_code != 200:
        detail = r.json().get("detail", r.text) if r.headers.get("content-type", "").startswith("application/json") else r.text
        raise ApiError(f"Erreur {r.status_code} : {detail}")
    return r.json()


def get_sources(api_url: str = API_URL) -> list[dict]:
    try:
        r = httpx.get(f"{api_url}/sources", timeout=10)
        r.raise_for_status()
        return r.json()
    except httpx.HTTPError:
        return []


def verdict_message(verdict: dict | None) -> tuple[str, str]:
    """(niveau, texte) : niveau = 'success' | 'warning' | 'error' | 'info'."""
    if verdict is None:
        return "info", "Aucune vérification (aucun chiffre produit par un agent)."
    problems = []
    if verdict.get("withheld"):
        return "error", ("Affirmation(s) chiffrée(s) retirée(s) de la réponse (non justifiées par un résultat d'outil) : "
                         + ", ".join(verdict["withheld"]))
    if verdict.get("ungrounded"):
        problems.append("chiffres non retrouvés dans les outils : " + ", ".join(verdict["ungrounded"]))
    for key, label in (("unknown_ids", "identifiants absents des résultats"), ("unknown_documents", "documents jamais consultés"),
                       ("unverified_pages", "pages non retrouvées"), ("unverified_quotes", "citations non retrouvées")):
        if verdict.get(key):
            problems.append(f"{label} : {', '.join(verdict[key])}")
    if problems:
        return "warning", "Vérification : " + " ; ".join(problems)
    return "success", f"{verdict['checked']} chiffre(s) vérifié(s) dans les résultats des outils."


def reference_label(ref: dict) -> str:
    """Libellé lisible d'une référence (document + page/section/feuille, endpoint ERP, table SQL…)."""
    kind = SOURCE_LABELS.get(ref.get("source_type", ""), ref.get("source_type", ""))
    if ref.get("document_id"):
        where = (f"p.{ref['page']}" if ref.get("page") else f"§ {ref['section']}" if ref.get("section")
                 else f"feuille {ref['sheet']}" if ref.get("sheet") else "")
        return f"{ref.get('title') or ref['document_id']} ({ref['document_id']}){' · ' + where if where else ''}"
    if ref.get("endpoint"):
        return f"{kind} · {ref['endpoint']}" + (f"?{ref['query']}" if ref.get("query") else "")
    return f"{kind} · {ref.get('table') or ref['source_id']}"


def split_references(refs: list[dict]) -> tuple[list[dict], list[dict]]:
    """(documents, autres) : les documents ont un bouton d'ouverture de l'original."""
    docs = [r for r in refs if r.get("document_id")]
    return docs, [r for r in refs if not r.get("document_id")]


def openable_path(ref: dict) -> str | None:
    """Chemin MinIO d'un document ouvrable, sinon None. Refuse tout chemin qui sortirait du bucket ou d'un format inconnu."""
    path = ref.get("path") or ""
    if not path or path.startswith(("/", "\\")) or ".." in path.split("/") or "\\" in path:
        return None
    return path if "." in path and "." + path.rsplit(".", 1)[1].lower() in OPENABLE else None


def agents_label(agents: list[str]) -> str:
    return ", ".join(AGENT_LABELS.get(a, a) for a in agents) or "aucun"
