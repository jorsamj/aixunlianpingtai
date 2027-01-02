#!/usr/bin/env python3
"""Pre-deploy reconciliation for stale v19 ZIP finalize MATERIAL_IMPORT tasks.

Default mode is a read-only preview: it opens tasks.sqlite3 read-only, does
not create files or backup directories, and prints the exact evidence-backed
actions it would take.  Passing --apply explicitly first snapshots
tasks.sqlite3 into a new backup directory, then re-checks every candidate
under the existing job stop fence and applies only the one guarded terminal
transition.  Missing/conflicting evidence, genuinely waiting jobs and active
worker/lease rows are always left untouched for manual review.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from platform_core.task_runtime import ArtifactStore, TaskRepository
from platform_core.task_runtime.repository import _from_row
from platform_core.v19_finalize_task_sync import (
    inspect_v19_finalize_task,
    reconcile_v19_finalize_tasks,
)


class ReconcileRefused(RuntimeError):
    pass


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _readonly_connect(path: Path):
    uri = path.resolve().as_uri() + "?mode=ro"
    connection = sqlite3.connect(uri, uri=True, timeout=3)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA busy_timeout=3000")
    return connection


def preview_reconciliation(
    data_dir: str | Path,
    *,
    limit: int = 100,
    max_tasks: int = 10000,
) -> dict[str, Any]:
    """Read-only evidence preview; never writes the DB or backup directory."""
    data_dir = Path(data_dir)
    tasks_db = data_dir / "task_runtime" / "tasks.sqlite3"
    if not tasks_db.is_file():
        raise ReconcileRefused(f"TASK_DB_MISSING: {tasks_db}")
    page_limit = max(1, min(100, int(limit)))
    max_items = max(1, int(max_tasks))
    artifacts_root = data_dir / "task_runtime" / "artifacts"
    # ArtifactStore construction creates a missing root; preview must stay
    # strictly read-only, so only use it when the existing root is a directory.
    artifacts = ArtifactStore(artifacts_root) if artifacts_root.is_dir() else None
    projects_root = data_dir / "projects"
    counts = {
        "inspected": 0,
        "would_sync": 0,
        "already_terminal": 0,
        "waiting": 0,
        "active_lease": 0,
        "conflict": 0,
        "no_task": 0,
    }
    actions: list[dict[str, Any]] = []
    would_update: list[dict[str, Any]] = []
    truncated = False
    cursor_updated_at: str | None = None
    cursor_task_id: str | None = None
    with closing(_readonly_connect(tasks_db)) as database:
        while True:
            clauses = [
                "kind='MATERIAL_IMPORT'",
                "status='AWAITING_CONFIRMATION'",
                "task_id LIKE 'v19-finalize-%'",
                "finished_at IS NULL",
            ]
            parameters: list[object] = []
            if cursor_updated_at is not None:
                clauses.append(
                    "(updated_at > ? OR (updated_at = ? AND task_id > ?))"
                )
                parameters.extend(
                    [cursor_updated_at, cursor_updated_at, cursor_task_id]
                )
            rows = database.execute(
                "SELECT * FROM tasks WHERE " + " AND ".join(clauses)
                + " ORDER BY updated_at ASC, task_id ASC LIMIT ?",
                (*parameters, page_limit + 1),
            ).fetchall()
            has_more = len(rows) > page_limit
            visible = rows[:page_limit]
            if not visible:
                break
            for row in visible:
                if counts["inspected"] >= max_items:
                    truncated = True
                    break
                counts["inspected"] += 1
                active_lease = any(
                    row[key] is not None for key in (
                        "worker_id", "lease_token", "lease_expires_at",
                    )
                )
                task = _from_row(row)
                plan = inspect_v19_finalize_task(
                    task, artifacts=artifacts, projects_root=projects_root,
                    active_lease=active_lease,
                )
                action = str(plan.get("action") or "conflict")
                if action == "sync":
                    counts["would_sync"] += 1
                    would_update.append({
                        "task_id": plan.get("task_id") or task.task_id,
                        "project_id": plan.get("project_id") or task.project_id,
                        "upload_id": plan.get("upload_id") or "",
                        "outcome": plan.get("outcome"),
                        "job_status": plan.get("job_status"),
                        "job_phase": plan.get("job_phase"),
                    })
                elif action in counts:
                    counts[action] += 1
                else:
                    counts["conflict"] += 1
                actions.append({
                    "task_id": plan.get("task_id") or task.task_id,
                    "project_id": plan.get("project_id") or task.project_id,
                    "upload_id": plan.get("upload_id") or "",
                    "current_status": task.status.value,
                    "action": action,
                    "reason": plan.get("reason") or "",
                    "outcome": plan.get("outcome"),
                    "job_status": plan.get("job_status"),
                    "job_phase": plan.get("job_phase"),
                    "job_finished_at": plan.get("job_finished_at"),
                    "detail": plan.get("detail") or "",
                })
            if truncated or counts["inspected"] >= max_items:
                truncated = truncated or has_more
                break
            if not has_more:
                break
            cursor_updated_at = str(visible[-1]["updated_at"])
            cursor_task_id = str(visible[-1]["task_id"])
    return {
        "mode": "preview",
        "read_only": True,
        "created_at": _utc_now(),
        "data_dir": str(data_dir.resolve()),
        "tasks_db": str(tasks_db.resolve()),
        "counts": counts,
        "would_update": would_update,
        "actions": actions,
        "truncated": truncated,
    }


def _copy_tasks_snapshot(source: Path, temporary: Path, *, readonly: bool) -> None:
    source_connection = None
    destination_connection = None
    try:
        if readonly:
            source_connection = sqlite3.connect(
                source.resolve().as_uri() + "?mode=ro",
                uri=True, timeout=30,
            )
        else:
            source_connection = sqlite3.connect(source, timeout=30)
        source_connection.execute("PRAGMA busy_timeout=30000")
        destination_connection = sqlite3.connect(temporary)
        source_connection.backup(destination_connection)
        destination_connection.execute("PRAGMA journal_mode=DELETE")
        check = destination_connection.execute("PRAGMA quick_check").fetchone()
        if not check or check[0] != "ok":
            raise ReconcileRefused(
                f"BACKUP_SQLITE_QUICK_CHECK_FAILED: {source}: {check!r}"
            )
        destination_connection.commit()
    finally:
        if destination_connection is not None:
            destination_connection.close()
        if source_connection is not None:
            source_connection.close()


def _backup_tasks_database(source: Path, destination: Path) -> str:
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + ".tmp")
    temporary.unlink(missing_ok=True)
    try:
        try:
            _copy_tasks_snapshot(source, temporary, readonly=True)
        except sqlite3.Error:
            temporary.unlink(missing_ok=True)
            try:
                _copy_tasks_snapshot(source, temporary, readonly=False)
            except sqlite3.Error as error:
                raise ReconcileRefused(
                    f"BACKUP_SQLITE_SNAPSHOT_FAILED: {source}: {error}"
                ) from error
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    return _sha256_file(destination)


def _write_audit(path: Path, payload: dict[str, Any]) -> None:
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="") as stream:
        json.dump(payload, stream, ensure_ascii=False, indent=2, sort_keys=True)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def apply_reconciliation(
    data_dir: str | Path,
    *,
    backup_dir: str | Path | None = None,
    limit: int = 100,
    max_tasks: int = 10000,
    now: datetime | str | None = None,
) -> dict[str, Any]:
    """Explicitly backup then re-check and apply evidence-backed syncs."""
    data_dir = Path(data_dir).resolve()
    tasks_db = data_dir / "task_runtime" / "tasks.sqlite3"
    if not tasks_db.is_file():
        raise ReconcileRefused(f"TASK_DB_MISSING: {tasks_db}")
    preview = preview_reconciliation(
        data_dir, limit=limit, max_tasks=max_tasks,
    )
    stamp = (
        now.strftime("%Y%m%d-%H%M%S") if isinstance(now, datetime)
        else str(now) if now
        else datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    )
    if backup_dir is None:
        backup_dir = data_dir.parent / f"task-reconcile-backup-{stamp}"
    backup_dir = Path(backup_dir).resolve()
    if backup_dir == data_dir or data_dir in backup_dir.parents:
        raise ReconcileRefused(
            "BACKUP_DIR_INSIDE_DATA_DIR: the backup directory must not live "
            f"inside the data directory ({backup_dir})"
        )
    if backup_dir.exists() or backup_dir.is_symlink():
        raise ReconcileRefused(f"BACKUP_DIR_EXISTS: {backup_dir}")
    backup_dir.mkdir(parents=True, exist_ok=False)
    backup_path = backup_dir / "tasks.sqlite3"
    try:
        backup_sha256 = _backup_tasks_database(tasks_db, backup_path)
    except BaseException:
        shutil.rmtree(backup_dir, ignore_errors=True)
        raise

    repository = TaskRepository(tasks_db)
    artifacts_root = data_dir / "task_runtime" / "artifacts"
    artifacts = ArtifactStore(artifacts_root) if artifacts_root.is_dir() else None
    projects_root = data_dir / "projects"
    aggregate_counts = {
        "inspected": 0,
        "synced": 0,
        "already_terminal": 0,
        "waiting": 0,
        "active_lease": 0,
        "conflict": 0,
        "no_task": 0,
    }
    applied_actions: list[dict[str, Any]] = []
    cursor: str | None = None
    truncated = False
    inspected_total = 0
    page_limit = max(1, min(100, int(limit)))
    max_items = max(1, int(max_tasks))
    while True:
        page = reconcile_v19_finalize_tasks(
            repository=repository,
            artifacts=artifacts,
            projects_root=projects_root,
            limit=page_limit,
            cursor=cursor,
            apply=True,
        )
        for key in aggregate_counts:
            aggregate_counts[key] += int(page["counts"].get(key, 0))
        for item in page["items"]:
            if len(applied_actions) >= max_items:
                truncated = True
                break
            applied_actions.append(item)
        inspected_total += int(page["counts"].get("inspected", 0))
        cursor = page.get("next_cursor")
        if cursor is None:
            break
        if inspected_total >= max_items:
            truncated = True
            break
    result = {
        "mode": "apply",
        "created_at": _utc_now(),
        "data_dir": str(data_dir),
        "tasks_db": str(tasks_db.resolve()),
        "backup": {
            "required": True,
            "backup_dir": str(backup_dir),
            "tasks_path": str(backup_path),
            "tasks_sha256": backup_sha256,
            "verified": True,
        },
        "preview": preview,
        "apply": {
            "counts": aggregate_counts,
            "actions": applied_actions,
            "truncated": truncated,
        },
    }
    audit_path = backup_dir / "reconciliation-audit.json"
    _write_audit(audit_path, result)
    result["audit_path"] = str(audit_path)
    return result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Reconcile trusted terminal v19 ZIP finalize runtime tasks"
    )
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--apply", action="store_true",
                        help="Backup tasks.sqlite3 first, then apply verified terminal syncs")
    parser.add_argument("--backup-dir", default=None,
                        help="New backup directory outside data-dir (apply mode only)")
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--max-tasks", type=int, default=10000)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.apply:
            result = apply_reconciliation(
                args.data_dir,
                backup_dir=args.backup_dir,
                limit=args.limit,
                max_tasks=args.max_tasks,
            )
        else:
            result = preview_reconciliation(
                args.data_dir, limit=args.limit, max_tasks=args.max_tasks,
            )
    except ReconcileRefused as error:
        print(json.dumps({"ok": False, "error": str(error)}, ensure_ascii=False))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
