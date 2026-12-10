"""Contrôle de cohérence d'un profil d'entreprise et génération d'un squelette de pack à partir d'un catalogue de sources."""
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from company.profile import ROOT, CompanyProfile
from knowledge.strategy import corpus_from_profile, decide


@dataclass
class ProfileReport:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    infos: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def check_profile(profile: CompanyProfile) -> ProfileReport:
    """Erreurs : le profil est incohérent. Avertissements : le profil est utilisable mais incomplet.

    Une source de métrique est valide si elle désigne un source_id, un nom ou un type de stockage (ex. « erp ») du catalogue."""
    report = ProfileReport()
    try:
        catalog: list[dict] | None = profile.load_catalog()
    except (OSError, ValueError) as e:
        report.errors.append(f"Catalogue illisible ({profile.catalog}) : {e}")
        catalog = None

    for name, count in Counter(e.name for e in profile.entities).items():
        if count > 1:
            report.errors.append(f"Nom d'entité en double : {name}")
    for e in profile.entities:
        if not re.fullmatch(e.pattern, e.example):
            report.errors.append(f"Entité « {e.name} » : l'exemple « {e.example} » ne correspond pas au motif {e.pattern}")

    dates: list[str] = []
    if catalog is not None:
        known = {v for s in catalog for v in (s.get("source_id"), s.get("name"), s.get("storage")) if v}
        for m in profile.metrics:
            if m.source and m.source not in known:
                report.errors.append(f"Métrique « {m.name} » : source inconnue du catalogue ({m.source})")
        keys = {k for s in catalog for k in (*s.get("columns", []), *s.get("join_keys", []))}
        for key in profile.join_keys:
            if key not in keys:
                report.warnings.append(f"Clé de jointure absente du catalogue : {key}")
        dates = [s["as_of"] for s in catalog if s.get("as_of")]

    if not profile.entities:
        report.warnings.append("Aucune entité définie : le Critic ne vérifiera aucun identifiant.")
    if not profile.metrics and not profile.glossary:
        report.warnings.append("Couche sémantique vide : ni métrique ni glossaire.")
    if not (profile.reference_date or dates):
        report.warnings.append("Pas de date de référence : ni dans le profil, ni (as_of) dans le catalogue.")
    _knowledge_info(profile, report)
    return report


def _knowledge_info(profile: CompanyProfile, report: ProfileReport) -> None:
    """Stratégie documentaire retenue, en information (avertissement seulement si l'audit du corpus est inutilisable)."""
    try:
        corpus = corpus_from_profile(profile)
        if corpus is None and profile.knowledge_strategy == "auto":
            report.infos.append("Stratégie de connaissance : auto, mais le choix demande un corpus_audit (python -m rag.audit --json).")
            return
        strategy, reasons = decide(corpus, profile.knowledge_strategy)
    except (OSError, ValueError) as e:
        report.warnings.append(f"Audit du corpus inutilisable : {e}")
        return
    report.infos.append(f"Stratégie de connaissance : {strategy} ({' ; '.join(reasons)})")


def _catalog_ref(path: Path) -> str:
    resolved = path.resolve()
    try:
        return resolved.relative_to(ROOT).as_posix()
    except ValueError:
        return resolved.as_posix()


def draft_profile(catalog_path: str | Path, company_id: str | None = None) -> dict:
    """Squelette de company.yaml déduit d'un catalogue : indices de sources et clés de jointure communes à plusieurs sources.
    Les entités, le glossaire, les métriques et les questions de démonstration sont à compléter à la main."""
    path = Path(catalog_path)
    catalog = json.loads(path.read_text(encoding="utf-8"))
    company_id = company_id or re.sub(r"\W+", "_", path.resolve().parent.name).strip("_").lower() or "entreprise"

    def names(storage: str) -> list[str]:
        return [s.get("name") or s["source_id"] for s in catalog if s.get("storage") == storage]

    tables, files = names("postgres"), names("minio")
    counts = Counter(k for s in catalog for k in dict.fromkeys(s.get("join_keys", [])))
    shared = sorted((k for k, n in counts.items() if n > 1), key=lambda k: (-counts[k], k))
    return {
        "id": company_id,
        "name": company_id.replace("_", " ").title(),
        "description": "À compléter",
        "language": "fr",
        "catalog": _catalog_ref(path),
        "database_hint": f"PostgreSQL ({', '.join(tables)})" if tables else "",
        "datalake_hint": f"fichiers du datalake ({', '.join(files)})" if files else "",
        "entities": [],
        "glossary": [],
        "metrics": [],
        "join_keys": shared,
        "knowledge_strategy": "auto",
        "demo_questions": [],
    }
