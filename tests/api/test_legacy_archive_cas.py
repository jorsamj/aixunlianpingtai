"""The legacy job.json archive path obeys the same CAS fence as the durable one."""

import json
import uuid

import pytest

import app as api
from platform_core.algorithm_repository import open_algorithm_repository


def _project(client):
    return client.post("/api/projects", json={"name": f"legacy-{uuid.uuid4().hex[:8]}"}).json()["id"]


def _algorithm(client, project_id):
    response = client.post(
        f"/api/v12/projects/{project_id}/algorithms",
        json={"name": "旧算法", "algorithm_type": "yolo_ultralytics"},
    )
    response.raise_for_status()
    return response.json()["algorithm"]["id"]


def _seed_v4(project_id, algorithm_id):
    repository = open_algorithm_repository(api.algorithms_file(project_id))
    repository.attach_version(algorithm_id, {
        "id": "v4", "version_name": "v4", "version_no": "4.0.0",
        "training_status": "SUCCEEDED", "artifact_verified": True,
        "trainable": True, "framework": "ultralytics", "stored_path": "",
    }, make_current=False)
    return repository


def _model(project_id, name="legacy.pt"):
    directory = api.project_dir(project_id) / "models"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_bytes(b"legacy-weights")
    return path


def _job(project_id, algorithm_id, **overrides):
    job = {
        "id": f"legacy-job-{uuid.uuid4().hex[:8]}",
        "status": "DONE",
        "asset_algorithm_id": algorithm_id,
        "artifact_verified": True,
    }
    job.update(overrides)
    directory = api.project_dir(project_id) / "jobs" / job["id"]
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "job.json").write_text(json.dumps(job), encoding="utf-8")
    return job


def test_a_missing_fence_is_refused_before_any_file_is_copied(client, monkeypatch):
    project_id = _project(client)
    algorithm_id = _algorithm(client, project_id)
    _seed_v4(project_id, algorithm_id)
    model = _model(project_id)
    monkeypatch.setattr(api, "_v48_find_job_model", lambda _pid, _job: model)
    job = _job(project_id, algorithm_id)
    with pytest.raises(RuntimeError, match="TRAINING_CAS_EVIDENCE_MISSING"):
        api._v48_archive_training_version_locked(project_id, job)
    version_root = api.project_dir(project_id) / "algorithm_versions" / algorithm_id
    assert not version_root.exists() or not any(version_root.iterdir())


def test_a_non_string_fence_is_invalid(client, monkeypatch):
    project_id = _project(client)
    algorithm_id = _algorithm(client, project_id)
    model = _model(project_id)
    monkeypatch.setattr(api, "_v48_find_job_model", lambda _pid, _job: model)
    job = _job(project_id, algorithm_id, reference_version_id=4)
    with pytest.raises(RuntimeError, match="TRAINING_CAS_EVIDENCE_INVALID"):
        api._v48_archive_training_version_locked(project_id, job)


def test_an_explicit_null_fence_archives_against_a_null_pointer(client, monkeypatch):
    project_id = _project(client)
    algorithm_id = _algorithm(client, project_id)
    repository = _seed_v4(project_id, algorithm_id)
    model = _model(project_id)
    monkeypatch.setattr(api, "_v48_find_job_model", lambda _pid, _job: model)
    job = _job(project_id, algorithm_id, reference_version_id="")
    archived = api._v48_archive_training_version_locked(project_id, job)
    assert archived and archived["id"]
    persisted = repository.read_one(algorithm_id)
    assert persisted["current_version_id"] == archived["id"]


def test_a_moved_pointer_rejects_the_legacy_archive(client, monkeypatch):
    project_id = _project(client)
    algorithm_id = _algorithm(client, project_id)
    repository = _seed_v4(project_id, algorithm_id)
    repository.attach_version(algorithm_id, {
        "id": "v5", "version_name": "v5", "version_no": "5.0.0",
        "training_status": "SUCCEEDED", "artifact_verified": True,
        "trainable": True, "framework": "ultralytics", "stored_path": "",
    }, make_current=True)
    model = _model(project_id)
    monkeypatch.setattr(api, "_v48_find_job_model", lambda _pid, _job: model)
    job = _job(project_id, algorithm_id, reference_version_id="v4")
    with pytest.raises(Exception):
        api._v48_archive_training_version_locked(project_id, job)


def test_an_existing_task_version_is_recovered_without_the_fence(client):
    project_id = _project(client)
    algorithm_id = _algorithm(client, project_id)
    repository = open_algorithm_repository(api.algorithms_file(project_id))
    task_id = f"legacy-job-{uuid.uuid4().hex[:8]}"
    repository.attach_version(algorithm_id, {
        "id": "archived", "version_name": "archived", "version_no": "1.0.0",
        "training_status": "SUCCEEDED", "artifact_verified": True,
        "trainable": True, "framework": "ultralytics", "job_id": task_id,
        "task_id": task_id, "stored_path": "",
    }, make_current=False)
    job = _job(project_id, algorithm_id, id=task_id)
    recovered = api._v48_archive_training_version_locked(project_id, job)
    assert recovered["id"] == "archived"


def test_whitespace_only_fence_is_rejected(client, monkeypatch):
    project_id = _project(client)
    algorithm_id = _algorithm(client, project_id)
    model = _model(project_id)
    monkeypatch.setattr(api, "_v48_find_job_model", lambda _pid, _job: model)
    job = _job(project_id, algorithm_id, reference_version_id="   ")
    with pytest.raises(RuntimeError, match="TRAINING_CAS_EVIDENCE_INVALID"):
        api._v48_archive_training_version_locked(project_id, job)

