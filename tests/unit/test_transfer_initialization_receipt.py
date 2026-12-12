"""A stored initialization receipt is only evidence if it re-verifies."""
from __future__ import annotations

import hashlib

import pytest

from platform_core.ultralytics_transfer import (
    TransferInitializationError,
    _receipt_digest,
    verify_initialization_receipt,
)
from platform_core.training_transfer_plan import resolve_transfer_plan

SOURCE_SHA = hashlib.sha256(b"source").hexdigest()


def _plan(*, codes=("person", "fire")):
    row = resolve_transfer_plan(
        source={
            "kind": "mother_model", "asset_id": "pt_a", "sha256": SOURCE_SHA,
            "framework": "ultralytics", "task": "detect", "nc": 1,
            "names": [{"class_id": 0, "name": "person"}],
        },
        target={"nc": len(codes), "classes": [
            {"class_id": index, "code": code, "output_name": code}
            for index, code in enumerate(codes)
        ]},
    )
    return row


def _receipt(plan, *, task_id="train_model_init", status="verified", **overrides):
    classes = []
    for row in plan["classes"]:
        classes.append({
            "target_class_id": row["target_class_id"],
            "target_code": row["target_code"],
            "target_output_name": row["target_output_name"],
            "source_class_id": row["source_class_id"],
            "source_name": row["source_name"],
            "match_kind": row["match_kind"],
            "status": row["status"],
            "result": "FULL_ROW" if row["status"] == "mapped" else "NEW_INITIALIZED",
        })
    receipt = {
        "schema_version": 1, "policy_version": "yolo_detect_transfer_v1",
        "task_id": task_id, "plan_digest": plan["plan_digest"],
        "source_sha256": SOURCE_SHA, "framework": "ultralytics",
        "framework_version": "8.4.127", "requested_strategy": "auto",
        "resolved_strategy": plan["resolved_strategy"],
        "actual_strategy": plan["resolved_strategy"],
        "source_nc": 1, "target_nc": int(plan["target"]["nc"]), "status": status,
        "generic_transfer": {"copied_tensor_count": 10},
        "class_results": classes,
        "verification": {"mapped_rows_verified": True, "new_rows_untouched": True,
                         "target_schema_verified": True, "verified": True},
    }
    receipt.update(overrides)
    receipt["receipt_digest"] = _receipt_digest(receipt)
    return receipt


def test_a_real_receipt_verifies_against_its_plan():
    plan = _plan()
    receipt = _receipt(plan)
    assert verify_initialization_receipt(
        receipt, task_id="train_model_init", plan=plan, source_sha256=SOURCE_SHA,
    )["receipt_digest"] == receipt["receipt_digest"]


@pytest.mark.parametrize("mutate,code,resign", [
    (lambda r: {**r, "receipt_digest": "0" * 64}, "TRANSFER_RECEIPT_DIGEST_MISMATCH", False),
    (lambda r: {**r, "schema_version": 99}, "TRANSFER_RECEIPT_SCHEMA_UNSUPPORTED", True),
    (lambda r: {**r, "status": "failed"}, "TRANSFER_RECEIPT_NOT_VERIFIED", True),
    (lambda r: {**r, "verification": {"verified": False}}, "TRANSFER_RECEIPT_NOT_VERIFIED", True),
    (lambda r: {**r, "class_results": r["class_results"][:-1]}, "TRANSFER_RECEIPT_TARGET_INVALID", True),
    (lambda r: {**r, "source_nc": 999}, "TRANSFER_RECEIPT_PLAN_MISMATCH", True),
])
def test_tampered_receipt_bodies_are_rejected(mutate, code, resign):
    plan = _plan()
    receipt = mutate(_receipt(plan))
    if resign:
        # A forged receipt may carry a self-consistent digest; the semantic
        # checks must still reject it.
        receipt["receipt_digest"] = _receipt_digest(receipt)
    with pytest.raises(TransferInitializationError) as caught:
        verify_initialization_receipt(receipt, task_id="train_model_init", plan=plan)
    assert caught.value.code == code


def test_a_receipt_from_another_task_or_source_is_rejected():
    plan = _plan()
    with pytest.raises(TransferInitializationError) as caught:
        verify_initialization_receipt(
            _receipt(plan), task_id="train_someone_else", plan=plan)
    assert caught.value.code == "TRANSFER_RECEIPT_TASK_MISMATCH"
    with pytest.raises(TransferInitializationError) as caught:
        verify_initialization_receipt(
            _receipt(plan), plan=plan,
            source_sha256=hashlib.sha256(b"another").hexdigest())
    assert caught.value.code == "TRANSFER_RECEIPT_SOURCE_MISMATCH"


def test_a_receipt_that_does_not_match_the_frozen_plan_is_rejected():
    plan = _plan()
    other = _plan(codes=("car",))
    with pytest.raises(TransferInitializationError) as caught:
        verify_initialization_receipt(_receipt(plan), plan=other)
    assert caught.value.code == "TRANSFER_RECEIPT_PLAN_MISMATCH"

def test_transfer_contract_decision_distinguishes_history_from_a_managed_task():
    from platform_core.training_transfer_plan import (
        transfer_contract_decision,
    )

    plan = _plan()
    # A: genuinely historic task - no claim and no artifact.
    assert transfer_contract_decision({}, None)["status"] == "historical"
    assert transfer_contract_decision(None, None)["status"] == "historical"
    # B: the frozen payload carries the plan.
    managed = transfer_contract_decision(
        {"label_contract": {"transfer_plan": plan}}, None)
    assert managed["status"] == "managed" and managed["source"] == "frozen_payload"
    # B: an artifact-only plan is still managed evidence.
    artifact_only = transfer_contract_decision({}, plan)
    assert artifact_only["status"] == "managed" and artifact_only["source"] == "artifact"
    # C: the contract claims a digest but the plan is missing.
    missing = transfer_contract_decision(
        {"label_contract": {"transfer_plan_digest": plan["plan_digest"]}}, None)
    assert missing["status"] == "managed_missing"
    assert missing["code"] == "TRANSFER_PLAN_MISSING"
    # D: the artifact is corrupt (its own digest no longer matches).
    corrupt = dict(plan)
    corrupt["resolved_strategy"] = "scratch"
    decision = transfer_contract_decision(
        {"label_contract": {"transfer_plan_digest": plan["plan_digest"]}}, corrupt)
    assert decision["status"] == "managed_corrupt"
    assert decision["code"] == "TRANSFER_PLAN_CORRUPT"
    # E: the artifact is valid but belongs to another frozen identity.
    other = _plan(codes=("smoke",))
    mismatch = transfer_contract_decision(
        {"label_contract": {"transfer_plan_digest": plan["plan_digest"]}}, other)
    assert mismatch["status"] == "managed_corrupt"
    assert mismatch["code"] == "TRANSFER_PLAN_IDENTITY_MISMATCH"
    # E: the payload's own plan is inconsistent, so the task cannot be history.
    inconsistent = dict(plan)
    inconsistent["plan_digest"] = "0" * 64
    decision = transfer_contract_decision(
        {"label_contract": {"transfer_plan": inconsistent}}, plan)
    assert decision["status"] == "managed_corrupt"
    assert decision["code"] == "TRANSFER_PLAN_INCONSISTENT"

def test_a_full_frozen_plan_conflicting_with_its_digest_is_refused():
    from platform_core.training_transfer_plan import (
        transfer_contract_decision,
    )

    plan = _plan()
    other = _plan(codes=("smoke",))
    claim = {"label_contract": {"transfer_plan": plan,
                               "transfer_plan_digest": other["plan_digest"]}}
    decision = transfer_contract_decision(claim, None)
    assert decision["status"] == "managed_corrupt"
    assert decision["code"] == "TRANSFER_PLAN_IDENTITY_MISMATCH"

    # A complete frozen plan does not need the projection file at all.
    accepted = transfer_contract_decision({"label_contract": {"transfer_plan": plan}}, None)
    assert accepted["status"] == "managed"
    assert accepted["source"] == "frozen_payload"

    # A projection file may never outrank the frozen payload plan.
    proxy = _plan(codes=("car",))
    authoritative = transfer_contract_decision(
        {"label_contract": {"transfer_plan": plan}}, proxy)
    assert authoritative["source"] == "frozen_payload"
    assert authoritative["plan"]["plan_digest"] == plan["plan_digest"]


def test_an_unreadable_payload_is_never_a_historic_task():
    from platform_core.training_transfer_plan import (
        transfer_contract_decision,
    )

    unreadable = transfer_contract_decision(None, None, payload_readable=False)
    assert unreadable["status"] == "payload_unavailable"
    assert unreadable["code"] == "TRAINING_PAYLOAD_UNAVAILABLE"
    # A genuinely historic task has a readable payload without any claim.
    assert transfer_contract_decision({}, None)["status"] == "historical"
