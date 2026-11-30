from pathlib import Path

import importlib.util

from platform_core.algorithm_sql_store import AlgorithmSqlStore
from platform_core.storage.source_repository import StorageSourceRepository
from platform_core.legacy_migration_center import migrate


def test_combined_u1_u3_migration_runs_on_postgres(pg, tmp_path: Path, monkeypatch):
    spec = importlib.util.spec_from_file_location("u3fixture", Path(__file__).with_name("test_u3_material_gt_postgres.py"))
    u3fixture = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(u3fixture)
    project = u3fixture._fixture(tmp_path, project_id="p1")
    storage_path = tmp_path / "storage" / "storage_sources.sqlite3"
    storage_path.parent.mkdir(parents=True)
    StorageSourceRepository(storage_path).create({"id": "migration-local", "name": "迁移本地", "type": "local", "config": {"root": str(tmp_path / "objects")}, "is_default": True})
    store = AlgorithmSqlStore(project / "algorithms.json")
    store.ensure_ready()
    store.create_algorithm({"id": "a1", "name": "A1", "algorithm_type": "yolo_ultralytics"})
    store.attach_version("a1", {"id": "v1", "version_name": "v1"})

    result = migrate(tmp_path, dsn=pg.get_uri(), task_id="mig1")

    assert result["ok"] is True, result
    assert result["completed"] == 1
    assert result["acceptance"]["projects_completed"] == 1
    assert result["acceptance"]["u1_verified"] == 1
    assert result["acceptance"]["u3_verified"] == 1
    assert result["acceptance"]["storage_verified"] is True

    from platform_core.legacy_migration_center_api import legacy_migration_center_router
    monkeypatch.setenv("MC_MIGRATION_POSTGRES_DSN", pg.get_uri())
    router = legacy_migration_center_router(
        data_dir=tmp_path,
        task_repository_factory=lambda: None,
        task_artifacts_factory=lambda: None,
        authorize=lambda _request: "test-operator",
    )
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    app = FastAPI()
    app.include_router(router)
    state = TestClient(app).get("/api/v63/migration-center/preflight").json()
    assert state["reachable"] is True, state
    assert state["schemas"] == {"algorithm": True, "storage": True, "u3": True}, state
