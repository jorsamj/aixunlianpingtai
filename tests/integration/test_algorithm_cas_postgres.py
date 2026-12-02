"""PostgreSQL must apply the same current-pointer CAS as SQLite.

The behavioural matrix runs only with a disposable PostgreSQL DSN; without one the
module skips, and the source-parity guard below still runs everywhere.
"""

import io
import os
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
    # The retired conditions mixed row existence into the pointer CAS.
    for retired in (
        "if persisted_current and persisted_current != expected:",
        "if persisted_current or any_version is not None:",
        "if persisted_current or cursor.fetchone() is not None:",
    ):
        assert retired not in sqlite
        assert retired not in postgres
    assert "SELECT 1 FROM algorithm_versions WHERE algorithm_id=? LIMIT 1" not in postgres


@pytest.mark.skipif(not os.environ.get(_DSN_ENV) or psycopg is None,
                    reason=f"{_DSN_ENV} with psycopg is required for the PostgreSQL CAS matrix")
def test_postgres_pointer_cas_matrix():
    from platform_core.algorithm_postgres_store import AlgorithmPostgresStore

    store = AlgorithmPostgresStore(os.environ[_DSN_ENV], project_id="cas-matrix")
    store.ensure_ready()
    store.replace_all([{
        "id": "a", "name": "CAS", "current_version_id": None,
        "versions": [
            {"id": "v3", "training_status": "SUCCEEDED", "artifact_verified": True,
             "trainable": True, "framework": "ultralytics"},
            {"id": "v5", "training_status": "SUCCEEDED", "artifact_verified": True,
             "trainable": True, "framework": "ultralytics"},
        ],
    }])
    from platform_core.errors import PlatformError

    version = {"training_status": "SUCCEEDED", "artifact_verified": True,
               "trainable": True, "framework": "ultralytics"}

    # current=NULL with historical rows present and expected=NULL must succeed:
    # the pointer, not the rows, is the CAS subject.
    store.attach_version_if_current("a", {"id": "n0", "task_id": "t0", **version},
                                    expected_current_version_id=None)
    assert store.read_one("a")["current_version_id"] == "n0"
    store.patch_algorithm("a", {"current_version_id": None})
    with pytest.raises(PlatformError):
        store.attach_version_if_current("a", {"id": "n1", "task_id": "t1", **version},
                                        expected_current_version_id="v3")
    store.patch_algorithm("a", {"current_version_id": "v5"})
    with pytest.raises(PlatformError):
        store.attach_version_if_current("a", {"id": "n2", "task_id": "t2", **version},
                                        expected_current_version_id=None)
    with pytest.raises(PlatformError):
        store.attach_version_if_current("a", {"id": "n3", "task_id": "t3", **version},
                                        expected_current_version_id="v3")
    store.attach_version_if_current("a", {"id": "n4", "task_id": "t4", **version},
                                    expected_current_version_id="v5")
    assert store.read_one("a")["current_version_id"] == "n4"


def test_cas_guard_file_exists():
    assert pathlib.Path("tests/integration/test_algorithm_cas_postgres.py").is_file()
