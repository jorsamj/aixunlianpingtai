#!/usr/bin/env python3
"""Read-only A800 replacement readiness inventory.

Checks the application/data layout, SQLite owner integrity, free space and the
migration DSN presence. It never connects to production, starts services or
writes business data.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import sys
from pathlib import Path

EXPECTED_VERSION = "42.24.592"
CONTROL_DATABASES = (
    "tasks.sqlite3",
    "storage/storage_sources.sqlite3",
    "model_artifacts/artifacts.sqlite3",
    "external_algorithm_publish/publications.sqlite3",
)


def check_database(path: Path) -> dict:
    try:
        with sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True) as database:
            result = database.execute("PRAGMA quick_check").fetchone()
    except sqlite3.Error as error:
        return {"path": str(path), "ok": False, "error": str(error)}
    return {"path": str(path), "ok": bool(result and result[0] == "ok"), "result": result[0] if result else ""}


def inventory(data_dir: Path, repo: Path) -> dict:
    version_file = next(
        (candidate for candidate in (repo / "VERSION.txt", repo / "VERSION") if candidate.is_file()),
        None,
    )
    version = version_file.read_text(encoding="utf-8").strip() if version_file else ""
    projects = data_dir / "projects"
    project_count = sum(1 for row in projects.iterdir() if row.is_dir()) if projects.is_dir() else 0
    databases = [check_database(data_dir / name) for name in CONTROL_DATABASES if (data_dir / name).is_file()]
    project_databases = []
    if projects.is_dir():
        for project_dir in sorted(projects.iterdir())[:50]:
            for name in ("materials.sqlite3", "annotations.sqlite3", "algorithms.sqlite3"):
                path = project_dir / name
                if path.is_file():
                    project_databases.append(check_database(path))
    checkpoint_root = data_dir / "migration_center"
    checkpoints = sorted(
        (path for path in checkpoint_root.glob("*.json") if path.is_file()),
        key=lambda path: path.stat().st_mtime, reverse=True,
    ) if checkpoint_root.is_dir() else []
    latest_checkpoint = None
    if checkpoints:
        try:
            payload = json.loads(checkpoints[0].read_text(encoding="utf-8"))
            latest_checkpoint = {
                "task_id": payload.get("task_id") or checkpoints[0].stem,
                "completed": len(payload.get("completed") or {}),
                "failed": len(payload.get("failed") or {}),
            }
        except (OSError, ValueError):
            latest_checkpoint = {"task_id": checkpoints[0].stem, "error": "checkpoint unreadable"}
    backup_root = data_dir / "migration_center" / "backups"
    backup_bytes = sum(path.stat().st_size for path in backup_root.rglob("*") if path.is_file()) if backup_root.is_dir() else 0
    migration_dsn = os.environ.get("MC_MIGRATION_POSTGRES_DSN", "").strip()
    migration_scheme = migration_dsn.split(":", 1)[0].lower() if migration_dsn else ""
    usage = shutil.disk_usage(data_dir if data_dir.exists() else repo)
    errors = [row for row in databases + project_databases if not row["ok"]]
    return {
        "version": version,
        "expected_version": EXPECTED_VERSION,
        "version_matches": version == EXPECTED_VERSION,
        "repo": str(repo),
        "data_dir": str(data_dir),
        "data_dir_exists": data_dir.is_dir(),
        "project_count": project_count,
        "control_databases": databases,
        "project_databases_checked": len(project_databases),
        "project_database_errors": errors,
        "free_bytes": usage.free,
        "migration_backup_bytes": backup_bytes,
        "space_sufficient_for_migration_backups": usage.free >= backup_bytes,
        "migration_checkpoint_count": len(checkpoints),
        "migration_latest_checkpoint": latest_checkpoint,
        "migration_dsn_configured": bool(migration_dsn),
        "migration_dsn_scheme": migration_scheme,
        "migration_dsn_scheme_valid": migration_scheme in {"postgres", "postgresql"} if migration_dsn else False,
        "writes_performed": False,
        "hardware_status": "HARDWARE_PENDING",
        "production_status": "PRODUCTION_NOT_VERIFIED",
        "ready_for_replacement_preflight": bool(
            version == EXPECTED_VERSION
            and data_dir.is_dir()
            and project_count > 0
            and not errors
            and not (latest_checkpoint and latest_checkpoint.get("failed"))
            and not (latest_checkpoint and latest_checkpoint.get("error"))
            and usage.free >= backup_bytes
            and (not migration_dsn or migration_scheme in {"postgres", "postgresql"})
        ),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    report = inventory(args.data_dir, args.repo)
    text = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True)
    if args.output:
        args.output.write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0 if report["ready_for_replacement_preflight"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
