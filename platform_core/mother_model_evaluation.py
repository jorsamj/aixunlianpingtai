"""Mother-model independent evaluation: frozen contract and plan identity.

This module is pure business logic (no Torch, no HTTP, no storage writes). It owns
what an evaluation batch *is*: which mother models are eligible, which isolated
samples belong to it, which inference parameters each run uses, how source class
names map to the evaluation categories, and the digest that freezes all of it.

It never touches an algorithm version, never creates a training version and never
writes into an algorithm evaluation report.
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Iterable, Mapping, Sequence

SCHEMA_VERSION = 1
POLICY_VERSION = "mother_model_evaluation_v1"

#: Supported inference sizes. A size is accepted only when it is a multiple of the
#: model stride (the worker re-checks the real model stride before loading).
ALLOWED_IMG_SIZES = (320, 480, 640, 800, 960, 1280)
DEFAULT_IMG_SIZE = 640
DEFAULT_CONFIDENCE = 0.25
DEFAULT_NMS_IOU = 0.70
#: The official metric protocol must see the whole prediction set, not the boxes
#: that survive a display threshold.
METRIC_CONFIDENCE = 0.001
MAX_RUNS_PER_BATCH = 8
MAX_SAMPLES_PER_BATCH = 500
#: Bounded per-run sample count keeps one task from becoming an unbounded job.
MAX_SAMPLES_PER_RUN = 500

MODE_REVIEW = "review"
MODE_METRICS = "metrics"
MODES = (MODE_REVIEW, MODE_METRICS)

STATUS_PENDING = "pending"
STATUS_RUNNING = "running"
STATUS_SUCCEEDED = "succeeded"
STATUS_FAILED = "failed"
STATUS_CANCELLED = "cancelled"
RUN_STATUSES = (STATUS_PENDING, STATUS_RUNNING, STATUS_SUCCEEDED,
                STATUS_FAILED, STATUS_CANCELLED)

_SHA256 = re.compile(r"^[0-9a-f]{64}$")


class MotherModelEvaluationError(RuntimeError):
    """A refusal with a stable code the API can return verbatim."""

    def __init__(self, code: str, message: str, status_code: int = 422) -> None:
        super().__init__(str(message))
        self.code = str(code)
        self.status_code = int(status_code)


def label_key(value: object) -> str:
    """Case/whitespace-insensitive class-name identity (no guessing)."""
    return re.sub(r"[\s_\-]+", "", str(value or "")).strip().lower()


def normalize_image_size(value: object) -> int:
    try:
        size = int(value)
    except (TypeError, ValueError) as error:
        raise MotherModelEvaluationError(
            "MOTHER_EVAL_IMG_SIZE_INVALID", "推理尺寸必须是整数像素") from error
    if size not in ALLOWED_IMG_SIZES:
        raise MotherModelEvaluationError(
            "MOTHER_EVAL_IMG_SIZE_INVALID",
            f"不支持的推理尺寸 {size}；可选 {', '.join(str(item) for item in ALLOWED_IMG_SIZES)}",
        )
    return size


def normalize_run_params(row: Mapping[str, Any] | None) -> dict[str, Any]:
    """One run's inference parameters; the same defaults the product promises."""
    raw = dict(row or {})
    imgsz = normalize_image_size(raw.get("imgsz", DEFAULT_IMG_SIZE))
    try:
        confidence = float(raw.get("confidence", DEFAULT_CONFIDENCE))
        iou = float(raw.get("iou", DEFAULT_NMS_IOU))
    except (TypeError, ValueError) as error:
        raise MotherModelEvaluationError(
            "MOTHER_EVAL_PARAMS_INVALID", "置信度与 NMS IoU 必须是数值") from error
    if not 0.0 < confidence < 1.0 or not 0.0 < iou < 1.0:
        raise MotherModelEvaluationError(
            "MOTHER_EVAL_PARAMS_INVALID", "置信度与 NMS IoU 必须位于 0 与 1 之间")
    # The isolated evaluation never takes a GPU or an arbitrary device.
    return {"imgsz": imgsz, "confidence": confidence, "iou": iou, "device": "cpu",
            "metric_confidence": METRIC_CONFIDENCE}


def normalize_samples(rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Freeze the isolated sample list in the user's order."""
    samples: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in rows or ():
        if not isinstance(row, Mapping):
            raise MotherModelEvaluationError(
                "MOTHER_EVAL_SAMPLE_INVALID", "评测素材记录无效")
        sample_id = str(row.get("sample_id") or "").strip()
        digest = str(row.get("sha256") or "").strip().lower()
        if not sample_id or sample_id in seen:
            raise MotherModelEvaluationError(
                "MOTHER_EVAL_SAMPLE_INVALID", "评测素材编号缺失或重复")
        if not _SHA256.match(digest):
            raise MotherModelEvaluationError(
                "MOTHER_EVAL_SAMPLE_INVALID", f"评测素材 {sample_id} 缺少完整内容摘要")
        size = int(row.get("size_bytes") or 0)
        if size <= 0:
            raise MotherModelEvaluationError(
                "MOTHER_EVAL_SAMPLE_INVALID", f"评测素材 {sample_id} 文件大小无效")
        width = int(row.get("width") or 0)
        height = int(row.get("height") or 0)
        if width <= 0 or height <= 0:
            raise MotherModelEvaluationError(
                "MOTHER_EVAL_SAMPLE_INVALID", f"评测素材 {sample_id} 缺少真实像素尺寸")
        seen.add(sample_id)
        samples.append({
            "sample_id": sample_id,
            "filename": str(row.get("filename") or ""),
            "sha256": digest,
            "size_bytes": size,
            "width": width,
            "height": height,
            "storage_ref": str(row.get("storage_ref") or ""),
            "dataset_id": str(row.get("dataset_id") or ""),
            "content_type": str(row.get("content_type") or ""),
        })
    if not samples:
        raise MotherModelEvaluationError(
            "MOTHER_EVAL_SAMPLES_REQUIRED", "请先上传并选择本次评测素材")
    if len(samples) > MAX_SAMPLES_PER_BATCH:
        raise MotherModelEvaluationError(
            "MOTHER_EVAL_SAMPLES_TOO_MANY",
            f"单次评测最多 {MAX_SAMPLES_PER_BATCH} 张素材")
    return samples


def category_map(
    source_names: Sequence[Mapping[str, Any]], target_codes: Sequence[str],
) -> dict[str, Any]:
    """Map evaluation categories onto this model's original class ids.

    Only an exact normalized name match is automatic; anything else stays
    unsupported and is reported as such. Class-id equality across two models means
    nothing, so no numeric comparison is ever made here.
    """
    names = [(int(row["class_id"]), str(row.get("name") or ""))
             for row in source_names if isinstance(row, Mapping)]
    by_key: dict[str, list[tuple[int, str]]] = {}
    for class_id, name in names:
        key = label_key(name)
        if key:
            by_key.setdefault(key, []).append((class_id, name))
    mapping: list[dict[str, Any]] = []
    unsupported: list[str] = []
    for code in target_codes or ():
        category = str(code or "").strip()
        if not category:
            continue
        matches = by_key.get(label_key(category), [])
        if len(matches) != 1:
            unsupported.append(category)
            continue
        class_id, name = matches[0]
        mapping.append({"category": category, "source_class_id": class_id,
                        "source_name": name, "match": "exact_name"})
    return {"mapping": mapping, "unsupported_categories": unsupported,
            "source_class_count": len(names)}


def normalize_runs(
    runs: Iterable[Mapping[str, Any]],
    *,
    eligible_models: Mapping[str, Mapping[str, Any]],
    categories: Sequence[str],
) -> list[dict[str, Any]]:
    """Validate every requested model run against the qualified catalogue."""
    normalized: list[dict[str, Any]] = []
    seen: set[tuple[str, int]] = set()
    for row in runs or ():
        if not isinstance(row, Mapping):
            raise MotherModelEvaluationError(
                "MOTHER_EVAL_RUN_INVALID", "评测运行记录无效")
        asset_id = str(row.get("asset_id") or "").strip()
        model = eligible_models.get(asset_id)
        if model is None:
            raise MotherModelEvaluationError(
                "MOTHER_EVAL_MODEL_NOT_ELIGIBLE",
                "所选母模型未通过正式安全核验或不在本项目可用范围", 403)
        params = normalize_run_params(row)
        key = (asset_id, params["imgsz"])
        if key in seen:
            raise MotherModelEvaluationError(
                "MOTHER_EVAL_RUN_DUPLICATE",
                "同一母模型与同一推理尺寸不能重复提交")
        seen.add(key)
        mapping = category_map(model.get("names") or (), categories)
        normalized.append({
            "asset_id": asset_id,
            "label": str(model.get("label") or model.get("name") or asset_id),
            "sha256": str(model.get("sha256") or "").lower(),
            "size_bytes": int(model.get("size_bytes") or 0),
            "framework": str(model.get("framework") or "ultralytics"),
            "task": str(model.get("task") or "detect"),
            "architecture": str(model.get("architecture") or ""),
            "source_classes": [{"class_id": int(item["class_id"]),
                                "name": str(item.get("name") or "")}
                               for item in (model.get("names") or ())],
            "params": params,
            "category_mapping": mapping,
        })
    if not normalized:
        raise MotherModelEvaluationError(
            "MOTHER_EVAL_MODEL_REQUIRED", "请至少选择一个母模型")
    if len(normalized) > MAX_RUNS_PER_BATCH:
        raise MotherModelEvaluationError(
            "MOTHER_EVAL_RUNS_TOO_MANY", f"单次评测最多 {MAX_RUNS_PER_BATCH} 个运行组合")
    return normalized


def plan_digest(plan: Mapping[str, Any]) -> str:
    payload = {key: value for key, value in dict(plan).items() if key != "plan_digest"}
    return hashlib.sha256(json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str,
    ).encode("utf-8")).hexdigest()


def freeze_run_plan(
    *,
    batch_id: str,
    project_id: str,
    run: Mapping[str, Any],
    samples: Sequence[Mapping[str, Any]],
    categories: Sequence[str],
    mode: str,
    dataset_id: str = "",
    operator: str = "",
) -> dict[str, Any]:
    """The immutable input of exactly one model run."""
    if mode not in MODES:
        raise MotherModelEvaluationError(
            "MOTHER_EVAL_MODE_INVALID", "评测方式无效")
    frozen_samples = normalize_samples(samples)
    if len(frozen_samples) > MAX_SAMPLES_PER_RUN:
        raise MotherModelEvaluationError(
            "MOTHER_EVAL_SAMPLES_TOO_MANY", "单个运行处理的素材数量超出上限")
    plan: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "policy_version": POLICY_VERSION,
        "batch_id": str(batch_id),
        "project_id": str(project_id),
        "dataset_id": str(dataset_id or ""),
        "mode": mode,
        "categories": [str(code) for code in categories],
        "model": {
            "asset_id": str(run.get("asset_id") or ""),
            "label": str(run.get("label") or ""),
            "sha256": str(run.get("sha256") or "").lower(),
            "size_bytes": int(run.get("size_bytes") or 0),
            "framework": str(run.get("framework") or ""),
            "task": str(run.get("task") or ""),
            "architecture": str(run.get("architecture") or ""),
            "source_classes": [dict(item) for item in run.get("source_classes") or ()],
        },
        "params": dict(run.get("params") or {}),
        "category_mapping": dict(run.get("category_mapping") or {}),
        "samples": frozen_samples,
        "operator": str(operator or ""),
    }
    if not plan["model"]["sha256"] or plan["model"]["size_bytes"] <= 0:
        raise MotherModelEvaluationError(
            "MOTHER_EVAL_MODEL_IDENTITY_INVALID", "母模型缺少可核验的权重身份")
    plan["plan_digest"] = plan_digest(plan)
    return plan


def verify_run_plan(plan: Mapping[str, Any]) -> dict[str, Any]:
    """Re-check a frozen run plan before any inference happens."""
    if not isinstance(plan, Mapping) or not plan:
        raise MotherModelEvaluationError(
            "MOTHER_EVAL_PLAN_MISSING", "缺少冻结的评测计划")
    if int(plan.get("schema_version") or 0) != SCHEMA_VERSION:
        raise MotherModelEvaluationError(
            "MOTHER_EVAL_PLAN_UNSUPPORTED", "评测计划版本不受支持")
    if str(plan.get("policy_version") or "") != POLICY_VERSION:
        raise MotherModelEvaluationError(
            "MOTHER_EVAL_PLAN_UNSUPPORTED", "评测策略版本不受支持")
    declared = str(plan.get("plan_digest") or "")
    if declared != plan_digest(plan):
        raise MotherModelEvaluationError(
            "MOTHER_EVAL_PLAN_DIGEST_MISMATCH", "评测计划摘要不一致，计划可能被修改")
    model = plan.get("model") or {}
    if not _SHA256.match(str(model.get("sha256") or "").lower()):
        raise MotherModelEvaluationError(
            "MOTHER_EVAL_MODEL_IDENTITY_INVALID", "评测计划的母模型摘要无效")
    params = normalize_run_params(plan.get("params"))
    if params != dict(plan.get("params") or {}):
        raise MotherModelEvaluationError(
            "MOTHER_EVAL_PARAMS_INVALID", "评测计划的推理参数与正式合同不一致")
    normalize_samples(plan.get("samples") or ())
    if str(plan.get("mode")) not in MODES:
        raise MotherModelEvaluationError("MOTHER_EVAL_MODE_INVALID", "评测方式无效")
    return dict(plan)


def batch_status(runs: Iterable[Mapping[str, Any]]) -> str:
    """Batch state is the honest summary of its real run states."""
    states = [str(row.get("status") or STATUS_PENDING) for row in runs or ()]
    if not states:
        return STATUS_PENDING
    if any(state in {"cancelling"} for state in states):
        return "cancelling"
    if any(state in {STATUS_RUNNING} for state in states):
        return STATUS_RUNNING
    if any(state == STATUS_PENDING for state in states):
        return STATUS_RUNNING if any(
            state in {STATUS_SUCCEEDED, STATUS_FAILED} for state in states) else STATUS_PENDING
    if all(state == STATUS_SUCCEEDED for state in states):
        return STATUS_SUCCEEDED
    if all(state == STATUS_CANCELLED for state in states):
        return STATUS_CANCELLED
    if any(state in {STATUS_SUCCEEDED, "partial_success"} for state in states):
        return "partial"
    if any(state == "partial_success" for state in states):
        return "partial"
    return STATUS_FAILED


__all__ = [
    "ALLOWED_IMG_SIZES",
    "DEFAULT_CONFIDENCE",
    "DEFAULT_IMG_SIZE",
    "DEFAULT_NMS_IOU",
    "MAX_RUNS_PER_BATCH",
    "MAX_SAMPLES_PER_BATCH",
    "MODE_METRICS",
    "MODE_REVIEW",
    "MODES",
    "METRIC_CONFIDENCE",
    "MotherModelEvaluationError",
    "POLICY_VERSION",
    "SCHEMA_VERSION",
    "batch_status",
    "category_map",
    "freeze_run_plan",
    "label_key",
    "normalize_image_size",
    "normalize_run_params",
    "normalize_runs",
    "normalize_samples",
    "plan_digest",
    "verify_run_plan",
]
