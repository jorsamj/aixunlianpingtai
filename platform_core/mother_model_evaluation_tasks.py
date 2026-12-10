"""Durable worker for one mother-model evaluation run.

One run = one model + one parameter set over the frozen sample batch. The model is
loaded exactly once per run, the samples are processed in their frozen order, and
the real YOLO detections are published as a bounded artifact. The handler never
creates an algorithm version, never writes an evaluation report and never leaves
the isolated sample area.

Handler registration goes through the existing worker registry; nothing here
creates a queue, scheduler or second task runtime.
"""
from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from .mother_model_evaluation import (
    MotherModelEvaluationError,
    verify_run_plan,
)
from .mother_model_evaluation_store import (
    MotherModelEvaluationStore, dataset_root, store_path,
)
from .task_runtime import TaskKind, TaskStatus

RESOURCE_KEY = "mother.eval"
CAPABILITY = "mother-eval.infer"
PLAN_REF = "mother-eval-plan.json"
DETECTIONS_REF = "detections.json"
RESULT_REF = "result.json"
#: Bounded result pages keep one HTTP response and one frontend state small.
PAGE_SIZE = 60


def worker_registration(data_dir: Path):
    return {
        "handlers": {TaskKind.MOTHER_MODEL_EVALUATION: MotherModelEvaluationHandler(data_dir)},
        "capabilities": {CAPABILITY},
    }


def _sha256(path: Path) -> str:
    import hashlib

    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class MotherModelEvaluationHandler:
    """The isolated evaluation worker; registered through the existing registry."""

    resource_key = RESOURCE_KEY

    def __init__(self, data_dir: str | Path, *,
                 predictor: Callable[[str], Callable[[Path], Any]] | None = None,
                 model_path: Callable[[Mapping[str, Any]], Path] | None = None):
        self.data_dir = Path(data_dir).resolve()
        self._predictor = predictor
        self._model_path = model_path

    # -- identity --------------------------------------------------------
    def _model_source(self, plan: Mapping[str, Any]) -> Path:
        if self._model_path is not None:
            path = Path(self._model_path(plan))
        else:
            from . import mother_model_assets

            asset = mother_model_assets.get_asset(
                self.data_dir, str((plan.get("model") or {}).get("asset_id") or ""))
            if not asset:
                raise MotherModelEvaluationError(
                    "MOTHER_EVAL_MODEL_MISSING", "母模型资产未登记，无法执行评测", 410)
            path = Path(str(asset.get("path") or ""))
        if not path.is_file():
            raise MotherModelEvaluationError(
                "MOTHER_EVAL_MODEL_MISSING", "母模型权重文件不存在，无法执行评测", 410)
        return path

    def _materialize_model(self, plan: Mapping[str, Any], root: Path) -> Path:
        """Copy the weights into the run workspace and prove the frozen identity."""
        source = self._model_source(plan)
        model = plan.get("model") or {}
        expected_sha = str(model.get("sha256") or "").lower()
        expected_size = int(model.get("size_bytes") or 0)
        if source.stat().st_size != expected_size or _sha256(source) != expected_sha:
            raise MotherModelEvaluationError(
                "MOTHER_EVAL_MODEL_IDENTITY_CHANGED",
                "母模型权重与冻结身份不一致（可能已被替换），已停止评测", 409)
        root.mkdir(parents=True, exist_ok=True)
        target = root / f"model-{expected_sha[:16]}.pt"
        if not target.is_file() or _sha256(target) != expected_sha:
            temporary = root / f".model-{expected_sha[:16]}.tmp"
            temporary.write_bytes(source.read_bytes())
            os.replace(temporary, target)
        return target

    # -- inference -------------------------------------------------------
    def _predictor_for(self, model_path: Path, plan: Mapping[str, Any]):
        if self._predictor is not None:
            return self._predictor(str(model_path))
        from ultralytics import YOLO

        params = dict(plan.get("params") or {})
        model = YOLO(str(model_path))

        def predict(image_path: Path):
            started = time.perf_counter()
            results = model.predict(
                source=str(image_path),
                imgsz=int(params.get("imgsz") or 640),
                conf=float(params.get("metric_confidence") or 0.001),
                iou=float(params.get("iou") or 0.7),
                device="cpu", verbose=False,
            )
            elapsed = (time.perf_counter() - started) * 1000.0
            result = results[0] if results else None
            boxes = getattr(result, "boxes", None)
            rows: list[dict[str, Any]] = []
            if boxes is not None:
                names = getattr(result, "names", None) or {}
                for box, class_id, confidence in zip(
                    boxes.xyxy.detach().cpu().tolist(),
                    boxes.cls.detach().cpu().tolist(),
                    boxes.conf.detach().cpu().tolist(),
                ):
                    index = int(class_id)
                    rows.append({
                        "class_id": index,
                        "class_name": str(names.get(index, "") if isinstance(names, Mapping)
                                          else ""),
                        "confidence": float(confidence),
                        "xyxy": [float(value) for value in box],
                    })
            return {"detections": rows, "inference_ms": round(elapsed, 2)}

        return predict

    # -- handler ---------------------------------------------------------
    def run(self, context) -> tuple[TaskStatus, str | None]:
        plan = verify_run_plan(context.artifacts.read_json(
            context.task.task_id, PLAN_REF, default={}))
        project_id = str(context.task.project_id)
        workspace_root = self.data_dir / "task_runtime"
        workspace_root.mkdir(parents=True, exist_ok=True)
        workspace = Path(tempfile.mkdtemp(
            dir=workspace_root,
            prefix=f"mother-eval-{context.task.task_id[:20]}-",
        ))
        started_at = time.perf_counter()
        detections: list[dict[str, Any]] = []
        failures: list[dict[str, Any]] = []
        processed = 0
        total = len(plan["samples"])
        try:
            model_path = self._materialize_model(plan, workspace)
            predict = self._predictor_for(model_path, plan)
            project_root = self.data_dir / "projects" / project_id
            store = MotherModelEvaluationStore(store_path(project_root))
            for index, sample in enumerate(plan["samples"]):
                context.assert_current_execution()
                context.heartbeat(progress=round(100.0 * index / max(1, total), 1),
                                  stage="mother_eval_infer",
                                  message=f"母模型评测 {index + 1}/{total}")
                row: dict[str, Any] = {
                    "sample_id": sample["sample_id"],
                    "image_sha256": sample["sha256"],
                    "width": int(sample["width"]),
                    "height": int(sample["height"]),
                    "asset_id": plan["model"]["asset_id"],
                    "model_sha256": plan["model"]["sha256"],
                    "params": dict(plan["params"]),
                }
                try:
                    path = store.sample_file(project_root, sample)
                    outcome = predict(path)
                    boxes = list(outcome.get("detections") or ())
                    row.update({
                        "status": "succeeded",
                        "detection_count": len(boxes),
                        "detections": boxes,
                        "inference_ms": outcome.get("inference_ms"),
                    })
                    processed += 1
                except MotherModelEvaluationError:
                    raise
                except Exception as error:  # one bad sample must not lose the run
                    row.update({"status": "failed",
                                "error": f"{type(error).__name__}: {error}"})
                    failures.append({"sample_id": sample["sample_id"],
                                     "error": row["error"]})
                detections.append(row)
            elapsed_ms = round((time.perf_counter() - started_at) * 1000.0, 2)
            written = 0
            for start in range(0, len(detections), PAGE_SIZE):
                page = detections[start:start + PAGE_SIZE]
                reference = DETECTIONS_REF if start == 0 else (
                    f"detections-{start // PAGE_SIZE + 1}.json")
                context.artifacts.atomic_write_json(
                    context.task.task_id, reference,
                    {"schema_version": 1, "plan_digest": plan["plan_digest"],
                     "offset": start, "items": page})
                written += 1
            result = {
                "schema_version": 1,
                "ok": True,
                "batch_id": plan["batch_id"],
                "plan_digest": plan["plan_digest"],
                "model": {"asset_id": plan["model"]["asset_id"],
                          "sha256": plan["model"]["sha256"]},
                "params": dict(plan["params"]),
                # Only the total is measured; no phase split is invented.
                "timing": {"total_ms": elapsed_ms, "phases_measured": False},
                "sample_count": total,
                "processed_count": processed,
                "failed_count": len(failures),
                "detection_count": sum(int(row.get("detection_count") or 0)
                                       for row in detections
                                       if row.get("status") == "succeeded"),
                "shards": written,
                "failures": failures[:20],
                # Every shard of this attempt is declared so a reader can prove
                # completeness instead of trusting a fixed file name.
                "shard_refs": [
                    DETECTIONS_REF if index == 0 else f"detections-{index + 1}.json"
                    for index in range(written)],
                "execution_attempt": getattr(context.task, "attempt", None),
            }
            context.artifacts.atomic_write_json(context.task.task_id, RESULT_REF, result)
            # The Task state is the honest summary of real per-image outcomes:
            # a zero-detection sample is still a success, an inference failure is
            # not, and a run where nothing could be inferred is a failure.
            if processed == 0:
                return TaskStatus.FAILED, RESULT_REF
            if failures:
                return TaskStatus.PARTIAL_SUCCESS, RESULT_REF
            return TaskStatus.SUCCEEDED, RESULT_REF
        finally:
            import shutil

            shutil.rmtree(workspace, ignore_errors=True)


__all__ = [
    "CAPABILITY",
    "DETECTIONS_REF",
    "MotherModelEvaluationHandler",
    "PAGE_SIZE",
    "PLAN_REF",
    "RESOURCE_KEY",
    "RESULT_REF",
    "worker_registration",
]
