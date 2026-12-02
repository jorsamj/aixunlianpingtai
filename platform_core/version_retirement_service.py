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

The global HTTP 409 protection and ``execution_enabled=false`` are untouched:
this module never sends a remote request, never deletes an object and never moves
the pointer.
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
    authoritative_previous_version_id,
    prepare_retirement,
    retirement_tombstone,
)
from .algorithm_sql_store import AlgorithmSqlStore
from .errors import PlatformError
from .version_retirement_store import _normalize, _parse_ts, utc_now

CONTRACT = "algorithm-retirement-prepare-v1"
ACTIONS = ("rollback", "delete")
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
            requested_target = str(preflight.get("requested_target_version_id") or "")
            if action == "rollback":
                if retirement_version_id != persisted_current:
                    raise _conflict(
                        "RETIREMENT_PLAN_STALE", "回退必须退役当前版本",
                        retirement_version_id,
                    )
                version_rows = connection.execute(
                    "SELECT id, version_no FROM algorithm_versions WHERE algorithm_id=?",
                    (algorithm_id,),
                ).fetchall()
                previous = authoritative_previous_version_id(
                    [dict(row) for row in version_rows], persisted_current,
                )
                if not previous:
                    raise _conflict(
                        "NO_PREVIOUS_VERSION", "没有可回退的上一相邻版本", persisted_current,
                    )
                if requested_target != previous:
                    raise _conflict(
                        "CROSS_VERSION_ROLLBACK_FORBIDDEN", "只允许回退到上一相邻存续版本",
                        f"target={requested_target}; allowed={previous}",
                    )
                target_version_id = previous
            else:
                if retirement_version_id == persisted_current:
                    raise _conflict(
                        "ALGORITHM_CURRENT_VERSION_DELETE_FORBIDDEN", "不能直接删除当前版本",
                        retirement_version_id,
                    )
                target_version_id = ""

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
                "plan_summary": dict(preflight.get("plan_summary") or {}),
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

            _require_fresh_preflight(preflight, stamp)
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
    from .algorithm_retirement_bridge import authoritative_previous_version_id
    from .version_retirement_store import _normalize, _parse_ts, utc_now

    project_id = str(retirement_store.project_id)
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
        requested_target = str(preflight.get("requested_target_version_id") or "")
        if action == "rollback":
            if retirement_version_id != persisted_current:
                raise _conflict("RETIREMENT_PLAN_STALE", "回退必须退役当前版本", retirement_version_id)
            cursor.execute(
                "SELECT id,version_no FROM w5_algorithm.algorithm_version"
                " WHERE project_id=%s AND algorithm_id=%s",
                (project_id, algorithm_id),
            )
            previous = authoritative_previous_version_id(
                [dict(row) for row in cursor.fetchall()], persisted_current,
            )
            if not previous:
                raise _conflict("NO_PREVIOUS_VERSION", "没有可回退的上一相邻版本", persisted_current)
            if requested_target != previous:
                raise _conflict(
                    "CROSS_VERSION_ROLLBACK_FORBIDDEN", "只允许回退到上一相邻存续版本",
                    f"target={requested_target}; allowed={previous}",
                )
            target_version_id = previous
        else:
            if retirement_version_id == persisted_current:
                raise _conflict(
                    "ALGORITHM_CURRENT_VERSION_DELETE_FORBIDDEN", "不能直接删除当前版本",
                    retirement_version_id,
                )
            target_version_id = ""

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
            "plan_summary": dict(preflight.get("plan_summary") or {}),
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
        _require_fresh_preflight(preflight, stamp)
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
