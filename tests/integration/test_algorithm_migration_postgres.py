"""T8.1-T8.3 real PostgreSQL verification for the algorithm domain.

Runs only with an isolated local PostgreSQL (``pgserver`` + ``psycopg`` 3).
Every test uses a throwaway server rooted in a temporary directory; nothing
here points at a shared or production database.
"""
from __future__ import annotations

import copy
import json
import pathlib
import os
import tempfile

import pytest


def _require_or_skip(module_name: str, reason: str):
    """Import a PostgreSQL dependency, or skip - unless CI demands real PG.

    ``MC_REQUIRE_POSTGRES=1`` turns "no PostgreSQL here" into a hard failure, so
    a CI job can never report green by silently skipping the contracts.
    """
    import importlib

    try:
        return importlib.import_module(module_name)
    except ImportError:
        if os.environ.get("MC_REQUIRE_POSTGRES", "").strip() == "1":
            raise RuntimeError(
                f"MC_REQUIRE_POSTGRES=1 but {module_name} is unavailable: {reason}"
            )
        pytest.skip(reason, allow_module_level=True)


psycopg = _require_or_skip("psycopg", "psycopg 3 is required for PostgreSQL provider tests")
_EXTERNAL_DSN_ENV = "MC_TEST_POSTGRES_DSN"

from platform_core.algorithm_cutover import (
    AlgorithmCutoverError,
    MAINTENANCE_POSTGRES_ACTIVE,
    MAINTENANCE_QUIESCING,
    MAINTENANCE_ROLLBACK_APPLIED,
    MAINTENANCE_SOURCE_FROZEN,
    MAINTENANCE_VERIFIED,
    admit_cutover,
    assess_rollback,
    begin_maintenance_window,
    cutover_status,
    freeze_maintenance_source,
    read_maintenance,
    recover_maintenance,
    resume_maintenance,
    rollback,
    switch_maintenance_owner,
    verify_maintenance_window,
)
from platform_core.algorithm_migration import (
    verify_migration,
    AlgorithmMigrationError,
    _scan_secret_material,
    build_report,
    content_digest,
    export_source_snapshot,
    export_source_snapshot_v2,
    import_snapshot,
    run_status,
)
from platform_core.algorithm_postgres_schema import (
    SCHEMA_VERSION,
    AlgorithmSchemaError,
    ensure_schema,
    schema_status,
)
from platform_core.algorithm_postgres_store import (
    PostgresAlgorithmRepository,
    export_target_snapshot,
)
from platform_core.algorithm_repository import (
    AlgorithmAdmissionRequired,
    AlgorithmRepositoryError,
    admission_record_path,
    admission_transition_path,
    open_algorithm_repository,
)
from platform_core.algorithm_shadow import (
    CONTRACT_VERSION_V2,
    AlgorithmShadowError,
    _digest,
    _snapshot_body,
    validate_snapshot,
)
from platform_core.algorithm_sql_store import AlgorithmSqlStore


class _ExternalPostgres:
    """A PostgreSQL server supplied by CI (service container) instead of pgserver."""

    def __init__(self, dsn: str):
        self._dsn = dsn

    def get_uri(self) -> str:
        return self._dsn

    def cleanup(self) -> None:
        # Leave the container as we found it: the contracts create the
        # algorithm schema themselves, so only that schema is removed.
        try:
            with psycopg.connect(self._dsn) as connection:
                with connection.cursor() as cursor:
                    cursor.execute("DROP SCHEMA IF EXISTS w5_algorithm CASCADE")
                connection.commit()
        except Exception:
            pass


@pytest.fixture(scope="module")
def pg():
    external = os.environ.get(_EXTERNAL_DSN_ENV, "").strip()
    if external:
        yield _ExternalPostgres(external)
        return
    pgserver = _require_or_skip(
        "pgserver", "an isolated local PostgreSQL server is required"
    )
    root = pathlib.Path(tempfile.mkdtemp(prefix="t8pg-")) / "data"
    server = pgserver.get_server(root, cleanup_mode="delete")
    try:
        yield server
    finally:
        server.cleanup()


def _rows():
    return [
        {
            "id": "algo-a",
            "name": "鐑熺伀 A",
            "remark": "",
            "industry": "fire",
            "algorithm_type": "yolo_ultralytics",
            "current_version_id": "v-a2",
            "custom_legacy_field": {"nested": [1, None, "x"]},
            "versions": [
                {
                    "id": "v-a1", "version_name": "20260101000000", "training_status": "SUCCEEDED",
                    "stored_path": "oss://bucket/models/a1.pt", "artifact_verified": True,
                    "trainable": False, "created_at": "2026-01-01", "finished_at": None,
                    "metrics": {"map50": 0.5}, "empty_string_field": "",
                },
                {
                    "id": "v-a2", "version_name": "2", "training_status": "SUCCEEDED",
                    "stored_path": None, "created_at": "2026-02-01",
                    "evaluation": {"status": "DONE", "evaluation_id": "e1",
                                   "metrics": {"map50": 0.61}},
                },
            ],
            "external_analyses": [
                {"analysis_id": "an-1", "analysis_name": "A1", "analysis_type": "1",
                 "status": "1", "compute_platform_ids": ["p1", "p2"], "active": True},
                {"analysis_id": "an-2", "analysis_name": "A2", "analysis_type": "0",
                 "status": "0"},
            ],
            "external_analysis_id": "an-1",
        },
        {
            "id": "algo-b", "name": "B", "source_type": "EXTERNAL",
            "provider_type": "CHANG_LIAN", "external_product_id": "prod-1",
            "external_active": 1, "master_data_readonly": 0,
            "current_version_id": None, "versions": [], "external_analyses": [],
        },
    ]


def _store(root: pathlib.Path, project: str, rows=None) -> AlgorithmSqlStore:
    store = AlgorithmSqlStore(root / project / "algorithms.json")
    store.replace_all(rows if rows is not None else _rows())
    return store


def _connect(server):
    return psycopg.connect(server.get_uri())


def _initialized(server):
    with _connect(server) as connection:
        ensure_schema(connection, allow_upgrade=True)


def _import(server, snapshot, **kwargs):
    with _connect(server) as connection:
        return import_snapshot(connection, snapshot, **kwargs)


def test_schema_init_is_explicit_versioned_and_idempotent(pg):
    with _connect(pg) as connection:
        before = schema_status(connection)
        assert before["present"] is False and before["version"] == 0
        with pytest.raises(AlgorithmSchemaError) as error:
            ensure_schema(connection)
        assert error.value.code == "ALGORITHM_PG_SCHEMA_UPGRADE_REQUIRED"

        dry = ensure_schema(connection, allow_upgrade=True, dry_run=True)
        assert dry["applied"] and dry["dry_run"] is True
        assert schema_status(connection)["present"] is False

        applied = ensure_schema(connection, allow_upgrade=True)
        assert [item["version"] for item in applied["applied"]] == list(
            range(1, SCHEMA_VERSION + 1)
        )
        current = schema_status(connection)
        assert current["up_to_date"] is True and current["version"] == SCHEMA_VERSION
        assert current["checksum_mismatch"] == [] and current["missing_tables"] == []

        again = ensure_schema(connection, allow_upgrade=True)
        assert again["already_current"] is True and again["applied"] == []
        assert [row["version"] for row in current["applied"]] == list(
            range(1, SCHEMA_VERSION + 1)
        )


def test_import_is_idempotent_resumable_and_refuses_unsafe_overwrites(pg):
    _initialized(pg)
    store = _store(pathlib.Path(tempfile.mkdtemp(prefix="t8imp-")), "imports")
    snapshot = export_source_snapshot(store.db_path, "imports")
    first = _import(pg, snapshot)
    assert first["action"] == "apply" and first["changed"] is True and first["resumed"] is False

    second = _import(pg, snapshot)
    assert second["action"] == "noop" and second["changed"] is False

    # A newer SQLite revision is applied, a dry run never persists it.
    store.patch_algorithm("algo-a", {"name": "鐑熺伀 A v2"})
    newer = export_source_snapshot(store.db_path, "imports")
    dry = _import(pg, newer, dry_run=True)
    assert dry["action"] == "apply" and dry["dry_run"] is True and dry["changed"] is False
    with _connect(pg) as connection:
        target = export_target_snapshot(connection, "imports")
    assert target["algorithm_revision"] == snapshot["algorithm_revision"]
    assert content_digest(target) == content_digest(snapshot)

    applied = _import(pg, newer)
    assert applied["changed"] is True
    with pytest.raises(AlgorithmMigrationError) as regression:
        _import(pg, snapshot)
    assert regression.value.code == "ALGORITHM_MIGRATION_REVISION_REGRESSION"

    # Same revision, different content can never overwrite the target.
    tampered = copy.deepcopy(newer)
    tampered["tables"]["algorithms"][0]["name"] = "tampered"
    tampered["snapshot_digest"] = _digest(_snapshot_body(
        tampered["project_id"], tampered["algorithm_revision"], tampered["tables"]))
    with pytest.raises(AlgorithmMigrationError) as conflict:
        _import(pg, tampered)
    assert conflict.value.code == "ALGORITHM_MIGRATION_DIGEST_CONFLICT"

    # Interruption evidence: a stale RUNNING row is only taken over with --resume.
    with _connect(pg) as connection:
        connection.execute(
            "INSERT INTO w5_algorithm.migration_run (run_id,project_id,snapshot_digest,"
            "content_digest,algorithm_revision,mode,status,actor,started_at,heartbeat_at) "
            "VALUES ('stale-run',%s,%s,%s,%s,'APPLY','RUNNING','test',"
            "now()-interval '1 hour', now()-interval '1 hour')",
            ("imports", newer["snapshot_digest"], content_digest(newer),
             newer["algorithm_revision"]),
        )
        connection.commit()
    with pytest.raises(AlgorithmMigrationError) as busy:
        _import(pg, newer)
    assert busy.value.code == "ALGORITHM_MIGRATION_RUN_IN_PROGRESS"
    resumed = _import(pg, newer, resume=True)
    assert resumed["resumed"] is True
    with _connect(pg) as connection:
        runs = run_status(connection, "imports")["runs"]
    assert any(row["run_id"] == "stale-run" and row["status"] == "ABORTED" for row in runs)
    assert runs[0]["status"] == "COMPLETED"


def test_report_proves_ids_counts_associations_json_null_and_digest(pg):
    _initialized(pg)
    store = _store(pathlib.Path(tempfile.mkdtemp(prefix="t8rep-")), "reporting")
    snapshot = export_source_snapshot(store.db_path, "reporting")
    _import(pg, snapshot)
    with _connect(pg) as connection:
        target = export_target_snapshot(connection, "reporting")
        report = build_report(snapshot, target, schema=schema_status(connection))
    assert report["verdict"] == "OK", report["blocking_findings"]
    assert all(check["ok"] for check in report["checks"].values())
    assert report["checks"]["primary_keys"]["tables"]["algorithms"]["missing"] == []
    assert report["checks"]["primary_keys"]["tables"]["algorithms"]["extra"] == []
    assert report["checks"]["primary_keys"]["ids_regenerated"] == 0
    assert report["checks"]["revision"]["relation"] == "equal"
    assert report["checks"]["object_references"]["resolved"] is False
    assert report["checks"]["object_references"]["non_string"] == []
    assert len(report["summary_digest"]) == 64
    assert report["source"]["content_digest"] == report["target"]["content_digest"]

    # A regenerated id and a lost empty string are reported, not accepted.
    broken = copy.deepcopy(target)
    broken["tables"]["algorithms"][0]["id"] = "algo-regenerated"
    broken["tables"]["versions"][0]["version_name"] = None
    broken["snapshot_digest"] = _digest(_snapshot_body(
        broken["project_id"], broken["algorithm_revision"], broken["tables"]))
    bad = build_report(snapshot, broken)
    assert bad["verdict"] == "MISMATCH"
    assert "primary_keys" in bad["blocking_findings"]
    assert bad["checks"]["primary_keys"]["ids_regenerated"] >= 1
    assert "null_vs_empty" in bad["blocking_findings"]


def _admitted_repository(server, store, project_id: str):
    """Open the PostgreSQL provider through the real admission contract.

    PostgreSQL writes require an admission; a test may not bypass it, so the
    parity test performs the same isolated cutover admission production uses and
    then opens the repository with that record.
    """
    snapshot = export_source_snapshot(store.db_path, project_id)
    _import(server, snapshot)
    with _connect(server) as connection:
        admitted = admit_cutover(
            connection, db_path=store.db_path, project_id=project_id,
            expected_generation=0, operator="parity-test", reason="isolated parity",
            acknowledge_unported=True,
        )
    assert admitted["admitted"] is True, admitted
    return PostgresAlgorithmRepository(
        server.get_uri(), project_id, admission=admitted["admission"],
    )


def test_read_and_write_parity_with_sqlite_store(pg):
    _initialized(pg)
    root = pathlib.Path(tempfile.mkdtemp(prefix="t8par-"))
    store = AlgorithmSqlStore(root / "parity" / "algorithms.json")
    store.ensure_ready()
    repo = _admitted_repository(pg, store, "parity")
    assert store.read_all() == [] and repo.read_all() == []

    store.create_algorithm({"id": "x1", "name": "X1", "algorithm_type": "yolo_ultralytics"})
    assert repo.create_algorithm(
        {"id": "x1", "name": "X1", "algorithm_type": "yolo_ultralytics"}
    )["id"] == "x1"
    assert store.read_all() == repo.read_all()

    store.attach_version("x1", {"id": "v1", "version_name": "1", "version_no": "1.0.0", "created_at": "2026-01-01"})
    repo.attach_version("x1", {"id": "v1", "version_name": "1", "version_no": "1.0.0", "created_at": "2026-01-01"})
    assert store.read_all() == repo.read_all()
    assert store.algorithm_revision("x1") == repo.algorithm_revision("x1") == 1

    store.attach_version_if_current(
        "x1", {"id": "v2", "version_name": "2", "version_no": "2.0.0", "created_at": "2026-02-01"},
        expected_current_version_id="v1",
    )
    repo.attach_version_if_current(
        "x1", {"id": "v2", "version_name": "2", "version_no": "2.0.0", "created_at": "2026-02-01"},
        expected_current_version_id="v1",
    )
    assert store.read_all() == repo.read_all()

    store.patch_version("x1", "v2", {"training_status": "SUCCEEDED"}, now="2026-02-02")
    repo.patch_version("x1", "v2", {"training_status": "SUCCEEDED"}, now="2026-02-02")
    assert store.read_all() == repo.read_all()

    store.patch_algorithm("x1", {"remark": "note"})
    repo.patch_algorithm("x1", {"remark": "note"})
    assert store.read_all() == repo.read_all()
    assert store.algorithm_revision("x1") == repo.algorithm_revision("x1")
    revision_before_noop = store.algorithm_revision("x1")
    store.patch_algorithm("x1", {"remark": "note"})
    repo.patch_algorithm("x1", {"remark": "note"})
    assert store.algorithm_revision("x1") == repo.algorithm_revision("x1") == revision_before_noop

    operation = {"id": "op-1", "action": "ROLLBACK"}
    removed = store.rollback_version(
        "x1", "v1", expected_current_version_id="v2", operation=operation,
        now="2026-02-03", delete_current_version=False,
    )
    assert repo.rollback_version(
        "x1", "v1", expected_current_version_id="v2", operation=operation,
        now="2026-02-03", delete_current_version=False,
    ) == removed
    assert store.read_all() == repo.read_all()

    store.update_version_operation("x1", "op-1", {"status": "DONE"})
    repo.update_version_operation("x1", "op-1", {"status": "DONE"})
    assert store.read_all() == repo.read_all()

    store.attach_version("x1", {"id": "v3", "version_name": "3", "version_no": "3.0.0", "created_at": "2026-03-01"})
    repo.attach_version("x1", {"id": "v3", "version_name": "3", "version_no": "3.0.0", "created_at": "2026-03-01"})
    store.rollback_version(
        "x1", "v2", expected_current_version_id="v3",
        operation={"id": "op-2", "action": "ROLLBACK"}, now="2026-03-02",
        delete_current_version=False,
    )
    repo.rollback_version(
        "x1", "v2", expected_current_version_id="v3",
        operation={"id": "op-2", "action": "ROLLBACK"}, now="2026-03-02",
        delete_current_version=False,
    )
    store.delete_version_with_operation(
        "x1", "v3", expected_current_version_id="v2",
        operation={"id": "op-3", "action": "DELETE"}, now="2026-03-03",
    )
    repo.delete_version_with_operation(
        "x1", "v3", expected_current_version_id="v2",
        operation={"id": "op-3", "action": "DELETE"}, now="2026-03-03",
    )
    assert store.read_all() == repo.read_all()

    incoming = {
        "prod-9": {
            "id": "ext-9", "name": "EXT 9", "source_type": "EXTERNAL",
            "provider_type": "CHANG_LIAN", "external_product_id": "prod-9",
            "external_analysis_id": "a9",
            "external_analyses": [
                {"analysis_id": "a9", "analysis_type": "1", "status": "1"}
            ],
        }
    }
    assert store.sync_external_algorithms(incoming, provider="changlian",
                                          synced_at="2026-03-03") == repo.sync_external_algorithms(
        incoming, provider="changlian", synced_at="2026-03-03")
    assert store.read_all() == repo.read_all()
    assert store.revision() == repo.revision()
    assert store.algorithm_revision("ext-9") == repo.algorithm_revision("ext-9") == 0
    # The stored provider identity is CHANG_LIAN; an unchanged observation must
    # be recognised as such (no second insert, no revision move).
    store.sync_external_algorithms(incoming, provider="CHANG_LIAN", synced_at="2026-03-04")
    repo.sync_external_algorithms(incoming, provider="CHANG_LIAN", synced_at="2026-03-04")
    assert store.algorithm_revision("ext-9") == repo.algorithm_revision("ext-9") == 0

    store.replace_all(_rows())
    repo.replace_all(_rows())
    assert store.read_all() == repo.read_all()
    assert store.read_one("algo-a") == repo.read_one("algo-a")
    assert store.read_all(summary_only=True) == repo.read_all(summary_only=True)


def test_per_algorithm_revision_parity_and_bulk_preservation(pg):
    """D4: both engines move the same algorithm's revision for the same calls."""
    _initialized(pg)
    root = pathlib.Path(tempfile.mkdtemp(prefix="t8revpar-"))
    store = AlgorithmSqlStore(root / "revpar" / "algorithms.json")
    store.ensure_ready()
    repo = _admitted_repository(pg, store, "revpar")

    def pair(algorithm_id: str) -> tuple[int, int]:
        return store.algorithm_revision(algorithm_id), repo.algorithm_revision(algorithm_id)

    store.create_algorithm({"id": "a", "name": "A", "algorithm_type": "yolo_ultralytics"})
    repo.create_algorithm({"id": "a", "name": "A", "algorithm_type": "yolo_ultralytics"})
    store.create_algorithm({"id": "b", "name": "B", "algorithm_type": "yolo_ultralytics"})
    repo.create_algorithm({"id": "b", "name": "B", "algorithm_type": "yolo_ultralytics"})
    assert pair("a") == (0, 0) and pair("b") == (0, 0)

    store.attach_version("a", {"id": "v1", "version_name": "1"})
    repo.attach_version("a", {"id": "v1", "version_name": "1"})
    assert pair("a") == (1, 1)
    assert pair("b") == (0, 0)

    # A no-op patch only moves updated_at, on both engines.
    store.patch_version("a", "v1", {}, now="2026-04-01")
    repo.patch_version("a", "v1", {}, now="2026-04-01")
    assert pair("a") == (1, 1)
    store.patch_version("a", "v1", {"map50": 0.5}, now="2026-04-02")
    repo.patch_version("a", "v1", {"map50": 0.5}, now="2026-04-02")
    assert pair("a") == (2, 2)

    # A bulk replacement must not reset a surviving algorithm's revision.
    unchanged = store.read_all()
    store.replace_all(unchanged)
    repo.replace_all(unchanged)
    assert pair("a") == (2, 2)
    assert store.read_all() == repo.read_all()


def test_cutover_admission_gates_single_writer_and_stale_sqlite(pg):
    _initialized(pg)
    root = pathlib.Path(tempfile.mkdtemp(prefix="t8cut-"))
    store = _store(root, "cutover")
    snapshot = export_source_snapshot(store.db_path, "cutover")
    _import(pg, snapshot)
    record_path = admission_record_path(store.db_path)

    with _connect(pg) as connection:
        refused = admit_cutover(
            connection, db_path=store.db_path, project_id="cutover",
            expected_generation=5, operator="ops", reason="pilot",
            acknowledge_unported=True,
        )
    assert refused["admitted"] is False
    assert "WRITER_GENERATION_MATCHES" in refused["blocking"]

    with _connect(pg) as connection:
        admitted = admit_cutover(
            connection, db_path=store.db_path, project_id="cutover",
            expected_generation=0, operator="ops", reason="pilot",
            acknowledge_unported=True,
        )
    assert admitted["admitted"] is True, admitted["blocking"]
    # Every presentation projection is implemented now, so the admission
    # records an empty gap; the single-writer safety assertions still hold.
    assert admitted["admission"]["unported_operations"] == []
    from platform_core.algorithm_cutover import write_admission_record

    write_admission_record(admitted["admission"], record_path)

    with pytest.raises(AlgorithmAdmissionRequired) as stale:
        open_algorithm_repository(store.json_path, provider="sqlite")
    assert stale.value.code == "ALGORITHM_SQLITE_STALE_AFTER_CUTOVER"
    assert open_algorithm_repository(
        store.json_path, provider="sqlite", allow_stale_sqlite=True
    ).provider_name == "sqlite"

    provider = open_algorithm_repository(
        store.json_path, provider="postgresql", dsn=pg.get_uri()
    )
    assert provider.read_one("algo-a")["name"] == "鐑熺伀 A"
    assert provider.read_all() == store.read_all()

    with _connect(pg) as connection:
        again = admit_cutover(
            connection, db_path=store.db_path, project_id="cutover",
            expected_generation=1, operator="ops", reason="twice",
            acknowledge_unported=True,
        )
        status = cutover_status(connection, "cutover")
    assert again["admitted"] is False
    assert "SINGLE_AUTHORITATIVE_WRITER" in again["blocking"]
    assert status["authoritative_provider"] == "postgresql"
    assert status["writer_generation"] == 1

    # PostgreSQL receives a newer write: reverse restoration must be blocked.
    provider.patch_algorithm("algo-a", {"remark": "post-cutover change"})
    with _connect(pg) as connection:
        blocked = rollback(
            connection, db_path=store.db_path, admission_path=record_path,
            confirmed=True, operator="ops", reason="undo",
        )
    assert blocked["rolled_back"] is False
    assert "TARGET_HAS_NO_NEW_WRITES" in blocked["assessment"]["blocking"]


def test_concurrent_imports_never_admit_two_writers(pg):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    _initialized(pg)
    root = pathlib.Path(tempfile.mkdtemp(prefix="t8race-"))
    store = _store(root, "race")
    snapshot = export_source_snapshot(store.db_path, "race")
    barrier = threading.Barrier(2)

    def attempt(_index):
        with _connect(pg) as connection:
            barrier.wait(timeout=10)
            try:
                result = import_snapshot(connection, snapshot)
                return ("ok", result["action"], result["changed"])
            except AlgorithmMigrationError as error:
                return ("error", error.code)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, range(2)))
    assert results.count(("ok", "apply", True)) == 1, results
    for item in results:
        assert item in (
            ("ok", "apply", True),
            ("ok", "noop", False),
            ("error", "ALGORITHM_MIGRATION_RUN_IN_PROGRESS"),
        ), results
    with _connect(pg) as connection:
        target = export_target_snapshot(connection, "race")
        runs = run_status(connection, "race")["runs"]
    assert target["algorithm_revision"] == snapshot["algorithm_revision"]
    assert [row for row in runs if row["status"] == "RUNNING"] == []
    assert any(row["status"] == "COMPLETED" for row in runs)


def test_cli_entry_points_run_the_full_cutover_cycle(pg, tmp_path, capsys):
    from platform_core.algorithm_migration_cli import main

    root = pathlib.Path(tempfile.mkdtemp(prefix="t8cli-"))
    store = _store(root, "cli")
    dsn = pg.get_uri()
    snapshot_path = tmp_path / "snapshot.json"
    report_path = tmp_path / "report.json"

    assert main([
        "export", "--db", str(store.db_path), "--project", "cli",
        "--out", str(snapshot_path),
    ]) == 0
    # Re-running schema-init without --allow-upgrade is a safe no-op, not a
    # hidden migration: the schema is already at the target version.
    assert main(["schema-init", "--dsn", dsn]) == 0
    assert main(["schema-init", "--dsn", dsn, "--allow-upgrade"]) == 0
    assert main(["import", "--snapshot", str(snapshot_path), "--dsn", dsn]) == 0
    assert main([
        "verify", "--db", str(store.db_path), "--project", "cli", "--dsn", dsn,
    ]) == 0
    assert main([
        "report", "--snapshot", str(snapshot_path), "--dsn", dsn,
        "--out", str(report_path),
    ]) == 0
    assert json.loads(report_path.read_text(encoding="utf-8"))["verdict"] == "OK"

    assert main([
        "cutover-admit", "--db", str(store.db_path), "--project", "cli", "--dsn", dsn,
        "--expected-generation", "0", "--operator", "ops", "--reason", "cli pilot",
        "--acknowledge-unported",
    ]) == 0
    assert main(["cutover-status", "--dsn", dsn, "--project", "cli"]) == 0
    # A second admission at the same generation is refused with exit code 3.
    assert main([
        "cutover-admit", "--db", str(store.db_path), "--project", "cli", "--dsn", dsn,
        "--expected-generation", "0", "--operator", "ops", "--reason", "twice",
        "--acknowledge-unported",
    ]) == 3
    assert main(["rollback-assess", "--db", str(store.db_path), "--dsn", dsn]) == 0
    assert main([
        "rollback-execute", "--db", str(store.db_path), "--dsn", dsn,
        "--operator", "ops", "--reason", "undo", "--confirm",
    ]) == 0

    captured = capsys.readouterr()
    assert dsn not in captured.out and dsn not in captured.err


def test_rollback_requires_matching_evidence_and_restores_sqlite(pg):
    _initialized(pg)
    root = pathlib.Path(tempfile.mkdtemp(prefix="t8rb-"))
    store = _store(root, "rollback")
    snapshot = export_source_snapshot(store.db_path, "rollback")
    _import(pg, snapshot)
    record_path = admission_record_path(store.db_path)
    with _connect(pg) as connection:
        admitted = admit_cutover(
            connection, db_path=store.db_path, project_id="rollback",
            expected_generation=0, operator="ops", reason="pilot",
            acknowledge_unported=True,
        )
        assert admitted["admitted"] is True
        from platform_core.algorithm_cutover import write_admission_record

        write_admission_record(admitted["admission"], record_path)
        assessment = assess_rollback(
            connection, db_path=store.db_path,
            admission=admitted["admission"],
        )
    assert assessment["allowed"] is True, assessment["blocking"]

    # A stale SQLite copy blocks restoration.
    store.patch_algorithm("algo-a", {"name": "local edit after cutover"})
    with _connect(pg) as connection:
        blocked = rollback(
            connection, db_path=store.db_path, admission_path=record_path,
            confirmed=True, operator="ops", reason="undo",
        )
    assert blocked["rolled_back"] is False
    assert "SQLITE_COPY_MATCHES_ADMITTED_CONTENT" in blocked["assessment"]["blocking"]

    # Restore the SQLite copy to the admitted content, then roll back for real.
    from platform_core.algorithm_migration import restore_source_snapshot

    restore_source_snapshot(store.db_path, "rollback", snapshot, confirmed=True, assessment={
        "allowed": True, "blocking": [], "restore_content_digest": content_digest(snapshot),
    })
    with _connect(pg) as connection:
        result = rollback(
            connection, db_path=store.db_path, admission_path=record_path,
            confirmed=True, operator="ops", reason="undo",
        )
        status = cutover_status(connection, "rollback")
    assert result["rolled_back"] is True, result["assessment"]["blocking"]
    assert result["restored"]["verified"] is True
    assert status["authoritative_provider"] == "sqlite"
    assert status["writer_generation"] == 2
    assert export_source_snapshot(store.db_path, "rollback")["counts"] == snapshot["counts"]
    reopened = open_algorithm_repository(store.json_path, provider="sqlite")
    assert reopened.provider_name == "sqlite"
    assert reopened.read_all() == store.read_all()


def _presentation_repository(server, store, project_id: str):
    """Admitted PostgreSQL provider for a presentation-contract test."""
    snapshot = export_source_snapshot(store.db_path, project_id)
    _import(server, snapshot)
    with _connect(server) as connection:
        admitted = admit_cutover(
            connection, db_path=store.db_path, project_id=project_id,
            expected_generation=0, operator="presentation", reason="isolated",
            acknowledge_unported=False,
        )
    assert admitted["admitted"] is True, admitted
    return PostgresAlgorithmRepository(
        server.get_uri(), project_id, admission=admitted["admission"],
    )


def test_all_seven_presentations_answer_real_business_queries(pg):
    """Every presentation projection is actually callable and keeps its contract."""
    _initialized(pg)
    root = pathlib.Path(tempfile.mkdtemp(prefix="t8pres-"))
    store = _store(root, "pres")
    repo = _presentation_repository(pg, store, "pres")

    rows, total, revision = repo.bootstrap_summary()
    assert total == 2 and {row["id"] for row in rows} == {"algo-a", "algo-b"}
    assert all(row["versions_deferred"] is True and row["versions"] == [] for row in rows)
    assert isinstance(revision, int)

    assert repo.training_display_refs([]) == {}
    assert repo.training_display_refs(["no-such-task"]) == {}

    basic = repo.asset_algorithm_basic("algo-a")
    assert basic["name"] == "鐑熺伀 A" and basic["editable"] is True
    assert basic["deferred_fields"] == []

    page = repo.asset_versions("algo-a", page=1, page_size=10)
    assert page["total"] == 2 and page["versions_deferred"] is False
    assert page["algorithm"]["id"] == "algo-a"
    assert repo.asset_versions("algo-a", page=2, page_size=10)["items"] == []

    one = repo.asset_version("algo-a", "v-a1", detail=True)
    assert one["id"] == "v-a1" and one["model_file"]["file_name"] == "a1.pt"
    assert one["metrics"]["map50"] == 0.5
    assert one["has_model"] is True

    listing = repo.asset_algorithms(page=1, page_size=10)
    assert listing["total"] == 2 and len(listing["items"]) == 2
    by_id = {item["id"]: item for item in listing["items"]}
    assert by_id["algo-a"]["current_version"]["id"] == "v-a2"
    assert set(listing["filter_options"]) == {
        "algorithm_type", "industry", "source_type", "status",
    }
    assert repo.asset_algorithms(query="nothing-matches")["total"] == 0

    library = repo.library_algorithms(
        statistics=[], master_digest="", categories=(), page=1, page_size=10,
    )
    assert library["total"] == 2
    card = next(item for item in library["items"] if item["id"] == "algo-a")
    assert card["id"] == "algo-a" and card["trainable"] is True
    # Current version v-a2 carries evaluation.metrics.map50 = 0.61 -> 61.0
    assert card["map50_percent"] == pytest.approx(61.0)
    assert card["current_version"]["id"] == "v-a2"
    assert library["items"][0]["versions_deferred"] is True
    assert repo.library_algorithms(
        statistics=[], page=2, page_size=10,
    )["items"] == []

    # Project isolation: identical ids in another project never leak across.
    other_repo = _presentation_repository(pg, _store(root, "other"), "other")
    assert repo.asset_versions("algo-a")["total"] == 2
    assert other_repo.asset_versions("algo-a")["total"] == 2
    assert repo.asset_algorithms()["total"] == 2
    assert other_repo.asset_algorithms()["total"] == 2

    # A stale admission still refuses writes.
    stale = dict(repo._admission)
    stale["writer_generation"] = int(stale["writer_generation"]) + 5
    stale_repo = PostgresAlgorithmRepository(
        pg.get_uri(), "pres", admission=stale,
    )
    with pytest.raises(AlgorithmAdmissionRequired):
        stale_repo.create_algorithm({"id": "leak", "name": "leak"})


def _window_setup(server, root, store, project_id):
    """An imported project plus an open maintenance window."""
    snapshot = export_source_snapshot(store.db_path, project_id)
    _import(server, snapshot)
    record_path = admission_record_path(store.db_path)
    with _connect(server) as connection:
        window = begin_maintenance_window(
            connection,
            project_id=project_id,
            db_path=store.db_path,
            record_path=record_path,
            expected_generation=0,
            operator="ops",
            reason="window",
        )
    return record_path, window


def test_maintenance_window_blocks_both_writers_until_it_settles(pg):
    _initialized(pg)
    root = pathlib.Path(tempfile.mkdtemp(prefix="t8win-"))
    store = _store(root, "win")
    # Hold a SQLite provider instance from *before* the window: it must stop
    # writing once the window opens.
    sqlite_side = open_algorithm_repository(store.json_path)
    record_path, window = _window_setup(pg, root, store, "win")
    operation = window["operation_id"]

    # QUIESCING: both providers refuse business writes.
    assert read_maintenance_result(pg, "win")["phase"] == MAINTENANCE_QUIESCING
    with pytest.raises(AlgorithmAdmissionRequired) as sqlite_blocked:
        sqlite_side.create_algorithm({"id": "late", "name": "late"})
    assert sqlite_blocked.value.code == "ALGORITHM_CUTOVER_IN_PROGRESS"

    # A concurrent window on the same project is refused.
    with _connect(pg) as connection:
        with pytest.raises(AlgorithmCutoverError) as conflict:
            begin_maintenance_window(
                connection, project_id="win", db_path=store.db_path,
                record_path=record_path, expected_generation=0,
            )
    assert conflict.value.code == "ALGORITHM_MAINTENANCE_IN_PROGRESS"

    with _connect(pg) as connection:
        frozen = freeze_maintenance_source(
            connection, project_id="win", db_path=store.db_path, operation_id=operation,
        )
        assert frozen["phase"] == MAINTENANCE_SOURCE_FROZEN
        assert len(str(frozen["snapshot_digest"])) == 64
        verified = verify_maintenance_window(
            connection, project_id="win", operation_id=operation,
            verification_digest=str(frozen["snapshot_digest"]),
        )
        assert verified["phase"] == MAINTENANCE_VERIFIED
        # A stale generation may not switch the owner.
        with pytest.raises(AlgorithmCutoverError) as stale:
            switch_maintenance_owner(
                connection, project_id="win", db_path=store.db_path,
                record_path=record_path, operation_id=operation,
                expected_generation=7, operator="ops", reason="stale",
                acknowledge_unported=True,
            )
        assert stale.value.code == "ALGORITHM_MAINTENANCE_GENERATION_MISMATCH"
        switched = switch_maintenance_owner(
            connection, project_id="win", db_path=store.db_path,
            record_path=record_path, operation_id=operation,
            expected_generation=0, operator="ops", reason="switch",
            acknowledge_unported=True,
        )
    assert switched["phase"] == MAINTENANCE_POSTGRES_ACTIVE
    assert not admission_transition_path(record_path).exists()
    assert (switched["admission"] or {}).get("operation_id") == operation

    # The window is settled, so the provider writes again and SQLite does not.
    repository = open_algorithm_repository(
        store.json_path,
        provider="postgresql",
        dsn=pg.get_uri(),
        admission_path=record_path,
    )
    assert repository.create_algorithm({"id": "after", "name": "after"})["id"] == "after"
    with pytest.raises(AlgorithmAdmissionRequired):
        sqlite_side.create_algorithm({"id": "stale", "name": "stale"})

    # resume_maintenance() proves the settled state and is repeatable.
    with _connect(pg) as connection:
        settled = resume_maintenance(
            connection, project_id="win", record_path=record_path,
            operation_id=operation,
        )
    assert settled["settled"] is True and settled["write_blocked"] is False


def test_recovery_refuses_a_source_that_moved_after_the_freeze(pg):
    """Recovery may only replay the frozen source, never a newer one."""
    _initialized(pg)
    root = pathlib.Path(tempfile.mkdtemp(prefix="t8moved-"))
    store = _store(root, "moved")
    record_path, window = _window_setup(pg, root, store, "moved")
    with _connect(pg) as connection:
        frozen = freeze_maintenance_source(
            connection, project_id="moved", db_path=store.db_path,
            operation_id=window["operation_id"],
        )
    assert frozen["phase"] == MAINTENANCE_SOURCE_FROZEN

    # A write that slipped in after the freeze (crash window, stale process) must
    # never be imported as if it were the frozen snapshot.
    store.patch_algorithm("algo-a", {"remark": "changed after the freeze"})
    with _connect(pg) as connection:
        recovered = recover_maintenance(
            connection, project_id="moved", db_path=store.db_path,
            record_path=record_path, apply=True,
        )
    assert recovered["applied"] is False
    assert recovered["write_blocked"] is True
    assert "changed after the freeze" in recovered["next_step"]


def test_recovery_never_replays_a_completed_final_import(pg):
    """Import committed, verification not committed: resume without re-inserting."""
    _initialized(pg)
    root = pathlib.Path(tempfile.mkdtemp(prefix="t8imp-"))
    store = _store(root, "imp")
    record_path, window = _window_setup(pg, root, store, "imp")
    operation = window["operation_id"]
    with _connect(pg) as connection:
        frozen = freeze_maintenance_source(
            connection, project_id="imp", db_path=store.db_path,
            operation_id=operation,
        )
        # The final import committed under the operation's run id, then the
        # process died before verify_maintenance_window().
        snapshot = export_source_snapshot(store.db_path, "imp")
        assert content_digest(snapshot) == frozen["content_digest"]
        import_snapshot(
            connection, snapshot, run_id=operation, maintenance_operation=operation,
        )

    with _connect(pg) as connection:
        recovered = recover_maintenance(
            connection, project_id="imp", db_path=store.db_path,
            record_path=record_path, apply=True,
        )
        runs = run_status(connection, "imp")["runs"]
        status = cutover_status(connection, "imp")
    assert recovered["settled"] is True
    assert recovered["phase"] == MAINTENANCE_POSTGRES_ACTIVE
    # Exactly one run row for the operation: a completed import is proven, not
    # re-inserted under a new id that would hide the identity conflict.
    recorded = [row for row in runs if row["run_id"] == operation]
    assert len(recorded) == 1
    assert recorded[0]["status"] == "COMPLETED"
    assert status["authoritative_provider"] == "postgresql"


def test_library_map50_skips_hostile_candidates_without_failing(pg):
    """mAP50 stays a presentation metric: a broken historical value never fails
    the page, never overflows the cast, and never wins over a legal candidate."""
    _initialized(pg)
    root = pathlib.Path(tempfile.mkdtemp(prefix="t8map-"))
    cases = {
        "m-str": {"map50": "abc"},
        "m-nan": {"map50": "NaN"},
        "m-inf": {"map50": "Infinity"},
        "m-huge": {"map50": "1e400"},
        "m-tiny": {"map50": "1e-400"},
        "m-bool": {"map50": True},
        "m-obj": {"map50": {"nested": 1}},
        "m-space": {"map50": "  0.5  "},
        "m-zero": {"map50": 0},
        "m-fallback": {"map50": "1e400", "mAP50": 0.42},
    }
    rows = [
        {
            "id": key,
            "name": key,
            "algorithm_type": "yolo_ultralytics",
            "current_version_id": key + "-v",
            "versions": [{"id": key + "-v", "version_name": "1", **payload}],
            "external_analyses": [],
        }
        for key, payload in cases.items()
    ]
    store = _store(root, "map", rows=rows)
    repo = _presentation_repository(pg, store, "map")
    library = repo.library_algorithms(
        statistics=[], master_digest="", categories=(), page=1, page_size=20,
    )
    assert library["total"] == len(cases)
    metrics = {item["id"]: item["map50_percent"] for item in library["items"]}
    for unreadable in ("m-str", "m-nan", "m-inf", "m-huge", "m-tiny", "m-bool", "m-obj"):
        assert metrics[unreadable] is None, (unreadable, metrics[unreadable])
    assert metrics["m-space"] == pytest.approx(50.0)
    assert metrics["m-zero"] == pytest.approx(0.0)
    # The unrepresentable first candidate is skipped, so the next priority wins.
    assert metrics["m-fallback"] == pytest.approx(42.0)

    ordered = repo.library_algorithms(
        statistics=[], master_digest="", categories=(), page=1, page_size=20,
        sort="metric",
    )
    values = [item["map50_percent"] for item in ordered["items"]]
    assert values[0] == pytest.approx(50.0)
    assert values[1] == pytest.approx(42.0)
    assert values[2] == pytest.approx(0.0)
    assert all(value is None for value in values[3:])


def test_import_tool_cannot_bypass_the_authoritative_owner(pg):
    """The migration tool writes only when the durable state allows it."""
    _initialized(pg)
    root = pathlib.Path(tempfile.mkdtemp(prefix="t8authority-"))
    store = _store(root, "authority")
    record_path, window = _window_setup(pg, root, store, "authority")
    operation = window["operation_id"]
    snapshot = export_source_snapshot(store.db_path, "authority")

    # QUIESCING owns the project but the source is not frozen: no import at all.
    with _connect(pg) as connection:
        with pytest.raises(AlgorithmMigrationError) as window_blocked:
            import_snapshot(connection, snapshot)
    assert window_blocked.value.code == "ALGORITHM_MIGRATION_WINDOW_ACTIVE"
    with _connect(pg) as connection:
        with pytest.raises(AlgorithmMigrationError) as unfrozen:
            import_snapshot(
                connection, snapshot, run_id=operation, maintenance_operation=operation,
            )
    assert unfrozen.value.code == "ALGORITHM_MIGRATION_AUTHORITY_INVALID"

    with _connect(pg) as connection:
        frozen = freeze_maintenance_source(
            connection, project_id="authority", db_path=store.db_path,
            operation_id=operation,
        )
    # Frozen: only this window's operation may import, and only as an APPLY run.
    with _connect(pg) as connection:
        with pytest.raises(AlgorithmMigrationError) as wrong_operation:
            import_snapshot(
                connection, snapshot, run_id=operation,
                maintenance_operation="someone-else",
            )
    assert wrong_operation.value.code == "ALGORITHM_MIGRATION_OPERATION_MISMATCH"
    with _connect(pg) as connection:
        with pytest.raises(AlgorithmMigrationError) as dry_run:
            import_snapshot(
                connection, snapshot, run_id=operation, dry_run=True,
                maintenance_operation=operation,
            )
    assert dry_run.value.code == "ALGORITHM_MIGRATION_DRY_RUN_NOT_FINAL"
    with _connect(pg) as connection:
        allowed = import_snapshot(
            connection, snapshot, run_id=operation, maintenance_operation=operation,
        )
    assert allowed["action"] in {"apply", "noop"}
    assert str(allowed["content_digest"]) == content_digest(snapshot)

    with _connect(pg) as connection:
        verify_maintenance_window(
            connection, project_id="authority", operation_id=operation,
            verification_digest=str(frozen["snapshot_digest"]),
        )
        switch_maintenance_owner(
            connection, project_id="authority", db_path=store.db_path,
            record_path=record_path, operation_id=operation,
            expected_generation=0, operator="ops", reason="switch",
            acknowledge_unported=True,
        )
    # PostgreSQL is authoritative now: the tool may not write around the owner.
    with _connect(pg) as connection:
        with pytest.raises(AlgorithmMigrationError) as authority:
            import_snapshot(connection, snapshot)
    assert authority.value.code == "ALGORITHM_MIGRATION_AUTHORITY_REQUIRED"


def test_rollback_with_an_empty_project_is_authorised_at_revision_zero(pg):
    """revision 0 is a valid revision: the revocation compares it like any other."""
    _initialized(pg)
    root = pathlib.Path(tempfile.mkdtemp(prefix="t8zero-"))
    store = AlgorithmSqlStore(root / "zero" / "algorithms.json")
    # Initialise an empty catalog without replace_all: writing an empty list is
    # still a catalog mutation and would legitimately bump the revision.
    store.ensure_ready()
    snapshot_zero = export_source_snapshot(store.db_path, "zero")
    assert snapshot_zero["algorithm_revision"] == 0
    assert snapshot_zero["counts"]["algorithms"] == 0
    _import(pg, snapshot_zero)
    record_path = admission_record_path(store.db_path)
    with _connect(pg) as connection:
        admitted = admit_cutover(
            connection, db_path=store.db_path, project_id="zero",
            expected_generation=0, operator="ops", reason="pilot",
            acknowledge_unported=True,
        )
        assert admitted["admitted"] is True, admitted
        from platform_core.algorithm_cutover import write_admission_record

        write_admission_record(admitted["admission"], record_path)
        assessment = assess_rollback(
            connection, db_path=store.db_path, admission=admitted["admission"],
        )
    assert assessment["allowed"] is True, assessment["blocking"]
    with _connect(pg) as connection:
        result = rollback(
            connection, db_path=store.db_path, admission_path=record_path,
            confirmed=True, operator="ops", reason="undo",
        )
    assert result["rolled_back"] is True, result["assessment"]["blocking"]
    assert result["admission"]["writer_generation"] >= 2
    # AlgorithmSqlStore is imported at module scope: a function-local import here
    # made the earlier use of the same name an UnboundLocalError.
    barrier = AlgorithmSqlStore.read_authority_barrier_file(store.db_path)
    assert barrier["phase"] == "ROLLBACK_APPLIED"



def test_recovery_finishes_a_switching_crash_with_local_record_lost(pg):
    """SWITCHING is completed from the durable evidence, not relaxed blindly."""
    _initialized(pg)
    root = pathlib.Path(tempfile.mkdtemp(prefix="t8sw-"))
    store = _store(root, "sw")
    record_path, window = _window_setup(pg, root, store, "sw")
    operation = window["operation_id"]
    with _connect(pg) as connection:
        frozen = freeze_maintenance_source(
            connection, project_id="sw", db_path=store.db_path,
            operation_id=operation,
        )
        verify_maintenance_window(
            connection, project_id="sw", operation_id=operation,
            verification_digest=str(frozen["snapshot_digest"]),
        )
        switch_maintenance_owner(
            connection, project_id="sw", db_path=store.db_path,
            record_path=record_path, operation_id=operation,
            expected_generation=0, operator="ops", reason="switch",
            acknowledge_unported=True,
        )
    # Crash window: the switch committed in PostgreSQL, the phase never advanced
    # past SWITCHING and the local admission record never landed.
    record_path.unlink()
    with _connect(pg) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE w5_algorithm.cutover_state SET evidence = jsonb_set("
                "jsonb_set(evidence,'{phase}','\"SWITCHING\"'),"
                "'{maintenance,phase}','\"SWITCHING\"') WHERE project_id=%s",
                ("sw",),
            )
        connection.commit()
    with _connect(pg) as connection:
        recovered = recover_maintenance(
            connection, project_id="sw", db_path=store.db_path,
            record_path=record_path, apply=True,
        )
    assert recovered["settled"] is True
    assert recovered["phase"] == MAINTENANCE_POSTGRES_ACTIVE
    republished = json.loads(record_path.read_text(encoding="utf-8"))
    assert republished["maintenance_phase"] == MAINTENANCE_POSTGRES_ACTIVE
    assert republished["operation_id"] == operation
    barrier = AlgorithmSqlStore.read_authority_barrier_file(store.db_path)
    assert barrier["phase"] == "POSTGRES_ACTIVE"
    assert barrier["operation_id"] == operation


def read_maintenance_result(server, project_id):
    with _connect(server) as connection:
        return read_maintenance(connection, project_id) or {}


def test_resume_reports_unfinished_window_without_clearing_it(pg):
    _initialized(pg)
    root = pathlib.Path(tempfile.mkdtemp(prefix="t8res-"))
    store = _store(root, "res")
    record_path, window = _window_setup(pg, root, store, "res")
    with _connect(pg) as connection:
        report = resume_maintenance(
            connection, project_id="res", record_path=record_path,
            operation_id=window["operation_id"],
        )
    assert report["settled"] is False
    assert report["write_blocked"] is True
    assert report["next_step"] == "freeze_maintenance_source"
    assert admission_transition_path(record_path).exists()


def test_rollback_blocks_postgres_and_refuses_after_new_writes(pg):
    _initialized(pg)
    root = pathlib.Path(tempfile.mkdtemp(prefix="t8rb-"))
    store = _store(root, "rb")
    record_path, window = _window_setup(pg, root, store, "rb")
    with _connect(pg) as connection:
        frozen = freeze_maintenance_source(
            connection, project_id="rb", db_path=store.db_path,
            operation_id=window["operation_id"],
        )
        verify_maintenance_window(
            connection, project_id="rb", operation_id=window["operation_id"],
            verification_digest=str(frozen["snapshot_digest"]),
        )
        switched = switch_maintenance_owner(
            connection, project_id="rb", db_path=store.db_path,
            record_path=record_path, operation_id=window["operation_id"],
            expected_generation=0, operator="ops", reason="switch",
            acknowledge_unported=True,
        )
    admission = switched["admission"]
    repository = open_algorithm_repository(
        store.json_path,
        provider="postgresql",
        dsn=pg.get_uri(),
        admission_path=record_path,
    )

    # PostgreSQL writes after admission make a rollback unsafe.
    repository.create_algorithm({"id": "newer", "name": "newer"})
    with _connect(pg) as connection:
        refused = rollback(
            connection, db_path=store.db_path, admission_path=record_path,
            confirmed=True, operator="ops", reason="undo",
        )
    assert refused["rolled_back"] is False
    codes = {item["code"] for item in refused["assessment"]["conditions"] if not item["ok"]}
    assert "TARGET_HAS_NO_NEW_WRITES" in codes
    # The refusal left the project writable on PostgreSQL and SQLite blocked.
    assert admission["writer_generation"] >= 1

    # Removing the new write is impossible, so this project legitimately keeps
    # PostgreSQL as the only writer; the local admission still proves it.
    assert open_algorithm_repository(
        store.json_path,
        provider="postgresql",
        dsn=pg.get_uri(),
        admission_path=record_path,
    ).revision() >= 1


def test_recovery_publishes_a_marker_that_never_reached_postgres(pg):
    """A marker published before the phase commit is adopted, never guessed."""
    _initialized(pg)
    root = pathlib.Path(tempfile.mkdtemp(prefix="t8rec1-"))
    store = _store(root, "rec1")
    snapshot = export_source_snapshot(store.db_path, "rec1")
    _import(pg, snapshot)
    record_path = admission_record_path(store.db_path)
    marker = admission_transition_path(record_path)
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(
        json.dumps({
            "schema": "algorithm-maintenance/1",
            "phase": "QUIESCING",
            "operation_id": "op-crash-1",
            "project_id": "rec1",
            "generation": 0,
            "source_provider": "sqlite",
            "target_provider": "postgresql",
            "write_blocked": True,
        }),
        encoding="utf-8",
    )

    with _connect(pg) as connection:
        status = recover_maintenance(
            connection, project_id="rec1", db_path=store.db_path,
            record_path=record_path,
        )
        assert status["applied"] is False
        assert status["phase"] == "QUIESCING" and status["write_blocked"] is True
        applied = recover_maintenance(
            connection, project_id="rec1", db_path=store.db_path,
            record_path=record_path, apply=True,
        )
    assert applied["applied"] is True
    assert applied["phase"] == "QUIESCING"
    # The phase is now durable, so PostgreSQL refuses writes even though the
    # marker could be lost: recovery adopted the marker instead of trusting it.
    assert read_maintenance_result(pg, "rec1")["operation_id"] == "op-crash-1"


def test_recovery_republishes_a_missing_local_admission(pg):
    """PG owner switched, local admission lost: recovery proves and republishes."""
    _initialized(pg)
    root = pathlib.Path(tempfile.mkdtemp(prefix="t8rec2-"))
    store = _store(root, "rec2")
    record_path, window = _window_setup(pg, root, store, "rec2")
    with _connect(pg) as connection:
        frozen = freeze_maintenance_source(
            connection, project_id="rec2", db_path=store.db_path,
            operation_id=window["operation_id"],
        )
        verify_maintenance_window(
            connection, project_id="rec2", operation_id=window["operation_id"],
            verification_digest=str(frozen["snapshot_digest"]),
        )
        switch_maintenance_owner(
            connection, project_id="rec2", db_path=store.db_path,
            record_path=record_path, operation_id=window["operation_id"],
            expected_generation=0, operator="ops", reason="switch",
            acknowledge_unported=True,
        )
    # Simulate the crash window: the settled phase landed, the record did not.
    record_path.unlink()
    with _connect(pg) as connection:
        recovered = recover_maintenance(
            connection, project_id="rec2", db_path=store.db_path,
            record_path=record_path, apply=True,
        )
    assert recovered["settled"] is True and recovered["write_blocked"] is False
    republished = json.loads(record_path.read_text(encoding="utf-8"))
    assert republished["authoritative_provider"] == "postgresql"
    assert republished["operation_id"] == window["operation_id"]
    assert republished["writer_generation"] >= 1


def test_recovery_clears_only_its_own_settled_marker(pg):
    """A stale marker on a settled window is cleared; a foreign one is refused."""
    _initialized(pg)
    root = pathlib.Path(tempfile.mkdtemp(prefix="t8rec3-"))
    store = _store(root, "rec3")
    record_path, window = _window_setup(pg, root, store, "rec3")
    with _connect(pg) as connection:
        frozen = freeze_maintenance_source(
            connection, project_id="rec3", db_path=store.db_path,
            operation_id=window["operation_id"],
        )
        verify_maintenance_window(
            connection, project_id="rec3", operation_id=window["operation_id"],
            verification_digest=str(frozen["snapshot_digest"]),
        )
        switch_maintenance_owner(
            connection, project_id="rec3", db_path=store.db_path,
            record_path=record_path, operation_id=window["operation_id"],
            expected_generation=0, operator="ops", reason="switch",
            acknowledge_unported=True,
        )
    marker = admission_transition_path(record_path)
    marker.write_text(
        json.dumps({
            "schema": "algorithm-maintenance/1",
            "phase": "POSTGRES_ACTIVE",
            "operation_id": window["operation_id"],
            "project_id": "rec3",
        }),
        encoding="utf-8",
    )
    with _connect(pg) as connection:
        settled = recover_maintenance(
            connection, project_id="rec3", db_path=store.db_path,
            record_path=record_path, operation_id=window["operation_id"], apply=True,
        )
    assert settled["settled"] is True
    assert not marker.exists()
    # A foreign operation is refused rather than served or cleared.
    marker.write_text(
        json.dumps({"phase": "POSTGRES_ACTIVE", "operation_id": "someone-else"}),
        encoding="utf-8",
    )
    with _connect(pg) as connection:
        with pytest.raises(AlgorithmCutoverError) as foreign:
            recover_maintenance(
                connection, project_id="rec3", db_path=store.db_path,
                record_path=record_path, operation_id=window["operation_id"], apply=True,
            )
    assert foreign.value.code == "ALGORITHM_MAINTENANCE_OPERATION_MISMATCH"
    assert marker.exists()

def test_cleanup_ledger_is_served_by_the_postgres_repository(pg):
    """Schema V2 ledger: atomic confirmation, receipts, deletion, project scope."""
    _initialized(pg)
    root = pathlib.Path(tempfile.mkdtemp(prefix="t8clean-"))
    store = _store(root, "clean")
    repo = _presentation_repository(pg, store, "clean")
    repo.cleanup_ensure_schema()
    assert repo.cleanup_list() == []
    assert repo.cleanup_get("missing") is None

    stamp = "2026-11-01T00:00:00+00:00"
    operation = {
        "operation_id": "op-1", "task_id": "external-cleanup-op-1",
        "project_id": "clean", "algorithm_id": "algo-b", "name": "B",
        "product_id": "prod-1", "generation": "op-1", "state": "CONFIRMED_DELETED",
        "phase": "confirmed", "created_at": stamp, "updated_at": stamp,
        "error": "", "counts": {}, "history": [],
    }
    fields = dict(
        operation_id="op-1", algorithm_id="algo-b", product_id="prod-1",
        provider="CHANG_LIAN", completed_state="CLEANUP_COMPLETED",
        algorithm_patch={
            "external_active": False, "external_delete_pending": True,
            "external_deletion_status": "CONFIRMED_DELETED",
        },
        operation=operation, now=stamp,
    )
    created = repo.cleanup_confirm_deleted(**fields)
    assert created["outcome"] == "created"
    # Idempotent replay returns the same receipt and never duplicates the row.
    assert repo.cleanup_confirm_deleted(**fields)["outcome"] == "existing"
    assert [row["operation_id"] for row in repo.cleanup_list()] == ["op-1"]
    summary = repo.cleanup_summary(
        project_id="clean", suspected_state="SUSPECTED_DELETED",
    )
    assert summary["CONFIRMED_DELETED"] == 1
    public = repo.cleanup_public_operations(
        project_id="clean", suspected_state="SUSPECTED_DELETED", limit=10, offset=0,
    )
    assert [row["kind"] for row in public] == ["operation"]
    assert repo.cleanup_public_operation(
        project_id="clean", operation_id="op-1",
        suspected_state="SUSPECTED_DELETED",
    )["operation_id"] == "op-1"

    updated = repo.cleanup_update(
        project_id="clean", operation_id="op-1",
        patch={"state": "CLEANUP_COMPLETED", "phase": "completed"},
        remove_algorithm=True, expected_states=None,
        completed_state="CLEANUP_COMPLETED", now="2026-11-01T01:00:00+00:00",
    )
    assert updated["outcome"] == "updated"
    # The algorithm is retired, the completed receipt survives it.
    assert repo.read_one("algo-b") is None
    assert [row["state"] for row in repo.cleanup_list()] == ["CLEANUP_COMPLETED"]

    # Project isolation. A foreign admission is refused outright, and the other
    # project may only ever see its own (empty) ledger once it has its own.
    with pytest.raises(AlgorithmAdmissionRequired):
        PostgresAlgorithmRepository(
            pg.get_uri(), "clean-other", admission=repo._admission
        ).cleanup_list()
    other_store = _store(root, "clean-other")
    other = _presentation_repository(pg, other_store, "clean-other")
    other.cleanup_ensure_schema()
    assert other.cleanup_list() == []
    assert other.cleanup_get("op-1") is None
    # Its SQL is bound to its own project: naming another project is refused.
    with pytest.raises(AlgorithmRepositoryError) as mismatch:
        other.cleanup_summary(project_id="clean", suspected_state="SUSPECTED_DELETED")
    assert mismatch.value.code == "ALGORITHM_CLEANUP_PROJECT_MISMATCH"

def _seeded_cleanup_store(root, project):
    """A SQLite project whose ledger holds one active and one completed receipt."""
    store = _store(root, project)
    store.cleanup_ensure_schema()
    stamp = "2026-11-01T00:00:00.123456+00:00"

    def confirm(operation_id, algorithm_id, product_id, completed=False):
        operation = {
            "operation_id": operation_id, "task_id": "external-cleanup-" + operation_id,
            "project_id": project, "algorithm_id": algorithm_id, "name": algorithm_id,
            "product_id": product_id, "generation": operation_id,
            "state": "CONFIRMED_DELETED", "phase": "confirmed",
            "created_at": stamp, "updated_at": stamp, "error": "", "counts": {},
            "evidence": {
                "provider": "CHANG_LIAN", "product_id": product_id,
                "source": "event", "contract_id": "v1", "evidence_id": "e1",
                "observed_at": stamp, "scope": "PRODUCT_DELETED",
            },
            "history": [],
        }
        result = store.cleanup_confirm_deleted(
            operation_id=operation_id, algorithm_id=algorithm_id, product_id=product_id,
            provider="CHANG_LIAN", completed_state="CLEANUP_COMPLETED",
            algorithm_patch={
                "external_active": False, "external_delete_pending": True,
                "external_deletion_status": "CONFIRMED_DELETED",
            },
            operation=operation, now=stamp,
        )
        assert result["outcome"] in {"created", "existing"}
        if completed:
            store.cleanup_update(
                project_id=project, operation_id=operation_id,
                patch={"state": "CLEANUP_COMPLETED", "phase": "completed"},
                remove_algorithm=True, expected_states=None,
                completed_state="CLEANUP_COMPLETED",
                now="2026-11-01T01:00:00.654321+00:00",
            )
        return operation

    # algo-b carries the active cycle; a second external algorithm is created for
    # the completed receipt so it can be deleted while its receipt survives.
    store.create_algorithm({
        "id": "algo-c", "name": "C", "source_type": "EXTERNAL",
        "provider_type": "CHANG_LIAN", "external_product_id": "prod-2",
    })
    confirm("op-live", "algo-b", "prod-1")
    confirm("op-done", "algo-c", "prod-2", completed=True)
    return store


def test_v2_snapshot_roundtrip_preserves_the_cleanup_ledger(pg):
    """Four domains export, import, re-export and reconcile with full evidence."""
    _initialized(pg)
    root = pathlib.Path(tempfile.mkdtemp(prefix="t8v2-"))
    store = _seeded_cleanup_store(root, "v2rt")
    snapshot = export_source_snapshot_v2(store.db_path, "v2rt")
    assert snapshot["contract_version"] == CONTRACT_VERSION_V2
    assert snapshot["cleanup_capability"] == "PRESENT"
    assert snapshot["counts"]["cleanup"] == 2
    rows = {row["operation_id"]: row for row in snapshot["tables"]["cleanup"]}
    assert rows["op-live"]["generation"] == "op-live"
    assert rows["op-live"]["created_at"] == "2026-11-01T00:00:00.123456+00:00"
    assert rows["op-done"]["created_at"] == "2026-11-01T00:00:00.123456+00:00"

    with _connect(pg) as connection:
        imported = import_snapshot(connection, snapshot)
        target = export_target_snapshot(connection, "v2rt", include_cleanup=True)
        report = verify_migration(connection, snapshot)
    assert imported["action"] == "apply" and imported["changed"] is True
    assert report["verdict"] == "OK", report["blocking_findings"]
    assert target["cleanup_capability"] == "PRESENT"
    target_rows = {row["operation_id"]: row for row in target["tables"]["cleanup"]}
    assert set(target_rows) == {"op-live", "op-done"}
    assert target_rows["op-done"]["state"] == "CLEANUP_COMPLETED"
    assert target_rows["op-done"]["algorithm_id"] == "algo-c"
    from datetime import datetime, timezone

    def _instant(value):
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(
            timezone.utc
        )

    assert _instant(target_rows["op-done"]["created_at"]) == _instant(
        rows["op-done"]["created_at"]
    )
    assert _instant(target_rows["op-done"]["updated_at"]) == _instant(
        rows["op-done"]["updated_at"]
    )

    # Replaying the same document is a no-op; a real ledger change imports
    # incrementally because the revision moved with it.
    with _connect(pg) as connection:
        assert import_snapshot(connection, snapshot)["action"] == "noop"
    store.cleanup_update(
        project_id="v2rt", operation_id="op-live",
        patch={"phase": "waiting_for_tasks"}, remove_algorithm=False,
        expected_states=None, completed_state="CLEANUP_COMPLETED",
        now="2026-11-01T02:00:00.000001+00:00",
    )
    changed = export_source_snapshot_v2(store.db_path, "v2rt")
    assert changed["algorithm_revision"] > snapshot["algorithm_revision"]
    with _connect(pg) as connection:
        assert import_snapshot(connection, changed)["action"] == "apply"


def test_v1_cannot_overwrite_v2_and_the_upgrade_is_legal(pg):
    _initialized(pg)
    root = pathlib.Path(tempfile.mkdtemp(prefix="t8up-"))
    store = _seeded_cleanup_store(root, "upgrade")
    legacy = export_source_snapshot(store.db_path, "upgrade")
    four = export_source_snapshot_v2(store.db_path, "upgrade")
    # Same revision, same three domains: the V2 document completes the target.
    assert legacy["algorithm_revision"] == four["algorithm_revision"]
    with _connect(pg) as connection:
        assert import_snapshot(connection, legacy)["action"] == "apply"
        assert import_snapshot(connection, four)["action"] == "apply"
    # A V1 document can never replace the V2 project afterwards.
    with _connect(pg) as connection:
        with pytest.raises(AlgorithmMigrationError) as downgrade:
            import_snapshot(connection, legacy)
    assert downgrade.value.code == "ALGORITHM_MIGRATION_V1_CANNOT_OVERWRITE_V2"


def test_v2_snapshot_rejects_tampered_identity_and_absent_evidence(pg):
    _initialized(pg)
    root = pathlib.Path(tempfile.mkdtemp(prefix="t8bad-"))
    store = _seeded_cleanup_store(root, "badledger")
    snapshot = export_source_snapshot_v2(store.db_path, "badledger")
    tampered = copy.deepcopy(snapshot)
    tampered["tables"]["cleanup"][0]["product_id"] = "prod-other"
    with pytest.raises(AlgorithmShadowError) as identity_error:
        validate_snapshot(tampered)
    assert identity_error.value.code == "ALGORITHM_SHADOW_SNAPSHOT_INVALID"
    absent = copy.deepcopy(snapshot)
    absent["cleanup_capability"] = "ABSENT"
    with pytest.raises(AlgorithmShadowError) as absent_error:
        validate_snapshot(absent)
    assert absent_error.value.code == "ALGORITHM_SHADOW_SNAPSHOT_INVALID"
    # A credential nested inside the ledger payload is caught by the migration
    # secret scan (validate_snapshot only checks the top-level row keys).
    secret = copy.deepcopy(snapshot)
    payload = json.loads(secret["tables"]["cleanup"][0]["payload_json"])
    payload["api_key"] = "secret"
    secret["tables"]["cleanup"][0]["payload_json"] = json.dumps(payload)
    body = _snapshot_body(
        "badledger", secret["algorithm_revision"], secret["tables"],
        contract_version=CONTRACT_VERSION_V2, schema_version=2,
        cleanup_capability=secret["cleanup_capability"],
    )
    secret["snapshot_digest"] = _digest(body)
    with pytest.raises(AlgorithmMigrationError) as secret_error:
        _scan_secret_material(secret)
    assert secret_error.value.code == "ALGORITHM_MIGRATION_SECRET_MATERIAL"


def test_cleanup_ledger_idempotent_update_does_not_move_the_revision(tmp_path):
    from platform_core.algorithm_sql_store import AlgorithmSqlStore

    store = _store(pathlib.Path(tempfile.mkdtemp(prefix="t8rev-")), "rev")
    store.cleanup_ensure_schema()
    stamp = "2026-11-01T00:00:00+00:00"
    operation = {
        "operation_id": "op-r", "task_id": "external-cleanup-op-r",
        "project_id": "rev", "algorithm_id": "algo-b", "name": "B",
        "product_id": "prod-1", "generation": "op-r",
        "state": "CONFIRMED_DELETED", "phase": "confirmed",
        "created_at": stamp, "updated_at": stamp, "error": "", "counts": {},
        "evidence": {"source": "event", "contract_id": "v1", "evidence_id": "e1"},
        "history": [],
    }
    store.cleanup_confirm_deleted(
        operation_id="op-r", algorithm_id="algo-b", product_id="prod-1",
        provider="CHANG_LIAN", completed_state="CLEANUP_COMPLETED",
        algorithm_patch={
            "external_active": False, "external_delete_pending": True,
            "external_deletion_status": "CONFIRMED_DELETED",
        },
        operation=operation, now=stamp,
    )
    before = store.revision()
    before_snapshot = export_source_snapshot_v2(store.db_path, "rev")
    store.cleanup_update(
        project_id="rev", operation_id="op-r", patch={"phase": "confirmed"},
        remove_algorithm=False, expected_states=None,
        completed_state="CLEANUP_COMPLETED", now="2026-11-01T03:00:00+00:00",
    )
    assert store.revision() == before
    after_snapshot = export_source_snapshot_v2(store.db_path, "rev")
    assert after_snapshot["snapshot_digest"] == before_snapshot["snapshot_digest"]
    assert after_snapshot["tables"]["cleanup"] == before_snapshot["tables"]["cleanup"]
    store.cleanup_update(
        project_id="rev", operation_id="op-r", patch={"phase": "waiting_for_tasks"},
        remove_algorithm=False, expected_states=None,
        completed_state="CLEANUP_COMPLETED", now="2026-11-01T04:00:00+00:00",
    )
    assert store.revision() == before + 1

def test_empty_v2_project_keeps_its_downgrade_protection(pg):
    """A V2 migration with zero ledger rows still protects against a V1 import."""
    _initialized(pg)
    root = pathlib.Path(tempfile.mkdtemp(prefix="t8empty-"))
    store = AlgorithmSqlStore(root / "emptyv2" / "algorithms.json")
    store.ensure_ready()
    snapshot = export_source_snapshot_v2(store.db_path, "emptyv2")
    assert snapshot["contract_version"] == CONTRACT_VERSION_V2
    assert snapshot["cleanup_capability"] == "ABSENT"
    assert snapshot["counts"]["cleanup"] == 0
    legacy = export_source_snapshot(store.db_path, "emptyv2")
    with _connect(pg) as connection:
        assert import_snapshot(connection, snapshot)["action"] == "apply"
        target = export_target_snapshot(connection, "emptyv2", include_cleanup=True)
        report = verify_migration(connection, snapshot)
    # ABSENT source vs a legal empty PRESENT target is provable equal content.
    assert target["cleanup_capability"] == "PRESENT"
    assert report["verdict"] == "OK", report["blocking_findings"]
    with _connect(pg) as connection:
        with pytest.raises(AlgorithmMigrationError) as downgrade:
            import_snapshot(connection, legacy)
    assert downgrade.value.code == "ALGORITHM_MIGRATION_V1_CANNOT_OVERWRITE_V2"


def test_target_only_completed_receipt_cannot_be_dropped(pg):
    """A newer snapshot may not rebuild the ledger without a completed receipt."""
    _initialized(pg)
    root = pathlib.Path(tempfile.mkdtemp(prefix="t8receipt-"))
    store = _seeded_cleanup_store(root, "receipts")
    snapshot = export_source_snapshot_v2(store.db_path, "receipts")
    with _connect(pg) as connection:
        assert import_snapshot(connection, snapshot)["action"] == "apply"
    # A real ledger change moves the revision, so the next document is an
    # incremental import -- and it must not drop the completed receipt.
    store.cleanup_update(
        project_id="receipts", operation_id="op-live",
        patch={"phase": "waiting_for_tasks"}, remove_algorithm=False,
        expected_states=None, completed_state="CLEANUP_COMPLETED",
        now="2026-11-01T05:00:00+00:00",
    )
    newer = export_source_snapshot_v2(store.db_path, "receipts")
    dropped = copy.deepcopy(newer)
    dropped["tables"]["cleanup"] = [
        row for row in dropped["tables"]["cleanup"]
        if row["operation_id"] != "op-done"
    ]
    dropped["counts"]["cleanup"] = len(dropped["tables"]["cleanup"])
    body = _snapshot_body(
        "receipts", dropped["algorithm_revision"], dropped["tables"],
        contract_version=CONTRACT_VERSION_V2, schema_version=2,
        cleanup_capability=dropped["cleanup_capability"],
    )
    dropped["snapshot_digest"] = _digest(body)
    with _connect(pg) as connection:
        with pytest.raises(AlgorithmMigrationError) as lost:
            import_snapshot(connection, dropped)
    assert lost.value.code == "ALGORITHM_MIGRATION_TARGET_RECEIPT_LOST"

def test_v2_restore_rebuilds_the_ledger_and_keeps_the_barrier(pg):
    """A four-domain restore is verified before commit and cannot drop evidence."""
    from platform_core.algorithm_migration import (
        content_digest,
        restore_source_snapshot,
    )
    from platform_core.algorithm_repository import write_authority_barrier

    _initialized(pg)
    root = pathlib.Path(tempfile.mkdtemp(prefix="t8restore-"))
    store = _seeded_cleanup_store(root, "restore")
    snapshot = export_source_snapshot_v2(store.db_path, "restore")
    assert write_authority_barrier(
        store.json_path, project_id="restore", phase="POSTGRES_ACTIVE",
        operation_id="op-restore", writer_generation=2, admission_id="admit-r",
    ) is True
    # Wipe the live ledger and algorithms to prove the restore really rebuilds.
    store.replace_all([])
    restored = restore_source_snapshot(
        store.db_path, "restore", snapshot,
        assessment={
            "allowed": True, "blocking": [],
            "restore_content_digest": content_digest(snapshot),
        },
        confirmed=True,
    )
    assert restored["verified"] is True
    after = export_source_snapshot_v2(store.db_path, "restore")
    assert content_digest(after) == content_digest(snapshot)
    rows = {row["operation_id"]: row for row in after["tables"]["cleanup"]}
    assert set(rows) == {"op-live", "op-done"}
    assert rows["op-done"]["state"] == "CLEANUP_COMPLETED"
    assert rows["op-live"]["created_at"].startswith("2026-11-01T00:00:00.123456")
    assert after["algorithm_revision"] == snapshot["algorithm_revision"]
    barrier = AlgorithmSqlStore.read_authority_barrier_file(store.db_path)
    assert barrier["phase"] == "POSTGRES_ACTIVE"
    assert barrier["operation_id"] == "op-restore"
    # The V1 restore refuses to run on a four-domain project, and an assessment
    # that does not describe the snapshot is refused before any write.
    with pytest.raises(AlgorithmMigrationError) as mismatch:
        restore_source_snapshot(
            store.db_path, "restore", snapshot,
            assessment={"allowed": True, "blocking": [], "restore_content_digest": "0" * 64},
            confirmed=True,
        )
    assert mismatch.value.code == "ALGORITHM_ROLLBACK_SNAPSHOT_CHANGED"

def test_v2_restore_is_atomic_when_a_write_fails(pg, monkeypatch):
    """A failing ledger write rolls back every domain and keeps the barrier."""
    from platform_core import algorithm_migration as migration_module
    from platform_core.algorithm_migration import (
        content_digest,
        restore_source_snapshot,
    )
    from platform_core.algorithm_repository import write_authority_barrier

    _initialized(pg)
    root = pathlib.Path(tempfile.mkdtemp(prefix="t8atomic-"))
    store = _seeded_cleanup_store(root, "atomic")
    snapshot = export_source_snapshot_v2(store.db_path, "atomic")
    assert write_authority_barrier(
        store.json_path, project_id="atomic", phase="POSTGRES_ACTIVE",
        operation_id="op-atomic", writer_generation=3, admission_id="admit-a",
    ) is True
    before = export_source_snapshot_v2(store.db_path, "atomic")
    injected = {"ran": False}

    def _fail(connection, rows):
        # This runs after DELETE + the three algorithm-domain inserts, i.e. the
        # transaction is already dirty when the failure is injected.
        injected["ran"] = True
        raise RuntimeError("injected ledger write failure")

    monkeypatch.setattr(migration_module, "_insert_sqlite_cleanup_rows", _fail)
    with pytest.raises(RuntimeError) as failure:
        restore_source_snapshot(
            store.db_path, "atomic", snapshot,
            assessment={
                "allowed": True, "blocking": [],
                "restore_content_digest": content_digest(snapshot),
            },
            confirmed=True,
        )
    assert "injected ledger write failure" in str(failure.value)
    assert injected["ran"] is True
    after = export_source_snapshot_v2(store.db_path, "atomic")
    assert content_digest(after) == content_digest(before)
    assert after["algorithm_revision"] == before["algorithm_revision"]
    assert after["tables"]["cleanup"] == before["tables"]["cleanup"]
    assert after["tables"]["algorithms"] == before["tables"]["algorithms"]
    barrier = AlgorithmSqlStore.read_authority_barrier_file(store.db_path)
    assert barrier["phase"] == "POSTGRES_ACTIVE"
    assert barrier["operation_id"] == "op-atomic"


def test_attach_version_make_current_false_preserves_pg_pointer(pg):
    _initialized(pg)
    root = pathlib.Path(tempfile.mkdtemp(prefix="t8pointer-"))
    store = AlgorithmSqlStore(root / "pointer" / "algorithms.json")
    store.ensure_ready()
    repo = _admitted_repository(pg, store, "pointer")
    repo.create_algorithm({"id": "x1", "name": "X1", "algorithm_type": "yolo_ultralytics"})
    repo.attach_version("x1", {"id": "import-only", "version_name": "imported"}, make_current=False)
    assert repo.read_one("x1")["current_version_id"] in (None, "")
    repo.attach_version("x1", {"id": "trained", "version_name": "trained"})
    assert repo.read_one("x1")["current_version_id"] == "trained"
    repo.attach_version("x1", {"id": "historical", "version_name": "historical"}, make_current=False)
    assert repo.read_one("x1")["current_version_id"] == "trained"
