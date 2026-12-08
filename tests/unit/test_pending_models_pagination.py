"""Compatible paging for the legacy pending-model list."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from platform_core.algorithm_catalog_service import AlgorithmCatalogService
from platform_core.errors import PlatformError


class _PendingCatalog(AlgorithmCatalogService):
    def __init__(self, models, used=frozenset()):
        self.dependencies = SimpleNamespace(list_models=lambda project_id: models)
        self._used = set(used)

    def used_model_keys(self, project_id):
        return self._used


def _models(count=5):
    return [{"name": f"model-{index}.pt", "type": "pt", "size_bytes": index}
            for index in range(count)] + [{"name": "notes.txt", "type": "txt", "size_bytes": 0}]


def test_the_legacy_shape_is_unchanged_without_paging():
    payload = _PendingCatalog(_models()).v12_pending_models("p")
    assert payload["ok"] is True
    assert len(payload["items"]) == 5
    assert set(payload) == {"ok", "items"}


def test_a_bounded_page_reports_the_exact_total_and_next_flag():
    catalog = _PendingCatalog(_models())
    second = catalog.v12_pending_models("p", page=2, page_size=2)
    assert [row["name"] for row in second["items"]] == ["model-2.pt", "model-3.pt"]
    assert second["total"] == 5 and second["page"] == 2 and second["page_size"] == 2
    assert second["has_next"] is True
    last = catalog.v12_pending_models("p", page=3, page_size=2)
    assert [row["name"] for row in last["items"]] == ["model-4.pt"]
    assert last["has_next"] is False


def test_query_filters_before_paging_and_used_keys_stay_excluded():
    catalog = _PendingCatalog(_models(), used={"project::model-1.pt"})
    payload = catalog.v12_pending_models("p", page=1, page_size=2, query="MODEL-")
    names = [row["name"] for row in payload["items"]]
    assert payload["total"] == 4 and len(names) == 2
    assert "model-1.pt" not in names


def test_invalid_paging_is_refused_instead_of_clamped():
    catalog = _PendingCatalog(_models())
    with pytest.raises(PlatformError) as missing_size:
        catalog.v12_pending_models("p", page=1)
    assert missing_size.value.code == "PENDING_MODELS_INVALID_QUERY"
    with pytest.raises(PlatformError) as too_large:
        catalog.v12_pending_models("p", page=1, page_size=501)
    assert too_large.value.code == "PENDING_MODELS_INVALID_QUERY"
    with pytest.raises(PlatformError) as bad_page:
        catalog.v12_pending_models("p", page=0, page_size=10)
    assert bad_page.value.code == "PENDING_MODELS_INVALID_QUERY"
