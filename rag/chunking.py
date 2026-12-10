"""Découpage des documents en passages en conservant la provenance (document, version, page/section/feuille).

Un passage = une unité du connecteur (page, section, feuille) ; une unité trop longue est découpée par lignes, avec chevauchement,
et l'en-tête de tableau est répété. Les identifiants de passage sont déterministes (document, position, contenu) : une modification de
contenu produit de nouveaux identifiants, ce qui permet la réindexation incrémentale et la suppression des passages obsolètes."""
import hashlib
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field

from connectors.sharepoint.models import DocumentInfo, Unit

NAMESPACE = uuid.UUID("5d2c4c3e-7a58-4f43-9c0a-1d7f3b6a9e21")
MAX_ENTITIES_IN_HEADER = 12
_SECRET = re.compile(r"gsk_[A-Za-z0-9]{10,}|sk-[A-Za-z0-9]{20,}|BEGIN (?:RSA |EC )?PRIVATE KEY|password\s*[=:]\s*\S+|"
                     r"api[_-]?key\s*[=:]\s*\S{8,}", re.I)


def approx_tokens(text: str) -> int:
    return max(1, int(len(text) / 3.5))


def day_number(day: str | None, default: int) -> int:
    """AAAA-MM-JJ -> entier AAAAMMJJ (comparable dans un filtre de plage) ; `default` si absent."""
    return int(day.replace("-", "")) if day and re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) else default


@dataclass
class Chunk:
    chunk_id: str                      # UUID déterministe (identifiant du point dans l'index)
    ref: str                           # référence lisible : DOC-…#u0c1
    text: str                          # texte d'origine du passage (celui qui est cité)
    embed_text: str                    # en-tête contextuel + texte : ce qui est indexé
    payload: dict = field(default_factory=dict)


def doc_hash(info: DocumentInfo, units: list[Unit], index_version: str) -> str:
    h = hashlib.sha1(index_version.encode())
    meta = [info.type, info.title, info.version, info.valid_from, info.valid_to, info.sensitivity, info.source_id,
            sorted((k, sorted(v)) for k, v in info.entities.items())]
    h.update(repr(meta).encode())
    for u in units:
        h.update(f"|{u.kind}|{u.label}|{u.number}|{u.text}".encode())
    return h.hexdigest()


def header(info: DocumentInfo, unit: Unit) -> str:
    ents = [e for k in sorted(info.entities) for e in info.entities[k]][:MAX_ENTITIES_IN_HEADER]
    parts = [f"{info.title} ({info.type}" + (f", {info.version}" if info.version else "") + ")", unit.label]
    if ents:
        parts.append("Entités : " + " ".join(ents))
    return "\n".join(parts)


def split_text(text: str, max_tokens: int, overlap: int, count: Callable[[str], int], repeat_first_line: bool = False) -> list[str]:
    """Découpe par lignes jusqu'à `max_tokens` ; chevauchement de ~`overlap` tokens ; en-tête de tableau répété si demandé."""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    expanded: list[str] = []
    for ln in lines:                       # une ligne plus longue que le budget est coupée par mots
        if count(ln) <= max_tokens:
            expanded.append(ln)
            continue
        words, cur = ln.split(), []
        for w in words:
            if cur and count(" ".join([*cur, w])) > max_tokens:
                expanded.append(" ".join(cur))
                cur = []
            cur.append(w)
        if cur:
            expanded.append(" ".join(cur))
    if not expanded:
        return []
    head = expanded[0] if repeat_first_line and len(expanded) > 1 else None
    chunks, cur = [], []
    for ln in expanded:
        if cur and count("\n".join([*cur, ln])) > max_tokens:
            chunks.append("\n".join(cur))
            tail, size = [], 0
            for prev in reversed(cur):
                # le chevauchement garde au moins la dernière ligne (si elle tient dans la moitié du budget) pour ne pas couper une phrase
                if overlap and (size + count(prev) > overlap and (tail or count(prev) > max_tokens // 2)):
                    break
                if not overlap:
                    break
                tail.insert(0, prev)
                size += count(prev)
            cur = ([head] if head and (not tail or tail[0] != head) else []) + tail
            if cur and count("\n".join([*cur, ln])) > max_tokens:
                cur = [head] if head else []
        cur.append(ln)
    if cur:
        chunks.append("\n".join(cur))
    return chunks


def chunk_document(info: DocumentInfo, units: list[Unit], *, max_tokens: int = 256, overlap: int = 32,
                   count: Callable[[str], int] = approx_tokens, index_version: str = "v1") -> tuple[list[Chunk], list[str]]:
    """(passages, avertissements). Les passages qui ressemblent à un secret ne sont jamais indexés."""
    dh = doc_hash(info, units, index_version)
    ents = sorted({e for v in info.entities.values() for e in v})
    base = {"document_id": info.document_id, "title": info.title, "type": info.type, "format": info.format, "domain": info.domain,
            "library": info.library, "folder": info.folder, "path": info.path, "source_id": info.source_id,
            "sensitivity": info.sensitivity, "version": info.version, "valid_from": info.valid_from, "valid_to": info.valid_to,
            "valid_from_day": day_number(info.valid_from, 0), "valid_to_day": day_number(info.valid_to, 99991231),
            "language": info.language, "entity_ids": ents, "entities": info.entities, "doc_hash": dh,
            "index_version": index_version}
    chunks, warnings = [], []
    for ui, unit in enumerate(units):
        if not unit.text.strip():
            continue
        pieces = split_text(unit.text, max_tokens, overlap, count, repeat_first_line=unit.kind == "sheet")
        for ci, piece in enumerate(pieces):
            if _SECRET.search(piece):
                warnings.append(f"{info.document_id}#u{ui}c{ci} : passage ressemblant à un secret, non indexé")
                continue
            where = {"page": unit.number} if unit.kind == "page" else {}
            ref = f"{info.document_id}#u{ui}c{ci}"
            cid = str(uuid.uuid5(NAMESPACE, f"{ref}|{hashlib.sha1(piece.encode()).hexdigest()[:16]}|{dh[:8]}"))
            chunks.append(Chunk(chunk_id=cid, ref=ref, text=piece, embed_text=f"{header(info, unit)}\n{piece}",
                                payload={**base, "ref": ref, "unit_kind": unit.kind, "unit_label": unit.label, **where,
                                         "unit_index": ui, "chunk_index": ci, "n_chunks": len(pieces), "text": piece}))
    return chunks, warnings
