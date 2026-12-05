"""Real SEL freeze -> evaluation preview: one model identity, one digest.

This is the cross-contract test the previous rounds lacked: the freeze happens
through the real picker API, the scope is read back from the frozen database, and
the evaluation service then qualifies the same cohort.
"""
from __future__ import annotations

import json
import sqlite3
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from platform_core.annotation_repository import AnnotationRepository
from platform_core.errors import PlatformError
from platform_core.material_repository import MaterialRepository
from platform_core.model_evaluation_service import (
    ModelEvaluationDependencies,
    ModelEvaluationService,
)
from platform_core.model_evaluation_store import ModelEvaluationStore
from platform_core.model_evaluation_tasks import open_store
from platform_core.task_runtime import ArtifactStore, TaskRepository
from platform_core.task_runtime.models import utc_now
from platform_core.training_material_picker_api import training_material_picker_router
from platform_core.training_material_usage import TrainingMaterialUsage
from platform_core.training_selection_reference import (
    read_selection, selection_context, selection_request_scope,
)

ENDPOINT = "/api/v62/projects/p1/training-materials"
KEYS = ("repository_revision", "annotation_revision", "usage_revision",
        "negative_pool_revision", "negative_confirmation_revision")
VERSION = {
    "id": "v1", "version_name": "V1", "framework": "ultralytics",
    "model_sha256": "a" * 64,
    "stored_path": "/models/v1.pt",
    "training_status": "SUCCEEDED", "artifact_verified": True, "trainable": True,
    "label_schema": [{"class_id": 0, "code": "fire"}, {"class_id": 1, "code": "person"}],
}
MATERIALS = [("m0000", "a.jpg"), ("m0001", "b.jpg"), ("m0002", "c.jpg")]


def _fixture(tmp_path):
    data_dir = tmp_path / "data"
    project_path = data_dir / "projects" / "p1"
    repository = MaterialRepository(project_path)
    repository.upsert_many([{
        "id": material_id, "filename": name, "storage_source_id": "default_local",
        "storage_type": "local", "object_key": f"uploads/{name}",
        "content_sha256": f"{index + 41:064x}"[-64:], "size_bytes": 700 + index,
        "processing_status": "processed", "box_count": 1, "annotated": True,
        "labels": ["fire"], "width": 320, "height": 240,
        "created_at": f"2026-09-17T10:{index:02d}:00+00:00",
    } for index, (material_id, name) in enumerate(MATERIALS)])
    (project_path / "meta.json").write_text(json.dumps({
        "labels": ["fire", "person"],
        "label_meta": [{"code": "fire", "status": "active"}, {"code": "person", "status": "active"}],
    }), encoding="utf-8")
    AnnotationRepository(project_path).upsert_many([{
        "image_id": material_id, "annotation_state": "annotated",
        "annotation_scope": ["fire"],
        "boxes": [{"id": f"box-{material_id}", "label": "fire",
                   "x1": 20, "y1": 15, "x2": 160, "y2": 120}],
    } for material_id, _name in MATERIALS])
    model_path = data_dir / "models" / "v1.pt"
    model_path.parent.mkdir(parents=True, exist_ok=True)
    model_path.write_bytes(b"weights-v1")
    version = {**VERSION, "stored_path": str(model_path)}
    task_path = data_dir / "task_runtime" / "tasks.sqlite3"
    task_path.parent.mkdir(parents=True, exist_ok=True)
    sqlite3.connect(task_path).close()
    TrainingMaterialUsage(task_path).mark_coverage("p1", "a1", complete=True)
    app = FastAPI()
    app.include_router(training_material_picker_router(
        lambda project_id: {"id": project_id} if project_id == "p1" else None,
        lambda: data_dir,
        algorithm_provider=lambda _project, algorithm_id: {
            "id": algorithm_id, "name": "A", "versions": [dict(version)],
        },
    ))
    return TestClient(app), data_dir, project_path, task_path, version


def _identity_payload(versions=("v1",), purpose="model_evaluation"):
    payload = {"algorithm_asset_id": "a1", "role": "test",
               "train_labels": [], "history_policy": "include_history"}
    if purpose:
        payload.update(selection_purpose=purpose,
                       evaluation_model_version_ids=list(versions))
    return payload


def _freeze(client, data_dir, *, image_ids=("m0000", "m0001"), versions=("v1",)):
    payload = _identity_payload(versions)
    context = selection_context(data_dir, "p1", payload, "test")
    revisions = dict(zip(KEYS, context["revisions"]))
    response = client.post(ENDPOINT + "/selection-union", json={
        **payload, "source_refs": [{"kind": "ordinary", "image_ids": list(image_ids)}],
        "expected_revisions": revisions, "request_id": str(uuid4()),
    })
    assert response.status_code == 200, response.text
    return response.json()


def _service(tmp_path, data_dir, project_path, task_path, algorithm):
    tasks = TaskRepository(task_path)
    artifacts = ArtifactStore(tmp_path / "artifacts")
    store = open_store(tmp_path / "eval")
    return ModelEvaluationService(ModelEvaluationDependencies(
        data_dir=lambda: data_dir,
        project_dir=lambda _pid: project_path,
        read_algorithm=lambda _pid, _aid: algorithm,
        task_repository=lambda: tasks,
        task_artifacts=lambda: artifacts,
        store=lambda: store,
        material_repository=lambda _pid: MaterialRepository(project_path),
        annotation_repository=lambda _pid: AnnotationRepository(project_path),
        usage_index=lambda: TrainingMaterialUsage(task_path),
        authorize_project=lambda _pid: None,
        now=utc_now,
        inspect_labels=lambda _path: {"labels": list(VERSION["label_schema"])},
    ))


def test_a_frozen_evaluation_cohort_qualifies_with_the_unified_identity(tmp_path):
    client, data_dir, project_path, task_path, version = _fixture(tmp_path)
    receipt = _freeze(client, data_dir)
    reference = receipt["selection_ref"]

    scope = selection_request_scope(data_dir, reference)
    assert scope["selection_purpose"] == "model_evaluation"
    assert scope["evaluation_model_version_ids"] == ["v1"]
    identity = scope["evaluation_model_identities"][0]
    assert identity["model_sha256"] == VERSION["model_sha256"]
    assert len(identity["class_digest"]) == 64

    algorithm = {"id": "a1", "name": "A", "versions": [dict(version)]}
    service = _service(tmp_path, data_dir, project_path, task_path, algorithm)
    preview = service.preview_eligibility("p1", "a1", ["v1"], reference)
    assert preview["final_image_count"] == 2
    assert preview["counts"]["legal_positive"] == 2

    # The same cohort also resolves through the purpose-aware read used by the server.
    context = selection_context(data_dir, "p1", _identity_payload(), "test")
    assert read_selection(data_dir, reference, context, allow_purpose="model_evaluation")


def test_a_changed_weight_identity_is_refused(tmp_path):
    client, data_dir, project_path, task_path, version = _fixture(tmp_path)
    reference = _freeze(client, data_dir)["selection_ref"]
    changed = {**version, "model_sha256": "b" * 64}
    service = _service(tmp_path, data_dir, project_path, task_path,
                       {"id": "a1", "name": "A", "versions": [changed]})
    with pytest.raises(PlatformError) as mismatch:
        service.preview_eligibility("p1", "a1", ["v1"], reference)
    assert mismatch.value.code == "EVALUATION_SELECTION_IDENTITY_MISMATCH"


def test_a_changed_class_mapping_is_refused(tmp_path):
    client, data_dir, project_path, task_path, version = _fixture(tmp_path)
    reference = _freeze(client, data_dir)["selection_ref"]
    reordered = {**version, "label_schema": [
        {"class_id": 0, "code": "person"}, {"class_id": 1, "code": "fire"}]}
    service = _service(tmp_path, data_dir, project_path, task_path,
                       {"id": "a1", "name": "A", "versions": [reordered]})
    with pytest.raises(PlatformError) as mismatch:
        service.preview_eligibility("p1", "a1", ["v1"], reference)
    assert mismatch.value.code == "EVALUATION_SELECTION_IDENTITY_MISMATCH"


def test_ordinary_training_cannot_consume_an_evaluation_cohort(tmp_path):
    client, data_dir, _project_path, _task_path, _version = _fixture(tmp_path)
    reference = _freeze(client, data_dir)["selection_ref"]
    training_payload = {"algorithm_asset_id": "a1", "role": "train",
                        "train_labels": ["fire"], "history_policy": "include_history"}
    context = selection_context(data_dir, "p1", training_payload, "train")
    with pytest.raises(ValueError, match="purpose"):
        read_selection(data_dir, reference, context)


def test_the_evaluation_freeze_is_idempotent_for_the_same_request(tmp_path):
    client, data_dir, _project_path, _task_path, _version = _fixture(tmp_path)
    payload = _identity_payload()
    context = selection_context(data_dir, "p1", payload, "test")
    revisions = dict(zip(KEYS, context["revisions"]))
    request_id = str(uuid4())
    body = {**payload, "source_refs": [{"kind": "ordinary", "image_ids": ["m0000"]}],
            "expected_revisions": revisions, "request_id": request_id}
    first = client.post(ENDPOINT + "/selection-union", json=body)
    second = client.post(ENDPOINT + "/selection-union", json=body)
    assert first.status_code == 200 and second.status_code == 200
    assert first.json()["selection_ref"] == second.json()["selection_ref"]
    assert first.json()["count"] == second.json()["count"] == 1
