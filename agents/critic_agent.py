"""Critic : vérifie, de façon déterministe (sans LLM), que les chiffres d'une réponse viennent des outils."""
import re

from agents.context import reference_date
from company import get_profile

# Un nombre : 1 261 / 34,428 / 1234.56 / 12 % ... ; pas collé à une lettre, un tiret ou un underscore (REF-0072).
_NUM = re.compile(r"(?<![\w\-.,])(\d{1,3}(?:[   ,]\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?)(?![\w\-])")
_CODE = re.compile(r"```.*?```|`[^`\n]*`", re.S)
_LIST_ITEM = re.compile(r"(?m)^\s*(?:[-*]\s+)?\d+[.)]\s")
_DASHES = re.compile("[‐‑‒–—−]")
_TOLERANCE = 0.0051  # la réponse peut arrondir à 2 décimales


def _to_float(raw: str) -> float | None:
    s = re.sub(r"[   ]", "", raw)
    # Un groupe de milliers ne commence jamais par 0 : « 0,942 » est une décimale, « 34,428 » un séparateur de milliers.
    if re.fullmatch(r"[1-9]\d{0,2}(,\d{3})+", s):
        s = s.replace(",", "")
    elif re.fullmatch(r"[1-9]\d{0,2}(\.\d{3})+", s) and s.count(".") > 1:
        s = s.replace(".", "")
    else:
        s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def extract_numbers(text: str) -> list[tuple[str, float]]:
    """Chiffres hors blocs de code, hors numérotation de liste, hors années."""
    text = _DASHES.sub("-", text)  # le LLM écrit souvent des tirets insécables (REF‑0072)
    text = _LIST_ITEM.sub(" ", _CODE.sub(" ", text))
    out = []
    for m in _NUM.finditer(text):
        v = _to_float(m.group(1))
        if v is None or (v == int(v) and 1900 <= v <= 2100 and len(m.group(1)) == 4):
            continue
        out.append((m.group(1), v))
    return out


def _corpus_numbers(trace: list[dict]) -> list[float]:
    vals = []
    for t in trace:
        # résultats bruts des outils + arguments (ex. LIMIT 3 est une donnée de la question, pas un calcul)
        for text in (t.get("result", ""), str(t.get("args", ""))):
            vals += [v for _, v in extract_numbers(text.replace('"', " "))]
    return vals


def check(answer: str, trace: list[dict]) -> dict:
    """ok=False si la réponse contient des chiffres absents des résultats d'outils."""
    corpus = _corpus_numbers(trace)
    numbers = extract_numbers(answer)
    ungrounded = [raw for raw, v in numbers if not _is_grounded(v, corpus)]
    return {"ok": not ungrounded, "ungrounded": ungrounded, "checked": len(numbers)}


def _is_grounded(v: float, corpus: list[float]) -> bool:
    return any(abs(v - c) <= max(_TOLERANCE, 1e-9 * abs(c)) or (c and abs(v - c) / abs(c) < 1e-4) for c in corpus)


_BLOCKS = re.compile(r"(```.*?```)", re.S)
_SENTENCE_END = re.compile(r"(?<=[.!?;])\s+")
WITHHELD_ALL = ("Je ne peux pas confirmer cette information : les chiffres que j'allais donner ne sont justifiés par aucun résultat "
                "d'outil.")


def withhold_ungrounded(answer: str, trace: list[dict]) -> tuple[str, list[str]]:
    """Validation BLOQUANTE minimale : retire de la réponse les affirmations chiffrées qu'aucun résultat d'outil ne justifie.

    Granularité : la phrase (ou la ligne de liste / de tableau) contenant le chiffre ; le reste de la réponse, les blocs de code
    (requêtes SQL) et les phrases justifiées sont conservés. Retourne (réponse sans les affirmations non justifiées, chiffres retirés).
    Si plus rien d'informatif ne reste, la réponse devient un refus explicite."""
    corpus = _corpus_numbers(trace)

    def bad(text: str) -> list[str]:
        return [raw for raw, v in extract_numbers(text) if not _is_grounded(v, corpus)]

    withheld: list[str] = []
    out = []
    for part in _BLOCKS.split(answer):
        if part.startswith("```"):
            out.append(part)
            continue
        for line in part.splitlines(keepends=True):
            if not bad(line):
                out.append(line)
                continue
            kept = []
            for sentence in _SENTENCE_END.split(line.rstrip("\n")):
                found = bad(sentence)
                if found:
                    withheld += found
                else:
                    kept.append(sentence)
            if kept:
                out.append(" ".join(kept) + ("\n" if line.endswith("\n") else ""))
    if not withheld:
        return answer, []
    text = re.sub(r"\n{3,}", "\n\n", "".join(out)).strip()
    if len(re.findall(r"[^\W\d_]+", _CODE.sub(" ", text))) < 4:
        # il ne reste que des miettes : refus explicite ; les requêtes citées restent visibles (elles montrent ce qui a été exécuté)
        text = "\n\n".join([WITHHELD_ALL, *_BLOCKS.findall(text)])
    return text, list(dict.fromkeys(withheld))


def enforce(answer: str, trace: list[dict], references: list[dict] | None = None, question: str = "") -> tuple[str, dict]:
    """verify() puis retrait des chiffres non justifiés. Retourne (réponse publiable, verdict) ; `verdict["withheld"]` liste ce qui a
    été retiré (`ungrounded` conserve ce que le modèle avait écrit, pour la traçabilité)."""
    verdict = verify(answer, trace, references, question)
    safe, withheld = withhold_ungrounded(answer, trace)
    return annotate_full(safe, {**verdict, "withheld": withheld}), {**verdict, "withheld": withheld}


def annotate(answer: str, verdict: dict) -> str:
    if verdict["ok"]:
        return answer
    if verdict.get("withheld"):
        return (answer + "\n\n⚠ Vérification : affirmation(s) chiffrée(s) retirée(s) car non justifiée(s) par un résultat d'outil "
                f"(chiffres : {', '.join(verdict['withheld'])}). Reformulez la question ou consultez les sources.")
    return (answer + "\n\n⚠ Vérification : ces chiffres n'apparaissent dans aucun résultat d'outil et "
            f"sont à confirmer : {', '.join(verdict['ungrounded'])}.")


# --- Phase 4 : vérification des sources, identifiants, citations de documents, limites ---------------------------------------------
_DOC_ID = re.compile(r"\b(DOC-[A-Z0-9]+(?:-[A-Z0-9]+)*)\b")
_PAGE_AFTER = re.compile(r"^[^.\n]{0,40}?\b(?:p\.|pages?)\s*(\d{1,3})\b", re.I)
_QUOTE = re.compile(r"«\s*([^»]{12,300}?)\s*»|\"([^\"]{12,300}?)\"")
_NON_WORD = re.compile(r"[\W_]+", re.U)


_GROUPED = re.compile(r"(?<=\d)[\s  ](?=\d{3}\b)")


def _norm(text: str) -> str:
    """Comparaison tolérante : casse, ponctuation, markdown, tirets et séparateurs de milliers (« 10 000 » = « 10000 »)."""
    t = _GROUPED.sub("", _DASHES.sub("-", text.replace("\\n", " ")).lower())
    return _NON_WORD.sub(" ", t).strip()


def _corpus_text(trace: list[dict], question: str = "") -> str:
    return " ".join(str(t.get(k, "")) for t in trace for k in ("result", "args")) + " " + question


def _validity_end(version: str | None) -> str | None:
    m = re.search(r"→\s*(\d{4}-\d{2}-\d{2})", version or "")
    return m.group(1) if m else None


_SQL_ARGS = ("query", "sql")


def _sql_statements(trace: list[dict]) -> list[str]:
    out = []
    for t in trace:
        args = t.get("args") or {}
        for k in _SQL_ARGS:
            v = args.get(k) if isinstance(args, dict) else None
            if isinstance(v, str) and re.match(r"\s*(select|with)\b", v, re.I):
                out.append(v)
    return out


def sql_measure_warnings(trace: list[dict], question: str = "") -> list[str]:
    """Avertissements déterministes sur les agrégats SQL de la trace (jamais bloquants) :

    - mesure dérivée : SUM/AVG d'une expression combinant plusieurs colonnes (ex. a * b). Aucune colonne ne porte cette grandeur : la
      réponse doit la présenter comme un calcul, pas comme une notion du catalogue, sauf si la question nomme déjà ces colonnes."""
    import sqlglot
    from sqlglot import exp

    q = _norm(question)
    warnings = []
    for sql in _sql_statements(trace):
        try:
            tree = sqlglot.parse_one(sql, read="postgres")
        except sqlglot.errors.SqlglotError:
            continue
        for agg in tree.find_all(exp.Sum, exp.Avg):
            arg = agg.this
            cols = [c.name.lower() for c in arg.find_all(exp.Column)]
            derived = isinstance(arg, (exp.Mul, exp.Add, exp.Sub, exp.Div, exp.Paren)) and len(set(cols)) >= 2
            if derived and not all(_norm(c) in q for c in cols):
                formula = arg.sql(dialect="postgres")
                warnings.append(f"Mesure dérivée : la réponse repose sur le calcul « {formula} », qui n'est pas une colonne des données ; "
                                "vérifier qu'il correspond à la notion demandée.")
    return list(dict.fromkeys(warnings))


def verify(answer: str, trace: list[dict], references: list[dict] | None = None, question: str = "") -> dict:
    """check() (chiffres) + vérifications documentaires. Tout est déterministe et repose sur les résultats d'outils.

    - unknown_ids : identifiants métier (SUP-…, REF-…, PO-…) cités mais absents des résultats d'outils et de la question ;
    - unknown_documents : document_id cités qui n'ont jamais été renvoyés par un outil documentaire ;
    - unverified_pages : page citée à côté d'un document alors que les extraits lus n'ont pas cette page ;
    - unverified_quotes : citation entre guillemets absente du texte des documents lus ;
    - warnings : limites (passage tronqué, résultat ERP partiel, document hors validité, instruction suspecte, source en panne)."""
    verdict = check(answer, trace)
    refs = references or []
    corpus = _norm(_corpus_text(trace, question))
    known_docs = {r["document_id"] for r in refs if r.get("document_id")} | set(_DOC_ID.findall(_corpus_text(trace)))

    entity_id = get_profile().entity_regex()
    unknown_ids = sorted({i for i in entity_id.findall(_DASHES.sub("-", answer)) if _norm(i) not in corpus})
    cited_docs = list(dict.fromkeys(_DOC_ID.findall(_DASHES.sub("-", answer))))
    unknown_docs = [d for d in cited_docs if d not in known_docs]

    pages: dict[str, set[int]] = {}
    for r in refs:
        if r.get("document_id") and r.get("page"):
            pages.setdefault(r["document_id"], set()).add(r["page"])
    unverified_pages = []
    for m in _DOC_ID.finditer(answer):
        pm = _PAGE_AFTER.match(answer[m.end(): m.end() + 60])
        if pm and m.group(1) in pages and int(pm.group(1)) not in pages[m.group(1)]:
            unverified_pages.append(f"{m.group(1)} p.{pm.group(1)}")

    doc_text = _norm(" ".join(str(t.get("result", "")) for t in trace if t.get("tool", "").startswith("sharepoint_")))
    unverified_quotes = []
    if doc_text:
        for m in _QUOTE.finditer(answer):
            q = m.group(1) or m.group(2)
            if _norm(q) not in doc_text:
                unverified_quotes.append(q[:80])

    warnings = []
    results = [str(t.get("result", "")) for t in trace]
    if any('"truncated": true' in r and '"untrusted"' in r for r in results):
        warnings.append("Un passage de document a été tronqué : le reste du document n'a pas été lu.")
    if any('"warnings": ["' in r for r in results):
        warnings.append("Un document contient des instructions suspectes : elles ont été ignorées (contenu non fiable).")
    if any(t.get("tool", "").startswith("erp_") and re.search(r'"next_offset": \d+', str(t.get("result", ""))) for t in trace):
        warnings.append("Résultat ERP partiel : seule une page a été lue (voir `total`) ; les totaux calculés à la main sont à confirmer.")
    if any(str(t.get("result", "")).startswith("ERREUR_SERVICE") for t in trace):
        warnings.append("Une source était indisponible : la réponse peut être incomplète.")
    today = reference_date()   # dates ISO comparées en chaînes ; sans date de référence, pas de contrôle de validité
    for r in refs:
        end = _validity_end(r.get("version"))
        if today and end and end < today and r.get("document_id") in cited_docs:
            warnings.append(f"{r['document_id']} : validité terminée le {end} (document potentiellement obsolète).")
    warnings += sql_measure_warnings(trace, question)
    warnings = list(dict.fromkeys(warnings))

    ok = verdict["ok"] and not (unknown_ids or unknown_docs or unverified_pages or unverified_quotes)
    return {**verdict, "ok": ok, "unknown_ids": unknown_ids, "unknown_documents": unknown_docs, "unverified_pages": unverified_pages,
            "unverified_quotes": unverified_quotes, "warnings": warnings}


def annotate_full(answer: str, verdict: dict) -> str:
    """annotate() + messages sur les identifiants, citations et limites."""
    notes = []
    for key, label in (("unknown_ids", "identifiants absents des résultats d'outils"),
                       ("unknown_documents", "documents cités mais jamais consultés"),
                       ("unverified_pages", "pages citées non retrouvées"),
                       ("unverified_quotes", "citations non retrouvées dans les documents lus")):
        if verdict.get(key):
            notes.append(f"{label} : {', '.join(verdict[key])}")
    out = annotate(answer, {**verdict, "ok": not verdict["ungrounded"]})
    if notes:
        out += "\n\n⚠ Vérification des sources : " + " ; ".join(notes) + "."
    if verdict.get("warnings"):
        out += "\n\nLimites : " + " ".join(verdict["warnings"])
    return out
