"""Evidence-checked terminal synchronization for v19 ZIP finalize tasks.

The v19 browser ZIP upload owns a durable ``MATERIAL_IMPORT`` task whose
Worker execution only merges/verifies/scans and stops at
``AWAITING_CONFIRMATION``.  The confirmed formal import (and cancellation or
failure after confirmation) is executed by the existing v19 job owner, not by
a second Worker claim.  This module verifies the immutable task/job evidence
and asks :class:`TaskRepository` for the one narrow guarded transition to the
correct terminal state.  It never creates a lease, claim, queue or second
task state machine.
"""
from __future__ import annotations

import logging
import re
from typing import Any

from platform_core import v19_import_runtime as runtime
from platform_core.task_runtime.models import TaskKind, TaskRecord, TaskStatus
from platform_core.task_runtime.repository import TERMINAL_STATUSES

logger = logging.getLogger(__name__)

_PROJECT_ID = re.compile(r"[A-Za-z0-9_-]{1,96}")
_UPLOAD_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
_TASK_PREFIX = "v19-finalize-"
_STORAGE_SCOPE = "default_local_project_multipart"
_ALLOWED_CAPABILITIES = ("storage.import",)
_SYNC_OUTCOMES = {
    TaskStatus.SUCCEEDED,
    TaskStatus.PARTIAL_SUCCESS,
    TaskStatus.FAILED,
    TaskStatus.CANCELLED,
}


def _error_message(project_id: str, upload_id: str, reason: str, detail: str = "") -> dict[str, Any]:
    return {
        "action": "conflict",
        "reason": reason,
        "detail": str(detail or "")[:800],
        "project_id": str(project_id or ""),
        "upload_id": str(upload_id or ""),
        "task_id": runtime.multipart_finalize_task_id(project_id, upload_id)
        if _PROJECT_ID.fullmatch(str(project_id or ""))
        and _UPLOAD_ID.fullmatch(str(upload_id or "")) else "",
    }


def _project_root(projects_root, project_id: str):
    if not _PROJECT_ID.fullmatch(str(project_id or "")):
        return None, "project_identity_invalid"
    root = (projects_root / str(project_id)).resolve()
    projects_root_resolved = projects_root.resolve()
    if root.parent != projects_root_resolved:
        return None, "project_root_invalid"
    return root, ""


def _read_task_payload(task: TaskRecord, artifacts):
    if artifacts is None:
        return None, "payload_evidence_missing"
    try:
        payload = artifacts.read_json(task.task_id, task.payload_ref, default=None)
    except Exception as error:  # noqa: BLE001 - fail closed on unreadable evidence
        return None, f"payload_evidence_unreadable: {error}"
    if not isinstance(payload, dict) or not payload:
        return None, "payload_evidence_missing"
    return payload, ""


def _validate_task_and_payload(task: TaskRecord, artifacts):
    project_id = str(task.project_id or "")
    if not _PROJECT_ID.fullmatch(project_id):
        return None, "project_identity_invalid"
    if task.kind is not TaskKind.MATERIAL_IMPORT:
        return None, "task_kind_mismatch"
    if not str(task.task_id or "").startswith(_TASK_PREFIX):
        return None, "task_identity_prefix_mismatch"
    if str(task.resource_key or "") != f"v19-finalize:{project_id}":
        return None, "task_resource_identity_mismatch"
    if tuple(task.required_capabilities or ()) != _ALLOWED_CAPABILITIES:
        return None, "task_capabilities_mismatch"
    payload, reason = _read_task_payload(task, artifacts)
    if payload is None:
        return None, reason
    upload_id = str(payload.get("upload_id") or "")
    if (
        str(payload.get("mode") or "") != "v19_multipart_finalize"
        or str(payload.get("project_id") or "") != project_id
        or str(payload.get("task_identity") or "") != str(task.task_id)
        or str(payload.get("storage_scope") or "") != _STORAGE_SCOPE
        or not _UPLOAD_ID.fullmatch(upload_id)
    ):
        return None, "payload_identity_mismatch"
    if str(task.task_id) != runtime.multipart_finalize_task_id(project_id, upload_id):
        return None, "task_identity_digest_mismatch"
    # The Worker result artifact is not required for historical rows (task
    # artifacts are outside the upgrade backup scope), but if present it must
    # agree with this exact task identity and execution generation.
    if str(task.result_ref or "") == "finalize/result.json" and artifacts is not None:
        try:
            result = artifacts.read_json(task.task_id, "finalize/result.json", default=None)
        except Exception as error:  # noqa: BLE001
            return None, f"result_evidence_unreadable: {error}"
        if isinstance(result, dict):
            if (
                str(result.get("mode") or "") != "v19_multipart_finalize"
                or str(result.get("project_id") or "") != project_id
                or str(result.get("upload_id") or "") != upload_id
                or str(result.get("finalize_task_id") or "") != str(task.task_id)
                or str(result.get("execution_owner") or "") != "worker"
                or (
                    result.get("attempt") is not None
                    and int(result.get("attempt")) != int(task.attempt)
                )
            ):
                return None, "result_identity_mismatch"
        elif result is not None:
            return None, "result_evidence_invalid"
    return upload_id, ""


def _validate_job_identity(project_id: str, upload_id: str, task_id: str, job: Any):
    if not isinstance(job, dict):
        return "job_evidence_invalid"
    if str(job.get("id") or "") != upload_id:
        return "job_upload_identity_mismatch"
    if str(job.get("project_id") or "") != project_id:
        return "job_project_identity_mismatch"
    if str(job.get("batch_id") or "") != upload_id:
        return "job_batch_identity_mismatch"
    if job.get("upload_session_id") is not None and str(job.get("upload_session_id")) != upload_id:
        return "job_session_identity_mismatch"
    if str(job.get("finalize_execution_owner") or "") != "worker":
        return "job_worker_ownership_missing"
    if str(job.get("finalize_task_id") or "") != task_id:
        return "job_finalize_task_identity_mismatch"
    return ""


def _phase_conflict(job, allowed: set[str]) -> bool:
    phase = str(job.get("phase") or "").strip().upper()
    return bool(phase) and phase not in allowed


def _partial_error(report: dict[str, Any]) -> str:
    reasons: list[str] = []
    skipped = report.get("skipped_images")
    if isinstance(skipped, bool):
        skipped = None
    try:
        skipped_count = int(skipped or 0)
    except (TypeError, ValueError):
        skipped_count = -1
    if skipped_count > 0:
        reasons.append(f"skipped_images={skipped_count}")
    elif skipped_count < 0:
        raise ValueError("report skipped_images invalid")
    if str(report.get("upload_classification_status") or "") == "pending":
        reasons.append("upload_classification_pending")
    folder = report.get("folder_classification")
    if isinstance(folder, dict) and str(folder.get("status") or "") == "pending":
        reasons.append("folder_classification_pending")
    return "PARTIAL_IMPORT: " + ", ".join(reasons) if reasons else ""


def _terminal_outcome_from_job(project_id: str, upload_id: str, job: dict[str, Any]):
    status = str(job.get("status") or "").strip().lower()
    phase = str(job.get("phase") or "").strip().upper()
    finished_at = str(job.get("finished_at") or "").strip()
    if status not in {"done", "failed", "cancelled", "canceled"}:
        if status == "failed" and str(job.get("cleanup_status") or "") == "failed":
            return None, "cleanup_retry_pending"
        return None, "job_not_terminal"
    if status == "failed" and str(job.get("cleanup_status") or "") == "failed":
        # Cancellation cleanup failure is intentionally retryable through the
        # same cancel endpoint. It is not a terminal business outcome yet.
        return None, "cleanup_retry_pending"
    if not finished_at:
        return None, "job_terminal_timestamp_missing"

    if status == "done":
        if _phase_conflict(job, {"DONE"}):
            return None, "job_done_phase_conflict"
        if str(job.get("error") or "").strip():
            return None, "job_done_error_conflict"
        if runtime._v19_unresolved_diagnostic(project_id, upload_id):
            return None, "job_diagnostic_unresolved"
        report = runtime._v19_read_import_report_locked(project_id, upload_id, job)
        if not isinstance(report, dict) or not report:
            return None, "report_evidence_missing"
        if report.get("ok") is False:
            return None, "report_evidence_failed"
        if str(report.get("batch_id") or "") not in {"", upload_id}:
            return None, "report_batch_identity_mismatch"
        imported = report.get("imported_images")
        if isinstance(imported, bool) or not isinstance(imported, int) or imported < 0:
            return None, "report_imported_images_invalid"
        try:
            partial_error = _partial_error(report)
        except ValueError as error:
            return None, str(error)
        if partial_error:
            return {
                "outcome": "PARTIAL_SUCCESS",
                "error": partial_error,
            }, ""
        return {"outcome": "SUCCEEDED", "error": None}, ""

    if status in {"cancelled", "canceled"}:
        if _phase_conflict(job, {"CANCELLED"}):
            return None, "job_cancel_phase_conflict"
        if str(job.get("cleanup_status") or "") != "complete":
            return None, "job_cancel_cleanup_incomplete"
        if job.get("formal_commit_completed") is True:
            return None, "job_cancel_after_formal_commit_conflict"
        if str(job.get("error") or "").strip():
            return None, "job_cancel_error_conflict"
        if runtime._v19_unresolved_diagnostic(project_id, upload_id):
            return None, "job_diagnostic_unresolved"
        return {"outcome": "CANCELLED", "error": None}, ""

    # failure (excluding retryable cancellation cleanup failure above)
    if _phase_conflict(job, {"FAILED"}):
        return None, "job_failed_phase_conflict"
    detail = str(job.get("error") or job.get("message") or "").strip()
    if not detail:
        return None, "job_failed_error_missing"
    return {"outcome": "FAILED", "error": detail}, ""


def _inspect_scoped(
    task: TaskRecord,
    *,
    artifacts,
    projects_root,
    active_lease: bool = False,
) -> dict[str, Any]:
    project_id = str(task.project_id or "")
    upload_id, reason = _validate_task_and_payload(task, artifacts)
    if upload_id is None:
        return {
            "action": "conflict",
            "reason": reason,
            "project_id": project_id,
            "task_id": str(task.task_id or ""),
            "upload_id": "",
            "current_status": task.status.value,
            "current_stage": task.stage,
        }
    base = {
        "project_id": project_id,
        "upload_id": upload_id,
        "task_id": str(task.task_id),
        "current_status": task.status.value,
        "current_stage": task.stage,
    }
    if (
        active_lease
        or task.worker_id is not None
        or task.lease_expires_at is not None
    ):
        return {**base, "action": "active_lease", "reason": "worker_or_lease_active"}
    if task.status is TaskStatus.AWAITING_CONFIRMATION and task.finished_at is not None:
        return {**base, "action": "conflict", "reason": "awaiting_task_has_finished_at"}
    if task.status not in {TaskStatus.AWAITING_CONFIRMATION, *TERMINAL_STATUSES}:
        return {**base, "action": "conflict", "reason": "task_not_confirmable_state"}

    root, reason = _project_root(projects_root, project_id)
    if root is None:
        return {**base, "action": "conflict", "reason": reason}
    if not (root / "meta.json").is_file():
        return {**base, "action": "conflict", "reason": "project_evidence_missing"}
    try:
        job = runtime.v19_read_job(project_id, upload_id)
    except Exception as error:  # noqa: BLE001 - unreadable/missing job is not evidence
        return {
            **base, "action": "conflict", "reason": "job_evidence_unavailable",
            "detail": str(getattr(error, "detail", error))[:800],
        }
    identity_reason = _validate_job_identity(project_id, upload_id, str(task.task_id), job)
    if identity_reason:
        return {**base, "action": "conflict", "reason": identity_reason}
    outcome, reason = _terminal_outcome_from_job(project_id, upload_id, job)
    if outcome is None:
        action = "waiting" if reason in {
            "job_not_terminal", "cleanup_retry_pending",
        } else "conflict"
        return {
            **base, "action": action, "reason": reason,
            "job_status": str(job.get("status") or "").strip().lower(),
            "job_phase": str(job.get("phase") or "").strip().upper(),
            "job_finished_at": job.get("finished_at"),
        }
    desired = TaskStatus(outcome["outcome"])
    info = {
        **base,
        "outcome": desired.value,
        "error": outcome.get("error"),
        "job_status": str(job.get("status") or "").strip().lower(),
        "job_phase": str(job.get("phase") or "").strip().upper(),
        "job_finished_at": job.get("finished_at"),
    }
    if task.status in TERMINAL_STATUSES:
        if task.status is desired:
            return {**info, "action": "already_terminal", "reason": "same_terminal_outcome"}
        return {**info, "action": "conflict", "reason": "conflicting_terminal_outcome"}
    return {**info, "action": "sync", "reason": "evidence_verified"}


def inspect_v19_finalize_task(
    task: TaskRecord,
    *,
    artifacts,
    projects_root,
    active_lease: bool = False,
) -> dict[str, Any]:
    """Read-only evidence check for one task; never mutates task or job files."""
    project_id = str(task.project_id or "")
    reason = ""
    upload_id = ""
    if _PROJECT_ID.fullmatch(project_id):
        root, reason = _project_root(projects_root, project_id)
    else:
        root, reason = None, "project_identity_invalid"
    if root is not None:
        with runtime.project_scope(root):
            return _inspect_scoped(
                task, artifacts=artifacts, projects_root=projects_root,
                active_lease=active_lease,
            )
    payload, _ = _read_task_payload(task, artifacts)
    upload_id = str(payload.get("upload_id") or "") if isinstance(payload, dict) else ""
    return {
        "action": "conflict",
        "reason": reason or "project_scope_invalid",
        "project_id": project_id,
        "upload_id": upload_id,
        "task_id": str(task.task_id or ""),
        "current_status": task.status.value,
        "current_stage": task.stage,
    }


def sync_v19_finalize_task_outcome(
    project_id: str,
    upload_id: str,
    *,
    repository,
    artifacts,
    projects_root,
) -> dict[str, Any]:
    """Inspect + apply one terminal sync under the existing job stop fence.

    The job fence is taken before the task DB write and held across the final
    evidence read, serializing against confirmation start/retry and all job
    terminal writers. A missing/invalid/conflicting evidence read leaves the
    task untouched so the periodic bounded maintenance or pre-deploy tool can
    re-check later.
    """
    task_id = runtime.multipart_finalize_task_id(project_id, upload_id)
    root, reason = _project_root(projects_root, project_id)
    if root is None or not _UPLOAD_ID.fullmatch(str(upload_id or "")):
        return {
            "action": "conflict",
            "reason": reason or "upload_identity_invalid",
            "project_id": project_id,
            "upload_id": upload_id,
            "task_id": task_id,
        }
    initial_task = repository.get(task_id)
    if initial_task is None:
        return {
            "action": "no_task",
            "reason": "no_durable_finalize_task",
            "project_id": project_id,
            "upload_id": upload_id,
            "task_id": task_id,
        }
    if not (root / "meta.json").is_file():
        return {
            "action": "conflict",
            "reason": "project_evidence_missing",
            "project_id": project_id,
            "upload_id": upload_id,
            "task_id": task_id,
        }
    active_job = root / "import_jobs" / str(upload_id) / "job.json"
    archived_job = root / "import_jobs" / ".history" / str(upload_id) / "job.json"
    if not active_job.is_file() and not archived_job.is_file():
        return {
            "action": "conflict",
            "reason": "job_evidence_unavailable",
            "detail": "job.json is absent from active and archived locations",
            "project_id": project_id,
            "upload_id": upload_id,
            "task_id": task_id,
        }
    with runtime.project_scope(root):
        with runtime._v19_stop_fence(project_id, upload_id):
            task = repository.get(task_id)
            if task is None:
                return {
                    "action": "no_task",
                    "reason": "no_durable_finalize_task",
                    "project_id": project_id,
                    "upload_id": upload_id,
                    "task_id": task_id,
                }
            if str(task.project_id or "") != str(project_id):
                return {
                    "action": "conflict",
                    "reason": "task_project_identity_mismatch",
                    "project_id": project_id,
                    "upload_id": upload_id,
                    "task_id": task_id,
                }
            plan = _inspect_scoped(
                task, artifacts=artifacts, projects_root=projects_root,
            )
            if plan.get("action") != "sync":
                return plan
            desired = TaskStatus(str(plan["outcome"]))
            try:
                record, changed = repository.sync_v19_material_import_outcome(
                    task_id,
                    project_id=project_id,
                    upload_id=upload_id,
                    status=desired,
                    error=plan.get("error"),
                )
            except KeyError:
                return {**plan, "action": "no_task", "reason": "task_disappeared"}
            except PermissionError as error:
                return {**plan, "action": "active_lease", "reason": str(error)}
            except ValueError as error:
                return {**plan, "action": "conflict", "reason": str(error)}
            if changed:
                logger.info(
                    "v19 finalize terminal sync task=%s project=%s upload=%s outcome=%s job_status=%s",
                    task_id, project_id, upload_id, desired.value,
                    plan.get("job_status"),
                )
            return {
                **plan,
                "action": "synced" if changed else "already_terminal",
                "reason": "terminal_synced" if changed else "same_terminal_outcome",
                "task_status": record.status.value,
                "task_progress": record.progress,
                "task_finished_at": record.finished_at,
            }


def sync_v19_finalize_task_record(
    task: TaskRecord,
    *,
    repository,
    artifacts,
    projects_root,
) -> dict[str, Any]:
    """Derive the exact upload identity from the frozen task payload and sync."""
    project_id = str(task.project_id or "")
    upload_id, reason = _validate_task_and_payload(task, artifacts)
    if upload_id is None:
        return {
            "action": "conflict",
            "reason": reason,
            "project_id": project_id,
            "task_id": str(task.task_id or ""),
            "upload_id": "",
        }
    return sync_v19_finalize_task_outcome(
        project_id,
        upload_id,
        repository=repository,
        artifacts=artifacts,
        projects_root=projects_root,
    )


def rearm_v19_finalize_task_for_retry(
    project_id: str,
    upload_id: str,
    *,
    repository,
    artifacts,
    projects_root,
) -> dict[str, Any]:
    """Re-arm a failed v19 task only when its job is explicitly retried.

    Called from the confirmation start path immediately before writing the new
    running job attempt. It never reopens SUCCEEDED/CANCELLED tasks and never
    allocates a Worker lease.
    """
    task_id = runtime.multipart_finalize_task_id(project_id, upload_id)
    root, reason = _project_root(projects_root, project_id)
    if root is None or not _UPLOAD_ID.fullmatch(str(upload_id or "")):
        return {
            "action": "conflict",
            "reason": reason or "upload_identity_invalid",
            "project_id": project_id,
            "upload_id": upload_id,
            "task_id": task_id,
        }
    initial_task = repository.get(task_id)
    if initial_task is None:
        return {
            "action": "no_task",
            "reason": "no_durable_finalize_task",
            "project_id": project_id,
            "upload_id": upload_id,
            "task_id": task_id,
        }
    if not (root / "meta.json").is_file():
        return {
            "action": "conflict",
            "reason": "project_evidence_missing",
            "project_id": project_id,
            "upload_id": upload_id,
            "task_id": task_id,
        }
    with runtime.project_scope(root):
        with runtime._v19_stop_fence(project_id, upload_id):
            task = repository.get(task_id)
            if task is None:
                return {
                    "action": "no_task",
                    "reason": "no_durable_finalize_task",
                    "project_id": project_id,
                    "upload_id": upload_id,
                    "task_id": task_id,
                }
            resolved_upload_id, reason = _validate_task_and_payload(task, artifacts)
            if resolved_upload_id != upload_id:
                return {
                    "action": "conflict",
                    "reason": reason or "task_upload_identity_mismatch",
                    "project_id": project_id,
                    "upload_id": upload_id,
                    "task_id": task_id,
                }
            try:
                job = runtime.v19_read_job(project_id, upload_id)
            except Exception as error:  # noqa: BLE001
                return {
                    "action": "conflict",
                    "reason": "job_evidence_unavailable",
                    "detail": str(getattr(error, "detail", error))[:800],
                    "project_id": project_id,
                    "upload_id": upload_id,
                    "task_id": task_id,
                }
            identity_reason = _validate_job_identity(
                project_id, upload_id, task_id, job,
            )
            if identity_reason:
                return {
                    "action": "conflict",
                    "reason": identity_reason,
                    "project_id": project_id,
                    "upload_id": upload_id,
                    "task_id": task_id,
                }
            if str(job.get("status") or "").strip().lower() not in {
                "failed", "selecting", "running",
            }:
                return {
                    "action": "no_action",
                    "reason": "job_not_retrying",
                    "project_id": project_id,
                    "upload_id": upload_id,
                    "task_id": task_id,
                }
            if task.worker_id is not None or task.lease_expires_at is not None:
                return {
                    "action": "active_lease",
                    "reason": "worker_or_lease_active",
                    "project_id": project_id,
                    "upload_id": upload_id,
                    "task_id": task_id,
                }
            try:
                record, changed = repository.rearm_v19_material_import_failed_task(
                    task_id, project_id=project_id, upload_id=upload_id,
                )
            except PermissionError as error:
                return {
                    "action": "active_lease", "reason": str(error),
                    "project_id": project_id, "upload_id": upload_id,
                    "task_id": task_id,
                }
            except (KeyError, ValueError) as error:
                return {
                    "action": "conflict", "reason": str(error),
                    "project_id": project_id, "upload_id": upload_id,
                    "task_id": task_id,
                }
            if changed:
                logger.info(
                    "v19 finalize failed task re-armed for retry task=%s project=%s upload=%s",
                    task_id, project_id, upload_id,
                )
            return {
                "action": "rearmed" if changed else "no_action",
                "reason": "failed_task_rearmed" if changed else "task_already_active",
                "project_id": project_id,
                "upload_id": upload_id,
                "task_id": task_id,
                "task_status": record.status.value,
            }


def reconcile_v19_finalize_tasks(
    *,
    repository,
    artifacts,
    projects_root,
    limit: int = 20,
    cursor: str | None = None,
    apply: bool = True,
) -> dict[str, Any]:
    """One bounded page of indexed historical reconciliation."""
    page = repository.list_v19_finalize_awaiting_tasks(
        limit=limit, cursor=cursor,
    )
    counts = {
        "inspected": len(page.items),
        "synced": 0,
        "already_terminal": 0,
        "waiting": 0,
        "active_lease": 0,
        "conflict": 0,
        "no_task": 0,
    }
    actions: list[dict[str, Any]] = []
    for task in page.items:
        if apply:
            result = sync_v19_finalize_task_record(
                task, repository=repository, artifacts=artifacts,
                projects_root=projects_root,
            )
        else:
            result = inspect_v19_finalize_task(
                task, artifacts=artifacts, projects_root=projects_root,
            )
        action = str(result.get("action") or "conflict")
        if action in counts:
            counts[action] += 1
        else:
            counts["conflict"] += 1
        actions.append({
            "task_id": result.get("task_id") or task.task_id,
            "project_id": result.get("project_id") or task.project_id,
            "upload_id": result.get("upload_id") or "",
            "action": action,
            "reason": result.get("reason") or "",
            "outcome": result.get("outcome"),
            "job_status": result.get("job_status"),
            "job_phase": result.get("job_phase"),
            "task_status": result.get("task_status"),
        })
    return {
        "applied": bool(apply),
        "counts": counts,
        "next_cursor": page.next_cursor,
        "items": actions,
    }
