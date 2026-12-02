"""F1/F5: the real archive entry honours the gate and the permanent tombstone."""
from __future__ import annotations

import sqlite3

from pathlib import Path

import pytest

from platform_core.algorithm_sql_store import AlgorithmSqlStore
from platform_core.errors import PlatformError
from platform_core.version_retirement_preflight import (
    PreflightDependencies,
    retirement_preflight,
)
from platform_core.version_retirement_service import prepare_from_confirmed_preflight
from platform_core.version_retirement_store import RetirementStore, utc_now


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


def _preflight(store: AlgorithmSqlStore, *, active_references=lambda *_: []) -> dict:
    deps = PreflightDependencies(
        read_algorithm=lambda project_id, algorithm_id: (
            store.read_one(algorithm_id) if project_id == store.project_id else None
        ),
        list_artifacts=lambda *_: [],
        active_references=active_references,
        read_publication=lambda *_: None,
        read_algorithm_revision=lambda _, algorithm_id: store.algorithm_revision(algorithm_id),
        read_reservation_watermark=lambda pid, aid: RetirementStore(store.db_path).reservation_watermark(
            project_id=pid, algorithm_id=aid,
        ),
        now=utc_now,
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


_STEPS = [
    ("PREPARED", "REMOTE_SEND_AUTHORIZED"),
    ("REMOTE_SEND_AUTHORIZED", "REMOTE_RETIRED"),
    ("REMOTE_RETIRED", "LOCAL_SWITCH_PENDING"),
    ("LOCAL_SWITCH_PENDING", "LOCAL_SWITCHED"),
    ("LOCAL_SWITCHED", "ASSET_CLEANUP_PENDING"),
    ("ASSET_CLEANUP_PENDING", "CLEANED"),
    ("CLEANED", "COMPLETED"),
]


def _complete(store: AlgorithmSqlStore, prepared: dict) -> dict:
    operation = prepared["operation"]
    retirement = RetirementStore(store.db_path)
    for expected, next_stage in _STEPS:
        retirement.advance(
            owner="worker-1", project_id=store.project_id,
            operation_id=operation["operation_id"],
            expected_stage=expected, next_stage=next_stage,
            fence_token=operation["fence_token"],
            evidence=(
                {"verdict": "applied", "natural_key": next_stage.lower()}
                if next_stage in ("REMOTE_RETIRED", "LOCAL_SWITCHED", "COMPLETED")
                else None
            ),
        )
    return retirement.get_operation(
        project_id=store.project_id, operation_id=operation["operation_id"],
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
    finished = _complete(store, _prepare(store))
    assert finished["stage"] == "COMPLETED" and finished["gate_state"] == ""

    # The gate is gone, the tombstone is not: the retired version stays retired.
    with pytest.raises(PlatformError) as retired:
        store.attach_version("a", {"id": "v5", "version_name": "M5"})
    assert retired.value.code == "ALGORITHM_VERSION_RETIRED"
    # A genuinely new version is accepted again.
    stored = store.attach_version("a", _version(tmp_path, "v6", "6.0.0"))
    assert stored["id"] == "v6"


def test_training_archive_rejects_retired_training_base_even_when_current_cas_matches(tmp_path):
    store = _store(tmp_path)
    _complete(store, _prepare(store))
    store.rollback_version("a", "v4", expected_current_version_id="v5", operation={},
                           now="2026-12-02T00:00:00+00:00", delete_current_version=True)
    with pytest.raises(PlatformError) as retired:
        store.attach_version_if_current(
            "a", {**_version(tmp_path, "late", "6.0.0"), "base_version_id": "v5", "job_id": "late-training"},
            expected_current_version_id="v4",
        )
    assert retired.value.code == "ALGORITHM_VERSION_RETIRED"
    assert store.read_one("a")["current_version_id"] == "v4"


def test_bulk_replace_preserves_surviving_versions_and_retirement_guard(tmp_path: Path):
    store = _store(tmp_path)
    stale = store.read_all()
    prepared = _prepare(store)

    for mutation in (
        lambda: store.replace_all(stale),
        lambda: store.patch_algorithm("a", {"name": "Changed"}),
        lambda: store.delete_algorithm("a"),
    ):
        with pytest.raises(PlatformError) as gate:
            mutation()
        assert gate.value.code == "RETIREMENT_IN_PROGRESS"
    assert store.read_all() == stale

    _complete(store, prepared)
    store.rollback_version(
        "a", "v4", expected_current_version_id="v5", operation={},
        now="2026-12-02T00:00:00+00:00", delete_current_version=True,
    )
    surviving = store.read_all()
    revision = store.algorithm_revision("a")
    store.replace_all(surviving)
    assert store.algorithm_revision("a") == revision
    with pytest.raises(PlatformError) as retired:
        store.replace_all(stale)
    assert retired.value.code == "ALGORITHM_VERSION_RETIRED"
    assert store.read_all() == surviving


def test_external_master_sync_preserves_active_retirement_and_updates_other_algorithms(tmp_path: Path):
    store = _store(tmp_path)
    store.patch_algorithm("a", {
        "source_type": "EXTERNAL", "provider_type": "CHANG_LIAN", "external_product_id": "p-a",
    })
    store.patch_version("a", "v5", {
        "external_version_id": "remote-v5",
        "external_weights": [{"weight_id": "w5", "external_version_id": "remote-v5"}],
    }, now="2026-12-02T00:00:00+00:00")
    store.create_algorithm({
        "id": "b", "name": "Other", "source_type": "EXTERNAL",
        "provider_type": "CHANG_LIAN", "external_product_id": "p-b",
    })
    _prepare(store)
    original = store.read_one("a")
    store.sync_external_algorithms({
        "p-a": {"name": "Changed during retirement"},
        "p-b": {"name": "Updated other"},
    }, provider="CHANG_LIAN", synced_at="2026-12-02T00:01:00+00:00")
    assert store.read_one("a") == original
    assert store.read_one("b")["name"] == "Updated other"


def test_external_version_tombstone_blocks_rebinding_under_a_new_local_id(tmp_path: Path):
    import sqlite3

    from platform_core.version_retirement_store import upsert_tombstone

    store = _store(tmp_path)
    with sqlite3.connect(store.db_path) as connection:
        upsert_tombstone(
            connection, project_id=store.project_id, algorithm_id="a", version_id="retired-v",
            external_algo_version_id="external-retired", state="RETIRED",
            operation_id="retired", now="2026-12-02T00:00:00+00:00",
        )
    changed = {**_version(tmp_path, "late", "6.0.0"), "external_version_id": "external-retired"}
    for mutate in (
        lambda: store.attach_version("a", changed),
        lambda: store.patch_version("a", "v4", {"external_version_id": "external-retired"}, now="2026-12-02T00:00:00+00:00"),
    ):
        with pytest.raises(PlatformError) as retired:
            mutate()
        assert retired.value.code == "ALGORITHM_VERSION_RETIRED"
    assert "late" not in {row["id"] for row in store.read_one("a")["versions"]}


def test_a_retired_algorithm_identity_cannot_be_recreated(tmp_path: Path):
    import sqlite3

    store = _store(tmp_path)
    _complete(store, _prepare(store))
    # The delete retirement removes the catalog row; the tombstone stays.
    with sqlite3.connect(store.db_path) as connection:
        connection.execute("DELETE FROM algorithm_versions WHERE algorithm_id='a'")
        connection.execute("DELETE FROM algorithm_external_analyses WHERE algorithm_id='a'")
        connection.execute("DELETE FROM algorithms WHERE id='a'")
        connection.commit()

    with pytest.raises(PlatformError) as created:
        store.create_algorithm({"id": "a", "name": "A again", "algorithm_type": "yolo"})
    assert created.value.code == "ALGORITHM_IDENTITY_RETIRED"

    with pytest.raises(PlatformError) as synced:
        store.sync_external_algorithms(
            {"p-1": {
                "id": "a", "name": "A external", "source_type": "EXTERNAL",
                "provider_type": "CHANG_LIAN", "external_product_id": "p-1",
                "versions": [], "external_analyses": [],
            }},
            provider="CHANG_LIAN", synced_at="2026-12-02T01:00:00Z",
        )
    assert synced.value.code == "ALGORITHM_IDENTITY_RETIRED"

    created_fresh = store.create_algorithm({
        "id": "a2", "name": "A2", "algorithm_type": "yolo",
    })
    assert created_fresh["id"] == "a2"

def test_patch_version_is_refused_while_the_gate_is_active(tmp_path: Path):
    store = _store(tmp_path)
    _prepare(store)
    # The retired identity itself is already tombstoned while RETIRING.
    with pytest.raises(PlatformError) as retired:
        store.patch_version("a", "v5", {"map50": 0.5}, now="2026-12-02T00:10:00+00:00")
    assert retired.value.code == "ALGORITHM_VERSION_RETIRED"
    # Any other version of the algorithm is blocked by the active gate.
    with pytest.raises(PlatformError) as gate:
        store.patch_version("a", "v4", {"map50": 0.5}, now="2026-12-02T00:10:00+00:00")
    assert gate.value.code == "RETIREMENT_IN_PROGRESS"


def test_patch_version_is_refused_after_retirement(tmp_path: Path):
    store = _store(tmp_path)
    _complete(store, _prepare(store))
    with pytest.raises(PlatformError) as retired:
        store.patch_version("a", "v5", {"map50": 0.5}, now="2026-12-02T00:10:00+00:00")
    assert retired.value.code == "ALGORITHM_VERSION_RETIRED"

def test_restore_refuses_a_snapshot_that_would_resurrect_a_retired_version(tmp_path: Path):
    from platform_core.algorithm_migration import (
        AlgorithmMigrationError,
        content_digest,
        export_source_snapshot_v2,
        restore_source_snapshot,
    )
    from platform_core.version_retirement_store import upsert_tombstone

    store = _store(tmp_path)
    snapshot = export_source_snapshot_v2(store.db_path, store.project_id)
    with sqlite3.connect(store.db_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        upsert_tombstone(
            connection, project_id=store.project_id, algorithm_id="a",
            version_id="v5", state="RETIRED", operation_id="op-1",
            now="2026-12-02T00:00:00+00:00",
        )
        connection.commit()

    with pytest.raises(AlgorithmMigrationError) as conflict:
        restore_source_snapshot(
            store.db_path, store.project_id, snapshot,
            assessment={
                "allowed": True, "blocking": [],
                "restore_content_digest": content_digest(snapshot),
            },
            confirmed=True,
        )
    assert conflict.value.code == "ALGORITHM_ROLLBACK_RETIRED_VERSION_CONFLICT"

def test_attach_if_current_is_refused_under_a_gate(tmp_path: Path):
    store = _store(tmp_path)
    _prepare(store)
    with pytest.raises(PlatformError) as gate:
        store.attach_version_if_current(
            "a", {"id": "late-v", "version_name": "late", "version_no": "9.0.0"},
            expected_current_version_id="v5",
        )
    assert gate.value.code == "RETIREMENT_IN_PROGRESS"
    with pytest.raises(PlatformError) as retired:
        store.attach_version_if_current(
            "a", {"id": "v5", "version_name": "M5", "version_no": "5.0.0"},
            expected_current_version_id="v5",
        )
    assert retired.value.code == "ALGORITHM_VERSION_RETIRED"


def test_attach_if_current_works_again_after_the_operation_completes(tmp_path: Path):
    store = _store(tmp_path)
    _complete(store, _prepare(store))
    stored = store.attach_version_if_current(
        "a", {"id": "v6", "version_name": "M6", "version_no": "6.0.0"},
        expected_current_version_id="v5",
    )
    assert stored["id"] == "v6"

def test_cutover_state_counts_reports_retirement_rows(tmp_path: Path):
    from platform_core.algorithm_cutover import retirement_state_counts

    store = _store(tmp_path)
    assert retirement_state_counts(store.db_path, store.project_id) == {}
    _prepare(store)
    counts = retirement_state_counts(store.db_path, store.project_id)
    assert counts["version_retirements"] == 1
    assert counts["version_retirement_tombstones"] == 1
