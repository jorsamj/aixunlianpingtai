"""Evidence-driven cleanup driver for isolated retirement adapters.

No production storage or HTTP route installs this driver. The isolated adapter
owns complete inventory, exact content identity, reference checks and
conditional deletion receipts. The retirement store owns the fenced journal.
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Iterable, Mapping, Protocol

from .errors import PlatformError

DOMAINS = {"oss", "download_cache", "conversion"}
EVENT = "isolated_asset_cleanup"
VERIFIED_EVENT = "isolated_asset_cleanup_verified"
BLOCKER_EVENT = "isolated_asset_cleanup_blocked"
PENDING = "ASSET_CLEANUP_PENDING"
OSS_LOCATION = ("storage_source_id", "bucket", "object_key")
CLEANUP_BLOCKERS = {
    "RETIREMENT_CLEANUP_RESULT_UNKNOWN": "清理请求或删除读回结果待核对",
    "RETIREMENT_CLEANUP_IDENTITY_UNKNOWN": "资产身份与原清理清单不一致",
    "RETIREMENT_CLEANUP_EXCLUSIVITY_UNPROVEN": "无法确认资产仍为独占引用",
    "RETIREMENT_CLEANUP_RETENTION_UNPROVEN": "无法核实清单中的资产保留依据",
}
OBSERVED_STATES = {"authorized":"EXCLUSIVE", "deleted":"DELETED", "kept_shared":"SHARED", "kept_history":"HISTORY"}
TERMINAL_PHASES = frozenset({"deleted", "kept_shared", "kept_history"})


class IsolatedCleanupOwner(Protocol):
    def observe(self, request_id: str, asset: Mapping) -> Mapping: ...
    def conditional_delete(self, request_id: str, asset: Mapping, assert_current) -> None: ...


def _conflict(code: str, detail: str) -> PlatformError:
    return PlatformError(code, "隔离退役资产证据不足", detail, status_code=409)


def require_unique_cleanup_assets(assets: Iterable[Mapping]) -> None:
    seen = set()
    for asset in assets:
        # Local paths have a single live generation across cache and conversion.
        # OSS can hold several independently addressable versions at one key.
        identity = (("oss", asset["identity"], asset["generation"]) if asset["kind"] == "oss"
                    else ("local", asset["identity"]))
        if identity in seen:
            raise _conflict("RETIREMENT_ASSET_IDENTITY_DUPLICATE", asset["kind"])
        seen.add(identity)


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
            address = (asset["identity"],)
            if kind == "oss":
                address = tuple(item.get(field) for field in OSS_LOCATION)
                if any(not isinstance(part, str) or not part.strip() for part in address):
                    raise _conflict("RETIREMENT_ASSET_IDENTITY_INVALID", kind)
                asset.update(zip(OSS_LOCATION, address))
            key = hashlib.sha256(json.dumps([kind, address, asset["generation"]]).encode()).hexdigest()
            if key in assets:
                raise _conflict("RETIREMENT_ASSET_IDENTITY_DUPLICATE", kind)
            assets[key] = asset
    require_unique_cleanup_assets(assets.values())
    return dict(sorted(assets.items()))


def verify_catalog_assets(inventory, artifacts, object_evidence):
    """Require the inventory to agree with the independent catalog and reference reads."""
    by_id = {row["artifact_id"]: row for row in object_evidence}
    evidence_by_location = {}
    for row in object_evidence:
        location = tuple(row[field] for field in OSS_LOCATION)
        evidence_by_location.setdefault(location, set()).add(row["artifact_id"])
    catalog = {str(row.get("artifact_id") or ""): row for row in artifacts}
    bound = set()
    for asset in inventory.values():
        artifact_id = asset["artifact_id"]
        if asset["kind"] == "oss":
            location = tuple(asset[field] for field in OSS_LOCATION)
            expected_ids = evidence_by_location.get(location, set())
            if expected_ids and artifact_id not in expected_ids:
                raise ValueError("对象位置与制品归属不一致")
            if artifact_id:
                evidence = by_id.get(artifact_id)
                if not evidence or artifact_id not in expected_ids or evidence["state"] not in {"SHARED", "EXCLUSIVE"}:
                    raise ValueError("对象位置或引用归属未证明")
                if evidence["state"] == "SHARED" and asset["decision"] == "DELETE_EXCLUSIVE":
                    raise ValueError("隔离清单要求删除共享对象")
                bound.add(artifact_id)
        if artifact_id:
            row = catalog.get(artifact_id)
            if not row or any(row.get(field) != asset[field] for field in ("sha256", "size_bytes")):
                raise ValueError("隔离清单与制品摘要或大小不一致")
    if bound != set(catalog):
        raise ValueError("隔离清单与当前版本制品身份不一致")


def journal_from(receipts):
    return {entry["asset_key"]: entry["phase"] for entry in receipts if entry.get("event") == EVENT}


def cleanup_progress(operation: Mapping) -> dict[str, int] | None:
    """Project persisted decisions without exposing object or request identities."""
    from .version_retirement_store import PREPARE_CONTRACT

    plan = operation.get("plan") or operation.get("plan_json") or {}
    inventory = plan.get("isolated_cleanup_inventory")
    if plan.get("contract") != PREPARE_CONTRACT or not isinstance(inventory, Mapping):
        return None
    receipts = operation.get("remote_receipts") or operation.get("remote_receipts_json") or []
    phases = journal_from(receipts)
    deleted = retained = authorized = 0
    for key in inventory:
        phase = phases.get(key)
        deleted += phase == "deleted"
        retained += phase in {"kept_shared", "kept_history"}
        authorized += phase == "authorized"
    return {"total":len(inventory), "deleted":deleted, "retained":retained, "authorized_pending":authorized,
            "pending":len(inventory)-deleted-retained-authorized}


def cleanup_blocker(operation: Mapping) -> dict[str, str] | None:
    """Expose only the unresolved diagnostic code and its public message.

    A block can also happen while recovering from CLEANED (the owner contradicts
    an earlier decision before COMPLETED), so both cleanup stages surface it.
    """
    if operation["stage"] not in {PENDING, "CLEANED"}:
        return None
    receipts = operation.get("remote_receipts") or operation.get("remote_receipts_json") or []
    if receipts and receipts[-1].get("event") == BLOCKER_EVENT:
        code = receipts[-1].get("code")
        if code in CLEANUP_BLOCKERS:
            return {"code":code, "message":CLEANUP_BLOCKERS[code]}
    return None


def _asset_identity_fields(asset):
    fields = ("identity", "generation", "sha256", "size_bytes")
    return fields + OSS_LOCATION if asset["kind"] == "oss" else fields


def _receipt_observation_fields(asset, phase):
    fields = (*_asset_identity_fields(asset), "state")
    if phase == "authorized":
        return (*fields, "request_state")
    if phase == "deleted":
        return (*fields, "request_id")
    return fields


def _expected_observation(receipt, asset, phase):
    expected = {field: asset[field] for field in _asset_identity_fields(asset)}
    expected["state"] = OBSERVED_STATES[phase]
    if phase == "authorized":
        expected["request_state"] = "NOT_APPLIED"
    elif phase == "deleted":
        expected["request_id"] = receipt.get("request_id")
    return expected


def _terminal_proof_position(receipts, asset_key, phase, request_id, asset):
    """Last position whose observation proves this terminal decision.

    A fresh decision written with its observation proves itself; a historical
    decision that only carries a label is proven by a later VERIFIED_EVENT.
    """
    position = None
    for index, recorded in enumerate(receipts):
        if recorded.get("asset_key") != asset_key or recorded.get("request_id") != request_id:
            continue
        if recorded.get("event") == EVENT:
            recorded_phase = recorded.get("phase")
        elif recorded.get("event") == VERIFIED_EVENT:
            recorded_phase = recorded.get("verified_phase")
        else:
            continue
        if (recorded_phase == phase
                and recorded.get("observation") == _expected_observation(recorded, asset, phase)):
            position = index
    return position


def validate_cleanup_step(row, plan, next_stage, receipt, receipts):
    """Validate the journal transition again while holding either database lock."""
    inventory = plan.get("isolated_cleanup_inventory")
    if not isinstance(inventory, dict):
        raise _conflict("RETIREMENT_CLEANUP_DISABLED", next_stage)
    previous = journal_from(receipts)
    # PENDING collects per-asset decisions; CLEANED only accepts the live
    # re-verification records a recovery writes before COMPLETED. Neither is a
    # stage jump, so both share the append rules below.
    appending = next_stage == PENDING or row["stage"] == next_stage == "CLEANED"
    if appending:
        key, phase = receipt.get("asset_key"), receipt.get("phase")
        asset = inventory.get(key)
        expected = previous.get(key)
        request_id = f"{row['operation_id']}:{key}"
        if receipt.get("event") == BLOCKER_EVENT:
            # A blocker is a diagnostic receipt, not a state transition: it may be
            # recorded whatever phase the journal currently holds (including a
            # terminal label that the live owner just contradicted).
            if (asset is None or expected not in {None, *OBSERVED_STATES} or receipt.get("code") not in CLEANUP_BLOCKERS
                    or receipt.get("request_id") != request_id):
                raise _conflict("RETIREMENT_CLEANUP_RECEIPT_INVALID", str(key))
            return
        if receipt.get("event") == VERIFIED_EVENT:
            # Records the executor's live re-read of an already-decided asset.
            # It never changes the decision, and it must name the recorded phase.
            verified_phase = receipt.get("verified_phase")
            if (asset is None or expected not in TERMINAL_PHASES
                    or verified_phase != expected
                    or receipt.get("request_id") != request_id
                    or receipt.get("observation") != _expected_observation(receipt, asset, verified_phase)):
                raise _conflict("RETIREMENT_CLEANUP_RECEIPT_INVALID", str(key))
            return
        allowed = {"authorized": (None, "DELETE_EXCLUSIVE"), "deleted": ("authorized", "DELETE_EXCLUSIVE"),
                   "kept_shared": (None, "KEEP_SHARED"), "kept_history": (None, "KEEP_HISTORY")}
        if (receipt.get("event") != EVENT or asset is None or phase not in allowed
                or receipt.get("request_id") != request_id
                or (expected, asset["decision"]) != allowed[phase]):
            raise _conflict("RETIREMENT_CLEANUP_RECEIPT_INVALID", str(key))
        expected_observation = _expected_observation(receipt, asset, phase)
        if receipt.get("observation") != expected_observation:
            raise _conflict("RETIREMENT_CLEANUP_RECEIPT_INVALID", str(key))
        return
    terminal = {"DELETE_EXCLUSIVE":"deleted", "KEEP_SHARED":"kept_shared", "KEEP_HISTORY":"kept_history"}
    if (receipt.get("asset_count") != len(inventory)
            or any(previous.get(key) != terminal[asset["decision"]] for key, asset in inventory.items())
            or (next_stage == "COMPLETED" and row["stage"] != "CLEANED")):
        raise _conflict("RETIREMENT_CLEANUP_INCOMPLETE", next_stage)
    # A historical receipt is not trusted because of its label: whenever it
    # carries the observation evidence, the identity it bound must still be the
    # planned asset and the state must still be the one that phase proves.
    for recorded in receipts:
        if recorded.get("event") != EVENT:
            continue
        key, phase = recorded.get("asset_key"), recorded.get("phase")
        asset = inventory.get(key)
        observation = recorded.get("observation")
        if asset is None or phase not in OBSERVED_STATES or observation is None:
            continue
        if observation != _expected_observation(recorded, asset, phase):
            raise _conflict("RETIREMENT_CLEANUP_RECEIPT_INVALID", str(key))
    # Terminal evidence cannot be a label: each asset must carry a live
    # re-verification recorded after its terminal decision. A legacy receipt
    # without observation is therefore recovered only after the owner is read
    # again, and a persisted blocker (which records no verification) cannot be
    # masked by advancing on the old labels.
    for key, asset in inventory.items():
        phase = terminal[asset["decision"]]
        request_id = f"{row['operation_id']}:{key}"
        decisions = [index for index, recorded in enumerate(receipts)
                     if recorded.get("event") == EVENT and recorded.get("asset_key") == key
                     and recorded.get("phase") == phase]
        verified = _terminal_proof_position(receipts, key, phase, request_id, asset)
        # A block invalidates every observation taken before it: the owner
        # contradicted the asset after that read, so finishing needs a fresh one.
        blockers = [index for index, recorded in enumerate(receipts)
                    if recorded.get("event") == BLOCKER_EVENT and recorded.get("asset_key") == key]
        stale = blockers and (verified is None or verified <= max(blockers))
        if not decisions or verified is None or verified < max(decisions) or stale:
            raise _conflict("RETIREMENT_CLEANUP_TERMINAL_EVIDENCE_REQUIRED", str(key))


def execute_isolated_retirement_cleanup(store, scope, *, operation_id, owner, token, asset_owner: IsolatedCleanupOwner,
                                        assert_execution=lambda: None):
    """Reconcile one isolated operation with per-object durable authorizations."""
    from .version_retirement_store import _parse_ts, retirement_step_evidence

    operation = store.get_operation(**scope, operation_id=operation_id)
    plan = operation.get("plan") or operation.get("plan_json") or {}
    inventory = plan.get("isolated_cleanup_inventory")
    if not isinstance(inventory, dict):
        raise _conflict("RETIREMENT_CLEANUP_DISABLED", operation_id)

    def assert_current():
        assert_execution()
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
        assert_execution()
        operation = store.advance(
            **scope, operation_id=operation_id, expected_stage=operation["stage"], next_stage=stage,
            owner=owner, fence_token=token, evidence=retirement_step_evidence(operation, stage, proof),
        )

    def record(key, phase, observed):
        observation = {field:observed.get(field) for field in _receipt_observation_fields(inventory[key], phase)}
        advance(PENDING, {"event":EVENT, "asset_key":key, "phase":phase, "request_id":f"{operation_id}:{key}",
                          "observation":observation})

    def block(key, code):
        receipts = operation.get("remote_receipts") or operation.get("remote_receipts_json") or []
        proof = {"event":BLOCKER_EVENT, "asset_key":key, "code":code, "request_id":f"{operation_id}:{key}"}
        if not receipts or any(receipts[-1].get(field) != value for field, value in proof.items()):
            advance(operation["stage"], proof)
        raise _conflict(code, key)

    def verify_terminal(key, asset, phase):
        """Live re-read of an already-decided asset, persisted as its own record."""
        request_id = f"{operation_id}:{key}"
        observed = asset_owner.observe(request_id, asset)
        if any(observed.get(field) != asset[field] for field in _asset_identity_fields(asset)):
            block(key, "RETIREMENT_CLEANUP_IDENTITY_UNKNOWN")
        if observed.get("state") != OBSERVED_STATES[phase]:
            block(key, "RETIREMENT_CLEANUP_RESULT_UNKNOWN")
        if phase == "deleted" and observed.get("request_id") != request_id:
            block(key, "RETIREMENT_CLEANUP_RESULT_UNKNOWN")
        observation = {field: observed.get(field) for field in _receipt_observation_fields(asset, phase)}
        advance(operation["stage"], {"event":VERIFIED_EVENT, "asset_key":key, "verified_phase":phase,
                                     "request_id":request_id, "observation":observation})

    if operation["stage"] == "COMPLETED":
        return operation
    assert_current()
    require_unique_cleanup_assets(inventory.values())
    if any(asset["kind"] == "oss" and not all(asset.get(field) for field in OSS_LOCATION)
           for asset in inventory.values()):
        raise _conflict("RETIREMENT_CLEANUP_IDENTITY_UNKNOWN", operation_id)
    if operation["stage"] == PENDING:
        receipts = operation.get("remote_receipts") or operation.get("remote_receipts_json") or []
        phases = journal_from(receipts)
        for key, asset in inventory.items():
            phase = phases.get(key)
            request_id = f"{operation_id}:{key}"
            identity = _asset_identity_fields(asset)

            def observe_exact():
                value = asset_owner.observe(request_id, asset)
                if any(value.get(field) != asset[field] for field in identity):
                    block(key, "RETIREMENT_CLEANUP_IDENTITY_UNKNOWN")
                return value

            if phase in TERMINAL_PHASES:
                # A historical receipt is a label until the owner's live state
                # proves it. Re-observe (never delete again) and persist the
                # verification; a forged or stale terminal receipt cannot reach
                # CLEANED/COMPLETED.
                verify_terminal(key, asset, phase)
                continue
            observed = observe_exact()
            decision = asset["decision"]
            if decision in {"KEEP_SHARED", "KEEP_HISTORY"}:
                expected = {"KEEP_SHARED":"SHARED", "KEEP_HISTORY":"HISTORY"}[decision]
                if observed.get("state") != expected:
                    block(key, "RETIREMENT_CLEANUP_RETENTION_UNPROVEN")
                record(key, "kept_shared" if decision == "KEEP_SHARED" else "kept_history", observed)
                continue
            if phase is None:
                if observed.get("state") != "EXCLUSIVE":
                    block(key, "RETIREMENT_CLEANUP_EXCLUSIVITY_UNPROVEN")
                if observed.get("request_state") != "NOT_APPLIED":
                    block(key, "RETIREMENT_CLEANUP_RESULT_UNKNOWN")
                record(key, "authorized", observed)
                # Authorization is durable before the last independent read.
                # The owner must still compare identity and references atomically at delete time.
                observed = observe_exact()
            if observed.get("state") in {"SHARED", "HISTORY"}:
                block(key, "RETIREMENT_CLEANUP_EXCLUSIVITY_UNPROVEN")
            if observed.get("state") == "EXCLUSIVE":
                if observed.get("request_state") != "NOT_APPLIED":
                    block(key, "RETIREMENT_CLEANUP_RESULT_UNKNOWN")
                assert_current()
                try:
                    asset_owner.conditional_delete(request_id, asset, assert_current)
                except (OSError, TimeoutError):
                    pass
                observed = asset_owner.observe(request_id, asset)
            if (observed.get("state") != "DELETED" or observed.get("request_id") != request_id
                    or any(observed.get(field) != asset[field] for field in identity)):
                block(key, "RETIREMENT_CLEANUP_RESULT_UNKNOWN")
            record(key, "deleted", observed)
        advance("CLEANED", {"asset_count":len(inventory)})
    if operation["stage"] == "CLEANED":
        # Recovery from CLEANED must prove the assets again before COMPLETED: a
        # label written earlier is not evidence that the owner still reports it.
        receipts = operation.get("remote_receipts") or operation.get("remote_receipts_json") or []
        phases = journal_from(receipts)
        for key, asset in inventory.items():
            phase = phases.get(key)
            if phase not in TERMINAL_PHASES:
                block(key, "RETIREMENT_CLEANUP_INCOMPLETE")
            verify_terminal(key, asset, phase)
        advance("COMPLETED", {"asset_count":len(inventory)})
    return operation
