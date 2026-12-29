"""End-to-end ZIP finalize lifecycle sync across the original job and task owners."""
from __future__ import annotations

import io
import threading
import time
import zipfile

from PIL import Image

import app as app_module
from platform_core import v19_import_runtime as runtime
from platform_core.storage.import_tasks import StorageImportHandler
from platform_core.task_runtime import Scheduler, TaskKind, TaskStatus


def _zip_bytes() -> bytes:
    image = io.BytesIO()
    Image.new("RGB", (16, 16), "white").save(image, format="JPEG")
    payload = io.BytesIO()
    with zipfile.ZipFile(payload, "w", compression=zipfile.ZIP_STORED) as archive:
        archive.writestr("images/train/a.jpg", image.getvalue())
        archive.writestr("data.yaml", "train: images/train\nnames: [object]\n")
    return payload.getvalue()


def _project(client, name: str) -> str:
    response = client.post("/api/projects", json={"name": name, "labels": []})
    response.raise_for_status()
    return response.json()["id"]


def _upload(client, project_id: str, payload: bytes):
    created = client.post(
        f"/api/v19/projects/{project_id}/datasets/default/import/uploads",
        json={
            "file_name": "lifecycle.zip",
            "file_size": len(payload),
            "fingerprint": "lifecycle-sync",
            "part_size": 4 * 1024 * 1024,
        },
    )
    assert created.status_code == 200, created.text
    session = created.json()
    uploaded = client.put(
        f"/api/v19/projects/{project_id}/import/uploads/{session['upload_id']}/parts/0",
        content=payload,
        headers={"Content-Type": "application/octet-stream"},
    )
    assert uploaded.status_code == 200, uploaded.text
    completed = client.post(
        f"/api/v19/projects/{project_id}/import/uploads/{session['upload_id']}/complete"
    )
    assert completed.status_code == 202, completed.text
    return session["upload_id"]


def _prepare_selecting(client, monkeypatch, name: str):
    project_id = _project(client, name)
    upload_id = _upload(client, project_id, _zip_bytes())
    raw = app_module.v19_read_job(project_id, upload_id)
    task_id = raw["finalize_task_id"]
    repository = app_module.shared_task_repository()
    artifacts = app_module.shared_task_artifacts()
    scheduler = Scheduler(
        repository, artifacts, f"lifecycle-worker-{upload_id[:8]}",
        {TaskKind.MATERIAL_IMPORT: StorageImportHandler(app_module.DATA_DIR)},
        {"storage.import"}, lease_seconds=5,
    )
    for _ in range(20):
        task = repository.get(task_id)
        if task is not None and task.status is TaskStatus.AWAITING_CONFIRMATION:
            break
        assert scheduler.run_once() is True
    task = repository.get(task_id)
    assert task is not None and task.status is TaskStatus.AWAITING_CONFIRMATION, task
    assert task.progress == 50.0 and task.finished_at is None
    job = client.get(f"/api/v19/projects/{project_id}/import/jobs/{upload_id}")
    assert job.status_code == 200, job.text
    assert job.json()["status"] == "selecting"
    return project_id, upload_id, task_id


def _wait_job(client, project_id: str, upload_id: str, expected: set[str], timeout: float = 15.0):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        response = client.get(f"/api/v19/projects/{project_id}/import/jobs/{upload_id}")
        assert response.status_code == 200, response.text
        last = response.json()
        if last.get("status") in expected:
            return last
        time.sleep(0.05)
    raise AssertionError(f"job did not reach {expected}: {last}")


def _wait_task_status(task_id: str, expected: TaskStatus, timeout: float = 3.0):
    repository = app_module.shared_task_repository()
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        last = repository.get(task_id)
        if last is not None and last.status is expected:
            return last
        time.sleep(0.02)
    raise AssertionError(f"task {task_id} did not reach {expected}: {last}")


def test_confirmation_success_publishes_terminal_task_and_rejects_fake_cancel(client, monkeypatch):
    project_id, upload_id, task_id = _prepare_selecting(client, monkeypatch, "lifecycle-success")
    started = client.post(
        f"/api/v19/projects/{project_id}/import/jobs/{upload_id}/start",
        json={},
    )
    assert started.status_code == 200, started.text
    assert started.json()["status"] == "running"
    final = _wait_job(client, project_id, upload_id, {"done", "failed"})
    assert final["status"] == "done", final
    assert final["report"]["imported_images"] >= 1
    task = _wait_task_status(task_id, TaskStatus.SUCCEEDED)
    assert task.progress == 100.0
    assert task.accepted is True
    assert task.finished_at is not None
    assert task.worker_id is None and task.lease_expires_at is None
    assert app_module.material_store(project_id).count() >= 1

    late_cancel = client.post(f"/api/v19/projects/{project_id}/import/jobs/{upload_id}/cancel")
    assert late_cancel.status_code == 409
    task = app_module.shared_task_repository().get(task_id)
    assert task is not None and task.status is TaskStatus.SUCCEEDED


def test_cancel_selecting_syncs_cancelled_without_fake_success_and_is_idempotent(client, monkeypatch):
    project_id, upload_id, task_id = _prepare_selecting(client, monkeypatch, "lifecycle-cancel")
    response = client.post(
        f"/api/v19/projects/{project_id}/import/jobs/{upload_id}/cancel"
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "cancelled"
    assert body["cleanup_status"] == "complete"
    task = app_module.shared_task_repository().get(task_id)
    assert task is not None and task.status is TaskStatus.CANCELLED
    assert task.accepted is False and task.finished_at is not None
    job_dir = app_module.v19_job_dir(project_id, upload_id)
    assert not (job_dir / "source.zip").exists()
    assert not (job_dir / "scan-images.json").exists()
    assert app_module.material_store(project_id).count() == 0

    repeated = client.post(f"/api/v19/projects/{project_id}/import/jobs/{upload_id}/cancel")
    assert repeated.status_code == 200, repeated.text
    assert repeated.json()["status"] == "cancelled"
    assert app_module.shared_task_repository().get(task_id).status is TaskStatus.CANCELLED


def test_cancel_cleanup_failure_stays_active_until_retry_succeeds(client, monkeypatch):
    project_id, upload_id, task_id = _prepare_selecting(client, monkeypatch, "lifecycle-cleanup-retry")
    original_cleanup = runtime._v19_cleanup_uncommitted_job
    attempts = 0

    def fail_once(*args, **kwargs):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise OSError("simulated cleanup lock")
        return original_cleanup(*args, **kwargs)

    monkeypatch.setattr(runtime, "_v19_cleanup_uncommitted_job", fail_once)
    endpoint = f"/api/v19/projects/{project_id}/import/jobs/{upload_id}/cancel"
    failed = client.post(endpoint)
    assert failed.status_code == 200, failed.text
    assert failed.json()["status"] == "failed"
    assert failed.json()["cleanup_status"] == "failed"
    task = app_module.shared_task_repository().get(task_id)
    assert task is not None and task.status is TaskStatus.AWAITING_CONFIRMATION
    assert task.finished_at is None

    retried = client.post(endpoint)
    assert retried.status_code == 200, retried.text
    assert retried.json()["status"] == "cancelled"
    assert retried.json()["cleanup_status"] == "complete"
    task = app_module.shared_task_repository().get(task_id)
    assert task is not None and task.status is TaskStatus.CANCELLED


def test_failure_marks_task_failed_and_retry_rearms_then_succeeds(client, monkeypatch):
    project_id, upload_id, task_id = _prepare_selecting(client, monkeypatch, "lifecycle-retry")
    original_extract = app_module._v18_safe_extract

    def failing_extract(*args, **kwargs):
        raise RuntimeError("simulated import failure")

    monkeypatch.setattr(app_module, "_v18_safe_extract", failing_extract)
    started = client.post(
        f"/api/v19/projects/{project_id}/import/jobs/{upload_id}/start",
        json={},
    )
    assert started.status_code == 200, started.text
    failed = _wait_job(client, project_id, upload_id, {"failed", "done"})
    assert failed["status"] == "failed", failed
    assert "simulated import failure" in str(failed.get("error") or "")
    task = _wait_task_status(task_id, TaskStatus.FAILED)
    assert "simulated import failure" in str(task.error or "")
    assert task.finished_at is not None

    monkeypatch.setattr(app_module, "_v18_safe_extract", original_extract)
    retried = client.post(
        f"/api/v19/projects/{project_id}/import/jobs/{upload_id}/start",
        json={},
    )
    assert retried.status_code == 200, retried.text
    assert retried.json()["status"] == "running"
    done = _wait_job(client, project_id, upload_id, {"done", "failed"})
    assert done["status"] == "done", done
    task = _wait_task_status(task_id, TaskStatus.SUCCEEDED)
    assert task.error is None and task.progress == 100.0


def test_cancel_during_confirmed_import_never_publishes_fake_success(client, monkeypatch):
    project_id, upload_id, task_id = _prepare_selecting(client, monkeypatch, "lifecycle-running-cancel")
    entered = threading.Event()
    release = threading.Event()

    def blocking_extract(*_args, **_kwargs):
        entered.set()
        assert release.wait(10.0)
        raise app_module._V19ImportStopped("simulated stop during import")

    monkeypatch.setattr(app_module, "_v18_safe_extract", blocking_extract)
    try:
        started = client.post(
            f"/api/v19/projects/{project_id}/import/jobs/{upload_id}/start",
            json={},
        )
        assert started.status_code == 200, started.text
        assert entered.wait(10.0)
        task = app_module.shared_task_repository().get(task_id)
        assert task is not None and task.status is TaskStatus.AWAITING_CONFIRMATION
        assert task.progress < 100.0

        cancelled = client.post(
            f"/api/v19/projects/{project_id}/import/jobs/{upload_id}/cancel"
        )
        assert cancelled.status_code == 200, cancelled.text
        assert cancelled.json()["cancel_requested"] is True
        # Cancellation request alone must not mark a running import succeeded.
        assert cancelled.json()["status"] == "running"
        task = app_module.shared_task_repository().get(task_id)
        assert task is not None and task.status is TaskStatus.AWAITING_CONFIRMATION
    finally:
        release.set()
    final = _wait_job(client, project_id, upload_id, {"cancelled", "done", "failed"})
    assert final["status"] == "cancelled", final
    assert final["cleanup_status"] == "complete"
    task = _wait_task_status(task_id, TaskStatus.CANCELLED)
    assert task.progress < 100.0
    assert app_module.material_store(project_id).count() == 0
