"""Durable business records for isolated mother-model evaluation.

The store owns only the evaluation's own business record: batches, their isolated
sample datasets, the per-model run identities and the manual review records. Task
state itself is never duplicated as authority here - a run's task id is kept so the
API can read the real Task, and the displayed status is reconciled against it.

Records live in the project business directory under a file lock, with a revision
counter, exactly like the other project business files.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from filelock import FileLock

from .mother_model_evaluation import (
    MotherModelEvaluationError,
    STATUS_PENDING,
    batch_status,
)

STORE_NAME = "mother_model_evaluations.json"
DATASET_DIR = "mother-eval-samples"
SCHEMA_VERSION = 1

REVIEW_STATES = ("unreviewed", "correct", "false_positive", "false_negative", "both")
GT_STATES = ("unannotated", "annotated", "confirmed_empty")

_SAFE_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_SAFE_SUFFIX = re.compile(r"^\.[A-Za-z0-9]{2,6}$")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def store_path(project_dir: str | Path) -> Path:
    return Path(project_dir) / STORE_NAME


def dataset_root(project_dir: str | Path, dataset_id: str) -> Path:
    if not _SAFE_ID.match(str(dataset_id or "")):
        raise MotherModelEvaluationError(
            "MOTHER_EVAL_DATASET_ID_INVALID", "评测素材批次编号无效")
    return Path(project_dir) / DATASET_DIR / str(dataset_id)


def new_identifier(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:24]}"


class MotherModelEvaluationStore:
    def __init__(self, path: str | Path, *, clock=utc_now) -> None:
        self.path = Path(path)
        self._clock = clock
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = FileLock(str(self.path) + ".lock")

    # -- low level -------------------------------------------------------
    def _read(self) -> dict[str, Any]:
        if not self.path.is_file():
            return {"schema_version": SCHEMA_VERSION, "revision": 0, "batches": {}}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise MotherModelEvaluationError(
                "MOTHER_EVAL_STORE_INVALID", "母模型评测记录无法读取", 500) from error
        if not isinstance(data, dict):
            raise MotherModelEvaluationError(
                "MOTHER_EVAL_STORE_INVALID", "母模型评测记录结构无效", 500)
        data.setdefault("batches", {})
        data.setdefault("revision", 0)
        data.setdefault("schema_version", SCHEMA_VERSION)
        return data

    def _write(self, data: Mapping[str, Any]) -> None:
        payload = dict(data)
        payload["revision"] = int(payload.get("revision") or 0) + 1
        payload["updated_at"] = self._clock()
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(payload, ensure_ascii=False, sort_keys=True,
                                        indent=2), encoding="utf-8")
        os.replace(temporary, self.path)

    # -- batches ---------------------------------------------------------
    def create_batch(self, record: Mapping[str, Any]) -> dict[str, Any]:
        batch_id = str(record.get("batch_id") or new_identifier("mmeval"))
        with self._lock:
            data = self._read()
            if batch_id in data["batches"]:
                raise MotherModelEvaluationError(
                    "MOTHER_EVAL_BATCH_EXISTS", "评测批次编号已存在", 409)
            batch = dict(record)
            batch["batch_id"] = batch_id
            batch["created_at"] = str(record.get("created_at") or self._clock())
            batch.setdefault("revision", int(data["revision"]) + 1)
            batch["status"] = batch_status(batch.get("runs") or ())
            data["batches"][batch_id] = batch
            self._write(data)
            return dict(batch)

    def get_batch(self, batch_id: str) -> dict[str, Any] | None:
        with self._lock:
            batch = self._read()["batches"].get(str(batch_id))
            return dict(batch) if isinstance(batch, dict) else None

    def list_batches(self, *, limit: int = 20, cursor: str = "",
                     status: str = "", query: str = "") -> dict[str, Any]:
        with self._lock:
            rows = list(self._read()["batches"].values())
        rows.sort(key=lambda row: str(row.get("created_at") or ""), reverse=True)
        needle = str(query or "").strip().lower()
        filtered = [
            row for row in rows
            if (not status or str(row.get("status")) == status)
            and (not needle or needle in str(row.get("name") or "").lower())
        ]
        start = 0
        if cursor:
            ids = [str(row.get("batch_id")) for row in filtered]
            start = ids.index(cursor) + 1 if cursor in ids else 0
        page = filtered[start:start + max(1, min(int(limit or 20), 100))]
        next_cursor = ""
        if start + len(page) < len(filtered) and page:
            next_cursor = str(page[-1].get("batch_id"))
        return {"items": [dict(row) for row in page], "next_cursor": next_cursor,
                "total": len(filtered)}

    def reserve_batch(self, *, batch_id: str, request_digest: str,
                      idempotency_key: str,
                      record: Mapping[str, Any]) -> tuple[dict[str, Any], bool]:
        """Atomically decide replay vs. a new creation reservation.

        The idempotency check, the request-digest comparison and the write of the
        creation intent all happen inside one file-lock critical section, so two
        concurrent identical requests cannot both reserve a set of run tasks.
        Returns ``(batch, created)``; a key reused for a different payload raises.
        """
        key = str(idempotency_key or "").strip()
        with self._lock:
            data = self._read()
            batches = data.setdefault("batches", {})

            def keys_of(row: dict[str, Any]) -> list[str]:
                stored = row.get("idempotency_keys")
                values = [str(item) for item in stored] if isinstance(stored, list) else []
                single = str(row.get("idempotency_key") or "").strip()
                if single and single not in values:
                    values.append(single)
                return values

            if key:
                for existing in batches.values():
                    if not isinstance(existing, dict):
                        continue
                    if key not in keys_of(existing):
                        continue
                    if str(existing.get("request_digest") or "") != str(request_digest):
                        raise MotherModelEvaluationError(
                            "MOTHER_EVAL_IDEMPOTENCY_CONFLICT",
                            "同一幂等键已经对应另一份评测请求", 409)
                    return dict(existing), False
            existing = batches.get(str(batch_id))
            if isinstance(existing, dict):
                if str(existing.get("request_digest") or "") != str(request_digest):
                    raise MotherModelEvaluationError(
                        "MOTHER_EVAL_IDEMPOTENCY_CONFLICT",
                        "同一评测批次编号已经对应另一份评测请求", 409)
                if key and key not in keys_of(existing):
                    # The same normalized request reached the same batch through a
                    # new operation key: record the association so that key can
                    # never be reused for a different payload later.
                    updated = dict(existing)
                    applied = keys_of(updated)
                    applied.append(key)
                    updated["idempotency_keys"] = applied
                    updated["idempotency_key"] = str(updated.get("idempotency_key") or key)
                    updated["updated_at"] = self._clock()
                    batches[str(batch_id)] = updated
                    self._write(data)
                    return dict(updated), False
                return dict(existing), False
            batch = dict(record)
            batch["batch_id"] = str(batch_id)
            # The reservation is the authority for these identities.
            batch["request_digest"] = str(request_digest)
            batch["idempotency_key"] = key
            batch["idempotency_keys"] = [key] if key else []
            batch["created_at"] = str(record.get("created_at") or self._clock())
            batch["revision"] = int(data.get("revision") or 0) + 1
            batch["status"] = batch_status(batch.get("runs") or ())
            batches[str(batch_id)] = batch
            self._write(data)
            return dict(batch), True

    def find_by_idempotency_key(self, key: str) -> dict[str, Any] | None:
        """The batch created under one explicit idempotency key, if any."""
        needle = str(key or "").strip()
        if not needle:
            return None
        with self._lock:
            for row in self._read()["batches"].values():
                if not isinstance(row, dict):
                    continue
                stored = row.get("idempotency_keys")
                values = [str(item) for item in stored] if isinstance(stored, list) else []
                if needle in values or str(row.get("idempotency_key") or "") == needle:
                    return dict(row)
        return None

    def update_batch(self, batch_id: str, mutate) -> dict[str, Any]:
        with self._lock:
            data = self._read()
            batch = data["batches"].get(str(batch_id))
            if not isinstance(batch, dict):
                raise MotherModelEvaluationError(
                    "MOTHER_EVAL_BATCH_NOT_FOUND", "评测批次不存在", 404)
            updated = dict(batch)
            mutate(updated)
            updated["status"] = str(updated.get("status")
                                    or batch_status(updated.get("runs") or ()))
            updated["updated_at"] = self._clock()
            data["batches"][str(batch_id)] = updated
            self._write(data)
            return dict(updated)

    def update_run(self, batch_id: str, run_id: str, **changes) -> dict[str, Any]:
        holder: dict[str, Any] = {}

        def mutate(batch: dict[str, Any]) -> None:
            runs = list(batch.get("runs") or ())
            for index, row in enumerate(runs):
                if str(row.get("run_id")) != str(run_id):
                    continue
                updated = {**row, **changes}
                runs[index] = updated
                batch["runs"] = runs
                holder["run"] = dict(updated)
                return
            raise MotherModelEvaluationError(
                "MOTHER_EVAL_RUN_NOT_FOUND", "评测运行不存在", 404)

        batch = self.update_batch(batch_id, mutate)
        return {"batch": batch, "run": holder.get("run") or {}}

    # -- manual review ---------------------------------------------------
    def put_review(self, batch_id: str, *, run_id: str, sample_id: str,
                   state: str, note: str = "", box_keys=(), operator: str = "",
                   expected_revision: int | None = None) -> dict[str, Any]:
        if state not in REVIEW_STATES:
            raise MotherModelEvaluationError(
                "MOTHER_EVAL_REVIEW_STATE_INVALID", "人工复核结论无效")
        holder: dict[str, Any] = {}

        def mutate(batch: dict[str, Any]) -> None:
            if expected_revision is not None and int(batch.get("revision") or 0) != int(
                    expected_revision):
                raise MotherModelEvaluationError(
                    "MOTHER_EVAL_REVIEW_REVISION_CONFLICT",
                    "该评测记录已更新，请刷新后重新复核", 409)
            run = next((row for row in batch.get("runs") or ()
                        if str(row.get("run_id")) == str(run_id)), None)
            if run is None:
                raise MotherModelEvaluationError(
                    "MOTHER_EVAL_RUN_NOT_FOUND", "评测运行不存在", 404)
            reviews = dict(batch.get("reviews") or {})
            key = f"{run_id}:{sample_id}"
            previous = reviews.get(key) or {}
            record = {
                "run_id": str(run_id),
                "sample_id": str(sample_id),
                "state": state,
                "note": str(note or ""),
                "box_keys": [str(value) for value in box_keys or ()],
                "operator": str(operator or ""),
                "result_digest": str(run.get("result_digest") or ""),
                "revision": int(previous.get("revision") or 0) + 1,
                "updated_at": self._clock(),
            }
            reviews[key] = record
            batch["reviews"] = reviews
            batch["reviewed_sample_count"] = sum(
                1 for item in reviews.values()
                if str(item.get("state")) != "unreviewed")
            holder["review"] = record

        batch = self.update_batch(batch_id, mutate)
        return {"batch": batch, "review": holder.get("review") or {}}

    def reviews_for(self, batch_id: str, run_id: str = "") -> dict[str, dict[str, Any]]:
        batch = self.get_batch(batch_id) or {}
        reviews = dict(batch.get("reviews") or {})
        if not run_id:
            return reviews
        return {key: value for key, value in reviews.items()
                if str(value.get("run_id")) == str(run_id)}

    # -- isolated ground truth -------------------------------------------
    def put_ground_truth(self, batch_id: str, *, sample_id: str, state: str,
                         boxes=(), expected_revision: int | None = None,
                         operator: str = "") -> dict[str, Any]:
        """Save isolated GT for one sample of this batch; never from a prediction.

        Every business rule is enforced here, in the owner, not in the form: the
        sample must belong to the batch, the category must be one of the batch's
        evaluation categories, coordinates must be finite and inside the sample's
        real pixel bounds, and the state must agree with the box list.
        """
        if state not in GT_STATES:
            raise MotherModelEvaluationError(
                "MOTHER_EVAL_GT_STATE_INVALID", "评测 GT 状态无效")
        holder: dict[str, Any] = {}

        def validate(batch: Mapping[str, Any]) -> list[dict[str, Any]]:
            samples = {str(row.get("sample_id")): row
                       for row in batch.get("samples") or ()}
            sample = samples.get(str(sample_id))
            if sample is None:
                raise MotherModelEvaluationError(
                    "MOTHER_EVAL_GT_SAMPLE_NOT_IN_BATCH",
                    "该图片不属于当前评测批次，不能保存评测 GT", 409)
            allowed = {str(code) for code in batch.get("categories") or ()}
            width = float(sample.get("width") or 0)
            height = float(sample.get("height") or 0)
            clean: list[dict[str, Any]] = []
            for row in boxes or ():
                if not isinstance(row, Mapping):
                    raise MotherModelEvaluationError(
                        "MOTHER_EVAL_GT_INVALID", "评测 GT 框无效")
                category = str(row.get("category") or "").strip()
                if not category:
                    raise MotherModelEvaluationError(
                        "MOTHER_EVAL_GT_INVALID", "评测 GT 框缺少类别")
                if category not in allowed:
                    raise MotherModelEvaluationError(
                        "MOTHER_EVAL_GT_CATEGORY_INVALID",
                        f"类别 {category} 不在本次评测目标范围内", 422)
                try:
                    box = [float(value) for value in (row.get("xyxy") or ())]
                except (TypeError, ValueError) as error:
                    raise MotherModelEvaluationError(
                        "MOTHER_EVAL_GT_INVALID", "评测 GT 坐标必须是数值") from error
                if len(box) != 4 or not all(math.isfinite(value) for value in box):
                    raise MotherModelEvaluationError(
                        "MOTHER_EVAL_GT_COORDINATE_INVALID",
                        "评测 GT 坐标必须是有限数值（不接受 NaN/Inf）")
                x1, y1, x2, y2 = box
                if x1 < 0 or y1 < 0 or x2 > width or y2 > height:
                    raise MotherModelEvaluationError(
                        "MOTHER_EVAL_GT_OUT_OF_BOUNDS",
                        f"评测 GT 坐标超出原图范围 {int(width)}×{int(height)}")
                if x2 <= x1 or y2 <= y1:
                    raise MotherModelEvaluationError(
                        "MOTHER_EVAL_GT_INVALID", "评测 GT 框面积必须大于 0")
                clean.append({"category": category, "xyxy": box})
            if state == "annotated" and not clean:
                raise MotherModelEvaluationError(
                    "MOTHER_EVAL_GT_INVALID", "标注状态必须至少包含一个目标框")
            if state in {"confirmed_empty", "unannotated"} and clean:
                raise MotherModelEvaluationError(
                    "MOTHER_EVAL_GT_INVALID",
                    "确认无目标或未标注状态不能携带评测 GT 框")
            return clean

        def mutate(batch: dict[str, Any]) -> None:
            clean = validate(batch)
            if expected_revision is not None and int(batch.get("revision") or 0) != int(
                    expected_revision):
                raise MotherModelEvaluationError(
                    "MOTHER_EVAL_GT_REVISION_CONFLICT",
                    "GT 已被其他操作更新，请刷新后重试", 409)
            truth = dict(batch.get("ground_truth") or {})
            previous = truth.get(str(sample_id)) or {}
            record = {
                "sample_id": str(sample_id),
                "state": state,
                "boxes": clean,
                "operator": str(operator or ""),
                "revision": int(previous.get("revision") or 0) + 1,
                "updated_at": self._clock(),
            }
            truth[str(sample_id)] = record
            batch["ground_truth"] = truth
            batch["gt_annotated_count"] = sum(
                1 for item in truth.values() if str(item.get("state")) != "unannotated")
            holder["gt"] = record

        batch = self.update_batch(batch_id, mutate)
        return {"batch": batch, "ground_truth": holder.get("gt") or {}}

    def ground_truth_for(self, batch_id: str) -> dict[str, dict[str, Any]]:
        batch = self.get_batch(batch_id) or {}
        return dict(batch.get("ground_truth") or {})

    # -- samples ---------------------------------------------------------
    def register_sample(self, project_dir: str | Path, *, dataset_id: str,
                        filename: str, payload: bytes, content_type: str,
                        width: int, height: int) -> dict[str, Any]:
        """Persist one isolated sample under its managed project directory."""
        if not payload:
            raise MotherModelEvaluationError(
                "MOTHER_EVAL_SAMPLE_EMPTY", "上传的评测图片为空")
        suffix = Path(str(filename or "")).suffix.lower()
        if not _SAFE_SUFFIX.match(suffix):
            raise MotherModelEvaluationError(
                "MOTHER_EVAL_SAMPLE_TYPE_INVALID", "评测图片扩展名无效")
        digest = hashlib.sha256(payload).hexdigest()
        sample_id = new_identifier("mmes")
        root = dataset_root(project_dir, dataset_id)
        root.mkdir(parents=True, exist_ok=True)
        target = root / f"{sample_id}{suffix}"
        temporary = root / f".{sample_id}.tmp"
        temporary.write_bytes(payload)
        os.replace(temporary, target)
        return {
            "sample_id": sample_id,
            "dataset_id": str(dataset_id),
            "filename": str(filename or ""),
            "storage_ref": target.relative_to(Path(project_dir)).as_posix(),
            "sha256": digest,
            "size_bytes": len(payload),
            "width": int(width),
            "height": int(height),
            "content_type": str(content_type or ""),
            "created_at": self._clock(),
        }

    def resolve_sample(self, project_dir: str | Path, *, dataset_id: str,
                       sample_id: str) -> dict[str, Any]:
        """The authoritative identity of one isolated sample, from its real file.

        Client-supplied metadata is only a selection hint: the project, dataset and
        bytes are re-resolved here, so a forged or cross-project record cannot
        enter a frozen plan.
        """
        if not _SAFE_ID.match(str(sample_id or "")):
            raise MotherModelEvaluationError(
                "MOTHER_EVAL_SAMPLE_IDENTITY_INVALID", "评测素材编号无效")
        root = dataset_root(project_dir, dataset_id)
        candidates = [path for path in root.glob(f"{sample_id}.*")
                      if path.is_file() and not path.name.startswith(".")]
        if not candidates:
            raise MotherModelEvaluationError(
                "MOTHER_EVAL_SAMPLE_MISSING",
                "评测素材不在当前项目批次内，无法作为评测输入", 404)
        path = candidates[0]
        payload = path.read_bytes()
        try:
            from PIL import Image
            import io as _io

            with Image.open(_io.BytesIO(payload)) as image:
                width, height = image.size
                fmt = str(image.format or "").lower()
        except Exception as error:  # noqa: BLE001 - an undecodable file is invalid
            raise MotherModelEvaluationError(
                "MOTHER_EVAL_SAMPLE_IDENTITY_INVALID", "评测素材无法解码") from error
        return {
            "sample_id": str(sample_id),
            "dataset_id": str(dataset_id),
            "filename": str(path.name),
            "storage_ref": path.relative_to(Path(project_dir)).as_posix(),
            "sha256": hashlib.sha256(payload).hexdigest(),
            "size_bytes": len(payload),
            "width": int(width),
            "height": int(height),
            "content_type": f"image/{fmt}" if fmt else "",
        }

    def sample_file(self, project_dir: str | Path, sample: Mapping[str, Any]) -> Path:
        reference = str(sample.get("storage_ref") or "")
        root = Path(project_dir).resolve()
        path = (root / reference).resolve()
        if not reference or not path.is_relative_to(root) or not path.is_file():
            raise MotherModelEvaluationError(
                "MOTHER_EVAL_SAMPLE_MISSING", "评测素材文件不存在", 410)
        return path


__all__ = [
    "DATASET_DIR",
    "GT_STATES",
    "MotherModelEvaluationStore",
    "REVIEW_STATES",
    "STORE_NAME",
    "dataset_root",
    "new_identifier",
    "store_path",
    "utc_now",
]
