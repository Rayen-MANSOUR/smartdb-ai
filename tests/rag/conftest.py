"""Corpus de test en mémoire (sans MinIO, sans modèle, sans Docker) : bibliothèque factice + Qdrant en mémoire + embedder à hachage."""
import pytest

from connectors.exceptions import ConnectorError
from connectors.sharepoint.models import DocumentInfo, Unit
from rag.config import RagConfig
from rag.embeddings import HashEmbedder
from rag.store import VectorStore


def info(doc_id, title, type_, source_id, entities=None, valid_from=None, valid_to=None, sensitivity="internal", version=None):
    return DocumentInfo(document_id=doc_id, title=title, type=type_, format="pdf", domain="achats", library="Achats", folder="Achats/X",
                        path=f"Achats/X/{doc_id}.pdf", language="fr", valid_from=valid_from, valid_to=valid_to, version=version,
                        entities=entities or {}, sensitivity=sensitivity, source_id=source_id)


def page(text, n=1):
    return Unit(kind="page", label=f"p.{n}", number=n, text=text)


def section(label, text):
    return Unit(kind="section", label=label, text=text)


class FakeLibrary:
    """Même interface que le connecteur pour l'indexation : all_documents() et iter_units()."""

    def __init__(self, docs: dict[str, tuple[DocumentInfo, list[Unit]]]):
        self.docs = docs
        self.broken: set[str] = set()

    def all_documents(self, page_size: int = 50):
        return [i for i, _ in self.docs.values()]

    def iter_units(self, document_id):
        if document_id in self.broken:
            raise ConnectorError("document illisible")
        i, u = self.docs[document_id]
        return i, list(u)


def corpus() -> dict[str, tuple[DocumentInfo, list[Unit]]]:
    c = {}

    def add(i, units):
        c[i.document_id] = (i, units)
    def contract(doc_id, number, supplier, valid_from, valid_to, text):
        ents = {"supplier_id": [supplier], "contract_id": [number]}
        add(info(doc_id, f"Contrat {number}", "contract", "docs_contracts", ents, valid_from, valid_to), [page(text)])

    contract("DOC-CTR-OLD", "CTR-2023-001", "SUP-001", "2023-07-01", "2025-06-30",
             "Contrat fournisseur SUP-001. Pénalité de retard 1,5 % par semaine - plafond 5 %. Délai de livraison contractuel 54 jours.")
    contract("DOC-CTR-NEW", "CTR-2025-006", "SUP-001", "2025-07-01", "2027-12-31",
             "Contrat fournisseur SUP-001. Pénalité de retard 2,5 % par semaine - plafond 8 %. Délai de livraison contractuel 60 jours.")
    contract("DOC-CTR-OTHER", "CTR-2025-007", "SUP-002", "2025-07-01", "2027-12-31",
             "Contrat fournisseur SUP-002. Pénalité de retard 1 % par semaine. Délai de livraison contractuel 45 jours.")
    add(info("DOC-DS-REF-0002", "Fiche technique REF-0002", "datasheet", "docs_datasheets", {"product_id": ["REF-0002"]}),
        [page("Câble optique 144 fibres. MTBF garanti : 197000 heures. Garantie constructeur : 3 ans.")])
    add(info("DOC-AUD-SUP-001", "Audit SUP-001", "audit_report", "docs_audits", {"supplier_id": ["SUP-001"]}, "2026-05-15", None,
             sensitivity="confidential"),
        [section("Conclusion", "Classement du fournisseur : B (note 87/100). Retards de livraison récurrents constatés.")])
    add(info("DOC-SUB-000", "Procédure de substitution SUB-000", "substitution_procedure", "docs_procedures", {"product_id": ["REF-0009"]}),
        [section("Procédure", "Remplacement de REF-0009 par REF-0147. Compatibilité partielle : mise à jour du firmware requise."),
         section("Étapes", "1. Mettre l'équipement hors tension. 2. Installer la référence de remplacement. 3. Valider avec le NOC.")])
    add(info("DOC-LONG", "Journal long", "note", "docs_procedures"),
        [section("Journal", "\n".join(f"Ligne {i} : événement de maintenance numéro {i} sur le site alpha." for i in range(60)))])
    return c


@pytest.fixture()
def cfg():
    return RagConfig(qdrant_url=":memory:", collection="test_docs", chunk_tokens=64, chunk_overlap=8)


@pytest.fixture()
def lib():
    return FakeLibrary(corpus())


@pytest.fixture()
def embedder():
    return HashEmbedder()


@pytest.fixture()
def store(cfg, embedder):
    return VectorStore(cfg, dim=embedder.dim)
