"""Contrats successifs : sélection par date de validité (générique, aucune règle par fournisseur). Anciens bugs : ms-06."""
import json

import pytest

from connectors import s3
from connectors.exceptions import InvalidInput
from connectors.sharepoint.mock_connector import MinioSharePoint
from evaluation import multisource_truth as truth
from tests.connectors.conftest import make_pdf


def doc(i, supplier, start, end, penalty):
    return {"doc_id": i, "path": f"Achats/Contrats/{i}.pdf", "type": "contract", "format": "pdf", "domain": "achats",
            "title": f"Contrat {i}", "entities": {"supplier_id": [supplier]}, "facts": {"late_penalty_pct_per_week": penalty},
            "valid_from": start, "valid_to": end}


MANIFEST = [doc("CTR-A1", "SUP-1", "2023-07-01", "2025-06-30", 1.0), doc("CTR-A2", "SUP-1", "2025-07-01", "2027-12-31", 1.5),
            doc("CTR-B1", "SUP-2", "2023-07-01", "2025-06-30", 2.0),                              # expiré, pas de successeur
            # chevauchement volontaire
            doc("CTR-C1", "SUP-3", "2024-01-01", "2026-12-31", 1.0), doc("CTR-C2", "SUP-3", "2025-01-01", "2027-12-31", 2.0)]


@pytest.fixture()
def lib(monkeypatch):
    objects = {d["path"]: make_pdf([d["title"]]) for d in MANIFEST} | {"manifest.json": json.dumps(MANIFEST).encode()}
    monkeypatch.setattr(s3, "list_objects",
                        lambda b, prefix="": [{"key": k, "size": len(v), "modified": None} for k, v in objects.items()])
    monkeypatch.setattr(s3, "get_json", lambda b, k: json.loads(objects[k]))
    monkeypatch.setattr(s3, "get_bytes", lambda b, k, max_bytes=None: objects[k])
    return MinioSharePoint("sharepoint")


def ids(hits):
    return [h.document.document_id if hasattr(h, "document") else h.document_id for h in hits]


def test_current_contract_is_the_one_valid_on_the_reference_date(lib):
    assert ids(lib.find_by_entity("SUP-1", "contract", valid_on="2026-12-01")) == ["CTR-A2"]


def test_historical_date_selects_the_historical_contract(lib):
    assert ids(lib.find_by_entity("SUP-1", "contract", valid_on="2024-03-15")) == ["CTR-A1"]
    assert ids(lib.search(entity_id="SUP-1", doc_type="contract", valid_on="2024-03-15")) == ["CTR-A1"]


def test_boundaries_are_inclusive(lib):
    assert ids(lib.find_by_entity("SUP-1", "contract", valid_on="2025-06-30")) == ["CTR-A1"]
    assert ids(lib.find_by_entity("SUP-1", "contract", valid_on="2025-07-01")) == ["CTR-A2"]


def test_no_valid_contract_returns_nothing_instead_of_an_expired_one(lib):
    assert lib.find_by_entity("SUP-2", "contract", valid_on="2026-12-01") == []
    assert ids(lib.find_by_entity("SUP-2", "contract")) == ["CTR-B1"]        # sans date : tout est listé, l'agent voit les validités


def test_overlapping_contracts_are_both_returned_so_the_ambiguity_can_be_reported(lib):
    assert sorted(ids(lib.find_by_entity("SUP-3", "contract", valid_on="2026-06-01"))) == ["CTR-C1", "CTR-C2"]


@pytest.mark.parametrize("bad", ["demain", "2026-13-01", "2026/12/01", "2026-1-1", "' OR 1=1"])
def test_invalid_valid_on_is_rejected_not_silently_ignored(lib, bad):
    with pytest.raises(InvalidInput, match="AAAA-MM-JJ"):
        lib.find_by_entity("SUP-1", valid_on=bad)
    with pytest.raises(InvalidInput):
        lib.search(entity_id="SUP-1", valid_on=bad)


def test_versions_are_visible_in_the_returned_metadata(lib):
    infos = lib.find_by_entity("SUP-1", "contract")
    assert {i.document_id: i.version for i in infos} == {"CTR-A1": "2023-07-01 → 2025-06-30", "CTR-A2": "2025-07-01 → 2027-12-31"}


DATA = pytest.mark.skipif(not (truth.data_dir() / "sharepoint" / "manifest.json").exists(), reason="données NovaTel absentes")


@DATA
def test_real_data_at_most_one_contract_is_valid_per_supplier_and_one_supplier_has_none():
    """Faits réels du jeu de données (déterministes) : cas « un contrat valide » et « aucun contrat valide »."""
    from data.novatel.config import AS_OF_DATE
    suppliers = sorted({d["facts"]["supplier_id"] for d in truth.manifest() if d["type"] == "contract"})
    valid = {s: [d["doc_id"] for d in truth.manifest() if d["type"] == "contract" and d["facts"]["supplier_id"] == s
                 and d["valid_from"] <= AS_OF_DATE.isoformat() <= (d["valid_to"] or "9999")] for s in suppliers}
    assert all(len(v) <= 1 for v in valid.values())
    assert any(len(v) == 0 for v in valid.values()) and any(len(v) == 1 for v in valid.values())
