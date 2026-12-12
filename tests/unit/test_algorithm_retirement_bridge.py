"""A5/A6: retirement state inside the algorithm authority database."""

import sqlite3
from pathlib import Path

import pytest

from platform_core.algorithm_retirement_bridge import (
    algorithm_revision,
    authoritative_previous_version_id,
    bump_algorithm_revision,
    ensure_authority_schema,
    is_version_retired,
    prepare_retirement,
    retirement_tombstone,
)
from platform_core.algorithm_sql_store import AlgorithmSqlStore
from platform_core.errors import PlatformError
from platform_core.version_retirement_store import RetirementStore

CLOCK = "2026-12-02T00:00:00+00:00"


def _store(tmp_path: Path) -> AlgorithmSqlStore:
    store = AlgorithmSqlStore(tmp_path / "algorithms.json")
    store.ensure_ready()
    return store


def _seed(store: AlgorithmSqlStore, *, current=None, versions=("5.0.0", "4.0.0")):
    ordered = sorted(versions, key=lambda value: [int(part) for part in value.split(".")])
    rows = [
        {"id": f"v{index + 1}", "version_name": f"M{no}", "version_no": no,
         "training_status": "SUCCEEDED", "artifact_verified": True, "trainable": True,
         "framework": "ultralytics"}
        for index, no in enumerate(ordered)
    ]
    current = current or f"v{len(rows)}"
    store.replace_all([{
        "id": "a", "name": "绠楁硶A", "current_version_id": current, "versions": rows,
    }])
    return current


def _request(store: AlgorithmSqlStore, *, operation_id="op-1", fingerprint="fp-1",
             target="", retirement=""):
    current = str(store.read_one("a")["current_version_id"] or "")
    versions = list(store.read_one("a")["versions"])
    previous = authoritative_previous_version_id(versions, current)
    retirement_store = RetirementStore(store.db_path, clock=lambda: CLOCK)
    retirement_store.ensure_ready()
    return retirement_store.request_operation(
        project_id=store.project_id, algorithm_id="a", action="rollback",
        retirement_version_id=retirement or current,
        target_version_id=target or previous,
        expected_current_version_id=current, request_fingerprint=fingerprint,
        operation_id=operation_id,
    )


def _preflight(store, operation_id="op-1"):
    with sqlite3.connect(store.db_path) as connection:
        connection.execute(
            "UPDATE version_retirements SET stage='PREFLIGHTED' WHERE operation_id=?",
            (operation_id,),
        )


def test_v1_database_upgrades_in_place(tmp_path):
    path = tmp_path / "old.sqlite3"
    with sqlite3.connect(path) as connection:
        connection.executescript(
            """
            CREATE TABLE retirement_meta (name TEXT PRIMARY KEY, value TEXT NOT NULL,
              updated_at TEXT NOT NULL);
            CREATE TABLE version_retirements (
              operation_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, algorithm_id TEXT NOT NULL,
              action TEXT NOT NULL, retirement_version_id TEXT NOT NULL,
              target_version_id TEXT NOT NULL DEFAULT '',
              expected_current_version_id TEXT NOT NULL DEFAULT '',
              expected_algorithm_revision INTEGER NOT NULL DEFAULT 0,
              request_fingerprint TEXT NOT NULL, operator TEXT NOT NULL DEFAULT '',
              stage TEXT NOT NULL, gate_state TEXT NOT NULL DEFAULT '',
              fence_token TEXT NOT NULL, lease_owner TEXT NOT NULL DEFAULT '',
              lease_expires_at TEXT NOT NULL DEFAULT '', plan_json TEXT NOT NULL DEFAULT '{}',
              remote_receipts_json TEXT NOT NULL DEFAULT '[]',
              last_error TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL,
              updated_at TEXT NOT NULL);
            CREATE TABLE mutation_reservations (
              reservation_id TEXT PRIMARY KEY, project_id TEXT NOT NULL,
              algorithm_id TEXT NOT NULL, writer TEXT NOT NULL, kind TEXT NOT NULL,
              state TEXT NOT NULL, steps_json TEXT NOT NULL DEFAULT '[]',
              evidence_json TEXT NOT NULL DEFAULT '{}', expires_at TEXT NOT NULL,
              created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
            INSERT INTO retirement_meta VALUES('d2_schema','1', '2026-01-01T00:00:00+00:00');
            INSERT INTO version_retirements VALUES(
              'old-op','p','a','rollback','v5','v4','v5',0,'fp','','PREPARED','RETIRING',
              'tok','w1','2026-01-01T00:10:00+00:00','{}','[]','','2026-01-01T00:00:00+00:00',
              '2026-01-01T00:00:00+00:00');
            INSERT INTO mutation_reservations VALUES(
              'old-res','p','a','durable','archive','ACTIVE','["artifact"]','{}',
              '2026-01-01T00:10:00+00:00','2026-01-01T00:00:00+00:00',
              '2026-01-01T00:00:00+00:00');
            """
        )
    store = RetirementStore(path, clock=lambda: CLOCK)
    store.ensure_ready()
    assert store.schema_version() == "3"
    columns = {row[1] for row in sqlite3.connect(path).execute(
        "PRAGMA table_info(mutation_reservations)").fetchall()}
    assert {"owner", "token"} <= columns
    # Historical records survive and an unresolved reservation still blocks.
    assert store.get_operation(project_id="p", operation_id="old-op")["stage"] == "PREPARED"
    reservations = store.reservation_list(project_id="p", algorithm_id="a")
    assert reservations[0]["state"] == "ACTIVE"
    store.ensure_ready()  # idempotent
    assert store.schema_version() == "3"


def test_unknown_newer_schema_is_refused(tmp_path):
    path = tmp_path / "newer.sqlite3"
    store = RetirementStore(path, clock=lambda: CLOCK)
    store.ensure_ready()
    with sqlite3.connect(path) as connection:
        connection.execute("UPDATE retirement_meta SET value='99' WHERE name='d2_schema'")
    with pytest.raises(PlatformError) as captured:
        store.ensure_ready()
    assert captured.value.code == "RETIREMENT_SCHEMA_UNSUPPORTED"


def test_authority_schema_adds_revision_and_tables(tmp_path):
    store = _store(tmp_path)
    with sqlite3.connect(store.db_path) as connection:
        tables = {row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        columns = {row[1] for row in connection.execute("PRAGMA table_info(algorithms)").fetchall()}
    assert {"version_retirements", "mutation_reservations"} <= tables
    assert "algorithm_revision" in columns


def test_revision_increments_inside_the_writer_transaction(tmp_path):
    store = _store(tmp_path)
    _seed(store)
    with sqlite3.connect(store.db_path) as connection:
        start = algorithm_revision(connection, store.project_id, "a")
        connection.execute("BEGIN IMMEDIATE")
        bumped = bump_algorithm_revision(connection, store.project_id, "a")
        connection.commit()
    assert bumped == start + 1


def test_adjacent_previous_version_uses_business_numbers():
    versions = [
        {"id": "v1", "version_no": "5.0.0"}, {"id": "v2", "version_no": "3.0.0"},
        {"id": "v3", "version_no": "1.0.0"},
    ]
    assert authoritative_previous_version_id(versions, "v1") == "v2"
    # Gaps are legal: V5's adjacent predecessor is V3, never V1.
    assert authoritative_previous_version_id(versions, "v2") == "v3"
    assert authoritative_previous_version_id(versions, "v3") == ""
    # The persisted current decides the position, not the highest number.
    assert authoritative_previous_version_id(versions, "v2") == "v3"
    with pytest.raises(PlatformError) as missing:
        authoritative_previous_version_id(versions, "v9")
    assert missing.value.code == "ALGORITHM_CURRENT_VERSION_MISSING"


def test_prepare_commits_gate_in_the_authority_transaction(tmp_path):
    store = _store(tmp_path)
    _seed(store)  # current v1 (5.0.0), previous v2 (4.0.0)
    _request(store)
    _preflight(store)
    with sqlite3.connect(store.db_path) as connection:
        revision = algorithm_revision(connection, store.project_id, "a")
    with sqlite3.connect(store.db_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        prepared = prepare_retirement(
            connection, project_id=store.project_id, algorithm_id="a",
            operation_id="op-1", expected_current_version_id="v2",
            expected_algorithm_revision=revision, lease_owner="worker-1",
            fence_token="tok-1", lease_expires_at="2026-12-02T00:05:00+00:00", now=CLOCK,
        )
        connection.commit()
    assert prepared["stage"] == "PREPARED"
    assert prepared["gate_state"] == "RETIRING"
    with sqlite3.connect(store.db_path) as connection:
        tombstone = retirement_tombstone(
            connection, project_id=store.project_id, algorithm_id="a", version_id="v2",
        )
        retired = is_version_retired(
            connection, project_id=store.project_id, algorithm_id="a", version_id="v1",
        )
    assert tombstone is not None and tombstone["state"] == "RETIRING"
    assert tombstone["operation_id"] == "op-1"
    assert retired is False


@pytest.mark.parametrize("override,code", [
    ({"expected_current_version_id": "v9"}, "ALGORITHM_VERSION_CONFLICT"),
    ({"expected_algorithm_revision": 999}, "ALGORITHM_REVISION_CONFLICT"),
])
def test_prepare_rejects_stale_plans_without_writing(tmp_path, override, code):
    store = _store(tmp_path)
    _seed(store)
    _request(store)
    _preflight(store)
    kwargs = {
        "project_id": store.project_id, "algorithm_id": "a", "operation_id": "op-1",
        "expected_current_version_id": "v2", "expected_algorithm_revision": 0,
        "lease_owner": "worker-1", "fence_token": "tok-1",
        "lease_expires_at": "2026-12-02T00:05:00+00:00", "now": CLOCK,
    }
    kwargs.update(override)
    with sqlite3.connect(store.db_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        with pytest.raises(PlatformError) as captured:
            prepare_retirement(connection, **kwargs)
        connection.rollback()
    assert captured.value.code == code
    assert RetirementStore(store.db_path, clock=lambda: CLOCK).get_operation(
        project_id=store.project_id, operation_id="op-1")["stage"] == "PREFLIGHTED"


def test_cross_version_target_is_refused(tmp_path):
    store = _store(tmp_path)
    current = _seed(store, versions=("5.0.0", "4.0.0", "3.0.0"))
    # target v1 is two steps below the current version; the adjacent one is v2
    _request(store, target="v1")
    _preflight(store)
    with sqlite3.connect(store.db_path) as connection:
        revision = algorithm_revision(connection, store.project_id, "a")
        connection.execute("BEGIN IMMEDIATE")
        with pytest.raises(PlatformError) as captured:
            prepare_retirement(
                connection, project_id=store.project_id, algorithm_id="a",
                operation_id="op-1", expected_current_version_id=current,
                expected_algorithm_revision=revision, lease_owner="worker-1",
                fence_token="tok-1", lease_expires_at="2026-12-02T00:05:00+00:00", now=CLOCK,
            )
        connection.rollback()
    assert captured.value.code == "CROSS_VERSION_ROLLBACK_FORBIDDEN"


def test_unresolved_reservation_blocks_prepare(tmp_path):
    store = _store(tmp_path)
    _seed(store)
    _request(store)
    _preflight(store)
    RetirementStore(store.db_path, clock=lambda: CLOCK).reserve(
        project_id=store.project_id, algorithm_id="a", writer="durable",
        kind="training_archive", steps=["artifact"],
    )
    with sqlite3.connect(store.db_path) as connection:
        revision = algorithm_revision(connection, store.project_id, "a")
        connection.execute("BEGIN IMMEDIATE")
        with pytest.raises(PlatformError) as captured:
            prepare_retirement(
                connection, project_id=store.project_id, algorithm_id="a",
                operation_id="op-1", expected_current_version_id="v2",
                expected_algorithm_revision=revision, lease_owner="worker-1",
                fence_token="tok-1", lease_expires_at="2026-12-02T00:05:00+00:00", now=CLOCK,
            )
        connection.rollback()
    assert captured.value.code == "MUTATION_RESERVATION_ACTIVE"
