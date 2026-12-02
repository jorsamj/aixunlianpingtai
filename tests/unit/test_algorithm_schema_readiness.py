"""Work package A: the authority database upgrades as one complete contract.

``Schema 4`` used to mean "initialized" even after the retirement domain was
added, so an already initialized database silently skipped the new tables and the
per-algorithm revision column. The upgrade also ran ``executescript`` and wrote
the version marker before the retirement DDL, so a mid-upgrade failure could
leave a database that announced itself ready while missing structures.

These contracts cover the real upgrade paths: a pre-retirement schema 4 file, a
schema 4 file that already holds retirement rows (the state the previous build
left behind), a failing upgrade, an incomplete structure, and a newer build.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

import platform_core.algorithm_sql_store as store_module
from platform_core.algorithm_sql_store import AlgorithmSqlStore
from platform_core.errors import PlatformError


def _json_path(tmp_path: Path, name: str = "p-schema") -> Path:
    project = tmp_path / "projects" / name
    project.mkdir(parents=True)
    path = project / "algorithms.json"
    path.write_text("[]", encoding="utf-8")
    return path


def _seeded(json_path: Path) -> AlgorithmSqlStore:
    store = AlgorithmSqlStore(json_path)
    store.ensure_ready()
    store.create_algorithm({"id": "algo-1", "name": "保留算法", "algorithm_type": "yolo"})
    store.attach_version("algo-1", {"id": "ver-1", "version_name": "v1"})
    return store


def _downgrade_to_schema_4(db_path: Path, *, drop_retirement: bool) -> None:
    """Reproduce the database the previous build left behind."""
    with sqlite3.connect(db_path) as connection:
        if drop_retirement:
            connection.execute("DROP TABLE IF EXISTS version_retirements")
            connection.execute("DROP TABLE IF EXISTS mutation_reservations")
            connection.execute("DROP TABLE IF EXISTS retirement_meta")
            connection.execute("ALTER TABLE algorithms DROP COLUMN algorithm_revision")
        connection.execute(
            "UPDATE algorithm_store_meta SET value='4' WHERE key='schema_version'"
        )
        connection.commit()


def _insert_retirement_rows(db_path: Path) -> None:
    with sqlite3.connect(db_path) as connection:
        connection.execute(
            "INSERT INTO version_retirements(operation_id,project_id,algorithm_id,action,"
            "retirement_version_id,target_version_id,expected_current_version_id,"
            "expected_algorithm_revision,request_fingerprint,operator,stage,gate_state,"
            "fence_token,plan_json,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                "op-1", "p-schema", "algo-1", "rollback", "ver-1", "", "ver-1", 0,
                "fingerprint", "operator", "PREFLIGHTED", "", "token", "{}",
                "2026-12-02T00:00:00+00:00", "2026-12-02T00:00:00+00:00",
            ),
        )
        connection.execute(
            "INSERT INTO mutation_reservations(reservation_id,project_id,algorithm_id,"
            "writer,kind,owner,token,state,steps_json,evidence_json,expires_at,"
            "created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                "res-1", "p-schema", "algo-1", "training", "archive", "worker-1", "t1",
                "ACTIVE", "[]", "{}", "2026-12-02T00:00:00+00:00",
                "2026-12-02T00:00:00+00:00", "2026-12-02T00:00:00+00:00",
            ),
        )
        connection.commit()


def _readiness(store: AlgorithmSqlStore) -> bool:
    with sqlite3.connect(store.db_path, timeout=5, isolation_level=None) as connection:
        connection.row_factory = sqlite3.Row
        return store._initialization_complete(connection)


def test_initialized_schema_4_database_is_upgraded_in_place(tmp_path: Path):
    json_path = _json_path(tmp_path)
    store = _seeded(json_path)
    _downgrade_to_schema_4(store.db_path, drop_retirement=True)
    assert _readiness(store) is False, "a schema 4 file must not be reported ready"

    reopened = AlgorithmSqlStore(json_path)
    reopened.ensure_ready()

    assert _readiness(reopened) is True
    with sqlite3.connect(reopened.db_path) as connection:
        meta = dict(connection.execute("SELECT key,value FROM algorithm_store_meta").fetchall())
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        columns = {
            row[1] for row in connection.execute("PRAGMA table_info(algorithms)").fetchall()
        }
        schema_marker = connection.execute(
            "SELECT value FROM retirement_meta WHERE name='d2_schema'"
        ).fetchone()
    assert meta["schema_version"] == str(store_module.SCHEMA_VERSION)
    assert meta["legacy_json_migrated"] == "1"
    assert {"retirement_meta", "version_retirements", "mutation_reservations"} <= tables
    assert "algorithm_revision" in columns
    assert schema_marker is not None and schema_marker[0] == "2"
    # Business data survives the structural upgrade unchanged.
    algorithm = reopened.read_one("algo-1")
    assert algorithm["name"] == "保留算法"
    assert [version["id"] for version in algorithm["versions"]] == ["ver-1"]


def test_upgrade_keeps_existing_retirement_rows_and_unresolved_reservations(tmp_path: Path):
    json_path = _json_path(tmp_path, "p-schema-rows")
    store = _seeded(json_path)
    _insert_retirement_rows(store.db_path)
    # The previous build added the retirement structures without bumping the
    # authority schema version, so the rows already exist at schema 4.
    _downgrade_to_schema_4(store.db_path, drop_retirement=False)

    reopened = AlgorithmSqlStore(json_path)
    reopened.ensure_ready()

    with sqlite3.connect(reopened.db_path) as connection:
        stages = connection.execute(
            "SELECT operation_id, stage FROM version_retirements"
        ).fetchall()
        reservations = connection.execute(
            "SELECT reservation_id, state, owner, token FROM mutation_reservations"
        ).fetchall()
    assert stages == [("op-1", "PREFLIGHTED")]
    assert reservations == [("res-1", "ACTIVE", "worker-1", "t1")]
    assert _readiness(reopened) is True


def test_failed_upgrade_leaves_no_ready_marker_and_recovers_on_restart(
    tmp_path: Path, monkeypatch,
):
    json_path = _json_path(tmp_path, "p-schema-failure")
    store = _seeded(json_path)
    _downgrade_to_schema_4(store.db_path, drop_retirement=True)

    def broken(_connection, *, now):
        raise RuntimeError("simulated failure after the base DDL")

    monkeypatch.setattr(
        "platform_core.algorithm_retirement_bridge.ensure_authority_schema", broken,
    )
    with pytest.raises(RuntimeError):
        AlgorithmSqlStore(json_path).ensure_ready()

    with sqlite3.connect(store.db_path) as connection:
        marker = connection.execute(
            "SELECT value FROM algorithm_store_meta WHERE key='schema_version'"
        ).fetchone()[0]
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
    # Nothing is claimed and nothing half-created survives the rollback.
    assert marker == "4"
    assert "retirement_meta" not in tables
    assert _readiness(store) is False

    monkeypatch.undo()
    recovered = AlgorithmSqlStore(json_path)
    recovered.ensure_ready()
    assert _readiness(recovered) is True


def test_missing_structure_is_not_ready_and_is_repaired(tmp_path: Path):
    json_path = _json_path(tmp_path, "p-schema-incomplete")
    store = _seeded(json_path)
    with sqlite3.connect(store.db_path) as connection:
        connection.execute("DROP TABLE mutation_reservations")
        connection.execute("DROP INDEX IF EXISTS ix_reservation_scope")
        connection.commit()

    assert _readiness(store) is False, "a dropped table must not still read as ready"
    repaired = AlgorithmSqlStore(json_path)
    repaired.ensure_ready()
    assert _readiness(repaired) is True
    with sqlite3.connect(repaired.db_path) as connection:
        objects = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type IN ('table','index')"
            ).fetchall()
        }
    assert {"mutation_reservations", "ix_reservation_scope"} <= objects


def test_newer_database_schema_is_refused(tmp_path: Path):
    json_path = _json_path(tmp_path, "p-schema-newer")
    store = _seeded(json_path)
    with sqlite3.connect(store.db_path) as connection:
        connection.execute(
            "UPDATE algorithm_store_meta SET value=? WHERE key='schema_version'",
            (str(store_module.SCHEMA_VERSION + 1),),
        )
        connection.commit()

    with pytest.raises(PlatformError) as failure:
        AlgorithmSqlStore(json_path).ensure_ready()
    assert failure.value.code == "ALGORITHM_STORE_SCHEMA_NEWER_THAN_BUILD"
    assert failure.value.status_code == 409
