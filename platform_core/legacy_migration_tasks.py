from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Mapping

from filelock import FileLock, Timeout

from .legacy_migration_center import (
    load_checkpoint, migrate, seed_resume_checkpoint, target_database_fingerprint,
)
from .task_runtime import TaskKind

PROGRESS_REF = "progress.json"
DSN_ENV = "MC_MIGRATION_POSTGRES_DSN"


class LegacyMigrationHandler:
    def __init__(self, data_dir: str | Path) -> None:
        self.data_dir = Path(data_dir).expanduser().resolve()

    def run(self, context):
        request = context.artifacts.read_json(
            context.task.task_id, context.task.payload_ref, default=None,
        )
        if not isinstance(request, dict):
            raise ValueError("migration request is missing")
        task_id = str(request.get("migration_task_id") or context.task.task_id)
        project_ids = [str(value) for value in request.get("project_ids") or [] if str(value)]
        dsn = os.environ.get(DSN_ENV, "")
        if not dsn:
            raise ValueError(f"{DSN_ENV} is not configured")
        if context.cancel_requested():
            raise InterruptedError("legacy migration cancelled")
        lock_path = self.data_dir / "migration_center" / "migration.lock"
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        lock = FileLock(str(lock_path))
        try:
            lock.acquire(timeout=0)
        except Timeout as error:
            raise ValueError("another legacy migration is already running") from error
        try:
            resume_from = request.get("resume_from")
            resume_task = (
                str(resume_from.get("migration_task_id") or "")
                if isinstance(resume_from, Mapping) else ""
            )
            return self._migrate(context, task_id, project_ids, dsn, resume_task)
        finally:
            lock.release()

    def _migrate(self, context, task_id: str, project_ids: list[str], dsn: str,
                 resume_task: str = ""):
        if resume_task:
            previous = load_checkpoint(self.data_dir, resume_task)
            if previous is None:
                raise ValueError(
                    "resume checkpoint is missing or belongs to another migration"
                )
            seeded = seed_resume_checkpoint(
                self.data_dir, task_id, previous,
                target_fingerprint=target_database_fingerprint(dsn),
            )
            context.artifacts.atomic_write_json(
                context.task.task_id, PROGRESS_REF,
                {"stage": "migrating", "resumed_from": resume_task,
                 "completed": seeded, "failed": 0, "total": 0},
            )
        def progress(state: dict[str, Any]) -> None:
            context.artifacts.atomic_write_json(
                context.task.task_id, PROGRESS_REF,
                {**state, "stage": "migrating"},
            )
            context.save_checkpoint(state)
            total = max(1, int(state.get("total") or 0))
            percent = min(100.0, 100.0 * (int(state.get("completed") or 0) + int(state.get("failed") or 0)) / total)
            context.repository.heartbeat(
                context.task.task_id, context.lease.lease_token,
                progress=percent, stage="migrating",
                current_item=str(state.get("project_id") or ""),
            )

        result: dict[str, Any] = migrate(
            self.data_dir, dsn=dsn, task_id=task_id,
            project_ids=project_ids or None,
            on_progress=progress, should_cancel=context.cancel_requested,
        )
        context.artifacts.atomic_write_json(
            context.task.task_id, PROGRESS_REF, {**result, "stage": "completed"},
        )
        context.save_checkpoint(result)
        context.repository.heartbeat(
            context.task.task_id, context.lease.lease_token,
            stage="completed", current_item=task_id,
        )
        if result.get("ok") is not True:
            failed = sorted(str(value) for value in (result.get("failed") or {}))
            raise RuntimeError(
                "migration finished with failed projects: "
                + ", ".join(failed[:10])
                + ("…" if len(failed) > 10 else "")
            )
        return result


def worker_registration(data_dir: Path):
    return {
        "handlers": {TaskKind.LEGACY_MIGRATION: LegacyMigrationHandler(data_dir)},
        "capabilities": {"legacy.migration"},
    }


__all__ = ["LegacyMigrationHandler", "PROGRESS_REF", "worker_registration"]
