from pydantic import BaseModel, Field


class AskRequest(BaseModel):
    question: str = Field(min_length=3, max_length=1000)


class SourceUsed(BaseModel):
    source_id: str
    reason: str = ""
    storage: str


class ToolStep(BaseModel):
    agent: str
    tool: str
    args: str
    result: str  # tronqué : l'API n'expose pas les résultats complets


class Verdict(BaseModel):
    ok: bool
    ungrounded: list[str]
    checked: int
    # Phase 4 (optionnels : les anciens clients les ignorent)
    unknown_ids: list[str] = Field(default_factory=list)
    unknown_documents: list[str] = Field(default_factory=list)
    unverified_pages: list[str] = Field(default_factory=list)
    unverified_quotes: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    withheld: list[str] = Field(default_factory=list)   # chiffres retirés de la réponse (non justifiés par un outil)


class Reference(BaseModel):
    """Provenance d'une information, produite par les outils (jamais par le LLM). Voir connectors/models.py."""

    source_type: str
    source_id: str
    tool: str | None = None
    document_id: str | None = None
    title: str | None = None
    path: str | None = None
    page: int | None = None
    section: str | None = None
    sheet: str | None = None
    table: str | None = None
    query: str | None = None
    endpoint: str | None = None
    entity_ids: list[str] = Field(default_factory=list)
    version: str | None = None


class AskResponse(BaseModel):
    answer: str
    sources: list[SourceUsed]
    agents: list[str]
    steps: list[ToolStep]
    verdict: Verdict | None = None
    references: list[Reference] = Field(default_factory=list)   # additif : absent des anciennes réponses = liste vide
    duration_s: float


class SourceInfo(BaseModel):
    source_id: str
    type: str
    storage: str
    description: str
    columns: list[str]
