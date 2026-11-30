from __future__ import annotations

import json
import os
import re
import uuid
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from .legacy_migration_center import MAX_PROJECTS, load_checkpoint, scan
from .task_runtime import TaskKind, TaskRecord, TaskStatus


class MigrationTaskRequest(BaseModel):
    project_ids: list[str] = []
    resume_from_task_id: str = ""


def legacy_migration_center_router(
    *,
    data_dir: Path,
    task_repository_factory: Callable[[], Any],
    task_artifacts_factory: Callable[[], Any],
    authorize: Callable[[Request], str],
) -> APIRouter:
    """History migration and authority switching is an operator-only surface.

    ``authorize`` must return the verified operator identity or raise; it is
    required so a deployment can never expose the whole-database migration to
    every logged-in project user by accident.
    """
    router = APIRouter(prefix="/api/v63/migration-center", tags=["migration-center"])
    data = Path(data_dir)

    def _validated_project_ids(values: list[str]) -> list[str]:
        """Only real project directories may enter a migration task."""
        selected: list[str] = []
        for raw in values:
            value = str(raw or "").strip()
            if not value:
                continue
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,96}", value) or not (data / "projects" / value).is_dir():
                raise HTTPException(404, detail=f"项目不存在或不可迁移：{value}")
            if value not in selected:
                selected.append(value)
        if len(selected) > MAX_PROJECTS:
            raise HTTPException(400, detail=f"一次最多迁移 {MAX_PROJECTS} 个项目")
        return selected

    @router.get("/config")
    def migration_config(request: Request):
        authorize(request)
        dsn = os.environ.get("MC_MIGRATION_POSTGRES_DSN", "").strip()
        scheme = dsn.split(":", 1)[0].lower() if dsn else ""
        return {
            "ok": True,
            "target": "postgresql",
            "configured": bool(dsn) and scheme in {"postgres", "postgresql"},
            "scheme": scheme,
        }

    @router.get("/preflight")
    def migration_preflight(request: Request):
        authorize(request)
        dsn = os.environ.get("MC_MIGRATION_POSTGRES_DSN", "").strip()
        scheme = dsn.split(":", 1)[0].lower() if dsn else ""
        if not dsn or scheme not in {"postgres", "postgresql"}:
            return {"ok": True, "reachable": False, "configured": False, "schemas": {}}
        try:
            import psycopg
            with psycopg.connect(dsn, connect_timeout=5) as connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        "SELECT to_regclass('w5_algorithm.algorithm'), "
                        "to_regclass('w4_storage_source.storage_source'), "
                        "to_regclass('w3_material_gt.material')"
                    )
                    algorithm, storage, u3 = cursor.fetchone()
        except Exception as error:  # noqa: BLE001 - report only a bounded reason
            return {"ok": True, "reachable": False, "configured": True,
                    "schemas": {}, "error": str(error)[:300]}
        return {
            "ok": True,
            "reachable": True,
            "configured": True,
            "schemas": {
                "algorithm": bool(algorithm),
                "storage": bool(storage),
                "u3": bool(u3),
            },
        }

    @router.get("/scan")
    def migration_scan(request: Request):
        authorize(request)
        return scan(data)

    @router.post("/tasks")
    def create_migration_task(payload: MigrationTaskRequest, request: Request):
        operator = authorize(request)
        selected = _validated_project_ids(payload.project_ids)
        repository = task_repository_factory()
        resume = None
        if payload.resume_from_task_id:
            previous = repository.get(payload.resume_from_task_id)
            if previous is None or previous.kind is not TaskKind.LEGACY_MIGRATION:
                raise HTTPException(404, detail="要续跑的迁移任务不存在")
            previous_request = task_artifacts_factory().read_json(
                previous.task_id, "request.json", default={},
            ) or {}
            previous_migration = str(previous_request.get("migration_task_id") or "")
            if not previous_migration or load_checkpoint(data, previous_migration) is None:
                raise HTTPException(409, detail="该迁移任务没有可续跑的检查点")
            resume = {
                "task_id": previous.task_id,
                "migration_task_id": previous_migration,
            }
        active = repository.list(
            project_id="__system__",
            kinds=[TaskKind.LEGACY_MIGRATION],
            statuses=[TaskStatus.QUEUED, TaskStatus.RUNNING],
            limit=1,
        )
        running = list(getattr(active, "items", None) or [])
        if running:
            raise HTTPException(409, detail={
                "code": "MIGRATION_ALREADY_RUNNING",
                "message": "已有迁移任务在排队或运行，请等待完成或先停止该任务",
                "task_id": running[0].task_id,
            })
        task_id = "migrate_" + uuid.uuid4().hex[:16]
        migration_task_id = "migration_" + uuid.uuid4().hex[:16]
        task_artifacts_factory().atomic_write_json(task_id, "request.json", {
            "migration_task_id": migration_task_id,
            "project_ids": selected,
            "operator": operator,
            **({"resume_from": resume} if resume else {}),
        })
        task = task_repository_factory().create(TaskRecord.new(
            task_id, "__system__", TaskKind.LEGACY_MIGRATION,
            "request.json", "legacy.migration",
            required_capabilities=("legacy.migration",),
        ))
        return {"ok": True, "task": task, "migration_task_id": migration_task_id}

    @router.post("/tasks/{task_id}/cancel")
    def cancel_migration_task(task_id: str, request: Request):
        authorize(request)
        task = task_repository_factory().get(task_id)
        if task is None or task.kind is not TaskKind.LEGACY_MIGRATION:
            raise HTTPException(404, detail="迁移任务不存在")
        try:
            updated = task_repository_factory().request_cancel(task_id)
        except ValueError as error:
            raise HTTPException(409, detail=str(error)) from error
        return {"ok": True, "task": {"task_id": updated.task_id, "status": updated.status.value}}

    @router.get("/tasks/{task_id}")
    def migration_task_status(task_id: str, request: Request):
        authorize(request)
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
