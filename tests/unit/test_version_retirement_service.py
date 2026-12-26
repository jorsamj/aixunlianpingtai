"""D: one authoritative Confirmed -> PREPARED entry for the SQLite authority."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from platform_core.algorithm_repository import AlgorithmAdmissionRequired, write_authority_barrier
from platform_core.algorithm_sql_store import AlgorithmSqlStore
from platform_core.errors import PlatformError
from platform_core.version_retirement_preflight import (
    PreflightDependencies,
    retirement_preflight,
)
from platform_core.version_retirement_service import prepare_from_confirmed_preflight
from platform_core.version_retirement_store import RetirementStore


def _model(tmp_path: Path, name: str) -> str:
    path = tmp_path / name
    path.write_bytes(b"weights-" + name.encode())
    return str(path)


def _version(tmp_path: Path, version_id: str, number: str) -> dict:
    return {
        "id": version_id, "version_name": f"M{number}", "version_no": number,
        "training_status": "SUCCEEDED", "artifact_verified": True, "trainable": True,
        "framework": "ultralytics",
        "stored_path": _model(tmp_path, f"{version_id}.pt"),
    }


def _store(tmp_path: Path, current: str = "v5", versions=None) -> AlgorithmSqlStore:
    store = AlgorithmSqlStore(tmp_path / "algorithms.json")
    store.ensure_ready()
    rows = versions if versions is not None else [
        _version(tmp_path, f"v{n}", f"{n}.0.0") for n in range(1, 6)
    ]
    store.replace_all([{
        "id": "a", "name": "算法A", "source_type": "LOCAL",
        "current_version_id": current, "versions": rows,
    }])
    return store


def _preflight(store: AlgorithmSqlStore, **overrides) -> dict:
    deps = PreflightDependencies(
        read_algorithm=lambda project_id, algorithm_id: (
            store.read_one(algorithm_id) if project_id == store.project_id else None
        ),
        list_artifacts=lambda *_: [],
        active_references=lambda *_: [],
        read_publication=lambda *_: None,
        read_algorithm_revision=lambda _, algorithm_id: store.algorithm_revision(algorithm_id),
        read_reservation_watermark=lambda pid, aid: RetirementStore(store.db_path).reservation_watermark(
            project_id=pid, algorithm_id=aid,
        ),
        now=lambda: "2026-12-02T00:00:00+00:00",
        list_object_references=lambda *_: [],
        list_frozen_task_references=lambda *_: [],
        list_incomplete_retirements=lambda *_: [],
        list_cache_references=lambda *_: [],
        list_deployment_references=lambda *_: [],
    )
    kwargs = {
        "project_id": store.project_id, "algorithm_id": "a", "action": "rollback",
        "expected_current_version_id": "v5", "target_version_id": "v4",
    }
    kwargs.update(overrides)
    return retirement_preflight(dependencies=deps, **kwargs)


def test_retirement_sqlite_mutations_refuse_a_stale_writer(tmp_path: Path):
    store = _store(tmp_path)
    preflight = _preflight(store)
    retirement = RetirementStore(store.db_path)
    assert write_authority_barrier(
        store.json_path, project_id=store.project_id, phase="POSTGRES_ACTIVE",
        operation_id="cutover", writer_generation=1, admission_id="admission",
    )

    with pytest.raises(AlgorithmAdmissionRequired) as prepared:
        prepare_from_confirmed_preflight(
            store, preflight=preflight, operator="ops", lease_owner="worker-1",
        )
    assert prepared.value.code == "ALGORITHM_SQLITE_STALE_AFTER_CUTOVER"
    with pytest.raises(AlgorithmAdmissionRequired) as reservation:
        retirement.reserve(
            project_id=store.project_id, algorithm_id="a", owner="publisher",
            writer="publication", kind="publication", steps=["publication"],
        )
    assert reservation.value.code == "ALGORITHM_SQLITE_STALE_AFTER_CUTOVER"


def test_confirmed_preflight_becomes_one_prepared_transaction(tmp_path: Path):
    store = _store(tmp_path)
    preflight = _preflight(store)
    assert preflight["preflight_passed"] is True, preflight["blockers"]

    result = prepare_from_confirmed_preflight(
        store, preflight=preflight, operator="ops", lease_owner="worker-1",
        ttl_seconds=120, now="2026-12-02T00:00:10+00:00",
    )

    operation = result["operation"]
    assert operation["stage"] == "PREPARED" and operation["gate_state"] == "RETIRING"
    assert operation["target_version_id"] == "v4"
    assert operation["retirement_version_id"] == "v5"
    assert operation["request_fingerprint"] == result["request_fingerprint"]
    assert len(result["request_fingerprint"]) == 64
    assert result["plan"]["preflight_digest"] == result["plan"]["preflight_digest"]
    assert result["tombstone"]["state"] == "RETIRING"
    assert result["tombstone"]["version_id"] == "v5"

    # PREPARED is not execution: the pointer and the revision do not move.
    stored = store.read_one("a")
    assert stored["current_version_id"] == "v5"
    from platform_core.version_retirement_store import RetirementStore

    assert RetirementStore(store.db_path).schema_version() == "3"
    assert store.algorithm_revision("a") == 0


def test_discovery_preflight_cannot_establish_prepared(tmp_path: Path):
    store = _store(tmp_path)
    discovery = _preflight(store, mode="discovery")
    assert discovery["discovery_only"] is True
    with pytest.raises(PlatformError) as failure:
        prepare_from_confirmed_preflight(
            store, preflight=discovery, operator="ops", lease_owner="worker-1",
        )
    assert failure.value.code == "RETIREMENT_PREFLIGHT_NOT_CONFIRMED"


def test_stale_preflight_is_refused_after_the_current_version_moves(tmp_path: Path):
    store = _store(tmp_path)
    preflight = _preflight(store)
    store.attach_version("a", _version(tmp_path, "v6", "6.0.0"))
    with pytest.raises(PlatformError) as failure:
        prepare_from_confirmed_preflight(
            store, preflight=preflight, operator="ops", lease_owner="worker-1",
        )
    assert failure.value.code == "RETIREMENT_PREFLIGHT_STALE"
    # Nothing was written: no operation row, no gate, no tombstone.
    from platform_core.algorithm_retirement_bridge import is_version_retired

    import sqlite3

    with sqlite3.connect(store.db_path) as connection:
        operations = connection.execute(
            "SELECT COUNT(*) FROM version_retirements"
        ).fetchone()[0]
        retired = is_version_retired(
            connection, project_id=store.project_id, algorithm_id="a", version_id="v5",
        )
    assert operations == 0 and retired is False


def test_tampering_with_target_does_not_grant_prepared(tmp_path: Path):
    store = _store(tmp_path)
    preflight = _preflight(store)
    preflight["requested_target_version_id"] = "v3"
    with pytest.raises(PlatformError) as failure:
        prepare_from_confirmed_preflight(
            store, preflight=preflight, operator="ops", lease_owner="worker-1",
            now="2026-12-02T00:00:10+00:00",
        )
    assert failure.value.code == "RETIREMENT_PREFLIGHT_UNISSUED"
    assert RetirementStore(store.db_path).active_operation(project_id=store.project_id, algorithm_id="a") is None


def test_operation_id_is_idempotent_and_a_second_retirement_is_refused(tmp_path: Path):
    store = _store(tmp_path)
    preflight = _preflight(store)
    first = prepare_from_confirmed_preflight(
        store, preflight=preflight, operator="ops", lease_owner="worker-1",
        operation_id="op-1", now="2026-12-02T00:00:10+00:00",
    )
    second = prepare_from_confirmed_preflight(
        store, preflight=preflight, operator="ops", lease_owner="worker-1",
        operation_id="op-1", now="2026-12-02T00:00:20+00:00",
    )
    assert second["idempotent"] is True
    assert second["request_fingerprint"] == first["request_fingerprint"]
    assert second["operation"]["stage"] == "PREPARED"

    with pytest.raises(PlatformError) as failure:
        prepare_from_confirmed_preflight(
            store, preflight=preflight, operator="ops", lease_owner="worker-2",
            operation_id="op-2", now="2026-12-02T00:00:30+00:00",
        )
    assert failure.value.code == "RETIREMENT_ALREADY_IN_PROGRESS"

    from platform_core.algorithm_retirement_bridge import retirement_tombstone
    import sqlite3

    with sqlite3.connect(store.db_path) as connection:
        rows = connection.execute(
            "SELECT operation_id, plan_json FROM version_retirements"
        ).fetchall()
        tombstone = retirement_tombstone(
            connection, project_id=store.project_id, algorithm_id="a", version_id="v5",
        )
    assert [row[0] for row in rows] == ["op-1"]
    plan = json.loads(rows[0][1])
    assert plan["contract"] == "algorithm-retirement-prepare-v1"
    assert plan["expected_algorithm_revision"] == 0
    assert tombstone["operation_id"] == "op-1"

def test_replaying_an_operation_with_different_evidence_is_refused(tmp_path: Path):
    store = _store(tmp_path)
    preflight = _preflight(store)
    prepare_from_confirmed_preflight(
        store, preflight=preflight, operator="ops", lease_owner="worker-1",
        operation_id="op-1", now="2026-12-02T00:00:10+00:00",
    )
    changed = dict(preflight)
    changed["plan_summary"] = {**dict(preflight.get("plan_summary") or {}), "tampered": True}
    with pytest.raises(PlatformError) as conflict:
        prepare_from_confirmed_preflight(
            store, preflight=changed, operator="ops", lease_owner="worker-1",
            operation_id="op-1", now="2026-12-02T00:00:20+00:00",
        )
    assert conflict.value.code == "RETIREMENT_IDEMPOTENCY_CONFLICT"


def test_stale_expected_revision_is_refused(tmp_path: Path):
    store = _store(tmp_path)
    preflight = _preflight(store)
    with pytest.raises(PlatformError) as stale:
        prepare_from_confirmed_preflight(
            store, preflight=preflight, operator="ops", lease_owner="worker-1",
            expected_algorithm_revision=store.algorithm_revision("a") + 1,
            now="2026-12-02T00:00:10+00:00",
        )
    assert stale.value.code == "ALGORITHM_REVISION_CONFLICT"


def test_preflight_revision_is_not_replaced_when_current_is_unchanged(tmp_path: Path):
    store = _store(tmp_path)
    preflight = _preflight(store)
    store.patch_algorithm("a", {"remark": "Changed after preflight"})
    assert store.read_one("a")["current_version_id"] == "v5"

    with pytest.raises(PlatformError) as stale:
        prepare_from_confirmed_preflight(
            store, preflight=preflight, operator="ops", lease_owner="worker-1",
        )
    assert stale.value.code == "ALGORITHM_REVISION_CONFLICT"
    assert RetirementStore(store.db_path).active_operation(project_id=store.project_id, algorithm_id="a") is None


def test_confirmed_preflight_without_captured_revision_is_refused(tmp_path: Path):
    store = _store(tmp_path)
    preflight = _preflight(store)
    preflight.pop("algorithm_revision")
    with pytest.raises(PlatformError) as missing:
        prepare_from_confirmed_preflight(
            store, preflight=preflight, operator="ops", lease_owner="worker-1",
            expected_algorithm_revision=store.algorithm_revision("a"),
        )
    assert missing.value.code == "RETIREMENT_PREFLIGHT_REVISION_REQUIRED"


def test_expired_preflight_cannot_create_an_operation(tmp_path: Path):
    store = _store(tmp_path)
    preflight = _preflight(store)
    with pytest.raises(PlatformError) as expired:
        prepare_from_confirmed_preflight(
            store, preflight=preflight, operator="ops", lease_owner="worker-1",
            now="2026-12-02T00:05:00+00:00",
        )
    assert expired.value.code == "RETIREMENT_PREFLIGHT_EXPIRED"
    assert RetirementStore(store.db_path).active_operation(project_id=store.project_id, algorithm_id="a") is None


def test_plain_mapping_cannot_replay_confirmed_evidence(tmp_path: Path):
    store = _store(tmp_path)
    unissued = dict(_preflight(store))
    with pytest.raises(PlatformError) as rejected:
        prepare_from_confirmed_preflight(
            store, preflight=unissued, operator="ops", lease_owner="worker-1",
            now="2026-12-02T00:00:10+00:00",
        )
    assert rejected.value.code == "RETIREMENT_PREFLIGHT_UNISSUED"
    assert RetirementStore(store.db_path).active_operation(project_id=store.project_id, algorithm_id="a") is None


def test_catalog_cannot_use_legacy_store_to_prepare(tmp_path: Path):
    catalog = _store(tmp_path)
    store = RetirementStore(catalog.db_path)
    with pytest.raises(PlatformError) as unissued:
        store.prepare(
            project_id=catalog.project_id, operation_id="unissued",
            lease_owner="worker-1", fence_token="token",
        )
    assert unissued.value.code == "RETIREMENT_CONFIRMED_PREFLIGHT_REQUIRED"


def test_non_current_deletion_does_not_require_a_previous_version(tmp_path: Path):
    store = _store(tmp_path, current="v1")
    preflight = _preflight(
        store, action="delete_version", retirement_version_id="v2",
        expected_current_version_id="v1", target_version_id="",
    )
    assert preflight["preflight_passed"] is True, preflight["blockers"]
    result = prepare_from_confirmed_preflight(
        store, preflight=preflight, operator="ops", lease_owner="worker-1",
        now="2026-12-02T00:00:10+00:00",
    )
    assert result["operation"]["action"] == "delete_version"
    assert result["tombstone"]["version_id"] == "v2"
    assert store.read_one("a")["current_version_id"] == "v1"


def test_completed_asset_write_after_preflight_invalidates_gate_admission(tmp_path: Path):
    from platform_core.model_artifacts import ModelArtifactRepository

    project = tmp_path / "projects" / "p"
    project.mkdir(parents=True)
    store = _store(project)
    preflight = _preflight(store)
    version = next(row for row in store.read_one("a")["versions"] if row["id"] == "v5")
    ModelArtifactRepository(tmp_path).upsert({
        "artifact_id": "late-v5", "project_id": "p", "algorithm_id": "a", "version_id": "v5",
        "artifact_kind": "original", "target": "original", "file_name": "model.pt",
        "source_path": version["stored_path"], "sha256": "a" * 64, "size_bytes": 10,
    })
    assert store.algorithm_revision("a") == preflight["algorithm_revision"]
    with pytest.raises(PlatformError) as conflict:
        prepare_from_confirmed_preflight(
            store, preflight=preflight, operator="ops", lease_owner="worker-1",
            now="2026-12-02T00:00:10+00:00",
        )
    assert conflict.value.code == "RETIREMENT_RESERVATION_WATERMARK_CHANGED"
    assert RetirementStore(store.db_path).active_operation(project_id="p", algorithm_id="a") is None
