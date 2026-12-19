import io
import os
import sqlite3
import subprocess
import sys
import threading
import time
import zipfile

import app as app_module
import pytest
from platform_core.storage.import_tasks import StorageImportHandler
from platform_core.task_runtime import Scheduler, TaskKind, TaskStatus


def _small_zip():
    payload = io.BytesIO()
    with zipfile.ZipFile(payload, "w", compression=zipfile.ZIP_STORED) as archive:
        archive.writestr("images/train/a.jpg", b"scan-only-image")
        archive.writestr("data.yaml", "train: images/train\nnames: [object]\n")
    return payload.getvalue()


def _upload_parts(client, project_id, payload):
    created = client.post(
        f"/api/v19/projects/{project_id}/datasets/default/import/uploads",
        json={
            "file_name": "background.zip",
            "file_size": len(payload),
            "fingerprint": "background-finalize",
            "part_size": 4 * 1024 * 1024,
        },
    )
    assert created.status_code == 200, created.text
    session = created.json()
    assert session["total_parts"] == 1
    uploaded = client.put(
        f"/api/v19/projects/{project_id}/import/uploads/{session['upload_id']}/parts/0",
        content=payload,
        headers={"Content-Type": "application/octet-stream"},
    )
    assert uploaded.status_code == 200, uploaded.text
    return session


def _wait_status(client, project_id, job_id, expected, timeout=5.0):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        response = client.get(f"/api/v19/projects/{project_id}/import/jobs/{job_id}")
        assert response.status_code == 200, response.text
        last = response.json()
        if last.get("status") in expected:
            return last
        time.sleep(0.03)
    raise AssertionError(f"ZIP job did not reach {expected}: {last}")


def test_multipart_complete_queues_existing_worker_before_scan_finishes(client, monkeypatch):
    project = client.post("/api/projects", json={"name": "zip-background", "labels": []}).json()
    payload = _small_zip()
    session = _upload_parts(client, project["id"], payload)

    web_scan_calls = []

    def forbidden_web_scan(*args, **kwargs):
        web_scan_calls.append(1)
        raise AssertionError("new v19 multipart finalize must not run in a Web daemon thread")

    monkeypatch.setattr(app_module, "v19_scan_zip", forbidden_web_scan)
    started = time.monotonic()
    completed = client.post(
        f"/api/v19/projects/{project['id']}/import/uploads/{session['upload_id']}/complete"
    )
    elapsed = time.monotonic() - started
    assert completed.status_code == 202, completed.text
    assert completed.json()["status"] == "merging"
    assert elapsed < 1.0
    raw = app_module.v19_read_job(project["id"], session["upload_id"])
    assert raw["finalize_execution_owner"] == "worker"
    task_id = raw["finalize_task_id"]
    assert task_id.startswith("v19-finalize-")
    repository = app_module.shared_task_repository()
    task = repository.get(task_id)
    assert task is not None and task.kind is TaskKind.MATERIAL_IMPORT
    assert task.status is TaskStatus.QUEUED
    assert "finalize_execution_owner" not in completed.json()
    # Replaying complete before any Worker runs is idempotent: same task
    # identity, same original job, one task row, no Web fallback.
    replay = client.post(
        f"/api/v19/projects/{project['id']}/import/uploads/{session['upload_id']}/complete"
    )
    assert replay.status_code == 202, replay.text
    assert replay.json()["status"] == "merging"
    replay_raw = app_module.v19_read_job(project["id"], session["upload_id"])
    assert replay_raw["finalize_task_id"] == task_id
    with sqlite3.connect(str(repository.path)) as database:
        count = database.execute(
            "SELECT COUNT(*) FROM tasks WHERE project_id=? AND kind='MATERIAL_IMPORT'",
            (project["id"],),
        ).fetchone()[0]
    assert count == 1
    time.sleep(0.15)
    assert app_module.v19_read_job(project["id"], session["upload_id"])["status"] == "merging"
    assert web_scan_calls == []
    handler = StorageImportHandler(app_module.DATA_DIR)
    scheduler = Scheduler(
        repository, app_module.shared_task_artifacts(), "test-storage-worker",
        {TaskKind.MATERIAL_IMPORT: handler}, {"storage.import"}, lease_seconds=5,
    )
    assert scheduler.run_once() is True
    task = repository.get(task_id)
    assert task.status is TaskStatus.AWAITING_CONFIRMATION
    assert task.result_ref == "finalize/result.json"
    assert app_module.shared_task_artifacts().read_json(task_id, task.result_ref)["scan_ready"] is True
    final = _wait_status(
        client, project["id"], session["upload_id"], {"selecting", "failed"}
    )
    assert final["status"] == "selecting", final
    assert final["image_count"] == 1
    assert final["scan_images_ref"] == "scan-images.json"
    # Finalize only reaches the original confirmation state; formal import
    # (and GT/material writes) still waits for the user's subsequent start.
    assert app_module.material_store(project["id"]).count() == 0


def test_multipart_complete_is_executed_by_real_worker_subprocess_without_web(client, monkeypatch):
    project = client.post("/api/projects", json={"name": "zip-real-worker", "labels": []}).json()
    payload = _small_zip()
    session = _upload_parts(client, project["id"], payload)
    web_scan_calls = []
    monkeypatch.setattr(app_module, "v19_scan_zip", lambda *args, **kwargs: web_scan_calls.append(1))
    completed = client.post(
        f"/api/v19/projects/{project['id']}/import/uploads/{session['upload_id']}/complete"
    )
    assert completed.status_code == 202, completed.text
    raw = app_module.v19_read_job(project["id"], session["upload_id"])
    task_id = raw["finalize_task_id"]
    assert raw["finalize_execution_owner"] == "worker"
    assert raw["status"] == "merging"
    time.sleep(0.15)
    assert app_module.v19_read_job(project["id"], session["upload_id"])["status"] == "merging"
    assert web_scan_calls == []
    environment = os.environ.copy()
    environment.update({
        "MC_TRAIN_DATA_DIR": str(app_module.DATA_DIR),
        "MC_PLATFORM_VERSION": "test",
        "MC_ALLOW_MULTIPLE_PROJECTS_FOR_TESTS": "1",
    })
    worker = subprocess.run(
        [
            sys.executable, "task_worker.py", "--data-dir", str(app_module.DATA_DIR),
            "--roles", "storage", "--once", "--worker-id", "v19-finalize-subprocess",
        ],
        cwd=app_module.__file__ and str(__import__("pathlib").Path(app_module.__file__).resolve().parent),
        env=environment, text=True, capture_output=True, check=False, timeout=30,
    )
    assert worker.returncode == 0, worker.stderr
    task = app_module.shared_task_repository().get(task_id)
    assert task.status is TaskStatus.AWAITING_CONFIRMATION
    assert task.attempt == 1
    result = app_module.shared_task_artifacts().read_json(task_id, task.result_ref)
    assert result["execution_owner"] == "worker"
    assert result["attempt"] == 1
    assert result["worker_id"] == "v19-finalize-subprocess"
    assert isinstance(result["worker_pid"], int) and result["worker_pid"] != os.getpid()
    assert result["scan_ready"] is True
    final = client.get(
        f"/api/v19/projects/{project['id']}/import/jobs/{session['upload_id']}"
    ).json()
    assert final["status"] == "selecting", final
    assert final["scan_images_ref"] == "scan-images.json"
    assert final["phase"] == "WAITING_CONFIRMATION"
    assert web_scan_calls == []
    assert app_module.material_store(project["id"]).count() == 0


def test_worker_owned_multipart_cancel_cleans_once_without_web_revival(client, monkeypatch):
    project = client.post("/api/projects", json={"name": "zip-worker-cancel", "labels": []}).json()
    payload = _small_zip()
    session = _upload_parts(client, project["id"], payload)
    web_scan_calls = []
    monkeypatch.setattr(app_module, "v19_scan_zip", lambda *args, **kwargs: web_scan_calls.append(1))
    assert client.post(
        f"/api/v19/projects/{project['id']}/import/uploads/{session['upload_id']}/complete"
    ).status_code == 202
    raw = app_module.v19_read_job(project["id"], session["upload_id"])
    task_id = raw["finalize_task_id"]
    cancelled = client.post(
        f"/api/v19/projects/{project['id']}/import/uploads/{session['upload_id']}/cancel"
    )
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["cancel_requested"] is True
    repository = app_module.shared_task_repository()
    assert repository.get(task_id).status is TaskStatus.QUEUED
    scheduler = Scheduler(
        repository, app_module.shared_task_artifacts(), "test-cancel-worker",
        {TaskKind.MATERIAL_IMPORT: StorageImportHandler(app_module.DATA_DIR)},
        {"storage.import"}, lease_seconds=5,
    )
    assert scheduler.run_once() is True
    assert repository.get(task_id).status is TaskStatus.CANCELLED
    final = client.get(
        f"/api/v19/projects/{project['id']}/import/jobs/{session['upload_id']}"
    ).json()
    assert final["status"] == "cancelled"
    assert final["cleanup_status"] == "complete"
    job_dir = app_module.v19_job_dir(project["id"], session["upload_id"])
    assert not (job_dir / "source.zip").exists()
    assert web_scan_calls == []
    assert app_module.material_store(project["id"]).count() == 0


def test_worker_owned_multipart_bad_zip_fails_in_worker_without_formal_writes(client, monkeypatch):
    project = client.post("/api/projects", json={"name": "zip-worker-bad", "labels": []}).json()
    payload = b"not a real zip"
    session = _upload_parts(client, project["id"], payload)
    web_scan_calls = []
    monkeypatch.setattr(app_module, "v19_scan_zip", lambda *args, **kwargs: web_scan_calls.append(1))
    assert client.post(
        f"/api/v19/projects/{project['id']}/import/uploads/{session['upload_id']}/complete"
    ).status_code == 202
    raw = app_module.v19_read_job(project["id"], session["upload_id"])
    task_id = raw["finalize_task_id"]
    repository = app_module.shared_task_repository()
    scheduler = Scheduler(
        repository, app_module.shared_task_artifacts(), "test-error-worker",
        {TaskKind.MATERIAL_IMPORT: StorageImportHandler(app_module.DATA_DIR)},
        {"storage.import"}, lease_seconds=5,
    )
    assert scheduler.run_once() is True
    task = repository.get(task_id)
    assert task.status is TaskStatus.FAILED
    final = client.get(
        f"/api/v19/projects/{project['id']}/import/jobs/{session['upload_id']}"
    ).json()
    assert final["status"] == "failed"
    assert final["phase"] == "FAILED"
    assert "ZIP" in str(final.get("error") or "")
    assert web_scan_calls == []
    assert app_module.material_store(project["id"]).count() == 0


def test_worker_fence_loss_never_becomes_v19_failed_or_selecting(client):
    from platform_core import v19_import_runtime as runtime
    from platform_core.task_runtime.worker import ExecutionFencedError

    project = client.post("/api/projects", json={"name": "zip-worker-fence", "labels": []}).json()
    payload = _small_zip()
    session = _upload_parts(client, project["id"], payload)
    assert client.post(
        f"/api/v19/projects/{project['id']}/import/uploads/{session['upload_id']}/complete"
    ).status_code == 202
    before = app_module.v19_read_job(project["id"], session["upload_id"])
    assert before["status"] == "merging"
    root = app_module.project_dir(project["id"])
    with pytest.raises(ExecutionFencedError):
        with runtime.worker_finalize_scope(root, lambda: (_ for _ in ()).throw(ExecutionFencedError("lease lost"))):
            runtime._v19_finalize_multipart_upload_impl(project["id"], session["upload_id"])
    after = app_module.v19_read_job(project["id"], session["upload_id"])
    assert after["status"] == "merging"
    assert after["finalize_execution_owner"] == "worker"
    assert after["finalize_task_id"] == before["finalize_task_id"]
    assert "error" not in after or not after.get("error")
    assert app_module.material_store(project["id"]).count() == 0


def test_job_read_recovers_interrupted_multipart_finalize(client, monkeypatch):
    project = client.post("/api/projects", json={"name": "zip-recover", "labels": []}).json()
    payload = _small_zip()
    session = _upload_parts(client, project["id"], payload)
    app_module.v19_update_job(
        project["id"], session["upload_id"],
        status="merging", stage="正在合并 ZIP 分片",
        upload_progress=100, message="模拟服务重启后的恢复任务",
    )

    scan_started = threading.Event()
    release_scan = threading.Event()
    from platform_core import v19_import_runtime as runtime
    original_scan = runtime.v19_scan_zip

    def blocked_scan(path, progress_cb=None, **kwargs):
        scan_started.set()
        assert release_scan.wait(5.0)
        return original_scan(path, progress_cb, **kwargs)

    monkeypatch.setattr(runtime, "v19_scan_zip", blocked_scan)
    try:
        recovered = client.get(
            f"/api/v19/projects/{project['id']}/import/jobs/{session['upload_id']}"
        )
        assert recovered.status_code == 200, recovered.text
        assert scan_started.wait(2.0)
    finally:
        release_scan.set()

    final = _wait_status(
        client, project["id"], session["upload_id"], {"selecting", "failed"}
    )
    assert final["status"] == "selecting", final
    # Legacy/no-marker recovery stays on its original Web owner and never
    # creates or claims the new durable Worker task for that identity.
    with sqlite3.connect(str(app_module.shared_task_repository().path)) as database:
        assert database.execute(
            "SELECT COUNT(*) FROM tasks WHERE project_id=? AND kind='MATERIAL_IMPORT'",
            (project["id"],),
        ).fetchone()[0] == 0
