"""Durable mother-model evaluation HTTP + task wiring (no inference here)."""
from __future__ import annotations

import hashlib
import io

import pytest
from PIL import Image


def _png_bytes(colour=(20, 120, 200)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (96, 64), colour).save(buffer, format="PNG")
    return buffer.getvalue()


def _register_mother(data_dir, *, names=("person", "fire")):
    import app as platform
    from platform_core import mother_model_assets

    source = data_dir / "models" / "mm-eval-mother.pt"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(b"mother-model-evaluation-weights" * 512)
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    asset = mother_model_assets.initial_asset(data_dir, source, digest, source="upload")
    row = mother_model_assets.put_asset(data_dir, {
        "asset_id": asset["asset_id"], "name": source.name, "path": str(source.resolve()),
        "size_bytes": source.stat().st_size, "sha256": digest,
        "validation_status": "VERIFIED", "trainable": True,
        "public_mother_eligible": True, "public_mother_code": "", "public_mother_detail": "",
        "names": [{"class_id": index, "name": name} for index, name in enumerate(names)],
        "nc": len(names), "task": "detect", "framework": "ultralytics",
        "architecture": "yolo11n", "verification_method": "official_release_sha256",
    })
    return row, digest


def test_mother_model_evaluation_creates_durable_tasks(client, seeded_project):
    import app as platform

    project_id, _seed = seeded_project
    model, digest = _register_mother(platform.DATA_DIR)

    catalogue = client.get(
        f"/api/v62/projects/{project_id}/mother-model-evaluations/models")
    assert catalogue.status_code == 200, catalogue.text
    asset_ids = [row["asset_id"] for row in catalogue.json()["items"]]
    assert model["asset_id"] in asset_ids
    assert catalogue.json()["limits"]["img_sizes"][0] == 320
    assert catalogue.json()["limits"]["defaults"]["imgsz"] == 640

    upload = client.post(
        f"/api/v62/projects/{project_id}/mother-model-evaluations/datasets/ds_api/samples",
        files=[("files", ("frame.png", _png_bytes(), "image/png"))],
    )
    assert upload.status_code == 200, upload.text
    accepted = upload.json()["accepted"]
    assert len(accepted) == 1
    sample = accepted[0]
    assert sample["width"] == 96 and sample["height"] == 64
    assert sample["sha256"] == hashlib.sha256(_png_bytes()).hexdigest()
    assert sample["storage_ref"].startswith("mother-eval-samples/ds_api/")

    bad = client.post(
        f"/api/v62/projects/{project_id}/mother-model-evaluations/datasets/ds_api/samples",
        files=[("files", ("evil.png", b"not-an-image", "image/png"))],
    )
    assert bad.status_code == 422
    assert bad.json()["code"] == "MOTHER_EVAL_SAMPLE_REJECTED"

    created = client.post(
        f"/api/v62/projects/{project_id}/mother-model-evaluations",
        json={
            "name": "母模型对比验收",
            "dataset_id": "ds_api",
            "categories": ["person", "fire"],
            "samples": [sample],
            "runs": [{"asset_id": model["asset_id"], "imgsz": 640}],
        },
    )
    assert created.status_code == 200, created.text
    body = created.json()
    batch = body["batch"]
    assert batch["batch_id"].startswith("mmeval_")
    assert batch["sample_count"] == 1 and len(batch["runs"]) == 1
    run = batch["runs"][0]
    assert run["status"] == "pending"
    assert run["model_sha256"] == digest
    assert run["params"]["imgsz"] == 640

    repository = platform.shared_task_repository()
    task = repository.get(run["task_id"])
    assert task is not None
    assert task.kind.value == "MOTHER_MODEL_EVALUATION"
    assert task.status.value == "QUEUED"
    assert task.required_capabilities == ("mother-eval.infer",)
    artifacts = platform.shared_task_artifacts()
    plan = artifacts.read_json(run["task_id"], "mother-eval-plan.json", default={})
    assert plan["plan_digest"] == run["plan_digest"]
    assert plan["samples"][0]["sample_id"] == sample["sample_id"]

    listed = client.get(
        f"/api/v62/projects/{project_id}/mother-model-evaluations")
    assert listed.status_code == 200
    assert [row["batch_id"] for row in listed.json()["items"]] == [batch["batch_id"]]

    detail = client.get(
        f"/api/v62/projects/{project_id}/mother-model-evaluations/{batch['batch_id']}")
    assert detail.status_code == 200
    assert detail.json()["batch"]["status"] == "pending"

    metrics = client.post(
        f"/api/v62/projects/{project_id}/mother-model-evaluations",
        json={"mode": "metrics", "samples": [sample],
              "runs": [{"asset_id": model["asset_id"], "imgsz": 640}]},
    )
    assert metrics.status_code == 409
    assert metrics.json()["code"] == "MOTHER_EVAL_METRICS_NOT_AVAILABLE"

    ineligible = client.post(
        f"/api/v62/projects/{project_id}/mother-model-evaluations",
        json={"samples": [sample],
              "runs": [{"asset_id": "pt_not_registered", "imgsz": 640}]},
    )
    assert ineligible.status_code == 403
    assert ineligible.json()["code"] == "MOTHER_EVAL_MODEL_NOT_ELIGIBLE"


def test_review_revision_and_unknown_batch(client, seeded_project):
    import app as platform

    project_id, _seed = seeded_project
    model, _digest = _register_mother(platform.DATA_DIR, names=("person",))
    upload = client.post(
        f"/api/v62/projects/{project_id}/mother-model-evaluations/datasets/ds_rev/samples",
        files=[("files", ("a.png", _png_bytes((10, 10, 10)), "image/png"))],
    )
    sample = upload.json()["accepted"][0]
    created = client.post(
        f"/api/v62/projects/{project_id}/mother-model-evaluations",
        json={"samples": [sample], "categories": ["person"],
              "runs": [{"asset_id": model["asset_id"], "imgsz": 480}]},
    ).json()
    batch = created["batch"]
    run = batch["runs"][0]
    review = client.post(
        f"/api/v62/projects/{project_id}/mother-model-evaluations/{batch['batch_id']}/reviews",
        json={"run_id": run["run_id"], "sample_id": sample["sample_id"],
              "state": "correct", "note": "框位置合理"},
    )
    assert review.status_code == 200, review.text
    assert review.json()["review"]["state"] == "correct"
    assert review.json()["review"]["revision"] == 1

    missing = client.get(
        f"/api/v62/projects/{project_id}/mother-model-evaluations/mmeval_missing")
    assert missing.status_code == 404
    assert missing.json()["code"] == "MOTHER_EVAL_BATCH_NOT_FOUND"

def test_review_summary_reuse_and_export(client, seeded_project):
    import app as platform

    project_id, _seed = seeded_project
    model, _digest = _register_mother(platform.DATA_DIR, names=("person",))
    upload = client.post(
        f"/api/v62/projects/{project_id}/mother-model-evaluations/datasets/ds_b/samples",
        files=[
            ("files", ("a.png", _png_bytes((10, 20, 30)), "image/png")),
            ("files", ("b.png", _png_bytes((40, 50, 60)), "image/png")),
        ],
    )
    samples = upload.json()["accepted"]
    assert len(samples) == 2
    created = client.post(
        f"/api/v62/projects/{project_id}/mother-model-evaluations",
        json={"name": "复核统计", "samples": samples, "categories": ["person"],
              "runs": [{"asset_id": model["asset_id"], "imgsz": 640}]},
    ).json()
    batch = created["batch"]
    run = batch["runs"][0]
    assert run["summary"]["review"] == {
        "reviewed": 0, "unreviewed": 2, "correct": 0,
        "false_positive": 0, "false_negative": 0, "both": 0}
    assert run["summary"]["metrics"] is None

    for sample, state in zip(samples, ["correct", "false_positive"]):
        saved = client.post(
            f"/api/v62/projects/{project_id}/mother-model-evaluations/{batch['batch_id']}/reviews",
            json={"run_id": run["run_id"], "sample_id": sample["sample_id"],
                  "state": state},
        )
        assert saved.status_code == 200, saved.text
    detail = client.get(
        f"/api/v62/projects/{project_id}/mother-model-evaluations/{batch['batch_id']}").json()
    summary = detail["batch"]["runs"][0]["summary"]
    assert summary["review"]["reviewed"] == 2
    assert summary["review"]["unreviewed"] == 0
    assert summary["review"]["correct"] == 1
    assert summary["review"]["false_positive"] == 1
    # No GT was evaluated, so no accuracy claim may appear.
    assert summary["metrics"] is None

    reused = client.post(
        f"/api/v62/projects/{project_id}/mother-model-evaluations",
        json={"name": "复用历史素材", "reuse_of_batch_id": batch["batch_id"],
              "categories": ["person"],
              "runs": [{"asset_id": model["asset_id"], "imgsz": 800}]},
    )
    assert reused.status_code == 200, reused.text
    reused_batch = reused.json()["batch"]
    assert reused_batch["batch_id"] != batch["batch_id"]
    assert [row["sample_id"] for row in reused_batch["samples"]] == [
        row["sample_id"] for row in batch["samples"]]
    assert reused_batch["runs"][0]["task_id"] != run["task_id"]

    export = client.get(
        f"/api/v62/projects/{project_id}/mother-model-evaluations/{batch['batch_id']}"
        f"/runs/{run['run_id']}/export?format=csv")
    assert export.status_code == 200, export.text
    assert export.headers["content-type"].startswith("text/csv")
    assert "sample_id" in export.text.splitlines()[0]
    missing = client.get(
        f"/api/v62/projects/{project_id}/mother-model-evaluations/{batch['batch_id']}"
        f"/runs/mmret_missing/export")
    assert missing.status_code == 404
    assert missing.json()["code"] == "MOTHER_EVAL_RUN_NOT_FOUND"
