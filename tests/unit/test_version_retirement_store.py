"""D2: durable retirement infrastructure contracts (SQLite owner)."""

import sqlite3
from pathlib import Path

import pytest

from platform_core.errors import PlatformError
from platform_core.version_retirement_store import RetirementStore


class Clock:
    def __init__(self, value="2026-12-02T00:00:00+00:00"):
        self.value = value

    def __call__(self) -> str:
        return self.value

    def advance(self, seconds: int) -> None:
        from datetime import datetime, timedelta, timezone

        current = datetime.fromisoformat(self.value)
        self.value = (current + timedelta(seconds=seconds)).isoformat()


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def store(tmp_path: Path, clock: Clock) -> RetirementStore:
    value = RetirementStore(tmp_path / "retirements.sqlite3", clock=clock)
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


def _preflight(store, clock, ops="op-1"):
    _request(store, operation_id=ops, plan={"preflight_digest": "a" * 64})
    return store.advance(owner="w1", project_id="p", operation_id=ops, expected_stage="REQUESTED",
                         next_stage="PREFLIGHTED", fence_token=store.get_operation(
                             project_id="p", operation_id=ops)["fence_token"])


def _prepared(store, clock, ops="op-1", token="tok-1"):
    _preflight(store, clock, ops)
    return store.prepare(project_id="p", operation_id=ops, lease_owner="w1",
                         fence_token=token, ttl_seconds=120)


def test_schema_is_idempotent_and_versioned(store):
    store.ensure_ready()
    assert store.schema_version() == "3"


def test_operation_is_idempotent_for_the_same_fingerprint(store):
    first = _request(store, operation_id="op-1")
    second = _request(store, operation_id="op-1")
    assert first["operation_id"] == second["operation_id"] == "op-1"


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
    assert store.get_operation(project_id="p", operation_id="op-2")["algorithm_id"] == "b"
    with pytest.raises(PlatformError):
        store.get_operation(project_id="p", operation_id="op-3")


def test_preparing_requires_the_preflight_stage(store, clock):
    _request(store, operation_id="op-1")
    with pytest.raises(PlatformError) as captured:
        store.prepare(project_id="p", operation_id="op-1", lease_owner="w1", fence_token="tok-1")
    assert captured.value.code == "RETIREMENT_STAGE_CONFLICT"


def test_prepare_establishes_gate_tombstone_and_live_lease(store, clock):
    prepared = _prepared(store, clock)
    assert prepared["stage"] == "PREPARED"
    assert prepared["gate_state"] == "RETIRING"
    assert prepared["lease_owner"] == "w1"


def test_advance_cannot_establish_prepared(store, clock):
    preflighted = _preflight(store, clock)
    with pytest.raises(PlatformError) as forbidden:
        store.advance(
            owner="w1", project_id="p", operation_id="op-1", expected_stage="PREFLIGHTED",
            next_stage="PREPARED", fence_token=preflighted["fence_token"],
        )
    assert forbidden.value.code == "RETIREMENT_TRANSITION_FORBIDDEN"
    assert store.get_operation(project_id="p", operation_id="op-1")["stage"] == "PREFLIGHTED"


def test_send_authorization_cannot_be_rearmed_after_failure(store, clock):
    _prepared(store, clock)
    store.advance(
        owner="w1", project_id="p", operation_id="op-1", expected_stage="PREPARED",
        next_stage="REMOTE_SEND_AUTHORIZED", fence_token="tok-1",
    )
    with pytest.raises(PlatformError) as forbidden:
        store.advance(
            owner="w1", project_id="p", operation_id="op-1",
            expected_stage="REMOTE_SEND_AUTHORIZED",
            next_stage="FAILED_RETRYABLE", fence_token="tok-1",
        )
    assert forbidden.value.code == "RETIREMENT_TRANSITION_FORBIDDEN"
    unknown = store.advance(
        owner="w1", project_id="p", operation_id="op-1",
        expected_stage="REMOTE_SEND_AUTHORIZED",
        next_stage="REMOTE_RETIRE_UNKNOWN", fence_token="tok-1",
    )
    assert unknown["gate_state"] == "RETIRING"


def test_not_applied_is_not_evidence_of_remote_retirement(store, clock):
    _prepared(store, clock)
    identity = {"owner": "w1", "project_id": "p", "operation_id": "op-1", "fence_token": "tok-1"}
    store.advance(**identity, expected_stage="PREPARED", next_stage="REMOTE_SEND_AUTHORIZED")
    with pytest.raises(PlatformError) as receipt:
        store.advance(
            **identity, expected_stage="REMOTE_SEND_AUTHORIZED", next_stage="REMOTE_RETIRED",
            evidence={"verdict": "not_applied", "natural_key": "version:v5"},
        )
    assert receipt.value.code == "RETIREMENT_EVIDENCE_MISSING"
    assert store.get_operation(project_id="p", operation_id="op-1")["stage"] == "REMOTE_SEND_AUTHORIZED"


def test_gate_state_is_derived_and_a_prepared_operation_cannot_cancel(store, clock):
    _prepared(store, clock)
    identity = {"owner": "w1", "project_id": "p", "operation_id": "op-1", "fence_token": "tok-1"}
    with pytest.raises(PlatformError) as forged:
        store.advance(**identity, expected_stage="PREPARED", next_stage="BLOCKED", gate_state="FORGED")
    assert forged.value.code == "RETIREMENT_GATE_TRANSITION_FORBIDDEN"

    store.advance(**identity, expected_stage="PREPARED", next_stage="BLOCKED")
    store.advance(**identity, expected_stage="BLOCKED", next_stage="PREFLIGHTED")
    with pytest.raises(PlatformError) as cancelled:
        store.advance(**identity, expected_stage="PREFLIGHTED", next_stage="CANCELLED")
    assert cancelled.value.code == "RETIREMENT_GATE_TRANSITION_FORBIDDEN"
    operation = store.get_operation(project_id="p", operation_id="op-1")
    assert operation["gate_state"] == "RETIRING"


def test_illegal_stage_jumps_are_refused(store, clock):
    _prepared(store, clock)
    with pytest.raises(PlatformError) as captured:
        store.advance(owner="w1", project_id="p", operation_id="op-1", expected_stage="PREPARED",
                      next_stage="COMPLETED", fence_token="tok-1")
    assert captured.value.code == "RETIREMENT_TRANSITION_FORBIDDEN"


def test_cancellation_is_refused_after_the_gate_exists(store, clock):
    _prepared(store, clock)
    with pytest.raises(PlatformError):
        store.advance(owner="w1", project_id="p", operation_id="op-1", expected_stage="PREPARED",
                      next_stage="CANCELLED", fence_token="tok-1")


def test_an_expired_lease_cannot_advance_state(store, clock):
    _prepared(store, clock, token="tok-1")
    clock.advance(600)
    with pytest.raises(PlatformError) as captured:
        store.advance(owner="w1", project_id="p", operation_id="op-1", expected_stage="PREPARED",
                      next_stage="REMOTE_SEND_AUTHORIZED", fence_token="tok-1")
    assert captured.value.code == "RETIREMENT_LEASE_EXPIRED"


def test_renew_lease_requires_ownership_and_a_live_lease(store, clock):
    _prepared(store, clock, token="tok-1")
    renewed = store.renew_lease(project_id="p", operation_id="op-1", owner="w1",
                                fence_token="tok-1", ttl_seconds=120)
    assert renewed["lease_owner"] == "w1"
    with pytest.raises(PlatformError) as fenced:
        store.renew_lease(project_id="p", operation_id="op-1", owner="w2",
                          fence_token="tok-2", ttl_seconds=120)
    assert fenced.value.code == "RETIREMENT_FENCED"
    clock.advance(600)
    with pytest.raises(PlatformError) as expired:
        store.renew_lease(project_id="p", operation_id="op-1", owner="w1",
                          fence_token="tok-1", ttl_seconds=120)
    assert expired.value.code == "RETIREMENT_LEASE_EXPIRED"


def test_takeover_requires_an_expired_lease(store, clock):
    _prepared(store, clock, token="tok-1")
    with pytest.raises(PlatformError) as held:
        store.acquire_lease(project_id="p", operation_id="op-1", owner="w2",
                            fence_token="tok-2", ttl_seconds=60)
    assert held.value.code == "RETIREMENT_LEASE_HELD"
    clock.advance(600)
    with pytest.raises(PlatformError) as reused:
        store.acquire_lease(
            project_id="p", operation_id="op-1", owner="w1", fence_token="tok-1",
        )
    assert reused.value.code == "RETIREMENT_FENCE_ROTATION_REQUIRED"
    taken = store.acquire_lease(project_id="p", operation_id="op-1", owner="w2",
                                fence_token="tok-2", ttl_seconds=60)
    assert taken["lease_owner"] == "w2" and taken["fence_token"] == "tok-2"


def test_an_active_reservation_blocks_prepare(store, clock):
    _preflight(store, clock)
    store.reserve(project_id="p", algorithm_id="a", writer="durable",
                  kind="training_archive", steps=["artifact"])
    with pytest.raises(PlatformError) as captured:
        store.prepare(project_id="p", operation_id="op-1", lease_owner="w1", fence_token="tok-1")
    assert captured.value.code == "MUTATION_RESERVATION_ACTIVE"


def test_an_expired_but_unresolved_reservation_still_blocks_prepare(store, clock):
    _preflight(store, clock)
    reservation = store.reserve(project_id="p", algorithm_id="a", writer="durable",
                                kind="training_archive", steps=["artifact"])
    clock.advance(600)
    store.expire_reservation(project_id="p", reservation_id=reservation["reservation_id"])
    with pytest.raises(PlatformError) as captured:
        store.prepare(project_id="p", operation_id="op-1", lease_owner="w1", fence_token="tok-1")
    assert captured.value.code == "MUTATION_RESERVATION_ACTIVE"


def test_reservation_release_requires_keyed_evidence(store, clock):
    reservation = store.reserve(project_id="p", algorithm_id="a", writer="durable",
                                kind="training_archive", steps=["artifact"], owner="w1")
    with pytest.raises(PlatformError) as early:
        store.expire_reservation(project_id="p", reservation_id=reservation["reservation_id"])
    assert early.value.code == "RESERVATION_NOT_EXPIRED"
    clock.advance(600)
    store.expire_reservation(project_id="p", reservation_id=reservation["reservation_id"])
    reconciled = store.reconcile_reservation(
        project_id="p", reservation_id=reservation["reservation_id"], owner="reconciler",
    )
    token = reconciled["token"]
    assert token != reservation["token"], "reconciliation rotates the token"
    with pytest.raises(PlatformError) as unproven:
        store.release_reservation(
            project_id="p", reservation_id=reservation["reservation_id"], owner="reconciler",
            token=token, evidence={"artifact": "done"},
        )
    assert unproven.value.code == "RESERVATION_EVIDENCE_INCOMPLETE"
    with pytest.raises(PlatformError) as wrong_owner:
        store.release_reservation(
            project_id="p", reservation_id=reservation["reservation_id"], owner="intruder",
            token=token,
            evidence={"artifact": {"verdict": "done", "natural_key": "artifact:1"}},
        )
    assert wrong_owner.value.code == "RESERVATION_OWNER_MISMATCH"
    with pytest.raises(PlatformError) as stale_token:
        store.release_reservation(
            project_id="p", reservation_id=reservation["reservation_id"], owner="reconciler",
            token=reservation["token"],
            evidence={"artifact": {"verdict": "done", "natural_key": "artifact:1"}},
        )
    assert stale_token.value.code == "RESERVATION_TOKEN_MISMATCH"
    released = store.release_reservation(
        project_id="p", reservation_id=reservation["reservation_id"], owner="reconciler",
        token=token,
        evidence={"artifact": {"verdict": "done", "natural_key": "artifact:1"}},
    )
    assert released["state"] == "RELEASED"


def test_expired_reservation_cannot_be_completed_by_its_old_token(store, clock):
    reservation = store.reserve(
        project_id="p", algorithm_id="a", writer="pub", kind="publication",
        steps=["publish"], owner="w1", ttl_seconds=1,
    )
    clock.advance(2)
    with pytest.raises(PlatformError) as expired:
        store.complete_reservation(
            project_id="p", reservation_id=reservation["reservation_id"],
            token=reservation["token"],
            evidence={"publish": {"verdict": "done", "natural_key": "a:v5"}},
        )
    assert expired.value.code == "RESERVATION_EXPIRED"
    assert store.reservation_list(project_id="p", algorithm_id="a")[0]["state"] == "ACTIVE"


def test_recovery_owner_is_fenced_after_reconciliation_lease_expires(store, clock):
    reservation = store.reserve(
        project_id="p", algorithm_id="a", writer="publication", kind="publication",
        owner="original", steps=["publication"], ttl_seconds=1,
    )
    identity = {"project_id": "p", "reservation_id": reservation["reservation_id"]}
    clock.advance(2)
    store.expire_reservation(**identity)
    recovery = store.reconcile_reservation(**identity, owner="recover-a", ttl_seconds=1)
    with pytest.raises(PlatformError) as held:
        store.reconcile_reservation(**identity, owner="recover-b")
    assert held.value.code == "RESERVATION_NOT_EXPIRED"
    clock.advance(2)
    with pytest.raises(PlatformError) as expired:
        store.release_reservation(
            **identity, owner="recover-a", token=recovery["token"],
            evidence={"publication": {"verdict": "done", "natural_key": "test"}},
        )
    assert expired.value.code == "RESERVATION_EXPIRED"
    successor = store.reconcile_reservation(**identity, owner="recover-b")
    assert successor["token"] != recovery["token"]


def test_remote_send_authorization_survives_takeover_and_blocks_replay(store, clock):
    from platform_core.version_retirement_store import issue_delivery_evidence

    scope = {"project_id": "p", "algorithm_id": "a", "version_id": "v5"}
    def reserve(owner):
        return store.reserve(
            **scope, writer="publication", kind="publication_delivery",
            owner=owner, steps=["publication"], ttl_seconds=1,
        )

    first = reserve("original")
    request = {"kind": "weight_create", "natural_key": "version:chip", "request_digest": "digest"}
    store.record_delivery_effect(
        project_id="p", reservation={**first, "version_id": "v5"}, effect_id="send-1", **request,
    )
    clock.advance(2)
    store.expire_reservation(project_id="p", reservation_id=first["reservation_id"])
    successor = store.reconcile_reservation(project_id="p", reservation_id=first["reservation_id"], owner="recovery")
    with pytest.raises(PlatformError) as late:
        store.record_delivery_effect(
            project_id="p", reservation={**first, "version_id": "v5"}, effect_id="send-1",
            observation={"external_weight_id": "w1"}, **request,
        )
    assert late.value.code == "RESERVATION_TOKEN_MISMATCH"

    second = reserve("retry")
    with pytest.raises(PlatformError) as replay:
        store.record_delivery_effect(
            project_id="p", reservation={**second, "version_id": "v5"}, effect_id="send-2", **request,
        )
    assert replay.value.code == "RESERVATION_EFFECT_UNRESOLVED"
    with pytest.raises(PlatformError) as release:
        store.release_reservation(
            project_id="p", reservation_id=successor["reservation_id"], owner="recovery", token=successor["token"],
            evidence=issue_delivery_evidence(successor, {
                "publication": {**scope, "verdict": "done", "natural_key": "made-up"},
            }),
        )
    assert release.value.code == "RESERVATION_EFFECT_UNRESOLVED"


def test_version_scoped_reservation_refuses_unissued_completion(store):
    reservation = store.reserve(
        project_id="p", algorithm_id="a", version_id="v5", writer="publication",
        kind="publication_delivery", owner="worker", steps=["publication", "version:v5"],
    )
    forged = {
        "verdict": "done", "natural_key": "made-up",
        "project_id": "p", "algorithm_id": "a", "version_id": "v5",
        "reservation_id": reservation["reservation_id"],
    }
    with pytest.raises(PlatformError) as evidence:
        store.complete_reservation(
            project_id="p", reservation_id=reservation["reservation_id"], token=reservation["token"],
            evidence={"publication": forged, "version:v5": forged},
        )
    assert evidence.value.code == "RESERVATION_EVIDENCE_UNISSUED"
    assert store.reservation_list(project_id="p", algorithm_id="a")[0]["state"] == "ACTIVE"


def test_reservation_requires_declared_steps(store):
    with pytest.raises(PlatformError) as captured:
        store.reserve(project_id="p", algorithm_id="a", writer="durable", kind="archive")
    assert captured.value.code == "RESERVATION_STEPS_REQUIRED"


def test_a_retiring_gate_rejects_new_reservations(store, clock):
    _prepared(store, clock)
    with pytest.raises(PlatformError) as captured:
        store.reserve(project_id="p", algorithm_id="a", writer="publish", kind="publish",
                      steps=["publication"])
    assert captured.value.code == "RETIREMENT_IN_PROGRESS"


def test_full_legal_path_reaches_completed(store, clock):
    _prepared(store, clock, token="tok-1")
    path = [
        ("PREPARED", "REMOTE_SEND_AUTHORIZED"),
        ("REMOTE_SEND_AUTHORIZED", "REMOTE_RETIRE_UNKNOWN"),
        ("REMOTE_RETIRE_UNKNOWN", "REMOTE_RETIRED"),
        ("REMOTE_RETIRED", "LOCAL_SWITCH_PENDING"),
        ("LOCAL_SWITCH_PENDING", "LOCAL_SWITCHED"),
        ("LOCAL_SWITCHED", "ASSET_CLEANUP_PENDING"),
        ("ASSET_CLEANUP_PENDING", "CLEANED"),
        ("CLEANED", "COMPLETED"),
    ]
    for current, nxt in path:
        record = store.advance(owner="w1", project_id="p", operation_id="op-1", expected_stage=current,
                               next_stage=nxt, fence_token="tok-1",
                               evidence=(
                                   {"verdict": "applied", "natural_key": nxt.lower()}
                                   if nxt in ("REMOTE_RETIRED", "LOCAL_SWITCHED", "COMPLETED")
                                   else None
                               ))
    assert record["stage"] == "COMPLETED"
    _request(store, operation_id="op-2", request_fingerprint="fp-2",
             plan={"preflight_digest": "b" * 64})
    assert store.active_operation(project_id="p", algorithm_id="a")["operation_id"] == "op-2"


def test_fencing_rejects_a_stale_worker(store, clock):
    _prepared(store, clock, token="tok-1")
    with pytest.raises(PlatformError) as fenced:
        store.advance(owner="w1", project_id="p", operation_id="op-1", expected_stage="PREPARED",
                      next_stage="REMOTE_SEND_AUTHORIZED", fence_token="other")
    assert fenced.value.code == "RETIREMENT_FENCED"


def test_receipts_are_immutable_appends(store, clock):
    _prepared(store, clock)
    store.record_receipt(project_id="p", operation_id="op-1", receipt={"http": 200})
    store.record_receipt(project_id="p", operation_id="op-1", receipt={"list": "absent"})
    operation = store.get_operation(project_id="p", operation_id="op-1")
    assert len(operation["remote_receipts_json"]) == 2


def test_operations_are_project_scoped(store, clock):
    _prepared(store, clock)
    with pytest.raises(PlatformError):
        store.advance(owner="w1", project_id="other", operation_id="op-1", expected_stage="PREPARED",
                      next_stage="REMOTE_SEND_AUTHORIZED", fence_token="tok-1")


def test_invalid_clock_values_are_rejected(tmp_path):
    store = RetirementStore(tmp_path / "x.sqlite3", clock=lambda: "not-a-date")
    with pytest.raises(PlatformError) as captured:
        store.ensure_ready()
    assert captured.value.code in {"RETIREMENT_TIMESTAMP_INVALID"}

def test_terminal_stage_keeps_the_permanent_tombstone(store, clock):
    _prepared(store, clock)
    steps = [
        ("PREPARED", "REMOTE_SEND_AUTHORIZED", ""),
        ("REMOTE_SEND_AUTHORIZED", "REMOTE_RETIRED", ""),
        ("REMOTE_RETIRED", "LOCAL_SWITCH_PENDING", ""),
        ("LOCAL_SWITCH_PENDING", "LOCAL_SWITCHED", ""),
        ("LOCAL_SWITCHED", "ASSET_CLEANUP_PENDING", ""),
        ("ASSET_CLEANUP_PENDING", "CLEANED", ""),
        ("CLEANED", "COMPLETED", ""),
    ]
    for expected, next_stage, gate in steps:
        clock.advance(1)
        store.advance(owner="w1", 
            project_id="p", operation_id="op-1", expected_stage=expected,
            next_stage=next_stage, fence_token="tok-1", gate_state=gate,
            evidence=(
                {"verdict": "applied", "natural_key": next_stage.lower()}
                if next_stage in ("REMOTE_RETIRED", "LOCAL_SWITCHED", "COMPLETED")
                else None
            ),
        )
    finished = store.get_operation(project_id="p", operation_id="op-1")
    assert finished["stage"] == "COMPLETED"
    assert finished["gate_state"] == "", "a terminal stage releases the algorithm gate"
    with sqlite3.connect(store.db_path) as connection:
        row = connection.execute(
            "SELECT state,version_id,operation_id FROM version_retirement_tombstones"
        ).fetchone()
    assert row == ("RETIRED", "v5", "op-1"), "the tombstone outlives the terminal state"


def test_v2_schema_upgrades_and_keeps_retirement_rows(store, clock):
    _request(store, operation_id="op-1")
    with sqlite3.connect(store.db_path) as connection:
        connection.execute("DROP TABLE version_retirement_tombstones")
        connection.execute("UPDATE retirement_meta SET value='2' WHERE name='d2_schema'")
        connection.commit()
    reopened = RetirementStore(store.db_path, clock=clock)
    reopened.ensure_ready()
    assert reopened.schema_version() == "3"
    with sqlite3.connect(store.db_path) as connection:
        tables = {
            row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        stage = connection.execute(
            "SELECT stage FROM version_retirements WHERE operation_id='op-1'"
        ).fetchone()[0]
    assert "version_retirement_tombstones" in tables
    assert stage == "REQUESTED", "existing operations survive the upgrade"

def test_failed_retryable_only_returns_to_the_failed_stage(store, clock):
    _prepared(store, clock)
    clock.advance(1)
    store.advance(owner="w1", 
        project_id="p", operation_id="op-1", expected_stage="PREPARED",
        next_stage="FAILED_RETRYABLE", fence_token="tok-1", last_error="remote timeout",
    )
    clock.advance(1)
    with pytest.raises(PlatformError) as wrong:
        store.advance(owner="w1", 
            project_id="p", operation_id="op-1", expected_stage="FAILED_RETRYABLE",
            next_stage="REMOTE_RETIRED", fence_token="tok-1",
        )
    assert wrong.value.code == "RETIREMENT_RECOVERY_STAGE_FORBIDDEN"
    clock.advance(1)
    recovered = store.advance(owner="w1", 
        project_id="p", operation_id="op-1", expected_stage="FAILED_RETRYABLE",
        next_stage="PREPARED", fence_token="tok-1",
    )
    assert recovered["stage"] == "PREPARED"

def test_advance_requires_the_lease_owner_not_just_the_token(store, clock):
    _prepared(store, clock)
    clock.advance(1)
    with pytest.raises(PlatformError) as other_owner:
        store.advance(
            owner="w2", project_id="p", operation_id="op-1",
            expected_stage="PREPARED", next_stage="REMOTE_SEND_AUTHORIZED",
            fence_token="tok-1",
        )
    assert other_owner.value.code == "RETIREMENT_FENCED"
    with pytest.raises(PlatformError) as missing_owner:
        store.advance(
            owner="", project_id="p", operation_id="op-1",
            expected_stage="PREPARED", next_stage="REMOTE_SEND_AUTHORIZED",
            fence_token="tok-1",
        )
    assert missing_owner.value.code == "RETIREMENT_OWNER_REQUIRED"
    advanced = store.advance(
        owner="w1", project_id="p", operation_id="op-1",
        expected_stage="PREPARED", next_stage="REMOTE_SEND_AUTHORIZED",
        fence_token="tok-1",
    )
    assert advanced["stage"] == "REMOTE_SEND_AUTHORIZED"


def test_a_live_lease_cannot_be_replaced_even_by_the_same_owner(store, clock):
    _prepared(store, clock)
    with pytest.raises(PlatformError) as held:
        store.acquire_lease(
            project_id="p", operation_id="op-1", owner="w1", fence_token="tok-9",
        )
    assert held.value.code == "RETIREMENT_LEASE_HELD"

def test_preflight_stage_requires_bound_preflight_evidence(store, clock):
    _request(store, operation_id="op-1")  # no preflight digest in the plan
    token = store.get_operation(project_id="p", operation_id="op-1")["fence_token"]
    with pytest.raises(PlatformError) as missing:
        store.advance(
            owner="w1", project_id="p", operation_id="op-1",
            expected_stage="REQUESTED", next_stage="PREFLIGHTED", fence_token=token,
        )
    assert missing.value.code == "RETIREMENT_PREFLIGHT_EVIDENCE_MISSING"
    assert store.get_operation(project_id="p", operation_id="op-1")["stage"] == "REQUESTED"


def test_remote_retired_requires_a_durable_receipt(store, clock):
    _prepared(store, clock)
    for current, nxt in (
        ("PREPARED", "REMOTE_SEND_AUTHORIZED"),
        ("REMOTE_SEND_AUTHORIZED", "REMOTE_RETIRE_UNKNOWN"),
    ):
        store.advance(
            owner="w1", project_id="p", operation_id="op-1",
            expected_stage=current, next_stage=nxt, fence_token="tok-1",
        )
    with pytest.raises(PlatformError) as missing:
        store.advance(
            owner="w1", project_id="p", operation_id="op-1",
            expected_stage="REMOTE_RETIRE_UNKNOWN", next_stage="REMOTE_RETIRED",
            fence_token="tok-1",
        )
    assert missing.value.code == "RETIREMENT_EVIDENCE_MISSING"
    assert store.get_operation(project_id="p", operation_id="op-1")["stage"] == "REMOTE_RETIRE_UNKNOWN"
    proven = store.advance(
        owner="w1", project_id="p", operation_id="op-1",
        expected_stage="REMOTE_RETIRE_UNKNOWN", next_stage="REMOTE_RETIRED",
        fence_token="tok-1",
        evidence={"verdict": "applied", "natural_key": "remote:v5"},
    )
    assert proven["stage"] == "REMOTE_RETIRED"

def test_cancellation_is_only_legal_before_preparation(store, clock):
    _request(store, operation_id="op-1", plan={"preflight_digest": "a" * 64})
    cancelled = store.advance(
        owner="w1", project_id="p", operation_id="op-1",
        expected_stage="REQUESTED", next_stage="PREFLIGHTED",
        fence_token=store.get_operation(project_id="p", operation_id="op-1")["fence_token"],
    )
    assert cancelled["stage"] == "PREFLIGHTED"
    cancelled = store.advance(
        owner="w1", project_id="p", operation_id="op-1",
        expected_stage="PREFLIGHTED", next_stage="CANCELLED",
        fence_token=store.get_operation(project_id="p", operation_id="op-1")["fence_token"],
    )
    assert cancelled["stage"] == "CANCELLED"
    _prepared(store, clock, ops="op-2")
    with pytest.raises(PlatformError) as forbidden:
        store.advance(
            owner="w1", project_id="p", operation_id="op-2",
            expected_stage="PREPARED", next_stage="CANCELLED", fence_token="tok-1",
        )
    assert forbidden.value.code == "RETIREMENT_TRANSITION_FORBIDDEN"
    assert store.get_operation(project_id="p", operation_id="op-2")["gate_state"] == "RETIRING"


def test_manual_intervention_keeps_the_gate_open(store, clock):
    _prepared(store, clock)
    store.advance(
        owner="w1", project_id="p", operation_id="op-1",
        expected_stage="PREPARED", next_stage="REMOTE_SEND_AUTHORIZED", fence_token="tok-1",
    )
    store.advance(
        owner="w1", project_id="p", operation_id="op-1",
        expected_stage="REMOTE_SEND_AUTHORIZED", next_stage="REMOTE_RETIRE_UNKNOWN",
        fence_token="tok-1",
    )
    manual = store.advance(
        owner="w1", project_id="p", operation_id="op-1",
        expected_stage="REMOTE_RETIRE_UNKNOWN", next_stage="MANUAL_INTERVENTION_REQUIRED",
        fence_token="tok-1",
    )
    assert manual["stage"] == "MANUAL_INTERVENTION_REQUIRED"
    assert manual["gate_state"] == "RETIRING", "manual handling keeps the gate unconverged"
    with pytest.raises(PlatformError) as forbidden:
        store.advance(
            owner="w1", project_id="p", operation_id="op-1",
            expected_stage="MANUAL_INTERVENTION_REQUIRED", next_stage="COMPLETED",
            fence_token="tok-1", evidence={"verdict": "done", "natural_key": "x"},
        )
    assert forbidden.value.code == "RETIREMENT_TRANSITION_FORBIDDEN"

def test_normal_completion_requires_token_and_per_step_proof(store):
    reservation = store.reserve(
        project_id="p", algorithm_id="a", writer="durable",
        kind="training_archive", steps=["artifact"], owner="w1",
    )
    with pytest.raises(PlatformError) as unproven:
        store.complete_reservation(
            project_id="p", reservation_id=reservation["reservation_id"],
            token=reservation["token"], evidence={},
        )
    assert unproven.value.code == "RESERVATION_EVIDENCE_INCOMPLETE"
    with pytest.raises(PlatformError) as stale:
        store.complete_reservation(
            project_id="p", reservation_id=reservation["reservation_id"],
            token="wrong-token",
            evidence={"artifact": {"verdict": "done", "natural_key": "artifact:1"}},
        )
    assert stale.value.code == "RESERVATION_TOKEN_MISMATCH"
    completed = store.complete_reservation(
        project_id="p", reservation_id=reservation["reservation_id"],
        token=reservation["token"],
        evidence={"artifact": {"verdict": "done", "natural_key": "artifact:1"}},
    )
    assert completed["state"] == "RELEASED"
    assert completed["evidence_json"]["artifact"]["natural_key"] == "artifact:1"
