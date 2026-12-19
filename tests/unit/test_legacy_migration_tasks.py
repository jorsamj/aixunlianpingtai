from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from filelock import FileLock

from platform_core import legacy_migration_tasks
from platform_core.legacy_migration_tasks import LegacyMigrationHandler


class Artifacts:
    def __init__(self, request):
        self.request = request
        self.writes: list[tuple[str, object]] = []

    def read_json(self, *_args, **_kwargs):
        return self.request

    def atomic_write_json(self, _task_id, name, value):
        self.writes.append((name, value))


def _context(tmp_path: Path, request: dict):
    return SimpleNamespace(
        task=SimpleNamespace(task_id="migrate_1", payload_ref="request.json"),
        artifacts=Artifacts(request),
        lease=SimpleNamespace(lease_token="lease"),
        repository=SimpleNamespace(heartbeat=lambda *_args, **_kwargs: None),
        save_checkpoint=lambda _value: None,
        cancel_requested=lambda: False,
    )


def test_handler_marks_the_task_failed_when_projects_failed(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("MC_MIGRATION_POSTGRES_DSN", "postgresql://unused")
    monkeypatch.setattr(
        legacy_migration_tasks, "migrate",
        lambda *_args, **_kwargs: {"ok": False, "failed": {"p1": "boom"}, "completed": 0},
    )
    context = _context(tmp_path, {"migration_task_id": "migration_1", "project_ids": ["p1"]})
    with pytest.raises(RuntimeError, match="failed projects: p1"):
        LegacyMigrationHandler(tmp_path).run(context)
    assert context.artifacts.writes[-1][0] == "progress.json"
    assert context.artifacts.writes[-1][1]["ok"] is False


def test_handler_releases_the_lock_after_a_failed_run(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("MC_MIGRATION_POSTGRES_DSN", "postgresql://unused")
    calls = {"count": 0}

    def fake_migrate(*_args, **_kwargs):
        calls["count"] += 1
        return {"ok": calls["count"] > 1, "failed": {} if calls["count"] > 1 else {"p1": "boom"}}

    monkeypatch.setattr(legacy_migration_tasks, "migrate", fake_migrate)
    handler = LegacyMigrationHandler(tmp_path)
    request = {"migration_task_id": "migration_1", "project_ids": ["p1"]}
    with pytest.raises(RuntimeError):
        handler.run(_context(tmp_path, request))
    result = handler.run(_context(tmp_path, request))
    assert result["ok"] is True


def test_handler_refuses_a_second_concurrent_migration(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("MC_MIGRATION_POSTGRES_DSN", "postgresql://unused")
    lock_path = tmp_path / "migration_center" / "migration.lock"
    lock_path.parent.mkdir(parents=True)
    lock = FileLock(str(lock_path))
    lock.acquire(timeout=0)
    try:
        with pytest.raises(ValueError, match="already running"):
            LegacyMigrationHandler(tmp_path).run(
                _context(tmp_path, {"migration_task_id": "migration_1", "project_ids": ["p1"]})
            )
    finally:
        lock.release()


def test_handler_seeds_the_resume_checkpoint_before_running(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("MC_MIGRATION_POSTGRES_DSN", "postgresql://unused")
    from platform_core.legacy_migration_center import (
        load_checkpoint, seed_resume_checkpoint,
    )
    seed_resume_checkpoint(tmp_path, "migration_old", {
        "task_id": "migration_old",
        "completed": {"p1": {"verified": True}},
        "failed": {"p2": "boom"},
    })
    seen = {}

    def fake_migrate(data_dir, *, dsn, task_id, project_ids=None, on_progress=None,
                     should_cancel=None):
        seen["state"] = load_checkpoint(data_dir, task_id)
        return {"ok": True, "failed": {}}

    monkeypatch.setattr(legacy_migration_tasks, "migrate", fake_migrate)
    result = LegacyMigrationHandler(tmp_path).run(_context(tmp_path, {
        "migration_task_id": "migration_new",
        "project_ids": [],
        "resume_from": {"task_id": "migrate_old", "migration_task_id": "migration_old"},
    }))
    assert result["ok"] is True
    assert seen["state"]["completed"] == {"p1": {"verified": True}}
    assert seen["state"]["failed"] == {}


def test_handler_refuses_a_resume_without_a_checkpoint(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("MC_MIGRATION_POSTGRES_DSN", "postgresql://unused")
    with pytest.raises(ValueError, match="resume checkpoint is missing"):
        LegacyMigrationHandler(tmp_path).run(_context(tmp_path, {
            "migration_task_id": "migration_new",
            "project_ids": [],
            "resume_from": {"migration_task_id": "migration_missing"},
        }))
