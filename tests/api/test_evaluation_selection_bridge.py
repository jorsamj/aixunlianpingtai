"""Real SEL freeze -> evaluation preview: one model identity, one digest.

This is the cross-contract test the previous rounds lacked: the freeze happens
through the real picker API, the scope is read back from the frozen database, and
the evaluation service then qualifies the same cohort.
"""
from __future__ import annotations

import hashlib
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
    freeze_selection, read_selection, selection_context, selection_request_scope,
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
# Same class set as VERSION, different ordered mapping: a legitimately comparable
# pair that must not be described with one model's class order.
VERSION_REORDERED = {
    "id": "v2", "version_name": "V2", "framework": "ultralytics",
    "model_sha256": "b" * 64,
    "training_status": "SUCCEEDED", "artifact_verified": True, "trainable": True,
    "label_schema": [{"class_id": 0, "code": "person"}, {"class_id": 1, "code": "fire"}],
}


def _material_bytes(material_id: str) -> bytes:
    """The real bytes behind a fixture material, so content identity can be proven."""
    return f"image-bytes-{material_id}".encode()


def _fixture(tmp_path, versions=None):
    data_dir = tmp_path / "data"
    project_path = data_dir / "projects" / "p1"
    repository = MaterialRepository(project_path)
    repository.upsert_many([{
        "id": material_id, "filename": name, "storage_source_id": "default_local",
        "storage_type": "local", "object_key": f"uploads/{name}",
        "content_sha256": hashlib.sha256(_material_bytes(material_id)).hexdigest(),
        "size_bytes": 700 + index,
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
    wanted = [dict(row) for row in (versions or [VERSION])]
    for row in wanted:
        model_path = data_dir / "models" / f"{row['id']}.pt"
        model_path.parent.mkdir(parents=True, exist_ok=True)
        model_path.write_bytes(f"weights-{row['id']}".encode())
        row["stored_path"] = str(model_path)
    version = wanted[0]
    task_path = data_dir / "task_runtime" / "tasks.sqlite3"
    task_path.parent.mkdir(parents=True, exist_ok=True)
    sqlite3.connect(task_path).close()
    TrainingMaterialUsage(task_path).mark_coverage("p1", "a1", complete=True)
    app = FastAPI()
    app.include_router(training_material_picker_router(
        lambda project_id: {"id": project_id} if project_id == "p1" else None,
        lambda: data_dir,
        algorithm_provider=lambda _project, algorithm_id: {
            "id": algorithm_id, "name": "A", "versions": [dict(row) for row in wanted],
        },
    ))
    return TestClient(app), data_dir, project_path, task_path, version


def _algorithm(data_dir, *rows):
    return {"id": "a1", "name": "A", "versions": [
        {**row, "stored_path": str(data_dir / "models" / f"{row['id']}.pt")} for row in rows]}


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


def _service(tmp_path, data_dir, project_path, task_path, algorithm, *, inspect_labels=None,
             resolve_ancestry=None):
    tasks = TaskRepository(task_path)
    artifacts = ArtifactStore(tmp_path / "artifacts")
    store = open_store(data_dir)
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
        inspect_labels=inspect_labels
        or (lambda _path: {"labels": list(VERSION["label_schema"])}),
        resolve_ancestry=resolve_ancestry
        or (lambda _pid, _aid, ids: {"ancestry": [], "unknown_parent_version_ids": list(ids),
                                     "cycle_evidence": [], "complete": False}),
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
    preview = _preview(service, reference)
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


def test_two_models_with_reordered_classes_freeze_and_qualify(tmp_path):
    client, data_dir, project_path, task_path, _version = _fixture(
        tmp_path, [VERSION, VERSION_REORDERED])
    versions = ("v1", "v2")
    receipt = _freeze(client, data_dir, versions=versions)
    scope = selection_request_scope(data_dir, receipt["selection_ref"])
    identities = {row["version_id"]: row for row in scope["evaluation_model_identities"]}
    assert sorted(identities) == ["v1", "v2"]
    # Each target model binds its own ordered mapping, so identical class sets do
    # not collapse into one digest describing only the first model.
    assert identities["v1"]["class_digest"] != identities["v2"]["class_digest"]
    assert identities["v1"]["class_codes"] == identities["v2"]["class_codes"] == ["fire", "person"]
    assert sorted(scope["evaluation_model_version_ids"]) == ["v1", "v2"]

    algorithm = _algorithm(data_dir, VERSION, VERSION_REORDERED)
    service = _service(
        tmp_path, data_dir, project_path, task_path, algorithm,
        # Each real artifact reports its own order; the fixture must too.
        inspect_labels=lambda path: {"labels": (VERSION_REORDERED if "v2" in str(path)
                                                else VERSION)["label_schema"]},
    )
    preview = service.preview_eligibility("p1", "a1", list(versions), receipt["selection_ref"])
    assert preview["final_image_count"] == 2
    assert [row["version_id"] for row in preview["versions"]] == ["v1", "v2"]

    # The cohort is bound to the whole target set: scoring just one member against
    # it is a different benchmark and stays refused.
    with pytest.raises(PlatformError) as mismatch:
        service.preview_eligibility("p1", "a1", ["v1"], receipt["selection_ref"])
    assert mismatch.value.code == "EVALUATION_SELECTION_IDENTITY_MISMATCH"


def _freeze_custom_scope(data_dir, scope, image_ids=("m0000",)):
    payload = _identity_payload()
    context = selection_context(data_dir, "p1", payload, "test")
    return freeze_selection(
        data_dir, context, list(image_ids), request_id=str(uuid4()),
        request_scope=json.dumps(scope, sort_keys=True),
    )["selection_ref"]


_IDENTITY_V1 = {"version_id": "v1", "model_sha256": "a" * 64, "class_digest": "c" * 64,
                "class_codes": ["fire", "person"], "class_count": 2}


@pytest.mark.parametrize("identities, versions", [
    (None, ["v1"]),                     # evidence frozen before the identity contract
    ([], ["v1"]),                       # empty identity list
    ([_IDENTITY_V1], []),               # no bound version set
    ([{**_IDENTITY_V1, "model_sha256": "abc"}], ["v1"]),
    ([{**_IDENTITY_V1, "class_digest": "not-a-digest"}], ["v1"]),
    ([{**_IDENTITY_V1, "class_count": 3}], ["v1"]),
    ([{**_IDENTITY_V1, "version_id": ""}], ["v1"]),
    ([_IDENTITY_V1, dict(_IDENTITY_V1)], ["v1"]),   # duplicated version
    ([_IDENTITY_V1], ["v1", "v2"]),                 # identity set != bound set
])
def test_a_cohort_without_a_complete_model_identity_is_refused(tmp_path, identities, versions):
    _client, data_dir, project_path, task_path, version = _fixture(tmp_path)
    scope = {"selection_purpose": "model_evaluation",
             "evaluation_model_version_ids": list(versions)}
    if identities is not None:
        scope["evaluation_model_identities"] = identities
    reference = _freeze_custom_scope(data_dir, scope)
    service = _service(tmp_path, data_dir, project_path, task_path,
                       {"id": "a1", "name": "A", "versions": [dict(version)]})
    with pytest.raises(PlatformError) as incomplete:
        service.preview_eligibility("p1", "a1", ["v1"], reference)
    assert incomplete.value.code == "EVALUATION_SELECTION_IDENTITY_INCOMPLETE"
    # Never auto-upgrade the evidence: the user is told to freeze again.
    assert "重新冻结" in str(incomplete.value.solution)


def test_a_complete_identity_written_by_the_owner_is_accepted(tmp_path):
    from platform_core.model_identity import model_identity

    _client, data_dir, project_path, task_path, version = _fixture(tmp_path)
    scope = {"selection_purpose": "model_evaluation",
             "evaluation_model_version_ids": ["v1"],
             "evaluation_model_identities": [model_identity(version, ["fire", "person"])]}
    reference = _freeze_custom_scope(data_dir, scope)
    service = _service(tmp_path, data_dir, project_path, task_path,
                       {"id": "a1", "name": "A", "versions": [dict(version)]})
    preview = _preview(service, reference)
    assert preview["final_image_count"] == 1


def test_the_role_page_resolves_the_target_models_label_scope(tmp_path):
    """A multi-version evaluation has no base version: the model owner decides."""
    client, _data_dir, _pp, _tp, _v = _fixture(tmp_path, [VERSION, VERSION_REORDERED])
    body = {"algorithm_asset_id": "a1", "role": "test", "train_labels": [],
            "history_policy": "include_history",
            "evaluation_model_version_ids": ["v1", "v2"],
            "page": 1, "page_size": 10}
    response = client.post(ENDPOINT + "/role-page", json=body)
    assert response.status_code == 200, response.text
    # The same class set, bound by the server from the two models' frozen schemas.
    # Only the set is shared: each model keeps its own ordered mapping.
    assert sorted(response.json()["effective_label_codes"]) == ["fire", "person"]

    # A client that declares another scope cannot widen or narrow formal negatives.
    refused = client.post(ENDPOINT + "/role-page", json={**body, "train_labels": ["fire"]})
    assert refused.status_code == 422
    assert "目标模型类别" in refused.json()["detail"]

    # Independent evaluation can no longer browse negative pools as its cohort.
    pool_browse = client.post(ENDPOINT + "/role-page", json={
        **body, "negative_pool_only": True, "negative_pool_scope": "algorithm",
        "sample_role": "confirmed_negative"})
    assert pool_browse.status_code == 422, pool_browse.text
    assert "仅可用于训练" in pool_browse.text


def _create_payload(reference, digest, **overrides):
    from types import SimpleNamespace
    values = dict(name="复核", description="", version_ids=["v1"], selection_ref=reference,
                  protocol="blind_detection_v1", operating_conf=0.25, iou_thresholds=[0.5],
                  request_id=str(uuid4()), preview_digest=digest)
    values.update(overrides)
    return SimpleNamespace(**values)


def _preview(service, reference, version_ids=("v1",), **overrides):
    return service.preview_eligibility(
        "p1", "a1", list(version_ids), reference, protocol="blind_detection_v1",
        operating_conf=0.25, iou_thresholds=[0.5], name="复核", **overrides,
    )


def test_the_confirmed_preview_digest_creates_and_replays_in_isolation(tmp_path):
    client, data_dir, project_path, task_path, _version = _fixture(tmp_path)
    reference = _freeze(client, data_dir)["selection_ref"]
    service = _service(tmp_path, data_dir, project_path, task_path, _algorithm(data_dir, VERSION))
    preview = _preview(service, reference)
    assert len(preview["preview_digest"]) == 64
    assert preview["versions"][0]["model_sha256"] == VERSION["model_sha256"]
    assert preview["versions"][0]["class_codes"] == ["fire", "person"]
    assert preview["ground_truth_codes"] == ["fire"]

    payload = _create_payload(reference, preview["preview_digest"])
    created = service.create("p1", "a1", payload, operator="tester")
    assert created["image_count"] == 2
    assert [row["version_id"] for row in created["evaluations"]] == ["v1"]

    # The accepted request replays its original receipt instead of a second batch.
    replay = service.create("p1", "a1", payload, operator="tester")
    assert replay["idempotent"] is True
    assert [row["evaluation_id"] for row in replay["evaluations"]] == [
        row["evaluation_id"] for row in created["evaluations"]]


@pytest.mark.parametrize("change", ["params", "member", "weight", "class_mapping", "no_digest"])
def test_a_changed_scope_is_refused_against_the_confirmed_digest(tmp_path, change):
    client, data_dir, project_path, task_path, _version = _fixture(tmp_path, [VERSION])
    reference = _freeze(client, data_dir)["selection_ref"]
    algorithm = _algorithm(data_dir, VERSION)
    service = _service(tmp_path, data_dir, project_path, task_path, algorithm)
    preview = _preview(service, reference)
    digest = preview["preview_digest"]

    if change == "member":
        # Same image count, different members: the frozen member identity decides.
        other = _freeze(client, data_dir, image_ids=("m0000", "m0002"))["selection_ref"]
        payload = _create_payload(other, digest)
    elif change == "weight":
        service = _service(tmp_path, data_dir, project_path, task_path,
                           _algorithm(data_dir, {**VERSION, "model_sha256": "b" * 64}))
        payload = _create_payload(reference, digest)
    elif change == "class_mapping":
        reordered = {**VERSION, "label_schema": [
            {"class_id": 0, "code": "person"}, {"class_id": 1, "code": "fire"}]}
        service = _service(tmp_path, data_dir, project_path, task_path,
                           _algorithm(data_dir, reordered),
                           inspect_labels=lambda _path: {"labels": reordered["label_schema"]})
        payload = _create_payload(reference, digest)
    elif change == "params":
        payload = _create_payload(reference, digest, operating_conf=0.5)
    else:
        payload = _create_payload(reference, "")

    expected = {"no_digest": {"EVALUATION_PREVIEW_REQUIRED"},
                # A weight or class-mapping change is caught even earlier by the
                # frozen SEL identity; either refusal means "confirm again".
                "weight": {"EVALUATION_PREVIEW_STALE", "EVALUATION_SELECTION_IDENTITY_MISMATCH"},
                "class_mapping": {"EVALUATION_PREVIEW_STALE",
                                  "EVALUATION_SELECTION_IDENTITY_MISMATCH",
                                  "EVALUATION_CLASS_IDENTITY_CONFLICT"},
                "member": {"EVALUATION_PREVIEW_STALE"},
                "params": {"EVALUATION_PREVIEW_STALE"}}[change]
    with pytest.raises(PlatformError) as refused:
        service.create("p1", "a1", payload, operator="tester")
    assert refused.value.code in expected
    assert refused.value.solution


def test_the_same_request_identity_cannot_carry_different_content(tmp_path):
    client, data_dir, project_path, task_path, _version = _fixture(tmp_path)
    reference = _freeze(client, data_dir)["selection_ref"]
    service = _service(tmp_path, data_dir, project_path, task_path, _algorithm(data_dir, VERSION))
    digest = _preview(service, reference)["preview_digest"]
    request_id = str(uuid4())
    first = service.create("p1", "a1",
                           _create_payload(reference, digest, request_id=request_id),
                           operator="tester")
    assert first["evaluations"]

    # Same UUID4, edited name/parameters: never silently submitted as the old request.
    with pytest.raises(PlatformError) as conflict:
        service.create("p1", "a1",
                       _create_payload(reference, digest, request_id=request_id, name="另一个评测"),
                       operator="tester")
    assert conflict.value.code == "EVALUATION_REQUEST_CONFLICT"


def _set_task_status(task_path, task_id, status, *, attempt=None, result_ref=None):
    """Fixture control of the durable Task row (the read projection is under test)."""
    with sqlite3.connect(task_path) as db:
        if attempt is None:
            db.execute("UPDATE tasks SET status=?, stage=? WHERE task_id=?",
                       (status, status.lower(), task_id))
        else:
            db.execute("UPDATE tasks SET status=?, stage=?, attempt=? WHERE task_id=?",
                       (status, status.lower(), int(attempt), task_id))
        if result_ref is not None:
            db.execute("UPDATE tasks SET result_ref=? WHERE task_id=?", (str(result_ref), task_id))
        db.commit()


def _drop_task(task_path, task_id):
    with sqlite3.connect(task_path) as db:
        db.execute("DELETE FROM tasks WHERE task_id=?", (task_id,))
        db.commit()


def _publish_result(service, evaluation_id, *, task_path, error_sample_count=5,
                    task_status="SUCCEEDED", task_attempt=None):
    """Publish a terminal result through the real store, as the Worker does.

    The Task row is set by the caller's request so the read projection can be proven
    against every terminal/non-terminal authority state; the business row always says
    SUCCEEDED, which is exactly the case that must not lie.
    """
    from platform_core.model_evaluation_service import read_plan
    from platform_core.training_evaluation import build_evaluation_truth

    store = service.dependencies.store()
    run = store.get("p1", evaluation_id)
    plan = read_plan(service.dependencies.data_dir(), run["plan_digest"])
    frozen = plan["images"][0]
    truth = build_evaluation_truth({
        "status": "succeeded",
        "image_count": int(plan["benchmark_scope"]["test_image_count"]),
        "metrics": {"metrics/precision(B)": 0.5, "metrics/recall(B)": 0.5,
                    "metrics/mAP50(B)": 0.6, "metrics/mAP50-95(B)": 0.4},
        "per_class": [{
            "class_id": 0, "label": "fire", "evaluation_status": "evaluated",
            "precision": 0.5, "recall": 0.5, "map50": 0.6, "map50_95": 0.4,
            "true_positive": 1, "false_positive": 1, "false_negative": 1,
            "ground_truth_count": 2, "prediction_count": 2,
        }, {
            "class_id": 1, "label": "person", "evaluation_status": "no_test_ground_truth",
            "precision": None, "recall": None, "map50": None, "map50_95": None,
            "true_positive": 0, "false_positive": 0, "false_negative": 0,
            "ground_truth_count": 0, "prediction_count": 0,
        }],
        "error_samples": [{
            "image": "a.jpg", "image_id": "m0000",
            "image_content_sha256": frozen["content_sha256"],
            "image_width": frozen["width"], "image_height": frozen["height"],
            "fp_count": 1, "fn_count": 1, "fp_labels": ["fire"], "fn_labels": ["fire"],
            "pred_boxes": [{"class_id": 0, "label": "fire", "box": [0.3, 0.3, 0.2, 0.2],
                            "confidence": 0.9, "matched": False}],
            "gt_boxes": [{"class_id": 0, "label": "fire", "box": [0.5, 0.5, 0.2, 0.2],
                          "matched": False}],
        }],
        "error_sample_count": error_sample_count,
        "confidence_curve_protocol": "same_class_confidence_first_iou_0.5_grid_0.05",
        "confidence_curves": [{"class_id": 0, "label": "fire", "points": [
            {"confidence": 0.0, "precision": 0.5, "recall": 1.0, "f1": 0.666667},
            {"confidence": 0.5, "precision": 0.5, "recall": 0.5, "f1": 0.5}]}],
        "protocol": {"mode": "blind_image_only_inference_then_hidden_ground_truth_scoring",
                     "operating_conf": 0.25, "matching_iou": 0.5, "iou_thresholds": [0.5]},
    }, task_id=run["task_id"], model_sha256=run["model_sha256"],
        finished_at="2026-12-05T10:00:00+00:00",
        benchmark_scope=plan["benchmark_scope"],
        historical_independence="assumed_unseen")
    # Mirror exactly what the handler publishes (identity + execution + content digest).
    from platform_core.model_evaluation import report_content_digest
    truth.update({
        "evaluation_id": evaluation_id,
        "version_id": run["version_id"],
        "algorithm_id": run["algorithm_id"],
        "project_id": run["project_id"],
        "evaluation_name": run["evaluation_name"],
        "plan_digest": run["plan_digest"],
        "execution_generation": 1,
        "task_authority": {"task_id": run["task_id"], "attempt": 1, "status": "SUCCEEDED"},
        "source": "independent_model_evaluation",
    })
    truth["report_digest"] = report_content_digest(truth)
    # The authority check requires the Task's published artifact and result_ref, so the
    # fixture publishes exactly what the handler publishes.
    result_ref = "evaluation-attempt-1.json"
    service.dependencies.task_artifacts().atomic_write_json(run["task_id"], result_ref, truth)
    assert store.finish(evaluation_id, task_id=run["task_id"], attempt=1, status="SUCCEEDED",
                        metrics=truth["metrics"], per_class=truth["per_class"],
                        evaluation=truth, result_ref=result_ref,
                        historical_independence="assumed_unseen")
    task_path = str(task_path)
    if task_status is not None:
        # A real worker claims the Task (attempt 1) before it can publish attempt 1.
        _set_task_status(task_path, run["task_id"], task_status, attempt=task_attempt or 1,
                         result_ref=result_ref)
    return truth


def test_the_report_is_bound_to_one_evaluation_and_serves_the_frozen_original(tmp_path):
    client, data_dir, project_path, task_path, _version = _fixture(tmp_path)
    reference = _freeze(client, data_dir)["selection_ref"]
    service = _service(tmp_path, data_dir, project_path, task_path, _algorithm(data_dir, VERSION))
    digest = _preview(service, reference)["preview_digest"]
    created = service.create("p1", "a1", _create_payload(reference, digest), operator="tester")
    evaluation_id = created["evaluations"][0]["evaluation_id"]
    _publish_result(service, evaluation_id, task_path=task_path)

    report = service.report("p1", "a1", evaluation_id)
    assert report["evaluation_name"] == "复核"
    assert report["algorithm_name"] == "A"
    assert report["plan_digest"] and report["effective_status"] == "SUCCEEDED"
    assert report["class_identity"]["used"] == [{"code": "fire", "class_id": 0}]
    document = report["evaluation"]
    assert document["per_class"][0]["label"] == "fire"
    assert document["per_class"][1]["evaluation_status"] == "no_test_ground_truth"
    assert document["error_sample_count"] == 5
    assert document["error_samples"][0]["pred_boxes"][0]["confidence"] == 0.9
    assert document["confidence_curve_protocol"] == \
        "same_class_confidence_first_iou_0.5_grid_0.05"
    assert document["benchmark_scope"]["binding_level"] == "bundle_verified"

    # The frozen original is addressed by Evaluation ID and proved by content sha.
    image = service.report_image("p1", "a1", evaluation_id, "m0000")
    assert image["image_content_sha256"] == document["error_samples"][0]["image_content_sha256"]
    # A material rewritten under the same id can never be shown as this evaluation's image.
    MaterialRepository(project_path).upsert_many([{
        "id": "m0000", "filename": "a.jpg", "storage_source_id": "default_local",
        "storage_type": "local", "object_key": "uploads/a.jpg",
        "content_sha256": "f" * 64, "size_bytes": 701,
        "processing_status": "processed", "box_count": 1, "annotated": True,
        "labels": ["fire"], "width": 320, "height": 240,
        "created_at": "2026-09-17T10:00:00+00:00",
    }])
    with pytest.raises(PlatformError) as changed:
        service.report_image("p1", "a1", evaluation_id, "m0000")
    assert changed.value.code == "EVALUATION_IMAGE_CHANGED"
    # A material outside this evaluation's frozen cohort is not addressable at all.
    with pytest.raises(PlatformError) as outside:
        service.report_image("p1", "a1", evaluation_id, "m0002")
    assert outside.value.code == "EVALUATION_IMAGE_NOT_IN_PLAN"


def test_the_history_list_filters_by_name_status_and_version_on_the_server(tmp_path):
    client, data_dir, project_path, task_path, _version = _fixture(tmp_path)
    reference = _freeze(client, data_dir)["selection_ref"]
    service = _service(tmp_path, data_dir, project_path, task_path, _algorithm(data_dir, VERSION))
    digest = _preview(service, reference)["preview_digest"]
    first = service.create("p1", "a1", _create_payload(reference, digest, name="现场复核"),
                           operator="tester")
    service.create("p1", "a1", _create_payload(reference, digest, name="夜间回归"),
                   operator="tester")
    evaluation_id = first["evaluations"][0]["evaluation_id"]
    _publish_result(service, evaluation_id, task_path=task_path)

    all_rows = service.list("p1", "a1")
    assert all_rows["total"] == 2
    by_name = service.list("p1", "a1", query="现场")
    assert [row["evaluation_name"] for row in by_name["items"]] == ["现场复核"]
    by_status = service.list("p1", "a1", status="SUCCEEDED")
    assert [row["evaluation_id"] for row in by_status["items"]] == [evaluation_id]
    assert by_status["items"][0]["effective_status"] == "SUCCEEDED"
    assert service.list("p1", "a1", version_id="other-version")["total"] == 0
    # The wildcard a user could type is a literal, not a match-everything pattern.
    assert service.list("p1", "a1", query="%")["total"] == 0


def test_the_evaluation_task_is_readable_and_cancellable_through_the_unified_routes(tmp_path):
    from fastapi import FastAPI, HTTPException

    from platform_core.task_runtime.management_api import create_task_management_router
    from platform_core.task_runtime.public import task_to_public
    from platform_core.task_runtime.query_api import create_task_query_router

    client, data_dir, project_path, task_path, _version = _fixture(tmp_path)
    reference = _freeze(client, data_dir)["selection_ref"]
    service = _service(tmp_path, data_dir, project_path, task_path, _algorithm(data_dir, VERSION))
    created = service.create("p1", "a1",
                             _create_payload(reference, _preview(service, reference)["preview_digest"]),
                             operator="tester")
    task_id = created["evaluations"][0]["task_id"]
    tasks = TaskRepository(task_path)

    def task_for(project: str, wanted: str):
        task = tasks.get(wanted)
        if task is None or task.project_id != project:
            raise HTTPException(404, detail="任务不存在")
        return task

    def must_not_kill(*_args):
        raise AssertionError("an evaluation task has no training prepare child")

    app = FastAPI()
    app.include_router(create_task_query_router(
        get_project=lambda pid: {"id": pid},
        shared_task_repository=lambda: tasks,
        shared_task_artifacts=lambda: ArtifactStore(tmp_path / "artifacts"),
        algorithms_file=lambda _pid: project_path / "algorithms.json",
        _runtime_task_for_project=task_for,
    ))
    app.include_router(create_task_management_router(
        task_for_project=task_for,
        repository=lambda: tasks,
        cancel_prepare_child=must_not_kill,
        terminate_tree=must_not_kill,
        public_task=task_to_public,
    ))
    task_client = TestClient(app)
    detail = task_client.get(f"/api/v62/projects/p1/tasks/{task_id}")
    assert detail.status_code == 200, detail.text
    assert detail.json()["kind"] == "MODEL_EVALUATION"
    assert detail.json()["task_id"] == task_id
    # A foreign project cannot read it.
    assert task_client.get(f"/api/v62/projects/p2/tasks/{task_id}").status_code == 404

    cancelled = task_client.post(f"/api/v62/projects/p1/tasks/{task_id}/cancel")
    assert cancelled.status_code == 200, cancelled.text
    assert tasks.get(task_id).status.value != "QUEUED"
    assert cancelled.json()["status"] == tasks.get(task_id).status.value


def test_the_reservation_commits_and_rolls_back_with_its_own_task(tmp_path):
    """Two real connections: there is no claimable task without its reservation."""
    from contextlib import closing

    from platform_core.task_runtime import TaskKind, TaskRecord

    task_path = tmp_path / "task_runtime" / "tasks.sqlite3"
    task_path.parent.mkdir(parents=True, exist_ok=True)
    sqlite3.connect(task_path).close()
    tasks = TaskRepository(task_path)
    usage = TrainingMaterialUsage(task_path)
    # The admission hook never creates DDL inside the caller's transaction.
    usage.ensure_schema_ready()
    snapshot = {"snapshot_id": "s", "images": [
        {"image_id": "m0000", "role": "test", "content_sha256": "a" * 64}]}
    observed = {}

    def commit_hook(connection):
        # A separate connection must not see the reservation before COMMIT.
        with closing(sqlite3.connect(task_path)) as other:
            observed["before_commit"] = other.execute(
                "SELECT COUNT(*) FROM training_material_usage WHERE task_id=?",
                ("t-commit",),
            ).fetchone()[0]
        usage.record_selected_in(connection, "p1", "a1", "t-commit", snapshot,
                                 enforce_isolation=True)

    tasks.create(TaskRecord.new(task_id="t-commit", project_id="p1",
                                kind=TaskKind.MODEL_EVALUATION,
                                resource_key="model.evaluation",
                                payload_ref="payload.json"), pre_admit=commit_hook)
    assert observed["before_commit"] == 0
    with closing(sqlite3.connect(task_path)) as db:
        assert db.execute("SELECT COUNT(*) FROM training_material_usage WHERE task_id=?",
                          ("t-commit",)).fetchone()[0] == 1

    def failing_hook(connection):
        usage.record_selected_in(connection, "p1", "a1", "t-rollback", snapshot,
                                 enforce_isolation=True)
        raise RuntimeError("admission failed after the reservation was written")

    with pytest.raises(RuntimeError):
        tasks.create(TaskRecord.new(task_id="t-rollback", project_id="p1",
                                    kind=TaskKind.MODEL_EVALUATION,
                                    resource_key="model.evaluation",
                                    payload_ref="payload.json"), pre_admit=failing_hook)
    # Neither the task nor its reservation survived the failed admission.
    assert tasks.get("t-rollback") is None
    with closing(sqlite3.connect(task_path)) as db:
        assert db.execute("SELECT COUNT(*) FROM training_material_usage WHERE task_id=?",
                          ("t-rollback",)).fetchone()[0] == 0


@pytest.mark.parametrize("task_status, expected, state", [
    (None, "SUCCEEDED", "authoritative_success"),          # None = leave the created Task
    ("RUNNING", "RUNNING", "staged_result"),
    ("FAILED", "FAILED", "task_failed"),
    ("CANCELLED", "CANCELLED", "task_cancelled"),
])
def test_formal_success_requires_the_task_authority(tmp_path, task_status, expected, state):
    """A business SUCCEEDED row is not a formal success by itself."""
    client, data_dir, project_path, task_path, _version = _fixture(tmp_path)
    reference = _freeze(client, data_dir)["selection_ref"]
    service = _service(tmp_path, data_dir, project_path, task_path, _algorithm(data_dir, VERSION))
    digest = _preview(service, reference)["preview_digest"]
    created = service.create("p1", "a1", _create_payload(reference, digest), operator="tester")
    evaluation_id = created["evaluations"][0]["evaluation_id"]
    task_id = created["evaluations"][0]["task_id"]
    if task_status is None:
        _set_task_status(task_path, task_id, "SUCCEEDED", attempt=1, result_ref="evaluation-attempt-1.json")
        _publish_result(service, evaluation_id, task_path=task_path, task_status=None)
    else:
        _publish_result(service, evaluation_id, task_path=task_path, task_status=task_status)

    projected = service.get("p1", "a1", evaluation_id)
    assert projected["status"] == "SUCCEEDED"           # the business row always claims it
    assert projected["effective_status"] == expected, projected["task_authority"]
    assert projected["task_authority"]["state"] == state
    assert projected["formal_success"] is (state == "authoritative_success")

    report = service.report("p1", "a1", evaluation_id)
    assert report["report_authority"]["authoritative_success"] is (state == "authoritative_success")
    assert report["report_authority"]["state"] == state
    # Historical content is preserved even when it is not a formal success.
    assert report["evaluation"]["metrics"]["metrics/mAP50(B)"] == 0.6


def test_a_missing_task_cannot_be_a_formal_success(tmp_path):
    client, data_dir, project_path, task_path, _version = _fixture(tmp_path)
    reference = _freeze(client, data_dir)["selection_ref"]
    service = _service(tmp_path, data_dir, project_path, task_path, _algorithm(data_dir, VERSION))
    digest = _preview(service, reference)["preview_digest"]
    created = service.create("p1", "a1", _create_payload(reference, digest), operator="tester")
    evaluation_id = created["evaluations"][0]["evaluation_id"]
    task_id = created["evaluations"][0]["task_id"]
    _publish_result(service, evaluation_id, task_path=task_path, task_status=None)
    _drop_task(task_path, task_id)

    projected = service.get("p1", "a1", evaluation_id)
    assert projected["effective_status"] == "UNVERIFIED"
    assert projected["task_authority"]["state"] == "task_missing"
    assert projected["formal_success"] is False
    report = service.report("p1", "a1", evaluation_id)
    assert report["report_authority"]["authoritative_success"] is False
    assert report["evaluation"]["metrics"]["metrics/mAP50(B)"] == 0.6


def test_a_generation_mismatch_cannot_be_a_formal_success(tmp_path):
    client, data_dir, project_path, task_path, _version = _fixture(tmp_path)
    reference = _freeze(client, data_dir)["selection_ref"]
    service = _service(tmp_path, data_dir, project_path, task_path, _algorithm(data_dir, VERSION))
    digest = _preview(service, reference)["preview_digest"]
    created = service.create("p1", "a1", _create_payload(reference, digest), operator="tester")
    evaluation_id = created["evaluations"][0]["evaluation_id"]
    task_id = created["evaluations"][0]["task_id"]
    # The record published attempt 1; a newer attempt that points at *other* evidence
    # cannot adopt it, so the run must stay unverified.
    _publish_result(service, evaluation_id, task_path=task_path,
                    task_status="SUCCEEDED", task_attempt=2)
    with sqlite3.connect(task_path) as db:
        db.execute("UPDATE tasks SET result_ref='evaluation-attempt-2.json' WHERE task_id=?",
                   (task_id,))
        db.commit()
    projected = service.get("p1", "a1", evaluation_id)
    assert projected["effective_status"] == "UNVERIFIED"
    assert projected["task_authority"]["state"] == "generation_mismatch"
    assert "recovery_evidence_missing" in projected["task_authority"]["reasons"]
    assert projected["formal_success"] is False


def test_replay_verifies_the_bound_task_payload_identity(tmp_path):
    """A bound Task is not trusted just because its id matches the run."""
    from platform_core.task_runtime import TaskKind
    from platform_core.task_runtime.payload_publications import PayloadPublicationIdentity

    client, data_dir, project_path, task_path, _version = _fixture(tmp_path)
    reference = _freeze(client, data_dir)["selection_ref"]
    service = _service(tmp_path, data_dir, project_path, task_path, _algorithm(data_dir, VERSION))
    digest = _preview(service, reference)["preview_digest"]
    payload = _create_payload(reference, digest, request_id=str(uuid4()))
    created = service.create("p1", "a1", payload, operator="tester")
    task_id = created["evaluations"][0]["task_id"]
    artifacts = service.dependencies.task_artifacts()
    intent = {"evaluation_id": "another_evaluation", "plan_digest": "f" * 64,
              "version_id": created["evaluations"][0]["version_id"], "algorithm_id": "a1"}
    identity = PayloadPublicationIdentity(
        task_id=task_id, project_id="p1", kind=TaskKind.MODEL_EVALUATION.value, phase="create",
        expected_ref="", expected_parent_attempt=0, intent=intent)
    foreign = artifacts.prepare_payload_publication(identity, dict(intent))
    with sqlite3.connect(task_path) as db:
        db.execute("UPDATE tasks SET payload_ref=? WHERE task_id=?",
                   (foreign.version.payload_ref, task_id))
        db.commit()

    with pytest.raises(PlatformError) as refused:
        service.create("p1", "a1", payload, operator="tester")
    assert refused.value.code in {"EVALUATION_TASK_IDENTITY_MISMATCH", "EVALUATION_TASK_UNVERIFIED"}
    # The receipt row is still returned by id lookup; only the replay is refused.
    assert service.dependencies.store().get("p1", created["evaluations"][0]["evaluation_id"])


def test_a_lost_run_row_is_repaired_from_the_surviving_task(tmp_path):
    """Even if a compensation lost the row, the surviving Task repairs the receipt."""
    client, data_dir, project_path, task_path, _version = _fixture(tmp_path)
    reference = _freeze(client, data_dir)["selection_ref"]
    service = _service(tmp_path, data_dir, project_path, task_path, _algorithm(data_dir, VERSION))
    digest = _preview(service, reference)["preview_digest"]
    payload = _create_payload(reference, digest, request_id=str(uuid4()))
    created = service.create("p1", "a1", payload, operator="tester")
    evaluation_id = created["evaluations"][0]["evaluation_id"]
    task_id = created["evaluations"][0]["task_id"]
    store = service.dependencies.store()
    # Simulate the only loss window of a concurrent compensation: the Task committed
    # but the run row is gone. The same UUID4 must rebuild the receipt, not the work.
    with sqlite3.connect(store.path) as db:
        db.execute("DELETE FROM model_evaluation_runs WHERE evaluation_id=?", (evaluation_id,))
        db.commit()

    replay = service.create("p1", "a1", payload, operator="tester")
    assert evaluation_id in replay["repaired_evaluation_ids"]
    row = store.get("p1", evaluation_id)
    assert row is not None and row["task_id"] == task_id
    assert TaskRepository(task_path).get(task_id) is not None
    with sqlite3.connect(task_path) as db:
        assert db.execute("SELECT COUNT(*) FROM tasks WHERE kind='MODEL_EVALUATION'").fetchone()[0] == 1


def test_compensation_never_removes_a_row_another_request_already_bound(tmp_path):
    """An identical concurrent request may own the same run identity."""
    client, data_dir, project_path, task_path, _version = _fixture(tmp_path)
    reference = _freeze(client, data_dir)["selection_ref"]
    service = _service(tmp_path, data_dir, project_path, task_path, _algorithm(data_dir, VERSION))
    digest = _preview(service, reference)["preview_digest"]
    payload = _create_payload(reference, digest, request_id=str(uuid4()))
    created = service.create("p1", "a1", payload, operator="tester")
    evaluation_id = created["evaluations"][0]["evaluation_id"]
    store = service.dependencies.store()
    # Force the fresh path again while keeping the already bound run and its Task.
    with sqlite3.connect(store.path) as db:
        db.execute("DELETE FROM model_evaluation_batches WHERE batch_id=?",
                   (created["batch_id"],))
        db.commit()

    def boom(*_args, **_kwargs):
        raise RuntimeError("admission failed after the business row existed")

    service._ensure_task = boom  # type: ignore[method-assign]
    with pytest.raises(RuntimeError):
        service.create("p1", "a1", payload, operator="tester")
    # The pre-existing row and its Task survive the failed compensation.
    assert store.get("p1", evaluation_id) is not None
    assert TaskRepository(task_path).get(created["evaluations"][0]["task_id"]) is not None


def test_formal_success_requires_the_published_artifact(tmp_path):
    """A self-consistent database digest is not enough without the real artifact."""
    client, data_dir, project_path, task_path, _version = _fixture(tmp_path)
    reference = _freeze(client, data_dir)["selection_ref"]
    service = _service(tmp_path, data_dir, project_path, task_path, _algorithm(data_dir, VERSION))
    digest = _preview(service, reference)["preview_digest"]
    created = service.create("p1", "a1",
                             _create_payload(reference, digest), operator="tester")
    evaluation_id = created["evaluations"][0]["evaluation_id"]
    task_id = created["evaluations"][0]["task_id"]
    truth = _publish_result(service, evaluation_id, task_path=task_path, task_status="SUCCEEDED")
    report = service.report("p1", "a1", evaluation_id)
    assert report["report_authority"]["authoritative_success"] is True

    artifacts = service.dependencies.task_artifacts()
    artifacts.artifact_path(task_id, "evaluation-attempt-1.json").unlink()
    missing_artifact = service.report("p1", "a1", evaluation_id)
    assert missing_artifact["report_authority"]["authoritative_success"] is False
    assert "report_artifact" in ",".join(missing_artifact["report_authority"]["reasons"])
    assert missing_artifact["effective_status"] == "UNVERIFIED"

    # Restoring the artifact but dropping the Task's result reference is still not
    # authoritative: the Task must point at the published evidence itself.
    artifacts.atomic_write_json(task_id, "evaluation-attempt-1.json", truth)
    with sqlite3.connect(task_path) as db:
        db.execute("UPDATE tasks SET result_ref='' WHERE task_id=?", (task_id,))
        db.commit()
    no_ref = service.report("p1", "a1", evaluation_id)
    assert no_ref["report_authority"]["authoritative_success"] is False
    assert "task_result_ref" in ",".join(no_ref["report_authority"]["reasons"])


def test_a_committed_task_keeps_its_record_under_concurrent_compensation(tmp_path):
    """Boundary A: the real interleaving that used to delete a live admission."""
    from platform_core.task_runtime import TaskKind
    client, data_dir, project_path, task_path, _version = _fixture(tmp_path)
    reference = _freeze(client, data_dir)["selection_ref"]
    service = _service(tmp_path, data_dir, project_path, task_path, _algorithm(data_dir, VERSION))
    digest = _preview(service, reference)["preview_digest"]
    payload = _create_payload(reference, digest, request_id=str(uuid4()))
    original = service._ensure_task
    calls = {"count": 0}

    def interleaved(*args, **kwargs):
        # A records its row, then the identical request B is admitted and commits its
        # Task, then A's admission fails. A's failure path must not delete the record.
        if calls["count"] == 0:
            calls["count"] = 1
            service.create("p1", "a1", payload, operator="tester")
            raise RuntimeError("A admission failed after B committed its Task")
        return original(*args, **kwargs)

    service._ensure_task = interleaved  # type: ignore[method-assign]
    with pytest.raises(RuntimeError):
        service.create("p1", "a1", payload, operator="tester")
    service._ensure_task = original  # type: ignore[method-assign]

    listed = service.list("p1", "a1")
    assert listed["total"] == 1
    row = listed["items"][0]
    assert row["task_id"]
    tasks = TaskRepository(task_path)
    assert tasks.get(row["task_id"]) is not None
    # The surviving business record still satisfies the worker's real claim.
    lease = tasks.claim_next("evaluation-worker", (TaskKind.MODEL_EVALUATION,),
                             ("evaluation.runtime",))
    assert lease is not None and lease.task.task_id == row["task_id"]


def test_a_failed_admission_is_recovered_by_replaying_the_same_request(tmp_path):
    """Boundary A keeps legitimate recovery instead of only deleting rows."""
    client, data_dir, project_path, task_path, _version = _fixture(tmp_path)
    reference = _freeze(client, data_dir)["selection_ref"]
    service = _service(tmp_path, data_dir, project_path, task_path, _algorithm(data_dir, VERSION))
    digest = _preview(service, reference)["preview_digest"]
    payload = _create_payload(reference, digest, request_id=str(uuid4()))
    original = service._ensure_task
    calls = {"count": 0}

    def interrupted(*args, **kwargs):
        if calls["count"] == 0:
            calls["count"] = 1
            raise RuntimeError("admission interrupted before the Task committed")
        return original(*args, **kwargs)

    service._ensure_task = interrupted  # type: ignore[method-assign]
    with pytest.raises(RuntimeError):
        service.create("p1", "a1", payload, operator="tester")
    service._ensure_task = original  # type: ignore[method-assign]

    listed = service.list("p1", "a1")
    assert listed["total"] == 1
    row = listed["items"][0]
    tasks = TaskRepository(task_path)
    assert tasks.get(row["task_id"]) is None  # the Task really never committed

    replay = service.create("p1", "a1", payload, operator="tester")
    assert row["evaluation_id"] in replay["repaired_evaluation_ids"]
    assert tasks.get(row["task_id"]) is not None
    bound = service.dependencies.store().get("p1", row["evaluation_id"])
    assert bound is not None and bound["task_id"] == row["task_id"]


def test_a_legal_reclaim_recovers_the_published_generation(tmp_path):
    """Boundary B: attempt 2 adopting attempt 1's result stays authoritative."""
    from types import SimpleNamespace

    from platform_core.model_evaluation_tasks import ModelEvaluationHandler
    from platform_core.task_runtime import TaskKind, TaskStatus
    from platform_core.task_runtime.worker import WorkerContext

    client, data_dir, project_path, task_path, version, files, digests = _real_chain_fixture(tmp_path)
    reference = _freeze(client, data_dir, image_ids=("rc-0", "rc-1"))["selection_ref"]
    service = _service(
        tmp_path, data_dir, project_path, task_path, _algorithm(data_dir, version),
        resolve_ancestry=lambda _pid, _aid, _ids: {
            "ancestry": [], "unknown_parent_version_ids": [], "cycle_evidence": [],
            "complete": True, "verified_parent_task_ids": []},
    )
    preview = _preview(service, reference)
    created = service.create("p1", "a1", _create_payload(reference, preview["preview_digest"]),
                             operator="tester")
    evaluation_id = created["evaluations"][0]["evaluation_id"]
    task_id = created["evaluations"][0]["task_id"]

    tasks = TaskRepository(task_path)
    artifacts = ArtifactStore(tmp_path / "artifacts")
    lease = tasks.claim_next("evaluation-worker", (TaskKind.MODEL_EVALUATION,),
                             ("evaluation.runtime",))
    assert lease is not None and lease.task.task_id == task_id

    def materialize(row):
        material_id = str(row.get("image_id") or row.get("id") or "")
        return SimpleNamespace(path=files[material_id], content_sha256=digests[material_id])

    def predictor(_model_path):
        return lambda _image_path: [{"class_id": 0, "confidence": 0.9, "box": [40, 30, 200, 150]}]

    handler = ModelEvaluationHandler(data_dir, materialize=materialize, predictor=predictor,
                                     repository=lambda _project: tasks)
    context = WorkerContext(task=lease.task, lease=lease, repository=tasks, artifacts=artifacts)
    assert handler.run(context)[0] is TaskStatus.SUCCEEDED
    result_ref = "evaluation-attempt-1.json"
    tasks.finish(task_id, lease.lease_token, TaskStatus.SUCCEEDED, result_ref=result_ref)
    first = service.get("p1", "a1", evaluation_id)
    assert first["formal_success"] is True
    assert first["task_authority"]["production_generation"] == 1
    assert first["task_authority"]["task_generation"] == 1
    assert first["task_authority"]["recovered"] is False

    # A legal re-claim of the same Task: queued again, claimed as attempt 2.
    with sqlite3.connect(task_path) as db:
        db.execute("UPDATE tasks SET status='QUEUED', stage='queued', lease_token='',"
                   " lease_expires_at='', worker_id='' WHERE task_id=?", (task_id,))
        db.commit()
    lease2 = tasks.claim_next("evaluation-worker", (TaskKind.MODEL_EVALUATION,),
                              ("evaluation.runtime",))
    assert lease2 is not None and lease2.task.attempt == 2
    context2 = WorkerContext(task=lease2.task, lease=lease2, repository=tasks, artifacts=artifacts)
    status, recovered_ref = handler.recover(context2)
    assert status is TaskStatus.SUCCEEDED and recovered_ref == result_ref
    tasks.finish(task_id, lease2.lease_token, TaskStatus.SUCCEEDED, result_ref=recovered_ref)

    recovered = service.get("p1", "a1", evaluation_id)
    authority = recovered["task_authority"]
    assert recovered["formal_success"] is True
    assert authority["production_generation"] == 1 and authority["task_generation"] == 2
    assert authority["recovered"] is True
    assert service.report("p1", "a1", evaluation_id)["report_authority"]["authoritative_success"] is True
    # The published artifact was adopted, never rewritten to the new generation.
    assert artifacts.read_json(task_id, result_ref)["execution_generation"] == 1


def test_the_status_filter_matches_what_the_user_sees(tmp_path):
    """Business-status filtering must agree with the Task-authoritative projection."""
    client, data_dir, project_path, task_path, _version = _fixture(tmp_path)
    reference = _freeze(client, data_dir)["selection_ref"]
    service = _service(tmp_path, data_dir, project_path, task_path, _algorithm(data_dir, VERSION))
    digest = _preview(service, reference)["preview_digest"]
    formal = service.create("p1", "a1", _create_payload(reference, digest, name="正式成功"),
                            operator="tester")
    staged = service.create("p1", "a1", _create_payload(reference, digest, name="暂存未核验"),
                            operator="tester")
    formal_id = formal["evaluations"][0]["evaluation_id"]
    staged_id = staged["evaluations"][0]["evaluation_id"]
    _publish_result(service, formal_id, task_path=task_path, task_status="SUCCEEDED")
    _publish_result(service, staged_id, task_path=task_path, task_status="FAILED")

    succeeded = service.list("p1", "a1", status="SUCCEEDED")
    assert [row["evaluation_id"] for row in succeeded["items"]] == [formal_id]
    assert succeeded["authority_filter"] is True

    failed = service.list("p1", "a1", status="FAILED")
    assert [row["evaluation_id"] for row in failed["items"]] == [staged_id]
    # Both rows still exist as business SUCCEEDED: the filter is about authority.
    assert service.list("p1", "a1")["total"] == 2


def _selection_artifact(data_dir, reference):
    return data_dir / "task_runtime" / "artifacts" / reference / "selection.sqlite3"


def test_an_accepted_receipt_replays_after_the_frozen_range_expires(tmp_path):
    """The accepted receipt is read-only: no selection read, no new Task."""
    client, data_dir, project_path, task_path, _version = _fixture(tmp_path)
    reference = _freeze(client, data_dir)["selection_ref"]
    service = _service(tmp_path, data_dir, project_path, task_path, _algorithm(data_dir, VERSION))
    digest = _preview(service, reference)["preview_digest"]
    payload = _create_payload(reference, digest, request_id=str(uuid4()))
    created = service.create("p1", "a1", payload, operator="tester")
    task_ids = {row["task_id"] for row in created["evaluations"]}
    tasks = TaskRepository(task_path)
    assert len(task_ids) == 1 and tasks.get(next(iter(task_ids))) is not None

    # The frozen range expires (or its artifact is reclaimed): the original accepted
    # request must still be able to read its own receipt.
    _selection_artifact(data_dir, reference).unlink()
    replay = service.create("p1", "a1", payload, operator="tester")
    assert replay["idempotent"] is True
    assert {row["task_id"] for row in replay["evaluations"]} == task_ids
    assert replay["repaired_evaluation_ids"] == []
    assert replay["missing_evaluations"] == []
    assert tasks.get(next(iter(task_ids))) is not None
    # A changed intent under the same UUID4 is still refused.
    with pytest.raises(PlatformError) as conflict:
        service.create("p1", "a1", _create_payload(reference, digest, request_id=payload.request_id,
                                                  name="改过的评测名称"), operator="tester")
    assert conflict.value.code == "EVALUATION_REQUEST_CONFLICT"


def test_a_deleted_task_is_reported_and_never_revived_by_replay(tmp_path):
    client, data_dir, project_path, task_path, _version = _fixture(tmp_path)
    reference = _freeze(client, data_dir)["selection_ref"]
    service = _service(tmp_path, data_dir, project_path, task_path, _algorithm(data_dir, VERSION))
    digest = _preview(service, reference)["preview_digest"]
    payload = _create_payload(reference, digest, request_id=str(uuid4()))
    created = service.create("p1", "a1", payload, operator="tester")
    task_id = created["evaluations"][0]["task_id"]
    tasks = TaskRepository(task_path)
    # A finished task removed from the task center leaves a tombstone, not a hole.
    _set_task_status(task_path, task_id, "SUCCEEDED", attempt=1, result_ref="evaluation-attempt-1.json")
    assert tasks.delete_terminal(task_id, project_id="p1") is True
    assert tasks.get(task_id) is None

    replay = service.create("p1", "a1", payload, operator="tester")
    assert replay["idempotent"] is True
    assert replay["missing_evaluations"] == [{
        "evaluation_id": created["evaluations"][0]["evaluation_id"],
        "version_id": created["evaluations"][0]["version_id"], "reason": "task_deleted"}]
    # The removed Task is not recreated, and no new Task appeared for the batch.
    assert tasks.get(task_id) is None
    with sqlite3.connect(task_path) as db:
        assert db.execute("SELECT COUNT(*) FROM tasks WHERE kind='MODEL_EVALUATION'").fetchone()[0] == 0


def test_an_existing_task_with_another_intent_is_refused_not_reused(tmp_path):
    """A Task that happens to share the id but not the intent is not "the same work"."""
    from platform_core.task_runtime import TaskKind
    from platform_core.task_runtime.payload_publications import PayloadPublicationIdentity

    client, data_dir, project_path, task_path, _version = _fixture(tmp_path)
    reference = _freeze(client, data_dir)["selection_ref"]
    service = _service(tmp_path, data_dir, project_path, task_path, _algorithm(data_dir, VERSION))
    digest = _preview(service, reference)["preview_digest"]
    payload = _create_payload(reference, digest, request_id=str(uuid4()))
    created = service.create("p1", "a1", payload, operator="tester")
    task_id = created["evaluations"][0]["task_id"]
    evaluation_id = created["evaluations"][0]["evaluation_id"]
    version_id = created["evaluations"][0]["version_id"]

    # Simulate a Task whose persisted payload describes another evaluation (for
    # example after a bad manual repair), with its run binding lost.
    artifacts = ArtifactStore(tmp_path / "artifacts")
    foreign_intent = {"evaluation_id": "another_evaluation", "plan_digest": "f" * 64,
                      "version_id": version_id, "algorithm_id": "a1"}
    identity = PayloadPublicationIdentity(
        task_id=task_id, project_id="p1", kind=TaskKind.MODEL_EVALUATION.value, phase="create",
        expected_ref="", expected_parent_attempt=0, intent=foreign_intent,
    )
    publication = artifacts.prepare_payload_publication(identity, dict(foreign_intent))
    store = service.dependencies.store()
    with sqlite3.connect(store.path) as db:
        db.execute("DELETE FROM model_evaluation_runs WHERE evaluation_id=?", (evaluation_id,))
        db.commit()
    with sqlite3.connect(task_path) as db:
        db.execute("UPDATE tasks SET payload_ref=? WHERE task_id=?",
                   (publication.version.payload_ref, task_id))
        db.commit()

    with pytest.raises(PlatformError) as refused:
        service.create("p1", "a1", payload, operator="tester")
    assert refused.value.code in {"EVALUATION_TASK_IDENTITY_MISMATCH", "EVALUATION_TASK_UNVERIFIED"}
    # The refused replay did not create a second run for the batch.
    assert store.get("p1", evaluation_id) is None


def test_compensation_only_removes_its_own_unbound_admission(tmp_path):
    """One request's compensation must not delete another legal admission."""
    _client, data_dir, _project_path, task_path, _version = _fixture(tmp_path)
    from platform_core.model_evaluation_store import ModelEvaluationStore
    store = ModelEvaluationStore(tmp_path / "eval" / "runs.sqlite3") if False else open_store(tmp_path)
    legal = {
        "evaluation_id": "meval_legal", "batch_id": "batch_a", "project_id": "p1",
        "algorithm_id": "a1", "version_id": "v1", "evaluation_key": "k1",
        "plan_digest": "a" * 64, "model_sha256": "b" * 64, "benchmark_scope_id": "s1",
        "status": "QUEUED", "created_at": "2026-12-05T10:00:00+00:00",
    }
    store.create(legal)
    # Wrong evidence (another batch/plan) can never delete the legal row.
    assert store.discard_unbound("meval_legal", batch_id="batch_b", plan_digest="c" * 64) is False
    assert store.get("p1", "meval_legal") is not None
    # The exact evidence removes only its own row.
    assert store.discard_unbound("meval_legal", batch_id="batch_a", plan_digest="a" * 64) is True
    assert store.get("p1", "meval_legal") is None


def test_ancestor_training_exposure_is_excluded_at_preview_not_only_in_the_worker(tmp_path):
    """The preview and the execution gate use one ancestor-history semantics."""
    client, data_dir, project_path, task_path, _version = _fixture(tmp_path)
    reference = _freeze(client, data_dir,
                        image_ids=("m0000", "m0001", "m0002"))["selection_ref"]
    usage = TrainingMaterialUsage(task_path)
    usage.ensure_schema_ready()
    exposed = MaterialRepository(project_path).get("m0001")
    usage.record_selected("p1", "a0", "train-ancestor", {"snapshot_id": "s-anc", "images": [{
        "image_id": "m0001", "role": "train",
        "content_sha256": exposed["content_sha256"]}]})
    usage.record_execution("train-ancestor", first_batch=True)
    usage.mark_coverage("p1", "a0", complete=True)

    ancestry = {"ancestry": [{
        "algorithm_id": "a0", "version_id": "v0", "task_id": "train-ancestor",
        "snapshot_id": "s-anc", "evidence": "recorded_lineage", "content_proven": False,
        "ancestry_proven": True}],
        "unknown_parent_version_ids": [], "cycle_evidence": [], "complete": True,
        "verified_parent_task_ids": ["train-ancestor"]}
    service = _service(tmp_path, data_dir, project_path, task_path, _algorithm(data_dir, VERSION),
                       resolve_ancestry=lambda _pid, _aid, _ids: ancestry)
    preview = _preview(service, reference)
    assert preview["counts"]["excluded_historical_exposure"] == 1
    assert preview["final_image_count"] == 2
    assert preview["counts"]["legal_positive"] == 2
    assert preview["ancestry_complete"] is True
    assert preview["historical_independence"] == "verified_independent"

    from platform_core.model_evaluation_service import read_plan
    created = service.create("p1", "a1", _create_payload(reference, preview["preview_digest"]),
                             operator="tester")
    plan = read_plan(data_dir, created["plan_digest"])
    assert [row["image_id"] for row in plan["images"]] == ["m0000", "m0002"]
    assert plan["model_ancestry"]["complete"] is True
    assert plan["model_ancestry"]["verified_parent_task_ids"] == ["train-ancestor"]
    assert plan["qualification"]["ancestry_complete"] is True


def test_unknown_ancestor_evidence_never_claims_verified_independence(tmp_path):
    client, data_dir, project_path, task_path, _version = _fixture(tmp_path)
    reference = _freeze(client, data_dir)["selection_ref"]
    unknown = {"ancestry": [], "unknown_parent_version_ids": ["a0:v0"],
               "cycle_evidence": [], "complete": False, "verified_parent_task_ids": []}
    service = _service(tmp_path, data_dir, project_path, task_path, _algorithm(data_dir, VERSION),
                       resolve_ancestry=lambda _pid, _aid, _ids: unknown)
    preview = _preview(service, reference)
    assert preview["ancestry_complete"] is False
    assert preview["unknown_ancestor_count"] == 1
    assert preview["historical_independence"] == "assumed_unseen"
    from platform_core.model_evaluation_service import read_plan
    created = service.create("p1", "a1", _create_payload(reference, preview["preview_digest"]),
                             operator="tester")
    plan = read_plan(data_dir, created["plan_digest"])
    assert plan["historical_independence"] == "assumed_unseen"
    assert plan["qualification"]["ancestry_complete"] is False


def _image_client(service, reader):
    from fastapi.responses import FileResponse

    from platform_core.errors import PlatformError, error_body
    from platform_core.model_evaluation_api import create_model_evaluation_router

    app = FastAPI()

    @app.exception_handler(PlatformError)
    async def _platform_error(_request, error: PlatformError):
        from fastapi.responses import JSONResponse

        # The production app maps PlatformError to its contract status; the isolated
        # test app must use the same mapping instead of leaking a server exception.
        return JSONResponse(status_code=error.status_code, content=error_body(error))

    app.include_router(create_model_evaluation_router(
        lambda: service, operator_from_request=lambda _request: "tester",
        material_content_reader=reader,
    ))
    return TestClient(app), FileResponse


def test_the_frozen_image_bytes_are_verified_before_serving(tmp_path):
    """A registered digest that stayed the same cannot vouch for changed bytes."""
    client, data_dir, project_path, task_path, _version = _fixture(tmp_path)
    reference = _freeze(client, data_dir)["selection_ref"]
    service = _service(tmp_path, data_dir, project_path, task_path, _algorithm(data_dir, VERSION))
    digest = _preview(service, reference)["preview_digest"]
    created = service.create("p1", "a1", _create_payload(reference, digest), operator="tester")
    evaluation_id = created["evaluations"][0]["evaluation_id"]

    good = tmp_path / "good-m0000.jpg"
    good.write_bytes(_material_bytes("m0000"))
    bad = tmp_path / "bad-m0000.jpg"
    bad.write_bytes(b"different pixels with the same registered digest")

    good_client, FileResponse = _image_client(service, lambda _pid, _iid, _sha: FileResponse(good))
    url = f"/api/v65/projects/p1/algorithms/a1/model-evaluations/{evaluation_id}/images/m0000"
    response = good_client.get(url)
    assert response.status_code == 200, response.text
    assert response.headers["X-Content-SHA256"] == hashlib.sha256(_material_bytes("m0000")).hexdigest()

    tampered_client, FileResponse = _image_client(service, lambda _pid, _iid, _sha: FileResponse(bad))
    refused = tampered_client.get(url)
    assert refused.status_code == 409
    assert refused.json()["code"] == "EVALUATION_IMAGE_BYTES_CHANGED"
    # An image outside this evaluation's frozen cohort is still not addressable.
    outside_client, FileResponse = _image_client(service, lambda _pid, _iid, _sha: FileResponse(good))
    outside = outside_client.get(
        f"/api/v65/projects/p1/algorithms/a1/model-evaluations/{evaluation_id}/images/m0002")
    assert outside.status_code == 404


def test_the_report_digest_binds_the_extended_formal_evidence(tmp_path):
    from platform_core.model_evaluation import REPORT_CONTRACT, report_content_digest

    client, data_dir, project_path, task_path, _version = _fixture(tmp_path)
    reference = _freeze(client, data_dir)["selection_ref"]
    service = _service(tmp_path, data_dir, project_path, task_path, _algorithm(data_dir, VERSION))
    digest = _preview(service, reference)["preview_digest"]
    created = service.create("p1", "a1", _create_payload(reference, digest), operator="tester")
    evaluation_id = created["evaluations"][0]["evaluation_id"]
    truth = _publish_result(service, evaluation_id, task_path=task_path, task_status="SUCCEEDED")
    assert truth["report_digest"] == report_content_digest(truth)
    # Every newly bound field changes the identity of the report.
    for key, value in (("protocol", {"protocol": "blind_detection_v1", "operating_conf": 0.5}),
                       ("version_id", "v2"), ("class_coverage", {"total_classes": 99}),
                       ("execution_generation", 2)):
        changed = {**truth, key: value}
        assert report_content_digest(changed) != truth["report_digest"], key
    # The contract version is part of the digest: evidence under another formula is
    # never silently promoted to a formal comparable report.
    assert REPORT_CONTRACT in {"model-evaluation-report-v2"}

    report = service.report("p1", "a1", evaluation_id)
    assert report["report_authority"]["report_digest_verified"] is True
    assert report["report_authority"]["authoritative_success"] is True
    # A stored document whose protocol changed no longer verifies.
    store = service.dependencies.store()
    with sqlite3.connect(store.path) as db:
        row = db.execute("SELECT evaluation_json FROM model_evaluation_runs WHERE evaluation_id=?",
                         (evaluation_id,)).fetchone()
        document = json.loads(row[0])
        document["protocol"] = {**document["protocol"], "operating_conf": 0.9}
        db.execute("UPDATE model_evaluation_runs SET evaluation_json=? WHERE evaluation_id=?",
                   (json.dumps(document), evaluation_id))
        db.commit()
    tampered = service.report("p1", "a1", evaluation_id)
    assert tampered["report_authority"]["report_digest_verified"] is False
    assert tampered["report_authority"]["authoritative_success"] is False
    assert tampered["effective_status"] == "UNVERIFIED"


def _png_bytes(width=320, height=240, color=(200, 120, 40)) -> bytes:
    from io import BytesIO

    from PIL import Image

    buffer = BytesIO()
    Image.new("RGB", (width, height), color).save(buffer, format="PNG")
    return buffer.getvalue()


def _real_chain_fixture(tmp_path, *, negatives: int = 0):
    """Real bytes, real GT, real weights and a real Task queue for the RC-5 chain.

    ``negatives=2`` adds two confirmed-empty materials (no target boxes) that the
    three-source union can take from the project and algorithm negative pools.
    """
    data_dir = tmp_path / "data"
    project_path = data_dir / "projects" / "p1"
    material_ids = ["rc-0", "rc-1"] + [f"rc-{index}" for index in range(2, 2 + negatives)]
    negative_ids = set(material_ids[1:]) if negatives else set()
    files: dict[str, Path] = {}
    for index, material_id in enumerate(material_ids):
        # Distinct content per material: identical bytes would be a duplicate identity,
        # not two independent benchmark images.
        path = tmp_path / f"{material_id}.png"
        path.write_bytes(_png_bytes(color=(40 + index * 40, 120, 180 - index * 30)))
        files[material_id] = path
    digests = {material_id: hashlib.sha256(path.read_bytes()).hexdigest()
               for material_id, path in files.items()}
    repository = MaterialRepository(project_path)
    repository.upsert_many([{
        "id": material_id, "filename": files[material_id].name,
        "storage_source_id": "default_local", "storage_type": "local",
        "object_key": f"uploads/{material_id}.png",
        "content_sha256": digests[material_id],
        "size_bytes": files[material_id].stat().st_size,
        "processing_status": "processed",
        "box_count": 0 if material_id in negative_ids else 1,
        "annotated": True,
        "labels": [] if material_id in negative_ids else ["fire"],
        "width": 320, "height": 240,
        "created_at": "2026-09-17T10:00:00+00:00",
    } for material_id in material_ids])
    (project_path / "meta.json").write_text(json.dumps({
        "labels": ["fire", "person"],
        "label_meta": [{"code": "fire", "status": "active"},
                       {"code": "person", "status": "active"}],
    }), encoding="utf-8")
    AnnotationRepository(project_path).upsert_many([
        {
            "image_id": material_id,
            "annotation_state": "confirmed_empty" if material_id in negative_ids else "annotated",
            "annotation_scope": (["fire", "person"] if material_id in negative_ids else ["fire"]),
            "boxes": [] if material_id in negative_ids else [
                {"id": f"box-{material_id}", "label": "fire",
                 "x1": 40, "y1": 30, "x2": 200, "y2": 150}],
        } for material_id in material_ids])
    weights = data_dir / "models" / "v1.pt"
    weights.parent.mkdir(parents=True, exist_ok=True)
    weights.write_bytes(b"deterministic evaluation weights")
    version = {
        "id": "v1", "version_name": "V1", "framework": "ultralytics",
        "model_sha256": hashlib.sha256(weights.read_bytes()).hexdigest(),
        "stored_path": str(weights), "training_status": "SUCCEEDED",
        "artifact_verified": True, "trainable": True,
        "label_schema": [{"class_id": 0, "code": "fire"}, {"class_id": 1, "code": "person"}],
    }
    task_path = data_dir / "task_runtime" / "tasks.sqlite3"
    task_path.parent.mkdir(parents=True, exist_ok=True)
    sqlite3.connect(task_path).close()
    TrainingMaterialUsage(task_path).mark_coverage("p1", "a1", complete=True)
    # The worker reads the algorithm from the real catalog store, so the same version
    # must be registered there (not only in the injected read provider).
    from platform_core.algorithm_sql_store import AlgorithmSqlStore
    catalog = AlgorithmSqlStore(project_path / "algorithms.json")
    catalog.ensure_ready()
    catalog.replace_all([{
        "id": "a1", "name": "A", "source_type": "LOCAL", "current_version_id": "v1",
        "versions": [dict(version)],
    }])
    app = FastAPI()
    app.include_router(training_material_picker_router(
        lambda project_id: {"id": project_id} if project_id == "p1" else None,
        lambda: data_dir,
        algorithm_provider=lambda _project, algorithm_id: {
            "id": algorithm_id, "name": "A", "versions": [dict(version)]},
    ))
    return TestClient(app), data_dir, project_path, task_path, version, files, digests


def test_three_source_evaluation_union_refuses_negative_pools(tmp_path):
    """Evaluation cohorts are ordinary formal-GT materials only, never pools."""
    from platform_core.negative_pool import open_negative_pool

    client, data_dir, project_path, task_path, version, files, digests = _real_chain_fixture(
        tmp_path, negatives=2)
    pool = open_negative_pool(MaterialRepository(project_path))
    pool.members(["rc-1"])
    pool.members(["rc-2"], algorithm_id="a1")

    payload = {**_identity_payload(("v1",)), "source_refs": [
        {"kind": "ordinary", "image_ids": ["rc-0"]},
        {"kind": "project", "image_ids": ["rc-1"]},
        {"kind": "algorithm", "image_ids": ["rc-2"]},
    ]}
    context = selection_context(data_dir, "p1", payload, "test")
    refused = client.post(ENDPOINT + "/selection-union", json={
        **payload, "expected_revisions": dict(zip(KEYS, context["revisions"])),
        "request_id": str(uuid4()),
    })
    assert refused.status_code == 422, refused.text
    assert "仅可用于训练" in refused.text

    reference = _freeze(client, data_dir, image_ids=("rc-0",))["selection_ref"]
    service = _service(
        tmp_path, data_dir, project_path, task_path, _algorithm(data_dir, version),
        resolve_ancestry=lambda _pid, _aid, _ids: {
            "ancestry": [], "unknown_parent_version_ids": [], "cycle_evidence": [],
            "complete": True, "verified_parent_task_ids": []},
    )
    preview = _preview(service, reference)
    assert preview["counts"]["legal_positive"] == 1
    assert preview["counts"]["legal_negative"] == 0
    assert preview["final_image_count"] == 1
    assert preview["historical_independence"] == "verified_independent"
    assert preview["preview_digest"]


def test_the_real_isolated_chain_from_freeze_to_compare(tmp_path):
    """SEL -> preview digest -> create -> claim -> worker -> exposure -> report -> compare.

    A deterministic predictor and deterministic PNG bytes are used: this proves the
    business contract end to end against the real owners, and is explicitly **not** a
    real PT/GPU inference acceptance.
    """
    from types import SimpleNamespace

    from platform_core.model_evaluation_tasks import ModelEvaluationHandler
    from platform_core.task_runtime import TaskKind, TaskStatus
    from platform_core.task_runtime.worker import WorkerContext

    client, data_dir, project_path, task_path, version, files, digests = _real_chain_fixture(tmp_path)
    reference = _freeze(client, data_dir, image_ids=("rc-0", "rc-1"))["selection_ref"]
    service = _service(
        tmp_path, data_dir, project_path, task_path, _algorithm(data_dir, version),
        # A from-scratch model has no ancestors; that is complete evidence, not unknown.
        resolve_ancestry=lambda _pid, _aid, _ids: {
            "ancestry": [], "unknown_parent_version_ids": [], "cycle_evidence": [],
            "complete": True, "verified_parent_task_ids": []},
    )
    preview = _preview(service, reference)
    assert preview["final_image_count"] == 2
    payload = _create_payload(reference, preview["preview_digest"])
    created = service.create("p1", "a1", payload, operator="tester")
    task_id = created["evaluations"][0]["task_id"]

    tasks = TaskRepository(task_path)
    lease = tasks.claim_next("evaluation-worker", (TaskKind.MODEL_EVALUATION,),
                             ("evaluation.runtime",))
    assert lease is not None and lease.task.task_id == task_id
    artifacts = ArtifactStore(tmp_path / "artifacts")
    context = WorkerContext(task=lease.task, lease=lease, repository=tasks, artifacts=artifacts)

    def materialize(row):
        # The real per-material bytes, resolved by the material identity the plan froze.
        material_id = str(row.get("image_id") or row.get("id") or "")
        return SimpleNamespace(path=files[material_id], content_sha256=digests[material_id])

    # The GT box in pixel corners for a 320x240 image; the detector returns it exactly.
    def predictor(_model_path):
        def predict(_image_path):
            return [{"class_id": 0, "confidence": 0.9, "box": [40, 30, 200, 150]}]
        return predict

    handler = ModelEvaluationHandler(data_dir, materialize=materialize, predictor=predictor,
                                     repository=lambda _project: tasks)
    status, result_ref = handler.run(context)
    assert status is TaskStatus.SUCCEEDED and result_ref
    # The scheduler's role: the Task reaches its authoritative terminal success.
    tasks.finish(task_id, lease.lease_token, TaskStatus.SUCCEEDED, result_ref=result_ref)

    projected = service.get("p1", "a1", created["evaluations"][0]["evaluation_id"])
    assert projected["effective_status"] == "SUCCEEDED"
    assert projected["task_authority"]["formal_success"] is True
    report = service.report("p1", "a1", created["evaluations"][0]["evaluation_id"])
    assert report["report_authority"]["authoritative_success"] is True
    assert report["evaluation"]["metrics"]["metrics/mAP50(B)"] == 1.0
    # The Test exposure written by the worker survives the terminal Task.
    usage = TrainingMaterialUsage(task_path)
    facts = usage.query_filter("p1", "a1", [{"id": "rc-0", "content_sha256": digests["rc-0"]}],
                               role="train")
    assert facts["by_image_id"]["rc-0"]["excluded"] is True

    # A second accepted request on the same frozen benchmark compares strictly.
    second = service.create("p1", "a1", _create_payload(reference, preview["preview_digest"]),
                            operator="tester")
    second_task = second["evaluations"][0]["task_id"]
    lease2 = tasks.claim_next("evaluation-worker", (TaskKind.MODEL_EVALUATION,),
                              ("evaluation.runtime",))
    assert lease2 is not None and lease2.task.task_id == second_task
    context2 = WorkerContext(task=lease2.task, lease=lease2,
                             repository=tasks, artifacts=artifacts)
    status2, ref2 = handler.run(context2)
    assert status2 is TaskStatus.SUCCEEDED
    tasks.finish(second_task, lease2.lease_token, TaskStatus.SUCCEEDED, result_ref=ref2)
    comparison = service.compare("p1", "a1", [created["evaluations"][0]["evaluation_id"],
                                              second["evaluations"][0]["evaluation_id"]])
    assert comparison["strict_rank_eligible"] is True, (
        comparison["non_comparable_reasons"], comparison["comparisons"])

    # The original UUID4 still returns the original receipt after the run finished.
    replay = service.create("p1", "a1", payload, operator="tester")
    assert replay["idempotent"] is True
    assert [row["evaluation_id"] for row in replay["evaluations"]] == [
        created["evaluations"][0]["evaluation_id"]]


def test_the_vue_request_contract_is_accepted_by_the_real_router(tmp_path):
    """The exact request body the Vue client builds is accepted by the real endpoint."""
    from platform_core.errors import PlatformError, error_body
    from platform_core.model_evaluation_api import create_model_evaluation_router

    client, data_dir, project_path, task_path, version, _files, _digests = _real_chain_fixture(tmp_path)
    reference = _freeze(client, data_dir, image_ids=("rc-0", "rc-1"))["selection_ref"]
    service = _service(tmp_path, data_dir, project_path, task_path,
                       _algorithm(data_dir, version))
    app = FastAPI()

    @app.exception_handler(PlatformError)
    async def _platform_error(_request, error: PlatformError):
        from fastapi.responses import JSONResponse
        return JSONResponse(status_code=error.status_code, content=error_body(error))

    app.include_router(create_model_evaluation_router(
        lambda: service, operator_from_request=lambda _request: "tester",
        admission_enabled=lambda: True))
    api = TestClient(app)
    url = "/api/v65/projects/p1/algorithms/a1/model-evaluations"
    # Both bodies mirror frontend/src/api/model-evaluation.ts exactly, including the
    # parameters the browser sends to the preview and then to create.
    preview_body = {
        "version_ids": ["v1"], "selection_ref": reference,
        "protocol": "blind_detection_v1", "operating_conf": 0.25,
        "iou_thresholds": [0.5, 0.75], "name": "现场复核", "description": "隔离验收",
    }
    previewed = api.post(url + "/eligibility-preview", json=preview_body)
    assert previewed.status_code == 200, previewed.text
    preview = previewed.json()
    assert preview["final_image_count"] == 2 and preview["preview_digest"]
    body = {**preview_body, "request_id": str(uuid4()),
            "preview_digest": preview["preview_digest"]}
    accepted = api.post(url, json=body)
    assert accepted.status_code == 202, accepted.text
    replay = api.post(url, json=body)
    assert replay.status_code == 202
    assert replay.json()["batch_id"] == accepted.json()["batch_id"]
    assert [row["evaluation_id"] for row in replay.json()["evaluations"]] == [
        row["evaluation_id"] for row in accepted.json()["evaluations"]]
    # The formal gate remains closed for the same request when admission is off.
    closed_app = FastAPI()

    @closed_app.exception_handler(PlatformError)
    async def _closed_platform_error(_request, error: PlatformError):
        from fastapi.responses import JSONResponse
        return JSONResponse(status_code=error.status_code, content=error_body(error))

    closed_app.include_router(create_model_evaluation_router(
        lambda: service, operator_from_request=lambda _request: "tester",
        admission_enabled=lambda: False))
    closed = TestClient(closed_app).post(url, json=body)
    assert closed.status_code == 409
    assert closed.json()["code"] == "MODEL_EVALUATION_ADMISSION_DISABLED"


def test_a_source_freeze_and_the_union_share_the_model_owned_label_scope(tmp_path):
    """The negative-pool/ordinary source is frozen under the same label scope the
    combined evaluation cohort later reads it back with; otherwise the real 10-image
    confirmation could never be consumed."""
    client, data_dir, _pp, _tp, _v = _fixture(tmp_path, [VERSION, VERSION_REORDERED])
    versions = ["v1", "v2"]
    source_payload = {"algorithm_asset_id": "a1", "role": "test", "train_labels": [],
                      "history_policy": "include_history",
                      # A source freeze declares the model set, never the purpose.
                      "evaluation_model_version_ids": versions}
    frozen = client.post(ENDPOINT + "/selection-reference", json={
        **source_payload, "request_id": str(uuid4())})
    assert frozen.status_code == 200, frozen.text
    reference = frozen.json()["selection_ref"]
    assert frozen.json()["count"] == 3
    assert selection_request_scope(data_dir, reference)["train_labels"] == ["fire", "person"]

    union_payload = _identity_payload(tuple(versions))
    context = selection_context(data_dir, "p1", union_payload, "test")
    union = client.post(ENDPOINT + "/selection-union", json={
        **union_payload, "evaluation_model_version_ids": versions,
        "source_refs": [{"kind": "ordinary", "selection_ref": reference}],
        "expected_revisions": dict(zip(KEYS, context["revisions"])),
        "request_id": str(uuid4()),
    })
    assert union.status_code == 200, union.text
    assert union.json()["count"] == 3
    assert union.json()["deduplicated_count"] == 0

