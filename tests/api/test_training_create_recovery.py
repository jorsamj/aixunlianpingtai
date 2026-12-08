from pathlib import Path
import uuid

from platform_core.task_runtime import TaskKind, TaskStatus, TaskRecord


def _algorithm(client, project_id, name):
    response = client.post(
        f"/api/v12/projects/{project_id}/algorithms",
        json={"name": name, "algorithm_type": "yolo_ultralytics"},
    )
    assert response.status_code == 200, response.text
    return response.json()["algorithm"]["id"]


def _task_fixture(client, project_id, algorithm_id, *, suffix=""):
    import app as platform
    task_id = "train_" + uuid.uuid4().hex[:24]
    prepare_id = f"trainprep_{task_id}"
    repository = platform.shared_task_repository()
    artifacts = platform.shared_task_artifacts()
    artifacts.atomic_write_json(task_id, "payload.json", {
        "algorithm_asset_id": algorithm_id, "request_identity": f"request-{suffix}",
    })
    repository.create(TaskRecord.new(
        task_id, project_id, TaskKind.TRAINING, "payload.json", "training:cpu",
    ))
    artifacts.atomic_write_json(prepare_id, "payload.json", {
        "schema_version": 2, "training_task_id": task_id, "project_id": project_id,
    })
    repository.create(TaskRecord.new(
        prepare_id, project_id, TaskKind.TRAINING_PREPARE, "payload.json", "training:cpu",
    ))
    return task_id, prepare_id, repository


def _delete_parent(repository, project_id, task_id, prepare_id, *, finish_prepare=True):
    repository.fail_queued_precondition(task_id, "fixture failed", status=TaskStatus.FAILED)
    if finish_prepare:
        repository.fail_queued_precondition(prepare_id, "fixture prepare failed", status=TaskStatus.FAILED)
    assert repository.delete_terminal(task_id, project_id=project_id, kind=TaskKind.TRAINING) is True


def _recover(client, project_id, task_id, algorithm_id):
    return client.get(
        f"/api/v62/projects/{project_id}/training-create-recovery/{task_id}",
        params={"algorithm_id": algorithm_id},
    )


def test_created_task_and_cross_project_or_algorithm_do_not_leak(client, seeded_project):
    project_id, _ = seeded_project
    algorithm_id = _algorithm(client, project_id, "恢复合同已创建")
    other_algorithm = _algorithm(client, project_id, "恢复合同其他算法")
    task_id, _prepare_id, _repository = _task_fixture(client, project_id, algorithm_id, suffix="created")
    response = _recover(client, project_id, task_id, algorithm_id)
    assert response.status_code == 200
    assert response.json()["state"] == "created"
    assert response.json()["can_clear_pending"] is True
    assert _recover(client, project_id, task_id, other_algorithm).status_code == 404
    other_project = client.post("/api/projects", json={"name": "恢复隔离项目", "labels": []}).json()
    assert _recover(client, other_project["id"], task_id, algorithm_id).status_code == 404


def test_deleted_parent_with_terminal_prepare_releases_without_reusing_id(client, seeded_project):
    project_id, _ = seeded_project
    algorithm_id = _algorithm(client, project_id, "恢复合同已删除")
    task_id, prepare_id, repository = _task_fixture(client, project_id, algorithm_id, suffix="deleted")
    _delete_parent(repository, project_id, task_id, prepare_id)
    response = _recover(client, project_id, task_id, algorithm_id)
    assert response.status_code == 200
    body = response.json()
    assert body["state"] == "deleted"
    assert body["can_clear_pending"] is True
    assert body["reuse_task_id"] is False
    assert body["prepare_status"] == TaskStatus.FAILED.value
    assert repository.is_deleted(task_id, project_id=project_id) is True
    assert repository.get(prepare_id) is not None


def test_deleted_parent_with_active_prepare_stays_locked(client, seeded_project):
    project_id, _ = seeded_project
    algorithm_id = _algorithm(client, project_id, "恢复合同活跃准备")
    task_id, prepare_id, repository = _task_fixture(client, project_id, algorithm_id, suffix="active")
    _delete_parent(repository, project_id, task_id, prepare_id, finish_prepare=False)
    response = _recover(client, project_id, task_id, algorithm_id)
    assert response.status_code == 200
    body = response.json()
    assert body["state"] == "in_progress"
    assert body["can_clear_pending"] is False
    assert body["prepare_status"] == TaskStatus.QUEUED.value


def test_absent_task_without_formal_evidence_is_not_created(client, seeded_project):
    project_id, _ = seeded_project
    algorithm_id = _algorithm(client, project_id, "恢复合同未创建")
    task_id = "train_" + uuid.uuid4().hex[:24]
    response = _recover(client, project_id, task_id, algorithm_id)
    assert response.status_code == 200
    body = response.json()
    assert body["state"] == "not_created"
    assert body["can_clear_pending"] is False
    assert body["release_required"] is True
    released = client.post(
        f"/api/v62/projects/{project_id}/training-create-recovery/{task_id}/release",
        params={"algorithm_id": algorithm_id},
    )
    assert released.status_code == 200, released.text
    released_body = released.json()
    assert released_body["state"] == "released"
    assert released_body["can_clear_pending"] is True
    assert released_body["reuse_task_id"] is False
    import app as platform
    assert platform.shared_task_repository().is_deleted(task_id, project_id=project_id) is True
    repeated = client.post(
        f"/api/v62/projects/{project_id}/training-create-recovery/{task_id}/release",
        params={"algorithm_id": algorithm_id},
    )
    assert repeated.status_code == 200
    assert repeated.json()["state"] == "deleted"
    delayed = client.post(f"/api/v12/projects/{project_id}/train/start", json={"task_id": task_id})
    assert delayed.status_code != 202
    import app as platform
    assert platform.shared_task_repository().get(task_id) is None
