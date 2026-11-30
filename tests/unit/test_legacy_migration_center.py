from pathlib import Path

from platform_core import legacy_migration_center


def test_scan_aggregates_project_counts_and_records_errors(tmp_path: Path, monkeypatch):
    (tmp_path / "projects" / "p1").mkdir(parents=True)
    (tmp_path / "projects" / "p2").mkdir(parents=True)

    def fake_export(project_dir, project_id):
        if project_id == "p2":
            raise RuntimeError("broken annotation store")
        return {"counts": {"materials.materials": 3, "annotations.annotations": 2}, "owner_revision": 7}

    monkeypatch.setattr(legacy_migration_center, "export_project_snapshot", fake_export)
    result = legacy_migration_center.scan(tmp_path)
    assert result["project_count"] == 2
    assert result["totals"]["materials.materials"] == 3
    assert result["totals"]["annotations.annotations"] == 2
    assert next(row for row in result["projects"] if row["project_id"] == "p2")["status"] == "ERROR"


def test_migrate_requires_dsn(tmp_path: Path):
    import pytest
    with pytest.raises(ValueError):
        legacy_migration_center.migrate(tmp_path, dsn="", task_id="t1")
