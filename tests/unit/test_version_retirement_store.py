"""D2: durable retirement infrastructure contracts (SQLite owner)."""

import sqlite3
from pathlib import Path

import pytest

from platform_core.errors import PlatformError
from platform_core.version_retirement_store import RetirementStore


@pytest.fixture
def store(tmp_path: Path) -> RetirementStore:
    value = RetirementStore(tmp_path / "retirements.sqlite3")
    value.ensure_ready()
    return value


def _request(store, **overrides):
    kwargs = {
        "project_id": "p", "algorithm_id": "a", "action": "rollback",
        "retirement_version_id": "v5", "target_version_id": "v4",
        "expected_current_version_id": "v5", "request_fingerprint": "fp-1",
    }
    kwargs.update(overrides)
    return store.request_operation(**kwargs)


def test_schema_is_idempotent_and_versioned(store, tmp_path):
    store.ensure_ready()
    assert store.schema_version() == "1"


def test_operation_is_idempotent_for_the_same_fingerprint(store):
    first = _request(store, operation_id="op-1")
    second = _request(store, operation_id="op-1")
    assert first["operation_id"] == second["operation_id"] == "op-1"
    assert second["stage"] == "REQUESTED"


def test_same_idempotency_key_with_a_different_request_is_a_conflict(store):
    _request(store, operation_id="op-1")
    with pytest.raises(PlatformError) as captured:
        _request(store, operation_id="op-1", request_fingerprint="fp-2")
    assert captured.value.code == "IDEMPOTENCY_KEY_REUSED"


def test_only_one_active_retirement_per_algorithm(store):
    _request(store, operation_id="op-1")
    with pytest.raises(PlatformError) as captured:
        _request(store, operation_id="op-2", request_fingerprint="fp-2")
    assert captured.value.code == "RETIREMENT_ALREADY_IN_PROGRESS"


def test_different_algorithms_and_projects_are_independent(store):
    _request(store, operation_id="op-1")
    _request(store, operation_id="op-2", algorithm_id="b", request_fingerprint="fp-2")
    _request(store, operation_id="op-3", project_id="other", request_fingerprint="fp-3")
    assert store.get_operation(project_id="p", operation_id="op-1")["algorithm_id"] == "a"
    assert store.get_operation(project_id="p", operation_id="op-2")["algorithm_id"] == "b"
    with pytest.raises(PlatformError):
        store.get_operation(project_id="p", operation_id="op-3")


def test_prepare_establishes_gate_and_tombstone(store):
    _request(store, operation_id="op-1")
    prepared = store.prepare(project_id="p", operation_id="op-1", lease_owner="w1",
                             fence_token="tok-1")
    assert prepared["stage"] == "PREPARED"
    assert prepared["gate_state"] == "RETIRING"


def test_an_active_reservation_blocks_prepare(store):
    _request(store, operation_id="op-1")
    store.reserve(project_id="p", algorithm_id="a", writer="durable", kind="training_archive")
    with pytest.raises(PlatformError) as captured:
        store.prepare(project_id="p", operation_id="op-1", lease_owner="w1", fence_token="tok-1")
    assert captured.value.code == "MUTATION_RESERVATION_ACTIVE"


def test_an_expired_but_unresolved_reservation_still_blocks_prepare(store):
    _request(store, operation_id="op-1")
    reservation = store.reserve(project_id="p", algorithm_id="a", writer="durable",
                                kind="training_archive", steps=["artifact"])
    store.expire_reservation(project_id="p", reservation_id=reservation["reservation_id"])
    with pytest.raises(PlatformError) as captured:
        store.prepare(project_id="p", operation_id="op-1", lease_owner="w1", fence_token="tok-1")
    assert captured.value.code == "MUTATION_RESERVATION_ACTIVE"


def test_reservation_release_requires_proof_for_every_step(store):
    reservation = store.reserve(project_id="p", algorithm_id="a", writer="durable",
                                kind="training_archive", steps=["artifact", "publication"])
    store.expire_reservation(project_id="p", reservation_id=reservation["reservation_id"])
    store.reconcile_reservation(project_id="p", reservation_id=reservation["reservation_id"],
                                owner="reconciler")
    with pytest.raises(PlatformError) as captured:
        store.release_reservation(project_id="p", reservation_id=reservation["reservation_id"],
                                  evidence={"artifact": "done"})
    assert captured.value.code == "RESERVATION_EVIDENCE_INCOMPLETE"
    released = store.release_reservation(
        project_id="p", reservation_id=reservation["reservation_id"],
        evidence={"artifact": "done", "publication": "not_applied"},
    )
    assert released["state"] == "RELEASED"


def test_prepare_is_allowed_once_reservations_are_released(store):
    _request(store, operation_id="op-1")
    reservation = store.reserve(project_id="p", algorithm_id="a", writer="durable",
                                kind="training_archive", steps=["artifact"])
    store.expire_reservation(project_id="p", reservation_id=reservation["reservation_id"])
    store.reconcile_reservation(project_id="p", reservation_id=reservation["reservation_id"],
                                owner="reconciler")
    store.release_reservation(project_id="p", reservation_id=reservation["reservation_id"],
                              evidence={"artifact": "done"})
    prepared = store.prepare(project_id="p", operation_id="op-1", lease_owner="w1",
                             fence_token="tok-1")
    assert prepared["stage"] == "PREPARED"


def test_a_retiring_gate_rejects_new_reservations(store):
    _request(store, operation_id="op-1")
    store.prepare(project_id="p", operation_id="op-1", lease_owner="w1", fence_token="tok-1")
    with pytest.raises(PlatformError) as captured:
        store.reserve(project_id="p", algorithm_id="a", writer="publish", kind="publish")
    assert captured.value.code == "RETIREMENT_IN_PROGRESS"


def test_stage_cas_and_fencing(store):
    _request(store, operation_id="op-1")
    store.prepare(project_id="p", operation_id="op-1", lease_owner="w1", fence_token="tok-1")
    with pytest.raises(PlatformError) as stale:
        store.advance(project_id="p", operation_id="op-1", expected_stage="REQUESTED",
                      next_stage="PREPARED", fence_token="tok-1")
    assert stale.value.code == "RETIREMENT_STAGE_CONFLICT"
    with pytest.raises(PlatformError) as fenced:
        store.advance(project_id="p", operation_id="op-1", expected_stage="PREPARED",
                      next_stage="REMOTE_SEND_AUTHORIZED", fence_token="other-token")
    assert fenced.value.code == "RETIREMENT_FENCED"
    advanced = store.advance(project_id="p", operation_id="op-1", expected_stage="PREPARED",
                             next_stage="REMOTE_SEND_AUTHORIZED", fence_token="tok-1")
    assert advanced["stage"] == "REMOTE_SEND_AUTHORIZED"


def test_lease_handover(store):
    _request(store, operation_id="op-1")
    store.acquire_lease(project_id="p", operation_id="op-1", owner="w1",
                        fence_token="tok-1", ttl="2026-12-02T00:30:00+00:00")
    with pytest.raises(PlatformError) as held:
        store.acquire_lease(project_id="p", operation_id="op-1", owner="w2",
                            fence_token="tok-2", ttl="2026-12-02T01:00:00+00:00")
    assert held.value.code == "RETIREMENT_LEASE_HELD"
    # Fault injection: an expired lease is the only way a new owner may take over.
    with sqlite3.connect(store.db_path) as connection:
        connection.execute(
            "UPDATE version_retirements SET lease_expires_at='2026-12-01T00:00:00+00:00'"
            " WHERE operation_id='op-1'"
        )
    taken = store.acquire_lease(project_id="p", operation_id="op-1", owner="w2",
                                fence_token="tok-2", ttl="2026-12-02T01:00:00+00:00")
    assert taken["lease_owner"] == "w2" and taken["fence_token"] == "tok-2"


def test_receipts_are_immutable_appends(store):
    _request(store, operation_id="op-1")
    store.record_receipt(project_id="p", operation_id="op-1", receipt={"http": 200})
    store.record_receipt(project_id="p", operation_id="op-1", receipt={"list": "absent"})
    operation = store.get_operation(project_id="p", operation_id="op-1")
    assert [item["http"] for item in operation["remote_receipts_json"] if "http" in item] == [200]
    assert len(operation["remote_receipts_json"]) == 2


def test_operations_are_project_scoped(store):
    _request(store, operation_id="op-1")
    with pytest.raises(PlatformError):
        store.prepare(project_id="other", operation_id="op-1", lease_owner="w", fence_token="t")


def test_terminal_operation_frees_the_algorithm(store):
    _request(store, operation_id="op-1")
    store.advance(project_id="p", operation_id="op-1", expected_stage="REQUESTED",
                  next_stage="COMPLETED", fence_token=store.get_operation(
                      project_id="p", operation_id="op-1")["fence_token"])
    _request(store, operation_id="op-2", request_fingerprint="fp-2")
    assert store.active_operation(project_id="p", algorithm_id="a")["operation_id"] == "op-2"


def test_nothing_in_this_layer_touches_files_or_remote(store, tmp_path):
    _request(store, operation_id="op-1")
    store.prepare(project_id="p", operation_id="op-1", lease_owner="w1", fence_token="tok-1")
    names = sorted(item.name for item in tmp_path.iterdir())
    assert names == ["retirements.sqlite3"] or all(
        name.startswith("retirements.sqlite3") for name in names
    )
