from pathlib import Path

from platform_core import legacy_migration_center


def test_scan_aggregates_project_counts_and_records_errors(tmp_path: Path, monkeypatch):
    (tmp_path / "projects" / "p1").mkdir(parents=True)
    (tmp_path / "projects" / "p2").mkdir(parents=True)
    (tmp_path / "projects" / "p1" / "materials.sqlite3").write_bytes(b"")
    (tmp_path / "projects" / "p2" / "materials.sqlite3").write_bytes(b"")

    def fake_export(project_dir, project_id):
        if project_id == "p2":
            raise RuntimeError("broken annotation store")
        return {"counts": {"materials.materials": 3, "annotations.annotations": 2}, "owner_revision": 7}

    monkeypatch.setattr(legacy_migration_center, "export_project_snapshot", fake_export)
    result = legacy_migration_center.scan(tmp_path)
    assert result["project_count"] == 2
    assert result["totals"]["materials.materials"] == 3
    assert result["totals"]["annotations.annotations"] == 2
    assert next(row for row in result["projects"] if row["project_id"] == "p2")["status"] == "UNREADABLE"
    assert result["storage"]["status"] == "ABSENT"


def test_migrate_requires_dsn(tmp_path: Path):
    import pytest
    with pytest.raises(ValueError):
        legacy_migration_center.migrate(tmp_path, dsn="", task_id="t1")


def test_backup_project_copies_sqlite_databases_consistently(tmp_path: Path):
    import sqlite3
    from platform_core.legacy_migration_center import backup_project
    project = tmp_path / "projects" / "p1"
    project.mkdir(parents=True)
    with sqlite3.connect(project / "materials.sqlite3") as database:
        database.execute("CREATE TABLE materials (id TEXT PRIMARY KEY)")
        database.execute("INSERT INTO materials VALUES ('m1')")
        database.commit()
    manifest = backup_project(project, tmp_path / "backup")
    assert manifest["project_id"] == "p1"
    assert manifest["databases"][0]["database"] == "materials.sqlite3"
    with sqlite3.connect(tmp_path / "backup" / "materials.sqlite3") as database:
        assert database.execute("SELECT COUNT(*) FROM materials").fetchone()[0] == 1


def test_migration_refuses_when_backup_space_is_insufficient(tmp_path: Path, monkeypatch):
    import sqlite3
    import pytest
    from types import SimpleNamespace
    project = tmp_path / "projects" / "p1"
    project.mkdir(parents=True)
    with sqlite3.connect(project / "materials.sqlite3") as database:
        database.execute("CREATE TABLE materials (id TEXT PRIMARY KEY)")
        database.commit()
    monkeypatch.setattr(legacy_migration_center.shutil, "disk_usage", lambda _path: SimpleNamespace(free=1))
    with pytest.raises(ValueError, match="insufficient backup space"):
        legacy_migration_center.migrate(tmp_path, dsn="postgresql://unused", task_id="t1", project_ids=["p1"])


def test_migration_rejects_unknown_projects_before_touching_postgres(tmp_path: Path):
    import pytest
    with pytest.raises(ValueError, match="unknown migration project"):
        legacy_migration_center.migrate(
            tmp_path, dsn="postgresql://unused", task_id="t1", project_ids=["missing"],
        )


def test_migration_refuses_a_checkpoint_from_another_task(tmp_path: Path):
    import json
    import pytest
    checkpoint = tmp_path / "migration_center" / "t1.json"
    checkpoint.parent.mkdir(parents=True)
    checkpoint.write_text(json.dumps({"task_id": "other", "completed": {}}), encoding="utf-8")
    with pytest.raises(ValueError, match="does not belong to this task"):
        legacy_migration_center.migrate(
            tmp_path, dsn="postgresql://unused", task_id="t1", project_ids=[],
        )


def test_list_project_ids_is_not_capped_by_the_scan_page(tmp_path: Path):
    from platform_core.legacy_migration_center import list_project_ids

    for index in range(3):
        (tmp_path / "projects" / f"p{index}").mkdir(parents=True)
    (tmp_path / "projects" / "not-a-project.txt").write_text("x", encoding="utf-8")
    assert list_project_ids(tmp_path) == ["p0", "p1", "p2"]
    assert list_project_ids(tmp_path / "missing") == []


def test_resume_checkpoint_keeps_completed_and_drops_stale_failures(tmp_path: Path):
    from platform_core.legacy_migration_center import load_checkpoint, seed_resume_checkpoint

    previous = {
        "task_id": "migration_old",
        "completed": {"p1": {"verified": True}},
        "failed": {"p2": "boom"},
    }
    assert seed_resume_checkpoint(tmp_path, "migration_new", previous) == 1
    state = load_checkpoint(tmp_path, "migration_new")
    assert state["completed"] == {"p1": {"verified": True}}
    assert state["failed"] == {}
    assert load_checkpoint(tmp_path, "missing") is None

def test_resume_binding_requires_same_target_database_and_source_revision():
    from platform_core.legacy_migration_center import (
        resume_entry_matches, target_database_fingerprint,
    )

    first = target_database_fingerprint("postgresql://db/app-a")
    second = target_database_fingerprint("postgresql://db/app-b")
    assert first != second
    assert "postgresql" not in first

    entry = {"target_fingerprint": first, "source_revision": "rev-1"}
    assert resume_entry_matches(entry, target_fingerprint=first, source_revision="rev-1") is True
    # Another target database or changed source data must be re-imported.
    assert resume_entry_matches(entry, target_fingerprint=second, source_revision="rev-1") is False
    assert resume_entry_matches(entry, target_fingerprint=first, source_revision="rev-2") is False
    # Legacy checkpoints without the evidence are never skipped.
    assert resume_entry_matches({"completed": True}, target_fingerprint=first, source_revision="rev-1") is False


def test_seed_resume_checkpoint_records_the_target_database_identity(tmp_path: Path):
    from platform_core.legacy_migration_center import (
        load_checkpoint, seed_resume_checkpoint,
    )

    seed_resume_checkpoint(
        tmp_path, "migration_new",
        {"task_id": "migration_old", "completed": {"p1": {}}, "failed": {"p2": "boom"}},
        target_fingerprint="fp-target",
    )
    state = load_checkpoint(tmp_path, "migration_new")
    assert state["target_fingerprint"] == "fp-target"
    assert state["completed"] == {"p1": {}}
    assert state["failed"] == {}

def test_resume_requires_the_target_to_still_match_the_source(tmp_path: Path):
    from platform_core.legacy_migration_center import target_still_matches

    project = tmp_path / "p1"
    project.mkdir()

    assert target_still_matches(
        object(), project, "p1",
        exporter=lambda _dir, _pid: {"counts": {"material": 3}},
        target_reader=lambda _conn, _pid: {"counts": {"material": 3}},
        reconciler=lambda _source, _target: {"same": True},
    ) is True
    assert target_still_matches(
        object(), project, "p1",
        exporter=lambda _dir, _pid: {"counts": {"material": 3}},
        target_reader=lambda _conn, _pid: {"counts": {"material": 0}},
        reconciler=lambda _source, _target: {"same": False},
    ) is False

    def missing_target(*_args, **_kwargs):
        raise RuntimeError("target rows were removed")

    # An unverifiable target must be re-imported, never resumed by its mark.
    assert target_still_matches(
        object(), project, "p1",
        exporter=lambda _dir, _pid: {"counts": {"material": 3}},
        target_reader=missing_target,
    ) is False

def test_pg_authority_projects_are_marked_and_never_reimported(tmp_path: Path):
    from platform_core.legacy_migration_center import project_pg_authority, scan
    from platform_core.material_repository import write_material_store_admission

    data = tmp_path / "data"
    plain = data / "projects" / "plain"
    switched = data / "projects" / "switched"
    plain.mkdir(parents=True)
    switched.mkdir(parents=True)
    (plain / "materials.sqlite3").write_bytes(b"")
    (switched / "materials.sqlite3").write_bytes(b"")

    assert project_pg_authority(plain) is False
    write_material_store_admission(
        switched, dsn="postgresql://db/app", operator="ops", reason="cutover",
    )
    assert project_pg_authority(switched) is True

    report = scan(data)
    rows = {row["project_id"]: row for row in report["projects"]}
    assert rows["plain"]["pg_authority"] is False
    assert rows["switched"]["pg_authority"] is True

def test_scan_distinguishes_missing_and_unreadable_owners(tmp_path: Path):
    from platform_core.legacy_migration_center import scan

    data = tmp_path / "data"
    empty = data / "projects" / "empty"
    broken = data / "projects" / "broken"
    empty.mkdir(parents=True)
    broken.mkdir(parents=True)
    (broken / "materials.sqlite3").write_bytes(b"not a sqlite database")

    report = scan(data)
    rows = {row["project_id"]: row for row in report["projects"]}
    assert rows["empty"]["status"] == "NO_OWNER"
    assert rows["empty"]["owner"] is False
    assert rows["empty"]["error"] == ""
    assert rows["broken"]["status"] == "UNREADABLE"
    assert rows["broken"]["owner"] is True
    assert rows["broken"]["error"]

def test_scan_reports_migration_and_takeover_state(tmp_path: Path):
    import json as _json

    from platform_core.legacy_migration_center import scan

    data = tmp_path / "data"
    for project in ("done", "failed", "protected", "pending"):
        (data / "projects" / project).mkdir(parents=True)
    checkpoints = data / "migration_center" / "checkpoints"
    checkpoints.mkdir(parents=True)
    (checkpoints / "m1.json").write_text(_json.dumps({
        "task_id": "m1",
        "completed": {"done": {"verified": True}},
        "failed": {"failed": "boom"},
        "authority_protected": ["protected"],
    }), encoding="utf-8")

    rows = {row["project_id"]: row for row in scan(data)["projects"]}
    assert rows["done"]["migration"]["state"] == "completed"
    assert rows["failed"]["migration"]["state"] == "failed"
    assert rows["protected"]["migration"]["state"] == "protected"
    assert rows["pending"]["migration"]["state"] == "pending"
    assert rows["done"]["migration"]["task_id"] == "m1"

def test_authority_state_never_treats_a_broken_admission_as_sqlite(tmp_path: Path):
    from platform_core.legacy_migration_center import (
        project_authority_state, project_pg_authority,
    )

    project = tmp_path / "p1"
    project.mkdir()
    assert project_authority_state(project) == "sqlite"
    (project / "material_store_admission.json").write_text("{not json", encoding="utf-8")
    assert project_authority_state(project) == "corrupt"
    assert project_pg_authority(project) is False


def test_storage_and_algorithm_authority_checks(tmp_path: Path, monkeypatch):
    import platform_core.algorithm_cutover as algorithm_cutover
    import platform_core.storage_source_cutover as storage_cutover

    from platform_core.legacy_migration_center import (
        algorithm_pg_authority, storage_pg_authority,
    )

    monkeypatch.setattr(storage_cutover, "cutover_status", lambda _path: {"state": "POSTGRES"})
    assert storage_pg_authority(tmp_path / "storage.sqlite3") is True
    monkeypatch.setattr(storage_cutover, "cutover_status", lambda _path: {"state": "SQLITE"})
    assert storage_pg_authority(tmp_path / "storage.sqlite3") is False

    monkeypatch.setattr(
        algorithm_cutover, "cutover_status",
        lambda _connection, _project: {"authoritative_provider": "postgresql"},
    )
    assert algorithm_pg_authority(object(), "p1") is True
    monkeypatch.setattr(
        algorithm_cutover, "cutover_status",
        lambda _connection, _project: {"authoritative_provider": "sqlite"},
    )
    assert algorithm_pg_authority(object(), "p1") is False
