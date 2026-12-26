"""Durable, resumable download of the external weights of one project.

This handler owns the task-level contract only:

* it returns the documented ``(TaskStatus, result_ref)`` / ``(TaskStatus,
  result_ref, error)`` tuple instead of a bare dict, so the Scheduler publishes
  the real terminal state;
* a clean batch is SUCCEEDED, a batch that still has pending weights or failed
  items is PARTIAL_SUCCESS with an explicit reason, never a false success;
* ``recover`` proves the persisted evidence belongs to this very task and
  project before it trusts it, and it never repeats the committed write.

Every business decision (what is missing, why it is missing, whether an archive
already exists) belongs to ``ExternalAlgorithmPlatformService``; this module does
not keep a second copy of the weight state machine.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping

from .external_algorithm_platform import ExternalAlgorithmPlatformService
from .secrets import KeyringSecretStore
from .task_runtime import TaskKind, TaskStatus

PROGRESS_REF = "progress.json"
RESULT_REF = "result.json"
CHECKPOINT_STAGE_COMMITTED = "committed"


class ExternalWeightDownloadHandler:
    def __init__(self, data_dir: str | Path) -> None:
        self.data_dir = Path(data_dir).expanduser().resolve()

    def _service(self) -> ExternalAlgorithmPlatformService:
        return ExternalAlgorithmPlatformService(
            data_dir=self.data_dir,
            secret_store_factory=lambda: KeyringSecretStore(),
        )

    # -- Scheduler contract ---------------------------------------------------
    def run(self, context):
        return self._execute(context, recovered=False)

    def recover(self, context):
        return self._execute(context, recovered=True)

    def _execute(self, context, *, recovered: bool):
        request = context.artifacts.read_json(
            context.task.task_id, context.task.payload_ref, default=None,
        )
        if not isinstance(request, dict):
            raise ValueError("external weight download request is missing")
        project_id = str(request.get("project_id") or "").strip()
        if request.get('operation') == 'external_migration':
            return self._migration(context, request, recovered=recovered)
        if not project_id:
            raise ValueError("project_id is required")
        limit = max(1, min(int(request.get("limit") or 20), 100))
        request_identity = str(request.get("request_identity") or request.get("trigger") or "")
        request_digest = hashlib.sha256(
            json.dumps(dict(request), sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        try:
            demand_revision = int(request.get("demand_revision") or 0)
        except (TypeError, ValueError):
            demand_revision = 0

        if recovered:
            checkpoint = context.load_checkpoint()
            problem = self._recovery_identity_problem(
                checkpoint, task_id=context.task.task_id, project_id=project_id,
            )
            if problem:
                raise ValueError(problem)
            previous = context.artifacts.read_json(
                context.task.task_id, RESULT_REF, default=None,
            )
            if isinstance(previous, dict) and str(previous.get("stage") or "") == CHECKPOINT_STAGE_COMMITTED:
                # The committed write already happened; only the task receipt was
                # lost. A corrupted or foreign result must never default to success.
                problem = self._result_identity_problem(
                    previous, context=context, project_id=project_id,
                    request_identity=request_identity,
                    request_digest=request_digest,
                    demand_revision=demand_revision,
                )
                if problem:
                    raise ValueError(problem)
                recorded_digest = str((checkpoint or {}).get("result_sha256") or "")
                if recorded_digest and recorded_digest != str(previous.get("result_sha256") or ""):
                    raise ValueError("external weight checkpoint and result disagree on the result digest")
                return (
                    TaskStatus(str(previous["terminal_status"])),
                    RESULT_REF,
                    str(previous.get("error") or "") or None,
                )
        if context.cancel_requested():
            raise InterruptedError("external weight download cancelled")

        service = self._service()

        def progress(state: dict[str, Any]) -> None:
            payload = {"stage": "downloading", **state}
            context.artifacts.atomic_write_json(
                context.task.task_id, PROGRESS_REF, payload,
            )
            context.save_checkpoint(payload)
            context.repository.heartbeat(
                context.task.task_id,
                context.lease.lease_token,
                stage=str(payload["stage"]),
                current_item=str(state.get("current_item") or ""),
            )

        result = service.download_pending_weights(
            project_id=project_id, limit=limit,
            on_progress=progress, should_cancel=context.cancel_requested,
        )
        document = self._result_document(
            context=context,
            project_id=project_id,
            request_identity=request_identity,
            request_digest=request_digest,
            demand_revision=demand_revision,
            result=result,
        )
        context.artifacts.atomic_write_json(
            context.task.task_id, RESULT_REF, document,
        )
        context.save_checkpoint({
            "stage": CHECKPOINT_STAGE_COMMITTED,
            "result_ref": RESULT_REF,
            "result_sha256": document["result_sha256"],
            "task_id": context.task.task_id,
            "project_id": project_id,
        })
        context.repository.heartbeat(
            context.task.task_id,
            context.lease.lease_token,
            stage="completed",
            current_item=project_id,
        )
        try:
            service.record_weight_download_result(
                project_id, result,
                task_id=context.task.task_id, revision=demand_revision,
            )
        except Exception:
            # Continuation/backoff evidence is recovery metadata; a failure here
            # must not turn a completed batch into a failed task.
            pass
        return TaskStatus(document["terminal_status"]), RESULT_REF, document["error"] or None

    def _migration(self, context, request, *, recovered):
        project_id = request['project_id']
        if project_id != context.task.project_id or context.task.resource_key != 'external.algorithm.migration':
            raise ValueError('external migration task identity mismatch')
        identity = {'task_id': context.task.task_id, 'project_id': project_id,
                    'revision': request['revision'], 'product_ids': sorted(request['product_ids'])}
        if recovered and context.task.retry_of != context.task.task_id:
            checkpoint = context.load_checkpoint() or {}
            previous = context.artifacts.read_json(context.task.task_id, RESULT_REF, default={})
            encoded = json.dumps(previous, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()
            if (checkpoint.get('stage') == CHECKPOINT_STAGE_COMMITTED
                    and all(checkpoint.get(key) == value and previous.get(key) == value for key, value in identity.items())
                    and checkpoint.get('result_sha256') == hashlib.sha256(encoded).hexdigest()):
                return (TaskStatus.PARTIAL_SUCCESS if previous['partial'] else TaskStatus.SUCCEEDED), RESULT_REF

        def progress(status):
            context.assert_current_execution()
            if context.cancel_requested():
                raise InterruptedError('external migration cancelled')
            stage = str(status.get('stage') or 'downloading_weights')
            context.heartbeat(stage=stage, current_item=str(status.get('current_item') or ''))
            metrics = {key: status[key] for key in ('versions','remaining','done','downloaded','failed','storage_uploaded')
                       if type(status.get(key)) is int}
            checkpoint = {**identity, 'stage':stage, **metrics}
            context.artifacts.atomic_write_json(context.task.task_id, PROGRESS_REF, checkpoint)
            context.save_checkpoint(checkpoint)

        document = self._service().execute_migration(project_id, request['product_ids'], request['revision'],
                                                     on_progress=progress, should_cancel=context.cancel_requested)
        context.assert_current_execution()
        result = {**document, **identity}
        encoded = json.dumps(result, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()
        checkpoint = {**identity, 'stage': CHECKPOINT_STAGE_COMMITTED, 'result_sha256': hashlib.sha256(encoded).hexdigest()}
        context.artifacts.atomic_write_json(context.task.task_id, RESULT_REF, result)
        context.artifacts.atomic_write_json(context.task.task_id, PROGRESS_REF, checkpoint)
        context.save_checkpoint(checkpoint)
        return (TaskStatus.PARTIAL_SUCCESS if document['partial'] else TaskStatus.SUCCEEDED), RESULT_REF

    # -- evidence -------------------------------------------------------------
    @staticmethod
    def _recovery_identity_problem(
        checkpoint: Mapping[str, Any] | None, *, task_id: str, project_id: str,
    ) -> str:
        """A recovered attempt may only trust evidence bound to its own identity."""
        if checkpoint is None:
            return ""
        if not isinstance(checkpoint, Mapping):
            return "external weight recovery checkpoint is not an object"
        recorded_task = str(checkpoint.get("task_id") or "").strip()
        if recorded_task and recorded_task != str(task_id):
            return (
                "external weight recovery checkpoint belongs to another task: "
                f"{recorded_task} != {task_id}"
            )
        recorded_project = str(checkpoint.get("project_id") or "").strip()
        if recorded_project and recorded_project != str(project_id):
            return (
                "external weight recovery checkpoint belongs to another project: "
                f"{recorded_project} != {project_id}"
            )
        return ""

    @staticmethod
    @staticmethod
    def _result_identity_problem(
        result: Mapping[str, Any],
        *,
        context,
        project_id: str,
        request_identity: str,
        request_digest: str = "",
        demand_revision: int = 0,
    ) -> str:
        """A persisted result may only be trusted when it belongs to this exact task."""
        if str(result.get("task_id") or "") != str(context.task.task_id):
            return "external weight result belongs to another task"
        if str(result.get("project_id") or "") != str(project_id):
            return "external weight result belongs to another project"
        recorded_request = str(result.get("request_identity") or "")
        if request_identity and recorded_request and recorded_request != request_identity:
            return "external weight result belongs to another request"
        if str(result.get("request_ref") or "") != str(context.task.payload_ref):
            return "external weight result was produced from another request document"
        terminal = str(result.get("terminal_status") or "")
        if terminal not in {TaskStatus.SUCCEEDED.value, TaskStatus.PARTIAL_SUCCESS.value}:
            return f"external weight result has an invalid terminal status: {terminal or '<empty>'}"
        counts = result.get("counts")
        if not isinstance(counts, Mapping):
            return "external weight result has no counters"
        try:
            canonical = json.dumps(dict(counts), sort_keys=True, separators=(",", ":"))
        except (TypeError, ValueError):
            return "external weight result counters are not serialisable"
        recorded = str(result.get("result_sha256") or "")
        if not recorded or hashlib.sha256(canonical.encode("utf-8")).hexdigest() != recorded:
            return "external weight result digest does not match its counters"
        # The terminal state must agree with the counters it was derived from.
        numeric = {key: int(counts.get(key) or 0) for key in (
            "remaining", "failed", "storage_failed", "storage_unconfigured", "unclassified",
        )}
        if terminal == TaskStatus.SUCCEEDED.value and any(numeric.values()):
            return "external weight result claims success while counters report unfinished work"
        if terminal == TaskStatus.PARTIAL_SUCCESS.value and not str(result.get("error") or "").strip():
            return "external weight partial result has no reason"
        if terminal == TaskStatus.PARTIAL_SUCCESS.value and not any(numeric.values()):
            return "external weight result claims partial success without a reported gap"
        # Legacy evidence (neither field written) keeps its documented compatibility
        # window; anything written in the new format must bind exactly.
        new_format = "request_sha256" in result or "demand_revision" in result
        if new_format:
            recorded_digest = str(result.get("request_sha256") or "")
            if not recorded_digest:
                return "external weight result has no request document digest"
            if not request_digest:
                return "external weight recovery cannot recompute the request digest"
            if recorded_digest != request_digest:
                return "external weight result was produced from a different request document"
            if "demand_revision" not in result:
                return "external weight result has no demand revision"
            try:
                recorded_revision = int(result.get("demand_revision"))
            except (TypeError, ValueError):
                return "external weight result has an invalid demand revision"
            if recorded_revision != int(demand_revision):
                return "external weight result belongs to another demand revision"
        return ""

    @staticmethod
    def _terminal_decision(result: Mapping[str, Any]) -> tuple[TaskStatus, str]:
        remaining = int(result.get("remaining") or 0)
        failed = int(result.get("failed") or 0)
        storage_failed = int(result.get("storage_failed") or 0)
        storage_unconfigured = int(result.get("storage_unconfigured") or 0)
        unclassified = int(result.get("unclassified") or 0)
        reasons: list[str] = []
        if failed:
            reasons.append(f"{failed} 个权重下载失败")
        if storage_failed:
            reasons.append(f"{storage_failed} 个权重 OSS 归档失败")
        if remaining:
            reasons.append(f"仍有 {remaining} 个权重待处理")
        if storage_unconfigured:
            reasons.append(
                f"{storage_unconfigured} 个权重已完成本地下载与校验，但尚未配置 OSS，"
                "资产交付未完成"
            )
        if unclassified:
            reasons.append(
                f"{unclassified} 个权重文件角色或芯片映射未确认，仅保留元数据，未登记资产"
            )
        if remaining or failed or storage_failed or storage_unconfigured:
            return TaskStatus.PARTIAL_SUCCESS, "；".join(reasons)
        if unclassified:
            return TaskStatus.PARTIAL_SUCCESS, "；".join(reasons)
        return TaskStatus.SUCCEEDED, ""

    def _result_document(
        self,
        *,
        context,
        project_id: str,
        request_identity: str,
        request_digest: str = "",
        demand_revision: int = 0,
        result: Mapping[str, Any],
    ) -> dict[str, Any]:
        terminal, error = self._terminal_decision(result)
        counts = {
            key: result.get(key)
            for key in (
                "attempted", "downloaded", "failed", "skipped", "remaining",
                "storage_retried", "storage_uploaded", "storage_failed",
                "storage_unconfigured", "unclassified", "done", "local_missing",
            )
        }
        canonical = json.dumps(counts, sort_keys=True, separators=(",", ":"))
        document = {
            "schema_version": 2,
            "stage": CHECKPOINT_STAGE_COMMITTED,
            "task_id": context.task.task_id,
            "project_id": project_id,
            "request_identity": request_identity,
            "request_ref": context.task.payload_ref,
            "request_sha256": request_digest,
            "demand_revision": int(demand_revision or 0),
            "cache_scope": str(result.get("cache_scope") or ""),
            "storage_configured": bool(result.get("storage_configured")),
            "counts": counts,
            "checkpoint_ref": str(result.get("checkpoint") or ""),
            "checkpoint_sha256": str(result.get("checkpoint_sha256") or ""),
            "result_sha256": hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
            "terminal_status": terminal.value,
            "error": error,
            "finished_at": _utc_now(),
        }
        return document


def _utc_now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


def worker_registration(data_dir: Path):
    return {
        "handlers": {TaskKind.EXTERNAL_WEIGHT_DOWNLOAD: ExternalWeightDownloadHandler(data_dir)},
        "capabilities": {"external.weight.download"},
    }


__all__ = [
    "ExternalWeightDownloadHandler",
    "PROGRESS_REF",
    "RESULT_REF",
    "worker_registration",
]
