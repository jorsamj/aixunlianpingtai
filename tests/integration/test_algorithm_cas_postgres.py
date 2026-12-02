"""PostgreSQL must apply the same current-pointer CAS as SQLite.

Behavioural matrix runs against the real CI PostgreSQL service through the real
cutover admission contract (a test may not bypass it); the structural guard runs
everywhere so the retired predicates cannot come back unnoticed.
"""

import io
import os
import tempfile
import pathlib

import pytest

_DSN_ENV = "MC_TEST_POSTGRES_DSN"

try:
    import psycopg  # noqa: F401
except Exception:  # pragma: no cover - optional dependency
    psycopg = None


def test_both_stores_gate_on_the_same_pointer_predicate():
    """A structural guard: neither store may resurrect the old conditions."""
    sqlite = io.open("platform_core/algorithm_sql_store.py", encoding="utf-8").read()
    postgres = io.open("platform_core/algorithm_postgres_store.py", encoding="utf-8").read()
    predicate = "if expected != persisted_current:"
    assert predicate in sqlite
    assert predicate in postgres
    for retired in (
        "if persisted_current and persisted_current != expected:",
        "if persisted_current or any_version is not None:",
        "if persisted_current or cursor.fetchone() is not None:",
    ):
        assert retired not in sqlite
        assert retired not in postgres


def _requires_pg():
    if not os.environ.get(_DSN_ENV) or psycopg is None:
        pytest.skip(f"{_DSN_ENV} with psycopg is required for the PostgreSQL CAS matrix")


def test_postgres_pointer_cas_matrix():
    _requires_pg()
    from platform_core.algorithm_cutover import admit_cutover
    from platform_core.algorithm_migration import export_source_snapshot, import_snapshot
    from platform_core.algorithm_postgres_schema import ensure_schema
    from platform_core.algorithm_postgres_store import PostgresAlgorithmRepository
    from platform_core.algorithm_sql_store import AlgorithmSqlStore
    from platform_core.errors import PlatformError

    dsn = os.environ[_DSN_ENV]
    root = pathlib.Path(tempfile.mkdtemp(prefix="cas-matrix-"))
    store = AlgorithmSqlStore(root / "cas" / "algorithms.json")
    store.ensure_ready()
    store.replace_all([{
        "id": "a", "name": "CAS", "current_version_id": None,
        "versions": [
            {"id": "v3", "version_name": "3", "training_status": "SUCCEEDED"},
            {"id": "v5", "version_name": "5", "training_status": "SUCCEEDED"},
        ],
    }])
    snapshot = export_source_snapshot(store.db_path, "cas")
    connection = psycopg.connect(dsn, autocommit=False)
    try:
        # The case must initialise its own schema; it may not rely on another
        # test having run first in the same database.
        ensure_schema(connection, allow_upgrade=True)
        import_snapshot(connection, snapshot)
        admitted = admit_cutover(
            connection, db_path=store.db_path, project_id="cas",
            expected_generation=0, operator="cas-matrix", reason="isolated CAS parity",
            acknowledge_unported=True,
        )
        connection.commit()
    finally:
        connection.close()
    assert admitted["admitted"] is True, admitted
    repository = PostgresAlgorithmRepository(dsn, "cas", admission=admitted["admission"])
    # The imported projection really starts with no pointer, so the NULL branch
    # below is exercised rather than assumed.
    assert repository.read_one("a")["current_version_id"] in (None, "")
    version = {"training_status": "SUCCEEDED", "artifact_verified": True,
               "trainable": True, "framework": "ultralytics"}

    # current=NULL + historical rows present + expected=NULL must succeed.
    repository.attach_version_if_current(
        "a", {"id": "n1", "task_id": "t1", **version}, expected_current_version_id=None,
    )
    assert repository.read_one("a")["current_version_id"] == "n1"

    # expected=v5 while the pointer is n1: refused with the CAS code, and neither
    # the pointer nor the version table changes.
    with pytest.raises(PlatformError) as captured:
        repository.attach_version_if_current(
            "a", {"id": "n2", "task_id": "t2", **version}, expected_current_version_id="v5",
        )
    assert captured.value.code == "ALGORITHM_VERSION_CONFLICT"
    after = repository.read_one("a")
    assert after["current_version_id"] == "n1"
    assert "n2" not in {row["id"] for row in after["versions"]}

    # Move the pointer through the repository, then expected=NULL must be refused.
    repository.patch_algorithm("a", {"current_version_id": "v5"})
    with pytest.raises(PlatformError) as captured_null:
        repository.attach_version_if_current(
            "a", {"id": "n3", "task_id": "t3", **version}, expected_current_version_id=None,
        )
    assert captured_null.value.code == "ALGORITHM_VERSION_CONFLICT"
    assert repository.read_one("a")["current_version_id"] == "v5"

    # expected equals the stored pointer: allowed.
    repository.attach_version_if_current(
        "a", {"id": "n4", "task_id": "t4", **version}, expected_current_version_id="v5",
    )
    assert repository.read_one("a")["current_version_id"] == "n4"
