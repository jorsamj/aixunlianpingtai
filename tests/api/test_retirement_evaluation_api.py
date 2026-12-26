"""HTTP acceptance for the two new surfaces: closed retirement vs. open evaluation.

These tests build a minimal application instead of importing the whole platform app,
so they assert the *route contracts* that this batch added:

* the production retirement admission wiring answers HTTP 409 and never executes;
* the independent evaluation router creates, lists and scopes records, and leaks
  nothing across projects.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from platform_core.errors import PlatformError, error_body
from platform_core.model_evaluation_api import create_model_evaluation_router
from platform_core.model_evaluation_service import (
    ModelEvaluationDependencies,
    ModelEvaluationService,
)
from platform_core.model_evaluation_store import ModelEvaluationStore
from platform_core.model_evaluation_tasks import open_store
from platform_core.task_runtime import ArtifactStore, TaskRepository
from platform_core.task_runtime.models import utc_now
from platform_core.version_retirement_admission_api import create_version_retirement_admission_router


def _client(*routers) -> TestClient:
    app = FastAPI()

    @app.exception_handler(PlatformError)
    def _platform_error(_request, error: PlatformError):
        return JSONResponse(error_body(error), status_code=error.status_code)

    for router in routers:
        app.include_router(router)
    return TestClient(app)


def test_retirement_admission_is_closed_in_the_production_wiring():
    """The factory ``app.py`` passes returns None, so the route is the 409 guard."""
    client = _client(create_version_retirement_admission_router(
        lambda _project_id: None, authorize_project=lambda _project_id: None,
    ))
    response = client.post(
        "/api/v12/projects/p/algorithms/a/version-retirement/admit",
        json={
            "action": "rollback", "expected_current_version_id": "v5",
            "preflight_revision": 0, "preflight_digest": "0" * 64, "confirmed": True,
        },
    )
    assert response.status_code == 409
    assert response.json()["code"] == "EXTERNAL_VERSION_RETIREMENT_DISABLED"


def test_retirement_recovery_route_is_closed_too():
    client = _client(create_version_retirement_admission_router(
        lambda _project_id: None, authorize_project=lambda _project_id: None,
    ))
    response = client.post(
        "/api/v12/projects/p/algorithms/a/version-retirement/recover", json={"limit": 10},
    )
    assert response.status_code == 409
    assert response.json()["code"] == "EXTERNAL_VERSION_RETIREMENT_DISABLED"


class _Materials:
    def get_many(self, _ids):
        return []


class _Annotations:
    def get_many(self, _ids):
        return {}


class _Usage:
    def query_filter(self, *_args, **_kwargs):
        return {"revision": 1, "coverage": "complete", "index_health": "ok", "by_image_id": {}}


def _evaluation_client(tmp_path):
    store = ModelEvaluationStore(tmp_path / "runs.sqlite3", clock=utc_now)
    tasks = TaskRepository(tmp_path / "tasks.sqlite3")
    artifacts = ArtifactStore(tmp_path / "artifacts")
    track = {"authorized": []}

    def authorize(project_id: str) -> None:
        track["authorized"].append(project_id)
        if project_id not in {"p", "q"}:
            raise PlatformError("PROJECT_FORBIDDEN", "无权访问该项目", project_id, "", 403)

    service = ModelEvaluationService(ModelEvaluationDependencies(
        data_dir=lambda: tmp_path,
        project_dir=lambda pid: tmp_path / "projects" / pid,
        read_algorithm=lambda _pid, _aid: {"id": "a", "name": "A", "versions": []},
        task_repository=lambda: tasks,
        task_artifacts=lambda: artifacts,
        store=lambda: store,
        material_repository=lambda _pid: _Materials(),
        annotation_repository=lambda _pid: _Annotations(),
        usage_index=lambda: _Usage(),
        authorize_project=authorize,
        now=utc_now,
        inspect_labels=lambda _path: {"labels": [{"class_id": 0, "code": "smoke"}]},
        resolve_ancestry=lambda _pid, _aid, _ids: {"ancestry": [],
                                                   "unknown_parent_version_ids": [],
                                                   "cycle_evidence": [], "complete": True},
    ))
    return _client(create_model_evaluation_router(
        lambda: service, operator_from_request=lambda _request: "tester",
        # Isolated verification only: the formal admission gate stays closed by
        # default, so this test configuration opts in explicitly.
        admission_enabled=lambda: True,
    )), store, track


def _closed_evaluation_client(tmp_path):
    service_client, store, track = _evaluation_client(tmp_path)
    return service_client, store, track


def test_evaluation_routes_create_list_and_read_their_own_records(tmp_path):
    client, store, track = _evaluation_client(tmp_path)
    store.create({
        "evaluation_id": "meval_api_1", "batch_id": "b1", "project_id": "p", "algorithm_id": "a",
        "version_id": "v1", "evaluation_key": "k1", "plan_digest": "d" * 64,
        "model_sha256": "a" * 64, "benchmark_scope_id": "s1", "status": "SUCCEEDED",
        "historical_independence": "verified_independent",
        "metrics": {"metrics/mAP50(B)": 0.81}, "created_at": utc_now(),
    })
    listed = client.get("/api/v65/projects/p/algorithms/a/model-evaluations")
    assert listed.status_code == 200
    body = listed.json()
    assert body["total"] == 1 and body["items"][0]["evaluation_id"] == "meval_api_1"
    assert body["items"][0]["metrics"]["metrics/mAP50(B)"] == pytest.approx(0.81)

    read = client.get("/api/v65/projects/p/algorithms/a/model-evaluations/meval_api_1")
    assert read.status_code == 200 and read.json()["version_id"] == "v1"

    missing = client.get("/api/v65/projects/p/algorithms/a/model-evaluations/meval_absent")
    assert missing.status_code == 404 and missing.json()["code"] == "EVALUATION_NOT_FOUND"
    assert track["authorized"] == ["p", "p", "p"]


def test_an_evaluation_is_not_readable_from_another_project(tmp_path):
    client, store, _ = _evaluation_client(tmp_path)
    store.create({
        "evaluation_id": "meval_private", "batch_id": "b1", "project_id": "p", "algorithm_id": "a",
        "version_id": "v1", "evaluation_key": "k1", "plan_digest": "d" * 64,
        "model_sha256": "a" * 64, "benchmark_scope_id": "s1", "status": "SUCCEEDED",
        "created_at": utc_now(),
    })
    response = client.get("/api/v65/projects/q/algorithms/a/model-evaluations/meval_private")
    assert response.status_code == 404
    assert response.json()["code"] == "EVALUATION_NOT_FOUND"


def test_an_unauthorized_project_is_refused_before_any_read(tmp_path):
    client, _store, _ = _evaluation_client(tmp_path)
    response = client.get("/api/v65/projects/forbidden/algorithms/a/model-evaluations")
    assert response.status_code == 403
    assert response.json()["code"] == "PROJECT_FORBIDDEN"


def test_a_create_without_eligible_versions_is_refused_not_accepted(tmp_path):
    client, store, _ = _evaluation_client(tmp_path)
    response = client.post(
        "/api/v65/projects/p/algorithms/a/model-evaluations",
        json={
            "name": "现场复核", "description": "", "version_ids": ["missing-version"],
            "selection_ref": "trainselection_" + "0" * 32, "protocol": "blind_detection_v1",
            "operating_conf": 0.25, "iou_thresholds": [0.5], "request_id": "",
        },
    )
    assert response.status_code == 404
    assert response.json()["code"] == "EVALUATION_VERSION_NOT_FOUND"
    assert store.list("p")["total"] == 0


def test_a_create_requires_a_formal_selection_reference(tmp_path):
    client, store, _ = _evaluation_client(tmp_path)
    response = client.post(
        "/api/v65/projects/p/algorithms/a/model-evaluations",
        json={
            "name": "现场复核", "description": "", "version_ids": ["v1"],
            "selection_ref": "short", "protocol": "blind_detection_v1",
            "operating_conf": 0.25, "iou_thresholds": [0.5], "request_id": "",
        },
    )
    # The body validator rejects a value that cannot be a frozen selection reference.
    assert response.status_code == 422
    assert store.list("p")["total"] == 0


def test_a_frozen_selection_reference_that_does_not_exist_is_refused(tmp_path):
    """A well-formed reference still needs an eligible version before it is read."""
    client, store, _ = _evaluation_client(tmp_path)
    response = client.post(
        "/api/v65/projects/p/algorithms/a/model-evaluations",
        json={
            "name": "现场复核", "description": "", "version_ids": ["v1"],
            "selection_ref": "trainselection_" + "f" * 32, "protocol": "blind_detection_v1",
            "operating_conf": 0.25, "iou_thresholds": [0.5], "request_id": "",
        },
    )
    assert response.status_code == 404
    assert response.json()["code"] == "EVALUATION_VERSION_NOT_FOUND"
    assert store.list("p")["total"] == 0


# The two tests below run against the real assembled platform app (session `client`
# fixture), so they prove the production wiring rather than a test double.
def test_the_real_app_keeps_retirement_admission_closed(client, seeded_project):
    project_id, _ = seeded_project
    response = client.post(
        f"/api/v12/projects/{project_id}/algorithms/any-algorithm/version-retirement/admit",
        json={
            "action": "rollback", "expected_current_version_id": "v5",
            "preflight_revision": 0, "preflight_digest": "0" * 64, "confirmed": True,
        },
    )
    assert response.status_code == 409
    assert response.json()["code"] == "EXTERNAL_VERSION_RETIREMENT_DISABLED"


def test_the_real_app_serves_the_independent_evaluation_history(client, seeded_project):
    from app import _model_evaluation_service

    # The lazy factory must construct for real (this caught a broken import).
    service = _model_evaluation_service()
    assert service.dependencies.now() >= "2026-"
    project_id, _ = seeded_project
    response = client.get(f"/api/v65/projects/{project_id}/algorithms/any-algorithm/model-evaluations")
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True and body["total"] == 0 and body["items"] == []
    missing = client.get(
        f"/api/v65/projects/{project_id}/algorithms/any-algorithm/model-evaluations/meval_absent",
    )
    assert missing.status_code == 404 and missing.json()["code"] == "EVALUATION_NOT_FOUND"
    missing_report = client.get(
        f"/api/v65/projects/{project_id}/algorithms/any-algorithm/model-evaluations/meval_absent/report",
    )
    assert missing_report.status_code == 404
    assert missing_report.json()["code"] == "EVALUATION_NOT_FOUND"


def test_the_report_read_is_addressed_by_evaluation_id(tmp_path):
    client, store, _ = _evaluation_client(tmp_path)
    document = {
        "schema_version": 1, "evaluation_id": "meval_old", "status": "succeeded",
        "version_id": "v1", "metrics": {"metrics/mAP50(B)": 0.86},
        "benchmark_scope": {"scope_id": "s-old", "binding_level": "bundle_verified"},
    }
    store.create({
        "evaluation_id": "meval_old", "batch_id": "b1", "project_id": "p", "algorithm_id": "a",
        "version_id": "v1", "evaluation_key": "k-old", "plan_digest": "d" * 64,
        "model_sha256": "a" * 64, "benchmark_scope_id": "s-old", "status": "SUCCEEDED",
        "historical_independence": "verified_independent", "evaluation": document,
        "created_at": utc_now(),
    })
    store.create({
        "evaluation_id": "meval_new", "batch_id": "b2", "project_id": "p", "algorithm_id": "a",
        "version_id": "v1", "evaluation_key": "k-new", "plan_digest": "e" * 64,
        "model_sha256": "a" * 64, "benchmark_scope_id": "s-new", "status": "SUCCEEDED",
        "evaluation": {**document, "evaluation_id": "meval_new", "metrics": {"metrics/mAP50(B)": 0.81}},
        "created_at": utc_now(),
    })
    read = client.get("/api/v65/projects/p/algorithms/a/model-evaluations/meval_old/report")
    assert read.status_code == 200
    body = read.json()
    # The older run is still readable after a newer run exists on the same version.
    assert body["evaluation"]["metrics"]["metrics/mAP50(B)"] == pytest.approx(0.86)
    assert body["benchmark_scope_id"] == "s-old"

    foreign = client.get("/api/v65/projects/q/algorithms/a/model-evaluations/meval_old/report")
    assert foreign.status_code == 404


def _document(*, benchmark: str, independence: str = "verified_independent") -> dict:
    scope = {
        "schema_version": 1, "scope_id": benchmark, "test_image_count": 2,
        "content_digest": "1" * 64, "ground_truth_digest": "2" * 64,
        "label_schema_digest": "3" * 64, "binding_level": "bundle_verified",
        "evaluation_input_digest": "4" * 64, "training_input_policy": "evaluation_frozen_v1",
    }
    return {
        "schema_version": 1, "status": "succeeded", "image_count": 2,
        "metrics": {"metrics/mAP50(B)": 0.8},
        "per_class": [{"class_id": 0, "label": "smoke", "evaluation_status": "evaluated",
                       "precision": 0.9, "recall": 0.9, "map50": 0.8, "map50_95": 0.7,
                       "ground_truth_count": 2, "prediction_count": 2}],
        "protocol": {"mode": "blind_image_only_inference_then_hidden_ground_truth_scoring",
                     "operating_conf": 0.25, "iou_thresholds": [0.5]},
        "evaluation_protocol_id": "7" * 64,
        "evaluation_protocol_version": 1,
        "benchmark_scope": scope,
        "historical_independence": independence,
        "class_coverage": {"schema_version": 1, "source": "declared_model_names",
                           "total_classes": 1, "scored_class_ids": [0],
                           "class_ids_without_test_ground_truth": [], "macro_average_class_count": 1},
    }


def test_compare_uses_strict_evidence_not_version_names(tmp_path):
    client, store, _ = _evaluation_client(tmp_path)
    for evaluation_id, benchmark in (("meval_a", "5" * 64), ("meval_b", "5" * 64), ("meval_c", "6" * 64)):
        store.create({
            "evaluation_id": evaluation_id, "batch_id": "b-" + evaluation_id, "project_id": "p",
            "algorithm_id": "a", "version_id": "v-" + evaluation_id, "evaluation_key": "k-" + evaluation_id,
            "plan_digest": "d" * 64, "model_sha256": "a" * 64, "benchmark_scope_id": benchmark,
            "status": "SUCCEEDED", "historical_independence": "verified_independent",
            "evaluation": _document(benchmark=benchmark), "created_at": utc_now(),
        })
    same = client.get("/api/v65/projects/p/algorithms/a/model-evaluations-compare",
                      params={"evaluation_ids": "meval_a,meval_b"})
    assert same.status_code == 200
    body = same.json()
    # The pair shares one frozen benchmark, so the comparison is eligible; the
    # per-entry strict flag additionally needs the full evidence set, which this
    # fixture does not claim to provide.
    assert isinstance(body["evaluations"][0]["strict_rank"]["reasons"], list)
    # Two runs on the same frozen benchmark with the same protocol are comparable.
    assert body["comparisons"][0]["comparable"] is True
    assert body["comparisons"][0]["reasons"] == []

    different = client.get("/api/v65/projects/p/algorithms/a/model-evaluations-compare",
                           params={"evaluation_ids": "meval_a,meval_c"})
    assert different.status_code == 200
    other = different.json()
    assert other["comparisons"][0]["comparable"] is False
    assert "benchmark_scope_mismatch" in other["comparisons"][0]["reasons"]
    assert other["strict_rank_eligible"] is False
    assert other["non_comparable_reasons"], "a different frozen benchmark must explain itself"

    missing = client.get("/api/v65/projects/p/algorithms/a/model-evaluations-compare",
                         params={"evaluation_ids": "meval_a,meval_absent"})
    assert missing.status_code == 404


def test_formal_evaluation_admission_is_closed_by_default(tmp_path):
    """The executor is refused server-side until its P0 contracts are closed."""
    from platform_core.errors import PlatformError
    from platform_core.model_evaluation_api import create_model_evaluation_router
    from platform_core.model_evaluation_service import (
        ModelEvaluationDependencies, ModelEvaluationService,
    )
    from platform_core.model_evaluation_store import ModelEvaluationStore
    from platform_core.model_evaluation_tasks import open_store
    from platform_core.task_runtime import ArtifactStore, TaskRepository
    from platform_core.task_runtime.models import utc_now

    tasks = TaskRepository(tmp_path / "tasks.sqlite3")
    artifacts = ArtifactStore(tmp_path / "artifacts")
    store = open_store(tmp_path)
    service = ModelEvaluationService(ModelEvaluationDependencies(
        data_dir=lambda: tmp_path, project_dir=lambda pid: tmp_path / "projects" / pid,
        read_algorithm=lambda _p, _a: {"id": "a", "name": "A", "versions": []},
        task_repository=lambda: tasks, task_artifacts=lambda: artifacts, store=lambda: store,
        material_repository=lambda _p: _Materials(), annotation_repository=lambda _p: _Annotations(),
        usage_index=lambda: _Usage(), authorize_project=lambda _p: None, now=utc_now,
        inspect_labels=lambda _path: {"labels": [{"class_id": 0, "code": "smoke"}]},
        resolve_ancestry=lambda _pid, _aid, _ids: {"ancestry": [],
                                                   "unknown_parent_version_ids": [],
                                                   "cycle_evidence": [], "complete": True},
    ))
    client = _client(create_model_evaluation_router(
        lambda: service, operator_from_request=lambda _request: "tester",
    ))
    response = client.post(
        "/api/v65/projects/p/algorithms/a/model-evaluations",
        json={
            "name": "x", "description": "", "version_ids": ["v1"],
            "selection_ref": "trainselection_" + "0" * 32, "protocol": "blind_detection_v1",
            "operating_conf": 0.25, "iou_thresholds": [0.5], "request_id": "",
        },
    )
    assert response.status_code == 409
    assert response.json()["code"] == "MODEL_EVALUATION_ADMISSION_DISABLED"
    assert store.list("p")["total"] == 0
