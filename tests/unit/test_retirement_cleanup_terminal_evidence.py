"""Terminal cleanup evidence: a label alone must never finish an operation."""
from __future__ import annotations

import json
import sqlite3

import pytest

from platform_core.errors import PlatformError
from platform_core.version_retirement_store import retirement_step_evidence
from tests.unit.test_algorithm_retirement_guard import _isolated_pending

EVENT = "isolated_asset_cleanup"
BLOCKER = "isolated_asset_cleanup_blocked"


def _receipts(operation_id, inventory, *, observation=False):
    rows = []
    for key, asset in inventory.items():
        request_id = f"{operation_id}:{key}"
        phases = ["authorized", "deleted"] if asset["decision"] == "DELETE_EXCLUSIVE" else [
            "kept_shared" if asset["decision"] == "KEEP_SHARED" else "kept_history"
        ]
        for phase in phases:
            row = {"event": EVENT, "asset_key": key, "phase": phase, "request_id": request_id}
            if observation:
                row["observation"] = {"identity": asset["identity"], "state": "DELETED"}
            rows.append(row)
    return rows


def _write_journal(store, operation_id, receipts, *, stage=None):
    with sqlite3.connect(store.db_path) as connection:
        connection.execute(
            "UPDATE version_retirements SET remote_receipts_json=? WHERE operation_id=?",
            (json.dumps(receipts), operation_id),
        )
        if stage is not None:
            connection.execute(
                "UPDATE version_retirements SET stage=? WHERE operation_id=?", (stage, operation_id),
            )
        connection.commit()


def _release_deleted_assets(assets, inventory, operation_id):
    """Make the owner really report the deletion for every DELETE_EXCLUSIVE asset."""
    for key, asset in inventory.items():
        if asset["decision"] != "DELETE_EXCLUSIVE":
            continue
        path = assets.root / asset["identity"]
        if path.exists():
            path.unlink()
        path.with_suffix(".receipt").write_text(
            json.dumps({**asset, "request_id": f"{operation_id}:{key}", "state": "DELETED"}),
            encoding="utf-8",
        )


def test_legacy_terminal_labels_cannot_advance_to_cleaned(tmp_path):
    store, scope, args, retirement, assets = _isolated_pending(tmp_path)
    inventory = retirement["plan_json"]["isolated_cleanup_inventory"]
    _write_journal(store, args["operation_id"], _receipts(args["operation_id"], inventory))
    row = store.get_operation(**scope, operation_id=args["operation_id"])
    with pytest.raises(PlatformError) as invalid:
        store.advance(**scope, operation_id=args["operation_id"],
                      expected_stage="ASSET_CLEANUP_PENDING", next_stage="CLEANED",
                      owner=args["owner"], fence_token=args["token"],
                      evidence=retirement_step_evidence(row, "CLEANED", {"asset_count": len(inventory)}))
    assert invalid.value.code == "RETIREMENT_CLEANUP_TERMINAL_EVIDENCE_REQUIRED"
    assert store.get_operation(**scope, operation_id=args["operation_id"])["stage"] == "ASSET_CLEANUP_PENDING"


def test_legacy_cleaned_labels_cannot_advance_to_completed(tmp_path):
    store, scope, args, retirement, assets = _isolated_pending(tmp_path)
    inventory = retirement["plan_json"]["isolated_cleanup_inventory"]
    _write_journal(store, args["operation_id"], _receipts(args["operation_id"], inventory), stage="CLEANED")
    row = store.get_operation(**scope, operation_id=args["operation_id"])
    with pytest.raises(PlatformError) as invalid:
        store.advance(**scope, operation_id=args["operation_id"],
                      expected_stage="CLEANED", next_stage="COMPLETED",
                      owner=args["owner"], fence_token=args["token"],
                      evidence=retirement_step_evidence(row, "COMPLETED", {"asset_count": len(inventory)}))
    assert invalid.value.code == "RETIREMENT_CLEANUP_TERMINAL_EVIDENCE_REQUIRED"


def test_persisted_blocker_is_not_masked_by_old_labels(tmp_path):
    from platform_core.version_retirement_cleanup import execute_isolated_retirement_cleanup

    store, scope, args, retirement, assets = _isolated_pending(tmp_path)
    inventory = retirement["plan_json"]["isolated_cleanup_inventory"]
    assets.live_states["isolated-oss-object"] = "SHARED"
    with pytest.raises(PlatformError) as blocked:
        execute_isolated_retirement_cleanup(store, scope, **args, asset_owner=assets)
    assert blocked.value.code == "RETIREMENT_CLEANUP_EXCLUSIVITY_UNPROVEN"
    receipts = store.get_operation(**scope, operation_id=args["operation_id"])["remote_receipts_json"]
    assert receipts[-1]["event"] == BLOCKER
    _write_journal(store, args["operation_id"], _receipts(args["operation_id"], inventory))
    row = store.get_operation(**scope, operation_id=args["operation_id"])
    with pytest.raises(PlatformError) as invalid:
        store.advance(**scope, operation_id=args["operation_id"],
                      expected_stage="ASSET_CLEANUP_PENDING", next_stage="CLEANED",
                      owner=args["owner"], fence_token=args["token"],
                      evidence=retirement_step_evidence(row, "CLEANED", {"asset_count": len(inventory)}))
    assert invalid.value.code == "RETIREMENT_CLEANUP_TERMINAL_EVIDENCE_REQUIRED"


def test_cleaned_recovery_reverifies_and_records_before_completed(tmp_path):
    from platform_core.version_retirement_cleanup import VERIFIED_EVENT, execute_isolated_retirement_cleanup

    store, scope, args, retirement, assets = _isolated_pending(tmp_path)
    inventory = retirement["plan_json"]["isolated_cleanup_inventory"]
    _write_journal(store, args["operation_id"], _receipts(args["operation_id"], inventory), stage="CLEANED")
    # The labels say deleted, the owner still reports the object: recovery must
    # refuse, persist the blocker and stay CLEANED.
    with pytest.raises(PlatformError) as stale:
        execute_isolated_retirement_cleanup(store, scope, **args, asset_owner=assets)
    assert stale.value.code == "RETIREMENT_CLEANUP_RESULT_UNKNOWN"
    assert store.get_operation(**scope, operation_id=args["operation_id"])["stage"] == "CLEANED"
    # After the owner really reports the deletion, recovery re-reads it, records
    # the verification and only then completes.
    _release_deleted_assets(assets, inventory, args["operation_id"])
    finished = execute_isolated_retirement_cleanup(store, scope, **args, asset_owner=assets)
    assert finished["stage"] == "COMPLETED"
    from platform_core.version_retirement_cleanup import cleanup_progress
    assert cleanup_progress(finished) == {"total": 4, "deleted": 2, "retained": 2,
                                          "authorized_pending": 0, "pending": 0}
    verified = [row for row in (finished.get("remote_receipts") or finished.get("remote_receipts_json") or [])
                if row.get("event") == VERIFIED_EVENT]
    assert len(verified) == len(inventory)
    assert {row["observation"]["state"] for row in verified} == {"DELETED", "SHARED", "HISTORY"}


def test_forged_verification_record_is_rejected(tmp_path):
    store, scope, args, retirement, assets = _isolated_pending(tmp_path)
    inventory = retirement["plan_json"]["isolated_cleanup_inventory"]
    receipts = _receipts(args["operation_id"], inventory)
    receipts.append({"event": "isolated_asset_cleanup_verified", "asset_key": "isolated-oss-object",
                     "verified_phase": "deleted", "request_id": f"{args['operation_id']}:isolated-oss-object",
                     "observation": {"identity": "isolated-oss-object", "generation": "forged-v9",
                                     "sha256": "0" * 64, "size_bytes": 1, "state": "DELETED",
                                     "request_id": f"{args['operation_id']}:isolated-oss-object"}})
    _write_journal(store, args["operation_id"], receipts)
    row = store.get_operation(**scope, operation_id=args["operation_id"])
    with pytest.raises(PlatformError) as invalid:
        store.advance(**scope, operation_id=args["operation_id"],
                      expected_stage="ASSET_CLEANUP_PENDING", next_stage="CLEANED",
                      owner=args["owner"], fence_token=args["token"],
                      evidence=retirement_step_evidence(row, "CLEANED", {"asset_count": len(inventory)}))
    assert invalid.value.code == "RETIREMENT_CLEANUP_TERMINAL_EVIDENCE_REQUIRED"

def test_a_new_block_invalidates_earlier_verification_until_a_fresh_read(tmp_path):
    from platform_core.version_retirement_cleanup import (
        VERIFIED_EVENT, cleanup_blocker, execute_isolated_retirement_cleanup,
    )
    from platform_core.version_retirement_store import retirement_step_evidence

    store, scope, args, retirement, assets = _isolated_pending(tmp_path)
    inventory = retirement["plan_json"]["isolated_cleanup_inventory"]
    original_advance = store.advance

    def stop_before_completed(**kwargs):
        if kwargs.get("next_stage") == "COMPLETED":
            raise OSError("crash before COMPLETED commit")
        return original_advance(**kwargs)

    store.advance = stop_before_completed
    import pytest as _pytest
    with _pytest.raises(OSError):
        execute_isolated_retirement_cleanup(store, scope, **args, asset_owner=assets)
    store.advance = original_advance
    assert store.get_operation(**scope, operation_id=args["operation_id"])["stage"] == "CLEANED"

    # The owner now reports a deleted asset as exclusive again: the earlier
    # verification is contradicted and a block is recorded at CLEANED.
    target = next(asset for asset in inventory.values()
                  if asset["decision"] == "DELETE_EXCLUSIVE" and asset["kind"] == "oss")
    path = assets.root / target["identity"]
    path.write_bytes(target["identity"].encode())
    path.with_suffix(".receipt").unlink(missing_ok=True)
    assets.live_states[target["identity"]] = "EXCLUSIVE"

    with _pytest.raises(PlatformError) as blocked:
        execute_isolated_retirement_cleanup(store, scope, **args, asset_owner=assets)
    assert blocked.value.code == "RETIREMENT_CLEANUP_RESULT_UNKNOWN"
    waiting = store.get_operation(**scope, operation_id=args["operation_id"])
    assert waiting["stage"] == "CLEANED"
    assert cleanup_blocker(waiting)["code"] == blocked.value.code
    receipts = waiting.get("remote_receipts") or waiting.get("remote_receipts_json") or []
    assert any(row.get("event") == "isolated_asset_cleanup_blocked" for row in receipts)

    # The old verification cannot finish the operation.
    with _pytest.raises(PlatformError) as stale:
        store.advance(**scope, operation_id=args["operation_id"],
                      expected_stage="CLEANED", next_stage="COMPLETED",
                      owner=args["owner"], fence_token=args["token"],
                      evidence=retirement_step_evidence(waiting, "COMPLETED", {"asset_count": len(inventory)}))
    assert stale.value.code == "RETIREMENT_CLEANUP_TERMINAL_EVIDENCE_REQUIRED"

    # A fresh read after the block re-verifies and completes.
    path.unlink()
    path.with_suffix(".receipt").write_text(
        json.dumps({**target, "request_id": f"{args['operation_id']}:{next(key for key, asset in inventory.items() if asset is target)}",
                    "state": "DELETED"}), encoding="utf-8",
    )
    assets.live_states[target["identity"]] = "DELETED"
    finished = execute_isolated_retirement_cleanup(store, scope, **args, asset_owner=assets)
    assert finished["stage"] == "COMPLETED"
    assert cleanup_blocker(finished) is None
    verified = [row for row in (finished.get("remote_receipts") or finished.get("remote_receipts_json") or [])
                if row.get("event") == VERIFIED_EVENT]
    assert verified
