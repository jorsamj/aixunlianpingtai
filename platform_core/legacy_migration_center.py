"""One-click historical data migration for the U3 material/GT domain.

The authoritative SQLite source is only read through ``export_project_snapshot``;
files are never moved or deleted. PostgreSQL import is transactional per project
and the checkpoint is updated only after a project commits.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Iterable

from .u3_shadow import ensure_schema, export_project_snapshot, import_project_snapshot

MAX_PROJECTS = 500


def _checkpoint_path(data_dir: Path, task_id: str) -> Path:
    return data_dir / "migration_center" / f"{task_id}.json"


def scan(data_dir: str | Path) -> dict[str, Any]:
    data = Path(data_dir)
    projects_root = data / "projects"
    projects: list[dict[str, Any]] = []
    totals: dict[str, int] = {}
    if projects_root.is_dir():
        for project_dir in sorted(projects_root.iterdir())[:MAX_PROJECTS]:
            if not project_dir.is_dir():
                continue
            project_id = project_dir.name
            try:
                snapshot = export_project_snapshot(project_dir, project_id)
            except Exception as error:  # noqa: BLE001 - an unreadable project is an anomaly
                projects.append({
                    "project_id": project_id, "status": "ERROR",
                    "error": str(error)[:500], "counts": {},
                })
                continue
            counts = {str(key): int(value) for key, value in (snapshot.get("counts") or {}).items()}
            for key, value in counts.items():
                totals[key] = totals.get(key, 0) + value
            projects.append({
                "project_id": project_id,
                "status": "READY",
                "owner_revision": snapshot.get("owner_revision"),
                "counts": counts,
                "has_data": bool(counts),
            })
    return {
        "ok": True,
        "source": "sqlite",
        "target": "postgresql",
        "projects": projects,
        "project_count": len(projects),
        "totals": totals,
        "truncated": len(projects) >= MAX_PROJECTS,
    }


def migrate(
    data_dir: str | Path,
    *,
    dsn: str,
    task_id: str,
    project_ids: Iterable[str] | None = None,
) -> dict[str, Any]:
    import psycopg

    data = Path(data_dir)
    if not str(dsn or "").strip():
        raise ValueError("PostgreSQL DSN is required")
    checkpoint = _checkpoint_path(data, task_id)
    checkpoint.parent.mkdir(parents=True, exist_ok=True)
    state = {"task_id": task_id, "completed": {}, "failed": {}}
    if checkpoint.is_file():
        state.update(json.loads(checkpoint.read_text(encoding="utf-8")))
    selected = list(project_ids or [])
    if not selected:
        selected = [row["project_id"] for row in scan(data)["projects"]]
    imported = 0
    with psycopg.connect(dsn) as connection:
        ensure_schema(connection)
        for project_id in selected:
            if project_id in state["completed"]:
                continue
            project_dir = data / "projects" / project_id
            try:
                snapshot = export_project_snapshot(project_dir, project_id)
                result = import_project_snapshot(connection, snapshot, mode="full")
            except Exception as error:  # noqa: BLE001 - isolate one project
                state["failed"][project_id] = str(error)[:1000]
            else:
                state["completed"][project_id] = result
                imported += 1
            checkpoint.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    return {
        "ok": not state["failed"],
        "task_id": task_id,
        "imported": imported,
        "completed": len(state["completed"]),
        "failed": state["failed"],
        "checkpoint": str(checkpoint.relative_to(data)),
    }
