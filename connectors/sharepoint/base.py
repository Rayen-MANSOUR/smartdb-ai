"""Interface d'une bibliothèque documentaire. Le connecteur actuel lit une bibliothèque simulée dans MinIO ; un connecteur Microsoft Graph
(SharePoint Online) pourra l'implémenter sans changer le serveur MCP ni les agents. Aucun connecteur Graph n'existe à ce jour."""
from abc import ABC, abstractmethod

from connectors.sharepoint.models import DocumentInfo, Library, Passage, SearchHit, Unit


class DocumentLibrary(ABC):
    source_type = "sharepoint"

    @abstractmethod
    def health(self) -> bool: ...

    @abstractmethod
    def list_libraries(self) -> list[Library]: ...

    @abstractmethod
    def list_documents(self, library: str | None = None, folder: str | None = None, doc_type: str | None = None,
                       domain: str | None = None, limit: int = 50, offset: int = 0) -> tuple[list[DocumentInfo], int]: ...

    @abstractmethod
    def search(self, query: str | None = None, doc_type: str | None = None, domain: str | None = None, entity_id: str | None = None,
               valid_on: str | None = None, content: bool = False, limit: int = 10) -> list[SearchHit]: ...

    @abstractmethod
    def get_metadata(self, document_id: str) -> DocumentInfo: ...

    @abstractmethod
    def read(self, document_id: str, max_chars: int | None = None) -> tuple[Passage, list[dict]]:
        """(début du document, plan : [{label, kind, chars}])."""

    @abstractmethod
    def read_section(self, document_id: str, section: str | None = None, page: int | None = None, sheet: str | None = None,
                     offset: int = 0, max_chars: int | None = None) -> Passage: ...

    @abstractmethod
    def find_in_document(self, document_id: str, keyword: str, max_snippets: int = 5) -> list[dict]: ...

    @abstractmethod
    def find_by_entity(self, entity_id: str, doc_type: str | None = None, limit: int = 20,
                       valid_on: str | None = None) -> list[DocumentInfo]: ...

    @abstractmethod
    def get_original(self, document_id: str) -> tuple[bytes, str, str]:
        """(octets, nom de fichier, type MIME)."""

    def iter_units(self, document_id: str) -> tuple[DocumentInfo, list[Unit]]:
        """(métadonnées, contenu structuré en unités page/section/feuille) : lecture complète pour l'indexation. Passe par les mêmes
        contrôles que `read` (accès, taille, extraction sans exécution). Non abstraite : les implémentations existantes restent valides."""
        raise NotImplementedError

    def all_documents(self, page_size: int = 50) -> list[DocumentInfo]:
        """Tous les documents visibles par le principal courant (pagination du connecteur)."""
        out, offset = [], 0
        while True:
            docs, total = self.list_documents(limit=page_size, offset=offset)
            out += docs
            offset += len(docs)
            if not docs or offset >= total:
                return out
