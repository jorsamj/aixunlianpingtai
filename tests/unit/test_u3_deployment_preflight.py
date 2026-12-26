from contextlib import nullcontext
import sys
from types import SimpleNamespace

import pytest

from platform_core.annotation_repository import AnnotationRepository
from platform_core.material_repository import MaterialRepository
from platform_core.u3_deployment_preflight import preflight, rollback_readiness
from platform_core.u3_shadow import SCHEMA_VERSION, schema_checksum_for


def test_preflight_fails_closed_without_postgres_or_projects(tmp_path):
    result = preflight(tmp_path / "data", "")
    assert result["status"] == "BLOCKED"
    assert "PG_UNAVAILABLE" in result["blockers"]
    assert "NO_PROJECTS" in result["blockers"]
    assert result["writes_performed"] is False
    assert result["read_switch_enabled"] is False


@pytest.mark.parametrize("defect, blocker", [
    ("missing_pool", "PG_U3_TABLES_MISSING"),
    ("future_schema", "PG_SCHEMA_VERSION_TOO_NEW"),
    ("changed_checksum", "PG_SCHEMA_CHECKSUM_MISMATCH"),
    ("none", None),
])
def test_preflight_requires_the_supported_projection_schema(tmp_path, monkeypatch, defect, blocker):
    project = tmp_path / "projects" / "p1"
    MaterialRepository(project)
    AnnotationRepository(project)
    version = SCHEMA_VERSION + (defect == "future_schema")
    commands = []

    class Cursor:
        def execute(self, sql, params=()):
            commands.append(sql)
            self.sql = sql
            self.params = params

        def fetchone(self):
            if "max(version)" in self.sql:
                return (version, 1)
            table = self.params[0].split(".")[-1]
            return (None if defect == "missing_pool" and table == "negative_pool_link" else table,)

        def fetchall(self):
            assert "version,checksum" in self.sql
            return [(version, "broken" if defect == "changed_checksum" else schema_checksum_for(version))]

    pg = SimpleNamespace(transaction=nullcontext, execute=commands.append, cursor=lambda: nullcontext(Cursor()))
    monkeypatch.setitem(sys.modules, "psycopg", SimpleNamespace(connect=lambda *_, **__: nullcontext(pg)))
    report = preflight(tmp_path, "isolated")
    assert commands[0] == "SET TRANSACTION READ ONLY"
    assert all(command.startswith("SELECT ") for command in commands[1:])
    assert report["status"] == ("BLOCKED" if blocker else "READY")
    assert report["blockers"] == ([blocker] if blocker else [])
    assert report["writes_performed"] is False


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
        "migration_checksums_match": True,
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
        "migration_checksums_match": True,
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
