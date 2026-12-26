"""Real CPU mother-model evaluation: real YOLO weights, real detections."""
from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path

import pytest

pytest.importorskip("torch")
pytest.importorskip("ultralytics")

from PIL import Image

from platform_core import mother_model_assets
from platform_core.mother_model_evaluation import freeze_run_plan, normalize_runs
from platform_core.mother_model_evaluation_store import (
    MotherModelEvaluationStore, store_path,
)
from platform_core.mother_model_evaluation_tasks import (
    DETECTIONS_REF, PLAN_REF, RESULT_REF, MotherModelEvaluationHandler,
)


class _Artifacts:
    def __init__(self, root: Path):
        self.root = root

    def _path(self, task_id: str, reference: str) -> Path:
        target = self.root / task_id / reference
        target.parent.mkdir(parents=True, exist_ok=True)
        return target

    def atomic_write_json(self, task_id, reference, payload):
        path = self._path(task_id, reference)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        temporary.replace(path)

    def read_json(self, task_id, reference, default=None):
        path = self.root / task_id / reference
        if not path.is_file():
            return default
        return json.loads(path.read_text(encoding="utf-8"))


class _Context:
    def __init__(self, task, artifacts, heartbeat=None):
        self.task = task
        self.artifacts = artifacts
        self._heartbeat = heartbeat

    def assert_current_execution(self):
        return True

    def heartbeat(self, **_kwargs):
        if self._heartbeat is not None:
            self._heartbeat()
        return True


class _Task:
    def __init__(self, task_id, project_id):
        self.task_id = task_id
        self.project_id = project_id


def _png(path: Path, colour=(200, 60, 40)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (320, 240), colour).save(buffer, format="PNG")
    payload = buffer.getvalue()
    path.write_bytes(payload)
    return payload


def _real_weights() -> Path:
    """Locate the real yolo11n fixture without downloading anything."""
    import os

    from platform_core.runtime_paths import resolve_data_dir

    candidates = [
        Path(os.environ.get("MC_MOTHER_MODEL_FIXTURE", "")),
        Path(resolve_data_dir()) / "models" / "yolo11n.pt",
        Path(r"D:\lab\yolosuanfa\Ultralytics\yolo11n.pt"),
    ]
    for candidate in candidates:
        # A real detection checkpoint is megabytes; the tiny files in this
        # workspace are truncated copies and must never be treated as weights.
        if candidate and candidate.is_file() and candidate.stat().st_size > 1_000_000:
            return candidate
    pytest.skip("no real yolo11n.pt fixture in this environment")


def _real_mother(data_dir: Path, project_id: str) -> dict:
    data_dir.mkdir(parents=True, exist_ok=True)
    source = data_dir / "models" / "yolo11n.pt"
    source.parent.mkdir(parents=True, exist_ok=True)
    import shutil

    shutil.copyfile(_real_weights(), source)
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    asset = mother_model_assets.initial_asset(data_dir, source, digest, source="upload")
    row = mother_model_assets.put_asset(data_dir, {
        "asset_id": asset["asset_id"], "name": source.name, "path": str(source.resolve()),
        "size_bytes": source.stat().st_size, "sha256": digest,
        "validation_status": "VERIFIED", "trainable": True,
        "public_mother_eligible": True, "public_mother_code": "", "public_mother_detail": "",
        "names": [{"class_id": index, "name": name} for index, name in enumerate(
            ["person", "bicycle", "car", "motorcycle", "airplane"])],
        "nc": 5, "task": "detect", "framework": "ultralytics",
        "verification_method": "official_release_sha256",
    })
    return row


def test_real_cpu_evaluation_publishes_real_detections(tmp_path):
    data_dir = tmp_path
    project_id = "mmeval-project"
    project_root = data_dir / "projects" / project_id
    project_root.mkdir(parents=True)
    model = _real_mother(data_dir, project_id)
    store = MotherModelEvaluationStore(store_path(project_root))
    samples = []
    for index, colour in enumerate([(200, 60, 40), (30, 120, 200)]):
        source = tmp_path / f"sample-{index}.png"
        payload = _png(source, colour)
        samples.append(store.register_sample(
            project_root, dataset_id="ds_real", filename=source.name, payload=payload,
            content_type="image/png", width=320, height=240))
    run = normalize_runs(
        [{"asset_id": model["asset_id"], "imgsz": 640}],
        eligible_models={model["asset_id"]: {
            "label": "yolo11n", "sha256": model["sha256"],
            "size_bytes": model["size_bytes"], "framework": "ultralytics",
            "task": "detect", "architecture": "yolo11n",
            "names": model["names"], "nc": 5}},
        categories=["person", "car"],
    )[0]
    plan = freeze_run_plan(batch_id="batch-real", project_id=project_id, run=run,
                           samples=samples, categories=["person", "car"],
                           mode="review", dataset_id="ds_real")
    task_id = "mmret_real_0001"
    artifacts = _Artifacts(tmp_path / "artifacts")
    artifacts.atomic_write_json(task_id, PLAN_REF, plan)
    handler = MotherModelEvaluationHandler(data_dir)
    status, reference = handler.run(_Context(_Task(task_id, project_id), artifacts))
    assert str(getattr(status, "value", status)) == "SUCCEEDED"
    # The result is the root manifest; the attempt is bound inside the evidence.
    assert reference == f"attempt-0/{RESULT_REF}"
    result = artifacts.read_json(task_id, reference, default={})
    assert result["ok"] is True
    assert result["sample_count"] == 2 and result["processed_count"] == 2
    assert result["failed_count"] == 0
    assert result["plan_digest"] == plan["plan_digest"]
    assert result["timing"]["phases_measured"] is False
    assert result["execution_attempt"] == 0
    assert result["result_digest"] and result["shards"]
    shard_ref = result["shards"][0]["ref"]
    assert shard_ref == f"attempt-0/{DETECTIONS_REF}"
    shard = artifacts.read_json(task_id, shard_ref, default={})
    assert shard["execution_attempt"] == 0
    assert shard["plan_digest"] == plan["plan_digest"]
    assert shard["shard_digest"] == result["shards"][0]["shard_digest"]
    assert len(shard["items"]) == 2
    for row in shard["items"]:
        assert row["status"] == "succeeded"
        assert row["asset_id"] == plan["model"]["asset_id"]
        assert row["model_sha256"] == plan["model"]["sha256"]
        # Real YOLO evidence: boxes are original-pixel xyxy with a real class id.
        for box in row["detections"]:
            assert 0 <= box["class_id"] < 5
            assert 0.0 < box["confidence"] <= 1.0
            x1, y1, x2, y2 = box["xyxy"]
            assert 0 <= x1 <= x2 <= 320 and 0 <= y1 <= y2 <= 240


def test_a_replaced_model_is_refused_before_any_inference(tmp_path):
    data_dir = tmp_path
    project_id = "mmeval-replaced"
    project_root = data_dir / "projects" / project_id
    project_root.mkdir(parents=True)
    model = _real_mother(data_dir, project_id)
    store = MotherModelEvaluationStore(store_path(project_root))
    source = tmp_path / "sample.png"
    payload = _png(source)
    sample = store.register_sample(project_root, dataset_id="ds", filename=source.name,
                                   payload=payload, content_type="image/png",
                                   width=320, height=240)
    run = normalize_runs(
        [{"asset_id": model["asset_id"], "imgsz": 640}],
        eligible_models={model["asset_id"]: {
            "label": "yolo11n", "sha256": model["sha256"],
            "size_bytes": model["size_bytes"], "framework": "ultralytics",
            "task": "detect", "architecture": "yolo11n", "names": model["names"]}},
        categories=["person"],
    )[0]
    plan = freeze_run_plan(batch_id="b", project_id=project_id, run=run,
                           samples=[sample], categories=["person"], mode="review")
    # Freeze the identity, then change the real bytes on disk.
    plan["model"]["sha256"] = "0" * 64
    from platform_core.mother_model_evaluation import plan_digest as _digest
    plan["plan_digest"] = _digest(plan)
    task_id = "mmret_replaced"
    artifacts = _Artifacts(tmp_path / "artifacts")
    artifacts.atomic_write_json(task_id, PLAN_REF, plan)
    handler = MotherModelEvaluationHandler(data_dir)
    with pytest.raises(Exception) as caught:
        handler.run(_Context(_Task(task_id, project_id), artifacts))
    assert "MOTHER_EVAL_MODEL_IDENTITY_CHANGED" in str(
        getattr(caught.value, "code", caught.value))
