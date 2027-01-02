"""D2: PostgreSQL persistence for retirement operations, gate and tombstones.

The retirement domain lives in the same ``w5_algorithm`` database as the algorithm
rows, so ``PREPARED`` (operation + gate + RETIRING tombstone + the algorithm row
lock) commits in one PostgreSQL transaction. The class writes through an admitted
``PostgresAlgorithmRepository``: the repository's write context proves the cutover
admission, opens the transaction and rolls it back on every failure, so there is no
second write authority beside the provider.

Contracts mirrored from the SQLite store:
* real UTC clock and a legal TTL;
* explicit stage transitions only;
* one unresolved retirement per (project, algorithm) via a partial unique index;
* every authoritative update checks stage + fence token + a live lease;
* reservations and tombstones are never deleted by a TTL;
* a tombstone survives the operation's terminal state, so a retired version cannot
  be resurrected by a late sync, archive or publish.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping, Sequence

from .errors import PlatformError
from .version_retirement_store import (
    ACTIVE_STAGES,
    ISOLATED_TASK_OWNER_PREFIX,
    RECOVERABLE_EXECUTION_STAGES,
    PREPARE_CONTRACT,
    checked_retirement_step,
    retirement_switch_conflict,
    retirement_switch_target,
    DEFAULT_LEASE_SECONDS,
    EVIDENCE_STAGES,
    IRREVERSIBLE_DELIVERY_EFFECTS,
    TERMINAL_STAGES,
    TRANSITIONS,
    _IssuedDeliveryEvidence,
    _normalize,
    _parse_ts,
    gate_after_transition,
    plan_has_preflight_evidence,
    reservation_business_steps,
    reservation_evidence,
    transition_delivery_effect,
    validate_delivery_lease,
    unresolved_delivery_effect,
    valid_retry_recovery,
    valid_stage_evidence,
)

#: The stage each tombstone state is proven by.
TOMBSTONE_STAGE = {
    "REMOTE_RETIRED": "REMOTE_RETIRED",
    "RETIRED": "RETIRED",
}


def _conflict(code: str, message: str, detail: str = "") -> PlatformError:
    return PlatformError(code, message, detail, "请刷新后重试。", 409)


def _timestamp(value: Any) -> str:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).isoformat()
    return str(value or "")


class PostgresRetirementStore:
    """Retirement owner for one project, backed by the admitted PostgreSQL writer."""

    def __init__(self, repository, *, clock=None):
        self._repository = repository
        self.project_id = str(repository.project_id)
        self._clock = clock

    # -- plumbing ---------------------------------------------------------
    def _now(self) -> str:
        value = self._clock() if self._clock else datetime.now(timezone.utc)
        if isinstance(value, datetime):
            if value.tzinfo is None:
                value = value.replace(tzinfo=timezone.utc)
            return value.astimezone(timezone.utc).replace(microsecond=0).isoformat()
        return _parse_ts(str(value), field="clock").replace(microsecond=0).isoformat()

    def _expiry(self, seconds: Any) -> str:
        ttl = _normalize(seconds)
        return (
            _parse_ts(self._now(), field="clock") + timedelta(seconds=ttl)
        ).isoformat()

    def _write(self):
        return self._repository._write()

    def _lease_alive(self, row: Mapping[str, Any]) -> bool:
        expiry = row.get("lease_expires_at")
        if not expiry:
            return False
        return _parse_ts(_timestamp(expiry), field="lease_expires_at") > _parse_ts(
            self._now(), field="clock"
        )

    @staticmethod
    def _public(row: Mapping[str, Any], *, include_internal: bool = True) -> dict[str, Any]:
        value = dict(row)
        for key in ("plan", "remote_receipts", "steps", "evidence"):
            if isinstance(value.get(key), str):
                try:
                    value[key] = json.loads(value[key] or "{}")
                except json.JSONDecodeError as error:
                    raise PlatformError(
                        "RETIREMENT_EVIDENCE_CORRUPT", "退役证据无法解析", key,
                        "请联系管理员检查该操作记录。", 409,
                    ) from error
        for key in ("created_at", "updated_at", "lease_expires_at", "expires_at"):
            if key in value:
                value[key] = _timestamp(value[key])
        if not include_internal:
            value.pop("request_fingerprint", None)
        return value

    @staticmethod
    def fingerprint(**fields: Any) -> str:
        payload = json.dumps(
            fields, sort_keys=True, ensure_ascii=False, separators=(",", ":")
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    # -- operations -------------------------------------------------------
    def request_operation(
        self,
        *,
        algorithm_id: str,
        action: str,
        retirement_version_id: str,
        expected_current_version_id: str,
        request_fingerprint: str,
        target_version_id: str = "",
        expected_algorithm_revision: int = 0,
        operator: str = "",
        plan: Mapping[str, Any] | None = None,
        operation_id: str = "",
    ) -> dict[str, Any]:
        wanted = str(operation_id or "").strip()
        now = self._now()
        new_id = wanted or uuid.uuid4().hex
        with self._write() as cursor:
            cursor.execute(
                "SELECT * FROM w5_algorithm.version_retirements "
                "WHERE project_id=%s AND operation_id=%s FOR UPDATE",
                (self.project_id, new_id),
            )
            existing = cursor.fetchone()
            if existing is not None:
                if str(existing["request_fingerprint"]) != str(request_fingerprint):
                    raise _conflict(
                        "RETIREMENT_IDEMPOTENCY_CONFLICT",
                        "同一操作 ID 对应了不同的退役请求",
                        new_id,
                    )
                return self._public(existing)
            cursor.execute(
                "SELECT operation_id FROM w5_algorithm.version_retirements "
                "WHERE project_id=%s AND algorithm_id=%s "
                "AND stage NOT IN ('COMPLETED','CANCELLED') FOR UPDATE",
                (self.project_id, str(algorithm_id)),
            )
            active = cursor.fetchone()
            if active is not None:
                raise _conflict(
                    "RETIREMENT_ALREADY_IN_PROGRESS", "该算法已有未完成的退役操作",
                    str(active["operation_id"]),
                )
            try:
                cursor.execute(
                    "INSERT INTO w5_algorithm.version_retirements("
                    "operation_id,project_id,algorithm_id,action,retirement_version_id,"
                    "target_version_id,expected_current_version_id,"
                    "expected_algorithm_revision,request_fingerprint,operator,stage,"
                    "gate_state,fence_token,lease_owner,lease_expires_at,plan,"
                    "remote_receipts,last_error,created_at,updated_at) "
                    "VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'REQUESTED','',%s,'',%s,"
                    "%s::jsonb,'[]'::jsonb,'',%s,%s)",
                    (
                        new_id, self.project_id, str(algorithm_id), str(action),
                        str(retirement_version_id), str(target_version_id or ""),
                        str(expected_current_version_id or ""),
                        int(expected_algorithm_revision or 0),
                        str(request_fingerprint), str(operator), uuid.uuid4().hex,
                        now, json.dumps(dict(plan or {}), ensure_ascii=False),
                        now, now,
                    ),
                )
            except Exception as error:  # unique index: one active retirement
                if type(error).__name__ == "UniqueViolation":
                    raise _conflict(
                        "RETIREMENT_ALREADY_IN_PROGRESS",
                        "该算法已有未完成的退役操作", str(algorithm_id),
                    ) from error
                raise
            cursor.execute(
                "SELECT * FROM w5_algorithm.version_retirements WHERE operation_id=%s",
                (new_id,),
            )
            return self._public(cursor.fetchone())

    def get_operation(self, *, operation_id: str) -> dict[str, Any]:
        with self._repository._read() as cursor:
            cursor.execute(
                "SELECT * FROM w5_algorithm.version_retirements "
                "WHERE project_id=%s AND operation_id=%s",
                (self.project_id, str(operation_id)),
            )
            row = cursor.fetchone()
        if row is None:
            raise _conflict("RETIREMENT_NOT_FOUND", "退役操作不存在", str(operation_id))
        return self._public(row)

    def active_operation(self, *, algorithm_id: str) -> dict[str, Any] | None:
        with self._repository._read() as cursor:
            cursor.execute(
                "SELECT * FROM w5_algorithm.version_retirements "
                "WHERE project_id=%s AND algorithm_id=%s "
                "AND stage NOT IN ('COMPLETED','CANCELLED')",
                (self.project_id, str(algorithm_id)),
            )
            row = cursor.fetchone()
        return self._public(row) if row else None

    def latest_operation(self, *, algorithm_id: str) -> dict[str, Any] | None:
        """Return the unresolved operation, or the most recent retained receipt."""
        with self._repository._read() as cursor:
            cursor.execute(
                "SELECT * FROM w5_algorithm.version_retirements WHERE project_id=%s AND algorithm_id=%s"
                " ORDER BY stage IN ('COMPLETED','CANCELLED'), created_at DESC, operation_id DESC LIMIT 1",
                (self.project_id, str(algorithm_id)),
            )
            row = cursor.fetchone()
        return self._public(row) if row else None

    def expired_execution_operations(self, *, limit: int = 20, cleanup: bool = False):
        stages = RECOVERABLE_EXECUTION_STAGES if cleanup else RECOVERABLE_EXECUTION_STAGES[:-2]
        with self._repository._read() as cursor:
            cursor.execute(
                "SELECT operation_id FROM w5_algorithm.version_retirements WHERE project_id=%s"
                " AND stage=ANY(%s) AND plan->>'contract'=%s AND lease_expires_at<=%s::timestamptz"
                " AND lease_owner NOT LIKE %s"
                " AND (stage NOT IN ('ASSET_CLEANUP_PENDING','CLEANED') OR jsonb_typeof(plan->'isolated_cleanup_inventory')='object')"
                " ORDER BY lease_expires_at,operation_id LIMIT %s",
                (self.project_id, list(stages), PREPARE_CONTRACT, self._now(),
                 ISOLATED_TASK_OWNER_PREFIX + "%", max(1,min(int(limit),50))),
            )
            return [str(row["operation_id"]) for row in cursor.fetchall()]

    def expired_task_admissions(self, *, after: str, limit: int):
        with self._repository._read() as cursor:
            cursor.execute(
                "SELECT operation_id FROM w5_algorithm.version_retirements WHERE project_id=%s AND operation_id>%s"
                " AND stage='PREPARED' AND gate_state='RETIRING' AND plan->>'contract'=%s"
                " AND lease_expires_at<=%s::timestamptz AND lease_owner LIKE %s"
                " ORDER BY operation_id LIMIT %s",
                (self.project_id, after, PREPARE_CONTRACT, self._now(),
                 ISOLATED_TASK_OWNER_PREFIX + "%:attempt-1", limit),
            )
            return [str(row["operation_id"]) for row in cursor.fetchall()]

    # -- gate -------------------------------------------------------------
    def prepare(
        self,
        *,
        algorithm_id: str,
        operation_id: str,
        lease_owner: str,
        fence_token: str,
        ttl_seconds: int = DEFAULT_LEASE_SECONDS,
    ) -> dict[str, Any]:
        """Refuse the former unissued project admission entry."""
        raise _conflict(
            "RETIREMENT_CONFIRMED_PREFLIGHT_REQUIRED", "项目退役必须使用已签发的预检",
            str(operation_id),
        )

    def _prepare_locked(
        self,
        cursor,
        *,
        algorithm_id: str,
        operation_id: str,
        lease_owner: str,
        fence_token: str,
        ttl_seconds: int,
        now: str,
    ) -> dict[str, Any]:
        """PREPARED inside a transaction the caller already owns."""
        expiry = (
            _parse_ts(now, field="now") + timedelta(seconds=_normalize(ttl_seconds))
        ).isoformat()
        # Lock the algorithm row: the revision/current checks below and the
        # gate must observe one stable row until this transaction commits.
        cursor.execute(
            "SELECT current_version_id,algorithm_revision "
            "FROM w5_algorithm.algorithm WHERE project_id=%s AND id=%s FOR UPDATE",
            (self.project_id, str(algorithm_id)),
        )
        algorithm = cursor.fetchone()
        if algorithm is None:
            raise _conflict("ALGORITHM_NOT_FOUND", "算法不存在", str(algorithm_id))
        cursor.execute(
            "SELECT * FROM w5_algorithm.version_retirements "
            "WHERE project_id=%s AND operation_id=%s FOR UPDATE",
            (self.project_id, str(operation_id)),
        )
        row = cursor.fetchone()
        if row is None:
            raise _conflict("RETIREMENT_NOT_FOUND", "退役操作不存在", str(operation_id))
        if str(row["algorithm_id"]) != str(algorithm_id):
            raise _conflict("RETIREMENT_SCOPE_MISMATCH", "操作不属于该算法", str(algorithm_id))
        if str(row["stage"]) != "PREFLIGHTED":
            raise _conflict(
                "RETIREMENT_STAGE_CONFLICT", "只有通过预检的操作可以进入退役",
                str(row["stage"]),
            )
        if str(row["lease_owner"] or "") and self._lease_alive(row):
            if (
                str(row["lease_owner"]) != str(lease_owner)
                or str(row["fence_token"]) != str(fence_token)
            ):
                # A new PREPARED must not overwrite a live lease; takeover is an
                # explicit acquire_lease after expiry.
                raise _conflict(
                    "RETIREMENT_LEASE_HELD", "退役操作仍有有效租约",
                    f"{row['lease_owner']} until {_timestamp(row['lease_expires_at'])}",
                )
        persisted_current = str(algorithm["current_version_id"] or "")
        if str(row["expected_current_version_id"] or "") not in ("", persisted_current):
            raise _conflict(
                "RETIREMENT_PLAN_STALE", "预检计划的当前版本已过期",
                str(row["expected_current_version_id"]),
            )
        if int(row["expected_algorithm_revision"] or 0) != int(
            algorithm["algorithm_revision"] or 0
        ):
            raise _conflict(
                "RETIREMENT_PLAN_STALE", "预检计划的算法版本已过期",
                f"plan={row['expected_algorithm_revision']}; "
                f"actual={algorithm['algorithm_revision']}",
            )
        cursor.execute(
            "SELECT reservation_id,state FROM w5_algorithm.mutation_reservations "
            "WHERE project_id=%s AND algorithm_id=%s AND state!='RELEASED' "
            "FOR UPDATE",
            (self.project_id, str(algorithm_id)),
        )
        blocking = cursor.fetchone()
        if blocking is not None:
            raise _conflict(
                "MUTATION_RESERVATION_ACTIVE", "存在未收敛的写入预约",
                f"{blocking['reservation_id']}:{blocking['state']}",
            )
        from .algorithm_retirement_bridge import require_retirement_target

        cursor.execute(
            "SELECT id,version_no FROM w5_algorithm.algorithm_version "
            "WHERE project_id=%s AND algorithm_id=%s",
            (self.project_id, str(algorithm_id)),
        )
        require_retirement_target(
            cursor.fetchall(), persisted_current, str(row["action"]),
            str(row["retirement_version_id"]), str(row["target_version_id"] or ""),
        )
        cursor.execute(
            "UPDATE w5_algorithm.version_retirements SET stage='PREPARED',"
            "gate_state='RETIRING',fence_token=%s,lease_owner=%s,"
            "lease_expires_at=%s,updated_at=%s "
            "WHERE project_id=%s AND operation_id=%s",
            (str(fence_token), str(lease_owner), expiry, now,
             self.project_id, str(operation_id)),
        )
        self._upsert_tombstone(
            cursor,
            algorithm_id=str(algorithm_id),
            version_id=str(row["retirement_version_id"]),
            state="RETIRING",
            operation_id=str(operation_id),
            now=now,
        )
        cursor.execute(
            "SELECT * FROM w5_algorithm.version_retirements WHERE operation_id=%s",
            (str(operation_id),),
        )
        return self._public(cursor.fetchone())

    # -- tombstones -------------------------------------------------------
    def _upsert_tombstone(
        self,
        cursor, *, algorithm_id: str, version_id: str, state: str,
        operation_id: str, now: str,
    ) -> None:
        """Write the permanent tombstone inside the caller's transaction.

        The external identity is captured while the version row still exists; the
        tombstone then outlives it, so a later sync cannot resurrect the version.
        """
        cursor.execute(
            "INSERT INTO w5_algorithm.version_retirement_tombstones("
            "project_id,algorithm_id,version_id,state,external_algo_version_id,"
            "operation_id,created_at,updated_at) "
            "VALUES(%s,%s,%s,%s,"
            "COALESCE((SELECT COALESCE(NULLIF(TRIM(payload->>'external_version_id'),''),"
            " external_algo_version_id) "
            "FROM w5_algorithm.algorithm_version WHERE project_id=%s AND id=%s),''),"
            "%s,%s,%s) "
            "ON CONFLICT (project_id, algorithm_id, version_id) DO UPDATE "
            "SET state=EXCLUDED.state, operation_id=EXCLUDED.operation_id,"
            "updated_at=EXCLUDED.updated_at",
            (
                self.project_id, str(algorithm_id), str(version_id), str(state),
                self.project_id, str(version_id), str(operation_id), now, now,
            ),
        )

    def tombstone_for(self, *, algorithm_id: str, version_id: str) -> dict[str, Any] | None:
        with self._repository._read() as cursor:
            cursor.execute(
                "SELECT * FROM w5_algorithm.version_retirement_tombstones "
                "WHERE project_id=%s AND algorithm_id=%s AND version_id=%s",
                (self.project_id, str(algorithm_id), str(version_id)),
            )
            row = cursor.fetchone()
        return self._public(row) if row else None

    def is_tombstoned(self, *, algorithm_id: str, version_id: str) -> bool:
        return self.tombstone_for(algorithm_id=algorithm_id, version_id=version_id) is not None

    def tombstones(self, *, algorithm_id: str) -> list[dict[str, Any]]:
        with self._repository._read() as cursor:
            cursor.execute(
                "SELECT * FROM w5_algorithm.version_retirement_tombstones "
                "WHERE project_id=%s AND algorithm_id=%s ORDER BY created_at",
                (self.project_id, str(algorithm_id)),
            )
            return [self._public(row) for row in cursor.fetchall()]

    # -- reservations -----------------------------------------------------
    def reserve(
        self,
        *,
        algorithm_id: str,
        writer: str,
        kind: str,
        steps: Sequence[str],
        ttl_seconds: int = DEFAULT_LEASE_SECONDS,
        owner: str = "",
        version_id: str = "",
    ) -> dict[str, Any]:
        declared = [str(step) for step in steps if str(step or "").strip()]
        if not declared:
            raise _conflict(
                "RESERVATION_STEPS_REQUIRED", "预约必须声明它将产生的写入步骤", kind,
            )
        if version_id and f"version:{version_id}" not in declared:
            declared.append(f"version:{version_id}")
        expiry = self._expiry(ttl_seconds)
        now = self._now()
        reservation_id = uuid.uuid4().hex
        with self._write() as cursor:
            cursor.execute(
                "SELECT operation_id,gate_state FROM w5_algorithm.version_retirements "
                "WHERE project_id=%s AND algorithm_id=%s AND gate_state!='' "
                "AND stage NOT IN ('COMPLETED','CANCELLED') FOR UPDATE",
                (self.project_id, str(algorithm_id)),
            )
            gate = cursor.fetchone()
            if gate is not None:
                raise _conflict(
                    "RETIREMENT_IN_PROGRESS", "算法正在退役，禁止新的写入预约",
                    f"{gate['operation_id']}:{gate['gate_state']}",
                )
            if version_id:
                cursor.execute(
                    "SELECT 1 FROM w5_algorithm.version_retirement_tombstones "
                    "WHERE project_id=%s AND algorithm_id=%s AND version_id=%s",
                    (self.project_id, str(algorithm_id), str(version_id)),
                )
                if cursor.fetchone() is not None:
                    raise _conflict("ALGORITHM_VERSION_RETIRED", "算法版本已退役", version_id)
            cursor.execute(
                "INSERT INTO w5_algorithm.mutation_reservations("
                "reservation_id,project_id,algorithm_id,writer,kind,owner,token,state,"
                "steps,expires_at,created_at,updated_at) "
                "VALUES(%s,%s,%s,%s,%s,%s,%s,'ACTIVE',%s::jsonb,%s,%s,%s)",
                (
                    reservation_id, self.project_id, str(algorithm_id), str(writer),
                    str(kind), str(owner), uuid.uuid4().hex,
                    json.dumps(declared), expiry, now, now,
                ),
            )
            cursor.execute(
                "SELECT * FROM w5_algorithm.mutation_reservations "
                "WHERE reservation_id=%s",
                (reservation_id,),
            )
            return self._public(cursor.fetchone())

    def reservation_list(self, *, algorithm_id: str, unresolved_only: bool = False) -> list[dict[str, Any]]:
        with self._repository._read() as cursor:
            cursor.execute(
                "SELECT * FROM w5_algorithm.mutation_reservations "
                "WHERE project_id=%s AND algorithm_id=%s AND (NOT %s OR state<>'RELEASED') ORDER BY created_at",
                (self.project_id, str(algorithm_id), unresolved_only),
            )
            return [
                self._public(row, include_internal=False) for row in cursor.fetchall()
            ]

    def reservation_watermark_in_transaction(self, cursor, algorithm_id) -> dict[str, int]:
        cursor.execute(
            "SELECT COUNT(*) AS total, COUNT(CASE WHEN state<>'RELEASED' THEN 1 END) AS unresolved "
            "FROM w5_algorithm.mutation_reservations WHERE project_id=%s AND algorithm_id=%s",
            (self.project_id, algorithm_id),
        )
        row = cursor.fetchone()
        return {"total": int(row["total"]), "unresolved": int(row["unresolved"])}

    def reservation_watermark(self, *, algorithm_id: str) -> dict[str, int]:
        with self._write() as cursor:
            return self.reservation_watermark_in_transaction(cursor, algorithm_id)

    def record_delivery_effect(self, *, reservation, effect_id, kind, natural_key, request_digest="", observation=None):
        return self._record_delivery_effect(reservation, effect_id, kind, natural_key, request_digest, observation)

    def apply_delivery_writeback(self, *, reservation, write):
        with self._write() as cursor:
            cursor.execute(
                "SELECT * FROM w5_algorithm.mutation_reservations WHERE project_id=%s AND reservation_id=%s FOR UPDATE",
                (self.project_id, reservation["reservation_id"]),
            )
            row = cursor.fetchone()
            validate_delivery_lease(row, row["steps"] if row else [], reservation, self._now())
            return write()

    def observe_recovered_delivery_effect(self, *, reservation, effect_id, kind, natural_key,
                                          request_digest, observation, apply_local):
        return self._record_delivery_effect(
            reservation, effect_id, kind, natural_key, request_digest, observation, apply_local=apply_local,
        )

    def _record_delivery_effect(self, reservation, effect_id, kind, natural_key, request_digest,
                                observation, *, apply_local=None):
        reservation_id = reservation["reservation_id"]
        with self._write() as cursor:
            cursor.execute(
                "SELECT * FROM w5_algorithm.mutation_reservations "
                "WHERE project_id=%s AND reservation_id=%s FOR UPDATE",
                (self.project_id, reservation_id),
            )
            row = cursor.fetchone()
            now = self._now()
            value = transition_delivery_effect(
                row, row["steps"] if row else [], reservation, now, effect_id, kind, natural_key, request_digest, observation,
                recovery=apply_local is not None,
            )
            if observation is None and kind in IRREVERSIBLE_DELIVERY_EFFECTS:
                cursor.execute(
                    "SELECT 1 FROM w5_algorithm.mutation_reservations r,"
                    " jsonb_each(r.evidence->'delivery_effects') AS e"
                    " WHERE r.project_id=%s AND r.algorithm_id=%s AND r.state<>'RELEASED'"
                    " AND e.value->>'kind'=%s AND e.value->>'natural_key'=%s"
                    " AND e.value->>'state'='AUTHORIZED' LIMIT 1",
                    (self.project_id, row["algorithm_id"], kind, natural_key),
                )
                if cursor.fetchone() is not None:
                    raise unresolved_delivery_effect(natural_key)
            if apply_local is not None:
                apply_local()
            cursor.execute(
                "UPDATE w5_algorithm.mutation_reservations SET evidence=%s::jsonb, updated_at=%s "
                "WHERE project_id=%s AND reservation_id=%s",
                (value, now, self.project_id, reservation_id),
            )

    def handoff_weight_recovery(self, *, reservation):
        now = self._now()
        with self._write() as cursor:
            cursor.execute(
                "UPDATE w5_algorithm.mutation_reservations SET state='EXPIRED_UNRESOLVED', token=%s, expires_at=%s, updated_at=%s"
                " WHERE project_id=%s AND reservation_id=%s AND kind='publication_delivery'"
                " AND owner=%s AND token=%s AND state IN ('ACTIVE','RECONCILING')"
                " AND EXISTS (SELECT 1 FROM jsonb_each(evidence->'delivery_effects') e"
                " WHERE e.value->>'kind' IN ('weight_create','weight_edit') AND e.value->>'state'='AUTHORIZED')",
                (uuid.uuid4().hex, now, now, self.project_id, reservation["reservation_id"],
                 reservation["owner"], reservation["token"]),
            )

    def expire_reservation(self, *, reservation_id: str) -> dict[str, Any]:
        """ACTIVE -> EXPIRED_UNRESOLVED, only once the real expiry has passed."""
        now = self._now()
        with self._write() as cursor:
            cursor.execute(
                "SELECT * FROM w5_algorithm.mutation_reservations "
                "WHERE project_id=%s AND reservation_id=%s FOR UPDATE",
                (self.project_id, str(reservation_id)),
            )
            row = cursor.fetchone()
            if row is None:
                raise _conflict("RESERVATION_NOT_FOUND", "写入预约不存在", str(reservation_id))
            if str(row["state"]) != "ACTIVE":
                raise _conflict(
                    "RESERVATION_NOT_ACTIVE", "只有活动预约可以过期", str(row["state"]),
                )
            if _parse_ts(_timestamp(row["expires_at"]), field="expires_at") > _parse_ts(
                now, field="clock"
            ):
                raise _conflict(
                    "RESERVATION_NOT_EXPIRED", "预约尚未到期，不能标记为未收敛",
                    str(reservation_id),
                )
            cursor.execute(
                "UPDATE w5_algorithm.mutation_reservations "
                "SET state='EXPIRED_UNRESOLVED',updated_at=%s "
                "WHERE project_id=%s AND reservation_id=%s",
                (now, self.project_id, str(reservation_id)),
            )
            cursor.execute(
                "SELECT * FROM w5_algorithm.mutation_reservations WHERE reservation_id=%s",
                (str(reservation_id),),
            )
            return self._public(cursor.fetchone())

    def reconcile_reservation(
        self, *, reservation_id: str, owner: str, ttl_seconds: int = DEFAULT_LEASE_SECONDS,
    ) -> dict[str, Any]:
        if not owner.strip():
            raise _conflict("RESERVATION_OWNER_REQUIRED", "核对预约必须绑定 Worker", reservation_id)
        with self._write() as cursor:
            cursor.execute(
                "SELECT * FROM w5_algorithm.mutation_reservations "
                "WHERE project_id=%s AND reservation_id=%s FOR UPDATE",
                (self.project_id, str(reservation_id)),
            )
            row = cursor.fetchone()
            if row is None:
                raise _conflict("RESERVATION_NOT_FOUND", "写入预约不存在", str(reservation_id))
            now = self._now()
            expired_recovery = (
                row["state"] == "RECONCILING"
                and _parse_ts(_timestamp(row["expires_at"]), field="expires_at") <= _parse_ts(now, field="clock")
            )
            if row["state"] != "EXPIRED_UNRESOLVED" and not expired_recovery:
                raise _conflict(
                    "RESERVATION_NOT_EXPIRED", "只有未收敛预约可以进入核对",
                    str(row["state"]),
                )
            # Reconciliation rotates ownership and the token: the old worker can
            # no longer release the reservation it lost.
            cursor.execute(
                "UPDATE w5_algorithm.mutation_reservations "
                "SET state='RECONCILING',owner=%s,token=%s,expires_at=%s,updated_at=%s "
                "WHERE project_id=%s AND reservation_id=%s",
                (owner, uuid.uuid4().hex, self._expiry(ttl_seconds), now, self.project_id, reservation_id),
            )
            cursor.execute(
                "SELECT * FROM w5_algorithm.mutation_reservations WHERE reservation_id=%s",
                (str(reservation_id),),
            )
            return self._public(cursor.fetchone())

    def complete_reservation(
        self, *, reservation_id: str, token: str, evidence: Mapping[str, Any] | _IssuedDeliveryEvidence,
    ) -> dict[str, Any]:
        """Normal completion: ACTIVE -> RELEASED with the worker's token + proof."""
        now = self._now()
        with self._write() as cursor:
            cursor.execute(
                "SELECT * FROM w5_algorithm.mutation_reservations "
                "WHERE project_id=%s AND reservation_id=%s FOR UPDATE",
                (self.project_id, str(reservation_id)),
            )
            row = cursor.fetchone()
            if row is None:
                raise _conflict("RESERVATION_NOT_FOUND", "写入预约不存在", str(reservation_id))
            if str(row["state"]) != "ACTIVE":
                raise _conflict(
                    "RESERVATION_NOT_ACTIVE", "只有活动预约可以完成", str(row["state"]),
                )
            if not str(token or "") or str(row["token"]) != str(token):
                raise _conflict("RESERVATION_TOKEN_MISMATCH", "预约令牌不匹配", str(token))
            if _parse_ts(_timestamp(row["expires_at"]), field="expires_at") <= _parse_ts(self._now(), field="clock"):
                raise _conflict("RESERVATION_EXPIRED", "预约已到期，必须先核对副作用", str(reservation_id))
            steps = list(row["steps"] or [])
            proofs = reservation_evidence(row, steps, evidence)
            missing = [
                step for step in reservation_business_steps(steps)
                if not isinstance(proofs.get(step), Mapping)
                or str(proofs.get(step, {}).get("verdict") or "") not in ("done", "not_applied")
                or not str(proofs.get(step, {}).get("natural_key") or "").strip()
            ]
            if missing:
                raise _conflict(
                    "RESERVATION_EVIDENCE_INCOMPLETE", "仍有步骤未提供可核验证据",
                    ",".join(missing[:5]),
                )
            cursor.execute(
                "UPDATE w5_algorithm.mutation_reservations "
                "SET state='RELEASED',evidence=%s::jsonb,updated_at=%s "
                "WHERE project_id=%s AND reservation_id=%s",
                (json.dumps(proofs, ensure_ascii=False), now, self.project_id,
                 str(reservation_id)),
            )
            cursor.execute(
                "SELECT * FROM w5_algorithm.mutation_reservations WHERE reservation_id=%s",
                (str(reservation_id),),
            )
            return self._public(cursor.fetchone())

    def release_reservation(
        self,
        *,
        reservation_id: str,
        evidence: Mapping[str, Any] | _IssuedDeliveryEvidence,
        owner: str = "",
        token: str = "",
    ) -> dict[str, Any]:
        """RELEASED requires per-step proof bound to the reservation identity."""
        now = self._now()
        with self._write() as cursor:
            cursor.execute(
                "SELECT * FROM w5_algorithm.mutation_reservations "
                "WHERE project_id=%s AND reservation_id=%s FOR UPDATE",
                (self.project_id, str(reservation_id)),
            )
            row = cursor.fetchone()
            if row is None:
                raise _conflict("RESERVATION_NOT_FOUND", "写入预约不存在", str(reservation_id))
            if str(row["state"]) != "RECONCILING":
                raise _conflict(
                    "RESERVATION_NOT_RECONCILING", "只有进入核对的预约才可释放",
                    str(row["state"]),
                )
            if str(row["owner"] or "") != str(owner or ""):
                raise _conflict("RESERVATION_OWNER_MISMATCH", "预约由其他 Worker 持有", str(owner))
            if str(row["token"] or "") != str(token or ""):
                raise _conflict("RESERVATION_TOKEN_MISMATCH", "预约令牌不匹配", str(token))
            if _parse_ts(_timestamp(row["expires_at"]), field="expires_at") <= _parse_ts(self._now(), field="clock"):
                raise _conflict("RESERVATION_EXPIRED", "核对预约已过期", str(reservation_id))
            steps = list(row["steps"] or [])
            proofs = reservation_evidence(row, steps, evidence)
            missing = [
                step for step in reservation_business_steps(steps)
                if not isinstance(proofs.get(step), Mapping)
                or str(proofs.get(step, {}).get("verdict") or "") not in ("done", "not_applied")
                or not str(proofs.get(step, {}).get("natural_key") or "").strip()
            ]
            if missing:
                raise _conflict(
                    "RESERVATION_EVIDENCE_INCOMPLETE", "仍有步骤未提供可核验证据",
                    ",".join(missing[:5]),
                )
            cursor.execute(
                "UPDATE w5_algorithm.mutation_reservations "
                "SET state='RELEASED',evidence=%s::jsonb,updated_at=%s "
                "WHERE project_id=%s AND reservation_id=%s",
                (json.dumps(proofs, ensure_ascii=False), now, self.project_id,
                 str(reservation_id)),
            )
            cursor.execute(
                "SELECT * FROM w5_algorithm.mutation_reservations WHERE reservation_id=%s",
                (str(reservation_id),),
            )
            return self._public(cursor.fetchone())

    # -- lease ------------------------------------------------------------
    def acquire_lease(
        self,
        *,
        operation_id: str,
        owner: str,
        fence_token: str,
        ttl_seconds: int = DEFAULT_LEASE_SECONDS,
    ) -> dict[str, Any]:
        expiry = self._expiry(ttl_seconds)
        now = self._now()
        with self._write() as cursor:
            cursor.execute(
                "SELECT * FROM w5_algorithm.version_retirements "
                "WHERE project_id=%s AND operation_id=%s FOR UPDATE",
                (self.project_id, str(operation_id)),
            )
            row = cursor.fetchone()
            if row is None:
                raise _conflict("RETIREMENT_NOT_FOUND", "退役操作不存在", str(operation_id))
            if str(row["stage"]) in TERMINAL_STAGES:
                raise _conflict("RETIREMENT_TERMINAL", "退役操作已结束", str(row["stage"]))
            current_owner = str(row["lease_owner"] or "")
            if self._lease_alive(row):
                # Even the same owner must not silently replace a live lease.
                raise _conflict(
                    "RETIREMENT_LEASE_HELD", "退役操作仍有有效租约，必须先到期",
                    f"{current_owner} until {_timestamp(row['lease_expires_at'])}",
                )
            if not str(owner or "").strip() or not str(fence_token or "").strip() or fence_token == row["fence_token"]:
                raise _conflict(
                    "RETIREMENT_FENCE_ROTATION_REQUIRED", "接管必须绑定 Worker 并更换令牌",
                    str(operation_id),
                )
            cursor.execute(
                "UPDATE w5_algorithm.version_retirements "
                "SET lease_owner=%s,fence_token=%s,lease_expires_at=%s,updated_at=%s "
                "WHERE project_id=%s AND operation_id=%s",
                (str(owner), str(fence_token), expiry, now, self.project_id,
                 str(operation_id)),
            )
            cursor.execute(
                "SELECT * FROM w5_algorithm.version_retirements WHERE operation_id=%s",
                (str(operation_id),),
            )
            return self._public(cursor.fetchone())

    def renew_lease(
        self,
        *,
        operation_id: str,
        owner: str,
        fence_token: str,
        ttl_seconds: int = DEFAULT_LEASE_SECONDS,
    ) -> dict[str, Any]:
        expiry = self._expiry(ttl_seconds)
        now = self._now()
        with self._write() as cursor:
            cursor.execute(
                "SELECT * FROM w5_algorithm.version_retirements "
                "WHERE project_id=%s AND operation_id=%s FOR UPDATE",
                (self.project_id, str(operation_id)),
            )
            row = cursor.fetchone()
            if row is None:
                raise _conflict("RETIREMENT_NOT_FOUND", "退役操作不存在", str(operation_id))
            if str(row["lease_owner"]) != str(owner) or str(row["fence_token"]) != str(fence_token):
                raise _conflict("RETIREMENT_FENCED", "租约已由其他 Worker 持有", str(operation_id))
            if not self._lease_alive(row):
                raise _conflict("RETIREMENT_LEASE_EXPIRED", "租约已过期，必须重新获取", str(operation_id))
            cursor.execute(
                "UPDATE w5_algorithm.version_retirements "
                "SET lease_expires_at=%s,updated_at=%s "
                "WHERE project_id=%s AND operation_id=%s",
                (expiry, now, self.project_id, str(operation_id)),
            )
            cursor.execute(
                "SELECT * FROM w5_algorithm.version_retirements WHERE operation_id=%s",
                (str(operation_id),),
            )
            return self._public(cursor.fetchone())

    # -- stages / receipts ------------------------------------------------
    def advance(
        self,
        *,
        operation_id: str,
        expected_stage: str,
        next_stage: str,
        fence_token: str,
        owner: str,
        gate_state: str = "",
        last_error: str = "",
        evidence: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        if next_stage not in TRANSITIONS.get(str(expected_stage), set()):
            raise _conflict(
                "RETIREMENT_TRANSITION_FORBIDDEN", "非法的退役阶段迁移",
                f"{expected_stage}->{next_stage}",
            )
        now = self._now()
        with self._write() as cursor:
            cursor.execute(
                "SELECT * FROM w5_algorithm.version_retirements "
                "WHERE project_id=%s AND operation_id=%s FOR UPDATE",
                (self.project_id, str(operation_id)),
            )
            row = cursor.fetchone()
            if row is None:
                raise _conflict("RETIREMENT_NOT_FOUND", "退役操作不存在", str(operation_id))
            if str(row["stage"]) != str(expected_stage):
                raise _conflict(
                    "RETIREMENT_STAGE_CONFLICT", "退役阶段已变化",
                    f"{row['stage']}!={expected_stage}",
                )
            if str(row["fence_token"]) != str(fence_token):
                raise _conflict("RETIREMENT_FENCED", "操作已被新的 Worker 接管", str(operation_id))
            if not str(owner or "").strip():
                raise _conflict(
                    "RETIREMENT_OWNER_REQUIRED", "推进退役必须携带 Worker 身份", str(operation_id),
                )
            if str(expected_stage) not in ("REQUESTED", "PREFLIGHTED"):
                lease_owner = str(row["lease_owner"] or "")
                if lease_owner != str(owner):
                    # A token alone is not authority: the lease holder advances.
                    raise _conflict(
                        "RETIREMENT_FENCED", "操作由其他 Worker 持有",
                        f"{lease_owner or '<none>'}!={owner}",
                    )
                if not self._lease_alive(row):
                    raise _conflict(
                        "RETIREMENT_LEASE_EXPIRED", "租约已过期，不能推进权威状态",
                        str(operation_id),
                    )
            receipts = list(row.get("remote_receipts") or [])
            plan = dict(row.get("plan") or {})
            if expected_stage == "FAILED_RETRYABLE":
                recorded = str(plan.get("failed_at_stage") or "")
                if not valid_retry_recovery(recorded, next_stage):
                    raise _conflict(
                        "RETIREMENT_RECOVERY_STAGE_FORBIDDEN",
                        "退役恢复阶段与已记录的失败不匹配",
                        f"recorded={recorded or '<none>'}; requested={next_stage}",
                    )
                plan.pop("failed_at_stage", None)
            elif next_stage == "FAILED_RETRYABLE":
                plan["failed_at_stage"] = str(expected_stage)
            if next_stage == "PREFLIGHTED" and not plan_has_preflight_evidence(plan):
                raise _conflict(
                    "RETIREMENT_PREFLIGHT_EVIDENCE_MISSING",
                    "缺少 Confirmed 预检证据，不能进入 PREFLIGHTED", str(operation_id),
                )
            evidence = checked_retirement_step(row, plan, next_stage, evidence, receipts=receipts)
            if plan.get("contract") == PREPARE_CONTRACT and next_stage in {
                "REMOTE_SEND_AUTHORIZED", "LOCAL_SWITCHED", "REMOTE_RETIRED_LOCAL_CONFLICT",
            }:
                observed = self._apply_execution_step(cursor, row, plan, next_stage, now)
                if observed:
                    evidence.update(observed)
            if next_stage in EVIDENCE_STAGES and not valid_stage_evidence(evidence):
                raise _conflict(
                    "RETIREMENT_EVIDENCE_MISSING",
                    "该阶段必须携带可核验的持久化证据", str(next_stage),
                )
            next_gate = gate_after_transition(str(row["gate_state"]), next_stage, gate_state)
            if evidence is not None:
                receipts.append(dict(evidence))
            cursor.execute(
                "UPDATE w5_algorithm.version_retirements SET stage=%s,gate_state=%s,"
                "last_error=%s,remote_receipts=%s::jsonb,plan=%s::jsonb,updated_at=%s "
                "WHERE project_id=%s AND operation_id=%s",
                (
                    str(next_stage), next_gate,
                    str(last_error), json.dumps(receipts, ensure_ascii=False),
                    json.dumps(plan, ensure_ascii=False), now,
                    self.project_id, str(operation_id),
                ),
            )
            if next_stage == "REMOTE_RETIRED":
                self._set_tombstone_state(
                    cursor, operation_id=str(operation_id), state="REMOTE_RETIRED", now=now,
                )
            elif next_stage in ("LOCAL_SWITCHED", "ASSET_CLEANUP_PENDING", "CLEANED", "COMPLETED"):
                self._set_tombstone_state(
                    cursor, operation_id=str(operation_id), state="RETIRED", now=now,
                )
            cursor.execute(
                "SELECT * FROM w5_algorithm.version_retirements WHERE operation_id=%s",
                (str(operation_id),),
            )
            return self._public(cursor.fetchone())

    def _apply_execution_step(self, cursor, row, plan, next_stage, now):
        algorithm_id = row["algorithm_id"]
        cursor.execute("SELECT * FROM w5_algorithm.version_retirement_tombstones WHERE project_id=%s AND algorithm_id=%s AND version_id=%s FOR UPDATE",
                       (self.project_id, algorithm_id, row["retirement_version_id"]))
        tombstone = cursor.fetchone()
        expected_state = "RETIRING" if next_stage == "REMOTE_SEND_AUTHORIZED" else "REMOTE_RETIRED"
        if (tombstone is None or tombstone["operation_id"] != row["operation_id"] or tombstone["state"] != expected_state
                or tombstone["external_algo_version_id"] != plan.get("remote_version_id")):
            raise _conflict("RETIREMENT_TOMBSTONE_CONFLICT", "退役墓碑身份已变化", row["operation_id"])
        cursor.execute("SELECT current_version_id, algorithm_revision FROM w5_algorithm.algorithm WHERE project_id=%s AND id=%s FOR UPDATE",
                       (self.project_id, algorithm_id))
        algorithm = cursor.fetchone()
        cursor.execute("SELECT id, version_no FROM w5_algorithm.algorithm_version WHERE project_id=%s AND algorithm_id=%s",
                       (self.project_id, algorithm_id))
        versions = cursor.fetchall()
        if next_stage == "REMOTE_RETIRED_LOCAL_CONFLICT":
            return retirement_switch_conflict(row, algorithm, versions)
        selected = retirement_switch_target(row, algorithm, versions)
        if next_stage == "LOCAL_SWITCHED":
            cursor.execute("UPDATE w5_algorithm.algorithm SET current_version_id=%s, updated_at=%s WHERE project_id=%s AND id=%s",
                           (selected, now, self.project_id, algorithm_id))
            cursor.execute("DELETE FROM w5_algorithm.algorithm_version WHERE project_id=%s AND algorithm_id=%s AND id=%s",
                           (self.project_id, algorithm_id, row["retirement_version_id"]))
            self._repository._bump_revision(cursor)
            self._repository._bump_algorithm_revision(cursor, algorithm_id)

    def _set_tombstone_state(self, cursor, *, operation_id: str, state: str, now: str) -> None:
        cursor.execute(
            "UPDATE w5_algorithm.version_retirement_tombstones SET state=%s,updated_at=%s "
            "WHERE project_id=%s AND operation_id=%s",
            (state, now, self.project_id, str(operation_id)),
        )

    def record_receipt(self, *, operation_id: str, receipt: Mapping[str, Any]) -> dict[str, Any]:
        from .version_retirement_cleanup import EVENT
        if receipt.get("event") == EVENT:
            raise _conflict("RETIREMENT_EXECUTION_EVIDENCE_REQUIRED", "清理回执需要受保护事务", operation_id)
        now = self._now()
        with self._write() as cursor:
            cursor.execute(
                "SELECT remote_receipts FROM w5_algorithm.version_retirements "
                "WHERE project_id=%s AND operation_id=%s FOR UPDATE",
                (self.project_id, str(operation_id)),
            )
            row = cursor.fetchone()
            if row is None:
                raise _conflict("RETIREMENT_NOT_FOUND", "退役操作不存在", str(operation_id))
            receipts = list(row["remote_receipts"] or [])
            receipts.append(dict(receipt))
            cursor.execute(
                "UPDATE w5_algorithm.version_retirements "
                "SET remote_receipts=%s::jsonb,updated_at=%s "
                "WHERE project_id=%s AND operation_id=%s",
                (json.dumps(receipts, ensure_ascii=False), now, self.project_id,
                 str(operation_id)),
            )
        return {"operation_id": str(operation_id), "receipt_count": len(receipts)}
