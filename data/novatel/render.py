"""Rendu des documents (PDF, Word) à partir d'un modèle de blocs commun, et extraction du texte pour vérification.

Modèle de blocs : ("title", texte) · ("h1", texte) · ("p", texte) · ("table", en-têtes, lignes).
Un même contenu peut ainsi être produit en PDF ou en Word, et relu pour vérifier que chaque fait y figure.
"""
import re
from datetime import datetime
from pathlib import Path

FIXED_TIME = datetime(2026, 12, 1, 8, 0, 0)
_LATIN1 = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', "–": "-", "—": "-", "…": "...", "€": "EUR", "œ": "oe", "\u202f": " ",
                         "\u00a0": " ", "→": "->", "≥": ">=", "≤": "<="})


def latin1_safe(text: str) -> str:
    """Les polices PDF de base n'acceptent que le latin-1 : on remplace proprement les caractères typographiques."""
    return text.translate(_LATIN1).encode("latin-1", "replace").decode("latin-1")


def block_text(blocks: list) -> str:
    out = []
    for b in blocks:
        if b[0] == "table":
            out.append(" ".join(b[1]))
            out += [" ".join(str(c) for c in row) for row in b[2]]
        else:
            out.append(b[1])
    return "\n".join(out)


def render_pdf(blocks: list, path: Path, title: str) -> None:
    from fpdf import FPDF
    pdf = FPDF()
    pdf.set_creation_date(FIXED_TIME)
    pdf.set_title(latin1_safe(title))
    pdf.set_author("NovaTel Networks")
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    for b in blocks:
        kind = b[0]
        if kind == "title":
            pdf.set_font("Helvetica", "B", 16)
            pdf.multi_cell(0, 9, latin1_safe(b[1]), new_x="LMARGIN", new_y="NEXT")
            pdf.ln(2)
        elif kind == "h1":
            pdf.ln(2)
            pdf.set_font("Helvetica", "B", 12)
            pdf.multi_cell(0, 7, latin1_safe(b[1]), new_x="LMARGIN", new_y="NEXT")
        elif kind == "p":
            pdf.set_font("Helvetica", "", 10)
            pdf.multi_cell(0, 5.5, latin1_safe(b[1]), new_x="LMARGIN", new_y="NEXT")
            pdf.ln(1)
        elif kind == "table":
            pdf.set_font("Helvetica", "", 9)
            with pdf.table(text_align="LEFT", line_height=5.5) as table:
                for cells in [b[1], *b[2]]:
                    row = table.row()
                    for c in cells:
                        row.cell(latin1_safe(str(c)))
            pdf.ln(2)
    path.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(str(path))


def render_docx(blocks: list, path: Path, title: str) -> None:
    from docx import Document
    doc = Document()
    doc.core_properties.author = "NovaTel Networks"
    doc.core_properties.title = title
    doc.core_properties.created = doc.core_properties.modified = doc.core_properties.last_printed = FIXED_TIME
    for b in blocks:
        if b[0] == "title":
            doc.add_heading(b[1], level=0)
        elif b[0] == "h1":
            doc.add_heading(b[1], level=1)
        elif b[0] == "p":
            doc.add_paragraph(b[1])
        elif b[0] == "table":
            t = doc.add_table(rows=1, cols=len(b[1]))
            t.style = "Table Grid"
            for i, h in enumerate(b[1]):
                t.rows[0].cells[i].text = h
            for row in b[2]:
                cells = t.add_row().cells
                for i, c in enumerate(row):
                    cells[i].text = str(c)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))


def extract_text(path: Path) -> str:
    """Texte d'un fichier PDF ou Word, espaces normalisés (les retours à la ligne des PDF coupent les phrases)."""
    if path.suffix == ".pdf":
        from pypdf import PdfReader
        raw = "\n".join(p.extract_text() or "" for p in PdfReader(str(path)).pages)
    elif path.suffix == ".docx":
        from docx import Document
        d = Document(str(path))
        raw = "\n".join([p.text for p in d.paragraphs] + [c.text for t in d.tables for r in t.rows for c in r.cells])
    else:
        raise ValueError(path.suffix)
    return normalize(raw)


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", latin1_safe(text)).strip()
