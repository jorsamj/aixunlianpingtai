import hashlib
import errno
import json
import sqlite3
import threading
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from platform_core.task_runtime import ArtifactStore, TaskKind, TaskRecord, TaskRepository, TaskStatus
from platform_core.training_workspace_lifecycle import TrainingWorkspaceLifecycle, mark_training_workspace


def test_maintenance_repairs_missing_deterministic_training_prepare_child(tmp_path):
    data_dir = tmp_path / "data"
    repo = TaskRepository(data_dir / "task_runtime" / "tasks.sqlite3")
    artifacts = ArtifactStore(data_dir / "task_runtime" / "artifacts")
    old = (datetime.now(timezone.utc) - timedelta(minutes=3)).isoformat()
    parent = replace(TaskRecord.new(
        "train_aaaaaaaaaaaaaaaa", "project-p", TaskKind.TRAINING,
        "payload.json", "training:auto", required_capabilities=("training.input.ready",),
    ), stage="training_input_pending", created_at=old)
    repo.create(parent)
    artifacts.atomic_write_json(parent.task_id, "payload.json", {
        "training_prepare_task_id": f"trainprep_{parent.task_id}",
        "training_input_state": "PREPARING", "project_id": parent.project_id,
    })
    TrainingWorkspaceLifecycle(data_dir, repo, artifacts).maintain()
    child = repo.get(f"trainprep_{parent.task_id}")
    assert child is not None
    assert child.kind is TaskKind.TRAINING_PREPARE
    assert child.required_capabilities == ("training.prepare",)
    assert repo.get(parent.task_id).status is TaskStatus.QUEUED


def test_maintenance_settles_terminal_prepare_child_without_reopening_parent(tmp_path):
    data_dir = tmp_path / "data"
    repo = TaskRepository(data_dir / "task_runtime" / "tasks.sqlite3")
    artifacts = ArtifactStore(data_dir / "task_runtime" / "artifacts")
    parent = replace(TaskRecord.new(
        "train_bbbbbbbbbbbbbbbb", "project-p", TaskKind.TRAINING,
        "payload.json", "training:auto", required_capabilities=("training.input.ready",),
    ), stage="training_input_pending")
    repo.create(parent)
    child = TaskRecord.new(
        f"trainprep_{parent.task_id}", parent.project_id,
        TaskKind.TRAINING_PREPARE, "payload.json", "training-prepare:project-p",
    )
    repo.create(child)
    repo.request_cancel(child.task_id)
    service = TrainingWorkspaceLifecycle(data_dir, repo, artifacts)
    service.maintain()
    assert repo.get(parent.task_id).status is TaskStatus.CANCELLED
    assert repo.settle_stranded_training_preparations() == 0


@pytest.mark.parametrize("source", ["sample_outcomes", "sample_evidence"])
def test_cleanup_retains_diagnostic_samples_outside_top_errors(tmp_path, source):
    service, repo, artifacts, original = workspace(tmp_path)
    image = artifacts.artifact_path("t", "work/bundle/dataset/images/train/x.jpg")
    digest = hashlib.sha256(image.read_bytes()).hexdigest()
    snapshot = artifacts.read_json("t", "snapshot.json")
    artifacts.atomic_write_json("t", "work/bundle/manifest.json", {**snapshot, "splits": {
        "test": [{"image_id": "x", "image_ref": "dataset/images/train/x.jpg", "content_sha256": digest}]}})
    artifacts.atomic_write_json("t", "result.json", {"training_report": {"test_result": {
        source: [{"image_id": "x", "image": "x.jpg", "image_content_sha256": digest, "fn_count": 1}]}}})
    service.cleanup("p", "t", actor="test")
    assert artifacts.artifact_path("t", "evidence/bundle/dataset/images/train/x.jpg").read_bytes() == b"task-owned-copy"
    assert original.read_bytes() == b"original"


def test_archive_rejects_explicit_id_even_when_filename_matches(tmp_path):
    service, repo, artifacts, _ = workspace(tmp_path)
    image = artifacts.artifact_path("t", "work/bundle/dataset/images/train/x.jpg")
    snapshot = artifacts.read_json("t", "snapshot.json")
    artifacts.atomic_write_json("t", "work/bundle/manifest.json", {**snapshot, "splits": {"test": [
        {"image_id": "x", "image_ref": "dataset/images/train/x.jpg",
         "content_sha256": hashlib.sha256(image.read_bytes()).hexdigest()}]}})
    artifacts.atomic_write_json("t", "result.json", {"training_report": {"test_result": {
        "error_samples": [{"image_id": "foreign", "image": "x.jpg"}]}}})
    with pytest.raises(RuntimeError, match="REPORT_IMAGE_IDENTITY_UNVERIFIED"):
        service.cleanup("p", "t", actor="test")
    assert image.exists()


def test_automatic_maintenance_records_recovery_blocker(tmp_path):
    service, _, artifacts, _ = workspace(tmp_path)
    artifacts.atomic_write_json("t", "failure.json", {"recoverable": True})
    service.maintain()
    receipt = artifacts.read_json("t", "workspace-cleanup.json")
    assert receipt["status"] == "blocked"
    assert "RECOVERY_DEPENDENCY" in receipt["blockers"]


def test_automatic_archival_failure_is_visible_and_retries(tmp_path, monkeypatch):
    service, _, artifacts, _ = workspace(tmp_path)
    archive = service._archive_evidence
    monkeypatch.setattr(service, '_archive_evidence', lambda *args: (_ for _ in ()).throw(
        OSError(errno.EIO, 'simulated transient disk error')))
    assert service.maintain()['deleted'] == 0
    receipt = artifacts.read_json('t', 'workspace-cleanup.json')
    assert receipt['status'] == 'retryable'
    assert receipt['blockers'] == ['ARCHIVE_IO_FAILURE']
    assert artifacts.artifact_path('t', 'work/bundle').exists()
    monkeypatch.setattr(service, '_archive_evidence', archive)
    receipt['next_retry_epoch'] = 0  # Simulate expiry of the bounded cooldown.
    artifacts.atomic_write_json('t', 'workspace-cleanup.json', receipt)
    service.maintain()  # reset bounded cursor
    assert service.maintain()['deleted'] == 1


def test_diagnostic_retry_receipt_without_scope_is_not_new_already_clean_evidence(tmp_path):
    service, _, artifacts, _ = workspace(tmp_path)
    service._record_maintenance_wait('t', 'retryable', ['REPORT_IMAGE_HASH_MISMATCH'])
    service._delete_detached(artifacts.artifact_path('t', 'work/bundle'))
    before = artifacts.artifact_path('t', 'workspace-cleanup.json').read_bytes()
    with pytest.raises(RuntimeError, match='CLEANUP_RECEIPT_UNVERIFIED'):
        service.cleanup('p', 't', actor='test')
    assert artifacts.artifact_path('t', 'workspace-cleanup.json').read_bytes() == before


def test_true_first_cleanup_with_no_receipt_and_both_paths_absent_registers_current_already_clean(tmp_path):
    import shutil
    service, repository, artifacts, _, _ = successful_workspace(tmp_path)
    shutil.rmtree(artifacts.artifact_path("t", "work/bundle"))
    assert not artifacts.artifact_path("t", "work/.bundle-reclaim").exists()
    assert not artifacts.artifact_path("t", "workspace-cleanup.json").exists()
    result = service.cleanup("p", "t", actor="first-operator")
    assert result["status"] == "already_clean" and result["deleted_logical_bytes"] == 0
    stored = artifacts.read_json("t", "workspace-cleanup.json")
    assert stored["status"] == "already_clean" and stored["attempt"] == 1
    assert stored["snapshot_id"] == "a" * 64 and stored["actor"] == "first-operator"
    assert stored["deleted_logical_bytes"] == 0
    actor = {"actor_id": "logged-in-user"}
    app, client = _version_workspace_client(service, repository, artifacts, actor)
    with client:
        known = client.get("/api/v62/projects/p/training-tasks/algorithms/a/versions/v/workspace").json()["known_result"]
        assert known["status"] == "already_clean" and known["attempt"] == 1
        assert known["snapshot_id"] == "a" * 64



def workspace(tmp_path, status=TaskStatus.FAILED):
    data = tmp_path / "data"
    project = data / "projects" / "p"
    project.mkdir(parents=True)
    artifacts = ArtifactStore(data / "task_runtime" / "artifacts")
    repository = TaskRepository(data / "task_runtime" / "tasks.sqlite3")
    task = replace(TaskRecord.new("t", "p", TaskKind.TRAINING, "payload.json", "training:cpu"),
                   status=status, attempt=1, finished_at="2026-10-23T00:00:00+00:00")
    repository.create(task)
    snapshot = {"snapshot_id": "a" * 64, "dataset_revision_id": "b" * 64}
    artifacts.atomic_write_json("t", "snapshot.json", snapshot)
    artifacts.atomic_write_json("t", "payload.json", {"target": "local", "input_freeze_id": "f"})
    mark_training_workspace(artifacts, task, snapshot, "f")
    image = artifacts.artifact_path("t", "work/bundle/dataset/images/train/x.jpg")
    image.parent.mkdir(parents=True)
    image.write_bytes(b"task-owned-copy")
    original = project / "original.jpg"
    original.write_bytes(b"original")
    artifacts.atomic_write_json("t", "work/bundle/manifest.json", {**snapshot, "splits": {}})
    artifacts.atomic_write_json("t", "failure.json", {"task_id": "t", "project_id": "p", "recoverable": False})
    return TrainingWorkspaceLifecycle(data, repository, artifacts), repository, artifacts, original


def successful_workspace(tmp_path):
    service, repo, artifacts, original = workspace(tmp_path, TaskStatus.SUCCEEDED)
    snapshot = artifacts.read_json("t", "snapshot.json")
    model = artifacts.artifact_path("t", "outputs/best.pt")
    model.parent.mkdir()
    model.write_bytes(b"verified-model")
    models = [{"ref": "outputs/best.pt", "sha256": hashlib.sha256(model.read_bytes()).hexdigest(),
               "size_bytes": model.stat().st_size}]
    artifacts.atomic_write_json("t", "result.json", {**snapshot, "verified_models": models,
        "training_report": {"test_result": {"error_samples": []}}})
    artifacts.atomic_write_json("t", "checkpoints/worker.json",
                                {"stage": "committed", "result_ref": "result.json"})
    catalog = service.data_dir / "projects/p/algorithms.json"
    catalog.write_text(json.dumps([{"id": "a", "name": "a", "versions": [{
        "id": "v", "task_id": "t", "training_status": "SUCCEEDED",
        "artifact_verified": True, "snapshot_id": snapshot["snapshot_id"],
        "verified_models": models}]}]), encoding="utf-8")
    from platform_core.algorithms import list_algorithms
    list_algorithms(catalog)
    return service, repo, artifacts, original, model


def test_unrelated_project_wal_write_during_archive_does_not_reject_cleanup(tmp_path, monkeypatch):
    service, _, artifacts, _, model = successful_workspace(tmp_path)
    archive = service._archive_evidence
    def with_unrelated_write(task, bundle):
        archive(task, bundle)
        db = service.data_dir / "projects/p/algorithms.sqlite3"
        with sqlite3.connect(db) as connection:
            connection.execute("CREATE TABLE IF NOT EXISTS unrelated_probe (id INTEGER)")
            connection.execute("INSERT INTO unrelated_probe VALUES (1)")
    monkeypatch.setattr(service, "_archive_evidence", with_unrelated_write)
    assert service.cleanup("p", "t", actor="manual-test")["status"] == "deleted"
    assert model.read_bytes() == b"verified-model"
    assert artifacts.artifact_path("t", "evidence/archive-proof.json").is_file()


def test_current_training_version_changed_during_archive_remains_protected(tmp_path, monkeypatch):
    service, _, artifacts, _, _ = successful_workspace(tmp_path)
    archive = service._archive_evidence
    def revoke_version(task, bundle):
        archive(task, bundle)
        db = service.data_dir / "projects/p/algorithms.sqlite3"
        with sqlite3.connect(db) as connection:
            connection.execute("UPDATE algorithm_versions SET artifact_verified=0 WHERE training_job_id='t'")
    monkeypatch.setattr(service, "_archive_evidence", revoke_version)
    with pytest.raises(RuntimeError, match="MODEL_VERSION_CHANGED"):
        service.cleanup("p", "t", actor="manual-test")
    assert artifacts.artifact_path("t", "work/bundle").is_dir()


def test_stale_final_gate_reuses_previously_verified_archive(tmp_path, monkeypatch):
    service, _, artifacts, _ = workspace(tmp_path)
    old_failure = artifacts.read_json("t", "failure.json")
    archive = service._archive_evidence
    def stale_once(task, bundle):
        archive(task, bundle)
        artifacts.atomic_write_json("t", "failure.json", {"recoverable": True})
    monkeypatch.setattr(service, "_archive_evidence", stale_once)
    with pytest.raises(RuntimeError, match="WORKSPACE_PREVIEW_STALE"):
        service.cleanup("p", "t", actor="manual-test")
    artifacts.atomic_write_json("t", "failure.json", old_failure)
    monkeypatch.setattr(service, "_archive_evidence", archive)
    copies = []
    from platform_core import training_workspace_lifecycle as module
    original_copy = module.shutil.copyfile
    def counted_copy(*args, **kwargs):
        copies.append(args)
        return original_copy(*args, **kwargs)
    monkeypatch.setattr(module.shutil, "copyfile", counted_copy)
    assert service.cleanup("p", "t", actor="manual-test")["status"] == "deleted"
    assert copies == []


def test_interrupted_partial_archive_reuses_verified_files_on_retry(tmp_path, monkeypatch):
    service, _, artifacts, _ = workspace(tmp_path)
    yaml = artifacts.artifact_path("t", "work/bundle/dataset/data.yaml")
    yaml.parent.mkdir(parents=True, exist_ok=True)
    yaml.write_text("names: []\n", encoding="utf-8")
    from platform_core import training_workspace_lifecycle as module
    original_copy = module.shutil.copyfile
    count = 0
    def interrupted_copy(*args, **kwargs):
        nonlocal count
        count += 1
        if count == 2:
            raise OSError(errno.EIO, "simulated interruption")
        return original_copy(*args, **kwargs)
    monkeypatch.setattr(module.shutil, "copyfile", interrupted_copy)
    with pytest.raises(OSError):
        service.cleanup("p", "t", actor="manual-test")
    assert artifacts.artifact_path("t", "work/bundle").exists()
    assert not artifacts.artifact_path("t", "evidence/archive-proof.json").exists()
    monkeypatch.setattr(module.shutil, "copyfile", original_copy)
    replay = []
    def count_retry(*args, **kwargs):
        replay.append(args)
        return original_copy(*args, **kwargs)
    monkeypatch.setattr(module.shutil, "copyfile", count_retry)
    assert service.cleanup("p", "t", actor="manual-test")["status"] == "deleted"
    assert len(replay) == count - 1  # The first proven target was reused.


def test_existing_complete_archive_detects_source_change(tmp_path, monkeypatch):
    service, _, artifacts, _ = workspace(tmp_path)
    archive = service._archive_evidence
    def mutate_after_archive(task, bundle):
        archive(task, bundle)
        (bundle / "manifest.json").write_text('{"tampered":true}', encoding="utf-8")
    monkeypatch.setattr(service, "_archive_evidence", mutate_after_archive)
    with pytest.raises(RuntimeError, match="WORKSPACE_PREVIEW_STALE"):
        service.cleanup("p", "t", actor="manual-test")
    assert artifacts.artifact_path("t", "work/bundle").exists()


def test_archive_disk_pressure_is_safe_and_diagnostic(tmp_path, monkeypatch):
    service, _, artifacts, _ = workspace(tmp_path)
    monkeypatch.setattr(service, "_require_archive_space", lambda *_: (_ for _ in ()).throw(
        RuntimeError("DISK_SPACE_INSUFFICIENT")))
    with pytest.raises(RuntimeError, match="DISK_SPACE_INSUFFICIENT"):
        service.cleanup("p", "t", actor="manual-test")
    assert artifacts.artifact_path("t", "work/bundle").exists()
    receipt = artifacts.read_json("t", "workspace-cleanup.json")
    assert receipt["blockers"] == ["DISK_SPACE_INSUFFICIENT"]
    assert receipt["stage"] == "archive" and receipt["diagnostic_id"]


def test_archive_space_invalid_config_fails_closed(tmp_path, monkeypatch):
    service, _, artifacts, _ = workspace(tmp_path)
    monkeypatch.setenv("CHANG_LIAN_ARCHIVE_MIN_FREE_BYTES", "bad-value")
    with pytest.raises(RuntimeError, match="DISK_SPACE_INSUFFICIENT"):
        service.cleanup("p", "t", actor="manual-test")
    assert artifacts.artifact_path("t", "work/bundle").is_dir()


def test_archive_space_uses_cross_platform_disk_usage(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from platform_core import training_workspace_lifecycle as module
    checked = []
    monkeypatch.setenv("CHANG_LIAN_ARCHIVE_MIN_FREE_BYTES", "100")
    monkeypatch.setattr(module.shutil, "disk_usage", lambda path:
                        (checked.append(Path(path)), SimpleNamespace(free=150))[1])
    module.TrainingWorkspaceLifecycle._require_archive_space(tmp_path, 50)
    with pytest.raises(RuntimeError, match="DISK_SPACE_INSUFFICIENT"):
        module.TrainingWorkspaceLifecycle._require_archive_space(tmp_path, 51)
    assert checked == [tmp_path, tmp_path]


def test_two_maintenance_workers_archive_once_and_report_reader_lock_stays_free(tmp_path, monkeypatch):
    service, repo, artifacts, _ = workspace(tmp_path)
    second = TrainingWorkspaceLifecycle(service.data_dir, repo, artifacts)
    entered, release = threading.Event(), threading.Event()
    original = service._archive_evidence
    def slow_archive(task, bundle):
        from filelock import FileLock
        # A report image reader is not blocked by the long archive phase.
        with FileLock(str(artifacts.root / "t/workspace-access.lock"), timeout=0):
            pass
        entered.set()
        assert release.wait(5)
        original(task, bundle)
    monkeypatch.setattr(service, "_archive_evidence", slow_archive)
    results = []
    thread = threading.Thread(target=lambda: results.append(service.maintain()))
    thread.start()
    assert entered.wait(5)
    assert second.maintain()["deleted"] == 0
    release.set()
    thread.join(5)
    assert not thread.is_alive()
    assert results[0]["deleted"] == 1
    assert not artifacts.artifact_path("t", "work/bundle").exists()


def test_failed_cleanup_is_scoped_idempotent_and_preserves_formal_evidence(tmp_path):
    service, repo, artifacts, original = workspace(tmp_path)
    artifacts.atomic_write_json("t", "checkpoints/worker.json", {"stage": "snapshot_ready"})
    artifacts.atomic_write_json("t", "outputs/model.json", {"retain": True})
    assert service.inspect("p", "t")["eligible"] is True
    first = service.cleanup("p", "t", actor="test-user")
    assert first["status"] == "deleted"
    assert first["deleted_logical_bytes"] > 0
    assert not artifacts.artifact_path("t", "work/bundle").exists()
    assert original.read_bytes() == b"original"
    for ref in ("snapshot.json", "failure.json", "checkpoints/worker.json", "outputs/model.json"):
        assert artifacts.artifact_path("t", ref).is_file()
    assert artifacts.artifact_path("t", "evidence/bundle/manifest.json").is_file()
    assert service.cleanup("p", "t", actor="test-user")["status"] == "already_clean"
    assert repo.get("t").status is TaskStatus.FAILED


@pytest.mark.parametrize("condition,reason", [
    ("running", "TASK_ACTIVE"), ("recovery", "RECOVERY_DEPENDENCY"),
    ("checkpoint", "RECOVERY_DEPENDENCY"), ("legacy", "OWNERSHIP_UNVERIFIED"),
    ("consumer", "ACTIVE_CONSUMER"), ("identity", "OWNERSHIP_UNVERIFIED"),
    ("model_missing", "MODEL_EVIDENCE_UNVERIFIED"),
])
def test_cleanup_refuses_unsafe_dependencies(tmp_path, condition, reason):
    service, repo, artifacts, original = workspace(tmp_path,
        TaskStatus.RUNNING if condition == "running" else
        TaskStatus.SUCCEEDED if condition == "model_missing" else TaskStatus.FAILED)
    if condition == "recovery":
        artifacts.atomic_write_json("t", "failure.json", {"task_id": "t", "project_id": "p", "recoverable": True})
    elif condition == "checkpoint":
        checkpoint = service.data_dir / "projects/p/runs/train_t/weights/last.pt"
        checkpoint.parent.mkdir(parents=True)
        checkpoint.write_bytes(b"checkpoint")
    elif condition == "legacy":
        artifacts.artifact_path("t", "workspace-lifecycle.json").unlink()
    elif condition == "identity":
        artifacts.atomic_write_json("t", "snapshot.json", {"snapshot_id": "changed"})
    elif condition == "consumer":
        repo.create(replace(TaskRecord.new("eval", "p", TaskKind.DEPLOYMENT_TEST,
            "payload.json", "eval:cpu"), status=TaskStatus.RUNNING))
    before = artifacts.artifact_path("t", "work/bundle/dataset/images/train/x.jpg").read_bytes()
    assert reason in service.inspect("p", "t")["blockers"]
    with pytest.raises(RuntimeError, match=reason):
        service.cleanup("p", "t", actor="test-user")
    assert artifacts.artifact_path("t", "work/bundle/dataset/images/train/x.jpg").read_bytes() == before
    assert original.read_bytes() == b"original"


def test_wrong_project_is_rejected_before_any_cleanup(tmp_path):
    service, _, artifacts, _ = workspace(tmp_path)
    with pytest.raises(KeyError):
        service.cleanup("other", "t", actor="test-user")
    assert artifacts.artifact_path("t", "work/bundle").is_dir()


def test_workspace_history_is_readonly_bounded_and_project_scoped(tmp_path):
    service, repo, artifacts, original = workspace(tmp_path)
    repo.create(TaskRecord.new("foreign", "other", TaskKind.TRAINING, "payload.json", "training:gpu"))
    before = {str(path): path.read_bytes() for path in artifacts.root.rglob("*") if path.is_file()}
    result = service.history_page("p", limit=1)
    assert len(result["items"]) == 1
    assert result["items"][0]["task_id"] == "t"
    assert result["items"][0]["temporary_logical_bytes"] > 0
    assert result["dry_run"] is True
    assert service.history_page("p", after="t")["items"] == []
    assert before == {str(path): path.read_bytes() for path in artifacts.root.rglob("*") if path.is_file()}
    assert original.read_bytes() == b"original"


def test_delete_interruption_can_retry_without_retouching_originals(tmp_path, monkeypatch):
    service, _, artifacts, original = workspace(tmp_path)
    delete = service._delete_detached
    monkeypatch.setattr(service, "_delete_detached", lambda _path: (_ for _ in ()).throw(OSError("busy")))
    with pytest.raises(OSError, match="busy"):
        service.cleanup("p", "t", actor="test-user")
    assert artifacts.artifact_path("t", "work/.bundle-reclaim").is_dir()
    assert artifacts.read_json("t", "workspace-cleanup.json")["status"] == "retryable"
    monkeypatch.setattr(service, "_delete_detached", delete)
    assert service.cleanup("p", "t", actor="test-user")["status"] == "deleted"
    assert original.read_bytes() == b"original"


def test_link_inside_bundle_never_follows_original(tmp_path):
    service, _, artifacts, original = workspace(tmp_path)
    link = artifacts.artifact_path("t", "work/bundle/original-link")
    try:
        link.symlink_to(original)
    except OSError:
        pytest.skip("host cannot create symlinks")
    assert "UNSAFE_PATH" in service.inspect("p", "t")["blockers"]
    with pytest.raises(RuntimeError, match="UNSAFE_PATH"):
        service.cleanup("p", "t", actor="test-user")
    assert original.read_bytes() == b"original"


def test_success_cleanup_requires_verified_archived_model_and_retains_error_image(tmp_path):
    service, repo, artifacts, original = workspace(tmp_path, TaskStatus.SUCCEEDED)
    image = artifacts.artifact_path("t", "work/bundle/dataset/images/train/x.jpg")
    member = {"image_id": "x", "image_ref": "dataset/images/train/x.jpg",
              "content_sha256": hashlib.sha256(image.read_bytes()).hexdigest()}
    snapshot = artifacts.read_json("t", "snapshot.json")
    artifacts.atomic_write_json("t", "work/bundle/manifest.json", {**snapshot, "splits": {"test": [member]}})
    model = artifacts.artifact_path("t", "outputs/best.pt")
    model.parent.mkdir()
    model.write_bytes(b"verified-model")
    artifacts.atomic_write_json("t", "result.json", {**snapshot,
        "verified_models": [{"ref": "outputs/best.pt", "sha256": hashlib.sha256(model.read_bytes()).hexdigest(),
                             "size_bytes": model.stat().st_size}],
        "training_report": {"test_result": {"error_samples": [{"image_id": "x", "image": "x.jpg"}]}}})
    artifacts.atomic_write_json("t", "checkpoints/worker.json", {"stage": "committed", "result_ref": "result.json"})
    (service.data_dir / "projects/p/algorithms.json").write_text(
        json.dumps([{"id": "a", "name": "a", "versions": [{"id": "v", "task_id": "t", "training_status": "SUCCEEDED", "artifact_verified": True,
            "snapshot_id": snapshot["snapshot_id"], "verified_models": artifacts.read_json("t", "result.json")["verified_models"]}]}]), encoding="utf-8")
    # The formal training commit, not lifecycle inspection, initializes the owner.
    from platform_core.algorithms import list_algorithms
    list_algorithms(service.data_dir / "projects/p/algorithms.json")
    assert service.inspect("p", "t")["eligible"] is True
    assert service.cleanup("p", "t", actor="test-user")["status"] == "deleted"
    assert artifacts.artifact_path("t", "evidence/bundle/dataset/images/train/x.jpg").read_bytes() == b"task-owned-copy"
    assert model.read_bytes() == b"verified-model"
    assert original.read_bytes() == b"original"


def test_live_process_blocks_even_terminal_record(tmp_path):
    import os
    service, repo, artifacts, _ = workspace(tmp_path)
    with repo._connect() as database:
        database.execute("UPDATE tasks SET process_pid=? WHERE task_id='t'", (os.getpid(),))
    assert "PROCESS_PRESENT" in service.inspect("p", "t")["blockers"]
    with pytest.raises(RuntimeError, match="PROCESS_PRESENT"):
        service.cleanup("p", "t", actor="test-user")
    assert artifacts.artifact_path("t", "work/bundle").is_dir()


def test_qualification_never_migrates_legacy_algorithm_catalog(tmp_path):
    service, _, artifacts, _ = workspace(tmp_path, TaskStatus.SUCCEEDED)
    project = service.data_dir / "projects/p"
    catalog = project / "algorithms.json"
    catalog.write_text('[{"id":"legacy","versions":[]}]', encoding="utf-8")
    # Even a plausible result cannot initialize SQL or promote old versions.
    snapshot = artifacts.read_json("t", "snapshot.json")
    model = artifacts.artifact_path("t", "outputs/best.pt")
    model.parent.mkdir()
    model.write_bytes(b"model")
    artifacts.atomic_write_json("t", "result.json", {**snapshot, "verified_models": [{
        "ref": "outputs/best.pt", "sha256": hashlib.sha256(b"model").hexdigest(), "size_bytes": 5}]})
    artifacts.atomic_write_json("t", "checkpoints/worker.json", {"stage": "committed", "result_ref": "result.json"})
    before = catalog.read_bytes()
    assert "MODEL_EVIDENCE_UNVERIFIED" in service.inspect("p", "t")["blockers"]
    assert catalog.read_bytes() == before
    assert not (project / "algorithms.sqlite3").exists()
    assert not (project / "algorithms.json.pre-sql-migration-backup").exists()


def test_report_stream_holds_workspace_lock_and_can_open_retained_bytes_after_cleanup(tmp_path):
    import asyncio
    from filelock import FileLock, Timeout
    from platform_core.training_workspace_http import TrainingEvidenceFileResponse
    service, _, artifacts, _ = workspace(tmp_path)
    bundle = artifacts.artifact_path("t", "work/bundle")
    image = bundle / "dataset/images/train/x.jpg"
    snapshot = artifacts.read_json("t", "snapshot.json")
    digest = hashlib.sha256(image.read_bytes()).hexdigest()
    artifacts.atomic_write_json("t", "work/bundle/manifest.json", {**snapshot, "splits": {"test": [{
        "image_id": "x", "image_ref": "dataset/images/train/x.jpg", "content_sha256": digest}]}})
    artifacts.atomic_write_json("t", "result.json", {"training_report": {"test_result": {
        "error_samples": [{"image_id": "x", "image": "x.jpg"}]}}})
    task_root = artifacts.root / "t"
    scope = {"type": "http", "method": "GET", "headers": [], "asgi": {"spec_version": "2.4"}}
    sent = []
    async def receive():
        return {"type": "http.request"}
    async def send(message):
        if message["type"] == "http.response.body":
            with pytest.raises(Timeout):
                with FileLock(str(task_root / "workspace-access.lock"), timeout=0):
                    pass
            sent.append(message.get("body", b""))
    def response():
        return TrainingEvidenceFileResponse(image, workspace_root=task_root, expected_sha256=digest)
    asyncio.run(response()(scope, receive, send))
    assert b"".join(sent) == b"task-owned-copy"
    # A response already created before GC can still deliver the same archived bytes.
    delayed = response()
    assert service.cleanup("p", "t", actor="test-user")["status"] == "deleted"
    sent.clear()
    asyncio.run(delayed(scope, receive, send))
    assert b"".join(sent) == b"task-owned-copy"
    with FileLock(str(task_root / "workspace-access.lock"), timeout=0):
        pass


def test_workspace_api_requires_actor_explicit_confirmation_and_current_preview(tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from platform_core.training_recovery_api import training_recovery_router
    service, repo, artifacts, original = workspace(tmp_path)
    app = FastAPI()
    actor = {"actor_id": "logged-in-user"}
    app.include_router(training_recovery_router(
        lambda project_id: {"id": project_id}, lambda: repo, lambda: artifacts,
        project_path_provider=lambda project_id: service.data_dir / "projects" / project_id,
        workspace_actor_provider=lambda _request, _project: actor,
    ))
    with TestClient(app) as client:
        url = "/api/v62/projects/p/training-tasks/t/workspace"
        preview = client.get(url)
        assert preview.status_code == 200
        truth = preview.json()["workspace"]
        assert truth["eligible"] is True
        assert client.post(url + "/cleanup", json={}).status_code == 422
        payload = {"confirm": "release_training_workspace", "attempt": truth["attempt"],
                   "snapshot_id": truth["snapshot_id"]}
        assert client.post(url + "/cleanup", json={**payload, "attempt": 2}).status_code == 409
        actor.clear()
        assert client.post(url + "/cleanup", json=payload).status_code == 401
        actor["actor_id"] = "logged-in-user"
        assert client.post(url.replace("/projects/p/", "/projects/other/") + "/cleanup", json=payload).status_code == 404
        result = client.post(url + "/cleanup", json=payload)
        assert result.status_code == 200, result.text
        assert result.json()["workspace"]["status"] == "deleted"
        assert client.post(url + "/cleanup", json=payload).json()["workspace"]["status"] == "already_clean"
    assert original.read_bytes() == b"original"
    assert repo.get("t").status is TaskStatus.FAILED
    assert artifacts.read_json("t", "workspace-cleanup.json")["actor"] == "logged-in-user"


def test_workspace_api_reports_archive_oserror_stage_without_private_paths(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from platform_core.training_recovery_api import training_recovery_router
    service, repo, artifacts, _ = workspace(tmp_path)
    def disk_error(*_):
        raise OSError(errno.ENOSPC, "private-path-must-not-leak")
    monkeypatch.setattr(TrainingWorkspaceLifecycle, "_archive_evidence", disk_error)
    app = FastAPI()
    app.include_router(training_recovery_router(
        lambda project_id: {"id": project_id}, lambda: repo, lambda: artifacts,
        project_path_provider=lambda project_id: service.data_dir / "projects" / project_id,
        workspace_actor_provider=lambda _request, _project: {"actor_id": "tester"},
    ))
    with TestClient(app) as client:
        url = "/api/v62/projects/p/training-tasks/t/workspace"
        preview = client.get(url).json()["workspace"]
        payload = {"confirm": "release_training_workspace", "attempt": preview["attempt"],
                   "snapshot_id": preview["snapshot_id"]}
        response = client.post(url + "/cleanup", json=payload)
        assert response.status_code == 503
        detail = response.json()["detail"]
        assert detail["code"] == "DISK_SPACE_INSUFFICIENT"
        assert detail["stage"] == "archive" and detail["diagnostic_id"]
        assert "private-path" not in response.text
        assert artifacts.artifact_path("t", "work/bundle").exists()


def test_workspace_api_distinguishes_retryable_stale_conflict_from_disk_503(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from platform_core.training_recovery_api import training_recovery_router
    service, repo, artifacts, _ = workspace(tmp_path)
    app = FastAPI()
    app.include_router(training_recovery_router(
        lambda project_id: {"id": project_id}, lambda: repo, lambda: artifacts,
        project_path_provider=lambda project_id: service.data_dir / "projects" / project_id,
        workspace_actor_provider=lambda _request, _project: {"actor_id": "tester"},
    ))
    with TestClient(app) as client:
        url = "/api/v62/projects/p/training-tasks/t/workspace"
        preview = client.get(url).json()["workspace"]
        payload = {"confirm": "release_training_workspace", "attempt": preview["attempt"],
                   "snapshot_id": preview["snapshot_id"]}
        stale = client.post(url + "/cleanup", json={**payload, "attempt": payload["attempt"] + 1})
        assert stale.status_code == 409
        assert stale.json()["detail"]["code"] == "WORKSPACE_PREVIEW_STALE"
        monkeypatch.setenv("CHANG_LIAN_ARCHIVE_MIN_FREE_BYTES", "not-an-integer")
        pressure = client.post(url + "/cleanup", json=payload)
        assert pressure.status_code == 503
        assert pressure.json()["detail"]["code"] == "DISK_SPACE_INSUFFICIENT"
        assert artifacts.artifact_path("t", "work/bundle").exists()


def test_independent_active_training_does_not_pin_task_bundle(tmp_path):
    service, repo, artifacts, original = workspace(tmp_path)
    repo.create(replace(TaskRecord.new("other", "p", TaskKind.TRAINING,
        "payload.json", "training:other"), status=TaskStatus.RUNNING))
    artifacts.atomic_write_json("other", "payload.json", {
        "target": "local", "input_freeze_id": "other-freeze", "input_freeze_ref": "input-freeze.json"})
    assert service.inspect("p", "t")["eligible"]
    assert service.cleanup("p", "t", actor="maintenance")["status"] == "deleted"
    assert original.exists()


def test_queued_explicit_bundle_consumer_blocks_cleanup(tmp_path):
    service, repo, artifacts, _ = workspace(tmp_path)
    repo.create(TaskRecord.new("other", "p", TaskKind.TRAINING_PREPARE, "payload.json", "prepare"))
    artifacts.atomic_write_json("other", "payload.json", {"training_task_id": "t"})
    assert "ACTIVE_CONSUMER" in service.inspect("p", "t")["blockers"]


def test_maintenance_rotates_bounded_batches_and_restarts_from_task_truth(tmp_path):
    service, repo, artifacts, original = workspace(tmp_path)
    # A protected old entry must not starve later eligible entries.
    repo.create(replace(TaskRecord.new("a", "p", TaskKind.TRAINING, "payload.json", "training:a"),
                       status=TaskStatus.FAILED, finished_at="2026-10-22T00:00:00+00:00"))
    first = service.maintain(limit=1)
    second = service.maintain(limit=1)
    assert first["examined"] == second["examined"] == 1
    assert not artifacts.artifact_path("t", "work/bundle").exists()
    assert original.exists()
    restarted = TrainingWorkspaceLifecycle(service.data_dir, repo, artifacts)
    assert restarted.maintain(limit=10)["deleted"] == 0


def test_evidence_archival_does_not_hold_task_database_write_lock(tmp_path, monkeypatch):
    service, repo, artifacts, _ = workspace(tmp_path)
    archive = service._archive_evidence
    def checked(task, bundle):
        with repo._connect() as connection:
            connection.execute("PRAGMA busy_timeout=1")
            connection.execute("BEGIN IMMEDIATE")
            connection.rollback()
        archive(task, bundle)
    monkeypatch.setattr(service, "_archive_evidence", checked)
    assert service.cleanup("p", "t", actor="maintenance")["status"] == "deleted"


def test_scheduler_maintenance_starts_on_restart_and_never_blocks_claim(tmp_path):
    import threading
    from platform_core.task_runtime import Scheduler
    service, repo, artifacts, _ = workspace(tmp_path)
    started, claimed, completed, stop = (threading.Event() for _ in range(4))
    def maintenance():
        started.set()
        assert claimed.wait(2), "maintenance blocked original claim loop"
        completed.set()
    scheduler = Scheduler(repo, artifacts, "worker", {}, set(), maintenance=maintenance)
    def run_once():
        assert started.wait(2)
        claimed.set()
        stop.set()
        return False
    scheduler.run_once = run_once
    scheduler.serve_forever(stop)
    assert completed.wait(2)


def test_unknown_terminal_process_identity_is_not_reclaimed(tmp_path):
    service, repo, artifacts, _ = workspace(tmp_path)
    with repo._connect() as connection:
        connection.execute("UPDATE tasks SET process_pid=2147483000 WHERE task_id='t'")
    assert "PROCESS_IDENTITY_UNVERIFIED" in service.inspect("p", "t")["blockers"]
    assert service.maintain()["deleted"] == 0
    assert artifacts.artifact_path("t", "work/bundle").exists()


def test_changed_recovery_evidence_during_archival_prevents_detach(tmp_path, monkeypatch):
    service, repo, artifacts, _ = workspace(tmp_path)
    archive = service._archive_evidence
    def changed(task, bundle):
        archive(task, bundle)
        artifacts.atomic_write_json("t", "failure.json", {"recoverable": True})
    monkeypatch.setattr(service, "_archive_evidence", changed)
    with pytest.raises(RuntimeError, match="WORKSPACE_PREVIEW_STALE"):
        service.cleanup("p", "t", actor="maintenance")
    assert artifacts.artifact_path("t", "work/bundle").exists()


def _version_workspace_client(service, repository, artifacts, actor_state):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from platform_core.training_recovery_api import training_recovery_router

    app = FastAPI()
    app.include_router(training_recovery_router(
        lambda project_id: {"id": project_id}, lambda: repository, lambda: artifacts,
        project_path_provider=lambda project_id: service.data_dir / "projects" / project_id,
        workspace_actor_provider=lambda _request, _project: actor_state,
    ))
    return app, TestClient(app)


def test_version_workspace_preview_and_cleanup_prove_training_identity_and_read_back(tmp_path):
    service, repository, artifacts, original, model = successful_workspace(tmp_path)
    actor = {"actor_id": "logged-in-user"}
    app, client = _version_workspace_client(service, repository, artifacts, actor)
    url = "/api/v62/projects/p/training-tasks/algorithms/a/versions/v/workspace"
    with client:
        preview = client.get(url)
        assert preview.status_code == 200, preview.text
        data = preview.json()
        assert data["project_id"] == "p" and data["algorithm_id"] == "a" and data["version_id"] == "v"
        assert data["task_id"] == "t" and data["attempt"] == 1 and data["snapshot_id"] == "a" * 64
        assert data["eligible"] is True and data["blockers"] == []
        assert data["temporary_logical_bytes"] > 0
        assert data["known_result"] is None
        assert data["workspace"]["eligible"] is True
        assert not artifacts.artifact_path("t", "workspace-cleanup.json").exists()
        assert client.get(url.replace("/projects/p/", "/projects/other/")).status_code == 404
        assert client.get(url.replace("/algorithms/a/", "/algorithms/missing/")).status_code == 404
        assert client.get(url.replace("/versions/v/", "/versions/missing/")).status_code == 404
        actor.clear()
        assert client.get(url).status_code == 401
        actor["actor_id"] = "logged-in-user"
        payload = {"confirm": "release_training_workspace", "attempt": data["attempt"], "snapshot_id": data["snapshot_id"]}
        assert client.post(url + "/cleanup", json={}).status_code == 422
        assert client.post(url + "/cleanup", json={**payload, "attempt": 2}).status_code == 409
        assert client.post(url + "/cleanup", json={**payload, "snapshot_id": "b" * 64}).status_code == 409
        assert artifacts.artifact_path("t", "work/bundle").is_dir()
        result = client.post(url + "/cleanup", json=payload)
        assert result.status_code == 200, result.text
        assert result.json()["workspace"]["status"] == "deleted"
        assert result.json()["known_result"]["status"] == "deleted"
        assert result.json()["known_result"]["deleted_logical_bytes"] > 0
        assert not artifacts.artifact_path("t", "work/bundle").exists()
        assert artifacts.artifact_path("t", "evidence/bundle").is_dir()
        assert original.read_bytes() == b"original"
        assert model.read_bytes() == b"verified-model"
        assert repository.get("t").status is TaskStatus.SUCCEEDED
        after = client.get(url)
        assert after.status_code == 200, after.text
        assert after.json()["known_result"]["status"] == "deleted"
        assert after.json()["workspace"]["temporary_logical_bytes"] == 0
        assert artifacts.read_json("t", "workspace-cleanup.json")["actor"] == "logged-in-user"


def test_version_workspace_rejects_shared_or_unproven_version_bindings_without_writes(tmp_path):
    from platform_core.algorithm_repository import open_algorithm_repository
    service, repository, artifacts, _, _ = successful_workspace(tmp_path)
    catalog = open_algorithm_repository(service.data_dir / "projects" / "p" / "algorithms.json")
    catalog.create_algorithm({"id": "b", "name": "B", "algorithm_type": "yolo_ultralytics"})
    catalog.attach_version("b", {"id": "v2", "version_name": "V2", "task_id": "t", "job_id": "t",
        "training_job_id": "t", "training_status": "SUCCEEDED", "artifact_verified": True,
        "snapshot_id": "a" * 64, "verified_models": artifacts.read_json("t", "result.json")["verified_models"]})
    catalog.attach_version("a", {"id": "imported", "version_name": "Imported", "artifact_verified": False},
                           make_current=False)
    actor = {"actor_id": "logged-in-user"}
    app, client = _version_workspace_client(service, repository, artifacts, actor)
    base = "/api/v62/projects/p/training-tasks/algorithms/a/versions/"
    with client:
        shared = client.get(base + "v/workspace")
        assert shared.status_code == 200, shared.text
        assert shared.json()["eligible"] is False
        assert "MODEL_VERSION_SHARED" in shared.json()["blockers"]
        assert client.post(base + "v/workspace/cleanup", json={
            "confirm": "release_training_workspace", "attempt": 1, "snapshot_id": "a" * 64,
        }).status_code == 409
        imported = client.get(base + "imported/workspace")
        assert imported.status_code == 200, imported.text
        assert imported.json()["eligible"] is False
        assert "TRAINING_TASK_BINDING_MISSING" in imported.json()["blockers"]
        assert artifacts.artifact_path("t", "work/bundle").is_dir()
        assert not artifacts.artifact_path("t", "workspace-cleanup.json").exists()


def test_workspace_cleanup_expected_version_is_a_strict_extra_default_guard(tmp_path):
    service, _, artifacts, _, _ = successful_workspace(tmp_path)
    with pytest.raises(RuntimeError, match="MODEL_VERSION_CHANGED"):
        service.cleanup("p", "t", actor="test", expected_version_id="other")
    assert artifacts.artifact_path("t", "work/bundle").is_dir()
    result = service.cleanup("p", "t", actor="test", expected_version_id="v")
    assert result["status"] == "deleted"


def test_version_workspace_receipt_binding_rejects_wrong_task_old_attempt_wrong_snapshot_and_missing_evidence(tmp_path):
    service, repository, artifacts, _, _ = successful_workspace(tmp_path)
    actor = {"actor_id": "logged-in-user"}
    app, client = _version_workspace_client(service, repository, artifacts, actor)
    url = "/api/v62/projects/p/training-tasks/algorithms/a/versions/v/workspace"
    good = {"schema_version": 1, "task_id": "t", "attempt": 1, "snapshot_id": "a" * 64,
            "status": "deleted", "deleted_logical_bytes": 2048, "candidate_logical_bytes": 2048}
    with client:
        for changed in (
            {"task_id": "other"}, {"attempt": 2}, {"snapshot_id": "b" * 64},
            {"snapshot_id": None}, {"attempt": None},
        ):
            artifacts.atomic_write_json("t", "workspace-cleanup.json", {**good, **changed})
            result = client.get(url)
            assert result.status_code == 200, result.text
            assert result.json()["known_result"] is None, changed
        # A matching deleted receipt cannot make a still-present task-owned
        # bundle look terminal; the current Owner inspection has the final word.
        artifacts.atomic_write_json("t", "workspace-cleanup.json", good)
        assert artifacts.artifact_path("t", "work/bundle").is_dir()
        assert client.get(url).json()["known_result"] is None


def test_version_workspace_repeat_cleanup_preserves_first_terminal_receipt_byte_for_byte(tmp_path):
    service, repository, artifacts, _, _ = successful_workspace(tmp_path)
    actor = {"actor_id": "logged-in-user"}
    app, client = _version_workspace_client(service, repository, artifacts, actor)
    url = "/api/v62/projects/p/training-tasks/algorithms/a/versions/v/workspace"
    payload = {"confirm": "release_training_workspace", "attempt": 1, "snapshot_id": "a" * 64}
    with client:
        actor["actor_id"] = "first-operator"
        assert client.post(url + "/cleanup", json=payload).status_code == 200
        first_receipt = artifacts.read_json("t", "workspace-cleanup.json")
        first_bytes = artifacts.artifact_path("t", "workspace-cleanup.json").read_bytes()
        deleted = client.get(url).json()["known_result"]
        assert deleted["status"] == "deleted" and deleted["task_id"] == "t"
        assert deleted["attempt"] == 1 and deleted["snapshot_id"] == "a" * 64
        assert deleted["actor"] == "first-operator" and deleted["deleted_logical_bytes"] > 0
        actor["actor_id"] = "second-operator"
        second = client.post(url + "/cleanup", json=payload)
        assert second.status_code == 200, second.text
        assert second.json()["workspace"]["status"] == "already_clean"
        readback = client.get(url).json()
        assert readback["eligible"] is True
        assert readback["known_result"] == first_receipt
        assert readback["known_result"]["status"] == "deleted"
        assert readback["known_result"]["actor"] == "first-operator"
        assert readback["known_result"]["deleted_logical_bytes"] == deleted["deleted_logical_bytes"]
        stored = artifacts.read_json("t", "workspace-cleanup.json")
        assert stored == first_receipt
        assert artifacts.artifact_path("t", "workspace-cleanup.json").read_bytes() == first_bytes
        assert stored["status"] == "deleted" and stored["attempt"] == 1
        assert stored["snapshot_id"] == "a" * 64


@pytest.mark.parametrize("layout", ["empty_bundle", "zero_byte_file", "reclaim"])
def test_version_workspace_trusts_terminal_receipt_only_when_owner_proves_both_paths_absent(tmp_path, layout):
    import shutil
    service, repository, artifacts, _, _ = successful_workspace(tmp_path)
    actor = {"actor_id": "logged-in-user"}
    app, client = _version_workspace_client(service, repository, artifacts, actor)
    url = "/api/v62/projects/p/training-tasks/algorithms/a/versions/v/workspace"
    bundle, reclaim = (artifacts.artifact_path("t", "work/bundle"),
                       artifacts.artifact_path("t", "work/.bundle-reclaim"))
    shutil.rmtree(bundle)
    if layout == "empty_bundle":
        bundle.mkdir()
    elif layout == "zero_byte_file":
        bundle.mkdir()
        (bundle / "empty.bin").write_bytes(b"")
    else:
        reclaim.mkdir()
    receipt = {"schema_version": 1, "task_id": "t", "attempt": 1, "snapshot_id": "a" * 64,
               "status": "deleted", "actor": "first-operator", "deleted_logical_bytes": 203,
               "candidate_logical_bytes": 203, "physical_space_released": None}
    artifacts.atomic_write_json("t", "workspace-cleanup.json", receipt)
    before = artifacts.artifact_path("t", "workspace-cleanup.json").read_bytes()
    payload = {"confirm": "release_training_workspace", "attempt": 1, "snapshot_id": "a" * 64}
    with client:
        result = client.get(url).json()
        assert result["eligible"] is True
        assert result["workspace"]["temporary_logical_bytes"] == 0
        assert result["known_result"] is None, layout
        rejected = client.post(url + "/cleanup", json=payload)
        assert rejected.status_code == 409, rejected.text
        assert artifacts.artifact_path("t", "workspace-cleanup.json").read_bytes() == before
        assert client.get(url).json()["known_result"] is None, layout


@pytest.mark.parametrize("identity_change", [
    {"attempt": 0}, {"snapshot_id": "b" * 64}, {"task_id": "other"},
    {"snapshot_id": None}, {"attempt": None},
])
def test_version_workspace_old_pending_receipt_is_never_rebound_to_current_cleanup_success(tmp_path, identity_change):
    import shutil
    service, repository, artifacts, _, _ = successful_workspace(tmp_path)
    actor = {"actor_id": "logged-in-user"}
    app, client = _version_workspace_client(service, repository, artifacts, actor)
    url = "/api/v62/projects/p/training-tasks/algorithms/a/versions/v/workspace"
    payload = {"confirm": "release_training_workspace", "attempt": 1, "snapshot_id": "a" * 64}
    bundle = artifacts.artifact_path("t", "work/bundle")
    shutil.rmtree(bundle)
    old_receipt = {"schema_version": 1, "task_id": "t", "attempt": 0, "snapshot_id": "b" * 64,
                   "actor": "old-operator", "started_at": "2026-12-19T01:00:00+00:00",
                   "status": "pending", "deleted_logical_bytes": 0, "candidate_logical_bytes": 913}
    old_receipt.update(identity_change)
    old_receipt = {key: value for key, value in old_receipt.items() if value is not None}
    artifacts.atomic_write_json("t", "workspace-cleanup.json", old_receipt)
    old_bytes = artifacts.artifact_path("t", "workspace-cleanup.json").read_bytes()
    with client:
        assert client.get(url).json()["known_result"] is None
        result = client.post(url + "/cleanup", json=payload)
        assert result.status_code == 409, result.text
        assert artifacts.artifact_path("t", "workspace-cleanup.json").read_bytes() == old_bytes
        assert client.get(url).json()["known_result"] is None


def test_version_workspace_presence_io_failure_remains_unknown(tmp_path, monkeypatch):
    service, repository, artifacts, _, _ = successful_workspace(tmp_path)
    actor = {"actor_id": "logged-in-user"}
    app, client = _version_workspace_client(service, repository, artifacts, actor)
    url = "/api/v62/projects/p/training-tasks/algorithms/a/versions/v/workspace"
    receipt = {"schema_version": 1, "task_id": "t", "attempt": 1, "snapshot_id": "a" * 64,
               "status": "deleted", "actor": "first-operator", "deleted_logical_bytes": 203,
               "candidate_logical_bytes": 203, "physical_space_released": None}
    artifacts.atomic_write_json("t", "workspace-cleanup.json", receipt)
    bundle = artifacts.artifact_path("t", "work/bundle")
    original = Path.lstat

    def denied(path, *args, **kwargs):
        if Path(path) == bundle:
            raise PermissionError("isolated presence probe denied")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "lstat", denied)
    with client:
        result = client.get(url).json()
        assert result["eligible"] is False
        assert "UNSAFE_PATH" in result["workspace"]["blockers"]
        assert result["workspace"]["workspace_presence"]["status"] == "unknown"
        assert result["known_result"] is None
        assert artifacts.artifact_path("t", "work/bundle").is_dir()
