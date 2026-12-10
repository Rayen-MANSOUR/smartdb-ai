"""Encodeur lexical BM25 (vecteurs creux) : tokenisation française/anglaise sans dépendance lourde, identifiants métier conservés.

Côté document : valeur = composante de fréquence BM25 (k1, b, longueur moyenne). L'IDF est appliqué par Qdrant (modifier IDF) à la
recherche. Côté requête : poids 1 par terme distinct. Déterministe : un terme = un identifiant stable (CRC32)."""
import re
import unicodedata
import zlib
from collections import Counter

K1, B, AVG_LEN = 1.2, 0.75, 60.0
_TOKEN = re.compile(r"[a-z0-9]+(?:[-_/.][a-z0-9]+)*")
_ID = re.compile(r"^[a-z]{2,6}(?:-[a-z0-9]+)+$|^[a-z]+-?\d+")          # sup-000, ref-0002, ctr-2025-006, fam-5g-rru
STOP = frozenset("""le la les un une des du de d l au aux et ou en dans par pour sur sous avec sans ce cet cette ces se sa son ses leur
leurs qui que quoi dont ou est sont etre ete a ont avoir il elle ils elles on nous vous je tu y ne pas plus ainsi donc mais si
the a an and or of to in on for with is are be by at as it this that from""".split())


def fold(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()


def stem(tok: str) -> str:
    """Radical minimal (pluriels) : conservateur pour ne pas fusionner des termes métier."""
    if len(tok) > 4 and tok.endswith(("s", "x")) and not tok.endswith("ss"):
        return tok[:-1]
    return tok


def tokenize(text: str) -> list[str]:
    out: list[str] = []
    for raw in _TOKEN.findall(fold(text)):
        if _ID.match(raw) and any(c.isdigit() for c in raw):
            out.append(raw)                                    # identifiant métier : conservé entier
            continue
        for part in re.split(r"[-_/.]", raw):
            if part and part not in STOP and (len(part) > 1 or part.isdigit()):
                out.append(stem(part))
    return out


def term_id(term: str) -> int:
    return zlib.crc32(term.encode())


def encode_document(text: str) -> tuple[list[int], list[float]]:
    toks = tokenize(text)
    if not toks:
        return [], []
    tf, dl = Counter(toks), len(toks)
    idx = sorted({term_id(t) for t in tf})
    weights: dict[int, float] = {}
    for t, f in tf.items():
        weights[term_id(t)] = max(weights.get(term_id(t), 0.0), f * (K1 + 1) / (f + K1 * (1 - B + B * dl / AVG_LEN)))
    return idx, [round(weights[i], 4) for i in idx]


ID_BOOST = 3.0


def is_business_id(tok: str) -> bool:
    return bool(_ID.match(tok)) and any(c.isdigit() for c in tok)


def encode_query(text: str, id_boost: float = ID_BOOST) -> tuple[list[int], list[float]]:
    """Poids 1 par terme ; les identifiants métier (SUP-001, CTR-2025-006, REF-0002…) pèsent `id_boost` : ce sont des clés exactes, qu'une
    question en langage naturel ne doit pas laisser noyer sous quelques mots courants (« délai », « paiement »…)."""
    weights: dict[int, float] = {}
    for t in tokenize(text):
        weights[term_id(t)] = id_boost if is_business_id(t) else 1.0
    idx = sorted(weights)
    return idx, [weights[i] for i in idx]
