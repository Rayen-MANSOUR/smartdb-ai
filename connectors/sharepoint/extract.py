"""Extraction de texte structuré : PDF (pages), Word (sections + tableaux), Excel (feuilles), TXT et CSV. Aucun contenu n'est exécuté :
pas de macros, pas de liens suivis ; les fichiers sont lus avec pypdf, python-docx et openpyxl (lecture seule)."""
import io
import zipfile

from connectors.exceptions import CorruptDocument
from connectors.sharepoint.models import Unit

MAX_UNITS = 300
MAX_TABLE_ROWS = 300
SUPPORTED = {"pdf", "docx", "xlsx", "txt", "csv"}


def _table_text(rows: list[list[str]]) -> str:
    return "\n".join(" | ".join(r) for r in rows)


def pdf_units(raw: bytes) -> list[Unit]:
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError
    try:
        reader = PdfReader(io.BytesIO(raw))
        return [Unit(kind="page", label=f"p.{i}", number=i, text=(p.extract_text() or "").strip())
                for i, p in enumerate(reader.pages[:MAX_UNITS], 1)]
    except (PyPdfError, ValueError, KeyError, OSError, TypeError) as e:
        raise CorruptDocument(f"PDF illisible ({type(e).__name__})") from e


def docx_units(raw: bytes) -> list[Unit]:
    from docx import Document
    from docx.table import Table
    from docx.text.paragraph import Paragraph
    try:
        doc = Document(io.BytesIO(raw))
        body = list(doc.element.body.iterchildren())
    except (zipfile.BadZipFile, KeyError, ValueError, OSError) as e:
        raise CorruptDocument(f"document Word illisible ({type(e).__name__})") from e
    units: list[Unit] = []
    label, lines, tables = "(début du document)", [], []

    def flush():
        if lines or tables:
            units.append(Unit(kind="section", label=label, text="\n".join(lines).strip(), tables=list(tables)))

    for el in body:
        if el.tag.endswith("}p"):
            p = Paragraph(el, doc)
            txt = p.text.strip()
            if not txt:
                continue
            if p.style is not None and p.style.name.lower().startswith(("heading", "title")):
                flush()
                label, lines, tables = txt, [], []
            else:
                lines.append(txt)
        elif el.tag.endswith("}tbl"):
            rows = [[c.text.strip() for c in r.cells] for r in Table(el, doc).rows][:MAX_TABLE_ROWS]
            if rows:
                tables.append(rows)
                lines.append(_table_text(rows))
    flush()
    return units[:MAX_UNITS]


def xlsx_units(raw: bytes) -> list[Unit]:
    import openpyxl
    try:
        wb = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True)  # data_only : valeurs, jamais de formule exécutée
    except (zipfile.BadZipFile, KeyError, ValueError, OSError) as e:
        raise CorruptDocument(f"classeur Excel illisible ({type(e).__name__})") from e
    units = []
    for ws in wb.worksheets[:MAX_UNITS]:
        rows = []
        for r in ws.iter_rows(values_only=True):
            if len(rows) >= MAX_TABLE_ROWS:
                break
            rows.append(["" if v is None else str(v) for v in r])
        units.append(Unit(kind="sheet", label=ws.title, text=_table_text(rows), tables=[rows] if rows else []))
    return units


def text_units(raw: bytes, fmt: str) -> list[Unit]:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    if fmt == "csv":
        rows = [line.split(",") for line in text.splitlines()[:MAX_TABLE_ROWS]]
        return [Unit(kind="text", label="données", text=text, tables=[rows] if rows else [])]
    return [Unit(kind="text", label="texte", text=text)]


def extract(raw: bytes, fmt: str) -> list[Unit]:
    fmt = fmt.lower().lstrip(".")
    if fmt == "pdf":
        return pdf_units(raw)
    if fmt == "docx":
        return docx_units(raw)
    if fmt == "xlsx":
        return xlsx_units(raw)
    if fmt in ("txt", "csv"):
        return text_units(raw, fmt)
    raise CorruptDocument(f"format non géré : {fmt}")
