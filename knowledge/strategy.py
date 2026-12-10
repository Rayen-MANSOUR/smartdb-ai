"""Stratégie d'accès aux documents, choisie d'après l'audit du corpus (rag/audit.py) :

- direct   : le corpus entier tient dans le contexte du modèle ;
- metadata : recherche par métadonnées et entités, puis lecture ciblée (stratégie actuelle de l'agent documentaire) ;
- rag      : recherche sémantique sur des passages indexés (corpus trop gros ou trop long pour la lecture ciblée).

Seuils réglables par variables d'environnement : KNOWLEDGE_DIRECT_MAX_TOKENS (6000), KNOWLEDGE_MAX_DOCUMENTS (2000),
KNOWLEDGE_MAX_MEDIAN_TOKENS (1000), KNOWLEDGE_MIN_ENTITY_RATIO (0.5 : part minimale de documents portant des entités).

    uv run python -m knowledge.strategy [profil]     # lit le champ corpus_audit du pack d'entreprise"""
import argparse
import os
import sys
from dataclasses import dataclass

STRATEGIES = ("auto", "direct", "metadata", "rag")
DEFAULT_AVAILABLE = ("direct", "metadata")     # « rag » n'est pas branché


@dataclass(frozen=True)
class CorpusProfile:
    documents: int
    total_tokens: int
    median_tokens: int
    p95_tokens: int
    max_tokens: int
    with_entities: int | None = None     # None : audit sans comptage des entités (critère ignoré)

    @classmethod
    def from_audit(cls, report: dict) -> "CorpusProfile":
        """Construit le profil depuis le JSON de rag/audit.py."""
        try:
            per_doc = report["tokens_per_doc"]
            return cls(documents=report["documents"], total_tokens=report["total_tokens_est"], median_tokens=per_doc["median"],
                       p95_tokens=per_doc["p95"], max_tokens=per_doc["max"], with_entities=report.get("with_entities"))
        except KeyError as e:
            raise ValueError(f"Audit du corpus incomplet : champ manquant {e}") from e


def _threshold(name: str, default: float) -> float:
    raw = os.getenv(name)
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        raise ValueError(f"{name} doit être un nombre (reçu : {raw!r})") from None


def recommend(corpus: CorpusProfile) -> tuple[str, list[str]]:
    """Stratégie conseillée pour ce corpus et les raisons du choix."""
    direct_max = _threshold("KNOWLEDGE_DIRECT_MAX_TOKENS", 6000)
    max_documents = _threshold("KNOWLEDGE_MAX_DOCUMENTS", 2000)
    max_median = _threshold("KNOWLEDGE_MAX_MEDIAN_TOKENS", 1000)
    min_entity_ratio = _threshold("KNOWLEDGE_MIN_ENTITY_RATIO", 0.5)

    if corpus.total_tokens <= direct_max:
        return "direct", [f"le corpus entier tient dans le contexte : {corpus.total_tokens} tokens ≤ {direct_max:g}"]

    reasons = []
    if corpus.documents > max_documents:
        reasons.append(f"{corpus.documents} documents > {max_documents:g}")
    if corpus.median_tokens > max_median:
        reasons.append(f"document médian de {corpus.median_tokens} tokens > {max_median:g}")
    if corpus.with_entities is not None and corpus.documents and corpus.with_entities < min_entity_ratio * corpus.documents:
        reasons.append(f"seulement {corpus.with_entities} documents sur {corpus.documents} portent des entités "
                       f"(minimum : {min_entity_ratio:.0%})")
    if reasons:
        return "rag", reasons

    entities = "tous ou presque portent des entités" if corpus.with_entities is not None else "entités non auditées"
    return "metadata", [f"corpus moyen : {corpus.documents} documents, médiane de {corpus.median_tokens} tokens ({entities})"]


def decide(corpus: CorpusProfile | None, requested: str = "auto", available: tuple[str, ...] = DEFAULT_AVAILABLE) -> tuple[str, list[str]]:
    """Stratégie retenue. Celle imposée par le pack est respectée ; « auto » prend la recommandation.
    Une stratégie qui n'est pas branchée (par défaut « rag ») se replie sur « metadata », en le disant dans les raisons."""
    if requested not in STRATEGIES:
        raise ValueError(f"Stratégie inconnue : {requested!r} (attendu : {', '.join(STRATEGIES)})")
    if requested == "auto":
        if corpus is None:
            raise ValueError("Stratégie « auto » impossible sans audit du corpus (champ corpus_audit du pack).")
        chosen, reasons = recommend(corpus)
    else:
        chosen, reasons = requested, [f"stratégie imposée par le pack : {requested}"]

    if chosen not in available:
        if "metadata" not in available:
            raise ValueError(f"Stratégie « {chosen} » non branchée et aucun repli disponible (branchées : {', '.join(available)}).")
        reasons = [*reasons, f"« {chosen} » n'est pas branchée : repli sur metadata"]
        chosen = "metadata"
    return chosen, reasons


def corpus_from_profile(profile) -> CorpusProfile | None:
    """Corpus décrit par le champ corpus_audit du pack, ou None s'il n'en référence pas."""
    report = profile.load_corpus_audit()
    return CorpusProfile.from_audit(report) if report is not None else None


def main(argv: list[str] | None = None) -> int:
    from company.profile import load_profile      # import différé : ce module reste utilisable sans le paquet company

    parser = argparse.ArgumentParser(prog="python -m knowledge.strategy", description="Stratégie documentaire d'un pack d'entreprise.")
    parser.add_argument("profile", nargs="?", help="identifiant ou chemin d'un YAML (défaut : COMPANY_PROFILE, sinon novatel)")
    args = parser.parse_args(argv)
    try:
        profile = load_profile(args.profile)
        corpus = corpus_from_profile(profile)
        print(f"Profil : {profile.id} · stratégie demandée : {profile.knowledge_strategy}")
        if corpus:
            entities = "non audité" if corpus.with_entities is None else f"{corpus.with_entities}/{corpus.documents}"
            print(f"Corpus : {corpus.documents} documents, {corpus.total_tokens} tokens (médiane {corpus.median_tokens}, "
                  f"p95 {corpus.p95_tokens}, max {corpus.max_tokens}) · documents avec entités : {entities}")
            strategy, reasons = recommend(corpus)
            print(f"Recommandation : {strategy}", *reasons, sep="\n  - ")
        strategy, reasons = decide(corpus, profile.knowledge_strategy)
    except (OSError, ValueError) as e:
        print(f"ERREUR : {e}")
        return 1
    print(f"Décision : {strategy} (branchées : {', '.join(DEFAULT_AVAILABLE)})", *reasons, sep="\n  - ")
    return 0


if __name__ == "__main__":
    sys.exit(main())
