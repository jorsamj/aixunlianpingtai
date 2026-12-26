"""Batch 4: one GET owner, thin Python compatibility, no duplicate route."""

from __future__ import annotations

import inspect
from types import SimpleNamespace
from typing import Any

from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

import app as platform
from platform_core.runtime_catalog_service import RuntimeCatalogService


def _flatten_routes(routes):
    for route in routes:
        if type(route).__name__ == "_IncludedRouter":
            yield from _flatten_routes(route.original_router.routes)
        elif isinstance(route, APIRoute):
            yield route


def test_training_options_has_one_effective_get_and_preserves_python_defaults(monkeypatch):
    routes = [route for route in _flatten_routes(platform.app.routes)
              if getattr(route, "path", None) == "/api/training_options"]
    assert len(routes) == 1
    route = routes[0]
    assert route.methods == {"GET"}
    assert route.endpoint.__module__ == "platform_core.runtime_catalog_api"
    assert route.endpoint.__name__ == "training_options"
    assert "get" in platform.app.openapi()["paths"]["/api/training_options"]
    assert "post" not in platform.app.openapi()["paths"]["/api/training_options"]
    signature = inspect.signature(platform.training_options)
    assert list(signature.parameters) == ["project_id", "algorithm_id"]
    assert signature.parameters["project_id"].default is None
    assert signature.parameters["algorithm_id"].default is None

    calls: list[tuple[Any, ...]] = []
    sentinel = {"ok": True, "targets": [{"id": "delegation-sentinel"}], "training_presets": {}}

    def fake_training_options(self, project_id=None, algorithm_id=None):
        calls.append((project_id, algorithm_id))
        return sentinel

    monkeypatch.setattr(RuntimeCatalogService, "training_options", fake_training_options)
    monkeypatch.setattr(platform, "_auth_test_bypass_enabled", lambda: True)
    assert platform.training_options() is sentinel
    assert platform.training_options("p", "a") is sentinel
    client = TestClient(platform.app)
    response = client.get("/api/training_options", params={"project_id": "p", "algorithm_id": "a"})
    assert response.status_code == 200
    assert response.json() == sentinel
    assert calls == [(None, None), ("p", "a"), ("p", "a")]


def test_specified_algorithm_branch_catalog_read_count_is_observed(monkeypatch, tmp_path):
    """Observation only: the approved GET keeps its existing two catalog reads."""
    reads = []

    def algorithm_rows(_file):
        reads.append(str(_file))
        return []

    class _Nodes:
        def __init__(self, _repository):
            pass

        def list_public(self):
            return []

    class _Artifacts:
        def __init__(self, **_kwargs):
            self.repository = SimpleNamespace(config=lambda: {"storage_source_id": ""})

    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    monkeypatch.setattr(platform, "get_active_ultralytics_env", lambda: {})
    monkeypatch.setattr(platform, "get_active_paddle_env", lambda: {})
    monkeypatch.setattr(platform, "list_algorithm_assets", algorithm_rows)
    monkeypatch.setattr(platform, "_algorithm_is_external", lambda _row: False)
    monkeypatch.setattr(platform, "_prepared_mother_model_rows", lambda: [])
    monkeypatch.setattr(platform, "_authorize_business_file_project", lambda _project: {"ok": True})
    monkeypatch.setattr(platform, "_scoped_algorithm_pt_rows", lambda _project, _algorithm: [])
    monkeypatch.setattr(platform, "ServiceNodeRepository", _Nodes)
    monkeypatch.setattr(platform, "ModelArtifactService", _Artifacts)
    monkeypatch.setattr(platform, "storage_source_repository", lambda: SimpleNamespace(get=lambda _source: None))
    monkeypatch.setattr(platform, "read_json", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(platform, "_cached_legacy_health", lambda _server: {"status": "unknown"})

    response = platform.training_options("project-observation", "algorithm-observation")
    assert response["ok"] is True
    assert len(reads) == 2
