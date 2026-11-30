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


def test_migration_preflight_rejects_non_postgres_scheme(client, monkeypatch):
    monkeypatch.setenv("MC_MIGRATION_POSTGRES_DSN", "mysql://user:secret@db/app")
    response = client.get("/api/v63/migration-center/preflight")
    assert response.status_code == 200
    body = response.json()
    assert body["configured"] is False
    assert body["reachable"] is False
    assert body["schemas"] == {}
    assert "secret" not in response.text
