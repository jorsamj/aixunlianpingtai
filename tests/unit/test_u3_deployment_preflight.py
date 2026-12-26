from pathlib import Path

from platform_core.annotation_repository import AnnotationRepository
from platform_core.material_repository import MaterialRepository
from platform_core.u3_deployment_preflight import preflight, rollback_readiness


def test_preflight_fails_closed_without_postgres_or_projects(tmp_path):
    result = preflight(tmp_path / "data", "")
    assert result["status"] == "BLOCKED"
    assert "PG_UNAVAILABLE" in result["blockers"]
    assert "NO_PROJECTS" in result["blockers"]
    assert result["writes_performed"] is False
    assert result["read_switch_enabled"] is False


def test_rollback_readiness_keeps_sqlite_owner_with_pg_unavailable(tmp_path):
    data_dir = tmp_path / "data"
    project = data_dir / "projects" / "p1"
    MaterialRepository(project)
    AnnotationRepository(project)
    result = preflight(data_dir, "")
    assert result["projects"]["p1"]["status"] == "AVAILABLE"
    rollback = rollback_readiness(data_dir, "")
    assert rollback["sqlite_owner_available"] is True
    assert rollback["read_switch_enabled"] is False
    assert rollback["keep_owner_data"] is True
    assert rollback["ready"] is False


def test_preflight_rejects_missing_retirement_ledger(tmp_path):
    import sqlite3

    data_dir = tmp_path / "data"
    project = data_dir / "projects" / "p1"
    MaterialRepository(project)
    AnnotationRepository(project)
    with sqlite3.connect(project / "materials.sqlite3") as database:
        database.execute("DROP TABLE material_retirements")
    result = preflight(data_dir, "")
    assert result["projects"]["p1"]["status"] == "INCOMPLETE"
    assert result["projects"]["p1"]["reason"] == "MATERIAL_TABLES_MISSING"


def test_preflight_reports_registered_project_with_missing_material_database(tmp_path, monkeypatch):
    from platform_core import u3_deployment_preflight as checker

    projects = tmp_path / "projects"
    healthy = projects / "p1"
    MaterialRepository(healthy)
    AnnotationRepository(healthy)
    incomplete = projects / "p2"
    incomplete.mkdir()
    (incomplete / "meta.json").write_text('{"id":"p2"}', encoding="utf-8")
    (projects / "unrelated").mkdir()
    monkeypatch.setattr(checker, "_pg_state", lambda _: {
        "status": "AVAILABLE", "supports_u3": True, "projection_tables": True,
    })
    result = preflight(tmp_path, "")
    assert result["status"] == "BLOCKED"
    assert result["blockers"] == ["OWNER_UNREADABLE:p2"]
    assert set(result["projects"]) == {"p1", "p2"}
    assert result["projects"]["p2"]["reason"] == "SQLITE_OWNER_MISSING"
    assert rollback_readiness(tmp_path, "")["ready"] is False
    assert not (incomplete / "materials.sqlite3").exists()


def test_preflight_and_rollback_refuse_an_incomplete_project_scan(tmp_path, monkeypatch):
    from platform_core import u3_deployment_preflight as checker

    data_dir = tmp_path / "data"
    for project_id in ("p1", "p2"):
        project = data_dir / "projects" / project_id
        MaterialRepository(project)
        AnnotationRepository(project)
    result = preflight(data_dir, "", max_projects=1)
    assert result["status"] == "BLOCKED"
    assert "PROJECT_SCAN_UNBOUNDED:2" in result["blockers"]
    assert result["writes_performed"] is False
    monkeypatch.setattr(checker, "_pg_state", lambda _: {
        "status": "AVAILABLE", "supports_u3": True, "projection_tables": True,
    })
    monkeypatch.setattr(checker, "preflight", lambda root, dsn: preflight(root, dsn, max_projects=1))
    rollback = rollback_readiness(data_dir, "")
    assert rollback["sqlite_owner_available"] is False
    assert rollback["ready"] is False


def test_preflight_rejects_unsupported_owner_schema(tmp_path):
    import sqlite3

    data_dir = tmp_path / "data"
    project = data_dir / "projects" / "p1"
    MaterialRepository(project)
    AnnotationRepository(project)
    with sqlite3.connect(project / "materials.sqlite3") as database:
        database.execute("PRAGMA user_version=1")
    result = preflight(data_dir, "")
    assert result["projects"]["p1"]["status"] == "INCOMPLETE"
    assert result["projects"]["p1"]["reason"] == "MATERIAL_SCHEMA_UNSUPPORTED"
