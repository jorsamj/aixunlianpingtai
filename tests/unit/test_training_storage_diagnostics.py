from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from dataclasses import replace
from pathlib import Path

import pytest

from platform_core import training_storage_diagnostics as storage_diagnostics
from platform_core import training_workspace_lifecycle as workspace_lifecycle
from platform_core.algorithms import list_algorithms
from platform_core.task_runtime import (
    ArtifactStore,
    TaskKind,
    TaskRecord,
    TaskRepository,
    TaskStatus,
)
from platform_core.training_bundle_cache import CACHE_SCHEMA_VERSION, CACHE_TTL_SECONDS_ENV, TrainingBundleCache
from platform_core.training_storage_diagnostics import training_storage_diagnostics
from platform_core.training_workspace_lifecycle import mark_training_workspace


def _storage(tmp_path):
    data = tmp_path / "data"
    (data / "projects" / "p").mkdir(parents=True)
    artifacts = ArtifactStore(data / "task_runtime" / "artifacts")
    repository = TaskRepository(data / "task_runtime" / "tasks.sqlite3")
    return data, repository, artifacts


def _create_task(repository, artifacts, *, task_id, status, snapshot_id, workspace_exists=True):
    created = TaskRecord.new(
        task_id, "p", TaskKind.TRAINING, "payload.json", f"training:{task_id}",
    )
    task = replace(
        created,
        status=status,
        attempt=1,
        finished_at="2026-11-24T00:00:00+00:00"
        if status in {
            TaskStatus.SUCCEEDED, TaskStatus.FAILED, TaskStatus.CANCELLED,
        } else None,
    )
    repository.create(task)
    snapshot = {"snapshot_id": snapshot_id, "dataset_revision_id": "b" * 64}
    artifacts.atomic_write_json(task_id, "payload.json", {
        "target": "local", "input_freeze_id": "f", "snapshot_id": snapshot_id,
    })
    artifacts.atomic_write_json(task_id, "snapshot.json", snapshot)
    mark_training_workspace(artifacts, task, snapshot, "f")
    image = artifacts.artifact_path(task_id, "work/bundle/dataset/images/train/x.jpg")
    if workspace_exists:
        image.parent.mkdir(parents=True)
        image.write_bytes(b"task-owned-copy")
        artifacts.atomic_write_json(task_id, "work/bundle/manifest.json", {
            **snapshot, "splits": {},
        })
    checkpoint = artifacts.artifact_path(task_id, "checkpoints/last.pt")
    checkpoint.parent.mkdir(parents=True)
    checkpoint.write_bytes(b"checkpoint-bytes")
    artifacts.atomic_write_json(task_id, "failure.json", {
        "task_id": task_id, "project_id": "p", "recoverable": False,
    })
    return image, checkpoint


def test_storage_diagnostics_is_read_only_and_classifies_tasks(tmp_path, monkeypatch):
    data, repository, artifacts = _storage(tmp_path)
    image, checkpoint = _create_task(
        repository, artifacts, task_id="terminal-task",
        status=TaskStatus.FAILED, snapshot_id="a" * 64,
    )
    _create_task(
        repository, artifacts, task_id="active-task",
        status=TaskStatus.RUNNING, snapshot_id="c" * 64,
    )

    connect = repository._connect
    connections = []

    def capture_connection():
        connection = connect()
        connections.append(connection)
        return connection

    monkeypatch.setattr(repository, "_connect", capture_connection)
    result = training_storage_diagnostics(data, "p", repository, artifacts)

    assert connections
    for connection in connections:
        with pytest.raises(sqlite3.ProgrammingError, match="closed database"):
            connection.execute("SELECT 1")

    assert result["schema_version"] == 1
    assert result["guarantees"]["read_only"] is True
    assert result["guarantees"]["deletion_performed"] is False
    assert result["guarantees"]["automatic_gc_enabled"] is False
    assert result["totals"]["task_count"] == 2
    tasks = {item["task_id"]: item for item in result["tasks"]}
    assert tasks["active-task"]["terminal"] is False
    assert tasks["active-task"]["classification"] == "protected"
    assert "TASK_NOT_TERMINAL" in tasks["active-task"]["blockers"]
    assert tasks["terminal-task"]["terminal"] is True
    assert tasks["terminal-task"]["classification"] in {"protected", "reclaimable", "unknown"}
    assert tasks["terminal-task"]["workspace_bytes"] > 0
    assert tasks["terminal-task"]["checkpoints"] == [{
        "name": "last.pt",
        "size_bytes": len(b"checkpoint-bytes"),
        "modified_at": tasks["terminal-task"]["checkpoints"][0]["modified_at"],
    }]
    # Both tasks own one checkpoint file of the same size.
    assert result["totals"]["checkpoint_bytes"] == 2 * len(b"checkpoint-bytes")
    assert result["cache_preview"]["dry_run"] is True
    # Nothing may be removed by a diagnostic call.
    assert image.is_file()
    assert checkpoint.is_file()
    assert artifacts.artifact_path("terminal-task", "work/bundle").is_dir()
    assert not TrainingBundleCache(data, "p").root.exists()


def test_storage_diagnostics_does_not_count_absent_training_copies(tmp_path):
    data, repository, artifacts = _storage(tmp_path)
    _create_task(repository, artifacts, task_id="already-clean", status=TaskStatus.FAILED,
                 snapshot_id="a" * 64, workspace_exists=False)
    _create_task(repository, artifacts, task_id="copy-present", status=TaskStatus.FAILED,
                 snapshot_id="b" * 64)

    result = training_storage_diagnostics(data, "p", repository, artifacts, include_cache_preview=False)
    by_id = {item["task_id"]: item for item in result["tasks"]}
    assert by_id["already-clean"]["workspace"]["workspace_presence"]["status"] == "absent"
    assert by_id["copy-present"]["workspace"]["workspace_presence"]["status"] == "present"
    assert by_id["copy-present"]["workspace"]["eligible"] is True
    assert result["totals"]["reclaimable_task_count"] == 1
    assert result["totals"]["workspace_reclaimable_bytes"] == by_id["copy-present"]["workspace_bytes"]


def test_storage_diagnostics_keeps_observed_bytes_when_shared_file_blocks_reclaim(tmp_path):
    data, repository, artifacts = _storage(tmp_path)
    image, checkpoint = _create_task(
        repository, artifacts, task_id="protected-copy", status=TaskStatus.FAILED,
        snapshot_id="a" * 64,
    )
    shared_file = image.with_name("shared.pt")
    os.link(checkpoint, shared_file)
    manifest = artifacts.artifact_path("protected-copy", "work/bundle/manifest.json")
    observed_bytes = image.stat().st_size + manifest.stat().st_size

    result = training_storage_diagnostics(data, "p", repository, artifacts, include_cache_preview=False)

    task = result["tasks"][0]
    assert task["classification"] == "protected"
    assert "UNSAFE_PATH" in task["blockers"]
    assert task["workspace"]["workspace_presence"]["status"] == "unknown"
    assert task["workspace"]["eligible"] is False
    assert task["workspace"]["bundle_scan"]["unsafe_entries"] == 1
    assert task["workspace_bytes"] == observed_bytes
    assert result["totals"]["workspace_protected_bytes"] == observed_bytes
    assert result["totals"]["workspace_reclaimable_bytes"] == 0
    assert shared_file.samefile(checkpoint)
    assert image.is_file()


def test_storage_cache_preview_excludes_snapshots_used_by_active_training(tmp_path, monkeypatch):
    data, repository, artifacts = _storage(tmp_path)
    monkeypatch.setenv(CACHE_TTL_SECONDS_ENV, "1")
    active_snapshot, idle_snapshot = "a" * 64, "b" * 64
    _create_task(repository, artifacts, task_id="active-task", status=TaskStatus.RUNNING,
                 snapshot_id=active_snapshot)
    cache = TrainingBundleCache(data, "p")
    for snapshot_id in (active_snapshot, idle_snapshot):
        entry = cache.root / snapshot_id
        entry.mkdir(parents=True)
        (entry / "cache.json").write_text(json.dumps({
            "schema_version": CACHE_SCHEMA_VERSION, "snapshot_id": snapshot_id, "bundle_bytes": 64,
        }), encoding="utf-8")
        (entry / "access.json").write_text('{"last_access_ns":1}', encoding="utf-8")

    preview = training_storage_diagnostics(data, "p", repository, artifacts)["cache_preview"]
    assert preview["would_evict_snapshot_ids"] == [idle_snapshot]
    assert preview["skipped_protected"] == 1
    assert preview["evicted_entries"] == 0
    assert (cache.root / active_snapshot).is_dir()
    assert (cache.root / idle_snapshot).is_dir()


def test_storage_cache_preview_reports_unavailable_protection(tmp_path, monkeypatch):
    data, repository, artifacts = _storage(tmp_path)

    def unavailable_protection(*_args):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(storage_diagnostics, "active_training_cache_protection", unavailable_protection)
    result = training_storage_diagnostics(data, "p", repository, artifacts)
    assert result["tasks"] == []
    assert result["cache_preview"] == {"error": "OperationalError: database is locked"}
    assert not TrainingBundleCache(data, "p").root.exists()


def test_storage_cache_preview_does_not_wait_for_the_project_cache_lock(tmp_path, monkeypatch):
    data, repository, artifacts = _storage(tmp_path)
    _create_task(repository, artifacts, task_id="ready", status=TaskStatus.FAILED, snapshot_id="a" * 64)
    cache = TrainingBundleCache(data, "p")
    held = cache._project_lock()
    original = TrainingBundleCache._project_lock
    attempted_timeouts = []

    def limit_test_wait(self, *, timeout=None):
        attempted_timeouts.append(timeout)
        lock = original(self)
        lock.timeout = 0
        return lock

    monkeypatch.setattr(TrainingBundleCache, "_project_lock", limit_test_wait)
    with held:
        result = training_storage_diagnostics(data, "p", repository, artifacts)

    assert attempted_timeouts == [0]
    assert result["cache_preview"] == {"error": "训练共享缓存正在维护，请稍后刷新"}
    assert result["tasks"][0]["task_id"] == "ready"
    assert result["totals"]["reclaimable_task_count"] == 1


def test_storage_diagnostics_bounds_directory_reads_before_workspace_verification(tmp_path, monkeypatch):
    data, repository, artifacts = _storage(tmp_path)
    _create_task(repository, artifacts, task_id="large-artifact-task", status=TaskStatus.SUCCEEDED,
                 snapshot_id="a" * 64, workspace_exists=False)
    task_root = artifacts.root / "large-artifact-task"
    for index in range(8):
        (task_root / f"empty-dir-{index}").mkdir()

    monkeypatch.setattr(storage_diagnostics, "MAX_TASK_ENTRIES", 8)

    def unexpected_verification(*_args, **_kwargs):
        pytest.fail("A truncated storage overview must stop before full workspace verification")

    monkeypatch.setattr(workspace_lifecycle.TrainingWorkspaceLifecycle, "inspect", unexpected_verification)
    result = training_storage_diagnostics(data, "p", repository, artifacts, include_cache_preview=False)
    item = result["tasks"][0]
    assert item["artifact_scan_truncated"] is True
    assert item["workspace"]["error"] == "WORKSPACE_SCAN_INCOMPLETE"
    assert item["workspace"]["bundle_scan"]["truncated"] is True
    assert item["classification"] == "unknown"
    assert result["totals"]["reclaimable_task_count"] == 0


def test_storage_diagnostics_limits_total_model_bytes_read_per_request(tmp_path, monkeypatch):
    data, repository, artifacts = _storage(tmp_path)
    versions = []
    for task_id, snapshot_id, model_bytes in (
        ("z-most-recent", "a" * 64, b"first"),
        ("y-over-budget", "b" * 64, b"large"),
        ("x-fits-remaining", "c" * 64, b"fit"),
    ):
        _create_task(repository, artifacts, task_id=task_id, status=TaskStatus.SUCCEEDED,
                     snapshot_id=snapshot_id)
        model = artifacts.artifact_path(task_id, "outputs/best.pt")
        model.parent.mkdir()
        model.write_bytes(model_bytes)
        verified_models = [{"ref": "outputs/best.pt", "size_bytes": len(model_bytes),
                            "sha256": hashlib.sha256(model_bytes).hexdigest()}]
        artifacts.atomic_write_json(task_id, "result.json", {
            "snapshot_id": snapshot_id, "verified_models": verified_models,
        })
        artifacts.atomic_write_json(task_id, "checkpoints/worker.json", {
            "stage": "committed", "result_ref": "result.json",
        })
        versions.append({"id": task_id, "task_id": task_id, "training_status": "SUCCEEDED",
                         "artifact_verified": True, "snapshot_id": snapshot_id,
                         "verified_models": verified_models})
    catalog = data / "projects/p/algorithms.json"
    catalog.write_text(json.dumps([{"id": "a", "name": "a", "versions": versions}]), encoding="utf-8")
    list_algorithms(catalog)
    monkeypatch.setattr(storage_diagnostics, "MAX_MODEL_EVIDENCE_BYTES", 8)
    original = workspace_lifecycle._sha
    hashed = []

    def record_hash(path, **kwargs):
        hashed.append(path.parent.parent.name)
        return original(path, **kwargs)

    monkeypatch.setattr(workspace_lifecycle, "_sha", record_hash)
    result = training_storage_diagnostics(data, "p", repository, artifacts, include_cache_preview=False)

    assert hashed == ["z-most-recent", "x-fits-remaining"]
    items = {item["task_id"]: item for item in result["tasks"]}
    assert items["y-over-budget"]["classification"] == "unknown"
    assert items["y-over-budget"]["workspace"]["error"] == "MODEL_EVIDENCE_READ_LIMIT"
    assert items["y-over-budget"]["workspace_bytes"] > 0
    assert result["totals"]["reclaimable_task_count"] == 2
    assert result["totals"]["workspace_unknown_bytes"] == items["y-over-budget"]["workspace_bytes"]
    assert workspace_lifecycle.TrainingWorkspaceLifecycle(data, repository, artifacts).inspect(
        "p", "y-over-budget",
    )["eligible"] is True
    assert hashed[-1] == "y-over-budget"


def test_bounded_model_digest_rejects_a_changed_file_length(tmp_path):
    model = tmp_path / "best.pt"
    model.write_bytes(b"model")

    for expected_size in (4, 6):
        with pytest.raises(OSError, match="model size changed"):
            workspace_lifecycle._sha(model, max_read_bytes=expected_size)


def test_storage_fallback_counts_detached_workspace_without_blocking_other_tasks(tmp_path, monkeypatch):
    data, repository, artifacts = _storage(tmp_path)
    _create_task(repository, artifacts, task_id="unverified", status=TaskStatus.FAILED, snapshot_id="a" * 64)
    _create_task(repository, artifacts, task_id="healthy", status=TaskStatus.FAILED, snapshot_id="b" * 64)
    detached = artifacts.artifact_path("unverified", "work/.bundle-reclaim/image.jpg")
    detached.parent.mkdir()
    detached.write_bytes(b"awaiting-reclaim")
    work_dir = detached.parent.parent
    expected_bytes = sum(file.stat().st_size for file in work_dir.rglob("*") if file.is_file())
    inspect = workspace_lifecycle.TrainingWorkspaceLifecycle.inspect

    def inspect_once(service, project_id, task_id, **kwargs):
        if task_id == "unverified":
            raise OSError("workspace verification interrupted")
        return inspect(service, project_id, task_id, **kwargs)

    monkeypatch.setattr(workspace_lifecycle.TrainingWorkspaceLifecycle, "inspect", inspect_once)
    result = training_storage_diagnostics(data, "p", repository, artifacts, include_cache_preview=False)
    items = {item["task_id"]: item for item in result["tasks"]}
    assert items["unverified"]["classification"] == "unknown"
    assert items["unverified"]["workspace_bytes"] == expected_bytes
    assert items["unverified"]["workspace"]["bundle_scan"]["files"] == 3
    assert items["healthy"]["classification"] == "reclaimable"
    assert detached.exists()


def test_storage_overview_keeps_other_tasks_when_a_workspace_marker_is_malformed(tmp_path):
    data, repository, artifacts = _storage(tmp_path)
    _create_task(repository, artifacts, task_id="broken-marker", status=TaskStatus.FAILED, snapshot_id="a" * 64)
    _create_task(repository, artifacts, task_id="healthy", status=TaskStatus.FAILED, snapshot_id="b" * 64)
    artifacts.atomic_write_json("broken-marker", "workspace-lifecycle.json", [])

    result = training_storage_diagnostics(data, "p", repository, artifacts, include_cache_preview=False)
    items = {item["task_id"]: item for item in result["tasks"]}
    assert items["broken-marker"]["classification"] == "unknown"
    assert items["broken-marker"]["workspace"]["bundle_scan"]["truncated"] is False
    assert items["healthy"]["classification"] == "reclaimable"
    assert result["totals"]["reclaimable_task_count"] == 1


def test_storage_diagnostics_respects_limit_and_is_idempotent(tmp_path):
    data, repository, artifacts = _storage(tmp_path)
    for index in range(3):
        _create_task(
            repository, artifacts, task_id=f"task-{index}",
            status=TaskStatus.SUCCEEDED, snapshot_id=f"{index}" * 64,
        )

    first = training_storage_diagnostics(
        data, "p", repository, artifacts, limit=2, include_cache_preview=False,
    )
    assert len(first["tasks"]) == 2
    assert first["limit"] == 2
    assert first["cache_preview"] is None
    before = json.dumps(first["totals"], sort_keys=True)
    second = training_storage_diagnostics(
        data, "p", repository, artifacts, limit=2, include_cache_preview=False,
    )
    assert json.dumps(second["totals"], sort_keys=True) == before
