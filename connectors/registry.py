"""Source Registry : vue unique des sources, construite sur data/catalog.json (pas de second catalogue).

Elle répond à : quelles sources existent, quel serveur MCP (donc quel agent) sait les lire, que peut-on y faire, par quelles clés
les relier. Discovery l'utilise pour proposer les sources au modèle, le Supervisor pour router, les tests pour vérifier la cohérence.
Ajouter une source = l'ajouter au générateur du catalogue (`data/novatel/catalog.py`) avec son `storage` ; si son stockage a déjà un
connecteur et un serveur MCP, rien d'autre à écrire. Voir docs/source_registry.md."""
from functools import lru_cache

from pydantic import BaseModel, Field

from data.catalog_reader import load_catalog

# Le serveur MCP (et donc l'agent) qui lit chaque type de stockage ; l'agent par défaut quand une seule source est en jeu.
AGENT_OF_SERVER = {"database": "database", "storage": "file", "sharepoint": "document", "erp": "erp"}
DISCOVERY_FIELDS = ("source_id", "storage", "description", "columns", "join_keys")


class Source(BaseModel):
    source_id: str
    type: str
    storage: str
    location: str
    domain: str
    description: str
    columns: list[str] = Field(default_factory=list)
    join_keys: list[str] = Field(default_factory=list)
    relations: list[dict] = Field(default_factory=list)
    queryable: bool = True
    sensitivity: str = "internal"
    mcp_server: str
    capabilities: list[str] = Field(default_factory=list)
    owner: str = ""
    as_of: str = ""
    entities: list[str] = Field(default_factory=list)
    document_formats: list[str] = Field(default_factory=list)
    document_count: int | None = None

    @property
    def agent(self) -> str:
        return AGENT_OF_SERVER[self.mcp_server]

    @property
    def is_document(self) -> bool:
        return self.storage == "sharepoint"


class SourceRegistry:
    def __init__(self, entries: list[dict] | None = None):
        raw = load_catalog() if entries is None else entries
        self._by_id: dict[str, Source] = {}
        for e in raw:
            known = {k: v for k, v in e.items() if k in Source.model_fields}
            if "mcp_server" not in known:
                raise ValueError(f"source {e.get('source_id')} sans mcp_server : régénérer data/catalog.json (--catalog-only)")
            self._by_id[e["source_id"]] = Source(**known)

    def all(self) -> list[Source]:
        return list(self._by_id.values())

    def get(self, source_id: str) -> Source:
        try:
            return self._by_id[source_id]
        except KeyError:
            raise KeyError(f"source inconnue : {source_id}") from None

    def __contains__(self, source_id: str) -> bool:
        return source_id in self._by_id

    def find(self, storage: str | None = None, domain: str | None = None, capability: str | None = None,
             mcp_server: str | None = None, queryable: bool | None = None) -> list[Source]:
        return [s for s in self._by_id.values()
                if (storage is None or s.storage == storage) and (domain is None or s.domain == domain)
                and (capability is None or capability in s.capabilities) and (mcp_server is None or s.mcp_server == mcp_server)
                and (queryable is None or s.queryable == queryable)]

    def servers(self) -> dict[str, list[str]]:
        """{serveur MCP : [source_id]}."""
        out: dict[str, list[str]] = {}
        for s in self._by_id.values():
            out.setdefault(s.mcp_server, []).append(s.source_id)
        return out

    def shared_keys(self, a: str, b: str) -> list[str]:
        """Clés de jointure communes à deux sources (ex. supplier_id entre un contrat PDF et une table fournisseurs)."""
        return sorted(set(self.get(a).join_keys) & set(self.get(b).join_keys))

    def sources_with_key(self, key: str) -> list[str]:
        return [s.source_id for s in self._by_id.values() if key in s.join_keys]

    def discovery_view(self) -> list[dict]:
        """Vue compacte envoyée au modèle de découverte : uniquement les sources exposées aux agents."""
        return [{k: getattr(s, k) for k in DISCOVERY_FIELDS} for s in self._by_id.values() if s.queryable]

    def agents_for(self, source_ids: list[str]) -> list[str]:
        """Agents nécessaires, dans l'ordre : database, file, erp, document (sans doublon)."""
        needed = {self.get(i).agent for i in source_ids}
        return [a for a in ("database", "file", "erp", "document") if a in needed]


@lru_cache(maxsize=1)
def get_source_registry() -> SourceRegistry:
    return SourceRegistry()
