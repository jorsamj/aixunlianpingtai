from pathlib import Path

from platform_core.task_runtime import TaskKind
from platform_core.worker_registry import resolve_worker_registration


def test_migration_center_scan_and_task_api(client):
    config = client.get("/api/v63/migration-center/config")
    assert config.status_code == 200
    assert config.json()["target"] == "postgresql"
    assert config.json()["scheme"] in {"", "postgres", "postgresql"}

    preflight = client.get("/api/v63/migration-center/preflight")
    assert preflight.status_code == 200
    assert preflight.json()["ok"] is True
    assert preflight.json()["schemas"] == {}

    scanned = client.get("/api/v63/migration-center/scan")
    assert scanned.status_code == 200
    assert scanned.json()["ok"] is True

    created = client.post("/api/v63/migration-center/tasks", json={"project_ids": []})
    assert created.status_code == 200, created.text
    task = created.json()["task"]
    assert task["kind"] == "LEGACY_MIGRATION"

    status = client.get(f"/api/v63/migration-center/tasks/{task['task_id']}")
    assert status.status_code == 200
    assert status.json()["task"]["status"] == "QUEUED"
    cancelled = client.post(f"/api/v63/migration-center/tasks/{task['task_id']}/cancel")
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["task"]["status"] in {"CANCEL_REQUESTED", "CANCELLED"}


def test_migration_worker_registration(tmp_path: Path):
    registration = resolve_worker_registration(tmp_path, {"migration"})
    assert TaskKind.LEGACY_MIGRATION in registration.handlers
    assert "legacy.migration" in registration.capabilities


def test_create_migration_task_validates_scope_and_rejects_duplicates(tmp_path: Path):
    from types import SimpleNamespace

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from platform_core.legacy_migration_center_api import legacy_migration_center_router

    (tmp_path / "projects" / "p1").mkdir(parents=True)
    created = []
    artifacts = SimpleNamespace(last=None)

    class Repository:
        active = []

        def list(self, **_kwargs):
            return SimpleNamespace(items=self.active)

        def create(self, record):
            created.append(record)
            return {"task_id": record.task_id, "kind": record.kind.value}

    def write_request(task_id, name, value):
        artifacts.last = (task_id, name, value)

    artifacts.atomic_write_json = write_request
    app = FastAPI()
    app.include_router(legacy_migration_center_router(
        data_dir=tmp_path,
        task_repository_factory=Repository,
        task_artifacts_factory=lambda: artifacts,
        authorize=lambda _request: "test-operator",
    ))
    client = TestClient(app)

    missing = client.post("/api/v63/migration-center/tasks", json={"project_ids": ["missing"]})
    assert missing.status_code == 404
    assert created == []

    accepted = client.post("/api/v63/migration-center/tasks", json={"project_ids": ["p1", "p1"]})
    assert accepted.status_code == 200, accepted.text
    assert artifacts.last[2]["project_ids"] == ["p1"]

    Repository.active = [SimpleNamespace(task_id="migrate_active")]
    rejected = client.post("/api/v63/migration-center/tasks", json={"project_ids": ["p1"]})
    assert rejected.status_code == 409
    assert rejected.json()["detail"]["code"] == "MIGRATION_ALREADY_RUNNING"
    assert len(created) == 1


def test_create_migration_task_resumes_only_from_a_real_checkpoint(tmp_path: Path):
    from types import SimpleNamespace

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from platform_core.legacy_migration_center import seed_resume_checkpoint
    from platform_core.legacy_migration_center_api import legacy_migration_center_router
    from platform_core.task_runtime import TaskKind

    (tmp_path / "projects" / "p1").mkdir(parents=True)
    seed_resume_checkpoint(tmp_path, "migration_old", {
        "task_id": "migration_old", "completed": {"p1": {}}, "failed": {},
    })
    written = {}

    class Repository:
        def list(self, **_kwargs):
            return SimpleNamespace(items=[])

        def get(self, task_id):
            return (SimpleNamespace(task_id=task_id, kind=TaskKind.LEGACY_MIGRATION)
                    if task_id == "migrate_old" else None)

        def create(self, record):
            return {"task_id": record.task_id, "kind": record.kind.value}

    class Artifacts:
        def read_json(self, task_id, name, default=None):
            return ({"migration_task_id": "migration_old"}
                    if task_id == "migrate_old" else default)

        def atomic_write_json(self, task_id, name, value):
            written.update(value)

    app = FastAPI()
    app.include_router(legacy_migration_center_router(
        data_dir=tmp_path,
        task_repository_factory=Repository,
        task_artifacts_factory=Artifacts,
        authorize=lambda _request: "test-operator",
    ))
    client = TestClient(app)

    accepted = client.post("/api/v63/migration-center/tasks", json={
        "project_ids": ["p1"], "resume_from_task_id": "migrate_old",
    })
    assert accepted.status_code == 200, accepted.text
    assert written["resume_from"] == {
        "task_id": "migrate_old", "migration_task_id": "migration_old",
    }

    missing = client.post("/api/v63/migration-center/tasks", json={
        "project_ids": ["p1"], "resume_from_task_id": "migrate_missing",
    })
    assert missing.status_code == 404


def test_migration_center_requires_an_explicit_operator_allowlist(monkeypatch):
    from types import SimpleNamespace

    import pytest
    from fastapi import HTTPException

    import app as platform

    def request_for(username):
        return SimpleNamespace(
            state=SimpleNamespace(changlian_user={"username": username}), cookies={},
        )

    monkeypatch.setenv(platform.MIGRATION_CENTER_OPERATORS_ENV, "ops-a")
    with pytest.raises(HTTPException) as refused:
        platform._migration_center_operator(request_for("user-b"))
    assert refused.value.status_code == 403
    assert platform._migration_center_operator(request_for("ops-a")) == "ops-a"

    monkeypatch.delenv(platform.MIGRATION_CENTER_OPERATORS_ENV, raising=False)
    with pytest.raises(HTTPException) as unconfigured:
        platform._migration_center_operator(request_for("ops-a"))
    assert unconfigured.value.status_code == 403


def test_migration_preflight_rejects_non_postgres_scheme(client, monkeypatch):
    monkeypatch.setenv("MC_MIGRATION_POSTGRES_DSN", "mysql://user:secret@db/app")
    response = client.get("/api/v63/migration-center/preflight")
    assert response.status_code == 200
    body = response.json()
    assert body["configured"] is False
    assert body["reachable"] is False
    assert body["schemas"] == {}
    assert "secret" not in response.text
