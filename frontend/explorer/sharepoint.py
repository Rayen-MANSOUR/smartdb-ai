"""SharePoint simulé : manifest.json (bucket `sharepoint`), recherche, extraction du contenu des documents."""
import base64
import io

import pandas as pd

from frontend.explorer import storage
from frontend.explorer.settings import SHAREPOINT_BUCKET, ExplorerError


def load_manifest() -> list[dict]:
    try:
        return storage.get_json(SHAREPOINT_BUCKET, "manifest.json")
    except ExplorerError:
        raise
    except Exception as e:  # JSON invalide, etc.
        raise ExplorerError(f"manifest.json illisible : {e}") from e


def entity_ids(doc: dict) -> list[str]:
    """Tous les identifiants métier cités par le document (valeurs de `entities`, listes ou scalaires)."""
    out = []
    for v in (doc.get("entities") or {}).values():
        out += [str(x) for x in (v if isinstance(v, list) else [v])]
    return out


def search(docs: list[dict], text: str = "", types: list[str] | None = None, domains: list[str] | None = None,
           entity: str = "") -> list[dict]:
    """Filtre : texte (nom/titre/chemin/id, insensible à la casse), types, domaines, identifiant d'entité (ex. SUP-003)."""
    text, entity = text.strip().lower(), entity.strip().lower()
    res = []
    for d in docs:
        if types and d["type"] not in types:
            continue
        if domains and d["domain"] not in domains:
            continue
        if text and text not in " ".join((d["path"], d["title"], d["doc_id"])).lower():
            continue
        if entity and not any(entity in e.lower() for e in entity_ids(d)):
            continue
        res.append(d)
    return res


def docx_content(raw: bytes) -> list[tuple[str, object]]:
    """Contenu d'un .docx dans l'ordre du document : ('heading', texte) | ('p', texte) | ('table', DataFrame)."""
    from docx import Document
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    doc, out = Document(io.BytesIO(raw)), []
    for el in doc.element.body.iterchildren():
        if el.tag.endswith("}p"):
            p = Paragraph(el, doc)
            if p.text.strip():
                out.append(("heading" if p.style.name.lower().startswith(("heading", "title")) else "p", p.text))
        elif el.tag.endswith("}tbl"):
            rows = [[c.text for c in r.cells] for r in Table(el, doc).rows]
            if rows:
                out.append(("table", pd.DataFrame(rows[1:], columns=rows[0]) if len(rows) > 1 else pd.DataFrame(rows)))
    return out


def pdf_text(raw: bytes) -> str:
    from pypdf import PdfReader
    return "\n\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(raw)).pages)


def pdf_iframe(raw: bytes, height: int = 650) -> str:
    """HTML d'un lecteur PDF intégré (data-URI) : aucune dépendance ni service supplémentaire."""
    b64 = base64.b64encode(raw).decode()
    return f'<iframe src="data:application/pdf;base64,{b64}" width="100%" height="{height}" style="border:1px solid #ccc"></iframe>'
