"""D2/C: the retirement domain on real PostgreSQL.

These contracts run against the CI PostgreSQL service. They prove the same
invariants the SQLite store enforces, but through real PostgreSQL transactions,
row locks and the partial unique index: one unresolved retirement per algorithm,
reservation/PREPARED mutual exclusion, a stage machine that needs a live fenced
lease, and a tombstone that survives the operation's terminal state.
"""
from __future__ import annotations

import pathlib
import tempfile
import time

import pytest

from platform_core.algorithm_cutover import admit_cutover
from platform_core.algorithm_migration import export_source_snapshot, import_snapshot
from platform_core.algorithm_postgres_schema import ensure_schema, schema_status
from platform_core.algorithm_postgres_store import PostgresAlgorithmRepository
from platform_core.algorithm_sql_store import AlgorithmSqlStore
from platform_core.errors import PlatformError
from platform_core.version_retirement_postgres import PostgresRetirementStore


def _connect(pg):
    psycopg = pytest.importorskip("psycopg")
    return psycopg.connect(pg.get_uri())


def _repository(pg, project_id: str, *, root: pathlib.Path | None = None) -> PostgresAlgorithmRepository:
    if root is None:
        root = pathlib.Path(tempfile.mkdtemp(prefix=f"retire-{project_id}-"))
    store = AlgorithmSqlStore(root / project_id / "algorithms.json")
    store.ensure_ready()
    store.create_algorithm({"id": "a1", "name": "A1", "algorithm_type": "yolo_ultralytics"})
    for number, version_id in enumerate(("v1", "v2", "v3"), start=1):
        model = root / f"{version_id}.pt"
        model.write_bytes(b"weights-" + version_id.encode())
        store.attach_version("a1", {
            "id": version_id, "version_name": f"M{number}", "version_no": f"{number}.0.0",
            "training_status": "SUCCEEDED", "artifact_verified": True, "trainable": True,
            "framework": "ultralytics", "stored_path": str(model),
        })
    snapshot = export_source_snapshot(store.db_path, project_id)
    with _connect(pg) as connection:
        ensure_schema(connection, allow_upgrade=True)
        import_snapshot(connection, snapshot)
    with _connect(pg) as connection:
        admitted = admit_cutover(
            connection, db_path=store.db_path, project_id=project_id,
            expected_generation=0, operator="retirement-test", reason="isolated",
            acknowledge_unported=True,
        )
    assert admitted["admitted"] is True, admitted
    return PostgresAlgorithmRepository(
        pg.get_uri(), project_id, admission=admitted["admission"],
    )


def _request(store: PostgresRetirementStore, **overrides):
    fields = {
        "algorithm_id": "a1",
        "action": "rollback",
        "retirement_version_id": "v3",
        "target_version_id": "v2",
        "expected_current_version_id": "v3",
        "expected_algorithm_revision": store._repository.algorithm_revision("a1"),
        "request_fingerprint": "fp-1",
        "operator": "test",
        "plan": {"target": "v2", "preflight_digest": "c" * 64},
    }
    fields.update(overrides)
    return store.request_operation(**fields)


def _preflight(store: PostgresRetirementStore, operation: dict) -> dict:
    return store.advance(owner="worker-1", 
        operation_id=operation["operation_id"],
        expected_stage="REQUESTED",
        next_stage="PREFLIGHTED",
        fence_token=operation["fence_token"],
    )


def _prepare_store_fixture(store, **parameters):
    # These storage tests exercise the private admitted transaction directly.
    # The public service contract has a separate issued-preflight test below.
    with store._write() as cursor:
        return store._prepare_locked(cursor, **parameters, ttl_seconds=60, now=store._now())


def test_prepare_commits_gate_and_retiring_tombstone(pg):
    repository = _repository(pg, "retire-prepare")
    with _connect(pg) as connection:
        assert schema_status(connection)["up_to_date"] is True
    store = PostgresRetirementStore(repository)
    operation = _preflight(store, _request(store))

    with pytest.raises(PlatformError) as unissued:
        store.prepare(
            algorithm_id="a1", operation_id=operation["operation_id"],
            lease_owner="worker-1", fence_token="token-1",
        )
    assert unissued.value.code == "RETIREMENT_CONFIRMED_PREFLIGHT_REQUIRED"
    assert store.tombstone_for(algorithm_id="a1", version_id="v3") is None

    prepared = _prepare_store_fixture(store,
        algorithm_id="a1", operation_id=operation["operation_id"],
        lease_owner="worker-1", fence_token="token-1",
    )
    assert prepared["stage"] == "PREPARED" and prepared["gate_state"] == "RETIRING"
    tombstone = store.tombstone_for(algorithm_id="a1", version_id="v3")
    assert [row["version_id"] for row in store.tombstones(algorithm_id="a1")] == ["v3"]
    assert tombstone is not None and tombstone["state"] == "RETIRING"
    assert store.is_tombstoned(algorithm_id="a1", version_id="v3") is True

    with _connect(pg) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT current_version_id FROM w5_algorithm.algorithm "
                "WHERE project_id=%s AND id=%s",
                ("retire-prepare", "a1"),
            )
            assert cursor.fetchone()[0] == "v3", "prepare never moves the pointer"


def test_one_unresolved_retirement_per_algorithm(pg):
    repository = _repository(pg, "retire-unique")
    store = PostgresRetirementStore(repository)
    first = _request(store)
    with pytest.raises(PlatformError) as failure:
        _request(store, request_fingerprint="fp-2")
    assert failure.value.code == "RETIREMENT_ALREADY_IN_PROGRESS"
    assert first["stage"] == "REQUESTED"


def test_active_reservation_blocks_prepare(pg):
    repository = _repository(pg, "retire-reserve")
    store = PostgresRetirementStore(repository)
    operation = _preflight(store, _request(store))
    reservation = store.reserve(
        algorithm_id="a1", writer="training", kind="archive",
        steps=["versions"], owner="worker-1",
    )
    with pytest.raises(PlatformError) as failure:
        _prepare_store_fixture(store,
            algorithm_id="a1", operation_id=operation["operation_id"],
            lease_owner="worker-1", fence_token="token-1",
        )
    assert failure.value.code == "MUTATION_RESERVATION_ACTIVE"
    assert reservation["state"] == "ACTIVE"


def test_reservation_expiry_needs_real_expiry_and_rotates_ownership(pg):
    repository = _repository(pg, "retire-expire")
    now = "2026-12-02T00:00:00+00:00"
    store = PostgresRetirementStore(repository, clock=lambda: now)
    reservation = store.reserve(
        algorithm_id="a1", writer="training", kind="archive",
        steps=["versions"], ttl_seconds=1, owner="worker-1",
    )
    with pytest.raises(PlatformError) as failure:
        store.expire_reservation(reservation_id=reservation["reservation_id"])
    assert failure.value.code == "RESERVATION_NOT_EXPIRED"

    now = "2026-12-02T00:00:02+00:00"
    expired = store.expire_reservation(reservation_id=reservation["reservation_id"])
    assert expired["state"] == "EXPIRED_UNRESOLVED"

    reconciled = store.reconcile_reservation(
        reservation_id=reservation["reservation_id"], owner="worker-2",
    )
    assert reconciled["state"] == "RECONCILING"
    assert reconciled["owner"] == "worker-2"
    assert reconciled["token"] != reservation["token"], "reconciliation rotates the token"

    with pytest.raises(PlatformError) as mismatch:
        store.release_reservation(
            reservation_id=reservation["reservation_id"],
            evidence={"versions": {"verdict": "done", "natural_key": "a1:v1"}},
            owner="worker-1", token=reservation["token"],
        )
    assert mismatch.value.code == "RESERVATION_OWNER_MISMATCH"

    released = store.release_reservation(
        reservation_id=reservation["reservation_id"],
        evidence={"versions": {"verdict": "done", "natural_key": "a1:v1"}},
        owner="worker-2", token=reconciled["token"],
    )
    assert released["state"] == "RELEASED"
    pending = store.reserve(algorithm_id="a1", writer="training", kind="archive",
                            steps=["versions"], owner="pending-worker")
    assert pending["state"] == "ACTIVE"
    assert {row["reservation_id"] for row in store.reservation_list(algorithm_id="a1")} == {
        reservation["reservation_id"], pending["reservation_id"],
    }
    assert [row["reservation_id"] for row in store.reservation_list(algorithm_id="a1", unresolved_only=True)] == [pending["reservation_id"]]
    assert store.tombstones(algorithm_id="a1") == []


def test_advance_requires_a_live_fenced_lease_and_legal_stage(pg):
    repository = _repository(pg, "retire-advance")
    store = PostgresRetirementStore(repository)
    operation = _preflight(store, _request(store))
    _prepare_store_fixture(store,
        algorithm_id="a1", operation_id=operation["operation_id"],
        lease_owner="worker-1", fence_token="token-1",
    )
    with pytest.raises(PlatformError) as forbidden:
        store.advance(owner="worker-1", 
            operation_id=operation["operation_id"], expected_stage="PREPARED",
            next_stage="COMPLETED", fence_token="token-1",
        )
    assert forbidden.value.code == "RETIREMENT_TRANSITION_FORBIDDEN"

    with pytest.raises(PlatformError) as fenced:
        store.advance(owner="worker-1", 
            operation_id=operation["operation_id"], expected_stage="PREPARED",
            next_stage="REMOTE_SEND_AUTHORIZED", fence_token="other-token",
        )
    assert fenced.value.code == "RETIREMENT_FENCED"

    with pytest.raises(PlatformError) as wrong_owner:
        store.advance(owner="worker-2",
            operation_id=operation["operation_id"], expected_stage="PREPARED",
            next_stage="REMOTE_SEND_AUTHORIZED", fence_token="token-1",
        )
    assert wrong_owner.value.code == "RETIREMENT_FENCED"

    store.advance(owner="worker-1", 
        operation_id=operation["operation_id"], expected_stage="PREPARED",
        next_stage="FAILED_RETRYABLE", fence_token="token-1", last_error="remote timeout",
    )
    with pytest.raises(PlatformError) as wrong_stage:
        store.advance(owner="worker-1", 
            operation_id=operation["operation_id"], expected_stage="FAILED_RETRYABLE",
            next_stage="REMOTE_RETIRED", fence_token="token-1",
        )
    assert wrong_stage.value.code == "RETIREMENT_RECOVERY_STAGE_FORBIDDEN"
    recovered = store.advance(owner="worker-1", 
        operation_id=operation["operation_id"], expected_stage="FAILED_RETRYABLE",
        next_stage="PREPARED", fence_token="token-1",
    )
    assert recovered["stage"] == "PREPARED"


def test_tombstone_survives_the_terminal_state(pg):
    repository = _repository(pg, "retire-tombstone")
    repository.patch_version(
        "a1", "v3", {"external_version_id": "external-v3"},
        now="2026-12-02T00:00:00+00:00",
    )
    stale = repository.read_all()
    store = PostgresRetirementStore(repository)
    operation = _preflight(store, _request(store))
    _prepare_store_fixture(store,
        algorithm_id="a1", operation_id=operation["operation_id"],
        lease_owner="worker-1", fence_token="token-1",
    )
    for mutation in (
        lambda: repository.replace_all(stale),
        lambda: repository.patch_algorithm("a1", {"name": "Changed"}),
        lambda: repository.delete_algorithm("a1"),
    ):
        with pytest.raises(PlatformError) as gate:
            mutation()
        assert gate.value.code == "RETIREMENT_IN_PROGRESS"
    steps = [
        ("PREPARED", "REMOTE_SEND_AUTHORIZED", "RETIRING"),
        ("REMOTE_SEND_AUTHORIZED", "REMOTE_RETIRED", "REMOTE_RETIRED"),
        ("REMOTE_RETIRED", "LOCAL_SWITCH_PENDING", "REMOTE_RETIRED"),
        ("LOCAL_SWITCH_PENDING", "LOCAL_SWITCHED", "RETIRED"),
        ("LOCAL_SWITCHED", "ASSET_CLEANUP_PENDING", "RETIRED"),
        ("ASSET_CLEANUP_PENDING", "CLEANED", "RETIRED"),
        ("CLEANED", "COMPLETED", ""),
    ]
    for expected, next_stage, gate in steps:
        store.advance(owner="worker-1", 
            operation_id=operation["operation_id"], expected_stage=expected,
            next_stage=next_stage, fence_token="token-1", gate_state=gate,
            evidence=(
                {"verdict": "applied", "natural_key": next_stage.lower()}
                if next_stage in ("REMOTE_RETIRED", "LOCAL_SWITCHED", "COMPLETED")
                else None
            ),
        )
    completed = store.get_operation(operation_id=operation["operation_id"])
    assert completed["stage"] == "COMPLETED" and completed["gate_state"] == ""
    # The gate is released, the tombstone is permanent.
    tombstone = store.tombstone_for(algorithm_id="a1", version_id="v3")
    assert tombstone["state"] == "RETIRED"
    assert tombstone["external_algo_version_id"] == "external-v3"
    assert store.is_tombstoned(algorithm_id="a1", version_id="v3") is True
    assert store.active_operation(algorithm_id="a1") is None
    repository.rollback_version(
        "a1", "v2", expected_current_version_id="v3", operation={},
        now="2026-12-02T00:00:00+00:00", delete_current_version=True,
    )
    surviving = repository.read_all()
    revision = repository.algorithm_revision("a1")
    repository.replace_all(surviving)
    assert repository.algorithm_revision("a1") == revision
    with pytest.raises(PlatformError) as retired:
        repository.replace_all(stale)
    assert retired.value.code == "ALGORITHM_VERSION_RETIRED"
    assert repository.read_all() == surviving
    with pytest.raises(PlatformError) as rebound:
        repository.attach_version("a1", {
            "id": "new-local-id", "version_no": "4.0.0", "external_version_id": "external-v3",
        })
    assert rebound.value.code == "ALGORITHM_VERSION_RETIRED"
    with pytest.raises(PlatformError) as late_archive:
        repository.attach_version_if_current("a1", {
            "id": "late-archive", "version_name": "Late archive", "base_version_id": "v3", "job_id": "late-job",
        }, expected_current_version_id="v2")
    assert late_archive.value.code == "ALGORITHM_VERSION_RETIRED"
    assert repository.read_one("a1")["current_version_id"] == "v2"


def test_retirement_guard_uses_postgres_despite_conflicting_sqlite_state(pg, tmp_path, monkeypatch):
    import sqlite3

    from platform_core.algorithm_cutover import write_admission_record
    from platform_core.algorithm_repository import (
        ENV_DSN, ENV_PROVIDER, admission_record_path, refuse_retired_version_mutation,
    )
    from platform_core.version_retirement_store import upsert_tombstone

    project_id = "retire-publish-authority"
    project_root = tmp_path / "projects"
    repository = _repository(pg, project_id, root=project_root)
    legacy = AlgorithmSqlStore(project_root / project_id / "algorithms.json")
    write_admission_record(repository._admission, admission_record_path(legacy.json_path))
    monkeypatch.setenv(ENV_PROVIDER, "postgresql")
    monkeypatch.setenv(ENV_DSN, pg.get_uri())
    with sqlite3.connect(legacy.db_path) as connection:
        upsert_tombstone(
            connection, project_id=project_id, algorithm_id="a1", version_id="v1",
            state="RETIRED", operation_id="legacy-only", now="2026-12-02T00:00:00+00:00",
        )

    retirement = PostgresRetirementStore(repository)
    refuse_retired_version_mutation(legacy.json_path, "a1", "v1")

    operation = _preflight(retirement, _request(retirement))
    _prepare_store_fixture(retirement,
        algorithm_id="a1", operation_id=operation["operation_id"],
        lease_owner="worker-1", fence_token="token-1",
    )
    with pytest.raises(PlatformError) as retired:
        refuse_retired_version_mutation(legacy.json_path, "a1", "v3")
    assert retired.value.code == "ALGORITHM_VERSION_RETIRED"

    with pytest.raises(PlatformError) as gate:
        refuse_retired_version_mutation(legacy.json_path, "a1", "v2")
    assert gate.value.code == "RETIREMENT_IN_PROGRESS"


def test_advance_rejects_unprepared_admission_and_send_rearm(pg):
    store = PostgresRetirementStore(_repository(pg, "retire-advance-boundary"))
    operation = _preflight(store, _request(store))
    with pytest.raises(PlatformError) as preflighted:
        store.advance(
            owner="worker-1", operation_id=operation["operation_id"],
            expected_stage="PREFLIGHTED", next_stage="PREPARED",
            fence_token=operation["fence_token"],
        )
    assert preflighted.value.code == "RETIREMENT_TRANSITION_FORBIDDEN"

    _prepare_store_fixture(store,
        algorithm_id="a1", operation_id=operation["operation_id"],
        lease_owner="worker-1", fence_token="token-1",
    )
    with pytest.raises(PlatformError) as forged:
        store.advance(
            owner="worker-1", operation_id=operation["operation_id"],
            expected_stage="PREPARED", next_stage="BLOCKED",
            fence_token="token-1", gate_state="FORGED",
        )
    assert forged.value.code == "RETIREMENT_GATE_TRANSITION_FORBIDDEN"
    store.advance(
        owner="worker-1", operation_id=operation["operation_id"],
        expected_stage="PREPARED", next_stage="REMOTE_SEND_AUTHORIZED", fence_token="token-1",
    )
    with pytest.raises(PlatformError) as sent:
        store.advance(
            owner="worker-1", operation_id=operation["operation_id"],
            expected_stage="REMOTE_SEND_AUTHORIZED", next_stage="FAILED_RETRYABLE",
            fence_token="token-1",
        )
    assert sent.value.code == "RETIREMENT_TRANSITION_FORBIDDEN"
    unknown = store.advance(
        owner="worker-1", operation_id=operation["operation_id"],
        expected_stage="REMOTE_SEND_AUTHORIZED", next_stage="REMOTE_RETIRE_UNKNOWN",
        fence_token="token-1",
    )
    assert unknown["gate_state"] == "RETIRING"

def test_postgres_prepared_rejects_a_cross_version_target(pg):
    store = PostgresRetirementStore(_repository(pg, "retire-cross-version"))
    operation = _preflight(store, _request(store, target_version_id="v1"))
    with pytest.raises(PlatformError) as target:
        _prepare_store_fixture(store,
            algorithm_id="a1", operation_id=operation["operation_id"],
            lease_owner="worker-1", fence_token="token-1",
        )
    assert target.value.code == "CROSS_VERSION_ROLLBACK_FORBIDDEN"
    assert store.get_operation(operation_id=operation["operation_id"])["stage"] == "PREFLIGHTED"
    assert store.tombstone_for(algorithm_id="a1", version_id="v3") is None


@pytest.mark.parametrize("scenario", ["cleanup", "local-cas-conflict", "adapter-takeover", "scheduler", "missing-admission"])
def test_confirmed_preflight_service_creates_prepared_on_postgres(pg, tmp_path, scenario):
    from platform_core.version_retirement_cleanup import cleanup_blocker, cleanup_progress, execute_isolated_retirement_cleanup
    from platform_core.version_retirement_preflight import (
        PreflightDependencies,
        retirement_preflight,
    )
    from platform_core.version_retirement_service import (
        execute_prepared_retirement,
        prepare_from_confirmed_preflight_postgres,
        recover_isolated_retirements,
    )
    from tests.unit.test_algorithm_retirement_guard import IsolatedAssetFixture
    from platform_core.version_retirement_tasks import IsolatedVersionRetirementHandler

    repository = _repository(pg, "retire-service")
    assets = IsolatedAssetFixture(tmp_path / "pg-isolated-cleanup")
    repository.patch_version("a1", "v3", {"external_version_id": "fake-pg-v3",
        "external_weights": [{"weight_id": "fake-pg-w3", "external_version_id": "fake-pg-v3"}]}, now="2026-12-02T00:00:00+00:00")
    clock = "2026-12-02T00:00:10+00:00"
    retirement = PostgresRetirementStore(repository, clock=lambda: clock)
    deps = PreflightDependencies(
        read_algorithm=lambda project_id, algorithm_id: (
            repository.read_one(algorithm_id)
            if project_id == repository.project_id else None
        ),
        list_artifacts=lambda *_: [],
        active_references=lambda *_: [],
        read_publication=lambda *_: None,
        read_algorithm_revision=lambda _, algorithm_id: repository.algorithm_revision(algorithm_id),
        read_reservation_watermark=lambda _, aid: retirement.reservation_watermark(algorithm_id=aid),
        now=lambda: "2026-12-02T00:00:00+00:00",
        list_object_references=lambda *_: [],
        list_frozen_task_references=lambda *_: [],
        list_incomplete_retirements=lambda *_: [],
        list_cache_references=lambda *_: [],
        list_deployment_references=lambda *_: [],
        isolated_cleanup_inventory=lambda *_: assets.inventory,
    )
    preflight = retirement_preflight(
        dependencies=deps, project_id=repository.project_id, algorithm_id="a1",
        action="rollback", expected_current_version_id="v3", target_version_id="v2",
    )
    assert preflight["preflight_passed"] is True, preflight["blockers"]

    task_id = IsolatedVersionRetirementHandler.task_id(repository.project_id, "svc-op")
    scheduled = scenario in {"scheduler", "missing-admission"}
    initial_owner = IsolatedVersionRetirementHandler.lease_owner(task_id, 1) if scheduled else "worker-1"
    result = prepare_from_confirmed_preflight_postgres(
        retirement, preflight=preflight, operator="ops", lease_owner=initial_owner,
        operation_id="svc-op", now="2026-12-02T00:00:10+00:00",
    )
    assert result["operation"]["stage"] == "PREPARED"
    assert result["operation"]["gate_state"] == "RETIRING"
    assert result["operation"]["target_version_id"] == "v2"
    assert result["tombstone"]["state"] == "RETIRING"
    assert result["tombstone"]["version_id"] == "v3"
    revision = repository.algorithm_revision("a1")

    with pytest.raises(PlatformError) as failure:
        prepare_from_confirmed_preflight_postgres(
            retirement, preflight=preflight, operator="ops", lease_owner="worker-2",
            operation_id="svc-op-2", now="2026-12-02T00:00:20+00:00",
        )
    assert failure.value.code == "RETIREMENT_ALREADY_IN_PROGRESS"
    token = result["operation"]["fence_token"]
    receipts = []

    def send(operation_id, external_id, assert_authorized):
        nonlocal clock
        if scenario == "adapter-takeover":
            clock = "2026-12-02T00:02:00+00:00"
            assert recover_isolated_retirements(retirement, {}, owner="successor", send=send, read=lambda *_:None) == {
                "svc-op":{"stage":"REMOTE_RETIRE_UNKNOWN"},
            }
        assert_authorized()
        receipts.append({"operation_id": operation_id, "external_version_id": external_id, "retired": True})
        raise TimeoutError("isolated remote commit acknowledgement lost")

    def drive(owner, fence_token):
        return execute_prepared_retirement(retirement, {}, operation_id="svc-op", owner=owner, token=fence_token,
                                           send=send, read=lambda *_: receipts[0] if receipts else None)

    if scheduled:
        from platform_core.task_runtime import ArtifactStore, Scheduler, TaskKind, TaskRepository, TaskStatus

        tasks = TaskRepository(tmp_path / "tasks.sqlite3")
        task_artifacts = ArtifactStore(tmp_path / "task-artifacts")
        handler = IsolatedVersionRetirementHandler(retirement, {}, send=send, read=lambda *_: receipts[0], asset_owner=assets)
        if scenario == "missing-admission":
            assert handler.recover_pending_admissions(tasks, task_artifacts, project_id=repository.project_id) == []
            clock = "2026-12-02T00:02:00+00:00"
            assert handler.recover_pending_admissions(tasks, task_artifacts, project_id="other") == []
            assert tasks.get(task_id) is None
            assert handler.recover_pending_admissions(tasks, task_artifacts, project_id=repository.project_id) == [task_id]
            assert handler.recover_pending_admissions(tasks, task_artifacts, project_id=repository.project_id) == []
            assert not receipts and not assets.calls
        admitted = handler.enqueue(tasks, task_artifacts, project_id=repository.project_id, operation_id="svc-op")
        assert admitted.task_id == task_id and admitted.status is TaskStatus.QUEUED
        scheduler = Scheduler(tasks, task_artifacts, "isolated-worker", {TaskKind.EXTERNAL_ALGORITHM_CLEANUP:handler}, set())
        assert scheduler.run_once() and tasks.get(task_id).status is TaskStatus.PARTIAL_SUCCESS
        assert retirement.get_operation(operation_id="svc-op")["stage"] == "REMOTE_RETIRE_UNKNOWN"
        clock = "2026-12-02T00:04:00+00:00"
        assert recover_isolated_retirements(retirement, {}, owner="scanner", send=send,
                                            read=lambda *_:receipts[0], asset_owner=assets) == {}
        assert handler.requeue_expired(tasks, task_artifacts, project_id=repository.project_id) == [task_id]
        assert scheduler.run_once() and tasks.get(task_id).status is TaskStatus.SUCCEEDED
        finished = retirement.get_operation(operation_id="svc-op")
        assert finished["stage"] == "COMPLETED"
        assert cleanup_progress(finished) == {"total":4,"deleted":2,"retained":2,"authorized_pending":0,"pending":0}
        assert repository.read_one("a1")["current_version_id"] == "v2" and len(receipts) == 1
        return

    if scenario == "adapter-takeover":
        with pytest.raises(PlatformError) as fenced:
            drive("worker-1", token)
        assert fenced.value.code == "RETIREMENT_FENCED"
        assert retirement.get_operation(operation_id="svc-op")["stage"] == "REMOTE_RETIRE_UNKNOWN"
        assert repository.read_one("a1")["current_version_id"] == "v3"
        assert not receipts and not assets.calls
        return

    assert drive("worker-1", token)["stage"] == "REMOTE_RETIRE_UNKNOWN"
    assert repository.read_one("a1")["current_version_id"] == "v3"
    if scenario == "local-cas-conflict":
        # Fault injection in the disposable PostgreSQL: emulate catalog drift
        # after the remote receipt, without advancing any retirement state.
        with _connect(pg) as connection, connection.cursor() as cursor:
            cursor.execute(
                "UPDATE w5_algorithm.algorithm SET algorithm_revision=algorithm_revision+1 WHERE project_id=%s AND id=%s",
                (repository.project_id, "a1"),
            )
            assert cursor.rowcount == 1
    clock = "2026-12-02T00:02:00+00:00"
    recovered = recover_isolated_retirements(retirement, {}, owner="successor", send=send, read=lambda *_: receipts[0])
    with pytest.raises(PlatformError) as fenced:
        drive("worker-1", token)
    assert fenced.value.code == "RETIREMENT_FENCED"
    persisted = retirement.get_operation(operation_id="svc-op")
    next_token = persisted["fence_token"]
    if scenario == "local-cas-conflict":
        assert recovered == {"svc-op":{"error":"RETIREMENT_LOCAL_CAS_CONFLICT"}}
        assert persisted["stage"] == "REMOTE_RETIRED_LOCAL_CONFLICT"
        receipt = persisted["remote_receipts"][-1]
        assert receipt["code"] == "RETIREMENT_LOCAL_CAS_CONFLICT"
        assert receipt["expected_algorithm_revision"] == revision and receipt["algorithm_revision"] == revision + 1
        assert repository.read_one("a1")["current_version_id"] == "v3"
        assert retirement.tombstone_for(algorithm_id="a1", version_id="v3")["state"] == "REMOTE_RETIRED"
        assert drive("successor", next_token)["stage"] == "REMOTE_RETIRED_LOCAL_CONFLICT"
        assert len(receipts) == 1 and not assets.calls
        return
    assert recovered == {"svc-op":{"stage":"ASSET_CLEANUP_PENDING"}}
    assert drive("successor", next_token)["stage"] == "ASSET_CLEANUP_PENDING"
    assert drive("successor", next_token)["stage"] == "ASSET_CLEANUP_PENDING"
    if scenario == "cleanup":
        from platform_core.version_retirement_cleanup import EVENT
        from platform_core.version_retirement_store import retirement_step_evidence

        operation_row = retirement.get_operation(operation_id="svc-op")
        inventory = (operation_row.get("plan") or operation_row.get("plan_json") or {})["isolated_cleanup_inventory"]
        key, asset = next((key, asset) for key, asset in inventory.items() if asset["kind"] == "oss")
        fields = ["identity", "generation", "sha256", "size_bytes", "storage_source_id", "bucket", "object_key"]
        forged = {"event":EVENT, "phase":"authorized", "asset_key":key, "request_id":f"svc-op:{key}",
                  "observation":{**{field:asset[field] for field in fields}, "state":"EXCLUSIVE",
                                 "request_state":"NOT_APPLIED", "generation":"forged-v9"}}
        with pytest.raises(PlatformError) as invalid:
            retirement.advance(
                operation_id="svc-op", expected_stage="ASSET_CLEANUP_PENDING",
                next_stage="ASSET_CLEANUP_PENDING", fence_token=next_token, owner="successor",
                evidence=retirement_step_evidence(operation_row, "ASSET_CLEANUP_PENDING", forged),
            )
        assert invalid.value.code == "RETIREMENT_CLEANUP_RECEIPT_INVALID"
    assert len(receipts) == 1 and repository.algorithm_revision("a1") == revision + 1
    assert repository.read_one("a1")["current_version_id"] == "v2"
    assert retirement.tombstone_for(algorithm_id="a1", version_id="v3")["state"] == "RETIRED"
    originals = dict(assets.live_states)
    assets.live_states.update({"conversion-output":"SHARED", "isolated-oss-object":"SHARED"})
    for _ in range(2):
        with pytest.raises(PlatformError) as blocked:
            execute_isolated_retirement_cleanup(retirement, {}, operation_id="svc-op", owner="successor",
                                                token=next_token, asset_owner=assets)
        assert blocked.value.code == "RETIREMENT_CLEANUP_EXCLUSIVITY_UNPROVEN"
    waiting = retirement.get_operation(operation_id="svc-op")
    assert cleanup_blocker(waiting)["code"] == blocked.value.code
    assert sum(row.get("event") == "isolated_asset_cleanup_blocked" for row in waiting["remote_receipts"]) == 1
    assert not assets.calls
    assets.live_states.update(originals)
    finished = execute_isolated_retirement_cleanup(retirement, {}, operation_id="svc-op", owner="successor",
                                                    token=next_token, asset_owner=assets)
    assert finished["stage"] == "COMPLETED"
    assert cleanup_blocker(finished) is None
    deleted = [row for row in finished["remote_receipts"] if row.get("phase") == "deleted"]
    assert len(deleted) == 2
    assert all(row["observation"]["request_id"] == row["request_id"] for row in deleted)
    assert {row["observation"]["generation"] for row in deleted} == {"fixture-v1"}
    assert retirement.active_operation(algorithm_id="a1") is None
    assert retirement.latest_operation(algorithm_id="a1") == finished
    assert retirement.latest_operation(algorithm_id="unrelated") is None
    assert cleanup_progress(finished) == {"total":4, "deleted":2, "retained":2, "authorized_pending":0, "pending":0}
    assert sorted(assets.calls) == ["conversion-output", "isolated-oss-object"]
    assert (assets.root / "shared-cache-file").is_file()
    assert (assets.root / "historical-evidence").is_file()
    assert retirement.tombstone_for(algorithm_id="a1", version_id="v3")["state"] == "RETIRED"
    if scenario == "cleanup":
        # A terminal operation is immutable: repeated recovery is a no-op and no
        # further cleanup evidence or stage change can be appended.
        before = len(finished["remote_receipts"])
        again = execute_isolated_retirement_cleanup(
            retirement, {}, operation_id="svc-op", owner="successor",
            token=next_token, asset_owner=assets,
        )
        assert again["stage"] == "COMPLETED"
        assert len(again["remote_receipts"]) == before
        with pytest.raises(PlatformError) as terminal:
            retirement.advance(
                operation_id="svc-op", expected_stage="COMPLETED",
                next_stage="ASSET_CLEANUP_PENDING",
                fence_token=next_token, owner="successor",
            )
        assert terminal.value.code == "RETIREMENT_TRANSITION_FORBIDDEN"

def test_retirement_cache_weight_query_counts_only_matching_other_versions(pg, tmp_path):
    repository = _repository(pg, "retire-weight-cache", root=tmp_path)
    paths = ["external_weight_downloads/source/weight/sha/weight.onnx"]
    for version_id in ("v2", "v3"):
        repository.patch_version("a1", version_id, {"external_weights":[
            {"weight_id":"shared", "local_path":paths[0]},
            {"weight_id":"unrelated", "local_path":paths[0] + ".other"},
        ]}, now="2026-12-02T00:00:00+00:00")
    foreign = _repository(pg, "retire-weight-foreign", root=tmp_path)
    assert repository.retirement_weight_cache_count(paths) == 2
    assert repository.retirement_weight_cache_count(paths, excluding=("a1", "v3")) == 1
    assert foreign.retirement_weight_cache_count(paths) == 0


def test_retirement_preflight_distinguishes_postgres_download_authorization_from_expiry(pg):
    from platform_core.version_retirement_preflight import weight_download_references

    clock = "2026-12-02T00:00:00+00:00"
    store = PostgresRetirementStore(_repository(pg, "retire-weight-download"), clock=lambda: clock)
    reservation = store.reserve(
        algorithm_id="a1", version_id="v3", writer="external_weight", kind="external_weight_download",
        steps=["download"], owner="weight-download:v3:shared", ttl_seconds=30,
    )
    assert reservation["state"] == "ACTIVE"

    def read(version_id, weight_id):
        rows = store.reservation_list(algorithm_id="a1", unresolved_only=True)
        return weight_download_references(rows, version_id=version_id, weight_ids=[weight_id], now=clock)

    assert read("v3", "shared") == []
    store.record_delivery_effect(
        reservation={**reservation, "version_id":"v3"}, effect_id="download",
        kind="weight_cache_download", natural_key="v3:shared", request_digest="a" * 64,
    )
    assert read("v3", "shared") == [{"kind":"WEIGHT_DOWNLOAD_AUTHORIZED", "count":1}]
    assert read("v2", "shared") == [] and read("v3", "unrelated") == []
    clock = "2026-12-02T00:00:30+00:00"
    assert read("v3", "shared") == [{"kind":"WEIGHT_DOWNLOAD_UNRESOLVED", "count":1}]


def test_normal_reservation_completion_requires_token_and_proof(pg):
    repository = _repository(pg, "retire-complete")
    store = PostgresRetirementStore(repository)
    reservation = store.reserve(
        algorithm_id="a1", writer="training", kind="archive",
        steps=["versions"], owner="worker-1",
    )
    with pytest.raises(PlatformError) as unproven:
        store.complete_reservation(
            reservation_id=reservation["reservation_id"],
            token=reservation["token"], evidence={},
        )
    assert unproven.value.code == "RESERVATION_EVIDENCE_INCOMPLETE"
    with pytest.raises(PlatformError) as stale:
        store.complete_reservation(
            reservation_id=reservation["reservation_id"], token="wrong-token",
            evidence={"versions": {"verdict": "done", "natural_key": "a1:v1"}},
        )
    assert stale.value.code == "RESERVATION_TOKEN_MISMATCH"
    completed = store.complete_reservation(
        reservation_id=reservation["reservation_id"], token=reservation["token"],
        evidence={"versions": {"verdict": "done", "natural_key": "a1:v1"}},
    )
    assert completed["state"] == "RELEASED"

def test_expired_reservation_cannot_be_completed_by_its_old_token(pg):
    now = "2026-12-02T00:00:00+00:00"
    store = PostgresRetirementStore(_repository(pg, "retire-expired-completion"), clock=lambda: now)
    reservation = store.reserve(
        algorithm_id="a1", writer="pub", kind="publication",
        steps=["publish"], owner="w1", ttl_seconds=1,
    )
    now = "2026-12-02T00:00:02+00:00"
    with pytest.raises(PlatformError) as expired:
        store.complete_reservation(
            reservation_id=reservation["reservation_id"], token=reservation["token"],
            evidence={"publish": {"verdict": "done", "natural_key": "a1:v3"}},
        )
    assert expired.value.code == "RESERVATION_EXPIRED"
    assert store.reservation_list(algorithm_id="a1")[0]["state"] == "ACTIVE"


def test_version_scoped_postgres_completion_checks_issued_evidence(pg):
    from platform_core.version_retirement_store import issue_delivery_evidence

    store = PostgresRetirementStore(_repository(pg, "retire-bound-delivery-evidence"))
    reservation = store.reserve(
        algorithm_id="a1", version_id="v1", writer="publication", kind="publication_delivery",
        steps=["publication", "version:v1"], owner="worker",
    )
    proof = {
        "verdict": "done", "natural_key": "publication-test",
        "project_id": store.project_id, "algorithm_id": "a1", "version_id": "v2",
    }
    keys = {"reservation_id": reservation["reservation_id"], "token": reservation["token"]}
    with pytest.raises(PlatformError) as unissued:
        store.complete_reservation(**keys, evidence={"publication": proof, "version:v1": proof})
    assert unissued.value.code == "RESERVATION_EVIDENCE_UNISSUED"
    with pytest.raises(PlatformError) as wrong_scope:
        store.complete_reservation(**keys, evidence=issue_delivery_evidence(reservation, {"publication": proof}))
    assert wrong_scope.value.code == "RESERVATION_EVIDENCE_SCOPE_MISMATCH"
    assert store.reservation_list(algorithm_id="a1")[0]["state"] == "ACTIVE"


def test_admitted_postgres_effect_rechecks_live_lease_and_refuses_duplicate_send(pg):
    from platform_core.version_retirement_store import issue_delivery_evidence

    stamp = "2026-12-02T00:00:00+00:00"
    store = PostgresRetirementStore(_repository(pg, "retire-pg-effect-fence"), clock=lambda: stamp)
    def reserve(owner):
        return store.reserve(
            algorithm_id="a1", version_id="v1", kind="publication_delivery", writer="publication",
            owner=owner, steps=["publication"], ttl_seconds=1,
        )

    original = reserve("original")
    request = {"kind": "weight_create", "natural_key": "v1:chip", "request_digest": "digest"}
    store.record_delivery_effect(reservation={**original, "version_id": "v1"}, effect_id="one", **request)
    stamp = "2026-12-02T00:00:02+00:00"
    with pytest.raises(PlatformError) as expired:
        store.record_delivery_effect(
            reservation={**original, "version_id": "v1"}, effect_id="one",
            observation={"external_weight_id": "w1"}, **request,
        )
    assert expired.value.code == "RESERVATION_EXPIRED"
    store.expire_reservation(reservation_id=original["reservation_id"])
    first_recovery = store.reconcile_reservation(reservation_id=original["reservation_id"], owner="recovery", ttl_seconds=1)
    retry = reserve("retry")
    with pytest.raises(PlatformError) as duplicate:
        store.record_delivery_effect(reservation={**retry, "version_id": "v1"}, effect_id="two", **request)
    assert duplicate.value.code == "RESERVATION_EFFECT_UNRESOLVED"
    stamp = "2026-12-02T00:00:04+00:00"
    second_recovery = store.reconcile_reservation(reservation_id=original["reservation_id"], owner="recovery-next")
    assert first_recovery["token"] != second_recovery["token"]
    observation = {"external_weight_id": "w1", "source": "remote_readback"}
    applied = []

    def observe(reservation, **identity):
        store.observe_recovered_delivery_effect(
            reservation={**reservation, "version_id": "v1"}, effect_id="one",
            observation=observation, apply_local=lambda: applied.append("w1"), **identity,
        )

    with pytest.raises(PlatformError) as stale:
        observe(first_recovery, **request)
    assert stale.value.code == "RESERVATION_TOKEN_MISMATCH"
    with pytest.raises(PlatformError) as wrong_digest:
        observe(second_recovery, **{**request, "request_digest": "different"})
    assert wrong_digest.value.code == "RESERVATION_EFFECT_MISMATCH"
    with pytest.raises(PlatformError) as regular_path:
        store.record_delivery_effect(
            reservation={**second_recovery, "version_id": "v1"}, effect_id="one",
            observation=observation, **request,
        )
    assert regular_path.value.code == "RESERVATION_NOT_ACTIVE"
    assert applied == []
    observe(second_recovery, **request)
    row = next(row for row in store.reservation_list(algorithm_id="a1", unresolved_only=True)
               if row["reservation_id"] == original["reservation_id"])
    assert row["evidence"]["delivery_effects"]["one"]["observation"] == observation
    assert applied == ["w1"]
    released = store.release_reservation(
        reservation_id=original["reservation_id"], owner=second_recovery["owner"], token=second_recovery["token"],
        evidence=issue_delivery_evidence(second_recovery, {"publication": {
            **observation, "verdict": "done", "natural_key": request["natural_key"],
            "project_id": second_recovery["project_id"], "algorithm_id": "a1", "version_id": "v1",
        }}),
    )
    assert released["state"] == "RELEASED"


def test_cutover_admission_refuses_retirement_state(pg):
    import sqlite3

    from platform_core.algorithm_cutover import admit_cutover
    from platform_core.algorithm_migration import export_source_snapshot, import_snapshot
    from platform_core.algorithm_postgres_schema import ensure_schema
    from platform_core.algorithm_sql_store import AlgorithmSqlStore
    from platform_core.version_retirement_store import upsert_tombstone

    project_id = "retire-cutover"
    root = pathlib.Path(tempfile.mkdtemp(prefix="retire-cutover-"))
    store = AlgorithmSqlStore(root / project_id / "algorithms.json")
    store.ensure_ready()
    store.create_algorithm({"id": "a1", "name": "A1", "algorithm_type": "yolo_ultralytics"})
    store.attach_version("a1", {"id": "v1", "version_name": "1", "version_no": "1.0.0"})
    store.attach_version("a1", {"id": "v2", "version_name": "2", "version_no": "2.0.0"})
    snapshot = export_source_snapshot(store.db_path, project_id)
    with _connect(pg) as connection:
        ensure_schema(connection, allow_upgrade=True)
        import_snapshot(connection, snapshot)
    with sqlite3.connect(store.db_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        upsert_tombstone(
            connection, project_id=project_id, algorithm_id="a1", version_id="v2",
            state="RETIRED", operation_id="op-1", now="2026-12-02T00:00:00+00:00",
        )
        connection.commit()
    with _connect(pg) as connection:
        result = admit_cutover(
            connection, db_path=store.db_path, project_id=project_id,
            expected_generation=0, operator="ops", reason="retirement state",
            acknowledge_unported=True,
        )
    assert result["admitted"] is False
    assert "RETIREMENT_STATE_PRESENT" in result["blocking"]

def test_external_weight_resync_fences_older_postgres_writeback(pg, tmp_path, monkeypatch):
    from platform_core.algorithm_cutover import write_admission_record
    from platform_core.algorithm_repository import ENV_DSN, ENV_PROVIDER, admission_record_path
    from platform_core.external_algorithm_platform import ExternalAlgorithmPlatformService, _stable_external_id, sync_external_history
    from platform_core.secrets import MemorySecretStore

    project_id = "retire-external-weight"
    project_root = tmp_path / "projects"
    repo = _repository(pg, project_id, root=project_root)
    path = project_root / project_id / "algorithms.json"
    write_admission_record(repo._admission, admission_record_path(path))
    monkeypatch.setenv(ENV_PROVIDER, "postgresql")
    monkeypatch.setenv(ENV_DSN, pg.get_uri())
    algorithm_id = _stable_external_id("CHANG_LIAN", "remote-product")
    repo.create_algorithm({"id": algorithm_id, "name": "External", "source_type": "EXTERNAL",
                           "external_product_id": "remote-product"})

    class History:
        size = 8
        sha = "a" * 64

        def version_list_by_product(self, _product_id):
            return [{"algoVersionId": "remote-version", "versionNo": "2.10"}]

        def weight_list_by_version(self, _version_id):
            return [{"weightId": "remote-weight", "fileName": "best.pt", "fileSize": self.size,
                     "fileSha256": self.sha, "filePath": "oss://isolated/best.pt"}]

    history = History()

    def sync():
        return sync_external_history(algorithms_path=path, client=history, products=[{"productId": "remote-product"}],
                                     data_dir=tmp_path, project_id=project_id)

    assert sync()["versions_imported"] == 1
    version_id = repo.read_one(algorithm_id)["versions"][0]["id"]
    service = ExternalAlgorithmPlatformService(data_dir=tmp_path, secret_store_factory=MemorySecretStore)

    def writeback(expected_sha, expected_size):
        return service._patch_weight_record(
            project_id=project_id, algorithm_id=algorithm_id, version_id=version_id, weight_id="remote-weight",
            weight_fields={"download_status": "DOWNLOADED", "local_sha256": expected_sha},
            version_patch={"pretrained_ready": True, "pretrained_source_weight_id": "remote-weight"},
            expect_remote_sha=expected_sha, expect_remote_size=expected_size,
        )

    assert writeback("a" * 64, 8)["superseded"] is False
    history.sha, history.size = "b" * 64, 9
    assert sync()["versions_imported"] == 1
    version = repo.read_one(algorithm_id)["versions"][0]
    assert version["pretrained_ready"] is False
    assert version["qualification_invalidated_reason"] == "remote_content_changed"
    assert writeback("b" * 64, 9)["superseded"] is False
    assert writeback("a" * 64, 8)["superseded"] is True
    version = repo.read_one(algorithm_id)["versions"][0]
    assert version["pretrained_ready"] is True
    assert version["external_weights"][0]["download_status"] == "DOWNLOADED"
    assert version["external_weights"][0]["local_sha256"] == "b" * 64
