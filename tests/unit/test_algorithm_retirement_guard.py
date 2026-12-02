"""F1/F5: the real archive entry honours the gate and the permanent tombstone."""
from __future__ import annotations

from pathlib import Path

import pytest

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
        "framework": "ultralytics", "stored_path": _model(tmp_path, f"{version_id}.pt"),
    }


def _store(tmp_path: Path) -> AlgorithmSqlStore:
    store = AlgorithmSqlStore(tmp_path / "algorithms.json")
    store.ensure_ready()
    store.replace_all([{
        "id": "a", "name": "算法A", "source_type": "LOCAL", "current_version_id": "v5",
        "versions": [_version(tmp_path, f"v{n}", f"{n}.0.0") for n in range(1, 6)],
    }])
    return store


def _preflight(store: AlgorithmSqlStore) -> dict:
    deps = PreflightDependencies(
        read_algorithm=lambda project_id, algorithm_id: (
            store.read_one(algorithm_id) if project_id == store.project_id else None
        ),
        list_artifacts=lambda *_: [],
        active_references=lambda *_: [],
        read_publication=lambda *_: None,
        now=lambda: "2026-12-02T00:00:00+00:00",
        list_object_references=lambda *_: [],
        list_frozen_task_references=lambda *_: [],
        list_incomplete_retirements=lambda *_: [],
        list_cache_references=lambda *_: [],
        list_deployment_references=lambda *_: [],
    )
    return retirement_preflight(
        dependencies=deps, project_id=store.project_id, algorithm_id="a",
        action="rollback", expected_current_version_id="v5", target_version_id="v4",
    )


def _prepare(store: AlgorithmSqlStore) -> dict:
    preflight = _preflight(store)
    assert preflight["preflight_passed"] is True, preflight["blockers"]
    return prepare_from_confirmed_preflight(
        store, preflight=preflight, operator="ops", lease_owner="worker-1",
        ttl_seconds=300,
    )


def test_an_active_gate_refuses_a_new_archive(tmp_path: Path):
    store = _store(tmp_path)
    prepared = _prepare(store)
    assert prepared["operation"]["stage"] == "PREPARED"

    with pytest.raises(PlatformError) as gate:
        store.attach_version("a", _version(tmp_path, "late-1", "9.0.0"))
    assert gate.value.code == "RETIREMENT_IN_PROGRESS"

    # The retired identity itself is refused by the tombstone, not just the gate.
    with pytest.raises(PlatformError) as retired:
        store.attach_version("a", {"id": "v5", "version_name": "M5"})
    assert retired.value.code == "ALGORITHM_VERSION_RETIRED"


def test_the_tombstone_still_refuses_the_version_after_the_operation_completes(tmp_path: Path):
    store = _store(tmp_path)
    prepared = _prepare(store)
    operation = prepared["operation"]
    retirement = RetirementStore(store.db_path)
    steps = [
        ("PREPARED", "REMOTE_SEND_AUTHORIZED"),
        ("REMOTE_SEND_AUTHORIZED", "REMOTE_RETIRED"),
        ("REMOTE_RETIRED", "LOCAL_SWITCH_PENDING"),
        ("LOCAL_SWITCH_PENDING", "LOCAL_SWITCHED"),
        ("LOCAL_SWITCHED", "ASSET_CLEANUP_PENDING"),
        ("ASSET_CLEANUP_PENDING", "CLEANED"),
        ("CLEANED", "COMPLETED"),
    ]
    for expected, next_stage in steps:
        retirement.advance(
            owner="worker-1", project_id=store.project_id,
            operation_id=operation["operation_id"],
            expected_stage=expected, next_stage=next_stage,
            fence_token=operation["fence_token"],
        )
    finished = retirement.get_operation(
        project_id=store.project_id, operation_id=operation["operation_id"],
    )
    assert finished["stage"] == "COMPLETED" and finished["gate_state"] == ""

    # The gate is gone, the tombstone is not: the retired version stays retired.
    with pytest.raises(PlatformError) as retired:
        store.attach_version("a", {"id": "v5", "version_name": "M5"})
    assert retired.value.code == "ALGORITHM_VERSION_RETIRED"
    # A genuinely new version is accepted again.
    stored = store.attach_version("a", _version(tmp_path, "v6", "6.0.0"))
    assert stored["id"] == "v6"
