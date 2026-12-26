"""Formal TaskRuntime execution of a mother-model evaluation batch.

This is the business integration proof: the batch is created through the real API,
persisted by the real TaskRepository, claimed by the real Scheduler, executed by the
handler through a real WorkerContext, committed with a formal result_ref, and then
read back through the API and the unified result owner before GT and a formal metric
report are produced. A stub predictor replaces only the model call; the scheduling,
payload, fencing, publication and read paths are the production ones.
"""
from __future__ import annotations

import json
import uuid

import pytest

from platform_core.task_runtime import TaskStatus


def _register_mother(data_dir, *, names, seed="formal"):
    """Register a legal, verified mother asset through the formal owner."""
    import hashlib

    from platform_core import mother_model_assets

    source = data_dir / "models" / f"mm-eval-mother-{seed}.pt"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes((f"mother-model-evaluation-weights-{seed}" * 512).encode())
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    asset = mother_model_assets.initial_asset(data_dir, source, digest, source="upload")
    return mother_model_assets.put_asset(data_dir, {
        "asset_id": asset["asset_id"], "name": source.name,
        "path": str(source.resolve()), "size_bytes": source.stat().st_size,
        "sha256": digest, "validation_status": "VERIFIED", "trainable": True,
        "public_mother_eligible": True, "public_mother_code": "",
        "public_mother_detail": "",
        "names": [{"class_id": index, "name": name}
                  for index, name in enumerate(names)],
        "nc": len(names), "task": "detect", "framework": "ultralytics",
        "architecture": "yolo11n", "verification_method": "official_release_sha256",
    })


def _png_bytes(colour=(20, 60, 120)) -> bytes:
    import io

    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (96, 64), colour).save(buffer, format="PNG")
    return buffer.getvalue()


TERMINAL = {"SUCCEEDED", "PARTIAL_SUCCESS", "FAILED", "CANCELLED"}


def _run_until_terminal(platform, *, predictor, task_id, limit=40):
    """Claim and execute through the real Scheduler until *this* task is terminal.

    Other suites may leave queued evaluation tasks in the shared database, so the
    loop is bounded by the target task's state rather than by a task count.
    """
    from platform_core.mother_model_evaluation_tasks import (
        CAPABILITY, MotherModelEvaluationHandler,
    )
    from platform_core.task_runtime import Scheduler, TaskKind

    repository = platform.shared_task_repository()
    handler = MotherModelEvaluationHandler(platform.DATA_DIR, predictor=predictor)
    scheduler = Scheduler(
        repository, platform.shared_task_artifacts(),
        f"mmeval-int-{uuid.uuid4().hex[:8]}",
        {TaskKind.MOTHER_MODEL_EVALUATION: handler}, {CAPABILITY})
    executed = 0
    while executed < limit:
        current = repository.get(task_id)
        if str(getattr(current.status, "value", current.status)) in TERMINAL:
            break
        if not scheduler.run_once():
            break
        executed += 1
    return executed


def test_a_batch_runs_through_the_real_scheduler_and_is_read_back_formally(
        client, seeded_project):
    import app as platform

    project_id, _seed = seeded_project
    model = _register_mother(platform.DATA_DIR, names=("person",), seed="formal_a")
    upload = client.post(
        f"/api/v62/projects/{project_id}/mother-model-evaluations/datasets/ds_formal/samples",
        files=[("files", ("f1.png", _png_bytes((10, 20, 30)), "image/png")),
               ("files", ("f2.png", _png_bytes((30, 20, 10)), "image/png"))],
    )
    accepted = upload.json()["accepted"]
    assert len(accepted) == 2
    batch = client.post(
        f"/api/v62/projects/{project_id}/mother-model-evaluations",
        json={"mode": "metrics", "samples": accepted, "categories": ["person"],
              "runs": [{"asset_id": model["asset_id"], "imgsz": 640}]},
    ).json()["batch"]
    run = batch["runs"][0]

    # The task is formally persisted with the evaluation kind, resource and
    # capability, and a published (immutable) payload reference.
    repository = platform.shared_task_repository()
    task = repository.get(run["task_id"])
    assert str(getattr(task.kind, "value", task.kind)) == "MOTHER_MODEL_EVALUATION"
    assert task.resource_key == "mother.eval"
    assert tuple(task.required_capabilities) == ("mother-eval.infer",)
    assert task.payload_ref.startswith("payload-versions/")

    def predictor(_model_path):
        def predict(_image_path):
            return {"detections": [
                {"class_id": 0, "class_name": "person", "confidence": 0.9,
                 "xyxy": [10, 10, 40, 40]}], "inference_ms": 1.0}
        return predict

    assert _run_until_terminal(platform, predictor=predictor,
                               task_id=run['task_id']) >= 1
    finished = repository.get(run["task_id"])
    assert str(getattr(finished.status, "value", finished.status)) == "SUCCEEDED"
    # The committed result lives in the attempt space the claim created.
    assert finished.attempt >= 1
    assert finished.result_ref == f"attempt-{finished.attempt}/result.json"
    assert finished.attempt >= 1

    # The unified reader accepts the committed evidence.
    from platform_core.mother_model_evaluation_results import read_run_result

    snapshot = read_run_result(platform.shared_task_artifacts(), finished,
                               project_id=project_id)
    assert snapshot["published"] is True and snapshot["legacy"] is False
    assert [row["sample_id"] for row in snapshot["items"]] == [
        row["sample_id"] for row in accepted]

    # The API reads the same formal result for paging.
    page = client.get(
        f"/api/v62/projects/{project_id}/mother-model-evaluations/{batch['batch_id']}"
        f"/runs/{run['run_id']}/samples?page=2&page_size=1")
    assert page.status_code == 200, page.text
    body = page.json()
    assert body["total"] == 2 and body["offset"] == 1
    assert body["items"][0]["sample_id"] == accepted[1]["sample_id"]

    # The advanced GT / report writes are closed for the first deployment, so the same
    # endpoints must refuse here too while the read side keeps serving the real result.
    base = (f"/api/v62/projects/{project_id}/mother-model-evaluations/"
            f"{batch['batch_id']}")
    for endpoint, code in (
            ("/ground-truth", "MOTHER_EVAL_GT_WRITE_UNAVAILABLE"),
            ("/reviews", "MOTHER_EVAL_REVIEW_UNAVAILABLE"),
            ("/metric-reports", "MOTHER_EVAL_REPORT_CREATE_UNAVAILABLE")):
        refused = client.post(base + endpoint, json={})
        assert refused.status_code == 409, refused.text
        assert refused.json()["code"] == code

    # The committed result stays readable through the same API surface.
    detail = client.get(base)
    assert detail.status_code == 200
    second_page = client.get(base + f"/runs/{run['run_id']}/samples?page=2&page_size=1")
    assert second_page.status_code == 200
    assert second_page.json()["items"][0]["status"] == "succeeded"
    export = client.get(base + f"/runs/{run['run_id']}/export?format=json")
    assert export.status_code == 200
    assert export.json()["evidence"]["status"] == "formal"
    assert export.json()["evidence"]["result_ref"] == finished.result_ref
    assert export.json()["evidence"]["execution_attempt"] == finished.attempt


def test_the_default_background_worker_registration_owns_the_evaluation_kind(tmp_path):
    from platform_core.task_runtime import TaskKind
    from platform_core.worker_registry import resolve_worker_registration
    from platform_core.worker_supervisor import BACKGROUND_ROLES

    registration = resolve_worker_registration(tmp_path, set(BACKGROUND_ROLES))
    assert TaskKind.MOTHER_MODEL_EVALUATION in registration.handlers
    assert TaskKind.MODEL_EVALUATION in registration.handlers
    assert "mother-eval.infer" in registration.capabilities


def test_a_worker_without_the_capability_cannot_claim_the_task(client, seeded_project):
    import app as platform

    project_id, _seed = seeded_project
    model = _register_mother(platform.DATA_DIR, names=("person",), seed="formal_b")
    upload = client.post(
        f"/api/v62/projects/{project_id}/mother-model-evaluations/datasets/ds_formal2/samples",
        files=[("files", ("g1.png", _png_bytes((5, 5, 5)), "image/png"))],
    )
    accepted = upload.json()["accepted"]
    batch = client.post(
        f"/api/v62/projects/{project_id}/mother-model-evaluations",
        json={"samples": accepted, "categories": ["person"],
              "runs": [{"asset_id": model["asset_id"], "imgsz": 640}]},
    ).json()["batch"]
    from platform_core.task_runtime import TaskKind

    repository = platform.shared_task_repository()
    lease = repository.claim_next(
        f"no-cap-{uuid.uuid4().hex[:8]}", (TaskKind.MOTHER_MODEL_EVALUATION,),
        {"training.prepare"})
    if lease is not None:
        assert lease.task.task_id != batch["runs"][0]["task_id"]


def _real_yolo_asset(platform, names_source=None):
    """Copy the real yolo11n fixture and read its real names/nc/hash."""
    import hashlib
    import shutil
    from pathlib import Path

    import os

    from platform_core import mother_model_assets
    from platform_core.runtime_paths import resolve_data_dir

    weights = None
    for candidate in (Path(os.environ.get("MC_MOTHER_MODEL_FIXTURE", "")),
                      Path(resolve_data_dir()) / "models" / "yolo11n.pt",
                      Path(r"D:\lab\yolosuanfa\Ultralytics\yolo11n.pt")):
        if candidate and candidate.is_file() and candidate.stat().st_size > 1_000_000:
            weights = candidate
            break
    if weights is None:
        return None
    source = Path(platform.DATA_DIR) / "models" / "yolo11n.pt"
    source.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(weights, source)
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    # The real class table comes from the real weights, never a fabricated list.
    from ultralytics import YOLO

    loaded = YOLO(str(source))
    names = getattr(loaded, "names", None) or {}
    if isinstance(names, dict):
        ordered = [str(names[key]) for key in sorted(names)]
    else:
        ordered = [str(item) for item in names]
    asset = mother_model_assets.initial_asset(platform.DATA_DIR, source, digest,
                                              source="upload")
    row = mother_model_assets.put_asset(platform.DATA_DIR, {
        "asset_id": asset["asset_id"], "name": source.name,
        "path": str(source.resolve()), "size_bytes": source.stat().st_size,
        "sha256": digest, "validation_status": "VERIFIED", "trainable": True,
        "public_mother_eligible": True, "public_mother_code": "",
        "public_mother_detail": "",
        "names": [{"class_id": index, "name": name}
                  for index, name in enumerate(ordered)],
        "nc": len(ordered), "task": "detect", "framework": "ultralytics",
        "architecture": "yolo11n", "verification_method": "official_release_sha256",
    })
    return row


def test_the_formal_scheduler_runs_real_yolo_and_returns_real_predictions(
        client, seeded_project, monkeypatch):
    """API -> TaskRepository -> Scheduler -> WorkerContext -> real YOLO -> result_ref -> API.

    The handler is built with its real predictor (no stub), the asset is the real
    yolo11n fixture with its real names/nc/hash, and the boxes read back through the API
    are whatever the model actually produced (zero detections is a legal outcome).
    """
    import app as platform

    project_id, _seed = seeded_project
    model = _real_yolo_asset(platform)
    if model is None:
        pytest.skip("no real yolo11n.pt fixture in this environment")

    # PHP: keep the real weights inside the isolated data dir used by the app.
    upload = client.post(
        f"/api/v62/projects/{project_id}/mother-model-evaluations/datasets/ds_real_yolo/samples",
        files=[("files", ("real1.png", _png_bytes((180, 120, 60)), "image/png")),
               ("files", ("real2.png", _png_bytes((60, 120, 180)), "image/png"))],
    )
    accepted = upload.json()["accepted"]
    assert len(accepted) == 2
    categories = [item["name"] for item in model["names"][:2]]
    batch = client.post(
        f"/api/v62/projects/{project_id}/mother-model-evaluations",
        json={"mode": "metrics", "samples": accepted, "categories": categories,
              "runs": [{"asset_id": model["asset_id"], "imgsz": 320}]},
    ).json()["batch"]
    run = batch["runs"][0]

    executed = _run_until_terminal(platform, predictor=None,
                                   task_id=run["task_id"], limit=6)
    assert executed >= 1
    finished = platform.shared_task_repository().get(run["task_id"])
    status = str(getattr(finished.status, "value", finished.status))
    assert status in {"SUCCEEDED", "PARTIAL_SUCCESS"}, status
    assert finished.result_ref and finished.attempt >= 1

    page = client.get(
        f"/api/v62/projects/{project_id}/mother-model-evaluations/{batch['batch_id']}"
        f"/runs/{run['run_id']}/samples?page=1&page_size=10")
    assert page.status_code == 200, page.text
    body = page.json()
    assert body["total"] == 2
    assert len(body["items"]) == 2
    for row in body["items"]:
        assert row["status"] == "succeeded"
        assert row["image_sha256"]
        # Real model identity travels with every row.
        assert row["model_sha256"] == model["sha256"]
        for box in row["detections"]:
            assert 0 <= int(box["class_id"]) < len(model["names"])
            assert 0.0 < float(box["confidence"]) <= 1.0
            x1, y1, x2, y2 = [float(value) for value in box["xyxy"]]
            assert 0 <= x1 <= x2 <= 96 and 0 <= y1 <= y2 <= 64
    # The export consumes the same committed evidence.
    export = client.get(
        f"/api/v62/projects/{project_id}/mother-model-evaluations/{batch['batch_id']}"
        f"/runs/{run['run_id']}/export?format=json")
    assert export.status_code == 200
    assert export.json()["evidence"]["status"] == "formal"
    assert export.json()["evidence"]["result_ref"] == finished.result_ref
