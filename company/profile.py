"""Profil d'entreprise : tout ce qui rend la plateforme dépendante d'un métier (identifiants, glossaire, indices de sources, catalogue)
est décrit dans un fichier YAML (companies/<id>/company.yaml) plutôt que codé en dur dans les agents.

Module autonome : il n'importe aucun agent ni serveur MCP, pour pouvoir être utilisé partout sans dépendance circulaire."""
import json
import os
import re
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, field_validator

ROOT = Path(__file__).resolve().parent.parent
COMPANIES_DIR = ROOT / "companies"
DEFAULT_PROFILE = "novatel"
ENV_VAR = "COMPANY_PROFILE"

_NEVER_MATCHES = r"(?!)"


class EntityType(BaseModel):
    """Un type d'identifiant métier (ex. fournisseur SUP-001).

    verify : l'identifiant cité dans une réponse doit apparaître dans un résultat d'outil (vérification du Critic).
    handoff : l'identifiant extrait d'une réponse est transmis à l'agent documentaire."""
    name: str
    label: str
    pattern: str
    example: str
    verify: bool = False
    handoff: bool = False

    @field_validator("pattern")
    @classmethod
    def _pattern_valide(cls, value: str) -> str:
        try:
            re.compile(value)
        except re.error as e:
            raise ValueError(f"Motif d'identifiant invalide « {value} » : {e}") from e
        return value


class Term(BaseModel):
    name: str
    definition: str


class Metric(BaseModel):
    name: str
    definition: str
    source: str | None = None
    unit: str | None = None


class CompanyProfile(BaseModel):
    id: str
    name: str
    description: str = ""
    language: str = "fr"
    reference_date: str | None = None
    catalog: str = "data/catalog.json"
    database_hint: str = ""
    datalake_hint: str = ""
    entities: list[EntityType] = Field(default_factory=list)
    glossary: list[Term] = Field(default_factory=list)
    metrics: list[Metric] = Field(default_factory=list)
    join_keys: list[str] = Field(default_factory=list)
    knowledge_strategy: Literal["auto", "metadata", "direct", "rag"] = "auto"
    corpus_audit: str | None = None   # chemin du JSON produit par `python -m rag.audit --json`
    demo_questions: list[str] = Field(default_factory=list)

    def entity_regex(self, handoff: bool = False) -> re.Pattern[str]:
        """Regex des identifiants à vérifier (verify) ou à transmettre à l'agent documentaire (handoff=True)."""
        patterns = [e.pattern for e in self.entities if (e.handoff if handoff else e.verify)]
        if not patterns:
            return re.compile(_NEVER_MATCHES)
        body = "|".join(f"(?:{p})" if "|" in p else p for p in patterns)
        return re.compile(rf"\b(?:{body})\b")

    def load_catalog(self) -> list[dict]:
        return json.loads(Path(self.catalog).read_text(encoding="utf-8"))

    def load_corpus_audit(self) -> dict | None:
        """Audit du corpus documentaire du pack (rapport de rag/audit.py), ou None si le pack n'en référence pas."""
        if not self.corpus_audit:
            return None
        return json.loads(Path(self.corpus_audit).read_text(encoding="utf-8"))

    def default_reference_date(self) -> str:
        """Date la plus récente (`as_of`) du catalogue, ou chaîne vide si le catalogue n'en porte aucune."""
        dates = [s["as_of"] for s in self.load_catalog() if s.get("as_of")]
        return max(dates) if dates else ""

    def demo_question(self, index: int = 0) -> str:
        """Question de démonstration n°index (la première si l'index dépasse) ; chaîne vide si le profil n'en définit pas."""
        if not self.demo_questions:
            return ""
        return self.demo_questions[index] if 0 <= index < len(self.demo_questions) else self.demo_questions[0]

    def render(self, prompt: str) -> str:
        """Remplace les jetons <<…>> d'un gabarit de prompt par les valeurs du profil."""
        tokens = {
            "<<COMPANY>>": self.name,
            "<<DB_HINT>>": self.database_hint,
            "<<LAKE_HINT>>": self.datalake_hint,
            "<<ENTITY_EXAMPLES>>": ", ".join(f"{e.label} {e.example}" for e in self.entities),
            "<<ID_EXAMPLES>>": ", ".join(e.example for e in self.entities),
            "<<JOIN_KEYS>>": ", ".join(self.join_keys),
        }
        for token, value in tokens.items():
            prompt = prompt.replace(token, value)
        return prompt

    def semantic_block(self) -> str:
        """Métriques et glossaire en texte, à joindre à un prompt ; chaîne vide si le profil n'en définit pas."""
        lines = []
        if self.metrics:
            lines.append("Métriques :")
            for m in self.metrics:
                details = ", ".join(x for x in (f"source : {m.source}" if m.source else "", f"unité : {m.unit}" if m.unit else "") if x)
                lines.append(f"- {m.name} : {m.definition}" + (f" ({details})" if details else ""))
        if self.glossary:
            lines.append("Glossaire :")
            lines.extend(f"- {t.name} : {t.definition}" for t in self.glossary)
        return "\n".join(lines)


def _yaml_path(ref: str) -> Path:
    candidate = Path(ref)
    if candidate.suffix.lower() in (".yaml", ".yml") or candidate.is_file():
        return candidate
    return COMPANIES_DIR / ref / "company.yaml"


def _resolve(value: str, base: Path) -> str:
    """Chemin absolu inchangé ; chemin relatif : relatif au dossier du profil s'il y existe, sinon à la racine du dépôt."""
    candidate = Path(value)
    if candidate.is_absolute():
        return str(candidate)
    return str(base / candidate if (base / candidate).is_file() else ROOT / candidate)


def load_profile(ref: str | None = None) -> CompanyProfile:
    """Charge companies/<ref>/company.yaml, ou un fichier YAML donné par son chemin.
    Sans `ref` : variable d'environnement COMPANY_PROFILE, sinon « novatel »."""
    ref = ref or os.getenv(ENV_VAR) or DEFAULT_PROFILE
    path = _yaml_path(ref)
    if not path.is_file():
        raise FileNotFoundError(f"Profil d'entreprise introuvable : {path}")
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    data["catalog"] = _resolve(data.get("catalog", CompanyProfile.model_fields["catalog"].default), path.parent)
    if data.get("corpus_audit"):
        data["corpus_audit"] = _resolve(data["corpus_audit"], path.parent)
    return CompanyProfile(**data)


_profile: CompanyProfile | None = None


def get_profile() -> CompanyProfile:
    """Profil actif, chargé une seule fois."""
    global _profile
    if _profile is None:
        _profile = load_profile()
    return _profile


def reload_profile(ref: str | None = None) -> CompanyProfile:
    """Recharge le profil actif (utile aux tests) ; `ref` suit les mêmes règles que load_profile."""
    global _profile
    _profile = load_profile(ref)
    return _profile
