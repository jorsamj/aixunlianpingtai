from pathlib import Path

from platform_core.algorithm_sql_store import AlgorithmSqlStore
from platform_core.legacy_migration_center import migrate


def test_combined_u1_u3_migration_runs_on_postgres(pg, tmp_path: Path):
    project = tmp_path / "projects" / "p1"
    project.mkdir(parents=True)
    store = AlgorithmSqlStore(project / "algorithms.json")
    store.ensure_ready()
    store.create_algorithm({"id": "a1", "name": "A1", "algorithm_type": "yolo_ultralytics"})
    store.attach_version("a1", {"id": "v1", "version_name": "v1"})

    result = migrate(tmp_path, dsn=pg.get_uri(), task_id="mig1")

    assert result["ok"] is True, result
    assert result["completed"] == 1
