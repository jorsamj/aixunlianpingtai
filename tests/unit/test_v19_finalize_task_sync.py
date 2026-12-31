from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from platform_core import v19_import_runtime as runtime
from platform_core.storage.import_tasks import StorageImportHandler
from platform_core.task_runtime import ArtifactStore, TaskKind, TaskRecord, TaskRepository, TaskStatus
from platform_core.task_runtime.repository import v19_finalize_task_identity
from platform_core.v19_finalize_task_sync import (
    inspect_v19_finalize_task,
    reconcile_v19_finalize_tasks,
    rearm_v19_finalize_task_for_retry,
    sync_v19_finalize_task_outcome,
)
from tools.production_upgrade import UpgradeRefused, require_idle_tasks
from tools.reconcile_v19_finalize_tasks import (
    ReconcileRefused,
    apply_reconciliation,
    preview_reconciliation,
)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    digest.update(path.read_bytes())
    return digest.hexdigest()


def _write_job(project_root: Path, upload_id: str, job: dict, *, archived: bool = False):
    if archived:
        target = project_root / "import_jobs" / ".history" / upload_id / "job.json"
    else:
        target = project_root / "import_jobs" / upload_id / "job.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(job, ensure_ascii=False, indent=2), encoding="utf-8")
    return target


def _job(
    project_id: str, upload_id: str, task_id: str, *,
    status: str = "selecting", **overrides
) -> dict:
    job = {
        "id": upload_id,
        "project_id": project_id,
        "dataset_id": "default",
        "batch_id": upload_id,
        "upload_session_id": upload_id,
        "file_name": "dataset.zip",
        "status": status,
        "phase": "WAITING_CONFIRMATION",
        "finalize_execution_owner": "worker",
        "finalize_task_id": task_id,
    }
    if status == "done":
        job.update(
            status="done", phase="DONE", progress=100,
            finished_at="2026-12-29 10:00:00", error="",
            report={
                "ok": True, "batch_id": upload_id,
                "imported_images": 2, "annotated_images": 0,
                "boxes": 0, "skipped_images": 0,
            },
        )
    elif status in {"cancelled", "canceled"}:
        job.update(
            status="cancelled", phase="CANCELLED", progress=0,
            cancel_requested=True, cleanup_status="complete",
            cleanup_error="", error="",
            finished_at="2026-12-29 10:00:00",
        )
    elif status == "failed":
        job.update(
            status="failed", phase="FAILED", progress=48,
            error="formal import failed", finished_at="2026-12-29 10:00:00",
        )
    job.update(overrides)
    return job


def _env(
    tmp_path: Path,
    *,
    project_id: str = "p1",
    upload_id: str = "up1",
    job_status: str = "selecting",
    job_overrides: dict | None = None,
    task_db: Path | None = None,
    projects_root: Path | None = None,
    artifacts_root: Path | None = None,
    write_result: bool = True,
    finish_awaiting: bool = True,
):
    projects_root = projects_root or tmp_path / "projects"
    artifacts_root = artifacts_root or tmp_path / "artifacts"
    task_db = task_db or tmp_path / "tasks.sqlite3"
    project_root = projects_root / project_id
    project_root.mkdir(parents=True, exist_ok=True)
    (project_root / "meta.json").write_text(json.dumps({"id": project_id}), encoding="utf-8")
    artifacts = ArtifactStore(artifacts_root)
    repository = TaskRepository(task_db)
    task_id = v19_finalize_task_identity(project_id, upload_id)
    payload = {
        "mode": "v19_multipart_finalize",
        "project_id": project_id,
        "upload_id": upload_id,
        "task_identity": task_id,
        "storage_scope": "default_local_project_multipart",
    }
    artifacts.atomic_write_json(task_id, "request.json", payload)
    record = TaskRecord.new(
        task_id, project_id, TaskKind.MATERIAL_IMPORT, "request.json",
        f"v19-finalize:{project_id}", required_capabilities=("storage.import",),
    )
    repository.create(record, artifacts=artifacts)
    lease = repository.claim_next(
        "v19-worker", [TaskKind.MATERIAL_IMPORT], {"storage.import"},
    )
    assert lease is not None
    result_ref = "finalize/result.json" if finish_awaiting else None
    if finish_awaiting:
        repository.finish(
            task_id, lease.lease_token, TaskStatus.AWAITING_CONFIRMATION,
            result_ref=result_ref,
        )
        if write_result:
            artifacts.atomic_write_json(task_id, result_ref, {
                "mode": "v19_multipart_finalize",
                "project_id": project_id,
                "upload_id": upload_id,
                "finalize_task_id": task_id,
                "execution_owner": "worker",
                "attempt": 1,
                "worker_id": "v19-worker",
                "worker_pid": 123,
                "job_status": job_status if job_status in {"selecting", "running"} else "selecting",
                "scan_ready": job_status == "selecting",
            })
    job = _job(
        project_id, upload_id, task_id, status=job_status,
        **(job_overrides or {}),
    )
    _write_job(project_root, upload_id, job)
    return SimpleNamespace(
        project_id=project_id,
        upload_id=upload_id,
        task_id=task_id,
        project_root=project_root,
        projects_root=projects_root,
        artifacts_root=artifacts_root,
        artifacts=artifacts,
        repository=repository,
        job=job,
        lease=lease,
    )


def _set_updated_at(repository: TaskRepository, task_id: str, value: str) -> None:
    with sqlite3.connect(repository.path) as database:
        database.execute(
            "UPDATE tasks SET updated_at=? WHERE task_id=?", (value, task_id)
        )


def test_sync_transition_is_identity_guarded_idempotent_and_terminal_rollback_protected(tmp_path):
    env = _env(tmp_path, job_status="done")
    with pytest.raises(ValueError, match="identity"):
        env.repository.sync_v19_material_import_outcome(
            env.task_id, project_id="other", upload_id=env.upload_id,
            status=TaskStatus.SUCCEEDED,
        )
    with pytest.raises(ValueError, match="identity"):
        env.repository.sync_v19_material_import_outcome(
            "v19-finalize-other", project_id=env.project_id,
            upload_id=env.upload_id, status=TaskStatus.SUCCEEDED,
        )

    result = sync_v19_finalize_task_outcome(
        env.project_id, env.upload_id,
        repository=env.repository, artifacts=env.artifacts,
        projects_root=env.projects_root,
    )
    assert result["action"] == "synced" and result["outcome"] == "SUCCEEDED"
    task = env.repository.get(env.task_id)
    assert task.status is TaskStatus.SUCCEEDED
    assert task.progress == 100.0
    assert task.accepted is True
    assert task.finished_at is not None
    assert task.result_ref == "finalize/result.json"
    assert task.worker_id is None and task.lease_expires_at is None

    same, changed = env.repository.sync_v19_material_import_outcome(
        env.task_id, project_id=env.project_id, upload_id=env.upload_id,
        status=TaskStatus.SUCCEEDED,
    )
    assert changed is False and same.status is TaskStatus.SUCCEEDED
    with pytest.raises(ValueError, match="conflicting terminal"):
        env.repository.sync_v19_material_import_outcome(
            env.task_id, project_id=env.project_id, upload_id=env.upload_id,
            status=TaskStatus.CANCELLED,
        )
    assert env.repository.get(env.task_id).status is TaskStatus.SUCCEEDED

    # A late failure/cancel job write must not roll a terminal task backwards.
    _write_job(env.project_root, env.upload_id, _job(
        env.project_id, env.upload_id, env.task_id, status="cancelled",
    ))
    conflict = sync_v19_finalize_task_outcome(
        env.project_id, env.upload_id,
        repository=env.repository, artifacts=env.artifacts,
        projects_root=env.projects_root,
    )
    assert conflict["action"] == "conflict"
    assert "conflicting_terminal_outcome" in conflict["reason"]
    assert env.repository.get(env.task_id).status is TaskStatus.SUCCEEDED


def test_sync_maps_success_partial_cancel_failure_and_cleanup_retry(tmp_path):
    partial = _env(
        tmp_path / "partial", job_status="done",
        job_overrides={"report": {
            "ok": True, "batch_id": "up1", "imported_images": 2,
            "skipped_images": 1,
        }},
    )
    plan = inspect_v19_finalize_task(
        partial.repository.get(partial.task_id),
        artifacts=partial.artifacts, projects_root=partial.projects_root,
    )
    assert plan["action"] == "sync" and plan["outcome"] == "PARTIAL_SUCCESS"
    assert "skipped_images=1" in plan["error"]
    synced = sync_v19_finalize_task_outcome(
        partial.project_id, partial.upload_id,
        repository=partial.repository, artifacts=partial.artifacts,
        projects_root=partial.projects_root,
    )
    assert synced["action"] == "synced"
    task = partial.repository.get(partial.task_id)
    assert task.status is TaskStatus.PARTIAL_SUCCESS
    assert task.progress == 100.0 and task.accepted is True
    assert task.error == "PARTIAL_IMPORT: skipped_images=1"

    cancelled = _env(tmp_path / "cancel", job_status="cancelled")
    synced = sync_v19_finalize_task_outcome(
        cancelled.project_id, cancelled.upload_id,
        repository=cancelled.repository, artifacts=cancelled.artifacts,
        projects_root=cancelled.projects_root,
    )
    assert synced["action"] == "synced" and synced["outcome"] == "CANCELLED"
    task = cancelled.repository.get(cancelled.task_id)
    assert task.status is TaskStatus.CANCELLED
    assert task.accepted is False and task.error is None
    assert task.finished_at is not None

    failed = _env(tmp_path / "failed", job_status="failed")
    synced = sync_v19_finalize_task_outcome(
        failed.project_id, failed.upload_id,
        repository=failed.repository, artifacts=failed.artifacts,
        projects_root=failed.projects_root,
    )
    assert synced["action"] == "synced" and synced["outcome"] == "FAILED"
    task = failed.repository.get(failed.task_id)
    assert task.status is TaskStatus.FAILED
    assert task.error == "formal import failed"
    assert task.finished_at is not None

    retry = _env(
        tmp_path / "cleanup", job_status="failed",
        job_overrides={"cleanup_status": "failed", "error": "cleanup lock"},
    )
    waiting = sync_v19_finalize_task_outcome(
        retry.project_id, retry.upload_id,
        repository=retry.repository, artifacts=retry.artifacts,
        projects_root=retry.projects_root,
    )
    assert waiting["action"] == "waiting"
    assert waiting["reason"] == "cleanup_retry_pending"
    assert retry.repository.get(retry.task_id).status is TaskStatus.AWAITING_CONFIRMATION
    _write_job(retry.project_root, retry.upload_id, _job(
        retry.project_id, retry.upload_id, retry.task_id, status="cancelled",
    ))
    synced = sync_v19_finalize_task_outcome(
        retry.project_id, retry.upload_id,
        repository=retry.repository, artifacts=retry.artifacts,
        projects_root=retry.projects_root,
    )
    assert synced["action"] == "synced" and synced["outcome"] == "CANCELLED"
    assert retry.repository.get(retry.task_id).status is TaskStatus.CANCELLED


def test_sync_never_compensates_missing_conflicting_waiting_or_active_lease(tmp_path):
    waiting = _env(tmp_path / "waiting", job_status="selecting")
    plan = inspect_v19_finalize_task(
        waiting.repository.get(waiting.task_id),
        artifacts=waiting.artifacts, projects_root=waiting.projects_root,
    )
    assert plan["action"] == "waiting" and plan["reason"] == "job_not_terminal"
    result = sync_v19_finalize_task_outcome(
        waiting.project_id, waiting.upload_id,
        repository=waiting.repository, artifacts=waiting.artifacts,
        projects_root=waiting.projects_root,
    )
    assert result["action"] == "waiting"
    assert waiting.repository.get(waiting.task_id).status is TaskStatus.AWAITING_CONFIRMATION

    missing = _env(
        tmp_path / "missing", job_status="done",
    )
    (missing.project_root / "import_jobs" / missing.upload_id / "job.json").unlink()
    result = sync_v19_finalize_task_outcome(
        missing.project_id, missing.upload_id,
        repository=missing.repository, artifacts=missing.artifacts,
        projects_root=missing.projects_root,
    )
    assert result["action"] == "conflict"
    assert missing.repository.get(missing.task_id).status is TaskStatus.AWAITING_CONFIRMATION

    mismatch = _env(tmp_path / "mismatch", job_status="done")
    _write_job(mismatch.project_root, mismatch.upload_id, _job(
        mismatch.project_id, mismatch.upload_id, "v19-finalize-other", status="done",
    ))
    result = sync_v19_finalize_task_outcome(
        mismatch.project_id, mismatch.upload_id,
        repository=mismatch.repository, artifacts=mismatch.artifacts,
        projects_root=mismatch.projects_root,
    )
    assert result["action"] == "conflict"
    assert result["reason"] == "job_finalize_task_identity_mismatch"
    assert mismatch.repository.get(mismatch.task_id).status is TaskStatus.AWAITING_CONFIRMATION

    bad_payload = _env(tmp_path / "bad-payload", job_status="done")
    payload = bad_payload.artifacts.read_json(bad_payload.task_id, "request.json")
    payload["project_id"] = "other-project"
    bad_payload.artifacts.atomic_write_json(bad_payload.task_id, "request.json", payload)
    result = sync_v19_finalize_task_outcome(
        bad_payload.project_id, bad_payload.upload_id,
        repository=bad_payload.repository, artifacts=bad_payload.artifacts,
        projects_root=bad_payload.projects_root,
    )
    assert result["action"] == "conflict"
    assert result["reason"] == "payload_identity_mismatch"
    assert bad_payload.repository.get(bad_payload.task_id).status is TaskStatus.AWAITING_CONFIRMATION

    bad_batch = _env(tmp_path / "bad-batch", job_status="done")
    _write_job(bad_batch.project_root, bad_batch.upload_id, _job(
        bad_batch.project_id, bad_batch.upload_id, bad_batch.task_id,
        status="done", batch_id="another-batch",
    ))
    result = sync_v19_finalize_task_outcome(
        bad_batch.project_id, bad_batch.upload_id,
        repository=bad_batch.repository, artifacts=bad_batch.artifacts,
        projects_root=bad_batch.projects_root,
    )
    assert result["action"] == "conflict"
    assert result["reason"] == "job_batch_identity_mismatch"

    no_report = _env(
        tmp_path / "no-report", job_status="done",
        job_overrides={"report": {}},
    )
    result = sync_v19_finalize_task_outcome(
        no_report.project_id, no_report.upload_id,
        repository=no_report.repository, artifacts=no_report.artifacts,
        projects_root=no_report.projects_root,
    )
    assert result["action"] == "conflict"
    assert result["reason"] == "report_evidence_missing"
    assert no_report.repository.get(no_report.task_id).status is TaskStatus.AWAITING_CONFIRMATION

    bad_owner = _env(
        tmp_path / "bad-owner", job_status="done",
        job_overrides={"finalize_execution_owner": "web"},
    )
    result = sync_v19_finalize_task_outcome(
        bad_owner.project_id, bad_owner.upload_id,
        repository=bad_owner.repository, artifacts=bad_owner.artifacts,
        projects_root=bad_owner.projects_root,
    )
    assert result["action"] == "conflict"
    assert result["reason"] == "job_worker_ownership_missing"
    assert bad_owner.repository.get(bad_owner.task_id).status is TaskStatus.AWAITING_CONFIRMATION

    active = _env(tmp_path / "active", job_status="done")
    with sqlite3.connect(active.repository.path) as database:
        database.execute(
            "UPDATE tasks SET lease_token='live-lease', worker_id='worker-live', "
            "lease_expires_at='2099-01-01T00:00:00+00:00' WHERE task_id=?",
            (active.task_id,),
        )
    result = sync_v19_finalize_task_outcome(
        active.project_id, active.upload_id,
        repository=active.repository, artifacts=active.artifacts,
        projects_root=active.projects_root,
    )
    assert result["action"] == "active_lease"
    assert active.repository.get(active.task_id).status is TaskStatus.AWAITING_CONFIRMATION
    with pytest.raises(PermissionError):
        active.repository.sync_v19_material_import_outcome(
            active.task_id, project_id=active.project_id,
            upload_id=active.upload_id, status=TaskStatus.SUCCEEDED,
        )


def test_failed_retry_rearm_and_terminal_protection(tmp_path):
    env = _env(tmp_path / "failed", job_status="failed")
    synced = sync_v19_finalize_task_outcome(
        env.project_id, env.upload_id,
        repository=env.repository, artifacts=env.artifacts,
        projects_root=env.projects_root,
    )
    assert synced["action"] == "synced"
    assert env.repository.get(env.task_id).status is TaskStatus.FAILED
    # Explicit retry evidence re-arms only FAILED -> AWAITING_CONFIRMATION.
    _write_job(env.project_root, env.upload_id, _job(
        env.project_id, env.upload_id, env.task_id, status="failed",
    ))
    rearmed = rearm_v19_finalize_task_for_retry(
        env.project_id, env.upload_id,
        repository=env.repository, artifacts=env.artifacts,
        projects_root=env.projects_root,
    )
    assert rearmed["action"] == "rearmed"
    task = env.repository.get(env.task_id)
    assert task.status is TaskStatus.AWAITING_CONFIRMATION
    assert task.error is None and task.finished_at is None
    assert task.progress >= 50.0
    _write_job(env.project_root, env.upload_id, _job(
        env.project_id, env.upload_id, env.task_id, status="done",
    ))
    synced = sync_v19_finalize_task_outcome(
        env.project_id, env.upload_id,
        repository=env.repository, artifacts=env.artifacts,
        projects_root=env.projects_root,
    )
    assert synced["action"] == "synced" and synced["outcome"] == "SUCCEEDED"
    assert env.repository.get(env.task_id).status is TaskStatus.SUCCEEDED

    # SUCCEEDED/CANCELLED terminal states cannot be re-armed by the retry path.
    _write_job(env.project_root, env.upload_id, _job(
        env.project_id, env.upload_id, env.task_id, status="failed",
    ))
    blocked = rearm_v19_finalize_task_for_retry(
        env.project_id, env.upload_id,
        repository=env.repository, artifacts=env.artifacts,
        projects_root=env.projects_root,
    )
    assert blocked["action"] == "conflict"
    assert env.repository.get(env.task_id).status is TaskStatus.SUCCEEDED


def test_archived_history_job_reconciles_success(tmp_path):
    env = _env(tmp_path, job_status="done")
    active = env.project_root / "import_jobs" / env.upload_id / "job.json"
    archived_dir = env.project_root / "import_jobs" / ".history" / env.upload_id
    archived_dir.mkdir(parents=True, exist_ok=True)
    shutil.move(str(active), archived_dir / "job.json")
    result = sync_v19_finalize_task_outcome(
        env.project_id, env.upload_id,
        repository=env.repository, artifacts=env.artifacts,
        projects_root=env.projects_root,
    )
    assert result["action"] == "synced" and result["outcome"] == "SUCCEEDED"
    assert env.repository.get(env.task_id).status is TaskStatus.SUCCEEDED


def test_bounded_indexed_pagination_reaches_past_unresolved_conflicts(tmp_path):
    env = _env(tmp_path, upload_id="up-conflict", job_status="selecting")
    conflict_id = env.task_id
    (env.project_root / "import_jobs" / "up-conflict" / "job.json").unlink()
    _set_updated_at(env.repository, conflict_id, "2026-01-01 00:00:00")

    waiting = _env(tmp_path, upload_id="up-waiting", job_status="selecting")
    _set_updated_at(env.repository, waiting.task_id, "2026-01-01 00:00:01")

    done = _env(tmp_path, upload_id="up-done", job_status="done")
    _set_updated_at(env.repository, done.task_id, "2026-01-01 00:00:02")

    cancelled = _env(tmp_path, upload_id="up-cancel", job_status="cancelled")
    _set_updated_at(env.repository, cancelled.task_id, "2026-01-01 00:00:03")

    with sqlite3.connect(env.repository.path) as database:
        database.execute(
            "SELECT 1 FROM sqlite_master WHERE type='index' AND name='idx_task_v19_finalize_awaiting'"
        ).fetchone()
        plan = " ".join(str(row[3]) for row in database.execute(
            "EXPLAIN QUERY PLAN SELECT * FROM tasks "
            "WHERE kind='MATERIAL_IMPORT' AND status='AWAITING_CONFIRMATION' "
            "AND task_id LIKE 'v19-finalize-%' "
            "ORDER BY updated_at ASC, task_id ASC LIMIT 2"
        ).fetchall())
        assert "idx_task_v19_finalize_awaiting" in plan
        assert "TEMP B-TREE" not in plan

    seen = []
    cursor = None
    while True:
        page = env.repository.list_v19_finalize_awaiting_tasks(limit=2, cursor=cursor)
        seen.extend(task.task_id for task in page.items)
        cursor = page.next_cursor
        if cursor is None:
            break
    assert seen == [
        conflict_id, waiting.task_id, done.task_id, cancelled.task_id,
    ]

    # A stuck conflict on the first page must not starve later rows.
    cursor = None
    synced = 0
    waiting_count = 0
    conflict_count = 0
    while True:
        page = reconcile_v19_finalize_tasks(
            repository=env.repository, artifacts=env.artifacts,
            projects_root=env.projects_root, limit=1, cursor=cursor, apply=True,
        )
        synced += page["counts"]["synced"]
        waiting_count += page["counts"]["waiting"]
        conflict_count += page["counts"]["conflict"]
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert synced == 2
    assert waiting_count == 1
    assert conflict_count == 1
    assert env.repository.get(conflict_id).status is TaskStatus.AWAITING_CONFIRMATION
    assert env.repository.get(waiting.task_id).status is TaskStatus.AWAITING_CONFIRMATION
    assert env.repository.get(done.task_id).status is TaskStatus.SUCCEEDED
    assert env.repository.get(cancelled.task_id).status is TaskStatus.CANCELLED


def test_require_idle_tasks_keeps_genuine_waiting_block_and_releases_trusted_terminal(tmp_path):
    data_dir = tmp_path / "data"
    projects_root = data_dir / "projects"
    artifacts_root = data_dir / "task_runtime" / "artifacts"
    task_db = data_dir / "task_runtime" / "tasks.sqlite3"
    waiting = _env(
        tmp_path, project_id="wait", upload_id="wait-up", job_status="selecting",
        task_db=task_db, projects_root=projects_root, artifacts_root=artifacts_root,
    )
    with pytest.raises(UpgradeRefused, match="ACTIVE_TASKS_BLOCK_UPGRADE") as blocked:
        require_idle_tasks(data_dir)
    assert waiting.task_id in str(blocked.value)

    _write_job(waiting.project_root, waiting.upload_id, _job(
        waiting.project_id, waiting.upload_id, waiting.task_id, status="cancelled",
    ))
    assert sync_v19_finalize_task_outcome(
        waiting.project_id, waiting.upload_id,
        repository=waiting.repository, artifacts=waiting.artifacts,
        projects_root=projects_root,
    )["action"] == "synced"
    require_idle_tasks(data_dir)

    done = _env(
        tmp_path, project_id="done", upload_id="done-up", job_status="done",
        task_db=task_db, projects_root=projects_root, artifacts_root=artifacts_root,
    )
    assert sync_v19_finalize_task_outcome(
        done.project_id, done.upload_id,
        repository=done.repository, artifacts=done.artifacts,
        projects_root=projects_root,
    )["action"] == "synced"
    require_idle_tasks(data_dir)
    assert done.repository.get(done.task_id).status is TaskStatus.SUCCEEDED


def test_handler_never_publishes_success_while_original_job_runs(tmp_path, monkeypatch):
    env = _env(tmp_path, job_status="running")
    handler = StorageImportHandler(tmp_path)
    task = env.repository.get(env.task_id)
    context = SimpleNamespace(
        task=task,
        artifacts=env.artifacts,
        assert_current_execution=lambda: None,
    )
    request = env.artifacts.read_json(env.task_id, "request.json")
    monkeypatch.setattr(
        runtime, "assert_worker_finalize_assignment",
        lambda *_args, **_kwargs: env.job,
    )
    monkeypatch.setattr(
        runtime, "_v19_finalize_multipart_upload_impl",
        lambda *_args, **_kwargs: None,
    )
    outcome = handler._v19_multipart_finalize(context, request)
    assert outcome == (TaskStatus.AWAITING_CONFIRMATION, "finalize/result.json")

    _write_job(env.project_root, env.upload_id, _job(
        env.project_id, env.upload_id, env.task_id, status="cancelled",
    ))
    outcome = handler._v19_multipart_finalize(context, request)
    assert outcome == (TaskStatus.CANCELLED, None)

    _write_job(env.project_root, env.upload_id, _job(
        env.project_id, env.upload_id, env.task_id, status="done",
    ))
    outcome = handler._v19_multipart_finalize(context, request)
    assert outcome == (TaskStatus.SUCCEEDED, "finalize/result.json")


def test_predeploy_preview_is_readonly_and_apply_backs_up_then_rechecks(tmp_path):
    data_dir = tmp_path / "data"
    projects_root = data_dir / "projects"
    artifacts_root = data_dir / "task_runtime" / "artifacts"
    task_db = data_dir / "task_runtime" / "tasks.sqlite3"
    done = _env(
        tmp_path, project_id="done", upload_id="done-up", job_status="done",
        task_db=task_db, projects_root=projects_root, artifacts_root=artifacts_root,
    )
    waiting = _env(
        tmp_path, project_id="wait", upload_id="wait-up", job_status="selecting",
        task_db=task_db, projects_root=projects_root, artifacts_root=artifacts_root,
    )
    conflict = _env(
        tmp_path, project_id="conflict", upload_id="conflict-up", job_status="done",
        task_db=task_db, projects_root=projects_root, artifacts_root=artifacts_root,
    )
    (conflict.project_root / "import_jobs" / conflict.upload_id / "job.json").unlink()
    before_hash = _sha256(task_db)
    backup_dir = tmp_path / "backups" / "reconcile-1"

    preview = preview_reconciliation(data_dir, limit=2)
    assert preview["mode"] == "preview" and preview["read_only"] is True
    assert preview["counts"]["would_sync"] == 1
    assert preview["counts"]["waiting"] == 1
    assert preview["counts"]["conflict"] == 1
    assert [row["outcome"] for row in preview["would_update"]] == ["SUCCEEDED"]
    assert _sha256(task_db) == before_hash
    assert not backup_dir.exists()
    assert done.repository.get(done.task_id).status is TaskStatus.AWAITING_CONFIRMATION

    applied = apply_reconciliation(
        data_dir, backup_dir=backup_dir, limit=1,
        now=datetime(2026, 12, 29, 8, 0, tzinfo=timezone.utc),
    )
    assert applied["backup"]["verified"] is True
    backup_path = Path(applied["backup"]["tasks_path"])
    assert backup_path.is_file()
    assert applied["backup"]["tasks_sha256"] == _sha256(backup_path)
    audit_path = Path(applied["audit_path"])
    assert audit_path.is_file()
    audit = json.loads(audit_path.read_text(encoding="utf-8"))
    assert audit["preview"]["counts"]["would_sync"] == 1
    assert audit["apply"]["counts"]["synced"] == 1
    assert audit["apply"]["counts"]["waiting"] == 1
    assert audit["apply"]["counts"]["conflict"] == 1
    # The pre-execution snapshot still carries the original awaiting rows.
    with sqlite3.connect(backup_path) as database:
        status = database.execute(
            "SELECT status FROM tasks WHERE task_id=?", (done.task_id,)
        ).fetchone()[0]
    assert status == "AWAITING_CONFIRMATION"
    assert done.repository.get(done.task_id).status is TaskStatus.SUCCEEDED
    assert waiting.repository.get(waiting.task_id).status is TaskStatus.AWAITING_CONFIRMATION
    assert conflict.repository.get(conflict.task_id).status is TaskStatus.AWAITING_CONFIRMATION

    with pytest.raises(ReconcileRefused, match="BACKUP_DIR_INSIDE_DATA_DIR"):
        apply_reconciliation(data_dir, backup_dir=data_dir / "inside-backup")


def test_task_worker_serve_maintenance_recovers_historical_success(tmp_path):
    data_dir = tmp_path / "data"
    projects_root = data_dir / "projects"
    artifacts_root = data_dir / "task_runtime" / "artifacts"
    task_db = data_dir / "task_runtime" / "tasks.sqlite3"
    env = _env(
        tmp_path, project_id="hist", upload_id="hist-up", job_status="done",
        task_db=task_db, projects_root=projects_root, artifacts_root=artifacts_root,
    )
    environment = os.environ.copy()
    environment.update({
        "MC_PLATFORM_VERSION": "test",
        "MC_TRAIN_DATA_DIR": str(data_dir),
        "MC_ALLOW_MULTIPLE_PROJECTS_FOR_TESTS": "1",
    })
    repo_root = Path(__file__).resolve().parents[2]
    process = subprocess.Popen(
        [
            sys.executable, "task_worker.py", "--data-dir", str(data_dir),
            "--roles", "storage", "--worker-id", "maintenance-reconcile-test",
        ],
        cwd=str(repo_root), env=environment,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 20.0
        status = None
        while time.monotonic() < deadline:
            record = TaskRepository(task_db).get(env.task_id)
            status = record.status if record is not None else None
            if status is TaskStatus.SUCCEEDED:
                break
            time.sleep(0.1)
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)
    assert status is TaskStatus.SUCCEEDED
