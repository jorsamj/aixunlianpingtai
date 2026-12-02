"""Evidence-driven cleanup driver for isolated retirement adapters.

No production storage or HTTP route installs this driver. The isolated adapter
owns complete inventory, exact content identity, reference checks and
conditional deletion receipts. The retirement store owns the fenced journal.
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Mapping, Protocol

from .errors import PlatformError

DOMAINS = {"oss", "download_cache", "conversion"}
EVENT = "isolated_asset_cleanup"
PENDING = "ASSET_CLEANUP_PENDING"


class IsolatedCleanupOwner(Protocol):
    def observe(self, request_id: str, asset: Mapping) -> Mapping: ...
    def conditional_delete(self, request_id: str, asset: Mapping, assert_current) -> None: ...


def _conflict(code: str, detail: str) -> PlatformError:
    return PlatformError(code, "隔离退役资产证据不足", detail, status_code=409)


def cleanup_inventory(value):
    """Canonicalize a complete inventory issued by the isolated asset owners."""
    if not isinstance(value, Mapping) or set(value) != DOMAINS:
        raise _conflict("RETIREMENT_ASSET_INVENTORY_INCOMPLETE", "OSS、下载缓存和转换资产必须分别提供完整清单")
    assets = {}
    for kind, items in value.items():
        if not isinstance(items, (list, tuple)):
            raise _conflict("RETIREMENT_ASSET_INVENTORY_INCOMPLETE", kind)
        for item in items:
            if not isinstance(item, Mapping):
                raise _conflict("RETIREMENT_ASSET_IDENTITY_INVALID", kind)
            asset = {key: item.get(key) for key in ("identity", "generation", "sha256", "size_bytes", "decision")}
            asset["artifact_id"] = str(item.get("artifact_id") or "")
            if (not isinstance(asset["identity"], str) or not asset["identity"].strip()
                    or not isinstance(asset["generation"], str) or not asset["generation"].strip()
                    or not re.fullmatch(r"[0-9a-f]{64}", str(asset["sha256"]))
                    or type(asset["size_bytes"]) is not int or asset["size_bytes"] <= 0
                    or asset["decision"] not in {"DELETE_EXCLUSIVE", "KEEP_SHARED", "KEEP_HISTORY"}):
                raise _conflict("RETIREMENT_ASSET_IDENTITY_INVALID", kind)
            asset["kind"] = kind
            key = hashlib.sha256(json.dumps([kind, asset["identity"], asset["generation"]]).encode()).hexdigest()
            if key in assets:
                raise _conflict("RETIREMENT_ASSET_IDENTITY_DUPLICATE", kind)
            assets[key] = asset
    return dict(sorted(assets.items()))


def journal_from(receipts):
    return {entry["asset_key"]: entry["phase"] for entry in receipts if entry.get("event") == EVENT}


def validate_cleanup_step(row, plan, next_stage, receipt, receipts):
    """Validate the journal transition again while holding either database lock."""
    inventory = plan.get("isolated_cleanup_inventory")
    if not isinstance(inventory, dict):
        raise _conflict("RETIREMENT_CLEANUP_DISABLED", next_stage)
    previous = journal_from(receipts)
    if next_stage == PENDING:
        key, phase = receipt.get("asset_key"), receipt.get("phase")
        asset = inventory.get(key)
        expected = previous.get(key)
        allowed = {"authorized": (None, "DELETE_EXCLUSIVE"), "deleted": ("authorized", "DELETE_EXCLUSIVE"),
                   "kept_shared": (None, "KEEP_SHARED"), "kept_history": (None, "KEEP_HISTORY")}
        if (receipt.get("event") != EVENT or asset is None or phase not in allowed
                or receipt.get("request_id") != f"{row['operation_id']}:{key}"
                or (expected, asset["decision"]) != allowed[phase]):
            raise _conflict("RETIREMENT_CLEANUP_RECEIPT_INVALID", str(key))
        return
    terminal = {"DELETE_EXCLUSIVE":"deleted", "KEEP_SHARED":"kept_shared", "KEEP_HISTORY":"kept_history"}
    if (receipt.get("asset_count") != len(inventory)
            or any(previous.get(key) != terminal[asset["decision"]] for key, asset in inventory.items())
            or (next_stage == "COMPLETED" and row["stage"] != "CLEANED")):
        raise _conflict("RETIREMENT_CLEANUP_INCOMPLETE", next_stage)


def execute_isolated_retirement_cleanup(store, scope, *, operation_id, owner, token, asset_owner: IsolatedCleanupOwner):
    """Reconcile one isolated operation with per-object durable authorizations."""
    from .version_retirement_store import _parse_ts, retirement_step_evidence

    operation = store.get_operation(**scope, operation_id=operation_id)
    plan = operation.get("plan") or operation.get("plan_json") or {}
    inventory = plan.get("isolated_cleanup_inventory")
    if not isinstance(inventory, dict):
        raise _conflict("RETIREMENT_CLEANUP_DISABLED", operation_id)

    def assert_current():
        current = store.get_operation(**scope, operation_id=operation_id)
        if current["lease_owner"] != owner or current["fence_token"] != token:
            raise _conflict("RETIREMENT_FENCED", operation_id)
        if _parse_ts(current["lease_expires_at"], field="cleanup lease") <= _parse_ts(store._now(), field="clock"):
            raise _conflict("RETIREMENT_LEASE_EXPIRED", operation_id)
        if current["stage"] != operation["stage"]:
            raise _conflict("RETIREMENT_STAGE_CONFLICT", operation_id)
        return current

    def advance(stage, proof):
        nonlocal operation
        operation = store.advance(
            **scope, operation_id=operation_id, expected_stage=operation["stage"], next_stage=stage,
            owner=owner, fence_token=token, evidence=retirement_step_evidence(operation, stage, proof),
        )

    def record(key, phase):
        advance(PENDING, {"event":EVENT, "asset_key":key, "phase":phase, "request_id":f"{operation_id}:{key}"})

    if operation["stage"] == "COMPLETED":
        return operation
    assert_current()
    if operation["stage"] == PENDING:
        receipts = operation.get("remote_receipts") or operation.get("remote_receipts_json") or []
        phases = journal_from(receipts)
        for key, asset in inventory.items():
            phase = phases.get(key)
            if phase in {"deleted", "kept_shared", "kept_history"}:
                continue
            request_id = f"{operation_id}:{key}"
            observed = asset_owner.observe(request_id, asset)
            identity = ("identity", "generation", "sha256", "size_bytes")
            if any(observed.get(field) != asset[field] for field in identity):
                raise _conflict("RETIREMENT_CLEANUP_IDENTITY_UNKNOWN", key)
            decision = asset["decision"]
            if decision in {"KEEP_SHARED", "KEEP_HISTORY"}:
                expected = {"KEEP_SHARED":"SHARED", "KEEP_HISTORY":"HISTORY"}[decision]
                if observed.get("state") != expected:
                    raise _conflict("RETIREMENT_CLEANUP_RETENTION_UNPROVEN", key)
                record(key, "kept_shared" if decision == "KEEP_SHARED" else "kept_history")
                continue
            if phase is None:
                if observed.get("state") != "EXCLUSIVE":
                    raise _conflict("RETIREMENT_CLEANUP_EXCLUSIVITY_UNPROVEN", key)
                record(key, "authorized")
            if observed.get("state") == "EXCLUSIVE":
                # A previously authorized request may resume only when the
                # owner can prove non-execution for this exact request.
                if phase is not None and observed.get("request_state") != "NOT_APPLIED":
                    raise _conflict("RETIREMENT_CLEANUP_RESULT_UNKNOWN", key)
                assert_current()
                try:
                    asset_owner.conditional_delete(request_id, asset, assert_current)
                except (OSError, TimeoutError):
                    pass
                observed = asset_owner.observe(request_id, asset)
            if (observed.get("state") != "DELETED" or observed.get("request_id") != request_id
                    or any(observed.get(field) != asset[field] for field in identity)):
                raise _conflict("RETIREMENT_CLEANUP_RESULT_UNKNOWN", key)
            record(key, "deleted")
        advance("CLEANED", {"asset_count":len(inventory)})
    if operation["stage"] == "CLEANED":
        advance("COMPLETED", {"asset_count":len(inventory)})
    return operation
