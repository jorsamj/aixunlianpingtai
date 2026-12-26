"""The single formal reader of a mother-model evaluation run's committed result.

Every query path (detail, batch summary, sample paging, review, live metric
preview, formal metric report, CSV/JSON export) must consume this module instead of
scanning fixed shard file names. A result is only readable when the Task committed
it, and every identity claim inside it is re-verified before use.

Nothing here writes anything, imports Torch or guesses: a missing, wrong-attempt,
tampered or incomplete result is an explicit evidence error, while an ordinary
per-image inference failure is simply part of a legal partial result.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any, Iterable, Mapping, Sequence

from .mother_model_evaluation import MotherModelEvaluationError, verify_run_plan
from .task_runtime import TaskKind

RESULT_SCHEMA_VERSION = 1
#: A result manifest may not declare more shards than one run can legitimately have.
MAX_SHARDS = 64

EVIDENCE_INCOMPLETE = "MOTHER_EVAL_RESULT_INCOMPLETE"
EVIDENCE_MISSING = "MOTHER_EVAL_RESULT_MISSING"
EVIDENCE_MISMATCH = "MOTHER_EVAL_RESULT_DIGEST_MISMATCH"
EVIDENCE_SHARD = "MOTHER_EVAL_RESULT_SHARD_MISMATCH"
EVIDENCE_ATTEMPT = "MOTHER_EVAL_RESULT_ATTEMPT_MISMATCH"
EVIDENCE_IDENTITY = "MOTHER_EVAL_RESULT_IDENTITY_MISMATCH"
EVIDENCE_DUPLICATE = "MOTHER_EVAL_RESULT_DUPLICATE_SAMPLE"


def digest_json(value: Any) -> str:
    """The one canonical digest of a result document (excludes its own field)."""
    payload = value
    if isinstance(value, Mapping) and "result_digest" in value:
        payload = {key: item for key, item in value.items() if key != "result_digest"}
    if isinstance(value, Mapping) and "shard_digest" in value:
        payload = {key: item for key, item in value.items() if key != "shard_digest"}
    return hashlib.sha256(json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        default=str,
    ).encode("utf-8")).hexdigest()


def _fail(code: str, message: str, status: int = 409) -> None:
    raise MotherModelEvaluationError(code, message, status)


def _task_value(task: Any, name: str) -> Any:
    if isinstance(task, Mapping):
        return task.get(name)
    return getattr(task, name, None)


def read_run_result(artifacts, task, *, plan: Mapping[str, Any] | None = None,
                    project_id: str = "") -> dict[str, Any]:
    """Read and verify the committed result of one evaluation run.

    Returns ``{"published": bool, "legacy": bool, "result": ..., "shards": [...],
    "items": [...]}``. A run whose Task has no committed result is *not* an error
    for discovery (``published=False``), but a result that exists and fails any
    identity, digest, shard or sample check is.
    """
    task_id = str(_task_value(task, "task_id") or "")
    task_project = str(_task_value(task, "project_id") or "")
    expected_project = str(project_id or task_project)
    kind = _task_value(task, "kind")
    kind_value = str(getattr(kind, "value", kind) or "")
    if kind_value and kind_value != TaskKind.MOTHER_MODEL_EVALUATION.value:
        _fail(EVIDENCE_IDENTITY, "该任务不是母模型评测任务", 409)
    if task_project and expected_project and task_project != expected_project:
        _fail(EVIDENCE_IDENTITY, "评测任务不属于当前项目", 409)
    status = str(getattr(_task_value(task, "status"), "value",
                         _task_value(task, "status")) or "").upper()
    reference = str(_task_value(task, "result_ref") or "")
    if not reference:
        return {"published": False, "legacy": False, "result": {}, "shards": [],
                "items": [], "reference": "", "task_status": status}
    if status not in {"SUCCEEDED", "PARTIAL_SUCCESS", "FAILED"}:
        # A committed reference on a non-terminal task is not a readable formal
        # result yet; the task owner still owns publication.
        _fail(EVIDENCE_IDENTITY,
              "评测任务尚未进入正式终态，不能读取为正式结果")
    result = artifacts.read_json(task_id, reference, default=None)
    if not isinstance(result, dict) or not result:
        _fail(EVIDENCE_MISSING, "评测结果未正式提交或无法读取")
    if int(result.get("schema_version") or 0) != RESULT_SCHEMA_VERSION:
        _fail(EVIDENCE_IDENTITY, "评测结果版本不受支持")
    declared = str(result.get("result_digest") or "")
    if not declared or declared != digest_json(result):
        _fail(EVIDENCE_MISMATCH, "评测结果摘要不一致")
    if not str(result.get("task_id") or ""):
        _fail(EVIDENCE_IDENTITY, "评测结果缺少任务身份")
    if str(result.get("task_id")) != task_id:
        _fail(EVIDENCE_IDENTITY, "评测结果不属于当前任务")
    attempt = int(result.get("execution_attempt") if result.get("execution_attempt")
                  is not None else -1)
    if attempt < 0:
        _fail(EVIDENCE_ATTEMPT, "评测结果没有绑定执行尝试")
    frozen_samples: dict[str, str] = {}
    task_attempt = int(_task_value(task, "attempt") or 0)
    if task_attempt and attempt != task_attempt:
        # The committed manifest must belong to the execution the task actually
        # committed; a different attempt is either stale or forged.
        _fail(EVIDENCE_ATTEMPT, "评测结果的执行尝试与任务提交身份不一致")
    if plan is not None:
        verified_plan = verify_run_plan(plan)
        if str(result.get("plan_digest") or "") != str(
                verified_plan.get("plan_digest") or ""):
            _fail(EVIDENCE_IDENTITY, "评测结果与冻结计划不一致")
        if str((result.get("model") or {}).get("sha256") or "") != str(
                (verified_plan.get("model") or {}).get("sha256") or ""):
            _fail(EVIDENCE_IDENTITY, "评测结果的模型身份与冻结计划不一致")
        if str(result.get("batch_id") or "") != str(verified_plan.get("batch_id") or ""):
            _fail(EVIDENCE_IDENTITY, "评测结果的批次与冻结计划不一致")
        frozen_samples = {str(row.get("sample_id")): str(row.get("sha256") or "")
                          for row in verified_plan.get("samples") or ()}
    raw_shards = [item for item in result.get("shards") or () if isinstance(item, Mapping)]
    if not raw_shards or len(raw_shards) > MAX_SHARDS:
        _fail(EVIDENCE_INCOMPLETE, "评测结果分片清单无效")
    ordered = sorted(raw_shards, key=lambda item: int(item.get("offset") or 0))
    items: list[dict[str, Any]] = []
    expected_offset = 0
    seen: set[str] = set()
    for shard in ordered:
        reference_name = str(shard.get("ref") or "")
        if not reference_name or reference_name.startswith("/") or ".." in reference_name:
            _fail(EVIDENCE_SHARD, "评测结果分片引用非法")
        if int(shard.get("offset") or 0) != expected_offset:
            _fail(EVIDENCE_INCOMPLETE, "评测结果分片偏移不连续")
        body = artifacts.read_json(task_id, reference_name, default=None)
        if not isinstance(body, dict):
            _fail(EVIDENCE_INCOMPLETE, "评测结果分片缺失")
        if str(body.get("shard_digest") or "") != str(shard.get("shard_digest") or "") \
                or str(body.get("shard_digest") or "") != digest_json(body):
            _fail(EVIDENCE_SHARD, "评测结果分片摘要不一致")
        if int(body.get("execution_attempt") if body.get("execution_attempt")
               is not None else -1) != attempt:
            _fail(EVIDENCE_ATTEMPT, "评测分片属于其他执行尝试")
        if not str(body.get("task_id") or ""):
            _fail(EVIDENCE_IDENTITY, "评测分片缺少任务身份")
        if str(body.get("task_id")) != task_id:
            _fail(EVIDENCE_IDENTITY, "评测分片不属于当前任务")
        page = [dict(row) for row in body.get("items") or () if isinstance(row, Mapping)]
        if int(shard.get("sample_count") or 0) != len(page):
            _fail(EVIDENCE_INCOMPLETE, "评测分片样本数与声明不一致")
        for row in page:
            sample_id = str(row.get("sample_id") or "")
            if not sample_id:
                _fail(EVIDENCE_INCOMPLETE, "评测分片包含无样本身份的记录")
            if sample_id in seen:
                _fail(EVIDENCE_DUPLICATE, "评测结果包含重复样本")
            seen.add(sample_id)
            if row.get("execution_attempt") is None:
                _fail(EVIDENCE_ATTEMPT, "评测结果条目缺少执行尝试身份")
            if int(row.get("execution_attempt")) != attempt:
                _fail(EVIDENCE_ATTEMPT, "评测结果条目属于其他执行尝试")
            if not str(row.get("plan_digest") or ""):
                _fail(EVIDENCE_IDENTITY, "评测结果条目缺少计划摘要")
            if str(row.get("plan_digest")) != str(result.get("plan_digest") or ""):
                _fail(EVIDENCE_IDENTITY, "评测结果条目的计划摘要不一致")
            if frozen_samples:
                if sample_id not in frozen_samples:
                    _fail(EVIDENCE_INCOMPLETE, "评测结果包含冻结计划之外的样本")
                if str(row.get("image_sha256") or "") != frozen_samples[sample_id]:
                    _fail(EVIDENCE_IDENTITY, "评测结果条目的图片身份与冻结素材不一致")
            model_sha = str((result.get("model") or {}).get("sha256") or "")
            if model_sha and str(row.get("model_sha256") or "") != model_sha:
                _fail(EVIDENCE_IDENTITY, "评测结果条目的模型身份与本次执行不一致")
            if str(row.get("status")) not in {"succeeded", "failed"}:
                _fail(EVIDENCE_INCOMPLETE, "评测结果条目状态不是正式允许值")
            items.append(row)
        expected_offset += len(page)
    if frozen_samples:
        missing = set(frozen_samples) - seen
        if missing:
            _fail(EVIDENCE_INCOMPLETE,
                  f"评测结果缺少冻结样本：{len(missing)} 个")
    declared_count = int(result.get("sample_count") or len(items))
    if declared_count != len(items):
        _fail(EVIDENCE_INCOMPLETE, "评测结果样本数与分片内容不一致")
    succeeded = sum(1 for row in items if str(row.get("status")) == "succeeded")
    failed = sum(1 for row in items if str(row.get("status")) == "failed")
    if succeeded != int(result.get("processed_count") or 0) \
            or failed != int(result.get("failed_count") or 0):
        _fail(EVIDENCE_INCOMPLETE, "评测结果的成败计数与分片内容不一致")
    return {"published": True, "legacy": False, "result": result,
            "shards": ordered, "items": items, "reference": reference}


def page_items(snapshot: Mapping[str, Any], *, page: int = 1,
               page_size: int = 60) -> dict[str, Any]:
    """Page the verified items by global offset; windows may cross shards."""
    items = list(snapshot.get("items") or ())
    size = max(1, min(int(page_size or 60), 200))
    index = max(1, int(page or 1))
    global_offset = (index - 1) * size
    window = items[global_offset:global_offset + size]
    return {
        "items": window,
        "page": index,
        "page_size": size,
        "total": len(items),
        "offset": global_offset,
        "has_next": global_offset + size < len(items),
        "has_previous": global_offset > 0,
    }


__all__ = [
    "MAX_SHARDS",
    "RESULT_SCHEMA_VERSION",
    "digest_json",
    "page_items",
    "read_run_result",
]
