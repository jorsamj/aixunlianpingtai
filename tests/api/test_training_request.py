from platform_core.conversion_management_service import ConversionManagementService
import platform_core.conversion_management_service as conversion_management_owner
import hashlib
import io
import json
import os
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image


@pytest.fixture(scope="module", autouse=True)
def _preinstalled_mother_model_for_existing_training_contracts():
    """The training API suite uses a formally registered public mother model.

    A bare file in ``models/`` is no longer a cross-algorithm licence, so the
    fixture registers the same bytes with the real asset owner and marks the
    verification/public provenance the production upload flow would record.
    """
    import app as platform
    from platform_core import mother_model_assets

    target = platform.DATA_DIR / "models" / "yolo11n.pt"
    target.parent.mkdir(parents=True, exist_ok=True)
    previous = target.read_bytes() if target.is_file() else None
    payload = b"preinstalled-test-mother" * 128
    target.write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()
    asset = mother_model_assets.initial_asset(
        platform.DATA_DIR, target, digest, source="upload")
    mother_model_assets.put_asset(platform.DATA_DIR, {
        "asset_id": asset["asset_id"], "validation_status": "VERIFIED", "trainable": True,
        "public_mother_eligible": True, "public_mother_code": "",
        "public_mother_detail": "", "size_bytes": len(payload), "sha256": digest,
    })
    try:
        # This suite verifies HTTP admission, selection freezing and prepare
        # payloads without running YOLO. The local installation is deliberately
        # absent on CI, so the pre-create import probe is mocked here; the real
        # environment UAT keeps executing the real probe.
        from unittest.mock import patch

        with patch.object(platform, "check_ultralytics_train_runtime", lambda *a, **k: None):
            yield
    finally:
        if previous is None:
            target.unlink(missing_ok=True)
        else:
            target.write_bytes(previous)
        try:
            registry = mother_model_assets.registry_path(platform.DATA_DIR)
            body = json.loads(registry.read_text(encoding="utf-8"))
            body["items"] = [row for row in body.get("items", [])
                             if row.get("asset_id") != asset["asset_id"]]
            registry.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
        except (OSError, ValueError):
            pass


def test_server_generated_training_task_id_uses_canonical_contract():
    import app as app_module

    generated = {app_module._new_training_task_id() for _ in range(8)}

    assert len(generated) == 8
    assert all(re.fullmatch(r"train_[0-9a-f]{16,32}", value) for value in generated)


def _scale_image_bytes(index: int) -> bytes:
    """Encode the index in 16 large black/white blocks so JPEG stays distinct."""
    if not 0 <= int(index) < 65536:
        raise ValueError("scale image index out of range")
    image = Image.new("RGB", (128, 128), (255, 255, 255))
    pixels = image.load()
    value = int(index)
    for bit in range(16):
        if (value >> bit) & 1:
            for y in range(16):
                for x in range(bit * 8, bit * 8 + 8):
                    pixels[x, y] = (0, 0, 0)
    stream = io.BytesIO()
    image.save(stream, format="JPEG", quality=95)
    return stream.getvalue()


def _image_bytes(color: str | tuple[int, int, int]) -> bytes:
    stream = io.BytesIO()
    Image.new("RGB", (128, 128), color).save(stream, format="JPEG")
    return stream.getvalue()


def _mark_training_ready(client, project_id: str, image: dict, *, label: str = "fire", class_id: int = 0) -> dict:
    import app as app_module

    current = client.get(
        f"/api/projects/{project_id}/annotations/{image['id']}"
    ).json()
    response = client.post(
        f"/api/projects/{project_id}/annotations/{image['id']}",
        json={
            "boxes": [{
                "class_id": class_id, "label": label,
                "x1": 10, "y1": 10, "x2": 80, "y2": 80,
            }],
            "expected_version": current["annotation"]["version"],
            "source_content_sha256": current["image"]["content_sha256"],
            "reviewed_label_codes": [label],
        },
    )
    assert response.status_code == 200, response.text
    app_module.material_store(project_id).patch({
        image["id"]: {"processing_status": "processed"},
    })
    return image


def _upload_training_ready(client, project_id: str, name: str, color: tuple[int, int, int]) -> dict:
    image = client.post(
        f"/api/projects/{project_id}/images",
        files=[("files", (name, _image_bytes(color), "image/jpeg"))],
        data={"dataset_id": "default"},
    ).json()["uploaded"][0]
    return _mark_training_ready(client, project_id, image)


def _frozen_input_ref(platform, task_id):
    record=platform.shared_task_repository().get(task_id)
    payload=platform.shared_task_artifacts().read_json(task_id,record.payload_ref if record else 'payload.json',default={})
    return payload.get('input_freeze_ref') or 'input-freeze.json'


def _freeze_admitted_training(app_module, task_id: str):
    """Run only the TRAINING_PREPARE contract phase, without trainer startup."""
    from platform_core.remote_training_tasks import TrainingPrepareHandler

    target = app_module.shared_task_repository().get(task_id)
    assert target is not None
    payload = app_module.shared_task_artifacts().read_json(task_id, target.payload_ref)
    handler = TrainingPrepareHandler(app_module.DATA_DIR)
    from platform_core.task_runtime import TaskKind, WorkerContext
    from platform_core.task_runtime.preparation_publication import publish_training
    repository=app_module.shared_task_repository()
    lease=None
    for _ in range(100):
        lease=repository.claim_next('contract-freezer',[TaskKind.TRAINING_PREPARE],{'training.prepare'},
            admission=lambda database,candidate,*args:(candidate['task_id']==f'trainprep_{task_id}','test target'))
        if lease is not None:
            break
    assert lease is not None and lease.task.task_id==f'trainprep_{task_id}'
    context=WorkerContext(lease.task,lease,repository,app_module.shared_task_artifacts())
    try:
        frozen_payload=handler._freeze_request_contract(context,target,payload)
        published=publish_training(context,target,'training.freeze',frozen_payload)
        handler._publish_prepared_job(published.task,frozen_payload)
    finally:
        # Isolated contract fixture yields its lease on success and rejection.
        # No trainer/OS process was started; later API tests see a queued child.
        with repository._connect() as database:
            database.execute("UPDATE tasks SET status='QUEUED',stage='queued',worker_id=NULL,lease_token=NULL,lease_expires_at=NULL WHERE task_id=? AND lease_token=?",
                             (lease.task.task_id,lease.lease_token))
    return frozen_payload


def _seed_verified_parent_training_evidence(client, app_module, project_id, algorithm_id,
                                           version_id, snapshot_id):
    """Create a real parent Task/Snapshot so a continuation has provable lineage.

    An invented version with no Task-origin evidence must not be allowed to
    certify new random Test images under the permanent isolation policy.
    """
    from dataclasses import replace
    from platform_core.task_runtime import TaskKind, TaskRecord, TaskStatus
    from platform_core.training_material_usage import TrainingMaterialUsage

    parent_image = _upload_training_ready(
        client, project_id, f'parent-{version_id}.jpg', (13, 89, 173),
    )
    parent_id = f'verified-parent-{version_id}'
    parent = replace(TaskRecord.new(parent_id, project_id, TaskKind.TRAINING,
                                    'payload.json', 'cpu'), status=TaskStatus.SUCCEEDED)
    app_module.shared_task_repository().create(parent, artifacts=app_module.shared_task_artifacts())
    original = app_module.material_store(project_id).get(parent_image['id'])
    app_module.shared_task_artifacts().atomic_write_json(parent_id, 'snapshot.json', {
        'snapshot_id': snapshot_id, 'images': [{
            'image_id': parent_image['id'], 'role': 'train',
            'content_sha256': original['content_sha256'],
        }],
    })
    # This isolated test database has exactly the seeded lineage, so the
    # maintenance coverage certificate can be complete without guessing.
    TrainingMaterialUsage(app_module.shared_task_repository()).mark_coverage(
        project_id, algorithm_id, complete=True,
    )
    return parent_id


def test_training_target_contract_rejects_invalid_metric_threshold_and_interval():
    import app as app_module
    from fastapi import HTTPException

    with pytest.raises(HTTPException, match="目标指标只支持"):
        app_module.validate_train_request(app_module.TrainReq(eval_metric="accuracy"))

    with pytest.raises(HTTPException, match="目标正确率必须在 0~1"):
        app_module.validate_train_request(app_module.TrainReq(stop_threshold=90, eval_interval=10))

    with pytest.raises(HTTPException, match="eval_interval 必须大于 0"):
        app_module.validate_train_request(app_module.TrainReq(stop_threshold=0.9, eval_interval=0))

    valid = app_module.TrainReq(stop_threshold=0.9, eval_interval=10, eval_metric="map50")
    app_module.validate_train_request(valid)
    assert valid.stop_threshold == 0.9
    assert valid.eval_interval == 10


def test_training_precision_rejects_bf16_until_runtime_support_is_real():
    import app as app_module
    from fastapi import HTTPException

    with pytest.raises(HTTPException, match="暂不支持 BF16"):
        app_module.validate_train_request(app_module.TrainReq(precision="bf16"))

    for precision in ("auto", "fp16", "fp32"):
        app_module.validate_train_request(app_module.TrainReq(precision=precision))


def test_training_request_normalizes_legacy_boolean_cache_before_string_validation():
    import app as app_module

    assert app_module.TrainReq(cache=False).cache == "False"
    assert app_module.TrainReq(cache=True).cache == "True"
    assert app_module.TrainReq(cache="ram").cache == "ram"
    assert app_module.TrainReq(cache="disk").cache == "disk"


def test_training_start_rejects_partial_review_scope_before_task_creation(
    client, seeded_project, monkeypatch,
):
    import app as app_module
    from platform_core.annotation_repository import AnnotationRepository
    from platform_core.task_runtime import TaskKind

    project_id, first = seeded_project
    monkeypatch.setattr(app_module, "_v48_dispatch_training_queues", lambda _project_id: None)
    second = client.post(
        f"/api/projects/{project_id}/images",
        files=[("files", ("scope-smoke.jpg", _image_bytes("gray"), "image/jpeg"))],
        data={"dataset_id": "default"},
    ).json()["uploaded"][0]
    third = client.post(
        f"/api/projects/{project_id}/images",
        files=[("files", ("scope-fire.jpg", _image_bytes("black"), "image/jpeg"))],
        data={"dataset_id": "default"},
    ).json()["uploaded"][0]
    annotations = AnnotationRepository(app_module.project_dir(project_id))
    annotations.upsert(
        first["id"],
        [{"class_id": 0, "label": "fire", "x1": 10, "y1": 10, "x2": 80, "y2": 80}],
        annotation_state="annotated",
        annotation_scope=["fire"],
    )
    annotations.upsert(
        second["id"],
        [{"class_id": 1, "label": "smoke", "x1": 10, "y1": 10, "x2": 80, "y2": 80}],
        annotation_state="annotated",
        annotation_scope=["fire", "smoke"],
    )
    annotations.upsert(
        third["id"],
        [{"class_id": 0, "label": "fire", "x1": 10, "y1": 10, "x2": 80, "y2": 80}],
        annotation_state="annotated",
        annotation_scope=["fire", "smoke"],
    )
    app_module.material_store(project_id).patch({
        image["id"]: {"processing_status": "processed"}
        for image in (first, second, third)
    })
    algorithm = client.post(
        f"/api/v12/projects/{project_id}/algorithms",
        json={"name": "审核范围准入", "algorithm_type": "yolo_ultralytics"},
    ).json()["algorithm"]
    repository = app_module.shared_task_repository()
    before = len(repository.list(project_id=project_id, kinds=(TaskKind.TRAINING,), limit=100).items)

    response = client.post(
        f"/api/v12/projects/{project_id}/train/start",
        json={
            "framework": "ultralytics",
            "algorithm_asset_id": algorithm["id"],
            "algorithm": "yolo11n_det",
            "model": "yolo11n.pt",
            "split_mode": "random_test_from_training_pool",
            "train_image_ids": [first["id"], second["id"], third["id"]],
            "test_image_ids": [],
            "train_labels": ["fire", "smoke"],
            "experiment_percent": 20,
            "validation_percent": 20,
            "device": "cpu",
        },
    )

    assert response.status_code == 409, response.text
    detail = json.loads(response.json()["detail"])
    assert detail["code"] == "TRAINING_MATERIAL_SCOPE_INCOMPATIBLE"
    assert detail["issue_count"] == 1
    assert detail["items"][0]["image_id"] == first["id"]
    assert detail["items"][0]["missing_label_codes"] == ["smoke"]
    after = len(repository.list(project_id=project_id, kinds=(TaskKind.TRAINING,), limit=100).items)
    assert after == before


def test_background_admission_creates_durable_unclaimable_task_without_synchronous_gt_scan(
    client, seeded_project, monkeypatch,
):
    import app as app_module
    from platform_core.task_runtime import TaskKind, TaskStatus

    project_id, first = seeded_project
    second = _upload_training_ready(client, project_id, "fast-accept.jpg", (30, 45, 62))
    _mark_training_ready(client, project_id, first)
    algorithm = client.post(
        f"/api/v12/projects/{project_id}/algorithms",
        json={"name": "后台准入隔离算法", "algorithm_type": "yolo_ultralytics"},
    ).json()["algorithm"]
    monkeypatch.setattr(app_module, "evaluate_training_compatibility", lambda *_a, **_kw:
        pytest.fail("background admission must not scan GT on the HTTP thread"))
    task_id = "train_" + "f" * 24
    response = client.post(f"/api/v12/projects/{project_id}/train/start", json={
        "task_id": task_id, "admission_mode": "background",
        "algorithm_asset_id": algorithm["id"], "model": "yolo11n.pt",
        "split_mode": "random_test_from_training_pool",
        "train_image_ids": [first["id"], second["id"]],
        "train_labels": ["fire"], "device": "cpu",
    })
    assert response.status_code == 202, response.text
    assert response.json()["training_input_state"] == "PREPARING"
    parent = app_module.shared_task_repository().get(task_id)
    assert parent.status is TaskStatus.QUEUED
    assert parent.kind is TaskKind.TRAINING
    assert parent.required_capabilities == ("training.input.ready",)
    assert app_module.shared_task_repository().get(f"trainprep_{task_id}").kind is TaskKind.TRAINING_PREPARE
    assert not app_module.shared_task_artifacts().artifact_path(task_id, "input-freeze.json").exists()
    replay = client.post(f"/api/v12/projects/{project_id}/train/start", json={
        "task_id": task_id, "admission_mode": "background",
        "algorithm_asset_id": algorithm["id"], "model": "yolo11n.pt",
        "split_mode": "random_test_from_training_pool",
        "train_image_ids": [first["id"], second["id"]],
        "train_labels": ["fire"], "device": "cpu",
    })
    assert replay.status_code == 202, replay.text
    assert replay.json()["idempotent"] is True


def test_background_bulk_scope_confirmation_is_authenticated_frozen_and_worker_verified(
    client, seeded_project, monkeypatch,
):
    import app as app_module
    from platform_core.annotation_repository import AnnotationRepository
    from platform_core.training_label_tasks import task_negative_context

    project_id, seed = seeded_project
    first = _mark_training_ready(client, project_id, seed)
    others = [
        _upload_training_ready(client, project_id, f"background-confirm-{i}.jpg", color)
        for i, color in enumerate([(27, 43, 61), (72, 93, 115), (119, 143, 167), (188, 162, 139)])
    ]
    algorithm = client.post(
        f"/api/v12/projects/{project_id}/algorithms",
        json={"name": "后台人工范围回执", "algorithm_type": "yolo_ultralytics"},
    ).json()["algorithm"]
    before = client.get(f"/api/projects/{project_id}/annotations/{first['id']}").json()["annotation"]
    monkeypatch.setattr(app_module, "evaluate_training_compatibility", lambda *_a, **_kw:
        pytest.fail("opt-in background confirmation must never run a full GT scan on HTTP"))
    request = {
        "task_id": app_module._new_training_task_id(),
        "admission_mode": "background", "review_all_training_backgrounds": True,
        "algorithm_asset_id": algorithm["id"], "model": "yolo11n.pt",
        "split_mode": "random_test_from_training_pool",
        "train_image_ids": [first["id"], *(row["id"] for row in others)],
        "test_image_ids": [], "train_labels": ["fire", "smoke"],
        "history_policy": "new_for_algorithm", "device": "cpu",
        "experiment_percent": 20, "validation_percent": 20,
    }
    response = client.post(f"/api/v12/projects/{project_id}/train/start", json=request)
    assert response.status_code == 202, response.text
    saved = app_module.shared_task_artifacts().read_json(request["task_id"], app_module.shared_task_repository().get(request["task_id"]).payload_ref)
    consent = saved["training_background_confirmation"]
    assert consent["task_id"] == request["task_id"]
    assert consent["actor_id"]
    assert consent["train_image_ids"] == request["train_image_ids"]
    assert consent["schema_version"] == 2
    assert re.fullmatch(r"[0-9a-f]{64}", consent["selected_input_fingerprint"])
    replay = client.post(f"/api/v12/projects/{project_id}/train/start", json=request)
    assert replay.status_code == 202 and replay.json()["idempotent"] is True
    assert app_module.shared_task_artifacts().read_json(request["task_id"], app_module.shared_task_repository().get(request["task_id"]).payload_ref) == saved

    prepared = _freeze_admitted_training(app_module, request["task_id"])
    receipt_scope = task_negative_context(prepared["label_contract"])
    receipts = AnnotationRepository(app_module.project_dir(project_id)).task_negative_receipts(
        receipt_scope, request["train_image_ids"],
    )
    assert receipts, "partial-label positive samples must receive task-scoped, user-attributed receipts"
    assert all(item["actor"]["task_id"] == request["task_id"] for item in receipts)
    after = client.get(f"/api/projects/{project_id}/annotations/{first['id']}").json()["annotation"]
    assert after == before, "scope confirmations may not rewrite formal GT"


def test_background_scope_confirmation_ignores_unrelated_project_revisions(client, seeded_project):
    import app as app_module
    from platform_core.annotation_repository import AnnotationRepository

    project_id, first = seeded_project
    _mark_training_ready(client, project_id, first)
    others = [
        _upload_training_ready(client, project_id, f"background-stale-{i}.jpg", color)
        for i, color in enumerate([(36, 57, 76), (87, 104, 121), (131, 157, 177), (181, 199, 214)])
    ]
    algorithm = client.post(f"/api/v12/projects/{project_id}/algorithms", json={
        "name": "异步回执过期阻断", "algorithm_type": "yolo_ultralytics",
    }).json()["algorithm"]
    request = {
        "task_id": app_module._new_training_task_id(),
        "admission_mode": "background", "review_all_training_backgrounds": True,
        "algorithm_asset_id": algorithm["id"], "model": "yolo11n.pt",
        "split_mode": "random_test_from_training_pool",
        "train_image_ids": [first["id"], *(row["id"] for row in others)],
        "train_labels": ["fire", "smoke"],
        "history_policy": "new_for_algorithm", "device": "cpu",
        "experiment_percent": 20, "validation_percent": 20,
    }
    response = client.post(f"/api/v12/projects/{project_id}/train/start", json=request)
    assert response.status_code == 202, response.text
    # An unrelated material upload must not invalidate the selected-row consent.
    _upload_training_ready(client, project_id, "background-new-material.jpg", (19, 203, 108))
    frozen = _freeze_admitted_training(app_module, request["task_id"])
    assert frozen["label_contract"].get("task_negative_confirmations")
    cancelled = client.post(
        f"/api/v62/projects/{project_id}/tasks/{request['task_id']}/cancel",
    )
    assert cancelled.status_code == 200, cancelled.text
    assert app_module.shared_task_repository().get(request["task_id"]).status.value == "CANCELLED"
    assert app_module.shared_task_repository().get(
        f"trainprep_{request['task_id']}",
    ).status.value == "CANCELLED"


@pytest.mark.parametrize("changed_truth", ["material", "annotation"])
def test_background_scope_confirmation_rejects_changed_selected_truth_without_receipts(
    client, seeded_project, changed_truth,
):
    import app as app_module
    from platform_core.annotation_repository import AnnotationRepository
    from platform_core.remote_training_tasks import RemoteTrainingPreparationError

    project_id, first = seeded_project
    _mark_training_ready(client, project_id, first)
    others = [
        _upload_training_ready(client, project_id, f"selected-stale-{i}.jpg", color)
        for i, color in enumerate([(36, 57, 76), (87, 104, 121), (131, 157, 177), (181, 199, 214)])
    ]
    algorithm = client.post(f"/api/v12/projects/{project_id}/algorithms", json={
        "name": "所选素材变化阻断", "algorithm_type": "yolo_ultralytics",
    }).json()["algorithm"]
    request = {
        "task_id": app_module._new_training_task_id(),
        "admission_mode": "background", "review_all_training_backgrounds": True,
        "algorithm_asset_id": algorithm["id"], "model": "yolo11n.pt",
        "split_mode": "random_test_from_training_pool",
        "train_image_ids": [first["id"], *(row["id"] for row in others)],
        "train_labels": ["fire", "smoke"], "history_policy": "new_for_algorithm",
        "device": "cpu", "experiment_percent": 20, "validation_percent": 20,
    }
    response = client.post(f"/api/v12/projects/{project_id}/train/start", json=request)
    assert response.status_code == 202, response.text
    if changed_truth == "material":
        app_module.material_store(project_id).patch({first["id"]: {"processing_status": "pending"}})
    else:
        current = client.get(f"/api/projects/{project_id}/annotations/{first['id']}").json()
        changed = client.post(f"/api/projects/{project_id}/annotations/{first['id']}", json={
            "boxes": [{"class_id": 0, "label": "fire", "x1": 11, "y1": 11, "x2": 81, "y2": 81}],
            "expected_version": current["annotation"]["version"],
            "source_content_sha256": current["image"]["content_sha256"],
            "reviewed_label_codes": ["fire"],
        })
        assert changed.status_code == 200, changed.text
    with pytest.raises(RemoteTrainingPreparationError, match="TRAINING_BACKGROUND_CONFIRMATION_STALE"):
        _freeze_admitted_training(app_module, request["task_id"])
    repository = AnnotationRepository(app_module.project_dir(project_id))
    with repository._connect() as db:
        exists = db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='task_negative_confirmations'").fetchone()
        assert not exists or db.execute("SELECT COUNT(*) FROM task_negative_confirmations").fetchone()[0] == 0


def test_background_scope_confirmation_cannot_override_unprocessed_missing_ground_truth(client, seeded_project):
    import app as app_module
    from platform_core.annotation_repository import AnnotationRepository
    from platform_core.remote_training_tasks import RemoteTrainingPreparationError

    project_id, seed = seeded_project
    _mark_training_ready(client, project_id, seed)
    ready = [
        _upload_training_ready(client, project_id, f"unsafe-ready-{i}.jpg", color)
        for i, color in enumerate([(29, 51, 71), (91, 107, 123), (155, 177, 199)])
    ]
    # This upload has not been cleaned or formally reviewed. A user-wide
    # checkbox is never a substitute for the base data processing requirement.
    raw = client.post(
        f"/api/projects/{project_id}/images",
        files=[("files", ("unsafe-unknown.jpg", _image_bytes((223, 197, 173)), "image/jpeg"))],
        data={"dataset_id": "default"},
    ).json()["uploaded"][0]
    algorithm = client.post(f"/api/v12/projects/{project_id}/algorithms", json={
        "name": "后台缺失 GT 必须阻断", "algorithm_type": "yolo_ultralytics",
    }).json()["algorithm"]
    task_id = app_module._new_training_task_id()
    response = client.post(f"/api/v12/projects/{project_id}/train/start", json={
        "task_id": task_id,
        "admission_mode": "background", "review_all_training_backgrounds": True,
        "algorithm_asset_id": algorithm["id"], "model": "yolo11n.pt",
        "split_mode": "random_test_from_training_pool",
        "train_image_ids": [seed["id"], *(row["id"] for row in ready), raw["id"]],
        "train_labels": ["fire"], "history_policy": "new_for_algorithm",
        "experiment_percent": 20, "validation_percent": 20, "device": "cpu",
    })
    assert response.status_code == 202, response.text
    with pytest.raises(RemoteTrainingPreparationError, match="TRAINING_BACKGROUND_CONFIRMATION_UNSAFE"):
        _freeze_admitted_training(app_module, task_id)
    repository = AnnotationRepository(app_module.project_dir(project_id))
    with repository._connect() as db:
        exists = db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='task_negative_confirmations'").fetchone()
        assert not exists or db.execute("SELECT COUNT(*) FROM task_negative_confirmations").fetchone()[0] == 0


def test_training_start_checks_server_resolved_benchmark_scope_before_task_creation(
    client, seeded_project, monkeypatch,
):
    import app as app_module
    from platform_core.annotation_repository import AnnotationRepository
    from platform_core.task_runtime import TaskKind

    project_id, seed_image = seeded_project
    first = _mark_training_ready(client, project_id, seed_image)
    second = client.post(
        f"/api/projects/{project_id}/images",
        files=[("files", ("benchmark-train.jpg", _image_bytes((31, 53, 79)), "image/jpeg"))],
        data={"dataset_id": "default"},
    ).json()["uploaded"][0]
    _mark_training_ready(client, project_id, second, label="smoke", class_id=1)
    benchmark = client.post(
        f"/api/projects/{project_id}/images",
        files=[("files", ("benchmark-partial.jpg", _image_bytes("gray"), "image/jpeg"))],
        data={"dataset_id": "default"},
    ).json()["uploaded"][0]
    annotations = AnnotationRepository(app_module.project_dir(project_id))
    for image in (first, second):
        current = annotations.get(image["id"])
        annotations.upsert(
            image["id"],
            current["boxes"],
            annotation_state="annotated",
            annotation_scope=["fire", "smoke"],
            expected_version=current["version"],
        )
    annotations.upsert(
        benchmark["id"],
        [{"class_id": 0, "label": "fire", "x1": 10, "y1": 10, "x2": 80, "y2": 80}],
        annotation_state="annotated",
        annotation_scope=[],
    )
    app_module.material_store(project_id).patch({
        benchmark["id"]: {"processing_status": "processed"},
    })
    monkeypatch.setattr(
        app_module,
        "_training_reusable_benchmark",
        lambda *_args: {
            "test_image_ids": (benchmark["id"],),
            "source_version_id": "benchmark-v1",
            "scope_id": "b" * 64,
        },
    )
    algorithm = client.post(
        f"/api/v12/projects/{project_id}/algorithms",
        json={"name": "Benchmark 补审准入", "algorithm_type": "yolo_ultralytics"},
    ).json()["algorithm"]
    repository = app_module.shared_task_repository()
    before = len(repository.list(project_id=project_id, kinds=(TaskKind.TRAINING,), limit=100).items)

    response = client.post(
        f"/api/v12/projects/{project_id}/train/start",
        json={
            "framework": "ultralytics",
            "algorithm_asset_id": algorithm["id"],
            "model": "yolo11n.pt",
            "train_labels": ["fire", "smoke"],
            "split_mode": "random_test_from_training_pool",
            "train_image_ids": [first["id"], second["id"]],
            "test_image_ids": [],
            "experiment_percent": 20,
            "validation_percent": 20,
            "benchmark_source_version_id": "benchmark-v1",
            "benchmark_scope_id": "b" * 64,
        },
    )

    assert response.status_code == 409, response.text
    detail = json.loads(response.json()["detail"])
    assert detail["code"] == "TRAINING_MATERIAL_SCOPE_INCOMPATIBLE"
    assert detail["items"][0]["image_id"] == benchmark["id"]
    after = len(repository.list(project_id=project_id, kinds=(TaskKind.TRAINING,), limit=100).items)
    assert after == before


def test_v12_rejects_paddle_before_algorithm_or_material_io(client, seeded_project):
    project_id, _ = seeded_project

    response = client.post(
        f"/api/v12/projects/{project_id}/train/start",
        json={
            "framework": "paddle",
            "algorithm_asset_id": "does-not-need-to-exist",
            "model": "PP-YOLOE",
            "split_mode": "random_test_from_training_pool",
            "train_image_ids": ["does-not-need-to-exist"],
            "experiment_percent": 20,
            "validation_percent": 20,
        },
    )

    assert response.status_code == 409, response.text
    assert "Durable Training" in response.json()["detail"]
    assert "PaddleDetection" in response.json()["detail"]


def test_v12_product_training_rejects_legacy_unsplit_request(client, seeded_project, monkeypatch):
    import app as app_module

    project_id, train_image = seeded_project
    monkeypatch.setattr(app_module, "_v48_dispatch_training_queues", lambda _project_id: None)
    val_upload = client.post(
        f"/api/projects/{project_id}/images",
        files=[("files", ("val.jpg", _image_bytes("gray"), "image/jpeg"))],
        data={"dataset_id": "default"},
    ).json()
    val_image = val_upload["uploaded"][0]
    for image, label, class_id, split in [
        (train_image, "fire", 0, "train"),
        (val_image, "smoke", 1, "val"),
    ]:
        _mark_training_ready(
            client, project_id, image, label=label, class_id=class_id,
        )
        assert client.patch(
            f"/api/v12/projects/{project_id}/images/{image['id']}", json={"split": split}
        ).status_code == 200
    algorithm_response = client.post(
        f"/api/v12/projects/{project_id}/algorithms",
        json={"name": "训练请求回归", "industry": "测试", "algorithm_type": "yolo_ultralytics", "remark": ""},
    )
    algorithm_id = algorithm_response.json()["algorithm"]["id"]

    response = client.post(
        f"/api/v12/projects/{project_id}/train/start",
        json={
            "framework": "ultralytics",
            "algorithm": "yolo11n_det",
            "algorithm_asset_id": algorithm_id,
            "model": "yolo11n.pt",
            "train_labels": ["fire", "smoke"],
            "epochs": 3,
            "imgsz": 320,
            "batch": 2,
            "device": "cpu",
            "workers": 0,
            "optimizer": "AdamW",
            "lr0": 0.002,
            "weight_decay": 0.001,
            "seed": 42,
            "train_image_ids": [train_image["id"]],
            "val_image_ids": [val_image["id"]],
        },
    )

    assert response.status_code == 409, response.text
    assert "split_mode" in response.json()["detail"]
    assert "Durable Training" in response.json()["detail"]


def test_legacy_training_route_never_runs_its_own_iteration_selector(
    client, seeded_project, monkeypatch
):
    import app as app_module

    project_id, _ = seeded_project
    algorithm = client.post(
        f"/api/v12/projects/{project_id}/algorithms",
        json={"name": "旧入口单 Owner", "algorithm_type": "yolo_ultralytics"},
    ).json()["algorithm"]
    seen = {"called": False}

    def strict_spy(*_args, **_kwargs):
        seen["called"] = True
        raise AssertionError("legacy URL must not own iteration-base selection")

    monkeypatch.setattr(app_module, "_v54_iteration_base", strict_spy)

    response = client.post(
        f"/api/projects/{project_id}/train/start",
        json={
            "framework": "ultralytics",
            "algorithm_asset_id": algorithm["id"],
            "model": "yolo11n.pt",
        },
    )

    assert response.status_code == 409, response.text
    assert "split_mode" in response.json()["detail"]
    assert seen["called"] is False


def test_v12_iteration_cannot_bypass_durable_split_with_latest_version(client, seeded_project, monkeypatch):
    import app as app_module

    project_id, train_image = seeded_project
    monkeypatch.setattr(app_module, "_v48_dispatch_training_queues", lambda _project_id: None)
    monkeypatch.setattr(app_module, "_v54_validate_iteration_artifact", lambda _path, _framework: True)
    val_image = client.post(
        f"/api/projects/{project_id}/images",
        files=[("files", ("iteration-val.jpg", _image_bytes("gray"), "image/jpeg"))],
        data={"dataset_id": "default"},
    ).json()["uploaded"][0]
    for image, label, class_id, split in [
        (train_image, "fire", 0, "train"),
        (val_image, "smoke", 1, "val"),
    ]:
        _mark_training_ready(
            client, project_id, image, label=label, class_id=class_id,
        )
        assert client.patch(
            f"/api/v12/projects/{project_id}/images/{image['id']}", json={"split": split}
        ).status_code == 200
    algorithm = client.post(
        f"/api/v12/projects/{project_id}/algorithms",
        json={"name": "严格最新版本训练", "algorithm_type": "yolo_ultralytics"},
    ).json()["algorithm"]
    latest_model = app_module.project_dir(project_id) / "latest-iteration.pt"
    latest_model.write_bytes(b"latest")
    rows = app_module.list_algorithms_internal(project_id)
    target = next(row for row in rows if row["id"] == algorithm["id"])
    target["versions"] = [{
        "id": "latest-version",
        "version_name": "20260830120000",
        "finished_at": "2026-08-30T12:00:00",
        "stored_path": str(latest_model),
        "artifact_verified": True,
        "training_status": "SUCCEEDED",
        "trainable": True,
        "framework": "ultralytics",
    }]
    from platform_core.algorithms import save_algorithms
    save_algorithms(app_module.algorithms_file(project_id), rows)

    response = client.post(
        f"/api/v12/projects/{project_id}/train/start",
        json={
            "framework": "ultralytics",
            "algorithm": "yolo11n_det",
            "algorithm_asset_id": algorithm["id"],
            "model": "yolo11n.pt",
            "train_image_ids": [train_image["id"]],
            "val_image_ids": [val_image["id"]],
        },
    )

    assert response.status_code == 409, response.text
    assert "split_mode" in response.json()["detail"]
    assert "Durable Training" in response.json()["detail"]



def test_unversioned_training_url_delegates_to_durable_v12_owner(client, seeded_project):
    project_id, _ = seeded_project
    algorithm = client.post(
        f"/api/v12/projects/{project_id}/algorithms",
        json={"name": "旧入口兼容别名", "algorithm_type": "yolo_ultralytics"},
    ).json()["algorithm"]

    response = client.post(
        f"/api/projects/{project_id}/train/start",
        json={
            "framework": "ultralytics",
            "algorithm_asset_id": algorithm["id"],
            "model": "yolo11n.pt",
        },
    )

    assert response.status_code == 409, response.text
    assert "split_mode" in response.json()["detail"]
    assert "Durable Training" in response.json()["detail"]


def test_iteration_base_endpoint_ignores_failed_attempt_and_uses_latest_success(client, seeded_project, monkeypatch):
    import app as app_module

    project_id, _ = seeded_project
    monkeypatch.setattr(app_module, "_v54_validate_iteration_artifact", lambda _path, _framework: True)
    algorithm = client.post(
        f"/api/v12/projects/{project_id}/algorithms",
        json={"name": "严格迭代基线", "industry": "测试", "algorithm_type": "yolo_ultralytics"},
    ).json()["algorithm"]
    previous = app_module.project_dir(project_id) / "previous.pt"
    previous.write_bytes(b"previous")
    latest = app_module.project_dir(project_id) / "latest.pt"
    # Deliberately leave the latest path missing: the endpoint must not silently
    # pick the older version or the mother model.
    algorithms = app_module.list_algorithms_internal(project_id)
    target = next(row for row in algorithms if row["id"] == algorithm["id"])
    target["versions"] = [
        {
            "id": "latest",
            "version_name": "20260828120000",
            "finished_at": "2026-08-28T12:00:00",
            "stored_path": str(latest),
            "artifact_verified": False,
            "training_status": "FAILED",
            "trainable": False,
            "framework": "ultralytics",
        },
        {
            "id": "previous",
            "version_name": "20260827120000",
            "finished_at": "2026-08-27T12:00:00",
            "stored_path": str(previous),
            "artifact_verified": True,
            "training_status": "SUCCEEDED",
            "trainable": True,
            "framework": "ultralytics",
        },
    ]
    from platform_core.algorithms import save_algorithms
    save_algorithms(app_module.algorithms_file(project_id), algorithms)
    response = client.get(
        f"/api/v54/projects/{project_id}/algorithms/{algorithm['id']}/iteration-base?framework=ultralytics"
    )

    assert response.status_code == 200
    body = response.json()
    assert body["base"]["version_id"] == "previous"


def test_training_snapshot_randomly_assigns_selected_materials_to_experiment_split(client, seeded_project):
    import app as app_module

    project_id, train_image = seeded_project
    second = client.post(
        f"/api/projects/{project_id}/images",
        files=[("files", ("second.jpg", _image_bytes("gray"), "image/jpeg"))],
        data={"dataset_id": "default"},
    ).json()["uploaded"][0]
    for image, label, class_id, split in [
        (train_image, "fire", 0, "train"),
        (second, "smoke", 1, "val"),
    ]:
        _mark_training_ready(
            client, project_id, image, label=label, class_id=class_id,
        )
        assert client.patch(
            f"/api/v12/projects/{project_id}/images/{image['id']}", json={"split": split}
        ).status_code == 200

    payload = app_module.TrainReq(
        selected_image_ids=[train_image["id"], second["id"]],
        random_experiment_split=True,
        experiment_percent=50,
        seed=42,
    )
    build = app_module.build_yolo_dataset_v44(project_id, payload)
    selected = build["selected_ids"]

    assert len(selected["train"]) == 1
    assert len(selected["val"]) == 1
    assert set(selected["train"] + selected["val"]) == {train_image["id"], second["id"]}
    assert build["split_seed"] == 42


def test_training_rejects_random_pool_with_missing_material_truth(client, seeded_project, monkeypatch):
    import app as app_module

    project_id, image = seeded_project
    monkeypatch.setattr(app_module, "_v48_dispatch_training_queues", lambda _project_id: None)
    monkeypatch.setattr(app_module, "resolve_ultralytics_model_path", lambda value, _project_id=None: value)

    algorithm = client.post(
        f"/api/v12/projects/{project_id}/algorithms",
        json={"name": "素材不足回归", "algorithm_type": "yolo_ultralytics"},
    ).json()["algorithm"]
    response = client.post(
        f"/api/v12/projects/{project_id}/train/start",
        json={
            "framework": "ultralytics",
            "algorithm": "yolo11n_det",
            "algorithm_asset_id": algorithm["id"],
            "model": "yolo11n.pt",
            "train_labels": ["fire"],
            "split_mode": "random_test_from_training_pool",
            "train_image_ids": [image["id"], "not-a-real-image"],
            "test_image_ids": [],
            "experiment_percent": 20,
            "validation_percent": 20,
        },
    )

    assert response.status_code == 409, response.text
    assert "not-a-real-image" in response.json()["detail"]


def test_product_training_submit_freezes_server_authoritative_label_contract(
    client, seeded_project
):
    import app as app_module

    project_id, seed_image = seeded_project
    one = _mark_training_ready(client, project_id, seed_image)
    two = _upload_training_ready(client, project_id, "label-contract-two.jpg", (31, 47, 63))
    three = _upload_training_ready(client, project_id, "label-contract-three.jpg", (79, 97, 113))
    algorithm = client.post(
        f"/api/v12/projects/{project_id}/algorithms",
        json={"name": "标签冻结合同", "algorithm_type": "yolo_ultralytics"},
    ).json()["algorithm"]
    base_request = {
        "framework": "ultralytics",
        "algorithm_asset_id": algorithm["id"],
        "model": "yolo11n.pt",
        "split_mode": "random_test_from_training_pool",
        "train_image_ids": [one["id"], two["id"], three["id"]],
        "test_image_ids": [],
        "experiment_percent": 20,
        "validation_percent": 20,
    }

    missing = client.post(
        f"/api/v12/projects/{project_id}/train/start",
        json=base_request,
    )
    assert missing.status_code == 409
    assert "首次训练必须" in missing.text

    bypass = client.post(
        f"/api/v12/projects/{project_id}/train/start",
        json={**base_request, "train_labels": ["smoke"]},
    )
    assert bypass.status_code == 409
    # The task-local confirmation flow reports an unresolved scope *before*
    # strict class-evidence validation. An unconfirmed direct submit must
    # remain blocked, not silently create a smoke-only first training task.
    assert bypass.json()["code"] == "TRAINING_MATERIAL_SCOPE_INCOMPATIBLE"
    assert "审核范围" in bypass.json()["message"]

    accepted = client.post(
        f"/api/v12/projects/{project_id}/train/start",
        json={**base_request, "train_labels": ["fire"]},
    )
    assert accepted.status_code == 202, accepted.text
    task = accepted.json()["task"]
    _freeze_admitted_training(app_module, task["id"])
    frozen = app_module.shared_task_artifacts().read_json(task["id"],_frozen_input_ref(app_module,task["id"]), default={}
    )
    assert [row["code"] for row in frozen["label_schema"]] == ["fire"]
    assert frozen["label_contract"]["requested_label_codes"] == ["fire"]
    assert frozen["label_contract"]["inherited_label_codes"] == []
    assert frozen["label_contract"]["effective_label_codes"] == ["fire"]
    assert frozen["label_contract"]["strict_resume"] is False
    assert frozen["label_contract"]["optimizer_state_resumed"] is False


def test_product_training_route_rejects_unknown_algorithm_asset(client, seeded_project):
    project_id, _ = seeded_project
    response = client.post(
        f"/api/v12/projects/{project_id}/train/start",
        json={
            "framework": "ultralytics",
            "algorithm": "yolo11n_det",
            "algorithm_asset_id": "not-a-real-algorithm",
            "model": "yolo11n.pt",
        },
    )

    assert response.status_code == 404
    assert "算法" in response.json()["detail"]


def test_success_without_verified_model_is_not_archived_as_algorithm_version(client, seeded_project):
    import app as app_module

    project_id, _ = seeded_project
    algorithm = client.post(
        f"/api/v12/projects/{project_id}/algorithms",
        json={"name": "无产物不归档", "algorithm_type": "yolo_ultralytics"},
    ).json()["algorithm"]
    job = {
        "id": "missing-artifact",
        "status": "completed",
        "asset_algorithm_id": algorithm["id"],
        "framework": "ultralytics",
        "artifact_verified": False,
    }

    assert app_module._v48_archive_training_version(project_id, job) is None
    stored = next(
        row for row in app_module.list_algorithms_internal(project_id) if row["id"] == algorithm["id"]
    )
    assert stored["versions"] == []


def test_explicit_split_training_route_only_enqueues_durable_task(client, seeded_project, monkeypatch):
    import app as app_module
    from platform_core.task_runtime import TaskKind, TaskStatus

    project_id, seed_image = seeded_project
    train_a = _mark_training_ready(client, project_id, seed_image)
    train_b = _upload_training_ready(client, project_id, "durable-train-b.jpg", (17, 31, 47))
    test_a = _upload_training_ready(client, project_id, "durable-test-a.jpg", (61, 73, 89))
    algorithm = client.post(
        f"/api/v12/projects/{project_id}/algorithms",
        json={"name": "异步训练请求", "algorithm_type": "yolo_ultralytics"},
    ).json()["algorithm"]
    monkeypatch.setattr(
        app_module,
        "_v48_dispatch_training_queues",
        lambda *_args: (_ for _ in ()).throw(AssertionError("web route dispatched training")),
    )
    response = client.post(
        f"/api/v12/projects/{project_id}/train/start",
        json={
            "framework": "ultralytics",
            "algorithm_asset_id": algorithm["id"],
            "model": "yolo11n.pt",
            "train_labels": ["fire"],
            "split_mode": "independent_test_set",
            "train_image_ids": [train_a["id"], train_b["id"]],
            "test_image_ids": [test_a["id"]],
            "validation_percent": 20,
            "experiment_percent": None,
            "queue_priority": 7,
        },
    )

    assert response.status_code == 202, response.text
    task = response.json()["task"]
    assert task["task_type"] == "TRAINING"
    assert task["status"] == "QUEUED"
    persisted = app_module.shared_task_repository().get(task["id"])
    assert persisted is not None
    assert persisted.kind is TaskKind.TRAINING
    assert persisted.status is TaskStatus.QUEUED
    assert persisted.priority == 7
    payload = app_module.shared_task_artifacts().read_json(task["id"], app_module.shared_task_repository().get(task["id"]).payload_ref)
    assert payload["schema_version"] == 4
    assert payload["training_input_state"] == "PREPARING"
    assert payload["asset_algorithm_name"] == "异步训练请求"
    assert payload["train_image_ids"] == [train_a["id"], train_b["id"]]
    assert payload["test_image_ids"] == [test_a["id"]]
    assert not payload.get("train_dataset_ids")
    prepare = app_module.shared_task_repository().get(
        response.json()["preparation_task_id"]
    )
    assert prepare is not None and prepare.kind is TaskKind.TRAINING_PREPARE
    assert persisted.stage == "training_input_pending"
    assert persisted.required_capabilities == ("training.input.ready",)


def test_explicit_remote_training_enqueues_durable_input_preparation_without_legacy_server_id(
    client, seeded_project
):
    import app as app_module
    from platform_core.task_runtime import TaskKind, TaskStatus

    project_id, seed_image = seeded_project
    train_a = _mark_training_ready(client, project_id, seed_image)
    train_b = _upload_training_ready(client, project_id, "remote-train-b.jpg", (23, 41, 59))
    test_a = _upload_training_ready(client, project_id, "remote-test-a.jpg", (67, 83, 101))
    algorithm = client.post(
        f"/api/v12/projects/{project_id}/algorithms",
        json={"name": "远程准备训练", "algorithm_type": "yolo_ultralytics"},
    ).json()["algorithm"]

    response = client.post(
        f"/api/v12/projects/{project_id}/train/start",
        json={
            "framework": "ultralytics",
            "target": "remote",
            "algorithm_asset_id": algorithm["id"],
            "model": "yolo11n.pt",
            "train_labels": ["fire"],
            "split_mode": "independent_test_set",
            "train_image_ids": [train_a["id"], train_b["id"]],
            "test_image_ids": [test_a["id"]],
            "validation_percent": 20,
            "experiment_percent": None,
            "queue_priority": 9,
        },
    )

    assert response.status_code == 202, response.text
    body = response.json()
    training = body["task"]
    assert training["task_type"] == "TRAINING"
    assert training["status"] == "QUEUED"
    assert body["remote_input_state"] == "PREPARING"
    prep_id = body["preparation_task_id"]

    target = app_module.shared_task_repository().get(training["id"])
    prep = app_module.shared_task_repository().get(prep_id)
    assert target is not None and target.kind is TaskKind.TRAINING
    assert target.status is TaskStatus.QUEUED
    assert prep is not None and prep.kind is TaskKind.TRAINING_PREPARE
    assert prep.status is TaskStatus.QUEUED
    assert prep.required_capabilities == ("training.prepare",)
    assert prep.resource_key == f"training-prepare:{project_id}"

    payload = app_module.shared_task_artifacts().read_json(training["id"], app_module.shared_task_repository().get(training["id"]).payload_ref)
    assert payload["target"] == "remote"
    assert payload["remote_input_state"] == "PREPARING"
    assert payload["remote_prepare_task_id"] == prep_id
    assert "remote_execution" not in payload
    prep_payload = app_module.shared_task_artifacts().read_json(prep_id, app_module.shared_task_repository().get(prep_id).payload_ref)
    assert prep_payload == {
        "schema_version": 2,
        "training_task_id": training["id"],
        "project_id": project_id,
    }


def test_training_route_rejects_dataset_group_contract(client, seeded_project):
    project_id, _ = seeded_project
    response = client.post(
        f"/api/v12/projects/{project_id}/train/start",
        json={
            "split_mode": "random_test_from_training_pool",
            "train_dataset_ids": ["legacy-dataset"],
            "train_image_ids": ["train-a", "train-b"],
            "experiment_percent": 20,
            "validation_percent": 20,
        },
    )
    assert response.status_code == 422
    assert "image_id" in response.text


@pytest.mark.parametrize("percent", [1, 12.5, 37, 79, 99])
def test_explicit_random_test_percentage_is_accepted(client, seeded_project, percent):
    project_id, seed_image = seeded_project
    one = _mark_training_ready(client, project_id, seed_image)
    two = _upload_training_ready(client, project_id, "random-two.jpg", (29, 43, 71))
    three = _upload_training_ready(client, project_id, "random-three.jpg", (79, 97, 113))
    algorithm = client.post(
        f"/api/v12/projects/{project_id}/algorithms",
        json={"name": f"随机试验集 {percent}", "algorithm_type": "yolo_ultralytics"},
    ).json()["algorithm"]
    response = client.post(
        f"/api/v12/projects/{project_id}/train/start",
        json={
            "framework": "ultralytics",
            "algorithm_asset_id": algorithm["id"],
            "model": "yolo11n.pt",
            "train_labels": ["fire"],
            "split_mode": "random_test_from_training_pool",
            "train_image_ids": [one["id"], two["id"], three["id"]],
            "test_image_ids": [],
            "experiment_percent": percent,
            "validation_percent": 20,
        },
    )
    if percent == 99:
        assert response.status_code == 400, response.text
        assert '之和必须小于 100' in response.text
    else:
        assert response.status_code == 202, response.text


@pytest.mark.parametrize(
    "body, message",
    [
        (
            {
                "split_mode": "random_test_from_training_pool",
                "train_image_ids": [],
                "test_image_ids": [],
                "experiment_percent": 20,
            },
            "train_image_ids",
        ),
        (
            {
                "split_mode": "independent_test_set",
                "train_image_ids": ["same"],
                "test_image_ids": ["same"],
                "experiment_percent": None,
            },
            "不能重复",
        ),
    ],
)
def test_explicit_material_selection_rejects_invalid_requests(client, seeded_project, body, message):
    project_id, _ = seeded_project
    algorithm = client.post(
        f"/api/v12/projects/{project_id}/algorithms",
        json={"name": f"素材校验-{message}", "algorithm_type": "yolo_ultralytics"},
    ).json()["algorithm"]
    response = client.post(
        f"/api/v12/projects/{project_id}/train/start",
        json={
            "framework": "ultralytics",
            "algorithm_asset_id": algorithm["id"],
            "model": "yolo11n.pt",
            "validation_percent": 20,
            **body,
        },
    )
    assert response.status_code == 400
    assert message in response.json()["detail"]


def _iteration_version(
    version_id, *, decision_id, evaluation_id, decision="continue_training", stored_path=None
):
    return {
        "id": version_id,
        "version_name": f"20260919-{version_id}",
        "training_status": "SUCCEEDED",
        "artifact_verified": True,
        "trainable": True,
        "framework": "ultralytics",
        "stored_path": str(stored_path or f"/models/{version_id}/best.pt"),
        "label_schema": [{"code": "fire", "class_id": 0, "canonical_project_class_id": 0}],
        "dataset_revision_id": "a" * 64,
        "snapshot_id": f"snapshot-{version_id}",
        "evaluation": {
            "schema_version": 1, "evaluation_id": evaluation_id, "status": "succeeded",
            "dataset_revision_id": "a" * 64, "snapshot_id": f"snapshot-{version_id}",
            "model_sha256": "b" * 64, "metrics": {"metrics/mAP50(B)": 0.82},
            "error_samples": [],
        },
        "iteration_decision": {
            "schema_version": 1, "decision_id": decision_id, "evaluation_id": evaluation_id,
            "decision": decision, "weak_labels": [], "recommended_actions": ["continue_from_current_version"],
            "automatic_execution": False, "requires_confirmation": True,
        },
    }


def test_iteration_action_confirmation_is_version_owned_and_fenced(client, seeded_project):
    import app as app_module
    from platform_core.algorithms import attach_version

    project_id, _ = seeded_project
    algorithm = client.post(
        f"/api/v12/projects/{project_id}/algorithms",
        json={"name": "确认动作验收", "industry": "测试", "algorithm_type": "yolo_ultralytics"},
    ).json()["algorithm"]
    attach_version(
        app_module.algorithms_file(project_id), algorithm["id"],
        _iteration_version("v-action-1", decision_id="c" * 64, evaluation_id="d" * 64),
    )
    url = f"/api/v12/projects/{project_id}/algorithms/{algorithm['id']}/versions/v-action-1/iteration-actions/confirm"
    response = client.post(url, json={"decision_id": "c" * 64, "action": "continue_training"})
    assert response.status_code == 200, response.text
    action = response.json()["action"]
    assert action["action"] == "continue_training"
    assert action["automatic_execution"] is False
    assert action["requires_user_submit"] is True
    assert action["source"]["version_id"] == "v-action-1"
    repeated = client.post(url, json={"decision_id": "c" * 64, "action": "continue_training"})
    assert repeated.status_code == 200
    assert repeated.json()["idempotent"] is True
    assert repeated.json()["action"] == action

    persisted = next(
        row for row in app_module.list_algorithms_internal(project_id) if row["id"] == algorithm["id"]
    )["versions"][0]
    assert persisted["confirmed_iteration_action"]["action_id"] == action["action_id"]

    stale = client.post(url, json={"decision_id": "e" * 64, "action": "continue_training"})
    assert stale.status_code == 409
    assert "decision changed" in stale.text
    wrong = client.post(url, json={"decision_id": "c" * 64, "action": "supplement_data"})
    assert wrong.status_code == 409
    assert "does not match" in wrong.text


def test_iteration_action_confirmation_rejects_non_current_version(client, seeded_project):
    import app as app_module
    from platform_core.algorithms import attach_version

    project_id, _ = seeded_project
    algorithm = client.post(
        f"/api/v12/projects/{project_id}/algorithms",
        json={"name": "旧版本动作拒绝", "algorithm_type": "yolo_ultralytics"},
    ).json()["algorithm"]
    attach_version(app_module.algorithms_file(project_id), algorithm["id"],
                   _iteration_version("v-old", decision_id="1" * 64, evaluation_id="2" * 64))
    attach_version(app_module.algorithms_file(project_id), algorithm["id"],
                   _iteration_version("v-current", decision_id="3" * 64, evaluation_id="4" * 64))
    response = client.post(
        f"/api/v12/projects/{project_id}/algorithms/{algorithm['id']}/versions/v-old/iteration-actions/confirm",
        json={"decision_id": "1" * 64, "action": "continue_training"},
    )
    assert response.status_code == 409
    assert "当前版本" in response.text


def test_training_iteration_action_context_must_equal_persisted_confirmation(client, seeded_project):
    import app as app_module
    from platform_core.algorithms import attach_version

    project_id, _ = seeded_project
    algorithm = client.post(
        f"/api/v12/projects/{project_id}/algorithms",
        json={"name": "训练动作溯源", "algorithm_type": "yolo_ultralytics"},
    ).json()["algorithm"]
    attach_version(app_module.algorithms_file(project_id), algorithm["id"],
                   _iteration_version("v-current", decision_id="5" * 64, evaluation_id="6" * 64))
    confirm = client.post(
        f"/api/v12/projects/{project_id}/algorithms/{algorithm['id']}/versions/v-current/iteration-actions/confirm",
        json={"decision_id": "5" * 64, "action": "continue_training"},
    )
    assert confirm.status_code == 200, confirm.text
    action = confirm.json()["action"]
    context = {
        "action_id": action["action_id"],
        "decision_id": action["source"]["decision_id"],
        "evaluation_id": action["source"]["evaluation_id"],
        "version_id": action["source"]["version_id"],
        "dataset_revision_id": action["source"]["dataset_revision_id"],
        "snapshot_id": action["source"]["snapshot_id"],
    }
    current = next(
        row for row in app_module.list_algorithms_internal(project_id) if row["id"] == algorithm["id"]
    )
    accepted = app_module._validated_training_iteration_action(
        current,
        app_module.TrainReq(
            task_id=action["training_draft"]["task_id"],
            algorithm_asset_id=algorithm["id"],
            iteration_action=context,
        ),
    )
    assert accepted["action_id"] == action["action_id"]

    tampered = dict(context, decision_id="7" * 64)
    with pytest.raises(app_module.HTTPException) as error:
        app_module._validated_training_iteration_action(
            current,
            app_module.TrainReq(
                task_id=action["training_draft"]["task_id"],
                algorithm_asset_id=algorithm["id"],
                iteration_action=tampered,
            ),
        )
    assert error.value.status_code == 409


def test_confirmed_continue_training_rejects_arbitrary_task_id(client, seeded_project):
    import app as app_module
    from platform_core.algorithms import attach_version

    project_id, _ = seeded_project
    algorithm = client.post(
        f"/api/v12/projects/{project_id}/algorithms",
        json={"name": "动作任务幂等", "algorithm_type": "yolo_ultralytics"},
    ).json()["algorithm"]
    attach_version(
        app_module.algorithms_file(project_id), algorithm["id"],
        _iteration_version("v-current", decision_id="8" * 64, evaluation_id="9" * 64),
    )
    confirm = client.post(
        f"/api/v12/projects/{project_id}/algorithms/{algorithm['id']}/versions/v-current/iteration-actions/confirm",
        json={"decision_id": "8" * 64, "action": "continue_training"},
    )
    action = confirm.json()["action"]
    context = {
        "action_id": action["action_id"],
        "decision_id": action["source"]["decision_id"],
        "evaluation_id": action["source"]["evaluation_id"],
        "version_id": action["source"]["version_id"],
        "dataset_revision_id": action["source"]["dataset_revision_id"],
        "snapshot_id": action["source"]["snapshot_id"],
    }
    current = next(
        row for row in app_module.list_algorithms_internal(project_id) if row["id"] == algorithm["id"]
    )
    with pytest.raises(app_module.HTTPException) as error:
        app_module._validated_training_iteration_action(
            current,
            app_module.TrainReq(
                task_id="train_" + "f" * 24,
                algorithm_asset_id=algorithm["id"],
                iteration_action=context,
            ),
        )
    assert error.value.status_code == 409
    assert "固定任务 ID" in str(error.value.detail)


def test_confirmed_continue_training_reuses_same_durable_task(client, seeded_project):
    import app as app_module
    from platform_core.algorithms import attach_version

    project_id, train_image = seeded_project
    second = client.post(
        f"/api/projects/{project_id}/images",
        files=[("files", ("second-action.jpg", _image_bytes("navy"), "image/jpeg"))],
        data={"dataset_id": "default"},
    ).json()["uploaded"][0]
    third = _upload_training_ready(client, project_id, "third-action.jpg", (109, 127, 149))
    _mark_training_ready(client, project_id, train_image)
    _mark_training_ready(client, project_id, second)
    algorithm = client.post(
        f"/api/v12/projects/{project_id}/algorithms",
        json={"name": "确认动作幂等训练", "algorithm_type": "yolo_ultralytics"},
    ).json()["algorithm"]
    base_model = app_module.project_dir(project_id) / "v-current-base.pt"
    base_model.write_bytes(b"verified-iteration-base")
    parent_task_id = _seed_verified_parent_training_evidence(
        client, app_module, project_id, algorithm['id'], 'v-current', 'snapshot-v-current',
    )
    parent_version = _iteration_version(
        "v-current", decision_id="a" * 64, evaluation_id="b" * 64,
        stored_path=base_model,
    )
    parent_version['training_job_id'] = parent_task_id
    attach_version(
        app_module.algorithms_file(project_id), algorithm["id"],
        parent_version,
    )
    confirm = client.post(
        f"/api/v12/projects/{project_id}/algorithms/{algorithm['id']}/versions/v-current/iteration-actions/confirm",
        json={"decision_id": "a" * 64, "action": "continue_training"},
    )
    assert confirm.status_code == 200, confirm.text
    action = confirm.json()["action"]
    task_id = action["training_draft"]["task_id"]
    context = {
        "action_id": action["action_id"],
        "decision_id": action["source"]["decision_id"],
        "evaluation_id": action["source"]["evaluation_id"],
        "version_id": action["source"]["version_id"],
        "dataset_revision_id": action["source"]["dataset_revision_id"],
        "snapshot_id": action["source"]["snapshot_id"],
    }
    payload = {
        "task_id": task_id,
        "framework": "ultralytics",
        "algorithm": "yolo11n_det",
        "algorithm_asset_id": algorithm["id"],
        "model": "yolo11n.pt",
        "split_mode": "random_test_from_training_pool",
        "train_image_ids": [train_image["id"], second["id"], third["id"]],
        "test_image_ids": [],
        "experiment_percent": 20,
        "validation_percent": 20,
        "device": "cpu",
        "iteration_action": context,
    }
    first = client.post(f"/api/v12/projects/{project_id}/train/start", json=payload)
    assert first.status_code == 202, first.text
    assert first.json()["task"]["task_id"] == task_id

    repeated = client.post(f"/api/v12/projects/{project_id}/train/start", json=payload)
    assert repeated.status_code == 202, repeated.text
    assert repeated.json()["idempotent"] is True
    assert repeated.json()["task"]["task_id"] == task_id

    job = app_module.read_json(app_module.project_dir(project_id) / "jobs" / task_id / "job.json", {})
    assert job["confirmed_iteration_action"]["action_id"] == action["action_id"]
    request = _freeze_admitted_training(app_module, task_id)
    assert request["iteration_action"] == context
    assert request["base_version_id"] == "v-current"
    assert request["base_model_reference"] == str(base_model.resolve())
    assert request["base_model_sha256"] == hashlib.sha256(base_model.read_bytes()).hexdigest()


def test_durable_training_requires_matching_supplement_candidate_set_identity(
    client, seeded_project,
):
    import app as app_module
    from platform_core.algorithms import save_algorithms
    from platform_core.annotation_repository import AnnotationRepository
    from platform_core.online_feedback import build_supplement_candidate_set

    project_id, candidate_image = seeded_project
    second = client.post(
        f"/api/projects/{project_id}/images",
        files=[("files", ("normal.jpg", _image_bytes("blue"), "image/jpeg"))],
        data={"dataset_id": "default"},
    ).json()["uploaded"][0]
    for image in (candidate_image, second):
        _mark_training_ready(client, project_id, image)
    third = _upload_training_ready(client, project_id, "feedback-third.jpg", (131, 151, 173))

    algorithm = client.post(
        f"/api/v12/projects/{project_id}/algorithms",
        json={"name": "反馈补数据训练", "algorithm_type": "yolo_ultralytics"},
    ).json()["algorithm"]
    version_id = "feedback-base"
    material = app_module.material_store(project_id).get(candidate_image["id"])
    annotation = AnnotationRepository(
        app_module.project_dir(project_id)
    ).get(candidate_image["id"])
    action = {
        "status": "confirmed",
        "action": "supplement_data",
        "action_id": "a" * 64,
        "source": {"algorithm_id": algorithm["id"], "version_id": version_id},
    }
    candidate_set = build_supplement_candidate_set(
        action,
        [{
            "eligible": True,
            "feedback_id": "feedback-1",
            "feedback_type": "correct",
            "material_id": candidate_image["id"],
            "candidate_digest": "b" * 64,
            "annotation_hash": annotation["content_digest"],
            "annotation_state": annotation["annotation_state"],
            "labels": ["fire"],
            "model_sha256": "c" * 64,
            "input_sha256": material["content_sha256"],
            "confirmed_at": "2026-09-19T00:00:00Z",
            "algorithm_id": algorithm["id"],
            "version_id": version_id,
        }],
        frozen_at="2026-09-19T00:01:00Z",
    )
    algorithms = app_module.list_algorithms_internal(project_id)
    target = next(row for row in algorithms if row["id"] == algorithm["id"])
    base_model = app_module.project_dir(project_id) / "feedback-base.pt"
    base_model.write_bytes(b"verified-feedback-base")
    parent_snapshot_id = 'd' * 64
    parent_task_id = _seed_verified_parent_training_evidence(
        client, app_module, project_id, algorithm['id'], version_id, parent_snapshot_id,
    )
    target["current_version_id"] = version_id
    target["versions"] = [{
        "id": version_id,
        "version_name": "20260919000100",
        "training_status": "SUCCEEDED",
        "artifact_verified": True,
        "training_job_id": parent_task_id,
        "snapshot_id": parent_snapshot_id,
        "trainable": True,
        "framework": "ultralytics",
        "stored_path": str(base_model),
        "label_schema": [
            {"code": "fire", "class_id": 0, "canonical_project_class_id": 0,
             "output_name": "Fire"}
        ],
        "supplement_data_candidate_set": candidate_set,
    }]
    save_algorithms(app_module.algorithms_file(project_id), algorithms)

    base_request = {
        "framework": "ultralytics",
        "algorithm_asset_id": algorithm["id"],
        "model": "yolo11n.pt",
        "split_mode": "random_test_from_training_pool",
        "train_image_ids": [candidate_image["id"], second["id"], third["id"]],
        "test_image_ids": [],
        "experiment_percent": 20,
        "validation_percent": 20,
        "device": "cpu",
    }
    missing = client.post(
        f"/api/v12/projects/{project_id}/train/start",
        json=base_request,
    )
    assert missing.status_code == 202
    from platform_core.remote_training_tasks import RemoteTrainingPreparationError
    with pytest.raises(RemoteTrainingPreparationError, match="Candidate Set"):
        _freeze_admitted_training(app_module, missing.json()["task"]["task_id"])

    accepted = client.post(
        f"/api/v12/projects/{project_id}/train/start",
        json={
            **base_request,
            "supplement_candidate_set_id": candidate_set["candidate_set_id"],
            "advanced_label_config": [
                {"code": "fire", "class_id": 0, "output_name": "FireAdvanced"},
            ],
        },
    )
    assert accepted.status_code == 202, accepted.text
    task_id = accepted.json()["task"]["task_id"]
    payload = _freeze_admitted_training(app_module, task_id)
    assert payload["supplement_candidate_set_id"] == candidate_set["candidate_set_id"]
    assert payload["supplement_candidate_set"]["candidate_set_id"] == candidate_set["candidate_set_id"]
    frozen = app_module.shared_task_artifacts().read_json(task_id,_frozen_input_ref(app_module,task_id), default={},
    )
    assert frozen["label_schema"][0]["code"] == "fire"
    assert frozen["label_schema"][0]["output_name"] == "FireAdvanced"
    assert frozen["label_contract"]["model_output_names"] == ["FireAdvanced"]
    frozen_candidate = next(
        row for row in frozen["images"]
        if row["id"] == candidate_image["id"]
    )
    assert frozen_candidate["source_annotation_hash"] == annotation["content_digest"]
    assert frozen_candidate["source_annotation_state"] == annotation["annotation_state"]
    job = app_module.read_json(
        app_module.project_dir(project_id) / "jobs" / task_id / "job.json", {}
    )
    assert job["supplement_candidate_set_id"] == candidate_set["candidate_set_id"]


@pytest.mark.parametrize("review_case", [
    "none", "plain", "reserved", "exclude_reserved", "exclude_test",
    "cross_role", "spoofed_test", "stale_review", "stale_expected",
])
def test_reusable_benchmark_is_resolved_server_side_into_exact_test_ids(
    client, seeded_project, review_case, monkeypatch,
):
    import app as app_module
    from platform_core.algorithms import save_algorithms
    from platform_core.training_evaluation import build_evaluation_benchmark_scope

    project_id, benchmark_image = seeded_project
    train_image = client.post(
        f"/api/projects/{project_id}/images",
        files=[("files", ("benchmark-train.jpg", _image_bytes("blue"), "image/jpeg"))],
        data={"dataset_id": "default"},
    ).json()["uploaded"][0]
    train_image_2 = client.post(
        f"/api/projects/{project_id}/images",
        files=[("files", ("benchmark-train-2.jpg", _image_bytes("green"), "image/jpeg"))],
        data={"dataset_id": "default"},
    ).json()["uploaded"][0]
    for image in (benchmark_image, train_image, train_image_2):
        _mark_training_ready(client, project_id, image)

    material = app_module.MaterialRepository(
        app_module.project_dir(project_id)
    ).get(benchmark_image["id"])
    annotation = app_module.AnnotationRepository(
        app_module.project_dir(project_id)
    ).get(benchmark_image["id"])
    snapshot_id = "a" * 64
    snapshot = {
        "schema_version": 3,
        "snapshot_id": snapshot_id,
        "test_image_ids": [benchmark_image["id"]],
        "label_schema": [{"class_id": 0, "code": "fire"}],
        "images": [{
            "image_id": benchmark_image["id"],
            "role": "test",
            "content_sha256": material["content_sha256"],
            "annotation_hash": annotation["content_digest"],
            "annotation_state": annotation["annotation_state"],
        }],
    }
    snapshot_dir = app_module.project_dir(project_id) / "snapshots"
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    app_module.atomic_write_json(snapshot_dir / f"{snapshot_id}.json", snapshot)
    snapshot_scope = build_evaluation_benchmark_scope(snapshot)
    scope_id = "b" * 64
    scope = {
        **snapshot_scope,
        "scope_id": scope_id,
        "binding_level": "bundle_verified",
        "evaluation_input_digest": "c" * 64,
        "training_input_policy": "ultralytics_jpeg_repair_v1",
    }

    algorithm = client.post(
        f"/api/v12/projects/{project_id}/algorithms",
        json={"name": "固定评测基准训练", "algorithm_type": "yolo_ultralytics"},
    ).json()["algorithm"]
    rows = app_module.list_algorithms_internal(project_id)
    target = next(row for row in rows if row["id"] == algorithm["id"])
    benchmark_model = app_module.project_dir(project_id) / "benchmark-v1.pt"
    benchmark_model.write_bytes(b"verified-benchmark-base")
    target["current_version_id"] = "benchmark-v1"
    target["versions"] = [{
        "id": "benchmark-v1",
        "version_name": "benchmark-v1",
        # A real finalized version always carries an orderable identity; the
        # admission resolver refuses a version whose order is unknown.
        "version_no": "1",
        "snapshot_id": snapshot_id,
        "training_status": "SUCCEEDED",
        "artifact_verified": True,
        "trainable": True,
        "framework": "ultralytics",
        "stored_path": str(benchmark_model),
        "label_schema": [
            {"code": "fire", "class_id": 0, "canonical_project_class_id": 0}
        ],
        "evaluation": {
            "status": "succeeded",
            "snapshot_id": snapshot_id,
            "benchmark_scope": scope,
        },
    }]
    save_algorithms(app_module.algorithms_file(project_id), rows)

    read_catalog = app_module.list_algorithms_internal

    def read_only_requested_algorithm(requested_project, *, algorithm_id=None, summary_only=False):
        assert requested_project == project_id
        assert algorithm_id == algorithm['id']
        return read_catalog(requested_project, algorithm_id=algorithm_id, summary_only=summary_only)

    with monkeypatch.context() as scoped:
        scoped.setattr(app_module, 'list_algorithms_internal', read_only_requested_algorithm)
        availability = client.get(
            f"/api/v12/projects/{project_id}/algorithms/{algorithm['id']}/benchmark-reuse"
        )
    assert availability.status_code == 200
    assert availability.json()["available"] is True
    assert availability.json()["test_image_count"] == 1
    assert "test_image_ids" not in availability.json()

    request = {
        "framework": "ultralytics",
        "algorithm_asset_id": algorithm["id"],
        "model": "yolo11n.pt",
        "train_labels": ["fire"],
        "split_mode": "random_test_from_training_pool",
        "train_image_ids": [benchmark_image["id"], train_image["id"], train_image_2["id"]],
        "validation_percent": 20,
        "experiment_percent": 20,
        "benchmark_source_version_id": "benchmark-v1",
        "benchmark_scope_id": scope_id,
    }
    if review_case != "none":
        duplicate = _upload_training_ready(client, project_id, "benchmark-duplicate.jpg", (61, 91, 121))
        source = benchmark_image if review_case in {"exclude_reserved", "exclude_test"} else train_image
        app_module.material_store(project_id).patch({duplicate["id"]: {
            "content_sha256": app_module.material_store(project_id).get(source["id"])["content_sha256"],
        }})
        app_module.AnnotationRepository(app_module.project_dir(project_id)).upsert_many([{
            "image_id": duplicate["id"], "annotation_state": "annotated", "annotation_scope": ["fire"],
            "boxes": [{"label": "fire", "class_id": 0, "x1": 20, "y1": 10, "x2": 80, "y2": 80}],
        }])
        original_train = [train_image["id"], train_image_2["id"], duplicate["id"]]
        original_test = []
        if review_case in {"reserved", "exclude_reserved", "exclude_test"}:
            original_train.insert(0, benchmark_image["id"])
        if review_case == "cross_role":
            original_train.remove(duplicate["id"])
            original_test = [duplicate["id"]]
        if review_case == "spoofed_test":
            # Knowing a Test identity must not let a client claim that the
            # server already resolved its original review against Benchmark.
            original_test = [benchmark_image["id"]]
        excluded_id = benchmark_image["id"] if review_case == "exclude_test" else duplicate["id"]
        request.update({
            "train_image_ids": [value for value in original_train if value != excluded_id],
            "test_image_ids": [],
            "duplicate_review": {
                "original_train_image_ids": original_train,
                "original_test_image_ids": original_test,
                "excluded_image_ids": [excluded_id],
                "material_revision": app_module.material_store(project_id).current_revision(),
                "annotation_revision": app_module.AnnotationRepository(app_module.project_dir(project_id)).current_revision(),
            },
        })
        if review_case == "stale_review":
            request["duplicate_review"]["annotation_revision"] -= 1
        if review_case == "stale_expected":
            request.update({
                "expected_material_revision": request["duplicate_review"]["material_revision"] - 1,
                "expected_annotation_revision": request["duplicate_review"]["annotation_revision"],
            })
    invalid_review = review_case not in {"none", "plain", "reserved"}
    preflight = client.post(
        f"/api/v62/projects/{project_id}/training-materials/compatibility", json=request,
    )
    if not invalid_review:
        assert preflight.status_code == 200, preflight.text
        assert preflight.json()["compatible"] is True
        assert benchmark_image["id"] not in preflight.text
    response = client.post(f"/api/v12/projects/{project_id}/train/start", json=request)
    if invalid_review:
        assert preflight.status_code == 422, preflight.text
        assert response.status_code == 409, response.text
        if review_case == "cross_role":
            assert "content hash leakage" in preflight.text
        if review_case in {"stale_review", "stale_expected"}:
            assert "revision changed" in preflight.text
        # Worker re-runs the real frozen Benchmark resolver and must reject
        # these reviews even if a caller bypasses final API admission.
        from platform_core.remote_training_tasks import TrainingPrepareHandler
        target = SimpleNamespace(task_id=f"invalid-benchmark-{review_case}", project_id=project_id, payload_ref="payload.json", attempt=0)
        with pytest.raises(ValueError):
            TrainingPrepareHandler(app_module.DATA_DIR)._freeze_request_contract(
                SimpleNamespace(artifacts=app_module.shared_task_artifacts()), target, request,
            )
        assert not app_module.shared_task_artifacts().artifact_path(target.task_id, "input-freeze.json").exists()
        assert benchmark_image["id"] not in preflight.text
        assert benchmark_image["id"] not in response.text
        return
    assert response.status_code == 202, response.text
    assert benchmark_image["id"] not in response.text
    task_id = response.json()["task"]["id"]
    payload = _freeze_admitted_training(app_module, task_id)
    assert payload["split_mode"] == "independent_test_set"
    assert payload["train_image_ids"] == [train_image["id"], train_image_2["id"]]
    assert payload["test_image_ids"] == [benchmark_image["id"]]
    assert payload["benchmark_reuse"]["source_version_id"] == "benchmark-v1"
    assert payload["benchmark_reuse"]["scope_id"] == scope_id
    assert payload["benchmark_reuse"]["test_image_count"] == 1
    includes_reserved = review_case in {"none", "reserved"}
    assert payload["benchmark_reuse"]["selected_training_candidate_count"] == (3 if includes_reserved else 2)
    assert payload["benchmark_reuse"]["reserved_training_candidate_count"] == int(includes_reserved)
    assert payload["benchmark_reuse"]["effective_training_candidate_count"] == 2
    if review_case != "none":
        frozen = app_module.shared_task_artifacts().read_json(task_id,_frozen_input_ref(app_module,task_id))
        assert frozen["duplicate_review"]["excluded_image_ids"] == [duplicate["id"]]
        assert frozen["duplicate_review"]["original_test_image_ids"] == [benchmark_image["id"]]
        assert frozen["duplicate_review"]["material_revision"] == request["duplicate_review"]["material_revision"]
        assert frozen["duplicate_review"]["annotation_revision"] == request["duplicate_review"]["annotation_revision"]
        assert payload["admission_request"]["duplicate_review"] == request["duplicate_review"]
        assert app_module.material_store(project_id).get(duplicate["id"]) is not None


def test_reusable_benchmark_rejects_stale_observed_scope_at_admission(
    client, seeded_project,
):
    import app as app_module

    project_id, seed_image = seeded_project
    first = _mark_training_ready(client, project_id, seed_image)
    second = _upload_training_ready(client, project_id, "stale-scope-two.jpg", (41, 61, 83))
    third = _upload_training_ready(client, project_id, "stale-scope-three.jpg", (101, 121, 143))
    algorithm = client.post(
        f"/api/v12/projects/{project_id}/algorithms",
        json={"name": "过期评测基准", "algorithm_type": "yolo_ultralytics"},
    ).json()["algorithm"]
    response = client.post(
        f"/api/v12/projects/{project_id}/train/start",
        json={
            "framework": "ultralytics",
            "algorithm_asset_id": algorithm["id"],
            "train_labels": ["fire"],
            "split_mode": "random_test_from_training_pool",
            "train_image_ids": [first["id"], second["id"], third["id"]],
            "validation_percent": 20,
            "experiment_percent": 20,
            "benchmark_source_version_id": "version-old",
            "benchmark_scope_id": "d" * 64,
        },
    )
    assert response.status_code == 409, response.text
    assert "当前版本已变化" in response.text



def test_rockchip_auto_conversion_uses_single_detected_supported_chip(tmp_path, monkeypatch):
    import app as app_module

    from platform_core.model_artifacts import ModelArtifactRepository
    monkeypatch.setattr(app_module, "DATA_DIR", tmp_path)
    ModelArtifactRepository(tmp_path).save_conversion_catalog({
        "vendors": [{"id": "local-rk", "name": "Rockchip", "template_id": "rknn", "enabled": True}],
        "chips": [{"id": "local-"+code, "vendor_id": "local-rk", "name": code.upper(), "code": code, "sdk_code": code,
                   "constraint_id": "rknn-verified", "enabled": True} for code in ['rk3568']],
    }, expected_revision=0)
    monkeypatch.setattr(app_module, "_deploy_resource_runtime", lambda r: r)
    monkeypatch.setattr(app_module, "_detect_local_deploy_resource", lambda r: {**r, "kind": "rockchip", "supported_precisions": ["fp16", "int8"]})

    created = []

    monkeypatch.setattr(app_module, "_v48_quality_reached", lambda _job: True)
    monkeypatch.setattr(
        app_module,
        "_builtin_deploy_resources",
        lambda: [{
            "id": "rk-agent",
            "name": "RKNN Agent",
            "status": "ready",
            "targets": ["rockchip"],
            "supported_chips": ["rk3568"],
            "version": "2.3.2",
        }],
    )
    monkeypatch.setattr(app_module, "_load_saved_deploy_resources", lambda: [])
    monkeypatch.setattr(
        ConversionManagementService,
        "v39_create_deploy_job",
        staticmethod(lambda project_id, payload: created.append((project_id, payload)) or {"job": {"id": "convert-rk3568"}}),
    )

    result = app_module._v48_auto_convert_version(
        "p1",
        "a1",
        {"id": "v1", "stored_path": "/models/best.pt"},
        {"imgsz": 640, "auto_convert_targets": ["rockchip"]},
    )

    assert not result["errors"]
    assert result["jobs"][0]["job_id"] == "convert-rk3568"
    assert len(created) == 1
    assert created[0][1].params["chip"] == "rk3568"
    assert created[0][1].params["local_chip_id"] == "local-rk3568"
    assert created[0][1].params["precision"] == "fp16"


def test_rockchip_auto_conversion_fails_closed_when_chip_is_ambiguous(tmp_path, monkeypatch):
    import app as app_module

    from platform_core.model_artifacts import ModelArtifactRepository
    monkeypatch.setattr(app_module, "DATA_DIR", tmp_path)
    ModelArtifactRepository(tmp_path).save_conversion_catalog({
        "vendors": [{"id": "local-rk", "name": "Rockchip", "template_id": "rknn", "enabled": True}],
        "chips": [{"id": "local-"+code, "vendor_id": "local-rk", "name": code.upper(), "code": code, "sdk_code": code,
                   "constraint_id": "rknn-verified", "enabled": True} for code in ['rk3568', 'rk3576']],
    }, expected_revision=0)
    monkeypatch.setattr(app_module, "_deploy_resource_runtime", lambda r: r)
    monkeypatch.setattr(app_module, "_detect_local_deploy_resource", lambda r: {**r, "kind": "rockchip", "supported_precisions": ["fp16", "int8"]})

    created = []

    monkeypatch.setattr(app_module, "_v48_quality_reached", lambda _job: True)
    monkeypatch.setattr(
        app_module,
        "_builtin_deploy_resources",
        lambda: [{
            "id": "rk-agent",
            "name": "RKNN Agent",
            "status": "ready",
            "targets": ["rockchip"],
            "supported_chips": ["rk3568", "rk3576", "rk3588"],
            "version": "2.3.2",
            "chip_capabilities": {
                "rk3568": {"precisions": ["fp16"]},
                "rk3576": {"precisions": ["fp16"]},
            },
        }],
    )
    monkeypatch.setattr(app_module, "_load_saved_deploy_resources", lambda: [])
    monkeypatch.setattr(
        ConversionManagementService,
        "v39_create_deploy_job",
        staticmethod(lambda project_id, payload: created.append((project_id, payload)) or {"job": {"id": "should-not-run"}}),
    )

    result = app_module._v48_auto_convert_version(
        "p1",
        "a1",
        {"id": "v1", "stored_path": "/models/best.pt"},
        {"imgsz": 640, "auto_convert_targets": ["rockchip"]},
    )

    assert created == []
    assert result["jobs"] == []
    assert len(result["errors"]) == 1
    assert "RK3568" in result["errors"][0]["message"]
    assert "RK3576" in result["errors"][0]["message"]
    assert "RK3588" not in result["errors"][0]["message"]


def test_rockchip_auto_conversion_fails_closed_when_multichip_resource_has_no_per_chip_matrix(tmp_path, monkeypatch):
    import app as app_module

    from platform_core.model_artifacts import ModelArtifactRepository
    monkeypatch.setattr(app_module, "DATA_DIR", tmp_path)
    ModelArtifactRepository(tmp_path).save_conversion_catalog({
        "vendors": [{"id": "local-rk", "name": "Rockchip", "template_id": "rknn", "enabled": True}],
        "chips": [{"id": "local-"+code, "vendor_id": "local-rk", "name": code.upper(), "code": code, "sdk_code": code,
                   "constraint_id": "rknn-verified", "enabled": True} for code in ['rk3568', 'rk3576']],
    }, expected_revision=0)
    monkeypatch.setattr(app_module, "_deploy_resource_runtime", lambda r: r)
    monkeypatch.setattr(app_module, "_detect_local_deploy_resource", lambda r: {**r, "kind": "rockchip", "supported_precisions": ["fp16", "int8"]})
    created = []
    monkeypatch.setattr(app_module, "_v48_quality_reached", lambda _job: True)
    monkeypatch.setattr(app_module, "_builtin_deploy_resources", lambda: [{
        "id": "rk-agent", "name": "RKNN Agent", "status": "ready", "targets": ["rockchip"],
        "supported_chips": ["rk3568", "rk3576"], "supported_precisions": ["fp16", "int8"],
    }])
    monkeypatch.setattr(app_module, "_load_saved_deploy_resources", lambda: [])
    monkeypatch.setattr(ConversionManagementService, "v39_create_deploy_job",
                        staticmethod(lambda project_id, payload: created.append((project_id, payload)) or {"job": {"id": "should-not-run"}}))
    result = app_module._v48_auto_convert_version(
        "p1", "a1", {"id": "v1", "stored_path": "/models/best.pt"},
        {"imgsz": 640, "auto_convert_targets": ["rockchip"]},
    )
    assert created == [] and result["jobs"] == [] and len(result["errors"]) == 1
    assert "当前候选：无" in result["errors"][0]["message"]


def test_training_truth_validation_keeps_material_reads_batched():
    import inspect
    import app as app_module
    from platform_core.training_setup_api import resolve_training_reusable_benchmark

    for function, project_path in (
        (resolve_training_reusable_benchmark, "project"),
        (app_module._training_supplement_candidate_set, "project_dir(project_id)"),
    ):
        source = inspect.getsource(function)
        assert "materials.get_many(" in source
        assert "materials.get(" not in source
        assert f"AnnotationRepository({project_path}).get_many(" in source


def test_explicit_training_rejects_cleaned_unannotated_selection_before_snapshot(
    client, seeded_project
):
    import app as app_module
    from platform_core.material_repository import MaterialRepository

    project_id, _ = seeded_project
    colors = ["red", "green", "blue", "yellow", "purple", "orange"]
    formal = []
    for index, color in enumerate(colors):
        uploaded = client.post(
            f"/api/projects/{project_id}/images",
            files=[("files", (f"formal-{index}.jpg", _image_bytes(color), "image/jpeg"))],
            data={"dataset_id": "default"},
        ).json()["uploaded"][0]
        formal.append(_mark_training_ready(client, project_id, uploaded))

    pending = client.post(
        f"/api/projects/{project_id}/images",
        files=[("files", ("pending-cleaned.jpg", _image_bytes("gray"), "image/jpeg"))],
        data={"dataset_id": "default"},
    ).json()["uploaded"][0]
    MaterialRepository(app_module.project_dir(project_id)).patch({
        pending["id"]: {
            "processing_status": "processed",
            "cleaned_at": "2026-09-28T00:00:00+00:00",
        }
    })

    algorithm = client.post(
        f"/api/v12/projects/{project_id}/algorithms",
        json={"name": "待标注候选训练", "algorithm_type": "yolo_ultralytics"},
    ).json()["algorithm"]
    selected_ids = [row["id"] for row in formal] + [pending["id"]]

    response = client.post(
        f"/api/v12/projects/{project_id}/train/start",
        json={
            "framework": "ultralytics",
            "algorithm_asset_id": algorithm["id"],
            "model": "yolo11n.pt",
            "train_labels": ["fire"],
            "split_mode": "random_test_from_training_pool",
            "train_image_ids": selected_ids,
            "test_image_ids": [],
            "experiment_percent": 20,
            "validation_percent": 20,
            "device": "cpu",
        },
    )

    assert response.status_code == 409, response.text
    detail = json.loads(response.json()["detail"])
    assert detail["code"] == "TRAINING_MATERIAL_SCOPE_INCOMPATIBLE"
    pending_issue = next(
        item for item in detail["items"] if item["image_id"] == pending["id"]
    )
    assert pending_issue["issue_type"] == "missing_annotation"
    assert pending_issue["missing_label_codes"] == ["fire"]


@pytest.mark.parametrize("response_lost", [False, True])
def test_iteration_training_admission_hands_off_to_real_task_reference(client, seeded_project, monkeypatch, response_lost):
    import app as platform
    from platform_core import version_retirement_store
    from platform_core.algorithm_repository import open_algorithm_repository, open_retirement_mutation_store

    project_id, payload = _training_create_replay_fixture(client, seeded_project)
    algorithm_id = payload["algorithm_asset_id"]
    path = platform.algorithms_file(project_id)
    catalog = open_algorithm_repository(path)
    model = platform.project_dir(project_id) / "iteration-base.pt"
    model.write_bytes(b"iteration-base")
    catalog.attach_version(algorithm_id, {
        "id": "base-v1", "version_name": "base-v1", "version_no": "1.0.0",
        "training_status": "SUCCEEDED", "artifact_verified": True, "trainable": True,
        "stored_path": str(model), "framework": "ultralytics", "train_labels": ["fire"],
        "label_schema": [{"code": "fire", "name": "fire", "class_id": 0}],
    })
    retirement, scope = open_retirement_mutation_store(path)
    artifacts = platform.shared_task_artifacts()
    original = artifacts.prepare_payload_publication

    def prepare(identity, body):
        if identity.task_id == payload["task_id"]:
            row, = retirement.reservation_list(**scope, algorithm_id=algorithm_id, unresolved_only=True)
            assert row["state"] == "ACTIVE"
            assert platform.shared_task_repository().get(identity.task_id) is None
        return original(identity, body)

    monkeypatch.setattr(artifacts, "prepare_payload_publication", prepare)
    stamp = "2026-12-02T00:00:00+00:00"
    monkeypatch.setattr(version_retirement_store, "utc_now", lambda: stamp)
    if response_lost:
        tasks = platform.shared_task_repository()
        create = tasks.create

        def create_and_lose_response(record):
            persisted = create(record)
            if record.task_id == payload["task_id"]:
                raise RuntimeError("isolated parent commit response lost")
            return persisted

        monkeypatch.setattr(tasks, "create", create_and_lose_response)
        with pytest.raises(RuntimeError, match="isolated parent commit response lost"):
            client.post(f"/api/v12/projects/{project_id}/train/start", json=payload)
        assert tasks.get(payload["task_id"]) is not None
        row, = retirement.reservation_list(**scope, algorithm_id=algorithm_id, unresolved_only=True)
        assert row["state"] == "ACTIVE"
        stamp = "2026-12-02T00:06:00+00:00"
    response = client.post(f"/api/v12/projects/{project_id}/train/start", json=payload)
    assert response.status_code == 202, response.text
    if response_lost:
        assert response.json()["idempotent"] is True
    assert not retirement.reservation_list(**scope, algorithm_id=algorithm_id, unresolved_only=True)
    algorithm = catalog.read_one(algorithm_id)
    version = next(row for row in algorithm["versions"] if row["id"] == "base-v1")
    refs = platform._algorithm_catalog_service()._algorithm_version_active_references(project_id, algorithm, version)
    assert any(ref["kind"] == "TRAINING" and ref["id"] == payload["task_id"] for ref in refs)
    assert any(ref["kind"] == "TRAINING_PREPARE" and ref["id"] == f"trainprep_{payload['task_id']}" for ref in refs)
    replay = client.post(f"/api/v12/projects/{project_id}/train/start", json=payload)
    assert replay.status_code == 202 and replay.json()["idempotent"] is True, replay.text


def _training_create_replay_fixture(client, seeded_project):
    """One real project and an admitted material selection; no training worker is started."""
    project_id, first = seeded_project
    train_a = _mark_training_ready(client, project_id, first)
    train_b = _upload_training_ready(client, project_id, "idempotent-b.jpg", (33, 74, 110))
    test_a = _upload_training_ready(client, project_id, "idempotent-test.jpg", (90, 41, 77))
    algorithm = client.post(
        f"/api/v12/projects/{project_id}/algorithms",
        json={"name": "训练创建并发保护", "algorithm_type": "yolo_ultralytics"},
    ).json()["algorithm"]
    return project_id, {
        "task_id": "train_" + hashlib.sha256(project_id.encode()).hexdigest()[:24],
        "framework": "ultralytics",
        "algorithm_asset_id": algorithm["id"],
        "model": "yolo11n.pt",
        "train_labels": ["fire"],
        "split_mode": "independent_test_set",
        "train_image_ids": [train_a["id"], train_b["id"]],
        "test_image_ids": [test_a["id"]],
        "validation_percent": 20,
        "experiment_percent": None,
        "queue_priority": 7,
    }


@pytest.mark.parametrize("cross_role", [False, True])
def test_duplicate_original_gt_conflict_is_rejected_before_task_or_payload_creation(client, seeded_project, cross_role):
    from platform_core.annotation_repository import AnnotationRepository
    from platform_core.task_runtime import TaskKind
    import app as platform
    project_id, payload = _training_create_replay_fixture(client, seeded_project)
    a = payload["train_image_ids"][0]
    b = payload["test_image_ids"][0] if cross_role else payload["train_image_ids"][1]
    sha = platform.material_store(project_id).get(a)["content_sha256"]
    platform.material_store(project_id).patch({b: {"content_sha256": sha}})
    AnnotationRepository(platform.project_dir(project_id)).upsert_many([{
        "image_id": b, "annotation_state": "annotated", "annotation_scope": ["fire"],
        "boxes": [{"label": "fire", "x1": 20, "y1": 10, "x2": 80, "y2": 80}],
    }])
    before = len(platform.shared_task_repository().list(project_id=project_id, kinds=(TaskKind.TRAINING,), limit=100).items)
    response = client.post(f"/api/v12/projects/{project_id}/train/start", json=payload)
    assert response.status_code == 409, response.text
    detail = json.loads(response.json()["detail"])
    assert detail["code"] == ("CONTENT_HASH_LEAKAGE" if cross_role else "DUPLICATE_ANNOTATION_CONFLICT")
    assert response.json()["code"] == detail["code"]
    assert {item["image_id"] for item in detail["items"] if item["issue_type"] in {
        "content_hash_leakage", "duplicate_annotation_conflict"}} == {a, b}
    assert platform.shared_task_repository().get(payload["task_id"]) is None
    assert not platform.shared_task_artifacts().artifact_path(payload["task_id"], "payload.json").exists()
    assert before == len(platform.shared_task_repository().list(project_id=project_id, kinds=(TaskKind.TRAINING,), limit=100).items)


def test_training_final_admission_rejects_stale_preflight_revision_before_task_creation(client, seeded_project):
    import app as platform
    project_id, payload = _training_create_replay_fixture(client, seeded_project)
    response = client.post(f"/api/v12/projects/{project_id}/train/start", json={**payload,
        "expected_material_revision": 0, "expected_annotation_revision": 0})
    assert response.status_code == 409, response.text
    assert "revision" in response.json()["detail"]
    assert platform.shared_task_repository().get(payload["task_id"]) is None


def test_training_rejects_leakage_before_unannotated_test_eligibility(client, seeded_project):
    from platform_core.annotation_repository import AnnotationRepository
    import app as platform
    project_id, payload = _training_create_replay_fixture(client, seeded_project)
    train = payload["train_image_ids"][0]
    test = payload["test_image_ids"][0]
    platform.material_store(project_id).patch({test: {"content_sha256": platform.material_store(project_id).get(train)["content_sha256"]}})
    AnnotationRepository(platform.project_dir(project_id)).upsert_many([
        {"image_id": test, "annotation_state": "unannotated", "annotation_scope": [], "boxes": []},
    ])
    response = client.post(f"/api/v12/projects/{project_id}/train/start", json=payload)
    assert response.status_code == 409, response.text
    detail = json.loads(response.json()["detail"])
    assert detail["code"] == "CONTENT_HASH_LEAKAGE"
    assert {item["image_id"] for item in detail["items"]} == {train, test}
    assert platform.shared_task_repository().get(payload["task_id"]) is None
    assert not platform.shared_task_artifacts().artifact_path(payload["task_id"], "payload.json").exists()


def test_concurrent_same_training_id_does_not_overwrite_winner_immutable_payload(
    client, seeded_project,
):
    from concurrent.futures import ThreadPoolExecutor
    import time
    import app as app_module

    project_id, request = _training_create_replay_fixture(client, seeded_project)
    url = f"/api/v12/projects/{project_id}/train/start"
    different = {**request, "queue_priority": 8}
    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(client.post, url, json=request)
        deadline = time.time() + 30
        while (time.time() < deadline
               and app_module.shared_task_repository().get(request["task_id"]) is None):
            time.sleep(0.05)
        second = executor.submit(client.post, url, json=different)
        accepted = first.result(timeout=60)
        conflicting = second.result(timeout=60)

    assert accepted.status_code == 202, accepted.text
    assert conflicting.status_code == 409, conflicting.text
    stored = app_module.shared_task_artifacts().read_json(request["task_id"], app_module.shared_task_repository().get(request["task_id"]).payload_ref)
    assert stored["queue_priority"] == 7
    assert stored["admission_request"]["queue_priority"] == 7
    assert stored["training_prepare_task_id"] == f"trainprep_{request['task_id']}"
    parent = app_module.shared_task_repository().get(request["task_id"])
    assert parent.priority == 7
    assert app_module.shared_task_repository().get(stored["training_prepare_task_id"]) is not None
    repeated = client.post(url, json=request)
    assert repeated.status_code == 202, repeated.text
    assert repeated.json()["idempotent"] is True
    assert app_module.shared_task_repository().get(request["task_id"]).priority == 7


def test_training_prepare_child_creation_failure_recovers_with_same_task_id(
    client, seeded_project, monkeypatch,
):
    from platform_core.task_runtime import TaskKind, TaskStatus
    import app as app_module

    project_id, request = _training_create_replay_fixture(client, seeded_project)
    original_child = app_module._ensure_training_prepare_child
    failed_once = {"value": False}

    def fail_child_once(*args, **kwargs):
        if not failed_once["value"]:
            failed_once["value"] = True
            raise RuntimeError("injected child SQLite failure")
        return original_child(*args, **kwargs)

    monkeypatch.setattr(app_module, "_ensure_training_prepare_child", fail_child_once)
    with pytest.raises(RuntimeError, match="injected child SQLite failure"):
        app_module.v12_start_train(project_id, app_module.TrainReq(**request))
    assert failed_once["value"]
    parent = app_module.shared_task_repository().get(request["task_id"])
    assert parent.status is TaskStatus.BLOCKED_BY_ENVIRONMENT
    assert parent.stage == "training_input_preparation_failed"
    assert app_module.shared_task_repository().get(f"trainprep_{request['task_id']}") is None
    before = app_module.shared_task_artifacts().read_json(request["task_id"], app_module.shared_task_repository().get(request["task_id"]).payload_ref)
    assert (app_module.project_dir(project_id) / "jobs" / request["task_id"] / "job.json").is_file()

    monkeypatch.setattr(app_module, "_ensure_training_prepare_child", original_child)
    response = client.post(f"/api/v12/projects/{project_id}/train/start", json=request)
    assert response.status_code == 202, response.text
    assert response.json()["idempotent"] is True
    parent = app_module.shared_task_repository().get(request["task_id"])
    child = app_module.shared_task_repository().get(f"trainprep_{request['task_id']}")
    assert parent.status is TaskStatus.QUEUED
    assert child.kind is TaskKind.TRAINING_PREPARE
    assert child.status is TaskStatus.QUEUED
    assert app_module.shared_task_artifacts().read_json(request["task_id"], app_module.shared_task_repository().get(request["task_id"]).payload_ref) == before
    assert app_module.shared_task_artifacts().read_json(child.task_id, app_module.shared_task_repository().get(child.task_id).payload_ref) == {
        "schema_version": 2,
        "training_task_id": request["task_id"],
        "project_id": project_id,
    }
    mismatched = client.post(
        f"/api/v12/projects/{project_id}/train/start",
        json={**request, "queue_priority": 5},
    )
    assert mismatched.status_code == 409


def test_training_parent_insert_crash_recovers_missing_job_and_prepare_child(
    client, seeded_project, monkeypatch,
):
    from platform_core.task_runtime import TaskStatus
    import app as app_module

    project_id, request = _training_create_replay_fixture(client, seeded_project)
    original_job = app_module._ensure_training_create_job

    def crash_after_parent_insert(*args, **kwargs):
        raise SystemExit("injected crash after parent INSERT")

    monkeypatch.setattr(app_module, "_ensure_training_create_job", crash_after_parent_insert)
    with pytest.raises(SystemExit, match="injected crash"):
        app_module.v12_start_train(project_id, app_module.TrainReq(**request))
    parent = app_module.shared_task_repository().get(request["task_id"])
    assert parent.status is TaskStatus.QUEUED
    assert app_module.shared_task_repository().get(f"trainprep_{request['task_id']}") is None
    job_path = app_module.project_dir(project_id) / "jobs" / request["task_id"] / "job.json"
    assert not job_path.is_file()
    frozen = app_module.shared_task_artifacts().read_json(request["task_id"], app_module.shared_task_repository().get(request["task_id"]).payload_ref)

    monkeypatch.setattr(app_module, "_ensure_training_create_job", original_job)
    replay = client.post(f"/api/v12/projects/{project_id}/train/start", json=request)
    assert replay.status_code == 202, replay.text
    assert replay.json()["idempotent"] is True
    assert job_path.is_file()
    assert app_module.shared_task_repository().get(f"trainprep_{request['task_id']}").status is TaskStatus.QUEUED
    assert app_module.shared_task_artifacts().read_json(request["task_id"], app_module.shared_task_repository().get(request["task_id"]).payload_ref) == frozen


def test_training_create_lock_timeout_has_uncertain_machine_code(client, seeded_project, monkeypatch):
    import app as platform
    from filelock import Timeout
    project_id, payload = _training_create_replay_fixture(client, seeded_project)
    class BusyLock:
        def __init__(self,*args,**kwargs): pass
        def __enter__(self): raise Timeout('isolated-create-lock')
        def __exit__(self,*args): pass
    monkeypatch.setattr(platform,'FileLock',BusyLock)
    monkeypatch.setattr(conversion_management_owner, 'FileLock', platform.FileLock)
    response=client.post(f'/api/v12/projects/{project_id}/train/start',json=payload)
    assert response.status_code==409
    assert response.json()['code']=='TRAINING_CREATE_IN_PROGRESS'
    assert platform.shared_task_repository().get(payload['task_id']) is None


def test_training_missing_mother_model_returns_stable_code_without_task(client, seeded_project):
    import app as platform
    project_id, payload = _training_create_replay_fixture(client, seeded_project)
    payload['model']='definitely-unprepared-training-model.pt'
    response=client.post(f'/api/v12/projects/{project_id}/train/start',json=payload)
    assert response.status_code==409,response.text
    assert response.json()['code']=='TRAINING_MOTHER_MODEL_UNAVAILABLE'
    assert platform.shared_task_repository().get(payload['task_id']) is None


def test_robustness_global_policy_api_cas_and_validation(client):
    import app as platform
    request=platform.TrainReq(robustness_policy={'mode':'enabled','source':'global','global_revision':'forged'})
    assert request.robustness_policy=={'mode':'enabled'}
    current=client.get('/api/v62/training/robustness-policy').json()
    assert current['revision']=='0' and current['policy']['enabled'] is False
    body={'mode':'enabled','selection':{'mode':'count','count':1},'copies':2,'presets':['bt709_limited'],'seed':42}
    saved=client.put('/api/v62/training/robustness-policy',json={'policy':body,'expected_revision':'0'})
    assert saved.status_code==200, saved.text
    assert saved.json()['policy']['enabled'] is True
    assert client.put('/api/v62/training/robustness-policy',json={'policy':body,'expected_revision':'0'}).status_code==409
    assert client.put('/api/v62/training/robustness-policy',json={'policy':{**body,'copies':4},'expected_revision':saved.json()['revision']}).status_code==422


def test_training_task_freezes_global_robustness_before_queue_and_replay(client,seeded_project):
    import app as platform
    from platform_core.training_robustness import read_global_policy,save_global_policy
    project_id,first=seeded_project
    images=[_mark_training_ready(client,project_id,first),
            _upload_training_ready(client,project_id,'robust-two.jpg',(31,47,63)),
            _upload_training_ready(client,project_id,'robust-three.jpg',(79,97,113))]
    algorithm=client.post(f'/api/v12/projects/{project_id}/algorithms',json={'name':'robust-freeze','algorithm_type':'yolo_ultralytics'}).json()['algorithm']
    original=read_global_policy(platform.DATA_DIR)
    enabled=save_global_policy(platform.DATA_DIR,{'mode':'enabled','selection':{'mode':'ratio','ratio':100},'copies':1,'presets':['bt601_limited'],'seed':17},original['revision'])
    request={'task_id':platform._new_training_task_id(),'framework':'ultralytics','algorithm_asset_id':algorithm['id'],'model':'yolo11n.pt',
      'split_mode':'random_test_from_training_pool','train_image_ids':[row['id'] for row in images],'test_image_ids':[],
      'experiment_percent':20,'validation_percent':20,'train_labels':['fire'],'history_policy':'new_for_algorithm','robustness_policy':{'mode':'inherit'}}
    try:
        response=client.post(f'/api/v12/projects/{project_id}/train/start',json=request)
        assert response.status_code==202,response.text
        task=response.json()['task'];task_id=task.get('id') or task['task_id']
        payload=platform.shared_task_artifacts().read_json(task_id, platform.shared_task_repository().get(task_id).payload_ref)
        assert payload['robustness_policy']['global_revision']==enabled['revision']
        assert payload['robustness_policy']['enabled'] is True
        save_global_policy(platform.DATA_DIR,{'mode':'disabled'},enabled['revision'])
        replay=client.post(f'/api/v12/projects/{project_id}/train/start',json=request)
        assert replay.status_code==202,replay.text
        frozen_payload=_freeze_admitted_training(platform,task_id)
        frozen=platform.shared_task_artifacts().read_json(task_id,_frozen_input_ref(platform,task_id))
        assert frozen['robustness_policy']['enabled'] is True
        assert frozen['robustness_policy']['global_revision']==enabled['revision']
        assert frozen_payload['history_admission']['policy']=='new_for_algorithm'
    finally:
        now=read_global_policy(platform.DATA_DIR)
        save_global_policy(platform.DATA_DIR,original['policy'],now['revision'])


def test_frozen_selection_replay_survives_revision_change(client,seeded_project):
    import app as platform
    from platform_core.training_selection_reference import freeze_selection,selection_context
    project_id,payload=_training_create_replay_fixture(client,seeded_project)
    parsed=platform.TrainReq(**payload)
    context=selection_context(platform.DATA_DIR,project_id,parsed.model_dump())
    reference=freeze_selection(platform.DATA_DIR,context,payload['train_image_ids'])
    request={**payload,'train_image_ids':[],'train_selection_ref':reference['selection_ref']}
    first=client.post(f'/api/v12/projects/{project_id}/train/start',json=request)
    assert first.status_code==202,first.text
    platform.material_store(project_id).patch({payload['train_image_ids'][0]:{'filename':'changed-after-create.jpg'}})
    replay=client.post(f'/api/v12/projects/{project_id}/train/start',json=request)
    assert replay.status_code==202 and replay.json()['idempotent'] is True,replay.text
    changed=client.post(f'/api/v12/projects/{project_id}/train/start',json={**request,'epochs':3})
    assert changed.status_code==409,changed.text


def test_pending_review_material_cannot_start_training(client, seeded_project):
    import app as platform

    project_id, payload = _training_create_replay_fixture(client, seeded_project)
    pending_id = payload["train_image_ids"][0]
    platform.material_store(project_id).patch({
        pending_id: {"content_sha256": "f" * 64},
    })
    response = client.post(
        f"/api/v12/projects/{project_id}/train/start", json=payload,
    )
    assert response.status_code != 202, response.text
    text = response.text
    assert "审核" in text or "pending" in text.lower() or "变化" in text, text


def test_frozen_selection_start_reaches_real_prepare_freeze(client, seeded_project):
    import app as platform
    from types import SimpleNamespace
    from platform_core.remote_training_tasks import RemoteTrainingPrepareHandler
    from platform_core.training_selection_reference import (
        freeze_selection, read_selection, selection_context,
    )

    project_id, payload = _training_create_replay_fixture(client, seeded_project)
    parsed = platform.TrainReq(**payload)
    context = selection_context(platform.DATA_DIR, project_id, parsed.model_dump())
    reference = freeze_selection(
        platform.DATA_DIR, context, payload["train_image_ids"],
    )
    request = {
        **payload,
        "train_image_ids": [],
        "train_selection_ref": reference["selection_ref"],
    }
    started = client.post(f"/api/v12/projects/{project_id}/train/start", json=request)
    assert started.status_code == 202, started.text
    task_id = started.json().get("task", {}).get("id") or started.json().get("id")
    assert task_id
    repository = platform.shared_task_repository()
    artifacts = platform.shared_task_artifacts()
    target = repository.get(task_id)
    frozen_payload = artifacts.read_json(task_id, target.payload_ref)
    assert frozen_payload["train_image_ids"] == read_selection(
        platform.DATA_DIR, reference["selection_ref"], context,
    )
    updated = RemoteTrainingPrepareHandler(platform.DATA_DIR)._freeze_request_contract(
        SimpleNamespace(
            artifacts=artifacts, repository=repository,
            run_owned=lambda operation: operation(),
        ),
        target, frozen_payload,
    )
    frozen = artifacts.read_json(task_id, updated["input_freeze_ref"])
    split = frozen["split"]
    frozen_train = set(split["train_image_ids"])
    frozen_validation = set(split.get("validation_image_ids") or [])
    frozen_test = set(split["test_image_ids"])
    selected_train = set(frozen_payload["train_image_ids"])
    assert frozen_train.isdisjoint(frozen_validation)
    assert frozen_train.isdisjoint(frozen_test)
    assert frozen_validation.isdisjoint(frozen_test)
    assert frozen_train | frozen_validation == selected_train
    assert frozen_test == set(payload["test_image_ids"])


def test_direct_selection_reference_runs_real_prepare_handler(
    client, seeded_project, monkeypatch, isolated_training_runtime,
):
    """A server selection-reference alone reaches the real handler.run freeze."""
    import app as platform
    from platform_core.remote_training_tasks import TrainingPrepareHandler
    from platform_core.task_runtime import TaskKind, WorkerContext
    from platform_core.training_selection_reference import (
        freeze_selection, read_selection, selection_context,
    )

    project_id, payload = _training_create_replay_fixture(client, seeded_project)
    parsed = platform.TrainReq(**payload)
    context = selection_context(platform.DATA_DIR, project_id, parsed.model_dump())
    reference = freeze_selection(
        platform.DATA_DIR, context, payload["train_image_ids"],
    )
    request = {
        **payload,
        "train_image_ids": [],
        "train_selection_ref": reference["selection_ref"],
    }
    started = client.post(f"/api/v12/projects/{project_id}/train/start", json=request)
    assert started.status_code == 202, started.text
    parent_id = started.json()["task"]["id"]
    prepare_id = started.json()["preparation_task_id"]
    repository = platform.shared_task_repository()
    lease = None
    for _ in range(10):
        lease = repository.claim_next(
            "selection-ref-worker", [TaskKind.TRAINING_PREPARE], {"training.prepare"},
            admission=lambda database, candidate, *args: (
                candidate["task_id"] == prepare_id, "selection reference target",
            ),
        )
        if lease is not None:
            break
    assert lease is not None and lease.task.task_id == prepare_id
    handler = TrainingPrepareHandler(platform.DATA_DIR)
    monkeypatch.setattr(
        handler, "_resolve_local_resources",
        lambda _context, _target, payload, *_args: payload,
    )
    status, _ = handler.run(
        WorkerContext(lease.task, lease, repository, platform.shared_task_artifacts()),
    )
    assert status.value == "SUCCEEDED", status
    parent = repository.get(parent_id)
    frozen_payload = platform.shared_task_artifacts().read_json(
        parent_id, parent.payload_ref,
    )
    assert frozen_payload["train_selection_ref"] == reference["selection_ref"]
    assert set(frozen_payload["train_image_ids"]) == set(read_selection(
        platform.DATA_DIR, reference["selection_ref"], context,
    ))
    frozen = platform.shared_task_artifacts().read_json(
        parent_id, frozen_payload["input_freeze_ref"],
    )
    split = frozen["split"]
    assert set(split["train_image_ids"]) | set(split.get("validation_image_ids") or []) == set(
        frozen_payload["train_image_ids"]
    )
    assert set(split["test_image_ids"]) == set(payload["test_image_ids"])


def test_scale_image_index_is_unique_across_old_color_period():
    indexes = [0, 255, 256, 257, 19_999, 20_000, 29_999]
    payloads = [_scale_image_bytes(index) for index in indexes]
    assert all(payload.startswith(b'\xff\xd8') and len(payload) > 100 for payload in payloads)
    assert len({hashlib.sha256(payload).hexdigest() for payload in payloads}) == len(indexes)


def _run_full_input_freeze(client, seeded_project, monkeypatch, batch_size, *, use_pg, tmp_path):
    """Real handler.run path; SQLite and PostgreSQL share the same body."""
    if batch_size > 100 and os.environ.get('U3_SCALE_FULL_FREEZE') != '1':
        pytest.skip('20k/30k full freeze requires U3_SCALE_FULL_FREEZE=1 on GitHub CI')
    if use_pg and not os.environ.get('MC_TEST_POSTGRES_DSN', '').strip():
        pytest.skip('PostgreSQL freeze requires MC_TEST_POSTGRES_DSN')
    import app as platform
    from platform_core.task_runtime import ArtifactStore, TaskRepository

    # The full API suite shares one TaskRepository; a real Scheduler claim must
    # never pick an unrelated queued preparation. Isolate this contract.
    isolated_repository = TaskRepository(tmp_path / 'task_runtime' / 'tasks.sqlite3')
    isolated_artifacts = ArtifactStore(tmp_path / 'task_runtime' / 'artifacts')
    monkeypatch.setattr(platform, 'shared_task_repository', lambda: isolated_repository)
    monkeypatch.setattr(platform, 'shared_task_artifacts', lambda: isolated_artifacts)
    from platform_core.annotation_repository import open_annotation_repository
    from platform_core.material_repository import open_material_repository, write_material_store_admission
    from platform_core.negative_pool import open_negative_pool
    from platform_core.remote_training_tasks import TrainingPrepareHandler
    from platform_core.task_runtime import TaskKind, WorkerContext

    project_id, _seed = seeded_project
    project = platform.project_dir(project_id)
    if use_pg:
        dsn = os.environ.get('MC_TEST_POSTGRES_DSN', '').strip()
        assert dsn, 'the 20k/30k freeze requires MC_TEST_POSTGRES_DSN'
        from platform_core.u3_shadow import ensure_schema
        with __import__('psycopg').connect(dsn) as connection:
            ensure_schema(connection)
            connection.commit()
        write_material_store_admission(project, dsn=dsn, operator='scale', reason='full-freeze')
        monkeypatch.setenv('MATERIAL_STORE_PROVIDER', 'postgresql')
        monkeypatch.setenv('MC_MATERIAL_POSTGRES_DSN', dsn)
    upload_root = project / 'uploads'
    upload_root.mkdir(parents=True, exist_ok=True)
    rows, images = [], []
    for index in range(batch_size + 3):
        data = _scale_image_bytes(0) if index == batch_size + 2 else _scale_image_bytes(index)
        prefix = 'scale-pool-dup-' if index == batch_size + 2 else ('scale-test-' if index >= batch_size else 'scale-pool-')
        image_id = f'{prefix}{index:06d}'
        name = image_id + '.jpg'
        (upload_root / name).write_bytes(data)
        digest = hashlib.sha256(data).hexdigest()
        rows.append({
            'id': image_id, 'filename': name, 'object_key': 'uploads/' + name,
            'processing_status': 'processed', 'content_sha256': digest,
            'width': 128, 'height': 128, 'size_bytes': len(data),
            'storage_source_id': 'default_local',
        })
        images.append(image_id)
    assert len({row['content_sha256'] for row in rows}) == batch_size + 2
    open_material_repository(project).upsert_many(rows)
    negative_ids = set(images[-5:-3])
    annotation_rows = [
        {'image_id': image_id,
         'annotation_state': 'confirmed_empty' if image_id in negative_ids else 'annotated',
         'annotation_scope': [] if image_id in negative_ids else ['fire'],
         'boxes': [] if image_id in negative_ids else [{'label': 'fire', 'class_id': 0, 'x1': 10, 'y1': 10, 'x2': 80, 'y2': 80}]}
        for image_id in images
    ]
    annotation_repository = open_annotation_repository(project)
    for offset in range(0, len(annotation_rows), 500):
        annotation_repository.upsert_many(annotation_rows[offset:offset + 500])
    duplicate_id = images[-1:]
    excluded_ids = duplicate_id
    test_ids = images[-3:-1]
    pool_ids = images[:batch_size]
    algorithm = client.post(
        f'/api/v12/projects/{project_id}/algorithms',
        json={'name': f'完整冻结规模{batch_size}', 'algorithm_type': 'yolo_ultralytics'},
    )
    assert algorithm.status_code == 200, algorithm.text
    algorithm_id = algorithm.json()['algorithm']['id']
    from platform_core.training_label_tasks import task_negative_context, task_negative_identity
    contract = {'algorithm_id': algorithm_id, 'effective_label_codes': ['fire'], 'task_negative_confirmations': []}
    annotations = open_annotation_repository(project)
    materials = open_material_repository(project)
    annotations.confirm_task_negatives(
        task_negative_context(contract),
        [task_negative_identity({**annotations.get(image_id), 'content_sha256': materials.get(image_id)['content_sha256'], 'id': image_id}, contract)
         for image_id in negative_ids],
        {'actor_id': 'scale-freeze'},
    )
    open_negative_pool(materials).members(sorted(negative_ids), action='add', algorithm_id=algorithm_id, require_empty_gt=True)
    task_id = 'train_' + hashlib.sha256(f'full-freeze-{batch_size}'.encode()).hexdigest()[:24]
    request = {
        'task_id': task_id, 'framework': 'ultralytics', 'algorithm_asset_id': algorithm_id,
        'model': 'yolo11n.pt', 'device': 'cpu', 'admission_mode': 'background',
        'split_mode': 'independent_test_set', 'train_labels': ['fire'],
        'train_image_ids': pool_ids, 'test_image_ids': test_ids,
        'validation_percent': 20, 'experiment_percent': None,
    }
    started_at = __import__('time').perf_counter()
    selection_request = {**request, 'role': 'train', 'query': 'scale-pool-'}
    freeze_response = client.post(
        f'/api/v62/projects/{project_id}/training-materials/selection-reference',
        json=selection_request,
    )
    assert freeze_response.status_code == 200, freeze_response.text
    selection = freeze_response.json()
    from platform_core.training_selection_reference import read_selection, selection_context
    selection_ctx = selection_context(platform.DATA_DIR, project_id, selection_request, 'train')
    assert set(read_selection(platform.DATA_DIR, selection['selection_ref'], selection_ctx)) == set(pool_ids) | set(excluded_ids)
    assert set(excluded_ids) <= set(read_selection(platform.DATA_DIR, selection['selection_ref'], selection_ctx))
    request['train_image_ids'] = list(pool_ids)
    request['duplicate_review'] = {
        'review_kind': 'EXPLICIT_SELECTION_ADJUSTMENT',
        'original_train_image_ids': [*pool_ids, *excluded_ids],
        'original_test_image_ids': list(test_ids),
        'excluded_image_ids': list(excluded_ids),
        'material_revision': open_material_repository(project).current_revision(),
        'annotation_revision': open_annotation_repository(project).current_revision(),
    }
    started = client.post(f'/api/v12/projects/{project_id}/train/start', json=request)
    assert started.status_code == 202, started.text
    parent_id = started.json()['task']['id']
    repository = platform.shared_task_repository()
    prepare_id = started.json()['preparation_task_id']
    from platform_core.task_runtime import Scheduler, TaskStatus
    queued_prepare = repository.list(
        kinds=[TaskKind.TRAINING_PREPARE], statuses=[TaskStatus.QUEUED], limit=100,
    )
    assert [task.task_id for task in queued_prepare.items] == [prepare_id], (
        "isolated repository must contain only the target preparation"
    )

    handler = TrainingPrepareHandler(platform.DATA_DIR)
    # Isolated test host: keep the real freeze/publish path, skip only base-model runtime loading.
    monkeypatch.setattr(handler, '_resolve_local_resources', lambda _context, _target, payload, *_args: payload)
    # This contract is the real PostgreSQL material/GT freeze -> READY chain. The
    # CI job has no Torch/Ultralytics training runtime, so the authoritative local
    # environment probe is replaced here exactly like the pre-create probe; the
    # environment gate itself has its own contract test.
    import platform_core.training_runtime_check as runtime_owner
    monkeypatch.setattr(
        runtime_owner, 'verify_training_runtime', lambda *args, **kwargs: 'full-freeze-runtime-double',
    )
    scheduler = Scheduler(
        repository, platform.shared_task_artifacts(), 'full-freeze-worker',
        {TaskKind.TRAINING_PREPARE: handler}, {'training.prepare'},
    )
    assert scheduler.run_once() is True
    prepare_task = repository.get(prepare_id)
    assert prepare_task is not None and prepare_task.status.value == 'SUCCEEDED', (
        prepare_task.error if prepare_task is not None else None)
    parent = repository.get(parent_id)
    assert parent is not None
    payload = platform.shared_task_artifacts().read_json(parent_id, parent.payload_ref)
    assert payload['training_input_state'] == 'READY'
    ref = payload['input_freeze_ref']
    frozen = platform.shared_task_artifacts().read_json(parent_id, ref)
    from platform_core.training_tasks import SplitRequest, resolve_training_input_freeze
    split_request = SplitRequest.from_payload(payload)
    _rows, _schema, manifest, _snapshot = resolve_training_input_freeze(
        frozen, split_request, seed=int(payload.get('seed') or 0),
    )
    train = set(manifest.ids['train'])
    validation = set(manifest.ids.get('validation') or ())
    test = set(manifest.ids['test'])
    assert train and validation and test
    assert train | validation == set(pool_ids)
    if batch_size > 100:
        assert len(train) == (16000 if batch_size == 20000 else 24000)
        assert len(validation) == (4000 if batch_size == 20000 else 6000)
        assert len(test) == 2
    assert not (set(excluded_ids) & (train | validation | test))
    assert negative_ids <= (train | validation)
    assert test == set(test_ids)
    assert not (set(excluded_ids) & (train | validation | test))
    assert train.isdisjoint(validation) and train.isdisjoint(test) and validation.isdisjoint(test)
    assert frozen.get('input_freeze_id') and frozen.get('schema_version')
    review = frozen.get('duplicate_review') or {}
    assert set(review.get('excluded_image_ids') or []) == set(excluded_ids)
    assert set(review.get('original_train_image_ids') or []) == set(pool_ids) | set(excluded_ids)
    assert set(review.get('original_test_image_ids') or []) == set(test_ids)
    assert review.get('material_revision') == request['duplicate_review']['material_revision']
    assert review.get('annotation_revision') == request['duplicate_review']['annotation_revision']
    elapsed = round((__import__('time').perf_counter() - started_at) * 1000, 3)
    digest = lambda values: hashlib.sha256('\n'.join(sorted(values)).encode()).hexdigest()
    evidence = {
        'sha': os.environ.get('GITHUB_SHA', ''), 'mode': 'FULL_INPUT_FREEZE',
        'provider': 'postgresql' if use_pg else 'sqlite',
        'batch_size': batch_size, 'total_material_count': len(rows), 'requested_train_pool_count': len(pool_ids),
        'gt_count': len(rows), 'negative_count': len(negative_ids),
        'original_candidate_count': len(review['original_train_image_ids']), 'duplicate_review_present': True,
        'excluded_count': len(review['excluded_image_ids']), 'excluded_digest': digest(review['excluded_image_ids']),
        'selected_train_count': len(train) + len(validation),
        'train_count': len(train), 'validation_count': len(validation), 'test_count': len(test),
        'handler_run_status': prepare_task.status.value,
        'train_digest': digest(train), 'validation_digest': digest(validation), 'test_digest': digest(test),
        'input_freeze_ref': ref, 'input_freeze_id': frozen.get('input_freeze_id'),
        'frozen_digest': hashlib.sha256(json.dumps(frozen, ensure_ascii=False, sort_keys=True).encode()).hexdigest(),
        'elapsed_ms': elapsed, 'parent_status': parent.status.value,
    }
    print('FULL_INPUT_FREEZE ' + json.dumps(evidence, ensure_ascii=False, sort_keys=True))
    artifact_path = os.environ.get('U3_FULL_FREEZE_ARTIFACT')
    if artifact_path:
        base = Path(artifact_path)
        target = base.with_name(f'{base.stem}-{batch_size}-{'postgresql' if use_pg else 'sqlite'}{base.suffix}')
        with open(target, 'w', encoding='utf-8') as stream:
            json.dump(evidence, stream, ensure_ascii=False, sort_keys=True)


@pytest.mark.parametrize('batch_size', [20_000, 30_000])
def test_frozen_20000_http_parent_reaches_real_prepare_worker_reference_guard(
    client, seeded_project, monkeypatch, batch_size, isolated_training_runtime,
):
    """Control-plane scale: Real filtered HTTP freeze, durable parent and Worker guard, no GPU.

    The Prepare handler stops immediately after its *real* reference validation,
    before GT resolution and image I/O. Separate small real-GT tests cover READY.
    """
    import app as platform
    from platform_core.remote_training_tasks import TrainingPrepareHandler
    from platform_core.task_runtime import TaskKind, TaskStatus
    from platform_core.training_selection_reference import (
        read_selection, selection_context, validate_payload_references,
    )

    from time import perf_counter
    phase_ms = {}
    project_id, _seed = seeded_project
    image_ids = [f"scale-image-{i:06d}" for i in range(batch_size)]
    materials = platform.material_store(project_id)
    materials.upsert_many([
        {
            "id": image_id,
            "filename": image_id + ".jpg",
            "object_key": "uploads/" + image_id + ".jpg",
            "processing_status": "processed",
            "content_sha256": f"{i+1:064x}",
        }
        for i, image_id in enumerate(image_ids)
    ])
    result = client.post(
        f"/api/v12/projects/{project_id}/algorithms",
        json={"name": f"{batch_size}冻结引用传递验收", "algorithm_type": "yolo_ultralytics"},
    )
    assert result.status_code == 200, result.text
    algorithm_id = result.json()["algorithm"]["id"]
    request = {
        "task_id": "train_" + hashlib.sha256(
            (project_id + f"-selection-{batch_size}").encode()
        ).hexdigest()[:24],
        "framework": "ultralytics",
        "algorithm_asset_id": algorithm_id,
        "model": "yolo11n.pt",
        "device": "cpu",
        "admission_mode": "background",
        "split_mode": "random_test_from_training_pool",
        "train_labels": ["fire"],
        "train_image_ids": [],
        "test_image_ids": [],
        "validation_percent": 20,
        "experiment_percent": 20,
    }
    # The same filtered endpoint used by the picker must freeze exactly the
    # matching IDs, not all processed materials or just the first visible page.
    phase_started = perf_counter()
    freeze_response = client.post(
        f"/api/v62/projects/{project_id}/training-materials/selection-reference",
        json={**request, "role": "train", "query": "scale-image-"},
    )
    phase_ms["http_freeze"] = round((perf_counter() - phase_started) * 1000, 3)
    assert freeze_response.status_code == 200, freeze_response.text
    receipt = freeze_response.json()
    assert receipt["count"] == batch_size
    assert "items" not in receipt and "image_ids" not in receipt
    assert len(freeze_response.content) < 500
    bound_context = selection_context(
        platform.DATA_DIR, project_id, platform.TrainReq(**request).model_dump(mode="json"),
    )
    assert read_selection(platform.DATA_DIR, receipt["selection_ref"], bound_context) == image_ids
    # The create form reads the selected formal-GT summary by reference, not
    # by sending 20k/30k explicit image IDs back across HTTP.
    phase_started = perf_counter()
    summary_response = client.post(
        f"/api/v62/projects/{project_id}/training-materials/selection-summary",
        json={**request, "train_selection_ref": receipt["selection_ref"],
              "image_ids": [], "summary_only": True},
    )
    phase_ms["http_gt_summary"] = round((perf_counter() - phase_started) * 1000, 3)
    assert summary_response.status_code == 200, summary_response.text
    summary = summary_response.json()
    assert summary["selection_reference"] is True
    assert summary["requested_count"] == batch_size
    assert summary["matched_count"] == batch_size
    assert summary["selectable_count"] == batch_size
    assert summary["missing_image_ids"] == []
    assert "image_ids" not in summary
    assert len(summary_response.content) < 5000

    request["train_selection_ref"] = receipt["selection_ref"]
    phase_started = perf_counter()
    response = client.post(f"/api/v12/projects/{project_id}/train/start", json=request)
    phase_ms["http_create"] = round((perf_counter() - phase_started) * 1000, 3)
    assert response.status_code == 202, response.text
    created = response.json()
    parent_id = created["task"]["id"]
    assert parent_id == request["task_id"]
    assert created["training_input_state"] == "PREPARING"
    assert created["task"]["status"] == "QUEUED"
    prepare_id = created["preparation_task_id"]
    parent = platform.shared_task_repository().get(parent_id)
    prepare = platform.shared_task_repository().get(prepare_id)
    assert parent.kind is TaskKind.TRAINING and parent.status is TaskStatus.QUEUED
    assert prepare.kind is TaskKind.TRAINING_PREPARE
    persisted = platform.shared_task_artifacts().read_json(parent_id, platform.shared_task_repository().get(parent_id).payload_ref)
    assert persisted["train_selection_ref"] == receipt["selection_ref"]
    assert persisted["train_image_ids"] == image_ids
    assert len(persisted["requested_split"]["train_image_ids"]) == len(image_ids)

    handler = TrainingPrepareHandler(platform.DATA_DIR)
    received = []
    def stop_after_real_worker_guard(_context, _target, payload):
        received.extend(payload["train_image_ids"])
        raise InterruptedError("isolated stop after real Worker reference guard")
    monkeypatch.setattr(handler, "_freeze_request_contract", stop_after_real_worker_guard)
    context = SimpleNamespace(
        task=prepare,
        repository=platform.shared_task_repository(),
        artifacts=platform.shared_task_artifacts(),
        heartbeat=lambda **_kwargs: None,
    )
    phase_started = perf_counter()
    with pytest.raises(InterruptedError, match="isolated stop"):
        handler.run(context)
    phase_ms["prepare_reference_guard"] = round((perf_counter() - phase_started) * 1000, 3)
    assert received == image_ids
    assert platform.shared_task_repository().get(parent_id).status is TaskStatus.QUEUED
    assert not platform.shared_task_artifacts().artifact_path(
        parent_id, "input-freeze.json",
    ).exists()
    # Exact expanded IDs are rechecked at the Worker, not trusted from HTTP.
    with pytest.raises(ValueError, match="不一致"):
        validate_payload_references(
            platform.DATA_DIR, project_id, {
                **persisted, "train_image_ids": image_ids[:-1],
            },
        )
    print("picker_control_plane_timing " + json.dumps({
        "scope": "isolated in-process HTTP and real SQLite; not production",
        "batch_size": batch_size,
        "phase_ms": phase_ms,
        "receipt_bytes": len(freeze_response.content),
        "summary_bytes": len(summary_response.content),
        "submitted_ids": len(persisted["train_image_ids"]),
        "worker_checked_ids": len(received),
        "preparation_stage": "reference guard only; GT/image I/O intentionally not executed",
    }, sort_keys=True))


def test_full_input_freeze_12_sqlite_handler_run(client, seeded_project, monkeypatch, tmp_path):
    _run_full_input_freeze(client, seeded_project, monkeypatch, 12, use_pg=False, tmp_path=tmp_path)


def test_full_input_freeze_12_pg_handler_run(client, seeded_project, monkeypatch, tmp_path):
    _run_full_input_freeze(client, seeded_project, monkeypatch, 12, use_pg=True, tmp_path=tmp_path)


@pytest.mark.parametrize('batch_size', [20_000, 30_000])
def test_full_input_freeze_scale_real_handler_run(client, seeded_project, monkeypatch, batch_size, tmp_path):
    _run_full_input_freeze(client, seeded_project, monkeypatch, batch_size, use_pg=True, tmp_path=tmp_path)


@pytest.mark.parametrize('batch_size', [20_000, 30_000])
def test_sel_sqlite_multi_source_full_consumption(client, seeded_project, monkeypatch, batch_size, tmp_path, isolated_training_runtime):
    """Three-source SEL reference -> train/start -> real Scheduler/Prepare -> input freeze."""
    if os.environ.get('SEL_SQLITE_SCALE') != '1':
        pytest.skip('SEL SQLite 20k/30k requires SEL_SQLITE_SCALE=1 on GitHub CI')
    import app as platform
    from uuid import uuid4
    from time import perf_counter
    from platform_core.annotation_repository import open_annotation_repository
    from platform_core.material_repository import open_material_repository
    from platform_core.negative_pool import open_negative_pool
    from platform_core.remote_training_tasks import TrainingPrepareHandler
    from platform_core.task_runtime import ArtifactStore, Scheduler, TaskKind, TaskRepository
    from platform_core.training_selection_reference import read_selection, selection_context
    from platform_core.training_tasks import SplitRequest, resolve_training_input_freeze

    project_id, _seed = seeded_project
    project = platform.project_dir(project_id)
    isolated_repository = TaskRepository(tmp_path / 'task_runtime' / 'tasks.sqlite3')
    isolated_artifacts = ArtifactStore(tmp_path / 'task_runtime' / 'artifacts')
    monkeypatch.setattr(platform, 'shared_task_repository', lambda: isolated_repository)
    monkeypatch.setattr(platform, 'shared_task_artifacts', lambda: isolated_artifacts)

    ordinary_count = batch_size - 1
    ordinary_ids = [f'sel-train-{index:06d}' for index in range(ordinary_count)]
    project_negative_ids = ordinary_ids[:2]
    algorithm_negative_ids = ordinary_ids[2:4]
    negative_ids = [*project_negative_ids, *algorithm_negative_ids]
    test_ids = [f'sel-test-{index:06d}' for index in range(2)]
    supplement_id = 'sel-supplement-000001'
    rows, images = [], []
    upload_root = project / 'uploads'
    upload_root.mkdir(parents=True, exist_ok=True)
    for index, image_id in enumerate([*ordinary_ids, *test_ids, supplement_id]):
        data = _scale_image_bytes(index)
        name = image_id + '.jpg'
        (upload_root / name).write_bytes(data)
        rows.append({'id': image_id, 'filename': name, 'object_key': 'uploads/' + name,
                     'processing_status': 'processed',
                     'content_sha256': hashlib.sha256(data).hexdigest(),
                     'width': 128, 'height': 128, 'size_bytes': len(data),
                     'storage_source_id': 'default_local'})
        images.append(image_id)
    materials = open_material_repository(project)
    materials.upsert_many(rows)
    annotations = open_annotation_repository(project)
    annotation_rows = [{
        'image_id': image_id,
        'annotation_state': 'confirmed_empty' if image_id in negative_ids else 'annotated',
        'annotation_scope': [] if image_id in negative_ids else ['fire'],
        'boxes': [] if image_id in negative_ids else [
            {'label': 'fire', 'class_id': 0, 'x1': 10, 'y1': 10, 'x2': 80, 'y2': 80}],
    } for image_id in images]
    for offset in range(0, len(annotation_rows), 500):
        annotations.upsert_many(annotation_rows[offset:offset + 500])

    algorithm = client.post(
        f'/api/v12/projects/{project_id}/algorithms',
        json={'name': f'SEL SQLite {batch_size}', 'algorithm_type': 'yolo_ultralytics'})
    assert algorithm.status_code == 200, algorithm.text
    algorithm_id = algorithm.json()['algorithm']['id']
    from platform_core.training_label_tasks import task_negative_context, task_negative_identity
    contract = {'algorithm_id': algorithm_id, 'effective_label_codes': ['fire'],
                'task_negative_confirmations': []}
    annotations.confirm_task_negatives(
        task_negative_context(contract),
        [task_negative_identity({**annotations.get(image_id),
                                 'content_sha256': materials.get(image_id)['content_sha256'],
                                 'id': image_id}, contract) for image_id in negative_ids],
        {'actor_id': 'sel-sqlite-scale'})
    open_negative_pool(materials).members(
        negative_ids, action='add', algorithm_id=algorithm_id, require_empty_gt=False)

    request = {
        'task_id': 'train_' + hashlib.sha256(f'sel-sqlite-{batch_size}'.encode()).hexdigest()[:24],
        'framework': 'ultralytics', 'algorithm_asset_id': algorithm_id,
        'model': 'yolo11n.pt', 'device': 'cpu', 'admission_mode': 'background',
        'split_mode': 'independent_test_set', 'train_labels': ['fire'],
        'train_image_ids': [], 'test_image_ids': test_ids,
        'validation_percent': 20, 'experiment_percent': None,
        'history_policy': 'new_for_algorithm',
    }
    phase = {}
    started = perf_counter()
    parent = client.post(
        f'/api/v62/projects/{project_id}/training-materials/selection-reference',
        json={**request, 'role': 'train', 'query': 'sel-train-'})
    assert parent.status_code == 200, parent.text
    phase['selection_reference_ms'] = round((perf_counter() - started) * 1000, 3)
    parent_ref = parent.json()['selection_ref']
    assert parent.json()['count'] == ordinary_count
    context = selection_context(platform.DATA_DIR, project_id, request, 'train')
    assert set(read_selection(platform.DATA_DIR, parent_ref, context)) == set(ordinary_ids)

    started = perf_counter()
    project_pool = client.post(
        f'/api/v62/projects/{project_id}/training-materials/selection-reference',
        json={**request, 'role': 'train', 'query': '', 'negative_pool_only': True,
              'negative_pool_scope': 'project', 'sample_role': 'confirmed_negative'})
    assert project_pool.status_code == 200, project_pool.text
    algorithm_pool = client.post(
        f'/api/v62/projects/{project_id}/training-materials/selection-reference',
        json={**request, 'role': 'train', 'query': '', 'negative_pool_only': True,
              'negative_pool_scope': 'algorithm', 'sample_role': 'confirmed_negative'})
    assert algorithm_pool.status_code == 200, algorithm_pool.text
    phase['pool_reference_ms'] = round((perf_counter() - started) * 1000, 3)
    assert project_pool.json()['count'] >= 2 and algorithm_pool.json()['count'] >= 2

    excluded = [image_id for image_id in ordinary_ids if image_id not in negative_ids][:100]
    revisions = dict(zip(
        ('repository_revision', 'annotation_revision', 'usage_revision',
         'negative_pool_revision', 'negative_confirmation_revision'), context['revisions']))
    started = perf_counter()
    derived = client.post(
        f'/api/v62/projects/{project_id}/training-materials/selection-derive',
        json={**request, 'role': 'train', 'parent_ref': parent_ref,
              'excluded_image_ids': excluded, 'expected_revisions': revisions,
              'confirm': True, 'request_id': str(uuid4())})
    assert derived.status_code == 200, derived.text
    phase['derive_ms'] = round((perf_counter() - started) * 1000, 3)
    assert derived.json()['count'] == ordinary_count - 100

    union_request = {
        **request, 'role': 'train', 'expected_revisions': revisions,
        'source_refs': [
            {'kind': 'ordinary', 'selection_ref': derived.json()['selection_ref'],
             'image_ids': [supplement_id]},
            {'kind': 'project', 'selection_ref': project_pool.json()['selection_ref']},
            {'kind': 'algorithm', 'selection_ref': algorithm_pool.json()['selection_ref']},
        ],
    }
    request_id = str(uuid4())
    started = perf_counter()
    combined = client.post(
        f'/api/v62/projects/{project_id}/training-materials/selection-union',
        json={**union_request, 'request_id': request_id})
    assert combined.status_code == 200, combined.text
    phase['union_ms'] = round((perf_counter() - started) * 1000, 3)
    expected_count = ordinary_count - 100 + 1
    assert combined.json()['count'] == expected_count
    assert combined.json()['deduplicated_count'] == 8
    replay = client.post(
        f'/api/v62/projects/{project_id}/training-materials/selection-union',
        json={**union_request, 'request_id': request_id})
    assert replay.status_code == 200 and replay.json() == combined.json()

    combined_ref = combined.json()['selection_ref']
    expected_members = (set(ordinary_ids) - set(excluded)) | {supplement_id}
    assert set(read_selection(platform.DATA_DIR, combined_ref, context)) == expected_members

    started = perf_counter()
    summary = client.post(
        f'/api/v62/projects/{project_id}/training-materials/selection-summary',
        json={**request, 'train_selection_ref': combined_ref, 'image_ids': [],
              'summary_only': True})
    assert summary.status_code == 200, summary.text
    phase['summary_ms'] = round((perf_counter() - started) * 1000, 3)
    assert summary.json()['requested_count'] == expected_count
    assert summary.json()['matched_count'] == expected_count
    assert summary.json()['selection_reference'] is True

    start_request = {**request, 'train_selection_ref': combined_ref, 'train_image_ids': []}
    started = perf_counter()
    started_response = client.post(f'/api/v12/projects/{project_id}/train/start', json=start_request)
    assert started_response.status_code == 202, started_response.text
    phase['train_start_ms'] = round((perf_counter() - started) * 1000, 3)
    parent_id = started_response.json()['task']['id']
    prepare_id = started_response.json()['preparation_task_id']
    persisted = isolated_artifacts.read_json(
        parent_id, isolated_repository.get(parent_id).payload_ref)
    assert persisted['train_selection_ref'] == combined_ref
    assert set(persisted['train_image_ids']) == expected_members

    handler = TrainingPrepareHandler(platform.DATA_DIR)
    monkeypatch.setattr(handler, '_resolve_local_resources',
                        lambda _context, _target, payload, *_args: payload)
    scheduler = Scheduler(
        isolated_repository, isolated_artifacts, 'sel-sqlite-scale-worker',
        {TaskKind.TRAINING_PREPARE: handler}, {'training.prepare'})
    started = perf_counter()
    assert scheduler.run_once() is True
    phase['prepare_ms'] = round((perf_counter() - started) * 1000, 3)
    assert isolated_repository.get(prepare_id).status.value == 'SUCCEEDED'
    parent_task = isolated_repository.get(parent_id)
    payload = isolated_artifacts.read_json(parent_id, parent_task.payload_ref)
    assert payload['training_input_state'] == 'READY'
    ref = payload['input_freeze_ref']
    frozen = isolated_artifacts.read_json(parent_id, ref)
    split_request = SplitRequest.from_payload(payload)
    _rows, _schema, manifest, _snapshot = resolve_training_input_freeze(
        frozen, split_request, seed=int(payload.get('seed') or 0))
    train = set(manifest.ids['train'])
    validation = set(manifest.ids.get('validation') or ())
    test = set(manifest.ids['test'])
    assert train | validation == expected_members
    assert test == set(test_ids)
    assert train.isdisjoint(validation) and train.isdisjoint(test) and validation.isdisjoint(test)
    assert set(excluded).isdisjoint(train | validation | test)
    assert set(negative_ids) <= (train | validation)
    assert frozen.get('input_freeze_id') and frozen.get('schema_version')

    artifact = os.environ.get('SEL_SQLITE_SCALE_ARTIFACT')
    if artifact:
        from pathlib import Path
        target = Path(artifact).with_name(f'{Path(artifact).stem}-{batch_size}{Path(artifact).suffix}')
        target.write_text(json.dumps({
            'sha': os.environ.get('GITHUB_SHA', ''), 'provider': 'sqlite',
            'mode': 'SEL_MULTI_SOURCE_FULL_CONSUMPTION', 'batch_size': batch_size,
            'phase_ms': phase, 'ordinary_source_count': ordinary_count,
            'project_source_count': project_pool.json()['count'],
            'algorithm_source_count': algorithm_pool.json()['count'],
            'supplement_count': 1, 'excluded_count': 100,
            'unique_before_exclusion': ordinary_count + 1,
            'unique_after_exclusion': expected_count,
            'train_count': len(train), 'validation_count': len(validation),
            'test_count': len(test), 'negative_count': len(negative_ids),
            'union_selection_ref': combined_ref, 'input_freeze_ref': ref,
            'request_bytes': len(json.dumps(start_request).encode()),
            'union_response_bytes': len(combined.content),
            'summary_response_bytes': len(summary.content),
        }, ensure_ascii=False, sort_keys=True), encoding='utf-8')



def test_http_frozen_train_reference_reaches_real_prepare_freeze_without_gpu(
    client, seeded_project,
):
    """Real annotated inputs: HTTP -> parent -> actual Prepare GT/freeze stage."""
    import app as platform
    from platform_core.training_selection_reference import validate_payload_references

    project_id, request = _training_create_replay_fixture(client, seeded_project)
    expected_train = list(request["train_image_ids"])
    expected_test = list(request["test_image_ids"])
    # Distinguish the two Train files from the independent Test file using
    # a real picker query, without changing any annotation or source identity.
    platform.material_store(project_id).patch({
        image_id: {"filename": f"accepted-train-{index}.jpg"}
        for index, image_id in enumerate(expected_train)
    })
    frozen_response = client.post(
        f"/api/v62/projects/{project_id}/training-materials/selection-reference",
        json={**request, "role": "train", "query": "accepted-train-"},
    )
    assert frozen_response.status_code == 200, frozen_response.text
    receipt = frozen_response.json()
    assert receipt["count"] == len(expected_train)
    assert "image_ids" not in receipt and "items" not in receipt
    # The create form's material/label summary must use the same reference
    # before submission, including formal-GT positive labels.
    summary = client.post(
        f"/api/v62/projects/{project_id}/training-materials/selection-summary",
        json={**request, "train_selection_ref": receipt["selection_ref"],
              "image_ids": [], "summary_only": True},
    )
    assert summary.status_code == 200, summary.text
    facts = summary.json()
    assert facts["selection_reference"] is True
    assert facts["requested_count"] == len(expected_train)
    assert facts["matched_count"] == len(expected_train)
    assert facts["eligible_count"] == len(expected_train)
    assert facts["positive_label_codes"] == ["fire"]
    frozen_request = {
        **request, "train_selection_ref": receipt["selection_ref"], "train_image_ids": [],
    }
    response = client.post(f"/api/v12/projects/{project_id}/train/start", json=frozen_request)
    assert response.status_code == 202, response.text
    task_id = response.json()["task"]["id"]
    persisted = platform.shared_task_artifacts().read_json(task_id, platform.shared_task_repository().get(task_id).payload_ref)
    assert sorted(persisted["train_image_ids"]) == sorted(expected_train)
    assert persisted["test_image_ids"] == expected_test
    validate_payload_references(platform.DATA_DIR, project_id, persisted)

    prepared = _freeze_admitted_training(platform, task_id)
    assert sorted(prepared["train_image_ids"]) == sorted(expected_train)
    assert prepared["test_image_ids"] == expected_test
    frozen = platform.shared_task_artifacts().read_json(task_id,_frozen_input_ref(platform,task_id))
    assert frozen["snapshot_id"]
    assert {row["id"] for row in frozen["images"]} == set(expected_train + expected_test)
    assert not platform.shared_task_artifacts().artifact_path(
        task_id, "work/bundle",
    ).exists()


def test_fixed_zip_public_create_binds_all_roles_to_the_prepare_task(client, seeded_project):
    from io import BytesIO
    import zipfile
    from uuid import uuid4
    from PIL import Image
    import app as app_module

    project, _ = seeded_project
    algorithm = client.post(f'/api/v12/projects/{project}/algorithms',
        json={'name':'fixed zip request', 'algorithm_type':'yolo_ultralytics'}).json()['algorithm']['id']
    zip_bytes = BytesIO()
    purposes = ('train', 'val', 'test')
    with zipfile.ZipFile(zip_bytes, 'w') as archive:
        for i, role in enumerate(purposes):
            image = BytesIO()
            Image.new('RGB', (64,64), (25+30*i,10,10)).save(image, format='JPEG')
            archive.writestr(f'images/{role}/same.jpg', image.getvalue())
            archive.writestr(f'labels/{role}/same.txt', '0 .5 .5 .4 .4\n')
        archive.writestr('data.yaml', 'names: [fire]\n')
    upload = client.post(f'/api/v19/projects/{project}/datasets/default/import/jobs',
        files={'file': ('fixed.zip',zip_bytes.getvalue(),'application/zip')},data={'folder_confirmation':'true'})
    assert upload.status_code == 200,upload.text
    job = upload.json()['id']
    rules = [dict(folder_key=f'images/{role}', usage_intent=role, sample_type='positive', intended_label_codes=['fire'])
             for role in purposes]
    source_endpoint = f'/api/v19/projects/{project}/import/jobs/{job}'
    started = client.post(source_endpoint+'/start', json={'source_scan_digest':upload.json()['source_scan_digest'],
        'folder_rules':rules, 'label_mapping':{'0':'fire'}})
    assert started.status_code == 200,started.text
    import time
    for _ in range(150):
        state = client.get(source_endpoint).json()
        if state['status'] in ('done','failed'):
            break
        time.sleep(.03)
    assert state['status'] == 'done',state
    prefix = f'/api/v62/projects/{project}/training-materials/zip-fixed-'
    packet = {'algorithm_asset_id':algorithm, 'framework':'ultralytics', 'model':'yolo11n.pt',
              'train_labels':['fire'], 'zip_source_job_ids':[job]}
    preview = client.post(prefix+'split-preview', json=packet)
    assert preview.status_code == 200 and preview.json()['issue_count'] == 0,preview.text
    references = client.post(prefix+'split-freeze', json={**packet,'preview_digest':preview.json()['preview_digest'],
        'request_id':str(uuid4())})
    assert references.status_code == 200,references.text
    task_id = 'train_' + uuid4().hex
    create = {**packet, **references.json(), 'task_id':task_id, 'split_mode':'fixed_zip_train_val_test',
              'validation_percent':None, 'experiment_percent':None, 'admission_mode':'background', 'device':'cpu'}
    response = client.post(f'/api/v12/projects/{project}/train/start', json=create)
    assert response.status_code == 202,response.text
    repo = app_module.shared_task_repository()
    target = repo.get(task_id)
    assert target.required_capabilities == ('training.input.ready',)
    assert repo.get(f'trainprep_{task_id}').kind.value == 'TRAINING_PREPARE'
    pending = app_module.shared_task_artifacts().read_json(task_id,target.payload_ref)
    assert all(len(pending[field + '_image_ids']) == 1 for field in ('train','validation','test'))
    assert pending['validation_percent'] is None and pending['experiment_percent'] is None
    assert client.post(f'/api/v12/projects/{project}/train/start',json=create).json()['idempotent'] is True

@pytest.mark.parametrize("after_retirement", [False, True], ids=["sync", "isolated-adjacent-rollback"])
def test_uat02_external_base_reaches_training_prepare(client, seeded_project, monkeypatch, after_retirement):
    from functools import partial
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread
    from zipfile import ZipFile
    import app as platform
    from platform_core import mother_model_assets
    from platform_core.algorithm_repository import open_algorithm_repository
    from platform_core.external_algorithm_platform import ExternalAlgorithmPlatformService
    from platform_core.model_artifacts import ModelArtifactConfigPayload
    from platform_core.secrets import MemorySecretStore
    from platform_core.task_runtime import TaskKind

    project_id, payload = _training_create_replay_fixture(client, seeded_project)
    algorithm_id = payload["algorithm_asset_id"]
    project = platform.project_dir(project_id)
    source = project / "fixture-source"
    source.mkdir()
    weight = source / "best.pt"
    with ZipFile(weight, "w") as checkpoint:
        checkpoint.writestr("archive/data.pkl", b"isolated-official-archive" * 100)
    digest = hashlib.sha256(weight.read_bytes()).hexdigest()
    monkeypatch.setattr(mother_model_assets, "_OFFICIAL_YOLO11_DETECT", {"best.pt": (weight.stat().st_size, digest)})
    monkeypatch.setattr(mother_model_assets, "_COCO80_NAMES", ["fire"])
    service = ExternalAlgorithmPlatformService(data_dir=platform.DATA_DIR, secret_store_factory=MemorySecretStore)
    inventory = service._model_service().repository
    previous_storage = inventory.config()
    # Seed isolated fixture storage through its real repository. Other API
    # tests may have queued jobs in the session and deliberately block a live
    # storage-source settings change.
    inventory.save_config(ModelArtifactConfigPayload(storage_source_id="default_local", auto_upload_enabled=True))
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(source)))
    Thread(target=server.serve_forever, daemon=True).start()
    try:
        repo = open_algorithm_repository(platform.algorithms_file(project_id))
        repo.attach_version(algorithm_id, {"id": "published-older", "version_no": "2.9"}, make_current=True)
        repo.attach_version(algorithm_id, {
            "id": "imported-latest", "version_name": "2.10", "version_no": "2.10",
            "source_type": "EXTERNAL_IMPORT", "model_origin": "external_import",
            "external_version_id": "remote-latest", "training_status": "IMPORTED", "artifact_verified": False,
            "external_weights": [{"weight_id": "weight-latest", "file_name": "best.pt",
                                  "file_path": f"http://127.0.0.1:{server.server_port}/best.pt",
                                  "file_size": weight.stat().st_size, "file_sha256": digest}],
        }, make_current=False)
        preflight_url = f"/api/v12/projects/{project_id}/algorithms/{algorithm_id}/version-retirement/preflight"
        selection = {"action":"delete_version", "mode":"confirmed", "retirement_version_id":"imported-latest",
                     "expected_current_version_id":"published-older"}
        observed_download = []

        def observe_download():
            response = client.get(preflight_url, params=selection)
            assert response.status_code == 200, response.text
            observed_download.append(response.json())

        ready = service.download_weight(project_id=project_id, algorithm_id=algorithm_id,
                                        version_id="imported-latest", weight_id="weight-latest", allow_private=True,
                                        on_checking=observe_download if not after_retirement else None)
        if not after_retirement:
            assert len(observed_download) == 1
            assert {"kind":"WEIGHT_DOWNLOAD_AUTHORIZED", "count":1} in observed_download[0]["cache_references"]
            assert "MUTATION_RESERVATION_ACTIVE" in {row["code"] for row in observed_download[0]["blockers"]}
        assert ready["version"]["pretrained_ready"] is True
        assert ready["weight"]["pretrained_security_source"] == "trusted_official"
        expected_reference = "published-older"
        if after_retirement:
            from platform_core.algorithm_repository import open_retirement_mutation_store
            from platform_core.version_retirement_cleanup import execute_isolated_retirement_cleanup
            from platform_core.version_retirement_preflight import PreflightDependencies, retirement_preflight
            from platform_core.version_retirement_service import execute_prepared_retirement, prepare_from_confirmed_preflight
            from platform_core.version_retirement_store import utc_now
            from tests.unit.test_algorithm_retirement_guard import IsolatedAssetFixture

            repo.attach_version(algorithm_id, {"id":"retiring-current", "version_no":"2.11"}, make_current=True)
            store, scope = open_retirement_mutation_store(platform.algorithms_file(project_id))
            assets = IsolatedAssetFixture(project / "isolated-retirement-assets")
            preflight = retirement_preflight(
                project_id=project_id, algorithm_id=algorithm_id, action="rollback",
                expected_current_version_id="retiring-current", target_version_id="imported-latest",
                dependencies=PreflightDependencies(
                    read_algorithm=lambda _pid, aid:repo.read_one(aid), list_artifacts=inventory.retirement_version_artifacts,
                    active_references=lambda *_:[], read_publication=lambda *_:None, now=utc_now,
                    list_object_references=lambda *_:[], list_frozen_task_references=lambda *_:[],
                    list_incomplete_retirements=lambda *_:[], list_cache_references=lambda *_:[],
                    list_deployment_references=lambda *_:[],
                    read_algorithm_revision=lambda _pid, aid:repo.algorithm_revision(aid),
                    read_reservation_watermark=lambda _pid, aid:store.reservation_watermark(**scope, algorithm_id=aid),
                    isolated_cleanup_inventory=lambda *_:assets.inventory,
                ),
            )
            assert preflight["preflight_passed"], preflight["blockers"]
            prepared = prepare_from_confirmed_preflight(repo.store, preflight=preflight, operator="test",
                                                        lease_owner="isolated-retirement-worker")["operation"]
            drive = {"operation_id":prepared["operation_id"], "owner":prepared["lease_owner"], "token":prepared["fence_token"]}
            assert execute_prepared_retirement(store, scope, **drive, send=None, read=None)["stage"] == "ASSET_CLEANUP_PENDING"
            status_url = f"/api/v12/projects/{project_id}/algorithms/{algorithm_id}/version-retirement/status"
            cached = client.get(status_url).json()["operation"]
            assert cached["cleanup_progress"] == {"total":4, "deleted":0, "retained":0, "authorized_pending":0, "pending":4}
            original_states = dict(assets.live_states)
            assets.live_states.update({"conversion-output":"SHARED", "isolated-oss-object":"SHARED"})
            with pytest.raises(platform.PlatformError) as shared:
                execute_isolated_retirement_cleanup(store, scope, **drive, asset_owner=assets)
            assert shared.value.code == "RETIREMENT_CLEANUP_EXCLUSIVITY_UNPROVEN"
            blocked = client.get(status_url)
            assert blocked.json()["operation"]["cleanup_blocker"]["code"] == shared.value.code
            assert "conversion-output" not in blocked.text and "isolated-oss-object" not in blocked.text
            assert not assets.calls
            assets.live_states.update(original_states)
            advance = store.advance

            def lose_local_receipt(**kwargs):
                evidence = kwargs.get("evidence")
                if evidence and json.loads(evidence.receipt_json).get("phase") == "deleted":
                    raise OSError("isolated cleanup accounting interruption")
                return advance(**kwargs)

            with monkeypatch.context() as isolated:
                isolated.setattr(store, "advance", lose_local_receipt)
                with pytest.raises(OSError, match="accounting interruption"):
                    execute_isolated_retirement_cleanup(store, scope, **drive, asset_owner=assets)
            interrupted = client.get(status_url).json()["operation"]
            assert interrupted["stage"] == "ASSET_CLEANUP_PENDING"
            assert interrupted["cleanup_progress"]["authorized_pending"] == 1
            assert interrupted["cleanup_progress"]["deleted"] == 0 and len(assets.calls) == 1
            assert execute_isolated_retirement_cleanup(store, scope, **drive, asset_owner=assets)["stage"] == "COMPLETED"
            assert sorted(assets.calls) == ["conversion-output", "isolated-oss-object"]
            current = repo.read_one(algorithm_id)
            assert current["current_version_id"] == "imported-latest"
            assert {row["id"] for row in current["versions"]} == {"imported-latest", "published-older"}
            assert client.get(status_url).json()["operation"] is None
            reloaded = client.get(status_url, params={"include_latest":True})
            assert reloaded.status_code == 200, reloaded.text
            saved_receipt = reloaded.json()["operation"]
            assert saved_receipt["operation_id"] == prepared["operation_id"] and saved_receipt["stage"] == "COMPLETED"
            assert "cleanup_blocker" not in saved_receipt
            assert saved_receipt["cleanup_progress"] == {"total":4, "deleted":2, "retained":2, "authorized_pending":0, "pending":0}
            assert "isolated-oss-object" not in reloaded.text and "shared-cache-file" not in reloaded.text
            assert client.get(status_url, params={"operation_id":prepared["operation_id"]}).json()["operation"] == saved_receipt
            assert "fence_token" not in saved_receipt and "lease_owner" not in saved_receipt
            expected_reference = "imported-latest"
        legacy = client.get(f"/api/v54/projects/{project_id}/algorithms/{algorithm_id}/iteration-base")
        assert legacy.status_code == 200, legacy.text
        assert legacy.json()["base"]["version_id"] == "imported-latest"
        assert not platform.shared_task_repository().list(project_id=project_id, kinds=(TaskKind.TRAINING,), limit=5).items
        response = client.post(f"/api/v12/projects/{project_id}/train/start", json=payload)
        assert response.status_code == 202, response.text
        frozen = _freeze_admitted_training(platform, payload["task_id"])
        assert frozen["base_version_id"] == "imported-latest"
        assert frozen["reference_version_id"] == expected_reference
        assert frozen["base_model_sha256"] == digest
        assert frozen["base_model_reference"] == ready["version"]["pretrained_model_path"]
        assert frozen["base_selection_reason"] == "latest_external_pretrained_version"
        if not after_retirement:
            local_preflight = client.get(preflight_url, params=selection)
            assert local_preflight.status_code == 200, local_preflight.text
            local_report = local_preflight.json()
            assert {"kind":"FROZEN_TRAINING_CACHE", "count":1} in local_report["cache_references"]
            assert not any(row.get("kind") == "WEIGHT_DOWNLOAD_AUTHORIZED" for row in local_report["cache_references"])
            assert local_report["cache_reference_state"] == "UNKNOWN"
            assert "VERSION_FROZEN_BY_TASK" in {item["code"] for item in local_report["blockers"]}
            foreign = client.post("/api/projects", json={
                "name":"isolated shared cache", "labels":[{"code":"fire", "display_name":"明火"}],
            })
            assert foreign.status_code in (200, 201), foreign.text
            foreign_pid = foreign.json()["id"]
            foreign_image = _upload_training_ready(client, foreign_pid, "cache-seed.jpg", (70, 110, 35))
            _, foreign_payload = _training_create_replay_fixture(client, (foreign_pid, foreign_image))
            foreign_aid = foreign_payload["algorithm_asset_id"]
            foreign_repo = open_algorithm_repository(platform.algorithms_file(foreign_pid))
            foreign_repo.attach_version(foreign_aid, {"id":"foreign-current", "version_no":"2.9"}, make_current=True)
            imported = next(row for row in repo.read_one(algorithm_id)["versions"] if row["id"] == "imported-latest")
            foreign_repo.attach_version(foreign_aid, {**imported, "id":"foreign-import"}, make_current=False)
            foreign_training = client.post(f"/api/v12/projects/{foreign_pid}/train/start", json=foreign_payload)
            assert foreign_training.status_code == 202, foreign_training.text
            foreign_frozen = _freeze_admitted_training(platform, foreign_payload["task_id"])
            assert foreign_frozen["base_model_reference"] == frozen["base_model_reference"]
            # Keep local historical evidence while the other project still has a live reference.
            cancelled = platform.shared_task_repository().request_cancel(payload["task_id"])
            assert cancelled.status.value == "CANCELLED"
            cache_report = client.get(preflight_url, params=selection)
            assert cache_report.status_code == 200, cache_report.text
            retirement = cache_report.json()
            assert {"kind":"HISTORICAL_FROZEN_TRAINING_CACHE", "count":1} in retirement["cache_references"]
            assert {"kind":"CROSS_PROJECT_FROZEN_TRAINING_CACHE", "count":1} in retirement["cache_references"]
            assert not any(row.get("kind") == "FROZEN_TRAINING_CACHE" for row in retirement["cache_references"])
            assert foreign_pid not in cache_report.text and foreign_payload["task_id"] not in cache_report.text
            assert retirement["cache_reference_state"] == "UNKNOWN"
        history = frozen["history_admission"]
        assert not history["parent_task_ids"]
        assert history["historical_independence"] == "assumed_unseen"
        assert history["unknown_parent_version_ids"] == [f"{algorithm_id}:imported-latest"]
        assert history["model_ancestry"][0]["external_version_id"] == "remote-latest"
        assert history["model_ancestry"][0]["external_weight_id"] == "weight-latest"
        assert len(platform.shared_task_repository().list(project_id=project_id, kinds=(TaskKind.TRAINING,), limit=5).items) == 1
        assert not any(item.get("sha256") == digest for item in platform.list_mother_model_assets()["items"])
    finally:
        server.shutdown()
        server.server_close()
        inventory.save_config(ModelArtifactConfigPayload(**previous_storage))

def test_sel01b_derived_train_reference_reaches_real_prepare(client, seeded_project, monkeypatch, tmp_path, isolated_training_runtime):
    """A derived seven-member selection reaches the real CPU prepare worker."""
    from uuid import uuid4
    import app as platform
    from platform_core.task_runtime import ArtifactStore, TaskRepository, Scheduler, TaskKind
    from platform_core.remote_training_tasks import TrainingPrepareHandler
    from platform_core.training_selection_reference import selection_context, read_selection

    repository = TaskRepository(tmp_path / 'tasks.sqlite3')
    artifacts = ArtifactStore(tmp_path / 'artifacts')
    monkeypatch.setattr(platform, 'shared_task_repository', lambda: repository)
    monkeypatch.setattr(platform, 'shared_task_artifacts', lambda: artifacts)
    project_id, request = _training_create_replay_fixture(client, seeded_project)
    from platform_core.training_material_usage import TrainingMaterialUsage
    usage_repository = TaskRepository(platform.DATA_DIR / 'task_runtime' / 'tasks.sqlite3')
    usage = TrainingMaterialUsage(usage_repository)
    with usage._connect() as database:
        prior = database.execute("SELECT COUNT(*) FROM tasks WHERE project_id = ? AND kind = 'TRAINING'", (project_id,)).fetchone()[0]
    assert prior == 0
    usage.mark_coverage(project_id, request['algorithm_asset_id'], complete=True)
    train = list(request['train_image_ids'])
    for index in range(6):
        train.append(_upload_training_ready(client, project_id, f'sel01b-{index}.jpg',
                                             (20 + index * 15, 50 + index * 10, 120))['id'])
    test_ids = list(request['test_image_ids'])
    for index in range(2):
        test_ids.append(_upload_training_ready(client, project_id, f'sel01b-test-{index}.jpg',
                                               (170 + index * 10, 35, 40 + index * 20))['id'])
    platform.material_store(project_id).patch({
        **{image_id: {'filename': f'sel01b-train-{i}.jpg'} for i, image_id in enumerate(train)},
        **{image_id: {'filename': f'sel01b-test-{i}.jpg'} for i, image_id in enumerate(test_ids)},
    })
    endpoint = f'/api/v62/projects/{project_id}/training-materials'
    scope = {**request, 'role': 'train', 'query': 'sel01b-train-'}
    parent = client.post(endpoint + '/selection-reference', json=scope)
    assert parent.status_code == 200, parent.text
    assert parent.json()['count'] == 8
    context = selection_context(platform.DATA_DIR, project_id, scope, 'train')
    keys = ('repository_revision', 'annotation_revision', 'usage_revision',
            'negative_pool_revision', 'negative_confirmation_revision')
    derived = client.post(endpoint + '/selection-derive', json={
        **scope, 'parent_ref': parent.json()['selection_ref'], 'excluded_image_ids': [train[-1]],
        'expected_revisions': dict(zip(keys, context['revisions'])),
        'confirm': True, 'request_id': str(uuid4()),
    })
    assert derived.status_code == 200, derived.text
    selected = set(read_selection(platform.DATA_DIR, derived.json()['selection_ref'], context))
    assert selected == set(train[:-1]) and len(selected) == 7
    test_scope = {**request, 'role': 'test', 'query': 'sel01b-test-'}
    test_parent = client.post(endpoint + '/selection-reference', json=test_scope)
    assert test_parent.status_code == 200, test_parent.text
    assert test_parent.json()['count'] == 3
    test_context = selection_context(platform.DATA_DIR, project_id, test_scope, 'test')
    test_derived = client.post(endpoint + '/selection-derive', json={
        **test_scope, 'parent_ref': test_parent.json()['selection_ref'],
        'excluded_image_ids': [test_ids[-1]],
        'expected_revisions': dict(zip(keys, test_context['revisions'])),
        'confirm': True, 'request_id': str(uuid4()),
    })
    assert test_derived.status_code == 200, test_derived.text
    selected_test = set(read_selection(platform.DATA_DIR, test_derived.json()['selection_ref'], test_context))
    assert selected_test == set(test_ids[:-1]) and selected.isdisjoint(selected_test)
    started = client.post(f'/api/v12/projects/{project_id}/train/start', json={
        **request, 'train_image_ids': [], 'train_selection_ref': derived.json()['selection_ref'],
        'test_image_ids': [], 'test_selection_ref': test_derived.json()['selection_ref'],
        'device': 'cpu', 'admission_mode': 'background',
    })
    assert started.status_code == 202, started.text
    parent_id = started.json()['task']['id']
    prepare_id = started.json()['preparation_task_id']
    handler = TrainingPrepareHandler(platform.DATA_DIR)
    monkeypatch.setattr(handler, '_resolve_local_resources', lambda _context, _target, payload, *_args: payload)
    assert Scheduler(repository, artifacts, 'sel01b-worker',
                     {TaskKind.TRAINING_PREPARE: handler}, {'training.prepare'}).run_once()
    assert repository.get(prepare_id).status.value == 'SUCCEEDED'
    payload = artifacts.read_json(parent_id, repository.get(parent_id).payload_ref)
    assert payload['test_selection_ref'] == test_derived.json()['selection_ref']
    frozen = artifacts.read_json(parent_id, payload['input_freeze_ref'])
    split = frozen['split']
    assert set(split['train_image_ids']) | set(split.get('validation_image_ids') or []) == selected
    assert set(split['test_image_ids']) == selected_test
    assert test_ids[-1] not in set(split['test_image_ids'])
    assert train[-1] not in set(split['train_image_ids']) | set(split.get('validation_image_ids') or [])


def test_sel02b_union_references_reach_real_prepare(client, seeded_project, monkeypatch, tmp_path, isolated_training_runtime):
    """A mixed frozen selection reaches the report and automatic cleanup through one task."""
    from uuid import uuid4

    import app as platform
    from platform_core import training_tasks
    from platform_core.annotation_repository import open_annotation_repository
    from platform_core.negative_pool import open_negative_pool
    from platform_core.remote_training_tasks import TrainingPrepareHandler
    from platform_core.task_runtime import ArtifactStore, Scheduler, TaskKind, TaskRepository, TaskStatus
    from platform_core.training_material_usage import TrainingMaterialUsage
    from platform_core.training_workspace_lifecycle import TrainingWorkspaceLifecycle

    repository = TaskRepository(tmp_path / 'tasks.sqlite3')
    artifacts = ArtifactStore(tmp_path / 'artifacts')
    monkeypatch.setattr(platform, 'shared_task_repository', lambda: repository)
    monkeypatch.setattr(platform, 'shared_task_artifacts', lambda: artifacts)
    project_id, request = _training_create_replay_fixture(client, seeded_project)
    request.update(history_policy='new_for_algorithm', epochs=1, imgsz=128)
    TaskRepository(platform.DATA_DIR / 'task_runtime' / 'tasks.sqlite3')
    usage = TrainingMaterialUsage(platform.DATA_DIR / 'task_runtime' / 'tasks.sqlite3')
    usage.mark_coverage(project_id, request['algorithm_asset_id'], complete=True)
    materials = platform.material_store(project_id)
    historical_positive = _upload_training_ready(client, project_id, 'sel02b-positive-historical.jpg', (77, 101, 143))['id']
    materials.patch({image_id: {'filename': f'sel02b-positive-{index}.jpg'}
                     for index, image_id in enumerate(request['train_image_ids'])})

    def upload_negative(name: str, color: tuple[int, int, int]) -> dict:
        image = client.post(
            f'/api/projects/{project_id}/images',
            files=[('files', (name, _image_bytes(color), 'image/jpeg'))],
            data={'dataset_id': 'default'},
        ).json()['uploaded'][0]
        open_annotation_repository(materials.project_path).upsert(
            image['id'], boxes=[], annotation_state='confirmed_empty', annotation_scope=['fire'])
        materials.patch({image['id']: {'processing_status': 'processed'}})
        return image

    train_negative = upload_negative('sel02b-bg-train.jpg', (12, 120, 60))
    test_negative = upload_negative('sel02b-bg-test.jpg', (120, 12, 60))
    pool = open_negative_pool(materials)
    category_id = pool.category(name='验收背景')['id']
    pool.members(
        [train_negative['id'], test_negative['id']], action='add',
        category_ids=[category_id], require_empty_gt=True)
    historical_task = f"historical-{request['task_id']}"
    usage.record_selected(project_id, request['algorithm_asset_id'], historical_task, {
        'snapshot_id': 'sel02b-history',
        'images': [{'image_id': image_id, 'role': 'train',
                    'content_sha256': materials.get(image_id)['content_sha256']}
                   for image_id in (historical_positive, test_negative['id'])],
    })
    usage.record_execution(historical_task, first_batch=True, completed_epoch=True)

    endpoint = f'/api/v62/projects/{project_id}/training-materials'
    picker_context = {key: request[key] for key in ('algorithm_asset_id', 'framework', 'train_labels', 'history_policy')}
    positive_scope = {**picker_context, 'role': 'train', 'query': 'sel02b-positive-', 'annotation_state': 'annotated'}
    negative_scope = {**picker_context, 'role': 'train', 'negative_pool_only': True, 'negative_pool_scope': 'project',
                      'negative_category_ids': [category_id], 'sample_role': 'confirmed_negative'}
    positive_page = client.post(endpoint + '/role-page', json={**positive_scope, 'sample_role': 'positive', 'browse_only': False})
    assert positive_page.status_code == 200, positive_page.text
    assert {row['id'] for row in positive_page.json()['items']} == set(request['train_image_ids'])
    negative_page = client.post(endpoint + '/role-page', json={**negative_scope, 'browse_only': False})
    assert negative_page.status_code == 200, negative_page.text
    assert [(row['id'], row['box_count']) for row in negative_page.json()['items']] == [(train_negative['id'], 0)]
    positive_ref = client.post(endpoint + '/selection-reference', json=positive_scope)
    negative_ref = client.post(endpoint + '/selection-reference', json=negative_scope)
    assert positive_ref.status_code == 200 and positive_ref.json()['count'] == 2, positive_ref.text
    assert negative_ref.status_code == 200 and negative_ref.json()['count'] == 1, negative_ref.text
    train_union = {**request, 'role': 'train', 'source_refs': [
        {'kind': 'ordinary', 'selection_ref': positive_ref.json()['selection_ref']},
        {'kind': 'project', 'selection_ref': negative_ref.json()['selection_ref']},
    ]}
    train_response = client.post(endpoint + '/selection-union',
                                 json={**train_union, 'request_id': str(uuid4())})
    assert train_response.status_code == 200, train_response.text
    assert train_response.json()['count'] == len(request['train_image_ids']) + 1

    # A negative-pool member may never enter Test. The new contract refuses the
    # Test union itself; a legacy frozen reference (written by the internal owner)
    # must still be refused at creation, so old evidence cannot be consumed.
    forbidden_test_union = {key: value for key, value in request.items()
                            if key not in {'test_image_ids', 'test_selection_ref'}}
    forbidden_test_union.update(role='test', positive_ids=list(request['test_image_ids']),
                                train_selection_ref=train_response.json()['selection_ref'])
    forbidden = client.post(endpoint + '/selection-union',
                            json={**forbidden_test_union, 'negative_ids': [test_negative['id']],
                                  'request_id': str(uuid4())})
    assert forbidden.status_code == 422, forbidden.text
    assert '仅可用于训练' in forbidden.text
    from platform_core.training_selection_reference import freeze_selection, selection_context
    legacy_context = selection_context(platform.DATA_DIR, project_id,
                                       {**request, 'role': 'test'}, 'test')
    legacy_ref = freeze_selection(platform.DATA_DIR, legacy_context,
                                  [test_negative['id']], request_id=str(uuid4()))
    blocked = client.post(f'/api/v12/projects/{project_id}/train/start', json={
        **request, 'train_image_ids': [],
        'train_selection_ref': train_response.json()['selection_ref'],
        'test_image_ids': [], 'test_selection_ref': legacy_ref['selection_ref'],
        'device': 'cpu', 'admission_mode': 'background',
    })
    assert blocked.status_code == 400, blocked.text
    assert 'TRAINING_NEGATIVE_POOL_EVAL_CONFLICT' in blocked.text

    test_union = {key: value for key, value in request.items()
                  if key not in {'test_image_ids', 'test_selection_ref'}}
    test_union.update(role='test', positive_ids=list(request['test_image_ids']),
                      train_selection_ref=train_response.json()['selection_ref'])
    test_response = client.post(endpoint + '/selection-union',
                                json={**test_union, 'request_id': str(uuid4())})
    assert test_response.status_code == 200, test_response.text
    assert test_response.json()['count'] == len(request['test_image_ids'])

    started = client.post(f'/api/v12/projects/{project_id}/train/start', json={
        **request, 'train_image_ids': [],
        'train_selection_ref': train_response.json()['selection_ref'],
        'test_image_ids': [], 'test_selection_ref': test_response.json()['selection_ref'],
        'device': 'cpu', 'admission_mode': 'background',
    })
    assert started.status_code == 202, started.text
    parent_id = started.json()['task']['id']
    prepare_id = started.json()['preparation_task_id']
    handler = TrainingPrepareHandler(platform.DATA_DIR)

    def resolve_fixture_resources(context, target, payload, *_args):
        resolved = {'resource_strategy': payload.get('resource_strategy') or 'auto',
                    'resolved_batch': 2, 'resolved_workers': 0, 'resolved_cache': False}
        context.artifacts.atomic_write_json(target.task_id, 'resolved-resources.json', resolved)
        return {**payload, 'resolved_resources': resolved, **resolved}

    monkeypatch.setattr(handler, '_resolve_local_resources', resolve_fixture_resources)
    assert Scheduler(repository, artifacts, 'sel02b-worker',
                     {TaskKind.TRAINING_PREPARE: handler}, {'training.prepare'}).run_once()
    prepared = repository.get(prepare_id)
    assert prepared.status is TaskStatus.SUCCEEDED, prepared.error
    payload = artifacts.read_json(parent_id, repository.get(parent_id).payload_ref)
    assert payload['train_selection_ref'] == train_response.json()['selection_ref']
    assert payload['test_selection_ref'] == test_response.json()['selection_ref']
    frozen = artifacts.read_json(parent_id, payload['input_freeze_ref'])
    split = frozen['split']
    train_members = set(split['train_image_ids']) | set(split.get('validation_image_ids') or [])
    assert train_members == set(request['train_image_ids']) | {train_negative['id']}
    assert set(split['test_image_ids']) == set(request['test_image_ids'])
    assert set(split.get('train_only_image_ids') or []) == {train_negative['id']}
    assert split['test_image_ids'] and not set(split['test_image_ids']) & {
        train_negative['id'], test_negative['id']}
    assert train_members.isdisjoint(split['test_image_ids'])
    assert payload['training_input_state'] == 'READY'
    bundle = artifacts.artifact_path(parent_id, 'work/bundle')
    assert not bundle.exists()
    project = platform.project_dir(project_id)
    original_paths = [project / materials.get(image_id)['object_key']
                      for image_id in train_members | set(split['test_image_ids'])]
    originals = {path: path.read_bytes() for path in original_paths}

    def complete_fixture_training(context, argv, job_file):
        assert context.task.task_id == parent_id
        assert argv[argv.index('--device') + 1] == 'cpu'
        manifest = artifacts.read_json(parent_id, 'work/bundle/manifest.json')
        assert [row['image_id'] for row in manifest['splits']['test']] == split['test_image_ids']
        for role, members in manifest['splits'].items():
            for row in members:
                labels = (bundle / row['label_ref']).read_text(encoding='utf-8').strip()
                if row['image_id'] == train_negative['id']:
                    assert role == 'train' and labels == ''
                else:
                    assert labels.startswith('0 ')
                if role == 'test':
                    assert row['label_ref'].startswith('evaluation/ground_truth/test/')
        model = project / 'models' / 'isolated-worker-result.pt'
        model.parent.mkdir(exist_ok=True)
        model.write_bytes(b'fixture model evidence')
        job = json.loads(job_file.read_text(encoding='utf-8'))
        job.update(status='done', artifact_verified=True, verified_models=[str(model)], best_path=str(model),
                   training_outcome='completed', finished_at='2026-09-15T01:02:03+00:00',
                   training_report={'metrics': {'metrics/mAP50(B)': .83},
                                    'test_result': {'status': 'succeeded', 'image_count': len(manifest['splits']['test']),
                                                    'metrics': {'metrics/mAP50(B)': .65}}})
        job_file.write_text(json.dumps(job), encoding='utf-8')
        return job

    monkeypatch.setattr(training_tasks, 'validate_training_device', lambda _python, device: {
        'requested_device': device, 'assigned_device': device, 'actual_device': device,
        'torch_version': 'isolated fixture', 'cuda_available': False, 'gpus': [],
    })
    assert Scheduler(repository, artifacts, 'sel02b-trainer', {TaskKind.TRAINING: training_tasks.TrainingHandler(
        platform.DATA_DIR, process_runner=complete_fixture_training)}, {'training.ultralytics'}).run_once()
    completed = repository.get(parent_id)
    assert completed.status is TaskStatus.SUCCEEDED, completed.error
    result = artifacts.read_json(parent_id, completed.result_ref)
    assert result['snapshot_id'] == frozen['snapshot_id']
    assert result['counts'] == {'train': 2, 'validation': 1, 'test': 1, 'total': 4}
    report_url = f'/api/v44/projects/{project_id}/jobs/{parent_id}/report'
    before = client.get(report_url, params={'reader_view': 'true'})
    assert before.status_code == 200, before.text
    report = before.json()
    assert report['source'] == 'DURABLE_FINALIZED'
    assert report['job_id'] == parent_id and report['version_id']
    assert report['val_metrics']['map50'] == .83 and report['test_metrics']['map50'] == .65
    assert report['sample_distribution'] == {
        'train': {'positive': 1, 'confirmed_negative': 1},
        'validation': {'positive': 1, 'confirmed_negative': 0},
        'test': {'positive': 1, 'confirmed_negative': 0},
    }

    lifecycle = TrainingWorkspaceLifecycle(platform.DATA_DIR, repository, artifacts)
    assert lifecycle.inspect(project_id, parent_id)['eligible'] is True
    assert lifecycle.maintain() == {'examined': 1, 'deleted': 1}
    receipt = artifacts.read_json(parent_id, 'workspace-cleanup.json')
    assert receipt['status'] == 'deleted' and receipt['actor'] == 'automatic-workspace-maintenance'
    assert receipt['snapshot_id'] == frozen['snapshot_id'] and receipt['attempt'] == completed.attempt
    assert not bundle.exists() and not (bundle.parent / '.bundle-reclaim').exists()
    assert artifacts.artifact_path(parent_id, result['verified_models'][0]['ref']).is_file()
    assert {path: path.read_bytes() for path in original_paths} == originals
    after = client.get(report_url, params={'reader_view': 'true'})
    assert after.status_code == 200, after.text
    for field in ('source', 'job_id', 'version_id', 'val_metrics', 'test_metrics', 'sample_distribution'):
        assert after.json()[field] == report[field]


def test_sel03_multi_source_union_references_reach_real_prepare(
    client, seeded_project, monkeypatch, tmp_path, isolated_training_runtime,
):
    """Independently frozen ordinary and pool sources are combined and consumed."""
    from uuid import uuid4

    import app as platform
    from platform_core.annotation_repository import open_annotation_repository
    from platform_core.negative_pool import open_negative_pool
    from platform_core.remote_training_tasks import TrainingPrepareHandler
    from platform_core.task_runtime import ArtifactStore, Scheduler, TaskKind, TaskRepository
    from platform_core.training_material_usage import TrainingMaterialUsage
    from platform_core.training_selection_reference import selection_context

    repository = TaskRepository(tmp_path / 'tasks.sqlite3')
    artifacts = ArtifactStore(tmp_path / 'artifacts')
    monkeypatch.setattr(platform, 'shared_task_repository', lambda: repository)
    monkeypatch.setattr(platform, 'shared_task_artifacts', lambda: artifacts)
    project_id, request = _training_create_replay_fixture(client, seeded_project)
    TaskRepository(platform.DATA_DIR / 'task_runtime' / 'tasks.sqlite3')
    TrainingMaterialUsage(platform.DATA_DIR / 'task_runtime' / 'tasks.sqlite3').mark_coverage(
        project_id, request['algorithm_asset_id'], complete=True)

    def upload_negative(name: str, color: tuple[int, int, int]) -> dict:
        image = client.post(
            f'/api/projects/{project_id}/images',
            files=[('files', (name, _image_bytes(color), 'image/jpeg'))],
            data={'dataset_id': 'default'},
        ).json()['uploaded'][0]
        store = platform.material_store(project_id)
        open_annotation_repository(store.project_path).upsert(
            image['id'], boxes=[], annotation_state='confirmed_empty', annotation_scope=['fire'])
        store.patch({image['id']: {'processing_status': 'processed'}})
        return image

    train_negative = upload_negative('sel03-bg-train.jpg', (9, 99, 33))
    test_negative = upload_negative('sel03-bg-test.jpg', (99, 9, 33))
    extra_train = [
        _upload_training_ready(client, project_id, 'sel03-train-a.jpg', (30, 130, 70)),
        _upload_training_ready(client, project_id, 'sel03-train-b.jpg', (40, 140, 80)),
    ]
    pool = open_negative_pool(platform.material_store(project_id))
    pool.members([train_negative['id'], test_negative['id']], action='add',
                 algorithm_id=request['algorithm_asset_id'], require_empty_gt=True)

    endpoint = f'/api/v62/projects/{project_id}/training-materials'
    base = {**request, 'train_labels': ['fire'], 'history_policy': 'include_history'}

    def freeze(payload):
        return client.post(endpoint + '/selection-reference',
                           json={**payload, 'request_id': str(uuid4())})

    train_ordinary = freeze({**base, 'role': 'train', 'query': 'sel03-train'})
    assert train_ordinary.status_code == 200, train_ordinary.text
    assert train_ordinary.json()['count'] == 2
    train_pool = freeze({**base, 'role': 'train', 'negative_pool_only': True,
                         'negative_pool_scope': 'algorithm'})
    assert train_pool.status_code == 200, train_pool.text
    assert train_pool.json()['count'] == 2
    train_context = selection_context(platform.DATA_DIR, project_id,
                                      {**base, 'role': 'train',
                                       'negative_pool_only': True,
                                       'negative_pool_scope': 'algorithm'}, 'train')
    keys = ('repository_revision', 'annotation_revision', 'usage_revision',
            'negative_pool_revision', 'negative_confirmation_revision')
    train_child = client.post(endpoint + '/selection-derive', json={
        **base, 'role': 'train', 'negative_pool_only': True,
        'negative_pool_scope': 'algorithm',
        'parent_ref': train_pool.json()['selection_ref'],
        'excluded_image_ids': [test_negative['id']],
        'expected_revisions': dict(zip(keys, train_context['revisions'])),
        'confirm': True, 'request_id': str(uuid4()),
    })
    assert train_child.status_code == 200, train_child.text
    assert train_child.json()['count'] == 1
    train_union = client.post(endpoint + '/selection-union', json={
        **base, 'role': 'train',
        'source_refs': [
            {'kind': 'ordinary', 'selection_ref': train_ordinary.json()['selection_ref']},
            {'kind': 'algorithm', 'selection_ref': train_child.json()['selection_ref']},
        ],
        'request_id': str(uuid4()),
    })
    assert train_union.status_code == 200, train_union.text

    test_ordinary = freeze({**base, 'role': 'test', 'query': 'idempotent-test'})
    assert test_ordinary.status_code == 200, test_ordinary.text
    # A pool-sourced Test freeze is refused outright now. To prove creation still
    # fails closed for an *old* reference, the internal owner writes one directly.
    test_pool = freeze({**base, 'role': 'test', 'negative_pool_only': True,
                        'negative_pool_scope': 'project'})
    assert test_pool.status_code == 422, test_pool.text
    assert '仅可用于训练' in test_pool.text
    from platform_core.training_selection_reference import freeze_selection
    legacy_context = selection_context(platform.DATA_DIR, project_id,
                                       {**base, 'role': 'test'}, 'test')
    legacy_ref = freeze_selection(platform.DATA_DIR, legacy_context,
                                  [train_negative['id']], request_id=str(uuid4()))
    blocked = client.post(f'/api/v12/projects/{project_id}/train/start', json={
        **request, 'history_policy': 'include_history', 'train_image_ids': [],
        'train_selection_ref': train_union.json()['selection_ref'],
        'test_image_ids': [], 'test_selection_ref': legacy_ref['selection_ref'],
        'device': 'cpu', 'admission_mode': 'background',
    })
    assert blocked.status_code == 400, blocked.text
    assert 'TRAINING_NEGATIVE_POOL_EVAL_CONFLICT' in blocked.text

    test_union_payload = {key: value for key, value in base.items()
                          if key not in {'test_image_ids', 'test_selection_ref'}}

    test_union = client.post(endpoint + '/selection-union', json={
        **test_union_payload, 'role': 'test',
        'source_refs': [
            {'kind': 'ordinary', 'selection_ref': test_ordinary.json()['selection_ref']},
        ],
        'train_selection_ref': train_union.json()['selection_ref'],
        'request_id': str(uuid4()),
    })
    assert test_union.status_code == 200, test_union.text

    started = client.post(f'/api/v12/projects/{project_id}/train/start', json={
        **request, 'history_policy': 'include_history', 'train_image_ids': [],
        'train_selection_ref': train_union.json()['selection_ref'],
        'test_image_ids': [], 'test_selection_ref': test_union.json()['selection_ref'],
        'device': 'cpu', 'admission_mode': 'background',
    })
    assert started.status_code == 202, started.text
    parent_id = started.json()['task']['id']
    prepare_id = started.json()['preparation_task_id']
    handler = TrainingPrepareHandler(platform.DATA_DIR)
    monkeypatch.setattr(handler, '_resolve_local_resources',
                        lambda _context, _target, payload, *_args: payload)
    assert Scheduler(repository, artifacts, 'sel03-worker',
                     {TaskKind.TRAINING_PREPARE: handler}, {'training.prepare'}).run_once()
    assert repository.get(prepare_id).status.value == 'SUCCEEDED', repository.get(prepare_id).error
    payload = artifacts.read_json(parent_id, repository.get(parent_id).payload_ref)
    assert payload['train_selection_ref'] == train_union.json()['selection_ref']
    assert payload['test_selection_ref'] == test_union.json()['selection_ref']
    frozen = artifacts.read_json(parent_id, payload['input_freeze_ref'])
    split = frozen['split']
    train_members = set(split['train_image_ids']) | set(split.get('validation_image_ids') or [])
    assert train_members == {extra_train[0]['id'], extra_train[1]['id'],
                             train_negative['id']}
    assert set(split['test_image_ids']) == {request['test_image_ids'][0]}
    assert set(split.get('train_only_image_ids') or []) == {train_negative['id']}
    assert train_members.isdisjoint(split['test_image_ids'])
    assert test_negative['id'] not in train_members | set(split['test_image_ids'])

def test_pool_negatives_materialize_as_train_only_backgrounds(
    client, seeded_project, monkeypatch, tmp_path, isolated_training_runtime,
):
    """Public + algorithm pool negatives reach the real YOLO dataset as Train-only."""
    from uuid import uuid4

    import app as platform
    from platform_core.annotation_repository import open_annotation_repository
    from platform_core.negative_pool import open_negative_pool
    from platform_core.remote_training_tasks import TrainingPrepareHandler
    from platform_core.task_runtime import ArtifactStore, Scheduler, TaskKind, TaskRepository
    from platform_core.training_material_usage import TrainingMaterialUsage
    from platform_core.training_splits import SplitRequest, build_split_manifest
    from platform_core.training_tasks import (
        materialize_portable_dataset, resolve_training_input_freeze,
    )

    repository = TaskRepository(tmp_path / 'tasks.sqlite3')
    artifacts = ArtifactStore(tmp_path / 'artifacts')
    monkeypatch.setattr(platform, 'shared_task_repository', lambda: repository)
    monkeypatch.setattr(platform, 'shared_task_artifacts', lambda: artifacts)
    project_id, request = _training_create_replay_fixture(client, seeded_project)
    TaskRepository(platform.DATA_DIR / 'task_runtime' / 'tasks.sqlite3')
    TrainingMaterialUsage(platform.DATA_DIR / 'task_runtime' / 'tasks.sqlite3').mark_coverage(
        project_id, request['algorithm_asset_id'], complete=True)

    store = platform.material_store(project_id)
    annotations = open_annotation_repository(store.project_path)

    def upload_negative(name: str, color: tuple[int, int, int]) -> dict:
        image = client.post(
            f'/api/projects/{project_id}/images',
            files=[('files', (name, _image_bytes(color), 'image/jpeg'))],
            data={'dataset_id': 'default'},
        ).json()['uploaded'][0]
        annotations.upsert(image['id'], boxes=[], annotation_state='confirmed_empty',
                           annotation_scope=['fire'])
        store.patch({image['id']: {'processing_status': 'processed'}})
        return image

    public_negative = upload_negative('fp01-public-pool-bg.jpg', (5, 45, 95))
    algorithm_negative = upload_negative('fp01-algorithm-pool-bg.jpg', (95, 45, 5))
    pool = open_negative_pool(store)
    # Public-pool provenance: joined without an algorithm tier, then attributed to
    # this algorithm during negative review, exactly like the picker flow.
    pool.members([public_negative['id']], action='add', require_empty_gt=True)
    pool.members([public_negative['id']], algorithm_id=request['algorithm_asset_id'])
    # Algorithm-pool provenance: joined directly at the current algorithm tier.
    pool.members([algorithm_negative['id']], action='add',
                 algorithm_id=request['algorithm_asset_id'], require_empty_gt=True)

    started = client.post(f'/api/v12/projects/{project_id}/train/start', json={
        **request, 'task_id': 'train_' + uuid4().hex[:20],
        'train_image_ids': [*request['train_image_ids'],
                            public_negative['id'], algorithm_negative['id']],
        'device': 'cpu', 'admission_mode': 'background',
    })
    assert started.status_code == 202, started.text
    parent_id = started.json()['task']['id']
    prepare_id = started.json()['preparation_task_id']
    handler = TrainingPrepareHandler(platform.DATA_DIR)
    monkeypatch.setattr(handler, '_resolve_local_resources',
                        lambda _context, _target, payload, *_args: payload)
    assert Scheduler(repository, artifacts, 'fp01-worker',
                     {TaskKind.TRAINING_PREPARE: handler}, {'training.prepare'}).run_once()
    assert repository.get(prepare_id).status.value == 'SUCCEEDED', repository.get(prepare_id).error

    stored = artifacts.read_json(parent_id, repository.get(parent_id).payload_ref)
    frozen = artifacts.read_json(parent_id, stored['input_freeze_ref'])
    split = frozen['split']
    split_request = SplitRequest.from_payload(stored)
    rows, _schema, manifest, snapshot = resolve_training_input_freeze(
        frozen, split_request, seed=int(stored.get('seed') or 0))
    roles = {role: set(ids) for role, ids in manifest.ids.items()}
    negative_ids = {public_negative['id'], algorithm_negative['id']}
    assert negative_ids <= roles['train']
    assert not negative_ids & (roles['validation'] | roles['test'])
    assert roles['test'] == set(request['test_image_ids'])
    assert roles['validation']
    assert set(split.get('train_only_image_ids') or []) == negative_ids
    assert manifest.counts['total'] == sum(len(value) for value in roles.values())
    # The frozen contract reproduces deterministically from the same truth.
    _again_rows, _again_schema, again_manifest, _again_snapshot = resolve_training_input_freeze(
        frozen, split_request, seed=int(stored.get('seed') or 0))
    assert again_manifest.ids == manifest.ids
    assert again_manifest.counts == manifest.counts

    snapshot_by_id = {row['image_id']: row for row in snapshot['images']}
    output = materialize_portable_dataset(
        tmp_path / 'fp01-dataset', snapshot, rows,
        lambda row: store.project_path / 'uploads' / row['stored_name'],
        safety_reserve_bytes=0)
    for negative_id in negative_ids:
        role = snapshot_by_id[negative_id]['role']
        assert role == 'train'
        label = output / f'dataset/labels/{role}/{negative_id}.txt'
        assert label.read_text() == ''
    for positive_id in request['train_image_ids']:
        role = snapshot_by_id[positive_id]['role']
        label = output / f'dataset/labels/{role}/{positive_id}.txt'
        assert label.read_text().strip().startswith('0 '), (positive_id, label.read_text())


def test_an_algorithm_pool_negative_needs_formal_or_task_level_confirmation(
    client, seeded_project,
):
    """Membership alone is refused; a legal task-level confirmation qualifies it."""
    from uuid import uuid4

    import app as platform
    from platform_core.annotation_repository import open_annotation_repository
    from platform_core.negative_pool import open_negative_pool
    from platform_core.training_label_tasks import (
        task_negative_context, task_negative_identity,
    )

    project_id, request = _training_create_replay_fixture(client, seeded_project)
    store = platform.material_store(project_id)
    image = client.post(
        f'/api/projects/{project_id}/images',
        files=[('files', ('fp01-pool-confirm.jpg', _image_bytes((7, 77, 17)), 'image/jpeg'))],
        data={'dataset_id': 'default'},
    ).json()['uploaded'][0]
    annotations = open_annotation_repository(store.project_path)
    # Confirmed-empty GT without any review scope: only the task contract can
    # qualify it, never the pool membership itself.
    annotations.upsert(image['id'], boxes=[], annotation_state='confirmed_empty',
                       annotation_scope=[])
    store.patch({image['id']: {'processing_status': 'processed'}})
    open_negative_pool(store).members(
        [image['id']], action='add', algorithm_id=request['algorithm_asset_id'],
        require_empty_gt=True)
    payload = {**request, 'task_id': 'train_' + uuid4().hex[:20],
               'train_image_ids': [*request['train_image_ids'], image['id']]}
    refused = client.post(f'/api/v12/projects/{project_id}/train/start', json=payload)
    assert refused.status_code == 400, refused.text
    assert 'TRAINING_NEGATIVE_POOL_UNQUALIFIED' in refused.text
    assert platform.shared_task_repository().get(payload['task_id']) is None

    contract = {'algorithm_id': request['algorithm_asset_id'],
                'effective_label_codes': ['fire'], 'task_negative_confirmations': []}
    annotations.confirm_task_negatives(
        task_negative_context(contract),
        [task_negative_identity(
            {**annotations.get(image['id']), 'id': image['id'],
             'content_sha256': store.get(image['id'])['content_sha256']}, contract)],
        {'actor_id': 'fp01-suite'},
    )
    accepted = client.post(f'/api/v12/projects/{project_id}/train/start',
                           json={**payload, 'task_id': 'train_' + uuid4().hex[:20]})
    assert accepted.status_code == 202, accepted.text


def test_a_historical_base_version_is_refused_at_creation(client, seeded_project):
    """FP-02a at the HTTP boundary: the create endpoint answers 409, not 202."""
    from uuid import uuid4

    import app as platform
    from platform_core.algorithm_repository import open_algorithm_repository

    project_id, request = _training_create_replay_fixture(client, seeded_project)
    algorithm_id = request['algorithm_asset_id']
    catalog = open_algorithm_repository(platform.algorithms_file(project_id))
    model = platform.project_dir(project_id) / 'iteration-base.pt'
    model.write_bytes(b'iteration-base')
    for version_id in ('base-v0', 'base-v1'):
        catalog.attach_version(algorithm_id, {
            'id': version_id, 'version_name': version_id, 'version_no': version_id[-1],
            'training_status': 'SUCCEEDED', 'artifact_verified': True, 'trainable': True,
            'stored_path': str(model), 'framework': 'ultralytics',
            'train_labels': ['fire'],
            'label_schema': [{'code': 'fire', 'name': 'fire', 'class_id': 0}],
        })
    refused_task_id = 'train_' + uuid4().hex[:20]
    refused = client.post(f'/api/v12/projects/{project_id}/train/start', json={
        **request, 'task_id': refused_task_id, 'base_version_id': 'base-v0',
    })
    assert refused.status_code == 409, refused.text
    assert refused.json()['code'] == 'TRAINING_BASE_NOT_CURRENT', refused.text
    assert platform.shared_task_repository().get(refused_task_id) is None
    assert platform.shared_task_repository().get(refused.request.url.params.get('task_id') or '') is None
    accepted = client.post(f'/api/v12/projects/{project_id}/train/start', json={
        **request, 'task_id': 'train_' + uuid4().hex[:20], 'base_version_id': 'base-v1',
    })
    assert accepted.status_code == 202, accepted.text


def test_sel02b_cross_role_duplicate_content_is_rejected_for_union_references(
    client, seeded_project, monkeypatch, tmp_path, isolated_training_runtime,
):
    """The existing prepare owner, not just ID intersection, rejects a hash duplicate."""
    from uuid import uuid4

    import app as platform
    from platform_core.remote_training_tasks import TrainingPrepareHandler
    from platform_core.task_runtime import ArtifactStore, Scheduler, TaskKind, TaskRepository
    from platform_core.training_material_usage import TrainingMaterialUsage

    repository = TaskRepository(tmp_path / 'tasks.sqlite3')
    artifacts = ArtifactStore(tmp_path / 'artifacts')
    monkeypatch.setattr(platform, 'shared_task_repository', lambda: repository)
    monkeypatch.setattr(platform, 'shared_task_artifacts', lambda: artifacts)
    project_id, request = _training_create_replay_fixture(client, seeded_project)
    TaskRepository(platform.DATA_DIR / 'task_runtime' / 'tasks.sqlite3')
    TrainingMaterialUsage(platform.DATA_DIR / 'task_runtime' / 'tasks.sqlite3').mark_coverage(
        project_id, request['algorithm_asset_id'], complete=True)

    train_copy = _upload_training_ready(client, project_id, 'sel02b-dup-train.jpg', (222, 33, 44))
    test_copy = _upload_training_ready(client, project_id, 'sel02b-dup-test.jpg', (222, 33, 44))
    assert train_copy['content_sha256'] == test_copy['content_sha256']

    endpoint = f'/api/v62/projects/{project_id}/training-materials'
    train_union = {**request, 'role': 'train',
                   'positive_ids': [*request['train_image_ids'], train_copy['id']]}
    train_response = client.post(endpoint + '/selection-union',
                                 json={**train_union, 'request_id': str(uuid4())})
    assert train_response.status_code == 200, train_response.text
    test_union = {key: value for key, value in request.items()
                  if key not in {'test_image_ids', 'test_selection_ref'}}
    test_union.update(role='test',
                      positive_ids=[*request['test_image_ids'], test_copy['id']],
                      train_selection_ref=train_response.json()['selection_ref'])
    test_response = client.post(endpoint + '/selection-union',
                                json={**test_union, 'request_id': str(uuid4())})
    assert test_response.status_code == 200, test_response.text

    started = client.post(f'/api/v12/projects/{project_id}/train/start', json={
        **request, 'train_image_ids': [],
        'train_selection_ref': train_response.json()['selection_ref'],
        'test_image_ids': [], 'test_selection_ref': test_response.json()['selection_ref'],
        'device': 'cpu', 'admission_mode': 'background',
    })
    if started.status_code != 202:
        assert started.status_code in {409, 422}, started.text
        assert ('content hash' in started.text.lower()
                or 'CONTENT_HASH' in started.text), started.text
        return
    prepare_id = started.json()['preparation_task_id']
    handler = TrainingPrepareHandler(platform.DATA_DIR)
    monkeypatch.setattr(handler, '_resolve_local_resources',
                        lambda _context, _target, payload, *_args: payload)
    assert Scheduler(repository, artifacts, 'sel02b-dup-worker',
                     {TaskKind.TRAINING_PREPARE: handler}, {'training.prepare'}).run_once()
    record = repository.get(prepare_id)
    assert record.status.value != 'SUCCEEDED'
    assert ('content hash' in str(record.error or '').lower()
            or 'CONTENT_HASH' in str(record.error or '')), record.error




def test_non_default_public_mother_asset_reaches_training_prepare_freeze(client, seeded_project):
    import hashlib
    import app as platform
    from platform_core import mother_model_assets

    project_id, payload = _training_create_replay_fixture(client, seeded_project)
    model = platform.project_dir(project_id) / "custom-public-mother.pt"
    model.write_bytes(b"custom-non-default-public-mother" * 64)
    digest = hashlib.sha256(model.read_bytes()).hexdigest()
    asset = mother_model_assets.initial_asset(
        platform.DATA_DIR, model, digest, source="upload",
    )
    mother_model_assets.put_asset(platform.DATA_DIR, {
        "asset_id": asset["asset_id"], "name": model.name,
        "path": str(model.resolve()), "size_bytes": model.stat().st_size,
        "sha256": digest, "validation_status": "VERIFIED", "trainable": True,
        "public_mother_eligible": True, "public_mother_code": "",
        "public_mother_detail": "",
    })
    response = client.post(
        f"/api/v12/projects/{project_id}/train/start",
        json={**payload, "model": f"asset:{asset['asset_id']}"},
    )
    assert response.status_code == 202, response.text
    task_id = response.json()["task"]["task_id"]
    request = _freeze_admitted_training(platform, task_id)
    assert request["model"] == str(model.resolve())
    assert request["base_model_reference"] == str(model.resolve())
    assert request["base_model_sha256"] == digest
    assert request["base_version_id"] in (None, "")

def test_train_req_preserves_base_label_mapping_in_request_identity_and_frozen_payload(client, seeded_project):
    import app as platform

    project_id, payload = _training_create_replay_fixture(client, seeded_project)
    mapping = [
        {"source_class_id": 0, "source_name": "Fire", "target_code": "fire"},
        {"source_class_id": 1, "source_name": "Smoke", "target_code": "smoke"},
    ]
    response = client.post(
        f"/api/v12/projects/{project_id}/train/start",
        json={**payload, "base_label_mapping": mapping},
    )
    assert response.status_code == 202, response.text
    task_id = response.json()["task"]["task_id"]
    repository = platform.shared_task_repository()
    task = repository.get(task_id)
    assert task is not None
    frozen = platform.shared_task_artifacts().read_json(task_id, task.payload_ref, default={})
    assert frozen["base_label_mapping"] == mapping
    assert frozen["admission_request"]["base_label_mapping"] == mapping
    assert frozen["request_identity"]


def test_explicit_mother_mapping_freezes_mother_class_order_through_http_and_prepare(client, seeded_project, tmp_path):
    import hashlib
    import app as platform
    from platform_core import mother_model_assets

    project_id, seed_image = seeded_project
    fire = _mark_training_ready(client, project_id, seed_image)
    smoke_image = client.post(
        f"/api/projects/{project_id}/images",
        files=[("files", ("mapping-smoke.jpg", _image_bytes("teal"), "image/jpeg"))],
        data={"dataset_id": "default"},
    ).json()["uploaded"][0]
    smoke = _mark_training_ready(client, project_id, smoke_image, label="smoke", class_id=1)
    algorithm = client.post(
        f"/api/v12/projects/{project_id}/algorithms",
        json={"name": "母模型显式映射", "algorithm_type": "yolo_ultralytics"},
    ).json()["algorithm"]
    model = platform.project_dir(project_id) / "fire-smoke-mapped.pt"
    model.write_bytes(b"fire-smoke-mapped-mother" * 64)
    digest = hashlib.sha256(model.read_bytes()).hexdigest()
    asset = mother_model_assets.initial_asset(platform.DATA_DIR, model, digest, source="upload")
    mother_model_assets.put_asset(platform.DATA_DIR, {
        "asset_id": asset["asset_id"], "name": model.name, "path": str(model.resolve()),
        "size_bytes": model.stat().st_size, "sha256": digest,
        "validation_status": "VERIFIED", "trainable": True,
        "public_mother_eligible": True, "public_mother_code": "", "public_mother_detail": "",
        "names": ["Fire", "Smoke"], "nc": 2, "task": "detect", "framework": "ultralytics",
    })
    def add_second_label(image, label, class_id):
        current = client.get(f"/api/projects/{project_id}/annotations/{image['id']}").json()
        annotation = current["annotation"]
        boxes = [*annotation.get("boxes", []), {
            "class_id": class_id, "label": label,
            "x1": 20, "y1": 20, "x2": 70, "y2": 70,
        }]
        saved = client.post(
            f"/api/projects/{project_id}/annotations/{image['id']}",
            json={"boxes": boxes, "expected_version": annotation["version"],
                  "source_content_sha256": current["image"]["content_sha256"],
                  "reviewed_label_codes": ["fire", "smoke"]},
        )
        assert saved.status_code == 200, saved.text
    add_second_label(fire, "smoke", 1)
    add_second_label(smoke, "fire", 0)
    third = _upload_training_ready(client, project_id, "mapping-third.jpg", (12, 92, 31))
    add_second_label(third, "smoke", 1)
    fourth = _upload_training_ready(client, project_id, "mapping-fourth.jpg", (91, 12, 55))
    add_second_label(fourth, "smoke", 1)
    before_fire = client.get(f"/api/projects/{project_id}/annotations/{fire['id']}").json()["annotation"]
    before_smoke = client.get(f"/api/projects/{project_id}/annotations/{smoke['id']}").json()["annotation"]
    payload = {
        "framework": "ultralytics", "algorithm_asset_id": algorithm["id"],
        "model": f"asset:{asset['asset_id']}", "split_mode": "random_test_from_training_pool",
        "train_image_ids": [fire["id"], smoke["id"], third["id"], fourth["id"]], "test_image_ids": [],
        "experiment_percent": 20, "validation_percent": 20,
        "train_labels": ["smoke", "fire"],
        "base_label_mapping": [
            {"source_class_id": 0, "source_name": "Fire", "target_code": "fire"},
            {"source_class_id": 1, "source_name": "Smoke", "target_code": "smoke"},
        ],
        "advanced_label_config": [
            {"code": "fire", "class_id": 0, "output_name": "Fire"},
            {"code": "smoke", "class_id": 1, "output_name": "Smoke"},
        ],
    }
    response = client.post(f"/api/v12/projects/{project_id}/train/start", json=payload)
    assert response.status_code == 202, response.text
    task_id = response.json()["task"]["task_id"]
    _freeze_admitted_training(platform, task_id)
    frozen = platform.shared_task_artifacts().read_json(task_id, _frozen_input_ref(platform, task_id), default={})
    assert [row["code"] for row in frozen["label_schema"]] == ["fire", "smoke"]
    assert [row["class_id"] for row in frozen["label_schema"]] == [0, 1]
    contract = frozen["label_contract"]
    assert contract["base_model_original_names"] == ["Fire", "Smoke"]
    assert contract["base_model_class_relation"] == "explicit_mapping"
    assert [row["source_class_id"] for row in contract["base_model_label_mapping"]] == [0, 1]
    assert contract["effective_label_codes"] == ["fire", "smoke"]
    assert contract["model_output_names"] == ["Fire", "Smoke"]
    assert [row["output_name"] for row in frozen["label_schema"]] == ["Fire", "Smoke"]
    assert frozen["label_contract"]["advanced_label_config"] == [
        {"code": "fire", "class_id": 0, "output_name": "Fire"},
        {"code": "smoke", "class_id": 1, "output_name": "Smoke"},
    ]
    assert [row.get("display_name") for row in frozen["label_schema"]] == ["明火", "烟雾"]
    assert contract["base_model_label_mapping"][0]["target_name"] == "明火"
    assert contract["base_model_label_mapping"][1]["target_name"] == "烟雾"
    from platform_core.snapshots import build_snapshot
    from platform_core.training_tasks import materialize_portable_dataset
    from platform_core.training_splits import SplitManifest, SplitMode
    split = frozen["split"]
    material = platform.material_store(project_id)
    ids = {
        "train": tuple(split["train_image_ids"]),
        "validation": tuple(split.get("validation_image_ids") or []),
        "test": tuple(split.get("test_image_ids") or []),
    }
    all_ids = [*ids["train"], *ids["validation"], *ids["test"]]
    rows = []
    for image_id in all_ids:
        meta = material.get(image_id)
        rows.append({**meta, **platform.read_annotation(project_id, image_id), "id": image_id})
    manifest = SplitManifest(
        mode=SplitMode.INDEPENDENT_TEST_SET,
        ids=ids,
        counts={"train": len(ids["train"]), "validation": len(ids["validation"]),
                "test": len(ids["test"]), "total": len(all_ids)},
        requested={}, actual_ratios={key: len(value) / max(1, len(all_ids)) for key, value in ids.items()},
        groups={image_id: image_id for image_id in all_ids},
        content_hashes={row["id"]: row["content_sha256"] for row in rows},
        test_seed=1, validation_seed=2,
    )
    snapshot = build_snapshot(rows, manifest, frozen["label_schema"])
    def source(row):
        return platform.project_dir(project_id) / "uploads" / row["stored_name"]
    bundle = materialize_portable_dataset(tmp_path / "mapped-bundle", snapshot, rows,
                                           source, safety_reserve_bytes=0)
    import yaml
    data_yaml = yaml.safe_load((bundle / "dataset" / "data.yaml").read_text(encoding="utf-8"))
    assert data_yaml["names"] == {0: "Fire", 1: "Smoke"}
    observed = set()
    for image_id in split["train_image_ids"]:
        label = bundle / "dataset" / "labels" / "train" / f"{image_id}.txt"
        for line in label.read_text(encoding="utf-8").splitlines():
            observed.add(int(line.split()[0]))
    assert observed == {0, 1}
    assert client.get(f"/api/projects/{project_id}/annotations/{fire['id']}").json()["annotation"] == before_fire
    assert client.get(f"/api/projects/{project_id}/annotations/{smoke['id']}").json()["annotation"] == before_smoke
    assert hashlib.sha256(model.read_bytes()).hexdigest() == digest
    from uuid import uuid4
    invalid_names = client.post(
        f"/api/v12/projects/{project_id}/train/start",
        json={
            **payload,
            "task_id": "train_" + uuid4().hex[:24],
            "advanced_label_config": [
                {"code": "fire", "class_id": 0, "output_name": "Same"},
                {"code": "smoke", "class_id": 1, "output_name": "same"},
            ],
        },
    )
    assert invalid_names.status_code == 422
    incompatible = client.post(
        f"/api/v12/projects/{project_id}/train/start",
        json={
            **payload,
            "task_id": "train_" + uuid4().hex[:24],
            "advanced_label_config": [
                {"code": "smoke", "class_id": 0, "output_name": "Smoke"},
                {"code": "fire", "class_id": 1, "output_name": "Fire"},
            ],
        },
    )
    assert incompatible.status_code == 409
    assert "母模型" in incompatible.text or "class_id" in incompatible.text
    conflicting_task_id = "train_" + uuid4().hex[:24]
    conflicting = client.post(
        f"/api/v12/projects/{project_id}/train/start",
        json={
            **payload,
            "task_id": conflicting_task_id,
            "base_label_mapping": [
                {"source_class_id": 0, "source_name": "Fire", "target_code": "fire"},
                {"source_class_id": 1, "source_name": "Smoke", "target_code": "fire"},
            ],
        },
    )
    # A duplicate target is refused by the formal transfer plan before any
    # dataset materialization; the durable admission may defer that refusal to
    # the prepare phase, so both the coded error and a plain mapping message are
    # accepted - what must never happen is a silent remap.
    if conflicting.status_code == 202:
        try:
            _freeze_admitted_training(platform, conflicting.json()["task"]["task_id"])
        except Exception as error:
            assert (
                "TRANSFER_PLAN_MAPPING_DUPLICATE_TARGET" in str(error)
                or "映射" in str(error) or "label" in str(error).lower()
            ), str(error)
        else:
            raise AssertionError(
                "duplicate explicit mapping must fail before dataset materialization")
    else:
        assert conflicting.status_code in {400, 409}, conflicting.text
        assert platform.shared_task_repository().get(conflicting_task_id) is None


def test_official_class_count_change_allows_three_class_advanced_order_through_http_prepare(client, seeded_project):
    import hashlib
    import app as platform
    from platform_core import mother_model_assets

    project_id, payload = _training_create_replay_fixture(client, seeded_project)
    added = client.post(
        f"/api/projects/{project_id}/labels",
        json={"label": "water", "display_name": "水"},
    )
    assert added.status_code == 200, added.text
    image_ids = [*payload.get("train_image_ids", []), *payload.get("test_image_ids", [])]
    for image_id in image_ids:
        current = client.get(f"/api/projects/{project_id}/annotations/{image_id}").json()
        annotation = current["annotation"]
        boxes = [*annotation.get("boxes", [])]
        for code, class_id in (("smoke", 1), ("water", 2)):
            boxes.append({"class_id": class_id, "label": code,
                          "x1": 20, "y1": 20, "x2": 70, "y2": 70})
        saved = client.post(
            f"/api/projects/{project_id}/annotations/{image_id}",
            json={"boxes": boxes, "expected_version": annotation["version"],
                  "source_content_sha256": current["image"]["content_sha256"],
                  "reviewed_label_codes": ["fire", "smoke", "water"]},
        )
        assert saved.status_code == 200, saved.text
    model = platform.project_dir(project_id) / "official-80-class.pt"
    model.write_bytes(b"official-80-class-mother" * 64)
    digest = hashlib.sha256(model.read_bytes()).hexdigest()
    asset = mother_model_assets.initial_asset(platform.DATA_DIR, model, digest, source="upload")
    mother_model_assets.put_asset(platform.DATA_DIR, {
        "asset_id": asset["asset_id"], "name": model.name, "path": str(model.resolve()),
        "size_bytes": model.stat().st_size, "sha256": digest,
        "validation_status": "VERIFIED", "trainable": True,
        "public_mother_eligible": True, "public_mother_code": "", "public_mother_detail": "",
        "names": [f"class-{index}" for index in range(80)], "nc": 80,
        "task": "detect", "framework": "ultralytics",
    })
    request = {
        **payload,
        "model": f"asset:{asset['asset_id']}",
        "train_labels": ["water", "fire", "smoke"],
        "advanced_label_config": [
            {"code": "water", "class_id": 0, "output_name": "Water"},
            {"code": "fire", "class_id": 1, "output_name": "Fire"},
            {"code": "smoke", "class_id": 2, "output_name": "Smoke"},
        ],
    }
    started = client.post(f"/api/v12/projects/{project_id}/train/start", json=request)
    assert started.status_code == 202, started.text
    task_id = started.json()["task"]["task_id"]
    frozen = _freeze_admitted_training(platform, task_id)
    input_freeze = platform.shared_task_artifacts().read_json(
        task_id, _frozen_input_ref(platform, task_id), default={},
    )
    assert [row["code"] for row in input_freeze["label_schema"]] == ["water", "fire", "smoke"]
    assert [row["output_name"] for row in input_freeze["label_schema"]] == ["Water", "Fire", "Smoke"]
    assert input_freeze["label_contract"]["base_model_class_relation"] == "different_class_count"
    assert frozen["label_contract"]["model_class_order"] == ["water", "fire", "smoke"]

def _claim_prepare_lease(platform, task_id: str):
    """Claim the durable TRAINING_PREPARE child of one training task."""
    from platform_core.task_runtime import TaskKind
    repository = platform.shared_task_repository()
    for _ in range(50):
        lease = repository.claim_next(
            "runtime-gate-probe", [TaskKind.TRAINING_PREPARE], {"training.prepare"},
            admission=lambda database, candidate, *args: (
                candidate["task_id"] == f"trainprep_{task_id}", "runtime gate probe",
            ),
        )
        if lease is not None:
            return lease
    return None


def test_background_create_defers_the_heavy_runtime_import_to_training_prepare(client, seeded_project, monkeypatch):
    """A background create must not pay a cold Torch/Ultralytics import on the request thread."""
    import app as platform
    import platform_core.training_runtime_check as runtime_owner
    from platform_core.remote_training_tasks import TrainingPrepareHandler

    project_id, payload = _training_create_replay_fixture(client, seeded_project)
    seen = {"synchronous_probe": 0, "heavy_import": 0}
    monkeypatch.setattr(platform, "check_ultralytics_train_runtime",
                        lambda *args, **kwargs: seen.__setitem__("synchronous_probe", seen["synchronous_probe"] + 1))

    def heavy_import(*args, **kwargs):
        seen["heavy_import"] += 1
        raise runtime_owner.TrainingRuntimeUnavailable("训练环境不可用：probe 不应在受理线程执行")

    monkeypatch.setattr(runtime_owner, "verify_training_runtime", heavy_import)

    started = client.post(f"/api/v12/projects/{project_id}/train/start", json={
        **payload, "task_id": platform._new_training_task_id(),
        "admission_mode": "background", "review_all_training_backgrounds": True,
    })
    assert started.status_code == 202, started.text
    task_id = started.json()["task"]["task_id"]
    # 1. Admission returned 202 without running the heavyweight import.
    assert seen["heavy_import"] == 0 and seen["synchronous_probe"] == 0
    # 2. The durable parent and its prepare child are real persisted tasks.
    from platform_core.task_runtime import TaskKind, TaskStatus, WorkerContext
    repository = platform.shared_task_repository()
    parent = repository.get(task_id)
    assert parent is not None and parent.kind is TaskKind.TRAINING
    assert parent.stage == "training_input_pending"
    assert parent.required_capabilities == ("training.input.ready",)
    prep = repository.get(f"trainprep_{task_id}")
    assert prep is not None and prep.kind is TaskKind.TRAINING_PREPARE

    # 3. A training worker cannot claim the parent before preparation succeeds.
    #    Scope the attempt to this task: the shared test repository may still hold
    #    other queued trainings, and the capability rule is what must refuse this one.
    assert repository.claim_next(
        "gpu-worker", [TaskKind.TRAINING], {"training.ultralytics"},
        admission=lambda database, candidate, *args: (
            candidate["task_id"] == task_id, "scoped to the task under test"),
    ) is None
    assert repository.get(task_id).status is TaskStatus.QUEUED

    # 4. Prepare performs the real environment verification and fails formally.
    handler = TrainingPrepareHandler(platform.DATA_DIR)
    lease = _claim_prepare_lease(platform, task_id)
    assert lease is not None and lease.task.task_id == f"trainprep_{task_id}"
    context = WorkerContext(lease.task, lease, repository, platform.shared_task_artifacts())
    inherited = None
    try:
        handler.run(context)
    except BaseException as error:  # noqa: BLE001 - the coded failure is the assertion
        inherited = error
    finally:
        with repository._connect() as database:
            database.execute(
                "UPDATE tasks SET status='QUEUED',stage='queued',worker_id=NULL,"
                "lease_token=NULL,lease_expires_at=NULL WHERE task_id=? AND lease_token=?",
                (lease.task.task_id, lease.lease_token),
            )
    from platform_core.remote_training_tasks import RemoteTrainingPreparationError
    assert isinstance(inherited, RemoteTrainingPreparationError), inherited
    assert inherited.code == "TRAINING_LOCAL_RUNTIME_UNAVAILABLE"
    assert seen["heavy_import"] == 1
    # 5. The parent is a real, readable environment failure - never READY.
    failed = repository.get(task_id)
    assert failed.status is TaskStatus.BLOCKED_BY_ENVIRONMENT
    assert failed.stage == "training_input_preparation_failed"
    assert "TRAINING_LOCAL_RUNTIME_UNAVAILABLE" in str(failed.error or "")
    evidence = platform.shared_task_artifacts().read_json(task_id, "input-preparation-error.json", default={})
    assert evidence.get("code") == "TRAINING_LOCAL_RUNTIME_UNAVAILABLE"
    assert evidence.get("stage") == "training_input_preparation_failed"
    # 6. Nothing was frozen or published for a task whose runtime never verified.
    assert not platform.shared_task_artifacts().artifact_path(task_id, "input-freeze.json").exists()
    stored = platform.shared_task_artifacts().read_json(task_id, failed.payload_ref, default={})
    assert str(stored.get("training_input_state") or "").upper() != "READY"
    assert not stored.get("input_freeze_ref")


def test_synchronous_compatibility_path_still_verifies_the_runtime_inline(client, seeded_project, monkeypatch):
    """The legacy synchronous caller keeps its original immediate answer."""
    import app as platform

    project_id, payload = _training_create_replay_fixture(client, seeded_project)
    seen = {"probe": 0}

    def probe(*args, **kwargs):
        seen["probe"] += 1
        raise platform.HTTPException(status_code=400, detail="训练环境不可用：synchronous-double")

    monkeypatch.setattr(platform, "check_ultralytics_train_runtime", probe)
    response = client.post(f"/api/v12/projects/{project_id}/train/start", json={
        **payload, "task_id": platform._new_training_task_id(), "admission_mode": "synchronous",
    })
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "TRAINING_LOCAL_RUNTIME_UNAVAILABLE"
    assert seen["probe"] == 1
    assert platform.shared_task_repository().get(payload["task_id"]) is None

def test_prepare_runtime_gate_lets_a_verified_local_environment_continue(client, seeded_project, monkeypatch):
    """A verified runtime must not block preparation with an environment failure."""
    import app as platform
    import platform_core.training_runtime_check as runtime_owner
    from platform_core.remote_training_tasks import (
        RemoteTrainingPreparationError, TrainingPrepareHandler,
    )

    project_id, payload = _training_create_replay_fixture(client, seeded_project)
    calls = []
    monkeypatch.setattr(runtime_owner, "verify_training_runtime",
                        lambda *args, **kwargs: calls.append(args) or "2.12.1 0.27.1 8.4.127")

    started = client.post(f"/api/v12/projects/{project_id}/train/start", json={
        **payload, "task_id": platform._new_training_task_id(),
        "admission_mode": "background", "review_all_training_backgrounds": True,
    })
    assert started.status_code == 202, started.text
    task_id = started.json()["task"]["task_id"]
    from platform_core.task_runtime import WorkerContext
    repository = platform.shared_task_repository()
    handler = TrainingPrepareHandler(platform.DATA_DIR)
    lease = _claim_prepare_lease(platform, task_id)
    assert lease is not None
    context = WorkerContext(lease.task, lease, repository, platform.shared_task_artifacts())
    inherited = None
    try:
        handler.run(context)
    except BaseException as error:  # noqa: BLE001 - the coded failure is the assertion
        inherited = error
    finally:
        with repository._connect() as database:
            database.execute(
                "UPDATE tasks SET status='QUEUED',stage='queued',worker_id=NULL,"
                "lease_token=NULL,lease_expires_at=NULL WHERE task_id=? AND lease_token=?",
                (lease.task.task_id, lease.lease_token),
            )
    # The runtime gate ran exactly once and passed: whatever stops preparation
    # later, it is not an environment verdict.
    assert len(calls) == 1
    if isinstance(inherited, RemoteTrainingPreparationError):
        assert inherited.code != "TRAINING_LOCAL_RUNTIME_UNAVAILABLE"
    parent = repository.get(task_id)
    assert parent.status.value != "BLOCKED_BY_ENVIRONMENT" or (
        "TRAINING_LOCAL_RUNTIME_UNAVAILABLE" not in str(parent.error or "")
    )

def test_transfer_plan_preview_uses_the_registered_mother_identity(client, seeded_project):
    """The preview route must return the same plan the creation request freezes."""
    import hashlib
    import app as platform
    from platform_core import mother_model_assets

    project_id, _seed = seeded_project
    algorithm = client.post(
        f'/api/v12/projects/{project_id}/algorithms',
        json={'name': '迁移计划预览', 'algorithm_type': 'yolo_ultralytics'},
    ).json()['algorithm']
    target = platform.DATA_DIR / 'models' / 'yolo11n.pt'
    body = b'preview-mother-model' * 256
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(body)
    digest = hashlib.sha256(body).hexdigest()
    asset = mother_model_assets.initial_asset(platform.DATA_DIR, target, digest, source='upload')
    mother_model_assets.put_asset(platform.DATA_DIR, {
        'asset_id': asset['asset_id'], 'validation_status': 'VERIFIED', 'trainable': True,
        'public_mother_eligible': True, 'public_mother_code': '', 'public_mother_detail': '',
        'size_bytes': len(body), 'sha256': digest, 'names': ['fire', 'person'],
        'nc': 2, 'task': 'detect', 'validation_error': '',
    })
    reference = 'asset:' + asset['asset_id']
    try:
        exact = client.get(
            f'/api/v62/projects/{project_id}/algorithms/{algorithm["id"]}/transfer-plan',
            params={'model': reference, 'train_labels': 'fire,smoke'},
        )
        assert exact.status_code == 200, exact.text
        preview = exact.json()['preview']
        assert preview['resolved_strategy'] == 'mapped_transfer'
        assert preview['mapped_class_count'] == 1 and preview['new_class_count'] == 1
        assert [(row['target_code'], row['source_class_id']) for row in preview['classes']] == [
            ('fire', 0), ('smoke', None)]

        single = client.get(
            f'/api/v62/projects/{project_id}/algorithms/{algorithm["id"]}/transfer-plan',
            params={'model': reference, 'train_labels': 'fire'},
        ).json()['preview']
        assert single['resolved_strategy'] == 'mapped_transfer'
        assert single['mapped_class_count'] == 1 and single['new_class_count'] == 0

        # A target label with no semantic identity in the source resets outputs.
        unmatched = client.get(
            f'/api/v62/projects/{project_id}/algorithms/{algorithm["id"]}/transfer-plan',
            params={'model': reference, 'train_labels': 'smoke'},
        ).json()['preview']
        assert unmatched['resolved_strategy'] == 'reset_class_outputs'
        assert unmatched['mapped_class_count'] == 0

        # A preview never creates a task.
        from platform_core.task_runtime import TaskKind
        assert not platform.shared_task_repository().list(
            project_id=project_id, kinds=(TaskKind.TRAINING,), limit=100).items
        unresolved = client.get(
            f'/api/v62/projects/{project_id}/algorithms/{algorithm["id"]}/transfer-plan',
            params={'model': 'asset:missing-asset', 'train_labels': 'fire'},
        )
        assert unresolved.status_code == 200 and unresolved.json()['reason'] == 'SOURCE_MODEL_UNRESOLVED'
    finally:
        registry = mother_model_assets.registry_path(platform.DATA_DIR)
        try:
            stored = json.loads(registry.read_text(encoding='utf-8'))
            stored['items'] = [row for row in stored.get('items', [])
                               if row.get('asset_id') != asset['asset_id']]
            registry.write_text(json.dumps(stored, ensure_ascii=False), encoding='utf-8')
        except (OSError, ValueError):
            pass

def test_transfer_plan_preview_accepts_an_explicit_partial_mapping(client, seeded_project):
    """A manual semantic mapping is applied by the same owner and stays coded."""
    import hashlib
    import app as platform
    from platform_core import mother_model_assets

    project_id, _seed = seeded_project
    algorithm = client.post(
        f'/api/v12/projects/{project_id}/algorithms',
        json={'name': '迁移映射预览', 'algorithm_type': 'yolo_ultralytics'},
    ).json()['algorithm']
    target = platform.DATA_DIR / 'models' / 'yolo11n.pt'
    body = b'preview-mapping-mother' * 256
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(body)
    digest = hashlib.sha256(body).hexdigest()
    asset = mother_model_assets.initial_asset(platform.DATA_DIR, target, digest, source='upload')
    mother_model_assets.put_asset(platform.DATA_DIR, {
        'asset_id': asset['asset_id'], 'validation_status': 'VERIFIED', 'trainable': True,
        'public_mother_eligible': True, 'public_mother_code': '', 'public_mother_detail': '',
        'size_bytes': len(body), 'sha256': digest, 'names': ['fire', 'person'],
        'nc': 2, 'task': 'detect', 'validation_error': '',
    })
    try:
        response = client.post(
            f'/api/v62/projects/{project_id}/algorithms/{algorithm["id"]}/transfer-plan',
            json={
                'model': 'asset:' + asset['asset_id'], 'train_labels': ['fire', 'smoke'],
                'base_label_mapping': [
                    {'source_class_id': 1, 'target_code': 'smoke'},
                ],
            },
        )
        assert response.status_code == 200, response.text
        preview = response.json()['preview']
        assert preview['resolved_strategy'] == 'mapped_transfer'
        assert preview['mapped_class_count'] == 2
        rows = {row['target_code']: row for row in preview['classes']}
        assert rows['fire']['source_class_id'] == 0
        assert rows['smoke']['source_class_id'] == 1
        assert rows['smoke']['match_kind'] == 'manual_confirmed'
        assert preview['source_classes'] == [
            {'class_id': 0, 'name': 'fire'}, {'class_id': 1, 'name': 'person'}]

        conflict = client.post(
            f'/api/v62/projects/{project_id}/algorithms/{algorithm["id"]}/transfer-plan',
            json={
                'model': 'asset:' + asset['asset_id'], 'train_labels': ['fire', 'smoke'],
                'base_label_mapping': [
                    {'source_class_id': 0, 'target_code': 'fire'},
                    {'source_class_id': 0, 'target_code': 'smoke'},
                ],
            },
        )
        assert conflict.status_code == 422, conflict.text
        assert '重复映射' in conflict.json()['detail']
    finally:
        registry = mother_model_assets.registry_path(platform.DATA_DIR)
        try:
            stored = json.loads(registry.read_text(encoding='utf-8'))
            stored['items'] = [row for row in stored.get('items', [])
                               if row.get('asset_id') != asset['asset_id']]
            registry.write_text(json.dumps(stored, ensure_ascii=False), encoding='utf-8')
        except (OSError, ValueError):
            pass

def _model_init_task(client, seeded_project, data_dir):
    """Create a real QUEUED training task and return (project_id, task_id)."""
    import hashlib

    import app as platform
    from platform_core import mother_model_assets

    project_id, _seed = seeded_project
    from tests.api.test_training_request import _training_create_replay_fixture

    project_id, payload = _training_create_replay_fixture(client, (project_id, _seed))
    target = platform.DATA_DIR / 'models' / 'yolo11n.pt'
    body = b'model-init-evidence-mother' * 256
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(body)
    digest = hashlib.sha256(body).hexdigest()
    asset = mother_model_assets.initial_asset(platform.DATA_DIR, target, digest, source='upload')
    mother_model_assets.put_asset(platform.DATA_DIR, {
        'asset_id': asset['asset_id'], 'validation_status': 'VERIFIED', 'trainable': True,
        'public_mother_eligible': True, 'public_mother_code': '', 'public_mother_detail': '',
        'size_bytes': len(body), 'sha256': digest, 'names': ['fire'], 'nc': 1,
        'task': 'detect', 'validation_error': '',
    })
    try:
        payload = {**payload, 'task_id': platform._new_training_task_id(),
                   'model': 'asset:' + asset['asset_id']}
        started = client.post(f"/api/v12/projects/{project_id}/train/start", json=payload)
        assert started.status_code == 202, started.text
    finally:
        registry = mother_model_assets.registry_path(platform.DATA_DIR)
        try:
            stored = json.loads(registry.read_text(encoding='utf-8'))
            stored['items'] = [row for row in stored.get('items', [])
                               if row.get('asset_id') != asset['asset_id']]
            registry.write_text(json.dumps(stored, ensure_ascii=False), encoding='utf-8')
        except (OSError, ValueError):
            pass
    return project_id, started.json()['task']['task_id']


def _real_plan_and_receipt(data_dir, task_id, *, status='verified'):
    """Build a formally valid plan and its matching receipt (real digests)."""
    import hashlib

    from platform_core.training_transfer_plan import (
        receipt_digest, resolve_transfer_plan,
    )

    source_sha = hashlib.sha256(b'evidence-source').hexdigest()
    plan = resolve_transfer_plan(
        source={'kind': 'mother_model', 'asset_id': 'pt_evidence', 'sha256': source_sha,
                'framework': 'ultralytics', 'task': 'detect', 'nc': 1,
                'names': [{'class_id': 0, 'name': 'fire'}]},
        target={'nc': 1, 'classes': [
            {'class_id': 0, 'code': 'fire', 'output_name': 'fire'}]},
        identity={'project_id': 'p', 'algorithm_asset_id': 'a'},
    )
    receipt = {
        'schema_version': 1, 'policy_version': 'yolo_detect_transfer_v1',
        'task_id': task_id, 'plan_digest': plan['plan_digest'],
        # A managed task's evidence must name the execution attempt it belongs to;
        # a freshly created task is still at attempt 0.
        'execution_attempt': 0,
        'source_sha256': source_sha, 'framework': 'ultralytics',
        'framework_version': '8.4.127', 'requested_strategy': 'auto',
        'resolved_strategy': plan['resolved_strategy'],
        'actual_strategy': plan['resolved_strategy'], 'source_nc': 1, 'target_nc': 1,
        'status': status,
        'generic_transfer': {'copied_tensor_count': 0},
        'class_results': [{
            'target_class_id': row['target_class_id'],
            'target_code': row['target_code'],
            'target_output_name': row['target_output_name'],
            'source_class_id': row['source_class_id'],
            'source_name': row['source_name'],
            'match_kind': row['match_kind'],
            'status': row['status'],
            'result': 'FULL_ROW' if row['status'] == 'mapped' else 'NEW_INITIALIZED',
        } for row in plan['classes']],
        'verification': {'mapped_rows_verified': True, 'new_rows_untouched': True,
                         'verified': status == 'verified'},
    }
    receipt['receipt_digest'] = receipt_digest(receipt)
    return plan, receipt


def test_task_model_initialization_endpoint_reports_real_and_historical_states(
        client, seeded_project, tmp_path):
    """Only a formally bound and re-verified receipt may be reported as verified."""
    import app as platform

    project_id, task_id = _model_init_task(client, seeded_project, tmp_path)
    artifacts = platform.shared_task_artifacts()

    pending = client.get(
        f"/api/v62/projects/{project_id}/tasks/{task_id}/model-initialization")
    assert pending.status_code == 200, pending.text
    assert pending.json()['status'] == 'pending'
    assert pending.json()['available'] is False

    plan, receipt = _real_plan_and_receipt(platform.DATA_DIR, task_id)
    artifacts.atomic_write_json(task_id, 'model-transfer-plan.json', plan)
    artifacts.atomic_write_json(task_id, 'model-initialization.json', receipt)
    verified = client.get(
        f"/api/v62/projects/{project_id}/tasks/{task_id}/model-initialization")
    body = verified.json()
    assert body['status'] == 'verified' and body['source'] == 'task_artifact'
    assert body['verification'] == {'valid': True, 'code': ''}
    assert body['plan']['resolved_strategy'] == plan['resolved_strategy']

    tampered = dict(receipt)
    tampered['receipt_digest'] = '0' * 64
    artifacts.atomic_write_json(task_id, 'model-initialization.json', tampered)
    invalid = client.get(
        f"/api/v62/projects/{project_id}/tasks/{task_id}/model-initialization")
    assert invalid.json()['status'] == 'invalid_evidence'
    assert invalid.json()['verification']['code'] == 'TRANSFER_RECEIPT_DIGEST_MISMATCH'

    failed_plan, failed_receipt = _real_plan_and_receipt(
        platform.DATA_DIR, task_id, status='failed')
    artifacts.atomic_write_json(task_id, 'model-initialization.json', failed_receipt)
    failed = client.get(
        f"/api/v62/projects/{project_id}/tasks/{task_id}/model-initialization")
    assert failed.json()['status'] == 'failed'

    foreign = client.get(
        f"/api/v62/projects/{project_id}/tasks/train_aaaaaaaaaaaaaaaaaaaa/model-initialization")
    assert foreign.status_code == 404


def test_task_model_initialization_ignores_unbound_result_directories(
        client, seeded_project, tmp_path):
    """A directory that merely looks newer is never treated as formal evidence."""
    import app as platform

    project_id, task_id = _model_init_task(client, seeded_project, tmp_path)
    artifacts = platform.shared_task_artifacts()
    _plan, receipt = _real_plan_and_receipt(platform.DATA_DIR, task_id)
    artifacts.atomic_write_json(task_id, 'remote-results/2/result.json', {
        'task_id': task_id, 'remote_execution': True,
        'model_initialization': receipt,
    })
    response = client.get(
        f"/api/v62/projects/{project_id}/tasks/{task_id}/model-initialization")
    assert response.status_code == 200, response.text
    # The task did not commit that generation, so the receipt is not evidence.
    assert response.json()['available'] is False
    assert response.json()['status'] in {'pending', 'historical'}

    # Once the acceptance owner persists the bound artifact, it is readable.
    plan = _plan
    artifacts.atomic_write_json(task_id, 'model-transfer-plan.json', plan)
    artifacts.atomic_write_json(task_id, 'model-initialization.json', receipt)
    bound = client.get(
        f"/api/v62/projects/{project_id}/tasks/{task_id}/model-initialization")
    assert bound.json()['status'] == 'verified'
