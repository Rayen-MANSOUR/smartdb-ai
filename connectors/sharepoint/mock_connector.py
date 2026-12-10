"""Bibliothèque SharePoint simulée : documents dans le bucket MinIO `sharepoint`, métadonnées dans `manifest.json`.

Sécurité : on n'accepte que des `document_id` du manifest (jamais un chemin libre) ; les `facts` du manifest (vérité de génération)
ne sont jamais exposés ; le contenu est renvoyé comme donnée non fiable, plafonné en taille."""
import re
import time
from collections import OrderedDict

from connectors import s3
from connectors.config import MAX_FILE_BYTES, MAX_SEARCH_RESULTS, MAX_TEXT_CHARS, SHAREPOINT_BUCKET
from connectors.exceptions import ConnectorError, InvalidInput, NotFound, TooLarge
from connectors.permissions import Principal, check_access, default_principal
from connectors.sharepoint import extract
from connectors.sharepoint.base import DocumentLibrary
from connectors.sharepoint.models import DocumentInfo, Library, Passage, SearchHit, Unit
from connectors.sharepoint.safety import detect_injection
from data.catalog_reader import load_catalog

_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]{0,79}$")
MIME = {"pdf": "application/pdf", "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "txt": "text/plain", "csv": "text/csv"}
MANIFEST_TTL_S = 60
CONTENT_CACHE = 64            # documents extraits gardés en mémoire
MAX_CONTENT_CANDIDATES = 40   # documents lus au maximum pour une recherche dans le contenu


_DAY = re.compile(r"^\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$")


def _check_day(day: str | None) -> str | None:
    """valid_on doit être une date AAAA-MM-JJ : un format libre ferait comparer des chaînes sans rapport et filtrerait à tort."""
    if day is not None and not _DAY.match(str(day)):
        raise InvalidInput("valid_on doit être une date AAAA-MM-JJ")
    return day


def _valid_on(d: dict, day: str) -> bool:
    return (not d.get("valid_from") or d["valid_from"] <= day) and (not d.get("valid_to") or day <= d["valid_to"])


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()



def _type_matches(actual: str | None, wanted: str) -> bool:
    """Type exact (`audit_report`) ou mot-clé d'un type composé (`audit` → audit_report, `procedure` → maintenance_procedure) :
    un modèle qui écrit le nom courant du type ne doit pas obtenir « aucun document »."""
    a, w = (actual or "").lower(), (wanted or "").strip().lower().replace("-", "_").replace(" ", "_")
    return a == w or w in a.split("_")

class MinioSharePoint(DocumentLibrary):
    def __init__(self, bucket: str = SHAREPOINT_BUCKET, principal: Principal | None = None):
        self.bucket, self.principal = bucket, principal or default_principal()
        self._docs: dict[str, dict] | None = None
        self._sizes: dict[str, int] = {}
        self._at = 0.0
        self._units: OrderedDict[str, list[Unit]] = OrderedDict()
        self._collections: list[tuple[str, str, str]] | None = None

    # ---------- manifest et catalogue ----------
    def _load(self) -> dict[str, dict]:
        if self._docs is None or time.monotonic() - self._at > MANIFEST_TTL_S:
            try:
                manifest = s3.get_json(self.bucket, "manifest.json")
                sizes = {o["key"]: o["size"] for o in s3.list_objects(self.bucket)}
            except ValueError as e:
                raise ConnectorError(f"manifest.json illisible ({type(e).__name__})") from e
            if not isinstance(manifest, list):
                raise ConnectorError("manifest.json invalide : liste de documents attendue")
            self._docs = {d["doc_id"]: d for d in manifest if isinstance(d, dict) and "doc_id" in d and "path" in d}
            self._sizes, self._at = sizes, time.monotonic()
        return self._docs

    def _collection(self, path: str) -> tuple[str, str]:
        """(source_id, sensibilité) de la collection du catalogue dont le dossier contient ce chemin (le plus spécifique gagne)."""
        if self._collections is None:
            self._collections = []
            for s in load_catalog():
                if s.get("storage") == "sharepoint":
                    for loc in str(s["location"]).split("+"):
                        folder = loc.strip().removeprefix("sharepoint/")
                        self._collections.append((folder, s["source_id"], s.get("sensitivity", "internal")))
        best = max((c for c in self._collections if path.startswith(c[0].rstrip("/") + "/") or path == c[0]),
                   key=lambda c: len(c[0]), default=None)
        return (best[1], best[2]) if best else ("sharepoint", "internal")

    def _info(self, d: dict) -> DocumentInfo:
        path = d["path"]
        parts = path.split("/")
        source_id, sensitivity = self._collection(path)
        m = re.search(r"_v(\d+)", parts[-1])
        version = f"v{m.group(1)}" if m else (f"{d.get('valid_from')} → {d.get('valid_to')}" if d.get("valid_from") else None)
        ents = {k: (v if isinstance(v, list) else [v]) for k, v in (d.get("entities") or {}).items()}
        return DocumentInfo(
            document_id=d["doc_id"], title=d.get("title", parts[-1]), type=d.get("type", "?"), format=d.get("format", ""),
            domain=d.get("domain", ""), library=parts[0], folder="/".join(parts[:-1]), path=path, language=d.get("language"),
            valid_from=d.get("valid_from"), valid_to=d.get("valid_to"), version=version, entities=ents,
            size_bytes=self._sizes.get(path), sensitivity=sensitivity, source_id=source_id)

    def _get(self, document_id: str) -> dict:
        if not isinstance(document_id, str) or not _ID.match(document_id):
            raise InvalidInput(f"identifiant de document invalide : {str(document_id)[:40]!r}")
        doc = self._load().get(document_id)
        if doc is None:
            raise NotFound(f"document inconnu : {document_id}")
        path = doc["path"]
        if path.startswith("/") or ".." in path.split("/"):  # défense en profondeur : le manifest ne doit jamais sortir de la bibliothèque
            raise InvalidInput("chemin de document interdit")
        info = self._info(doc)
        check_access(self.principal, info.source_id, info.sensitivity)
        return doc

    # ---------- interface ----------
    def health(self) -> bool:
        try:
            self._load()
            return True
        except ConnectorError:
            return False

    def list_libraries(self) -> list[Library]:
        libs: dict[str, list[DocumentInfo]] = {}
        for d in self._load().values():
            info = self._info(d)
            libs.setdefault(info.library, []).append(info)
        out = []
        for name, infos in sorted(libs.items()):
            types: dict[str, int] = {}
            for i in infos:
                types[i.type] = types.get(i.type, 0) + 1
            out.append(Library(name=name, path=name, documents=len(infos), types=dict(sorted(types.items())),
                               domains=sorted({i.domain for i in infos})))
        return out

    def _visible(self, d: dict) -> bool:
        info = self._info(d)
        try:
            check_access(self.principal, info.source_id, info.sensitivity)
            return True
        except ConnectorError:
            return False

    def list_documents(self, library=None, folder=None, doc_type=None, domain=None, limit=50, offset=0):
        limit = max(1, min(int(limit), MAX_SEARCH_RESULTS))
        out = []
        for d in self._load().values():
            info = self._info(d)
            if library and info.library.lower() != library.lower():
                continue
            wanted = (folder or "").lower().strip("/")
            if wanted and not (info.folder.lower() == wanted or info.folder.lower().startswith(wanted + "/")):
                continue
            if doc_type and not _type_matches(info.type, doc_type):
                continue
            if domain and info.domain != domain:
                continue
            if self._visible(d):
                out.append(info)
        out.sort(key=lambda i: i.path)
        return out[offset: offset + limit], len(out)

    def iter_units(self, document_id: str):
        doc = self._get(document_id)
        return self._info(doc), list(self._units_of(doc))

    def get_metadata(self, document_id: str) -> DocumentInfo:
        return self._info(self._get(document_id))

    def find_by_entity(self, entity_id: str, doc_type=None, limit=20, valid_on=None):
        eid = _norm(entity_id)
        valid_on = _check_day(valid_on)
        if not eid:
            raise InvalidInput("identifiant d'entité vide")
        hits = [self._info(d) for d in self._load().values()
                if any(_norm(e) == eid for v in (d.get("entities") or {}).values() for e in (v if isinstance(v, list) else [v]))
                and (not doc_type or _type_matches(d.get("type"), doc_type)) and self._visible(d)
                and (not valid_on or _valid_on(d, valid_on))]
        return sorted(hits, key=lambda i: i.path)[: max(1, min(int(limit), MAX_SEARCH_RESULTS))]

    def _units_of(self, doc: dict) -> list[Unit]:
        did = doc["doc_id"]
        if did in self._units:
            self._units.move_to_end(did)
            return self._units[did]
        size = self._sizes.get(doc["path"]) or s3.head_size(self.bucket, doc["path"])
        if size > MAX_FILE_BYTES:
            raise TooLarge(f"document trop volumineux ({size / 1e6:.1f} Mo > {MAX_FILE_BYTES / 1e6:.0f} Mo)")
        raw = s3.get_bytes(self.bucket, doc["path"], MAX_FILE_BYTES)
        units = extract.extract(raw, doc.get("format") or doc["path"].rsplit(".", 1)[-1])
        self._units[did] = units
        while len(self._units) > CONTENT_CACHE:
            self._units.popitem(last=False)
        return units

    def search(self, query=None, doc_type=None, domain=None, entity_id=None, valid_on=None, content=False, limit=10):
        limit = max(1, min(int(limit), MAX_SEARCH_RESULTS))
        words = [w for w in re.split(r"[\s,;]+", _norm(query or "")) if len(w) > 1]
        eid = _norm(entity_id or "")
        scored: list[SearchHit] = []
        for d in self._load().values():
            if (doc_type and not _type_matches(d.get("type"), doc_type)) or (domain and d.get("domain") != domain) or not self._visible(d):
                continue
            if valid_on and not _valid_on(d, _check_day(valid_on)):
                continue
            ents = [_norm(e) for v in (d.get("entities") or {}).values() for e in (v if isinstance(v, list) else [v])]
            if eid and eid not in ents:
                continue
            fields = {"titre": _norm(d.get("title", "")), "identifiant": _norm(d["doc_id"]), "chemin": _norm(d["path"]),
                      "type": _norm(d.get("type", "")), "entités": " ".join(ents)}
            matched, score = [], 0.0
            for w in words:
                for name, text in fields.items():
                    if w in text:
                        score += 2.0 if name in ("titre", "identifiant") else 1.0
                        matched.append(name)
            if words and not matched and not content:
                continue
            if not words:
                score = 1.0
            scored.append(SearchHit(document=self._info(d), score=score, matched_in=sorted(set(matched))))
        scored.sort(key=lambda h: (-h.score, h.document.path))
        if content and words:  # lecture du contenu des seuls candidats (bornés), pour ne pas parcourir toute la bibliothèque
            hits = []
            for h in scored[:MAX_CONTENT_CANDIDATES]:
                try:
                    units = self._units_of(self._get(h.document.document_id))
                except ConnectorError:
                    continue
                snippets = [s for w in words for s in _snippets(units, w, 2)][:3]
                if snippets:
                    h.matched_in = sorted({*h.matched_in, "contenu"})
                    h.score += 1.5 * len(snippets)
                    h.snippets = snippets
                if h.snippets or h.matched_in != ["contenu"]:
                    hits.append(h)
            scored = sorted([h for h in hits if h.matched_in], key=lambda h: (-h.score, h.document.path))
        return scored[:limit]

    # ---------- lecture ----------
    def _passage(self, info: DocumentInfo, unit: Unit | None, text: str, offset: int, max_chars: int, tables) -> Passage:
        chunk = text[offset: offset + max_chars]
        end = offset + len(chunk)
        where = {}
        if unit is not None:
            where = ({"page": unit.number} if unit.kind == "page" else {"section": unit.label} if unit.kind == "section"
                     else {"sheet": unit.label} if unit.kind == "sheet" else {})
        return Passage(document=info, unit=unit.label if unit else None, kind=unit.kind if unit else None, text=chunk,
                       tables=tables if offset == 0 else [], offset=offset, truncated=end < len(text),
                       next_offset=end if end < len(text) else None, warnings=detect_injection(chunk),
                       provenance=info.provenance(**where))

    def read(self, document_id: str, max_chars: int | None = None):
        doc = self._get(document_id)
        info, units = self._info(doc), self._units_of(doc)
        cap = max(200, min(int(max_chars or MAX_TEXT_CHARS), 4 * MAX_TEXT_CHARS))
        outline = [{"label": u.label, "kind": u.kind, "chars": u.chars, "tables": len(u.tables)} for u in units]
        first = units[0] if units else None
        text, taken = "", []
        for u in units:  # on remplit jusqu'au plafond avec les premières unités, sans dépasser
            block = f"[{u.label}]\n{u.text}\n\n"
            if text and len(text) + len(block) > cap:
                break
            text += block
            taken.append(u)
        p = self._passage(info, first, text.rstrip(), 0, cap, [t for u in taken for t in u.tables][:5])
        p.provenance = info.provenance()
        p.unit = ", ".join(u.label for u in taken) or None
        return p, outline

    def read_section(self, document_id, section=None, page=None, sheet=None, offset=0, max_chars=None):
        doc = self._get(document_id)
        info, units = self._info(doc), self._units_of(doc)
        cap = max(200, min(int(max_chars or MAX_TEXT_CHARS), 4 * MAX_TEXT_CHARS))
        if sum(x is not None for x in (section, page, sheet)) != 1:
            raise InvalidInput("indiquer exactement un critère parmi section, page, sheet")
        if page is not None:
            unit = next((u for u in units if u.number == int(page)), None)
        elif sheet is not None:
            unit = next((u for u in units if u.kind == "sheet" and u.label.lower() == sheet.lower()), None)
        else:
            q = _norm(section)
            unit = next((u for u in units if _norm(u.label) == q), None) or next((u for u in units if q in _norm(u.label)), None)
        if unit is None:
            raise NotFound("partie introuvable dans ce document : " + ", ".join(u.label for u in units[:15]))
        return self._passage(info, unit, unit.text, max(0, int(offset)), cap, unit.tables[:5])

    def find_in_document(self, document_id, keyword, max_snippets=5):
        kw = _norm(keyword)
        if len(kw) < 2:
            raise InvalidInput("mot-clé trop court")
        doc = self._get(document_id)
        info, units = self._info(doc), self._units_of(doc)
        out = []
        for s in _snippets(units, kw, max(1, min(int(max_snippets), 10))):
            u = next(x for x in units if x.label == s["unit"])
            where = ({"page": u.number} if u.kind == "page" else {"section": u.label} if u.kind == "section" else {"sheet": u.label})
            out.append({**s, "warnings": detect_injection(s["text"]), "untrusted": True,
                        "provenance": info.provenance(**where).compact()})
        return out

    def get_original(self, document_id: str):
        doc = self._get(document_id)
        raw = s3.get_bytes(self.bucket, doc["path"], MAX_FILE_BYTES)
        fmt = (doc.get("format") or "").lower()
        return raw, doc["path"].rsplit("/", 1)[-1], MIME.get(fmt, "application/octet-stream")


def _snippets(units: list[Unit], word: str, limit: int) -> list[dict]:
    out = []
    for u in units:
        low = u.text.lower()
        i = low.find(word.lower())
        while i != -1 and len(out) < limit:
            a, b = max(0, i - 80), min(len(u.text), i + len(word) + 160)
            out.append({"unit": u.label, "text": u.text[a:b].replace("\n", " ").strip()})
            i = low.find(word.lower(), b)
        if len(out) >= limit:
            break
    return out
