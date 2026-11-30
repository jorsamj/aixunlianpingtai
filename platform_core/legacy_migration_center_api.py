from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .legacy_migration_center import scan
from .task_runtime import TaskKind, TaskRecord


class MigrationTaskRequest(BaseModel):
    project_ids: list[str] = []


def legacy_migration_center_router(
    *,
    data_dir: Path,
    task_repository_factory: Callable[[], Any],
    task_artifacts_factory: Callable[[], Any],
) -> APIRouter:
    router = APIRouter(prefix="/api/v63/migration-center", tags=["migration-center"])
    data = Path(data_dir)

    @router.get("/scan")
    def migration_scan():
        return scan(data)

    @router.post("/tasks")
    def create_migration_task(payload: MigrationTaskRequest):
        task_id = "migrate_" + uuid.uuid4().hex[:16]
        migration_task_id = "migration_" + uuid.uuid4().hex[:16]
        task_artifacts_factory().atomic_write_json(task_id, "request.json", {
            "migration_task_id": migration_task_id,
            "project_ids": [value for value in payload.project_ids if value],
        })
        task = task_repository_factory().create(TaskRecord.new(
            task_id, "__system__", TaskKind.LEGACY_MIGRATION,
            "request.json", "legacy.migration",
            required_capabilities=("legacy.migration",),
        ))
        return {"ok": True, "task": task, "migration_task_id": migration_task_id}

    @router.get("/tasks/{task_id}")
    def migration_task_status(task_id: str):
        task = task_repository_factory().get(task_id)
        if task is None or task.kind is not TaskKind.LEGACY_MIGRATION:
            raise HTTPException(404, detail="迁移任务不存在")
        task_artifacts = task_artifacts_factory()
        request = task_artifacts.read_json(task_id, "request.json", default={})
        migration_task_id = str((request or {}).get("migration_task_id") or task_id)
        checkpoint = data / "migration_center" / f"{migration_task_id}.json"
        report = None
        if checkpoint.is_file():
            try:
                report = json.loads(checkpoint.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                report = None
        return {
            "ok": True,
            "task": {
                "task_id": task.task_id,
                "status": task.status.value,
                "stage": task.stage,
                "progress": task.progress,
                "error": getattr(task, "error", ""),
            },
            "report": report,
        }

    return router
