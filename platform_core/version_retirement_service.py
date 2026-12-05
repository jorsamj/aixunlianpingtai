"""D: the only entry point that may establish an authoritative PREPARED.

A preflight is read-only evidence; ``PREPARED`` is the first transaction that
commits a gate. They are deliberately different things, and this module is the
one place that turns the former into the latter:

1. the Confirmed preflight must be complete and unblocked (a Discovery result or
   a manual dictionary is refused);
2. the request fingerprint and the immutable plan are generated **server-side**
   from the normalized request, the plan content and the preflight evidence;
3. one ``BEGIN IMMEDIATE`` transaction re-reads the persisted current version,
   the per-algorithm revision and the adjacent previous version, inserts the
   operation row already carrying its preflight decision, and calls
   ``prepare_retirement`` so PREPARED, the gate and the RETIRING tombstone commit
   together - or nothing commits at all.

The HTTP 409 protection and ``execution_enabled=false`` remain in force.
The internal driver takes an injected remote owner and has no HTTP wiring.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from contextlib import closing
from datetime import timedelta
from typing import Any, Mapping

from .algorithm_retirement_bridge import (
    prepare_retirement,
    retirement_tombstone,
)
from .algorithm_sql_store import AlgorithmSqlStore
from .errors import PlatformError
from .version_retirement_preflight import issued_preflight_snapshot
from .version_retirement_store import PREPARE_CONTRACT, RetirementStore, _normalize, _parse_ts, retirement_step_evidence, utc_now

CONTRACT = PREPARE_CONTRACT
ACTIONS = ("rollback", "delete_version")
PREFLIGHT_VALIDITY = timedelta(minutes=5)


def _conflict(code: str, message: str, detail: str = "") -> PlatformError:
    return PlatformError(code, message, detail, "请刷新后重试。", 409)


def _canonical(value: Any) -> str:
    return json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str,
    )


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def request_fingerprint(**fields: Any) -> str:
    """Server-side fingerprint over the normalized request and the plan."""
    return _digest(fields)


def _require_preflight_revision(
    preflight: Mapping[str, Any], persisted: int, requested: int | None,
) -> None:
    observed = preflight.get("algorithm_revision")
    if type(observed) is not int or observed < 0:
        raise _conflict("RETIREMENT_PREFLIGHT_REVISION_REQUIRED", "退役预检缺少算法版本修订号")
    if observed != persisted or (requested is not None and requested != observed):
        raise _conflict(
            "ALGORITHM_REVISION_CONFLICT", "算法已发生变化",
            f"preflight={observed}; requested={requested}; persisted={persisted}",
        )


def _require_fresh_preflight(preflight: Mapping[str, Any], stamp: str) -> None:
    checked_at = _parse_ts(str(preflight.get("checked_at") or ""), field="preflight.checked_at")
    prepared_at = _parse_ts(stamp, field="now")
    if not checked_at <= prepared_at < checked_at + PREFLIGHT_VALIDITY:
        raise _conflict(
            "RETIREMENT_PREFLIGHT_EXPIRED", "退役预检已过期或检查时间无效",
            checked_at.isoformat(),
        )


def _require_issued_preflight(snapshot: dict[str, Any] | None) -> dict[str, Any]:
    if snapshot is None:
        raise _conflict("RETIREMENT_PREFLIGHT_UNISSUED", "退役预检缺少服务端签发事实")
    return snapshot


def _require_reservation_watermark(preflight, current, algorithm_id):
    if current["unresolved"]:
        raise _conflict("MUTATION_RESERVATION_ACTIVE", "存在未收敛的版本业务写入", algorithm_id)
    if preflight.get("reservation_watermark") != current:
        raise _conflict("RETIREMENT_RESERVATION_WATERMARK_CHANGED", "预检之后版本业务写入已变化", algorithm_id)


def _require_confirmed(preflight: Mapping[str, Any], store: AlgorithmSqlStore):
    if not isinstance(preflight, Mapping) or preflight.get("ok") is not True:
        raise _conflict(
            "RETIREMENT_PREFLIGHT_INVALID", "退役预检结果无效", type(preflight).__name__,
        )
    if (
        str(preflight.get("mode") or "") != "confirmed"
        or preflight.get("discovery_only") is not False
    ):
        # Discovery is a display projection: it can never authorize a gate.
        raise _conflict(
            "RETIREMENT_PREFLIGHT_NOT_CONFIRMED",
            "只有 Confirmed 预检可以建立退役",
            str(preflight.get("mode") or ""),
        )
    if preflight.get("preflight_passed") is not True or list(preflight.get("blockers") or []):
        raise _conflict(
            "RETIREMENT_PREFLIGHT_BLOCKED", "预检未通过，不能建立退役",
            ",".join(str(item.get("code") or "") for item in preflight.get("blockers") or []),
        )
    if preflight.get("evidence_complete") is not True:
        raise _conflict(
            "RETIREMENT_PREFLIGHT_EVIDENCE_INCOMPLETE", "预检证据不完整，不能建立退役",
            "",
        )
    identity = dict(preflight.get("identity") or {})
    if str(identity.get("project_id") or "") != str(store.project_id):
        raise _conflict(
            "RETIREMENT_PREFLIGHT_SCOPE_MISMATCH", "预检不属于当前项目",
            str(identity.get("project_id") or ""),
        )
    algorithm_id = str(identity.get("algorithm_id") or "")
    if not algorithm_id:
        raise _conflict("RETIREMENT_PREFLIGHT_SCOPE_MISMATCH", "预检缺少算法身份", "")
    action = str(preflight.get("action") or "")
    if action not in ACTIONS:
        raise _conflict("RETIREMENT_ACTION_INVALID", "退役动作非法", action)
    return identity, action


def prepare_from_confirmed_preflight(
    store: AlgorithmSqlStore,
    *,
    preflight: Mapping[str, Any],
    operator: str,
    lease_owner: str,
    ttl_seconds: int = 60,
    operation_id: str = "",
    expected_algorithm_revision: int | None = None,
    now: str | None = None,
) -> dict[str, Any]:
    """Confirmed preflight -> durable operation -> authoritative PREPARED."""
    store.ensure_ready()
    issued_snapshot = issued_preflight_snapshot(preflight)
    if issued_snapshot is not None:
        preflight = issued_snapshot
    identity, action = _require_confirmed(preflight, store)
    algorithm_id = str(identity["algorithm_id"])
    if not str(lease_owner or "").strip():
        raise _conflict("RETIREMENT_LEASE_OWNER_REQUIRED", "退役必须绑定 Worker 身份", "")
    ttl = _normalize(ttl_seconds)
    stamp = str(now or utc_now())
    wanted = str(operation_id or "").strip() or uuid.uuid4().hex

    from .algorithm_repository import sqlite_retirement_authority

    with sqlite_retirement_authority(store.db_path), closing(
        sqlite3.connect(str(store.db_path), timeout=30.0, isolation_level=None)
    ) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout=30000")
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("BEGIN IMMEDIATE")
        try:
            algorithm = connection.execute(
                "SELECT current_version_id, algorithm_revision FROM algorithms"
                " WHERE project_id=? AND id=?",
                (str(store.project_id), algorithm_id),
            ).fetchone()
            if algorithm is None:
                raise _conflict("ALGORITHM_NOT_FOUND", "算法不存在", algorithm_id)
            persisted_current = str(algorithm["current_version_id"] or "")
            revision = int(algorithm["algorithm_revision"] or 0)
            if persisted_current != str(preflight.get("persisted_current_version_id") or ""):
                raise _conflict(
                    "RETIREMENT_PREFLIGHT_STALE", "预检的当前版本已过期",
                    f"preflight={preflight.get('persisted_current_version_id')!r}; "
                    f"persisted={persisted_current!r}",
                )
            _require_preflight_revision(preflight, revision, expected_algorithm_revision)

            retirement_version_id = str(preflight.get("retirement_version_id") or "")
            if not retirement_version_id:
                raise _conflict("RETIREMENT_PLAN_STALE", "预检未确定退役版本", "")
            target_version_id = (
                str(preflight.get("requested_target_version_id") or "") if action == "rollback" else ""
            )

            plan = {
                "contract": CONTRACT,
                "project_id": str(store.project_id),
                "algorithm_id": algorithm_id,
                "action": action,
                "retirement_version_id": retirement_version_id,
                "target_version_id": target_version_id,
                "expected_current_version_id": persisted_current,
                "expected_algorithm_revision": revision,
                "preflight_checked_at": str(preflight.get("checked_at") or ""),
                "preflight_digest": _digest(preflight),
                "remote_version_id": str(preflight.get("retirement_external_version_id") or ""),
                "plan_summary": dict(preflight.get("plan_summary") or {}),
                **({"isolated_cleanup_inventory":preflight["isolated_cleanup_inventory"]}
                   if "isolated_cleanup_inventory" in preflight else {}),
            }
            fingerprint = request_fingerprint(
                project_id=str(store.project_id),
                algorithm_id=algorithm_id,
                action=action,
                retirement_version_id=retirement_version_id,
                target_version_id=target_version_id,
                expected_current_version_id=persisted_current,
                expected_algorithm_revision=revision,
                plan_digest=_digest(plan),
            )

            existing = connection.execute(
                "SELECT * FROM version_retirements WHERE project_id=? AND operation_id=?",
                (str(store.project_id), wanted),
            ).fetchone()
            if existing is not None:
                if str(existing["request_fingerprint"]) != fingerprint:
                    raise _conflict(
                        "RETIREMENT_IDEMPOTENCY_CONFLICT",
                        "同一操作 ID 对应了不同的退役请求", wanted,
                    )
                _require_issued_preflight(issued_snapshot)
                connection.commit()
                return {
                    "operation": dict(existing),
                    "tombstone": retirement_tombstone(
                        connection, project_id=str(store.project_id),
                        algorithm_id=algorithm_id, version_id=retirement_version_id,
                    ),
                    "request_fingerprint": fingerprint,
                    "plan": plan,
                    "idempotent": True,
                }

            _require_fresh_preflight(_require_issued_preflight(issued_snapshot), stamp)
            _require_reservation_watermark(
                preflight,
                RetirementStore.reservation_watermark_in_transaction(connection, store.project_id, algorithm_id),
                algorithm_id,
            )
            active = connection.execute(
                "SELECT operation_id, stage FROM version_retirements"
                " WHERE project_id=? AND algorithm_id=? AND stage NOT IN ('COMPLETED','CANCELLED')",
                (str(store.project_id), algorithm_id),
            ).fetchone()
            if active is not None:
                raise _conflict(
                    "RETIREMENT_ALREADY_IN_PROGRESS", "该算法已有未完成的退役操作",
                    f"{active['operation_id']}:{active['stage']}",
                )

            fence_token = uuid.uuid4().hex
            lease_expires_at = (
                _parse_ts(stamp, field="now") + timedelta(seconds=ttl)
            ).isoformat()
            connection.execute(
                "INSERT INTO version_retirements(operation_id, project_id, algorithm_id,"
                " action, retirement_version_id, target_version_id,"
                " expected_current_version_id, expected_algorithm_revision,"
                " request_fingerprint, operator, stage, gate_state, fence_token,"
                " lease_owner, lease_expires_at, plan_json, remote_receipts_json,"
                " last_error, created_at, updated_at)"
                " VALUES(?,?,?,?,?,?,?,?,?,?, 'PREFLIGHTED', '', ?, '', '', ?, '[]', '', ?, ?)",
                (
                    wanted, str(store.project_id), algorithm_id, action,
                    retirement_version_id, target_version_id, persisted_current,
                    revision, fingerprint, str(operator or ""), fence_token,
                    _canonical(plan), stamp, stamp,
                ),
            )
            prepared = prepare_retirement(
                connection,
                project_id=str(store.project_id),
                algorithm_id=algorithm_id,
                operation_id=wanted,
                expected_current_version_id=persisted_current,
                expected_algorithm_revision=revision,
                lease_owner=str(lease_owner),
                fence_token=fence_token,
                lease_expires_at=lease_expires_at,
                now=stamp,
            )
            tombstone = retirement_tombstone(
                connection, project_id=str(store.project_id),
                algorithm_id=algorithm_id, version_id=retirement_version_id,
            )
            connection.commit()
            return {
                "operation": prepared,
                "tombstone": tombstone,
                "request_fingerprint": fingerprint,
                "plan": plan,
                "idempotent": False,
            }
        except BaseException:
            connection.rollback()
            raise

def prepare_from_confirmed_preflight_postgres(
    retirement_store,
    *,
    preflight: Mapping[str, Any],
    operator: str,
    lease_owner: str,
    ttl_seconds: int = 60,
    operation_id: str = "",
    expected_algorithm_revision: int | None = None,
    now: str | None = None,
) -> dict[str, Any]:
    """The same single entry, inside one admitted PostgreSQL transaction."""
    from .version_retirement_store import _normalize, _parse_ts, utc_now

    project_id = str(retirement_store.project_id)
    issued_snapshot = issued_preflight_snapshot(preflight)
    if issued_snapshot is not None:
        preflight = issued_snapshot
    if not isinstance(preflight, Mapping) or preflight.get("ok") is not True:
        raise _conflict("RETIREMENT_PREFLIGHT_INVALID", "退役预检结果无效", "")
    if (
        str(preflight.get("mode") or "") != "confirmed"
        or preflight.get("discovery_only") is not False
    ):
        raise _conflict(
            "RETIREMENT_PREFLIGHT_NOT_CONFIRMED", "只有 Confirmed 预检可以建立退役",
            str(preflight.get("mode") or ""),
        )
    if preflight.get("preflight_passed") is not True or list(preflight.get("blockers") or []):
        raise _conflict("RETIREMENT_PREFLIGHT_BLOCKED", "预检未通过，不能建立退役", "")
    if preflight.get("evidence_complete") is not True:
        raise _conflict("RETIREMENT_PREFLIGHT_EVIDENCE_INCOMPLETE", "预检证据不完整", "")
    identity = dict(preflight.get("identity") or {})
    if str(identity.get("project_id") or "") != project_id:
        raise _conflict("RETIREMENT_PREFLIGHT_SCOPE_MISMATCH", "预检不属于当前项目", "")
    algorithm_id = str(identity.get("algorithm_id") or "")
    if not algorithm_id:
        raise _conflict("RETIREMENT_PREFLIGHT_SCOPE_MISMATCH", "预检缺少算法身份", "")
    action = str(preflight.get("action") or "")
    if action not in ACTIONS:
        raise _conflict("RETIREMENT_ACTION_INVALID", "退役动作非法", action)
    if not str(lease_owner or "").strip():
        raise _conflict("RETIREMENT_LEASE_OWNER_REQUIRED", "退役必须绑定 Worker 身份", "")
    ttl = _normalize(ttl_seconds)
    stamp = str(now or utc_now())
    wanted = str(operation_id or "").strip() or uuid.uuid4().hex

    with retirement_store._write() as cursor:
        cursor.execute(
            "SELECT current_version_id,algorithm_revision FROM w5_algorithm.algorithm"
            " WHERE project_id=%s AND id=%s FOR UPDATE",
            (project_id, algorithm_id),
        )
        algorithm = cursor.fetchone()
        if algorithm is None:
            raise _conflict("ALGORITHM_NOT_FOUND", "算法不存在", algorithm_id)
        persisted_current = str(algorithm["current_version_id"] or "")
        revision = int(algorithm["algorithm_revision"] or 0)
        if persisted_current != str(preflight.get("persisted_current_version_id") or ""):
            raise _conflict(
                "RETIREMENT_PREFLIGHT_STALE", "预检的当前版本已过期",
                f"preflight={preflight.get('persisted_current_version_id')!r}; "
                f"persisted={persisted_current!r}",
            )
        _require_preflight_revision(preflight, revision, expected_algorithm_revision)
        retirement_version_id = str(preflight.get("retirement_version_id") or "")
        if not retirement_version_id:
            raise _conflict("RETIREMENT_PLAN_STALE", "预检未确定退役版本", "")
        target_version_id = (
            str(preflight.get("requested_target_version_id") or "") if action == "rollback" else ""
        )

        plan = {
            "contract": CONTRACT,
            "project_id": project_id,
            "algorithm_id": algorithm_id,
            "action": action,
            "retirement_version_id": retirement_version_id,
            "target_version_id": target_version_id,
            "expected_current_version_id": persisted_current,
            "expected_algorithm_revision": revision,
            "preflight_checked_at": str(preflight.get("checked_at") or ""),
            "preflight_digest": _digest(preflight),
            "remote_version_id": str(preflight.get("retirement_external_version_id") or ""),
            "plan_summary": dict(preflight.get("plan_summary") or {}),
            **({"isolated_cleanup_inventory":preflight["isolated_cleanup_inventory"]}
               if "isolated_cleanup_inventory" in preflight else {}),
        }
        fingerprint = request_fingerprint(
            project_id=project_id, algorithm_id=algorithm_id, action=action,
            retirement_version_id=retirement_version_id,
            target_version_id=target_version_id,
            expected_current_version_id=persisted_current,
            expected_algorithm_revision=revision,
            plan_digest=_digest(plan),
        )
        cursor.execute(
            "SELECT * FROM w5_algorithm.version_retirements"
            " WHERE project_id=%s AND operation_id=%s FOR UPDATE",
            (project_id, wanted),
        )
        existing = cursor.fetchone()
        if existing is not None:
            if str(existing["request_fingerprint"]) != fingerprint:
                raise _conflict(
                    "RETIREMENT_IDEMPOTENCY_CONFLICT", "同一操作 ID 对应了不同的退役请求", wanted,
                )
            _require_issued_preflight(issued_snapshot)
            cursor.execute(
                "SELECT * FROM w5_algorithm.version_retirement_tombstones"
                " WHERE project_id=%s AND algorithm_id=%s AND version_id=%s",
                (project_id, algorithm_id, retirement_version_id),
            )
            tombstone = cursor.fetchone()
            return {
                "operation": retirement_store._public(existing),
                "tombstone": retirement_store._public(tombstone) if tombstone else None,
                "request_fingerprint": fingerprint, "plan": plan, "idempotent": True,
            }
        _require_fresh_preflight(_require_issued_preflight(issued_snapshot), stamp)
        _require_reservation_watermark(
            preflight, retirement_store.reservation_watermark_in_transaction(cursor, algorithm_id), algorithm_id,
        )
        cursor.execute(
            "SELECT operation_id,stage FROM w5_algorithm.version_retirements"
            " WHERE project_id=%s AND algorithm_id=%s "
            "AND stage NOT IN ('COMPLETED','CANCELLED') FOR UPDATE",
            (project_id, algorithm_id),
        )
        active = cursor.fetchone()
        if active is not None:
            raise _conflict(
                "RETIREMENT_ALREADY_IN_PROGRESS", "该算法已有未完成的退役操作",
                f"{active['operation_id']}:{active['stage']}",
            )
        fence_token = uuid.uuid4().hex
        cursor.execute(
            "INSERT INTO w5_algorithm.version_retirements("
            "operation_id,project_id,algorithm_id,action,retirement_version_id,"
            "target_version_id,expected_current_version_id,expected_algorithm_revision,"
            "request_fingerprint,operator,stage,gate_state,fence_token,lease_owner,"
            "lease_expires_at,plan,remote_receipts,last_error,created_at,updated_at) "
            "VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'PREFLIGHTED','',%s,'',%s,%s::jsonb,"
            "'[]'::jsonb,'',%s,%s)",
            (
                wanted, project_id, algorithm_id, action, retirement_version_id,
                target_version_id, persisted_current, revision, fingerprint,
                str(operator or ""), fence_token, stamp, _canonical(plan), stamp, stamp,
            ),
        )
        prepared = retirement_store._prepare_locked(
            cursor,
            algorithm_id=algorithm_id,
            operation_id=wanted,
            lease_owner=str(lease_owner),
            fence_token=fence_token,
            ttl_seconds=ttl,
            now=stamp,
        )
        cursor.execute(
            "SELECT * FROM w5_algorithm.version_retirement_tombstones"
            " WHERE project_id=%s AND algorithm_id=%s AND version_id=%s",
            (project_id, algorithm_id, retirement_version_id),
        )
        tombstone = cursor.fetchone()
        return {
            "operation": prepared,
            "tombstone": retirement_store._public(tombstone) if tombstone else None,
            "request_fingerprint": fingerprint, "plan": plan, "idempotent": False,
        }


def execute_prepared_retirement(store, scope, *, operation_id, owner, token, send, read, assert_execution=lambda: None):
    """Drive an isolated retirement. The send adapter must recheck before its side effect.

    Outcome discipline (RET-03):

    * the send authorization is committed before the request, so a crash between
      the two leaves ``REMOTE_SEND_AUTHORIZED`` - the request may or may not have
      left this machine. Recovery therefore never resends; it goes to
      ``REMOTE_RETIRE_UNKNOWN`` and only reads.
    * a send that raised is recorded with its error class, again without resending.
    * a read that proves the version is *still present* does not stay UNKNOWN
      forever: it moves to ``MANUAL_INTERVENTION_REQUIRED`` with an explicit code,
      because the only alternative would be an unproven second delete.
    * a read that proves the version is gone but leaves Weight residue also stops
      at ``MANUAL_INTERVENTION_REQUIRED``: the version-level fact is not allowed to
      hide an unproven Weight compensation.
    """
    assert_execution()
    operation = store.get_operation(**scope, operation_id=operation_id)
    plan = operation.get("plan") or operation.get("plan_json") or {}
    if plan.get("contract") != CONTRACT or "remote_version_id" not in plan:
        raise _conflict("RETIREMENT_EXECUTION_NOT_ADMITTED", "退役缺少执行计划", operation_id)
    def assert_live(candidate):
        if candidate["lease_owner"] != owner or candidate["fence_token"] != token:
            raise _conflict("RETIREMENT_FENCED", "退役操作已被其他 Worker 接管", operation_id)
        if _parse_ts(candidate["lease_expires_at"], field="lease_expires_at") <= _parse_ts(store._now(), field="clock"):
            raise _conflict("RETIREMENT_LEASE_EXPIRED", "退役执行租约已过期", operation_id)

    assert_live(operation)

    def advance(stage, receipt=None):
        nonlocal operation
        assert_execution()
        operation = store.advance(
            **scope, operation_id=operation_id, expected_stage=operation["stage"], next_stage=stage,
            owner=owner, fence_token=token, evidence=retirement_step_evidence(operation, stage, receipt),
        )

    def park(stage, receipt):
        """Non-execution stages take the receipt itself, not an execution step."""
        nonlocal operation
        assert_execution()
        operation = store.advance(
            **scope, operation_id=operation_id, expected_stage=operation["stage"], next_stage=stage,
            owner=owner, fence_token=token, evidence=dict(receipt),
        )

    def assert_send_authorized():
        assert_execution()
        latest = store.get_operation(**scope, operation_id=operation_id)
        assert_live(latest)
        if latest["stage"] != "REMOTE_SEND_AUTHORIZED":
            raise _conflict("RETIREMENT_STAGE_CONFLICT", "发送前退役阶段已变化", operation_id)

    remote_id = plan["remote_version_id"]
    receipt = None
    if operation["stage"] == "PREPARED":
        advance("REMOTE_SEND_AUTHORIZED")
        if remote_id:
            assert_send_authorized()
            try:
                send(operation_id, remote_id, assert_send_authorized)
            except (OSError, RuntimeError, PlatformError) as error:
                if isinstance(error, PlatformError) and error.code in {
                    "RETIREMENT_FENCED", "RETIREMENT_LEASE_EXPIRED", "RETIREMENT_STAGE_CONFLICT",
                }:
                    raise
                advance("REMOTE_RETIRE_UNKNOWN", {
                    "event": "remote_retire_dispatch", "send_state": "FAILED",
                    "operation_id": operation_id, "external_version_id": remote_id,
                    "error_class": type(error).__name__,
                })
                return operation
    if operation["stage"] == "REMOTE_SEND_AUTHORIZED" and not remote_id:
        receipt = {"operation_id": operation_id, "external_version_id": "", "retired": True, "local_only": True}
    if operation["stage"] == "REMOTE_SEND_AUTHORIZED" and remote_id:
        # Recovery entry: the authorization is durable but this attempt did not
        # send, so the request may already be in flight from the previous owner.
        # Record that ambiguity instead of resending, then reconcile by reading.
        advance("REMOTE_RETIRE_UNKNOWN", {
            "event": "remote_retire_dispatch", "send_state": "UNPROVEN",
            "operation_id": operation_id, "external_version_id": remote_id,
        })
    if operation["stage"] == "REMOTE_RETIRE_UNKNOWN":
        assert_execution()
        try:
            observed = read(operation_id, remote_id)
        except (OSError, RuntimeError, PlatformError):
            return operation
        if not isinstance(observed, Mapping):
            return operation
        if (observed.get("retired") is True
                and observed.get("operation_id") == operation_id
                and observed.get("external_version_id") == remote_id
                and not observed.get("local_only")):
            receipt = {"operation_id": operation_id, "external_version_id": remote_id, "retired": True}
        elif observed.get("present") is True:
            park("MANUAL_INTERVENTION_REQUIRED", {
                "event": "remote_retire_reconciliation", "code": "REMOTE_RETIRE_NOT_EFFECTED",
                "operation_id": operation_id, "external_version_id": remote_id,
            })
            return operation
        elif observed.get("weight_residue"):
            park("MANUAL_INTERVENTION_REQUIRED", {
                "event": "remote_retire_reconciliation", "code": "REMOTE_WEIGHT_RESIDUE",
                "operation_id": operation_id, "external_version_id": remote_id,
                "weight_ids": sorted(str(value) for value in list(observed["weight_residue"])[:20]),
            })
            return operation
        else:
            return operation
    if receipt is not None:
        advance("REMOTE_RETIRED", receipt)
    if operation["stage"] == "REMOTE_RETIRED":
        advance("LOCAL_SWITCH_PENDING")
    if operation["stage"] == "LOCAL_SWITCH_PENDING":
        try:
            advance("LOCAL_SWITCHED")
        except PlatformError as error:
            if error.code == "RETIREMENT_LOCAL_CAS_CONFLICT":
                advance("REMOTE_RETIRED_LOCAL_CONFLICT")
            raise
    if operation["stage"] == "LOCAL_SWITCHED":
        advance("ASSET_CLEANUP_PENDING")
    return operation


def recover_isolated_retirements(store, scope, *, owner, send, read, asset_owner=None, limit=20):
    """Bounded recovery scan for an explicitly injected isolated worker."""
    from .version_retirement_cleanup import execute_isolated_retirement_cleanup

    outcomes = {}
    for operation_id in store.expired_execution_operations(**scope, limit=limit, cleanup=asset_owner is not None):
        token = uuid.uuid4().hex
        try:
            leased = store.acquire_lease(**scope, operation_id=operation_id, owner=owner, fence_token=token)
            operation = execute_prepared_retirement(store, scope, operation_id=operation_id, owner=owner,
                                                    token=leased["fence_token"], send=send, read=read)
            if (asset_owner is not None and operation["stage"] in {"ASSET_CLEANUP_PENDING", "CLEANED"}
                    and "isolated_cleanup_inventory" in (operation.get("plan") or operation.get("plan_json") or {})):
                operation = execute_isolated_retirement_cleanup(store, scope, operation_id=operation_id,
                                                                owner=owner, token=leased["fence_token"], asset_owner=asset_owner)
            outcomes[operation_id] = {"stage":operation["stage"]}
        except PlatformError as error:
            outcomes[operation_id] = {"error":error.code}
        except OSError:
            outcomes[operation_id] = {"error":"RETIREMENT_OWNER_UNAVAILABLE"}
    return outcomes
