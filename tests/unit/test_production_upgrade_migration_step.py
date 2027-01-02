from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

from platform_core import legacy_migration_center
from tools import production_upgrade as upgrade_tool

TARGET_SHA = "2" * 40
PREVIOUS_SHA = "1" * 40


def _write_task_db(data_dir: Path) -> Path:
    path = data_dir / "task_runtime" / "tasks.sqlite3"
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    try:
        with connection:
            connection.execute("CREATE TABLE tasks (task_id TEXT, status TEXT)")
            connection.execute("INSERT INTO tasks VALUES (?,?)", ("task-0", "SUCCEEDED"))
    finally:
        connection.close()
    return path


def test_history_migration_step_requires_a_postgres_dsn(tmp_path, monkeypatch):
    monkeypatch.delenv(upgrade_tool.MIGRATION_DSN_ENV, raising=False)
    with pytest.raises(upgrade_tool.UpgradeRefused, match="HISTORY_MIGRATION_DSN_REQUIRED"):
        upgrade_tool.run_history_migration_step(tmp_path / "repo", tmp_path / "data", None)
    monkeypatch.setenv(upgrade_tool.MIGRATION_DSN_ENV, "mysql://user:secret@db/app")
    with pytest.raises(upgrade_tool.UpgradeRefused, match="HISTORY_MIGRATION_DSN_REQUIRED"):
        upgrade_tool.require_history_migration_dsn()
    monkeypatch.setenv(upgrade_tool.MIGRATION_DSN_ENV, "postgresql://db/app")
    assert upgrade_tool.require_history_migration_dsn() == "postgresql://db/app"


def test_history_migration_step_runs_the_migration_center_and_records_the_report(
    tmp_path, monkeypatch,
):
    monkeypatch.setenv(upgrade_tool.MIGRATION_DSN_ENV, "postgresql://db/app")
    calls = {}

    def fake_migrate(data_dir, *, dsn, task_id, project_ids=None, on_progress=None,
                     should_cancel=None):
        calls.update(data_dir=Path(data_dir), dsn=dsn, task_id=task_id)
        return {"ok": True, "completed": 1, "failed": {}, "task_id": task_id}

    monkeypatch.setattr(legacy_migration_center, "migrate", fake_migrate)
    backup = tmp_path / "backup"
    backup.mkdir()
    report = upgrade_tool.run_history_migration_step(
        tmp_path / "repo", tmp_path / "data", backup,
    )
    assert report["ok"] is True
    assert report["report_path"] == str(backup / "history_migration.json")
    stored = json.loads((backup / "history_migration.json").read_text(encoding="utf-8"))
    assert stored["task_id"] == report["task_id"]
    assert stored["ok"] is True
    assert calls["dsn"] == "postgresql://db/app"
    assert calls["task_id"] == report["task_id"]


def test_history_migration_failure_refuses_and_keeps_a_report(tmp_path, monkeypatch):
    monkeypatch.setenv(upgrade_tool.MIGRATION_DSN_ENV, "postgresql://db/app")
    monkeypatch.setattr(
        legacy_migration_center, "migrate",
        lambda *_args, **_kwargs: {"ok": False, "failed": {"p1": "verification mismatch"}},
    )
    with pytest.raises(upgrade_tool.UpgradeRefused, match="HISTORY_MIGRATION_FAILED: p1"):
        upgrade_tool.run_history_migration_step(
            tmp_path / "repo", tmp_path / "data", None,
        )
    reports = list((tmp_path / "data" / "migration_center").glob("*.upgrade.json"))
    assert len(reports) == 1
    stored = json.loads(reports[0].read_text(encoding="utf-8"))
    assert stored["ok"] is False
    assert stored["result"]["failed"] == {"p1": "verification mismatch"}


def test_history_migration_step_shares_the_worker_lock(tmp_path, monkeypatch):
    from filelock import FileLock

    monkeypatch.setenv(upgrade_tool.MIGRATION_DSN_ENV, "postgresql://db/app")
    lock_path = tmp_path / "data" / "migration_center" / "migration.lock"
    lock_path.parent.mkdir(parents=True)
    lock = FileLock(str(lock_path))
    lock.acquire(timeout=0)
    try:
        with pytest.raises(upgrade_tool.UpgradeRefused, match="HISTORY_MIGRATION_IN_PROGRESS"):
            upgrade_tool.run_history_migration_step(
                tmp_path / "repo", tmp_path / "data", None,
            )
    finally:
        lock.release()


def test_frontend_build_requires_the_candidate_package_manifest(tmp_path):
    with pytest.raises(upgrade_tool.UpgradeRefused, match="FRONTEND_BUILD_UNAVAILABLE"):
        upgrade_tool.build_frontend_step(tmp_path)


def test_frontend_build_requires_npm(tmp_path, monkeypatch):
    frontend = tmp_path / "frontend"
    frontend.mkdir()
    (frontend / "package.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(upgrade_tool.shutil, "which", lambda _name: None)
    with pytest.raises(upgrade_tool.UpgradeRefused, match="FRONTEND_BUILD_TOOLCHAIN_MISSING"):
        upgrade_tool.build_frontend_step(tmp_path)


def test_candidate_worktree_failure_refuses_the_migration(tmp_path, monkeypatch):
    monkeypatch.setenv(upgrade_tool.MIGRATION_DSN_ENV, "postgresql://db/app")
    repo = tmp_path / "not-a-repo"
    repo.mkdir()
    with pytest.raises(upgrade_tool.UpgradeRefused, match="CANDIDATE_WORKTREE_FAILED"):
        upgrade_tool.run_history_migration_step(
            repo, tmp_path / "data", None, target="2" * 40,
        )


def test_cli_dry_run_requires_the_migration_dsn(tmp_path, monkeypatch, capsys):
    data_dir = tmp_path / "data"
    _write_task_db(data_dir)
    monkeypatch.delenv(upgrade_tool.MIGRATION_DSN_ENV, raising=False)

    def fake_command(*args, cwd=None):
        if args[:2] == ("git", "branch"):
            return upgrade_tool.BRANCH
        if args[:2] == ("git", "status"):
            return ""
        if args[:2] == ("git", "rev-parse"):
            return PREVIOUS_SHA
        if args[:2] == ("systemctl", "is-active"):
            return "active"
        return ""

    monkeypatch.setattr(upgrade_tool, "_require_upgrade_privileges", lambda apply: None)
    monkeypatch.setattr(upgrade_tool, "command", fake_command)
    monkeypatch.setattr(sys, "argv", [
        "production_upgrade.py", "--repo", str(tmp_path / "repo"),
        "--data-dir", str(data_dir), "--target", TARGET_SHA,
        "--run-history-migration",
    ])
    assert upgrade_tool.main() == 1
    assert "HISTORY_MIGRATION_DSN_REQUIRED" in capsys.readouterr().err
