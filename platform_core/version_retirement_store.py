"""D2: durable retirement infrastructure (operations, reservations, gate, tombstones).

Persistence and admission only: never calls the provider, never deletes an object,
never switches the algorithm pointer, never relaxes the HTTP 409 protection.

Contracts enforced here:
* real UTC clock (injectable for tests); no fixed dates in production paths;
* explicit legal stage transitions; arbitrary jumps are rejected;
* every authoritative update checks stage + fence token + a *live* lease;
* one active retirement per (project, algorithm) via a partial unique index;
* idempotent operation id bound to a server-side request fingerprint;
* reservations are never deleted by a TTL: expired ones keep blocking PREPARED
  until a worker proves convergence step by step.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from .errors import PlatformError

SCHEMA_VERSION = "2"
DEFAULT_LEASE_SECONDS = 60
MAX_LEASE_SECONDS = 3600
PREPARE_CONTRACT = "algorithm-retirement-prepare-v1"
ISOLATED_TASK_OWNER_PREFIX = "isolated-retirement-"

ACTIVE_STAGES = (
    "REQUESTED", "PREFLIGHTED", "PREPARED", "REMOTE_SEND_AUTHORIZED",
    "REMOTE_RETIRE_UNKNOWN", "REMOTE_RETIRED", "LOCAL_SWITCH_PENDING",
    "LOCAL_SWITCHED", "ASSET_CLEANUP_PENDING", "CLEANED", "FAILED_RETRYABLE",
    "BLOCKED", "MANUAL_INTERVENTION_REQUIRED", "REMOTE_RETIRED_LOCAL_CONFLICT",
)
TERMINAL_STAGES = ("COMPLETED", "CANCELLED")
RECOVERABLE_EXECUTION_STAGES = ("PREPARED", "REMOTE_SEND_AUTHORIZED", "REMOTE_RETIRE_UNKNOWN",
                                "REMOTE_RETIRED", "LOCAL_SWITCH_PENDING", "LOCAL_SWITCHED",
                                "ASSET_CLEANUP_PENDING", "CLEANED")

#: Stages whose *name* is not proof. Reaching them requires durable evidence
#: written in the same transaction (remote receipt, local switch proof, cleanup).
EVIDENCE_STAGES = frozenset({"REMOTE_RETIRED", "LOCAL_SWITCHED", "COMPLETED"})
_EVIDENCE_VERDICTS = frozenset({"applied", "done"})


def plan_has_preflight_evidence(plan: Mapping[str, Any]) -> bool:
    """Whether the immutable plan is bound to a real Confirmed preflight."""
    digest = str((plan or {}).get("preflight_digest") or "").strip().lower()
    return len(digest) == 64 and all(ch in "0123456789abcdef" for ch in digest)


def valid_stage_evidence(evidence: Any) -> bool:
    """A stage proof needs a verdict and the natural key it applies to."""
    if not isinstance(evidence, Mapping):
        return False
    if str(evidence.get("verdict") or "") not in _EVIDENCE_VERDICTS:
        return False
    return bool(str(evidence.get("natural_key") or "").strip())


_EXECUTION_STAGES = frozenset({"REMOTE_SEND_AUTHORIZED", "REMOTE_RETIRE_UNKNOWN", "REMOTE_RETIRED",
                               "LOCAL_SWITCH_PENDING", "LOCAL_SWITCHED", "ASSET_CLEANUP_PENDING",
                               "REMOTE_RETIRED_LOCAL_CONFLICT"})
_EXECUTION_IDENTITY = ("project_id", "algorithm_id", "operation_id", "request_fingerprint", "stage", "fence_token",
                       "lease_owner", "retirement_version_id", "target_version_id", "expected_current_version_id",
                       "expected_algorithm_revision")


@dataclass(frozen=True)
class _RetirementStep:
    identity: tuple
    next_stage: str
    receipt_json: str


def retirement_step_evidence(row, next_stage, receipt=None):
    return _RetirementStep(tuple(row[key] for key in _EXECUTION_IDENTITY), next_stage,
                           json.dumps(receipt or {}, sort_keys=True))


def checked_retirement_step(row, plan, next_stage, evidence, *, receipts=()):
    if plan.get("contract") != PREPARE_CONTRACT:
        if row["stage"] == next_stage == "ASSET_CLEANUP_PENDING":
            raise PlatformError("RETIREMENT_CLEANUP_DISABLED", "资产清理阶段尚未启用", next_stage, status_code=409)
        return evidence
    cleanup_step = next_stage in {"CLEANED", "COMPLETED"} or row["stage"] == next_stage == "ASSET_CLEANUP_PENDING"
    if cleanup_step and "isolated_cleanup_inventory" not in plan:
        raise PlatformError("RETIREMENT_CLEANUP_DISABLED", "资产清理阶段尚未启用", next_stage, status_code=409)
    if next_stage not in _EXECUTION_STAGES and not cleanup_step:
        return evidence
    if (type(evidence) is not _RetirementStep or evidence.next_stage != next_stage
            or evidence.identity != tuple(row[key] for key in _EXECUTION_IDENTITY)):
        raise PlatformError("RETIREMENT_EXECUTION_EVIDENCE_REQUIRED", "退役阶段需要权威执行证据", next_stage, status_code=409)
    receipt = json.loads(evidence.receipt_json)
    if next_stage == "REMOTE_SEND_AUTHORIZED" and "isolated_cleanup_inventory" in plan:
        from .version_retirement_cleanup import require_unique_cleanup_assets

        require_unique_cleanup_assets(plan["isolated_cleanup_inventory"].values())
    if cleanup_step:
        from .version_retirement_cleanup import validate_cleanup_step

        validate_cleanup_step(row, plan, next_stage, receipt, receipts)
    if next_stage == "REMOTE_RETIRED" and (
        receipt.get("operation_id") != row["operation_id"] or receipt.get("retired") is not True
        or receipt.get("external_version_id") != plan.get("remote_version_id")
        or bool(receipt.get("local_only")) != (plan.get("remote_version_id") == "")
    ):
        raise PlatformError("RETIREMENT_REMOTE_RECEIPT_MISMATCH", "远端退役回执身份不一致", row["operation_id"], status_code=409)
    return {**receipt, "verdict": "applied", "natural_key": row["operation_id"], "retirement_stage": next_stage}


def retirement_switch_target(row, algorithm, versions):
    from .algorithm_retirement_bridge import authoritative_previous_version_id

    current = str((algorithm or {}).get("current_version_id") or "")
    retired = row["retirement_version_id"]
    target = row["target_version_id"]
    if (algorithm is None or current != row["expected_current_version_id"]
            or int(algorithm["algorithm_revision"]) != int(row["expected_algorithm_revision"])
            or retired not in {version["id"] for version in versions}):
        raise PlatformError("RETIREMENT_LOCAL_CAS_CONFLICT", "本地退役版本或修订已变化", row["operation_id"], status_code=409)
    if row["action"] == "rollback" and current == retired and target and authoritative_previous_version_id(versions, current) == target:
        return target
    if row["action"] == "delete_version" and current != retired and not target:
        return current
    raise PlatformError("RETIREMENT_LOCAL_CAS_CONFLICT", "本地回退目标或历史版本身份已变化", row["operation_id"], status_code=409)


def retirement_switch_conflict(row, algorithm, versions):
    """Read the divergence under the same catalog lock used for the switch."""
    try:
        retirement_switch_target(row, algorithm, versions)
    except PlatformError as error:
        if error.code != "RETIREMENT_LOCAL_CAS_CONFLICT":
            raise
        return {"code": error.code, "current_version_id": (algorithm or {}).get("current_version_id"),
                "algorithm_revision": (algorithm or {}).get("algorithm_revision"),
                "expected_current_version_id": row["expected_current_version_id"],
                "expected_algorithm_revision": row["expected_algorithm_revision"]}
    raise PlatformError("RETIREMENT_LOCAL_CONFLICT_UNPROVEN", "原退役计划仍满足本地条件",
                        row["operation_id"], status_code=409)

# Cancellation is only legal before the first irreversible side effect.
TRANSITIONS: dict[str, set[str]] = {
    "REQUESTED": {"PREFLIGHTED", "BLOCKED", "CANCELLED"},
    "PREFLIGHTED": {"BLOCKED", "CANCELLED"},
    "PREPARED": {"REMOTE_SEND_AUTHORIZED", "BLOCKED", "FAILED_RETRYABLE"},
    "REMOTE_SEND_AUTHORIZED": {
        "REMOTE_RETIRE_UNKNOWN", "REMOTE_RETIRED",
    },
    "REMOTE_RETIRE_UNKNOWN": {
        "REMOTE_RETIRED", "MANUAL_INTERVENTION_REQUIRED", "REMOTE_RETIRED_LOCAL_CONFLICT",
    },
    "REMOTE_RETIRED": {
        "LOCAL_SWITCH_PENDING", "REMOTE_RETIRED_LOCAL_CONFLICT", "FAILED_RETRYABLE",
    },
    "REMOTE_RETIRED_LOCAL_CONFLICT": {"MANUAL_INTERVENTION_REQUIRED"},
    "LOCAL_SWITCH_PENDING": {"LOCAL_SWITCHED", "REMOTE_RETIRED_LOCAL_CONFLICT", "FAILED_RETRYABLE"},
    "LOCAL_SWITCHED": {"ASSET_CLEANUP_PENDING", "FAILED_RETRYABLE"},
    "ASSET_CLEANUP_PENDING": {"ASSET_CLEANUP_PENDING", "CLEANED", "FAILED_RETRYABLE"},
    # CLEANED keeps accepting journal evidence (never a different stage): a
    # recovery that re-reads the owner appends its verification before COMPLETED,
    # exactly like ASSET_CLEANUP_PENDING does for per-asset receipts.
    "CLEANED": {"CLEANED", "COMPLETED"},
    "FAILED_RETRYABLE": set(ACTIVE_STAGES) - {"COMPLETED", "CANCELLED"},
    "BLOCKED": {"MANUAL_INTERVENTION_REQUIRED", "PREFLIGHTED"},
    "MANUAL_INTERVENTION_REQUIRED": set(),
}


def valid_retry_recovery(recorded_stage: str, next_stage: str) -> bool:
    """Legacy failures after send authorization require reconciliation."""
    if recorded_stage == "REMOTE_SEND_AUTHORIZED":
        return next_stage == "REMOTE_RETIRE_UNKNOWN"
    return bool(recorded_stage) and next_stage == recorded_stage


def gate_after_transition(current: str, next_stage: str, requested: str) -> str:
    """Derive the persisted gate from the operation's stage and prior gate."""
    if next_stage == "CANCELLED" and current:
        raise PlatformError(
            "RETIREMENT_GATE_TRANSITION_FORBIDDEN", "已建立退役保护，禁止取消",
            next_stage, "请继续核对退役结果。", 409,
        )
    if next_stage in TERMINAL_STAGES:
        gate = ""
    elif next_stage in ("REMOTE_RETIRED", "LOCAL_SWITCH_PENDING"):
        gate = "REMOTE_RETIRED"
    elif next_stage in ("LOCAL_SWITCHED", "ASSET_CLEANUP_PENDING", "CLEANED"):
        gate = "RETIRED"
    else:
        gate = current
    if requested and requested != gate:
        raise PlatformError(
            "RETIREMENT_GATE_TRANSITION_FORBIDDEN", "退役保护状态由业务阶段决定",
            next_stage, "请按退役阶段推进操作。", 409,
        )
    return gate


@dataclass(frozen=True)
class _IssuedDeliveryEvidence:
    reservation_id: str
    token: str
    payload: str


def issue_delivery_evidence(reservation: Mapping[str, Any], proofs: Mapping[str, Mapping[str, Any]]) -> _IssuedDeliveryEvidence:
    """Used by business owners after reading their persisted delivery record."""
    reservation_id = str(reservation["reservation_id"])
    bound = {step: {**proof, "reservation_id": reservation_id} for step, proof in proofs.items()}
    return _IssuedDeliveryEvidence(
        reservation_id, str(reservation["token"]),
        json.dumps(bound, ensure_ascii=False),
    )


def reservation_evidence(row, steps, evidence) -> dict[str, Any]:
    effect_log = _delivery_effect_log(row)
    if any(effect["state"] != "OBSERVED" for effect in effect_log.values()):
        raise PlatformError(
            "RESERVATION_EFFECT_UNRESOLVED", "预约仍有未核对的副作用",
            str(row["reservation_id"]), "请核对原请求和实际业务记录。", 409,
        )
    version_steps = [step for step in steps if step.startswith("version:")]
    if not version_steps:
        return dict(evidence or {})
    if not isinstance(evidence, _IssuedDeliveryEvidence) or (
        evidence.reservation_id != str(row["reservation_id"]) or evidence.token != str(row["token"])
    ):
        raise PlatformError(
            "RESERVATION_EVIDENCE_UNISSUED", "写入预约缺少业务方签发的证据",
            str(row["reservation_id"]), "请重新核对对应业务记录。", 409,
        )
    proofs = json.loads(evidence.payload)
    version_id = version_steps[0].removeprefix("version:")
    if len(version_steps) != 1 or any(
        proof.get("project_id") != str(row["project_id"])
        or proof.get("algorithm_id") != str(row["algorithm_id"])
        or proof.get("version_id") != version_id
        or proof.get("reservation_id") != evidence.reservation_id
        for proof in proofs.values()
    ):
        raise PlatformError(
            "RESERVATION_EVIDENCE_SCOPE_MISMATCH", "业务证据与预约身份不一致",
            str(row["reservation_id"]), "请重新核对对应业务记录。", 409,
        )
    if effect_log:
        proofs["delivery_effects"] = effect_log
    return proofs


def reservation_business_steps(steps):
    return (step for step in steps if not step.startswith("version:"))


def _delivery_effect_log(row):
    evidence = row["evidence_json"] if "evidence_json" in row.keys() else row["evidence"]
    if isinstance(evidence, str):
        evidence = json.loads(evidence)
    return dict((evidence or {}).get("delivery_effects") or {})


IRREVERSIBLE_DELIVERY_EFFECTS = frozenset({
    "storage_upload", "external_version_create", "weight_create", "weight_edit",
})


def unresolved_delivery_effect(natural_key):
    return PlatformError(
        "RESERVATION_EFFECT_UNRESOLVED", "同一业务请求仍有未核对的副作用",
        natural_key, "请先只读核对原请求。", 409,
    )


def validate_delivery_lease(row, steps, reservation, now, *, recovery=False):
    def refuse(code, message):
        raise PlatformError(code, message, reservation["reservation_id"], "请核对原预约。", 409)

    if row is None:
        refuse("RESERVATION_NOT_FOUND", "写入预约不存在")
    if row["token"] != reservation["token"] or row["owner"] != reservation["owner"]:
        refuse("RESERVATION_TOKEN_MISMATCH", "预约已被其他 Worker 接管")
    if recovery:
        if row["state"] != "RECONCILING":
            refuse("RESERVATION_NOT_RECONCILING", "核对只能确认已有发送授权")
    elif row["state"] != "ACTIVE":
        refuse("RESERVATION_NOT_ACTIVE", "预约当前不可发起副作用")
    if _parse_ts(str(row["expires_at"]), field="expires_at") <= _parse_ts(now, field="clock"):
        refuse("RESERVATION_EXPIRED", "预约已过期，须核对原请求")
    if row["algorithm_id"] != reservation["algorithm_id"] or f"version:{reservation['version_id']}" not in steps:
        refuse("RESERVATION_EVIDENCE_SCOPE_MISMATCH", "副作用身份不属于当前预约")


def transition_delivery_effect(row, steps, reservation, now, effect_id, kind, natural_key, request_digest, observation, *, recovery=False):
    def refuse(code, message):
        raise PlatformError(code, message, reservation["reservation_id"], "请核对原预约。", 409)

    validate_delivery_lease(row, steps, reservation, now, recovery=recovery)
    if recovery and observation is None:
        refuse("RESERVATION_EFFECT_MISMATCH", "恢复核对必须提供原请求的观察结果")
    effects = _delivery_effect_log(row)
    if observation is None:
        if effect_id in effects:
            refuse("RESERVATION_EFFECT_ALREADY_AUTHORIZED", "该请求已有发送授权")
        effects[effect_id] = {
            "kind": kind, "natural_key": natural_key, "state": "AUTHORIZED", "authorized_at": now,
            "request_digest": request_digest,
        }
    else:
        effect = effects.get(effect_id)
        observed_replay = recovery and effect and effect["state"] == "OBSERVED" and effect.get("observation") == observation
        if not effect or (effect["state"] != "AUTHORIZED" and not observed_replay) or (
            effect["kind"], effect["natural_key"], effect["request_digest"],
        ) != (kind, natural_key, request_digest):
            refuse("RESERVATION_EFFECT_MISMATCH", "副作用回执与发送授权不一致")
        effects[effect_id] = {**effect, "state": "OBSERVED", "observation": dict(observation), "observed_at": now}
    return json.dumps({"delivery_effects": effects}, ensure_ascii=False)


_SQLITE_DDL = """
CREATE TABLE IF NOT EXISTS retirement_meta (
  name TEXT PRIMARY KEY,
  value TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS version_retirements (
  operation_id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  algorithm_id TEXT NOT NULL,
  action TEXT NOT NULL,
  retirement_version_id TEXT NOT NULL,
  target_version_id TEXT NOT NULL DEFAULT '',
  expected_current_version_id TEXT NOT NULL DEFAULT '',
  expected_algorithm_revision INTEGER NOT NULL DEFAULT 0,
  request_fingerprint TEXT NOT NULL,
  operator TEXT NOT NULL DEFAULT '',
  stage TEXT NOT NULL,
  gate_state TEXT NOT NULL DEFAULT '',
  fence_token TEXT NOT NULL,
  lease_owner TEXT NOT NULL DEFAULT '',
  lease_expires_at TEXT NOT NULL DEFAULT '',
  plan_json TEXT NOT NULL DEFAULT '{}',
  remote_receipts_json TEXT NOT NULL DEFAULT '[]',
  last_error TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_retirement_active_algorithm
  ON version_retirements(project_id, algorithm_id)
  WHERE stage NOT IN ('COMPLETED', 'CANCELLED');
CREATE TABLE IF NOT EXISTS mutation_reservations (
  reservation_id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  algorithm_id TEXT NOT NULL,
  writer TEXT NOT NULL,
  kind TEXT NOT NULL,
  owner TEXT NOT NULL DEFAULT '',
  token TEXT NOT NULL DEFAULT '',
  state TEXT NOT NULL,
  steps_json TEXT NOT NULL DEFAULT '[]',
  evidence_json TEXT NOT NULL DEFAULT '{}',
  expires_at TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_reservation_scope
  ON mutation_reservations(project_id, algorithm_id, state);
"""


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _parse_ts(value: str | None, *, field: str) -> datetime:
    text = str(value or "").strip()
    if not text:
        raise PlatformError(
            "RETIREMENT_TIMESTAMP_MISSING", "缺少时间戳", field, "请重新发起操作。", 409,
        )
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as error:
        raise PlatformError(
            "RETIREMENT_TIMESTAMP_INVALID", "时间戳格式非法", f"{field}:{text}",
            "请重新发起操作。", 409,
        ) from error
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


TOMBSTONE_STATES = ("RETIRING", "REMOTE_RETIRED", "RETIRED")


def upsert_tombstone(
    connection: sqlite3.Connection,
    *,
    project_id: str,
    algorithm_id: str,
    version_id: str,
    state: str,
    operation_id: str,
    now: str,
    external_algo_version_id: str = "",
) -> None:
    """Write the permanent tombstone inside the caller's transaction.

    The tombstone is keyed by the stable local identity and outlives both the
    version row and the operation's terminal state, which is what makes a retired
    version impossible to resurrect. It is never deleted by a TTL or a gate
    release.
    """
    if state not in TOMBSTONE_STATES:
        raise ValueError(f"illegal tombstone state: {state}")
    connection.execute(
        "INSERT INTO version_retirement_tombstones("
        "project_id,algorithm_id,version_id,state,external_algo_version_id,"
        "operation_id,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?) "
        "ON CONFLICT(project_id,algorithm_id,version_id) DO UPDATE SET "
        "state=excluded.state, operation_id=excluded.operation_id,"
        "external_algo_version_id=CASE WHEN excluded.external_algo_version_id<>'' "
        "THEN excluded.external_algo_version_id "
        "ELSE version_retirement_tombstones.external_algo_version_id END,"
        "updated_at=excluded.updated_at",
        (
            str(project_id), str(algorithm_id), str(version_id), str(state),
            str(external_algo_version_id or ""), str(operation_id), str(now), str(now),
        ),
    )


def set_tombstone_state(
    connection: sqlite3.Connection,
    *,
    project_id: str,
    operation_id: str,
    state: str,
    now: str,
) -> None:
    if state not in TOMBSTONE_STATES:
        raise ValueError(f"illegal tombstone state: {state}")
    connection.execute(
        "UPDATE version_retirement_tombstones SET state=?, updated_at=? "
        "WHERE project_id=? AND operation_id=?",
        (str(state), str(now), str(project_id), str(operation_id)),
    )


def read_tombstone(
    connection: sqlite3.Connection, *, project_id: str, algorithm_id: str, version_id: str,
) -> dict[str, Any] | None:
    cursor = connection.execute(
        "SELECT * FROM version_retirement_tombstones "
        "WHERE project_id=? AND algorithm_id=? AND version_id=?",
        (str(project_id), str(algorithm_id), str(version_id)),
    )
    row = cursor.fetchone()
    if row is None:
        return None
    if isinstance(row, sqlite3.Row):
        return dict(row)
    return dict(zip([item[0] for item in cursor.description], row))


def _normalize(seconds: Any, *, limit: int = MAX_LEASE_SECONDS) -> int:
    try:
        value = int(seconds)
    except (TypeError, ValueError) as error:
        raise PlatformError(
            "RETIREMENT_TTL_INVALID", "租约时长非法", str(seconds), "请使用 1..3600 秒。", 409,
        ) from error
    if value <= 0 or value > limit:
        raise PlatformError(
            "RETIREMENT_TTL_INVALID", "租约时长超出允许范围", str(value), "请使用 1..3600 秒。", 409,
        )
    return value


class RetirementStore:
    """SQLite owner for retirement state; PostgreSQL mirrors the same tables."""

    def __init__(
        self,
        db_path: Path | str,
        *,
        clock: Callable[[], str] | None = None,
        lease_seconds: int = DEFAULT_LEASE_SECONDS,
        read_only: bool = False,
    ):
        self.db_path = Path(db_path)
        self._clock = clock or utc_now
        self.lease_seconds = _normalize(lease_seconds)
        self.read_only = read_only

    # -- plumbing ---------------------------------------------------------
    def _now(self) -> str:
        return _parse_ts(self._clock(), field="clock").isoformat()

    def _expiry(self, seconds: Any) -> str:
        ttl = _normalize(seconds)
        return (_parse_ts(self._now(), field="clock") + timedelta(seconds=ttl)).isoformat()

    def _connect(self) -> sqlite3.Connection:
        if self.read_only:
            connection = sqlite3.connect(self.db_path.resolve().as_uri() + "?mode=ro", uri=True, timeout=5, isolation_level=None)
            connection.row_factory = sqlite3.Row
            return connection
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.db_path, timeout=30, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA busy_timeout=30000")
        return connection

    @contextmanager
    def _connection(self):
        from .algorithm_repository import sqlite_retirement_authority

        with sqlite_retirement_authority(self.db_path), closing(self._connect()) as connection:
            yield connection

    def ensure_ready(self) -> None:
        # One shared schema module: the same DDL and the same incremental upgrade
        # run whether the table set lives in this store or in the authority DB.
        from .version_retirement_schema import ensure_schema

        with self._connection() as connection:
            ensure_schema(connection, now=self._now())

    def schema_version(self) -> str:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT value FROM retirement_meta WHERE name='d2_schema'"
            ).fetchone()
        return str(row["value"]) if row else ""

    @staticmethod
    def _conflict(code: str, message: str, detail: str = "") -> PlatformError:
        return PlatformError(code, message, detail, "请刷新操作列表后重试。", 409)

    @staticmethod
    def fingerprint(**fields: Any) -> str:
        """Server-side request fingerprint: bound to the normalized request."""
        payload = json.dumps(fields, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    # -- operations -------------------------------------------------------
    def request_operation(
        self,
        *,
        project_id: str,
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
        if action not in {"rollback", "delete_version"}:
            raise ValueError("action must be rollback or delete_version")
        if not str(request_fingerprint or "").strip():
            raise ValueError("request_fingerprint is required")
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                wanted = str(operation_id or "")
                if wanted:
                    row = connection.execute(
                        "SELECT * FROM version_retirements WHERE project_id=? AND operation_id=?",
                        (str(project_id), wanted),
                    ).fetchone()
                    if row is not None:
                        if str(row["request_fingerprint"]) != str(request_fingerprint):
                            raise self._conflict(
                                "IDEMPOTENCY_KEY_REUSED", "同一幂等键对应了不同请求", wanted,
                            )
                        connection.execute("COMMIT")
                        return self._public(row)
                active = connection.execute(
                    "SELECT operation_id, stage FROM version_retirements "
                    "WHERE project_id=? AND algorithm_id=? "
                    "AND stage NOT IN ('COMPLETED','CANCELLED')",
                    (str(project_id), str(algorithm_id)),
                ).fetchone()
                if active is not None:
                    raise self._conflict(
                        "RETIREMENT_ALREADY_IN_PROGRESS", "该算法已有未完成的退役操作",
                        f"{active['operation_id']}:{active['stage']}",
                    )
                new_id = wanted or uuid.uuid4().hex
                now = self._now()
                connection.execute(
                    "INSERT INTO version_retirements(operation_id, project_id, algorithm_id,"
                    " action, retirement_version_id, target_version_id,"
                    " expected_current_version_id, expected_algorithm_revision,"
                    " request_fingerprint, operator, stage, gate_state, fence_token,"
                    " plan_json, created_at, updated_at)"
                    " VALUES(?,?,?,?,?,?,?,?,?,?,?,'',?,?,?,?)",
                    (
                        new_id, str(project_id), str(algorithm_id), action,
                        str(retirement_version_id), str(target_version_id or ""),
                        str(expected_current_version_id or ""),
                        int(expected_algorithm_revision or 0), str(request_fingerprint),
                        str(operator or ""), "REQUESTED", uuid.uuid4().hex,
                        json.dumps(dict(plan or {}), ensure_ascii=False), now, now,
                    ),
                )
                row = connection.execute(
                    "SELECT * FROM version_retirements WHERE operation_id=?", (new_id,),
                ).fetchone()
                connection.execute("COMMIT")
                return self._public(row)
            except Exception:
                connection.execute("ROLLBACK")
                raise

    def prepare(
        self, *, project_id: str, operation_id: str, lease_owner: str, fence_token: str,
        ttl_seconds: int = DEFAULT_LEASE_SECONDS,
    ) -> dict[str, Any]:
        """Prepare isolated retirement stores that have no algorithm authority."""
        from .algorithm_sql_store import DB_FILENAME

        if self.db_path.resolve().name == DB_FILENAME:
            raise self._conflict(
                "RETIREMENT_CONFIRMED_PREFLIGHT_REQUIRED", "项目退役必须使用已签发的预检",
                str(operation_id),
            )
        expiry = self._expiry(ttl_seconds)
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                if connection.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='algorithms'"
                ).fetchone() is not None:
                    raise self._conflict(
                        "RETIREMENT_CONFIRMED_PREFLIGHT_REQUIRED", "项目退役必须使用已签发的预检",
                        str(operation_id),
                    )
                row = connection.execute(
                    "SELECT * FROM version_retirements WHERE project_id=? AND operation_id=?",
                    (str(project_id), str(operation_id)),
                ).fetchone()
                if row is None:
                    raise self._conflict("RETIREMENT_NOT_FOUND", "退役操作不存在", str(operation_id))
                if str(row["stage"]) != "PREFLIGHTED":
                    raise self._conflict(
                        "RETIREMENT_STAGE_CONFLICT", "只有通过预检的操作可以进入退役",
                        str(row["stage"]),
                    )
                if str(row["lease_owner"] or "") and self._lease_alive(row):
                    if (
                        str(row["lease_owner"]) != str(lease_owner)
                        or str(row["fence_token"]) != str(fence_token)
                    ):
                        # A new PREPARED must not overwrite a live lease; takeover
                        # is an explicit acquire_lease after expiry.
                        raise self._conflict(
                            "RETIREMENT_LEASE_HELD", "退役操作仍有有效租约",
                            f"{row['lease_owner']} until {row['lease_expires_at']}",
                        )
                blocking = connection.execute(
                    "SELECT reservation_id, state FROM mutation_reservations "
                    "WHERE project_id=? AND algorithm_id=? AND state!='RELEASED' LIMIT 1",
                    (str(project_id), str(row["algorithm_id"])),
                ).fetchone()
                if blocking is not None:
                    raise self._conflict(
                        "MUTATION_RESERVATION_ACTIVE", "存在未收敛的写入预约，不能进入退役",
                        f"{blocking['reservation_id']}:{blocking['state']}",
                    )
                connection.execute(
                    "UPDATE version_retirements SET stage='PREPARED', gate_state='RETIRING',"
                    " fence_token=?, lease_owner=?, lease_expires_at=?, updated_at=?"
                    " WHERE project_id=? AND operation_id=?",
                    (str(fence_token), str(lease_owner), expiry, self._now(),
                     str(project_id), str(operation_id)),
                )
                # Gate + RETIRING tombstone commit together: a crash can never
                # leave an operation without the permanent evidence it created.
                upsert_tombstone(
                    connection,
                    project_id=str(project_id),
                    algorithm_id=str(row["algorithm_id"]),
                    version_id=str(row["retirement_version_id"]),
                    state="RETIRING",
                    operation_id=str(operation_id),
                    now=self._now(),
                )
                updated = connection.execute(
                    "SELECT * FROM version_retirements WHERE operation_id=?", (str(operation_id),),
                ).fetchone()
                connection.execute("COMMIT")
                return self._public(updated)
            except Exception:
                connection.execute("ROLLBACK")
                raise

    # -- reservations -----------------------------------------------------
    def reserve(
        self, *, project_id: str, algorithm_id: str, writer: str, kind: str,
        steps: Sequence[str] = (), ttl_seconds: int = DEFAULT_LEASE_SECONDS,
        owner: str = "", version_id: str = "",
    ) -> dict[str, Any]:
        declared = list(steps)
        if not declared:
            raise self._conflict(
                "RESERVATION_STEPS_REQUIRED", "预约必须声明它将产生的写入步骤", kind,
            )
        if version_id and f"version:{version_id}" not in declared:
            declared.append(f"version:{version_id}")
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                gate = connection.execute(
                    "SELECT gate_state, operation_id FROM version_retirements "
                    "WHERE project_id=? AND algorithm_id=? AND gate_state!='' "
                    "AND stage NOT IN ('COMPLETED','CANCELLED')",
                    (str(project_id), str(algorithm_id)),
                ).fetchone()
                if gate is not None:
                    raise self._conflict(
                        "RETIREMENT_IN_PROGRESS", "算法正在退役，禁止新的写入预约",
                        f"{gate['operation_id']}:{gate['gate_state']}",
                    )
                if version_id and read_tombstone(
                    connection, project_id=project_id, algorithm_id=algorithm_id, version_id=version_id,
                ) is not None:
                    raise self._conflict("ALGORITHM_VERSION_RETIRED", "算法版本已退役", version_id)
                reservation_id = uuid.uuid4().hex
                now = self._now()
                connection.execute(
                    "INSERT INTO mutation_reservations(reservation_id, project_id, algorithm_id,"
                    " writer, kind, owner, token, state, steps_json, expires_at, created_at,"
                    " updated_at) VALUES(?,?,?,?,?,?,?, 'ACTIVE', ?,?,?,?)",
                    (
                        reservation_id, str(project_id), str(algorithm_id), str(writer),
                        str(kind), str(owner), uuid.uuid4().hex,
                        json.dumps(declared), self._expiry(ttl_seconds), now, now,
                    ),
                )
                row = connection.execute(
                    "SELECT * FROM mutation_reservations WHERE reservation_id=?",
                    (reservation_id,),
                ).fetchone()
                connection.execute("COMMIT")
                return self._public(row)
            except Exception:
                connection.execute("ROLLBACK")
                raise

    def record_delivery_effect(self, *, project_id, reservation, effect_id, kind, natural_key, request_digest="", observation=None):
        return self._record_delivery_effect(
            project_id, reservation, effect_id, kind, natural_key, request_digest, observation,
        )

    def apply_delivery_writeback(self, *, project_id, reservation, write):
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                row = connection.execute(
                    "SELECT * FROM mutation_reservations WHERE project_id=? AND reservation_id=?",
                    (project_id, reservation["reservation_id"]),
                ).fetchone()
                validate_delivery_lease(row, json.loads(row["steps_json"]) if row else [], reservation, self._now())
                result = write()
                connection.execute("COMMIT")
                return result
            except Exception:
                connection.execute("ROLLBACK")
                raise

    def observe_recovered_delivery_effect(self, *, project_id, reservation, effect_id, kind, natural_key,
                                          request_digest, observation, apply_local):
        return self._record_delivery_effect(
            project_id, reservation, effect_id, kind, natural_key, request_digest, observation,
            apply_local=apply_local,
        )

    def _record_delivery_effect(self, project_id, reservation, effect_id, kind, natural_key,
                                request_digest, observation, *, apply_local=None):
        reservation_id = reservation["reservation_id"]
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                row = connection.execute(
                    "SELECT * FROM mutation_reservations WHERE project_id=? AND reservation_id=?",
                    (project_id, reservation_id),
                ).fetchone()
                steps = json.loads(row["steps_json"]) if row is not None else []
                now = self._now()
                value = transition_delivery_effect(
                    row, steps, reservation, now, effect_id, kind, natural_key, request_digest, observation,
                    recovery=apply_local is not None,
                )
                if observation is None and kind in IRREVERSIBLE_DELIVERY_EFFECTS and connection.execute(
                    "SELECT 1 FROM mutation_reservations r, json_each(r.evidence_json, '$.delivery_effects') e"
                    " WHERE r.project_id=? AND r.algorithm_id=? AND r.state!='RELEASED'"
                    " AND json_extract(e.value, '$.kind')=? AND json_extract(e.value, '$.natural_key')=?"
                    " AND json_extract(e.value, '$.state')='AUTHORIZED' LIMIT 1",
                    (project_id, row["algorithm_id"], kind, natural_key),
                ).fetchone() is not None:
                    raise unresolved_delivery_effect(natural_key)
                if apply_local is not None:
                    apply_local()
                connection.execute(
                    "UPDATE mutation_reservations SET evidence_json=?, updated_at=? WHERE project_id=? AND reservation_id=?",
                    (value, now, project_id, reservation_id),
                )
                connection.execute("COMMIT")
            except Exception:
                connection.execute("ROLLBACK")
                raise

    def handoff_weight_recovery(self, *, project_id, reservation):
        """An orderly exit gives up its own write lease and keeps every effect."""
        now = self._now()
        with self._connection() as connection:
            connection.execute(
                "UPDATE mutation_reservations SET state='EXPIRED_UNRESOLVED', token=?, expires_at=?, updated_at=?"
                " WHERE project_id=? AND reservation_id=? AND kind='publication_delivery'"
                " AND owner=? AND token=? AND state IN ('ACTIVE','RECONCILING')"
                " AND EXISTS (SELECT 1 FROM json_each(evidence_json, '$.delivery_effects') e"
                " WHERE json_extract(e.value,'$.kind') IN ('weight_create','weight_edit')"
                " AND json_extract(e.value,'$.state')='AUTHORIZED')",
                (uuid.uuid4().hex, now, now, project_id, reservation["reservation_id"],
                 reservation["owner"], reservation["token"]),
            )

    def expire_reservation(self, *, project_id: str, reservation_id: str) -> dict[str, Any]:
        """TTL pass: ACTIVE -> EXPIRED_UNRESOLVED only after the real expiry."""
        now = self._now()
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                row = connection.execute(
                    "SELECT * FROM mutation_reservations"
                    " WHERE project_id=? AND reservation_id=?",
                    (str(project_id), str(reservation_id)),
                ).fetchone()
                if row is None:
                    raise self._conflict(
                        "RESERVATION_NOT_FOUND", "写入预约不存在", str(reservation_id),
                    )
                if str(row["state"]) != "ACTIVE":
                    raise self._conflict(
                        "RESERVATION_NOT_ACTIVE", "只有活动预约可以过期", str(row["state"]),
                    )
                if _parse_ts(str(row["expires_at"]), field="expires_at") > _parse_ts(
                    now, field="clock"
                ):
                    raise self._conflict(
                        "RESERVATION_NOT_EXPIRED", "预约尚未到期，不能标记为未收敛",
                        str(reservation_id),
                    )
                connection.execute(
                    "UPDATE mutation_reservations SET state='EXPIRED_UNRESOLVED', updated_at=?"
                    " WHERE project_id=? AND reservation_id=? AND state='ACTIVE'",
                    (now, str(project_id), str(reservation_id)),
                )
                updated = connection.execute(
                    "SELECT * FROM mutation_reservations WHERE project_id=? AND reservation_id=?",
                    (str(project_id), str(reservation_id)),
                ).fetchone()
                connection.execute("COMMIT")
            except Exception:
                connection.execute("ROLLBACK")
                raise
        return self._public(updated)

    def reconcile_reservation(
        self, *, project_id: str, reservation_id: str, owner: str,
        ttl_seconds: int = DEFAULT_LEASE_SECONDS,
    ) -> dict[str, Any]:
        if not owner.strip():
            raise self._conflict("RESERVATION_OWNER_REQUIRED", "核对预约必须绑定 Worker", reservation_id)
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                now = self._now()
                row = connection.execute(
                    "SELECT state, expires_at FROM mutation_reservations WHERE project_id=? AND reservation_id=?",
                    (project_id, reservation_id),
                ).fetchone()
                expired_recovery = (
                    row is not None and row["state"] == "RECONCILING"
                    and _parse_ts(str(row["expires_at"]), field="expires_at") <= _parse_ts(now, field="clock")
                )
                if row is None or (row["state"] != "EXPIRED_UNRESOLVED" and not expired_recovery):
                    raise self._conflict(
                        "RESERVATION_NOT_EXPIRED", "只有未收敛预约可以进入核对", str(reservation_id),
                    )
                connection.execute(
                    "UPDATE mutation_reservations SET state='RECONCILING', owner=?, token=?,"
                    " expires_at=?, updated_at=? WHERE project_id=? AND reservation_id=?",
                    (owner, uuid.uuid4().hex, self._expiry(ttl_seconds), now, project_id, reservation_id),
                )
                # Reconciliation rotates ownership *and* the token: the previous
                # worker can no longer release the reservation it lost.
                updated = connection.execute(
                    "SELECT * FROM mutation_reservations WHERE project_id=? AND reservation_id=?",
                    (str(project_id), str(reservation_id)),
                ).fetchone()
                connection.execute("COMMIT")
            except Exception:
                connection.execute("ROLLBACK")
                raise
        return self._public(updated)

    def complete_reservation(
        self, *, project_id: str, reservation_id: str, token: str,
        evidence: Mapping[str, Any] | _IssuedDeliveryEvidence,
    ) -> dict[str, Any]:
        """Normal completion: ACTIVE -> RELEASED, only with per-step proof.

        The worker that declared the steps must prove every one of them
        (``done`` or ``not_applied`` with the bound natural key) in the same
        transaction that releases the reservation. A caller cannot simply claim
        completion, and a failed write leaves the reservation ACTIVE so PREPARED
        stays blocked until a reconciler converges it.
        """
        now = self._now()
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                row = connection.execute(
                    "SELECT * FROM mutation_reservations"
                    " WHERE project_id=? AND reservation_id=?",
                    (str(project_id), str(reservation_id)),
                ).fetchone()
                if row is None:
                    raise self._conflict(
                        "RESERVATION_NOT_FOUND", "写入预约不存在", str(reservation_id),
                    )
                if str(row["state"]) != "ACTIVE":
                    raise self._conflict(
                        "RESERVATION_NOT_ACTIVE", "只有活动预约可以完成", str(row["state"]),
                    )
                if not str(token or "") or str(row["token"]) != str(token):
                    raise self._conflict(
                        "RESERVATION_TOKEN_MISMATCH", "预约令牌不匹配", str(token),
                    )
                if _parse_ts(str(row["expires_at"]), field="expires_at") <= _parse_ts(self._now(), field="clock"):
                    raise self._conflict(
                        "RESERVATION_EXPIRED", "预约已到期，必须先核对副作用",
                        str(reservation_id),
                    )
                steps = list(json.loads(row["steps_json"] or "[]"))
                proofs = reservation_evidence(row, steps, evidence)
                missing = [
                    step for step in reservation_business_steps(steps)
                    if not isinstance(proofs.get(step), Mapping)
                    or str(proofs.get(step, {}).get("verdict") or "") not in ("done", "not_applied")
                    or not str(proofs.get(step, {}).get("natural_key") or "").strip()
                ]
                if missing:
                    raise self._conflict(
                        "RESERVATION_EVIDENCE_INCOMPLETE", "仍有步骤未提供可核验证据",
                        ",".join(missing[:5]),
                    )
                connection.execute(
                    "UPDATE mutation_reservations SET state='RELEASED', evidence_json=?,"
                    " updated_at=? WHERE project_id=? AND reservation_id=?",
                    (json.dumps(proofs, ensure_ascii=False), now,
                     str(project_id), str(reservation_id)),
                )
                updated = connection.execute(
                    "SELECT * FROM mutation_reservations WHERE project_id=? AND reservation_id=?",
                    (str(project_id), str(reservation_id)),
                ).fetchone()
                connection.execute("COMMIT")
            except Exception:
                connection.execute("ROLLBACK")
                raise
        return self._public(updated)

    def release_reservation(
        self, *, project_id: str, reservation_id: str, evidence: Mapping[str, Any] | _IssuedDeliveryEvidence,
        owner: str = "", token: str = "",
    ) -> dict[str, Any]:
        """RELEASED requires per-step proof bound to the reservation identity."""
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                row = connection.execute(
                    "SELECT * FROM mutation_reservations WHERE project_id=? AND reservation_id=?",
                    (str(project_id), str(reservation_id)),
                ).fetchone()
                if row is None:
                    raise self._conflict("RESERVATION_NOT_FOUND", "写入预约不存在", str(reservation_id))
                if str(row["state"]) != "RECONCILING":
                    raise self._conflict(
                        "RESERVATION_NOT_RECONCILING", "只有进入核对的预约才可释放",
                        str(row["state"]),
                    )
                if str(row["owner"] or "") != str(owner or ""):
                    raise self._conflict(
                        "RESERVATION_OWNER_MISMATCH", "预约由其他 Worker 持有", str(owner),
                    )
                if not str(token or "") or str(row["token"]) != str(token):
                    raise self._conflict(
                        "RESERVATION_TOKEN_MISMATCH", "预约令牌不匹配", str(token),
                    )
                if _parse_ts(str(row["expires_at"]), field="expires_at") <= _parse_ts(self._now(), field="clock"):
                    raise self._conflict("RESERVATION_EXPIRED", "核对预约已过期", str(reservation_id))
                steps = list(json.loads(row["steps_json"] or "[]"))
                proofs = reservation_evidence(row, steps, evidence)
                missing = [
                    step for step in reservation_business_steps(steps)
                    if not isinstance(proofs.get(step), Mapping)
                    or str(proofs.get(step, {}).get("verdict") or "") not in ("done", "not_applied")
                    or not str(proofs.get(step, {}).get("natural_key") or "").strip()
                ]
                if missing:
                    raise self._conflict(
                        "RESERVATION_EVIDENCE_INCOMPLETE", "仍有步骤未提供可核验证据",
                        ",".join(missing[:5]),
                    )
                connection.execute(
                    "UPDATE mutation_reservations SET state='RELEASED', evidence_json=?,"
                    " updated_at=? WHERE project_id=? AND reservation_id=?",
                    (json.dumps(proofs, ensure_ascii=False), self._now(),
                     str(project_id), str(reservation_id)),
                )
                updated = connection.execute(
                    "SELECT * FROM mutation_reservations WHERE reservation_id=?",
                    (str(reservation_id),),
                ).fetchone()
                connection.execute("COMMIT")
                return self._public(updated)
            except Exception:
                connection.execute("ROLLBACK")
                raise

    def reservation_list(self, *, project_id: str, algorithm_id: str, unresolved_only: bool = False) -> list[dict[str, Any]]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT * FROM mutation_reservations WHERE project_id=? AND algorithm_id=?"
                " AND (?=0 OR state!='RELEASED')"
                " ORDER BY created_at",
                (str(project_id), str(algorithm_id), int(unresolved_only)),
            ).fetchall()
        return [self._public(row, include_internal=False) for row in rows]

    @staticmethod
    def reservation_watermark_in_transaction(connection, project_id, algorithm_id) -> dict[str, int]:
        row = connection.execute(
            "SELECT COUNT(*) AS total, COUNT(CASE WHEN state!='RELEASED' THEN 1 END) AS unresolved"
            " FROM mutation_reservations WHERE project_id=? AND algorithm_id=?",
            (project_id, algorithm_id),
        ).fetchone()
        return {"total": int(row["total"]), "unresolved": int(row["unresolved"])}

    def reservation_watermark(self, *, project_id: str, algorithm_id: str) -> dict[str, int]:
        with self._connection() as connection:
            return self.reservation_watermark_in_transaction(connection, project_id, algorithm_id)

    # -- lease ------------------------------------------------------------
    def _lease_alive(self, row: Mapping[str, Any]) -> bool:
        expiry = str(row["lease_expires_at"] or "")
        if not expiry:
            return False
        return _parse_ts(expiry, field="lease_expires_at") > _parse_ts(self._now(), field="clock")

    def acquire_lease(
        self, *, project_id: str, operation_id: str, owner: str, fence_token: str,
        ttl_seconds: int = DEFAULT_LEASE_SECONDS,
    ) -> dict[str, Any]:
        expiry = self._expiry(ttl_seconds)
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                row = connection.execute(
                    "SELECT * FROM version_retirements WHERE project_id=? AND operation_id=?",
                    (str(project_id), str(operation_id)),
                ).fetchone()
                if row is None:
                    raise self._conflict("RETIREMENT_NOT_FOUND", "退役操作不存在", str(operation_id))
                if str(row["stage"]) in TERMINAL_STAGES:
                    raise self._conflict("RETIREMENT_TERMINAL", "退役操作已结束", str(row["stage"]))
                current_owner = str(row["lease_owner"] or "")
                if self._lease_alive(row):
                    # Even the same owner must not silently replace a live lease;
                    # renewal is renew_lease, takeover needs an expired lease and a
                    # new token.
                    raise self._conflict(
                        "RETIREMENT_LEASE_HELD", "退役操作仍有有效租约，必须先到期",
                        f"{current_owner} until {row['lease_expires_at']}",
                    )
                if not str(owner or "").strip() or not str(fence_token or "").strip() or fence_token == row["fence_token"]:
                    raise self._conflict(
                        "RETIREMENT_FENCE_ROTATION_REQUIRED", "接管必须绑定 Worker 并更换令牌",
                        str(operation_id),
                    )
                connection.execute(
                    "UPDATE version_retirements SET lease_owner=?, fence_token=?,"
                    " lease_expires_at=?, updated_at=? WHERE project_id=? AND operation_id=?",
                    (str(owner), str(fence_token), expiry, self._now(),
                     str(project_id), str(operation_id)),
                )
                updated = connection.execute(
                    "SELECT * FROM version_retirements WHERE operation_id=?", (str(operation_id),),
                ).fetchone()
                connection.execute("COMMIT")
                return self._public(updated)
            except Exception:
                connection.execute("ROLLBACK")
                raise

    def renew_lease(
        self, *, project_id: str, operation_id: str, owner: str, fence_token: str,
        ttl_seconds: int = DEFAULT_LEASE_SECONDS,
    ) -> dict[str, Any]:
        expiry = self._expiry(ttl_seconds)
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                row = connection.execute(
                    "SELECT * FROM version_retirements WHERE project_id=? AND operation_id=?",
                    (str(project_id), str(operation_id)),
                ).fetchone()
                if row is None:
                    raise self._conflict("RETIREMENT_NOT_FOUND", "退役操作不存在", str(operation_id))
                if str(row["lease_owner"]) != str(owner) or str(row["fence_token"]) != str(fence_token):
                    raise self._conflict(
                        "RETIREMENT_FENCED", "租约已由其他 Worker 持有", str(operation_id),
                    )
                if not self._lease_alive(row):
                    raise self._conflict(
                        "RETIREMENT_LEASE_EXPIRED", "租约已过期，必须重新获取", str(operation_id),
                    )
                connection.execute(
                    "UPDATE version_retirements SET lease_expires_at=?, updated_at=?"
                    " WHERE project_id=? AND operation_id=?",
                    (expiry, self._now(), str(project_id), str(operation_id)),
                )
                updated = connection.execute(
                    "SELECT * FROM version_retirements WHERE operation_id=?", (str(operation_id),),
                ).fetchone()
                connection.execute("COMMIT")
                return self._public(updated)
            except Exception:
                connection.execute("ROLLBACK")
                raise

    # -- stages / receipts ------------------------------------------------
    def advance(
        self, *, project_id: str, operation_id: str, expected_stage: str, next_stage: str,
        fence_token: str, owner: str, gate_state: str = "", last_error: str = "",
        evidence: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        if next_stage not in TRANSITIONS.get(str(expected_stage), set()):
            raise self._conflict(
                "RETIREMENT_TRANSITION_FORBIDDEN", "非法的退役阶段迁移",
                f"{expected_stage}->{next_stage}",
            )
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                row = connection.execute(
                    "SELECT * FROM version_retirements WHERE project_id=? AND operation_id=?",
                    (str(project_id), str(operation_id)),
                ).fetchone()
                if row is None:
                    raise self._conflict("RETIREMENT_NOT_FOUND", "退役操作不存在", str(operation_id))
                if str(row["stage"]) != str(expected_stage):
                    raise self._conflict(
                        "RETIREMENT_STAGE_CONFLICT", "退役阶段已变化",
                        f"{row['stage']}!={expected_stage}",
                    )
                if str(row["fence_token"]) != str(fence_token):
                    raise self._conflict(
                        "RETIREMENT_FENCED", "操作已被新的 Worker 接管", str(operation_id),
                    )
                if not str(owner or "").strip():
                    raise self._conflict(
                        "RETIREMENT_OWNER_REQUIRED", "推进退役必须携带 Worker 身份",
                        str(operation_id),
                    )
                if str(expected_stage) not in ("REQUESTED", "PREFLIGHTED"):
                    lease_owner = str(row["lease_owner"] or "")
                    if lease_owner != str(owner):
                        # A token alone is not authority: the worker that holds the
                        # lease must be the worker advancing the state.
                        raise self._conflict(
                            "RETIREMENT_FENCED", "操作由其他 Worker 持有",
                            f"{lease_owner or '<none>'}!={owner}",
                        )
                    if not self._lease_alive(row):
                        raise self._conflict(
                            "RETIREMENT_LEASE_EXPIRED", "租约已过期，不能推进权威状态",
                            str(operation_id),
                        )
                plan = {}
                try:
                    plan = json.loads(row["plan_json"] or "{}")
                except ValueError:
                    plan = {}
                if expected_stage == "FAILED_RETRYABLE":
                    recorded = str(plan.get("failed_at_stage") or "")
                    if not valid_retry_recovery(recorded, next_stage):
                        raise self._conflict(
                            "RETIREMENT_RECOVERY_STAGE_FORBIDDEN",
                            "退役恢复阶段与已记录的失败不匹配",
                            f"recorded={recorded or '<none>'}; requested={next_stage}",
                        )
                    plan.pop("failed_at_stage", None)
                elif next_stage == "FAILED_RETRYABLE":
                    plan["failed_at_stage"] = str(expected_stage)
                if next_stage == "PREFLIGHTED" and not plan_has_preflight_evidence(plan):
                    # A stage value is not evidence: PREFLIGHTED must be bound to
                    # the Confirmed preflight the plan was built from.
                    raise self._conflict(
                        "RETIREMENT_PREFLIGHT_EVIDENCE_MISSING",
                        "缺少 Confirmed 预检证据，不能进入 PREFLIGHTED",
                        str(operation_id),
                    )
                row_receipts = json.loads(row["remote_receipts_json"] or "[]")
                evidence = checked_retirement_step(row, plan, next_stage, evidence, receipts=row_receipts)
                if plan.get("contract") == PREPARE_CONTRACT and next_stage in {
                    "REMOTE_SEND_AUTHORIZED", "LOCAL_SWITCHED", "REMOTE_RETIRED_LOCAL_CONFLICT",
                }:
                    observed = self._apply_execution_step(connection, row, plan, next_stage)
                    if observed:
                        evidence.update(observed)
                if next_stage in EVIDENCE_STAGES and not valid_stage_evidence(evidence):
                    # "REMOTE_RETIRED"/"LOCAL_SWITCHED"/"COMPLETED" are claims until
                    # the caller supplies the receipt/proof that proves them.
                    raise self._conflict(
                        "RETIREMENT_EVIDENCE_MISSING",
                        "该阶段必须携带可核验的持久化证据",
                        str(next_stage),
                    )
                next_gate = gate_after_transition(str(row["gate_state"]), next_stage, gate_state)
                if evidence is not None:
                    row_receipts.append(dict(evidence))
                    connection.execute(
                        "UPDATE version_retirements SET remote_receipts_json=?"
                        " WHERE project_id=? AND operation_id=?",
                        (json.dumps(row_receipts, ensure_ascii=False),
                         str(project_id), str(operation_id)),
                    )
                connection.execute(
                    "UPDATE version_retirements SET stage=?, gate_state=?,"
                    " last_error=?, plan_json=?, updated_at=?"
                    " WHERE project_id=? AND operation_id=?",
                    (str(next_stage), next_gate,
                     str(last_error), json.dumps(plan, ensure_ascii=False), self._now(),
                     str(project_id), str(operation_id)),
                )
                if next_stage == "REMOTE_RETIRED":
                    set_tombstone_state(
                        connection, project_id=str(project_id),
                        operation_id=str(operation_id), state="REMOTE_RETIRED",
                        now=self._now(),
                    )
                elif next_stage in (
                    "LOCAL_SWITCHED", "ASSET_CLEANUP_PENDING", "CLEANED", "COMPLETED",
                ):
                    set_tombstone_state(
                        connection, project_id=str(project_id),
                        operation_id=str(operation_id), state="RETIRED",
                        now=self._now(),
                    )
                updated = connection.execute(
                    "SELECT * FROM version_retirements WHERE operation_id=?", (str(operation_id),),
                ).fetchone()
                connection.execute("COMMIT")
                return self._public(updated)
            except Exception:
                connection.execute("ROLLBACK")
                raise

    def record_receipt(
        self, *, project_id: str, operation_id: str, receipt: Mapping[str, Any],
    ) -> dict[str, Any]:
        from .version_retirement_cleanup import EVENT
        if receipt.get("event") == EVENT:
            raise self._conflict("RETIREMENT_EXECUTION_EVIDENCE_REQUIRED", "清理回执需要受保护事务", operation_id)
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                row = connection.execute(
                    "SELECT remote_receipts_json FROM version_retirements"
                    " WHERE project_id=? AND operation_id=?",
                    (str(project_id), str(operation_id)),
                ).fetchone()
                if row is None:
                    raise self._conflict("RETIREMENT_NOT_FOUND", "退役操作不存在", str(operation_id))
                receipts = list(json.loads(row["remote_receipts_json"] or "[]"))
                receipts.append(dict(receipt))
                connection.execute(
                    "UPDATE version_retirements SET remote_receipts_json=?, updated_at=?"
                    " WHERE project_id=? AND operation_id=?",
                    (json.dumps(receipts, ensure_ascii=False), self._now(),
                     str(project_id), str(operation_id)),
                )
                connection.execute("COMMIT")
            except Exception:
                connection.execute("ROLLBACK")
                raise
        return {"operation_id": str(operation_id), "receipt_count": len(receipts)}

    def _apply_execution_step(self, connection, row, plan, next_stage):
        from .algorithm_sql_store import AlgorithmSqlStore

        project_id, algorithm_id = row["project_id"], row["algorithm_id"]
        tombstone = connection.execute(
            "SELECT * FROM version_retirement_tombstones WHERE project_id=? AND algorithm_id=? AND version_id=?",
            (project_id, algorithm_id, row["retirement_version_id"]),
        ).fetchone()
        expected_state = "RETIRING" if next_stage == "REMOTE_SEND_AUTHORIZED" else "REMOTE_RETIRED"
        if (tombstone is None or tombstone["operation_id"] != row["operation_id"] or tombstone["state"] != expected_state
                or tombstone["external_algo_version_id"] != plan.get("remote_version_id")):
            raise self._conflict("RETIREMENT_TOMBSTONE_CONFLICT", "退役墓碑身份已变化", row["operation_id"])
        algorithm = connection.execute(
            "SELECT current_version_id, algorithm_revision FROM algorithms WHERE project_id=? AND id=?",
            (project_id, algorithm_id),
        ).fetchone()
        versions = connection.execute("SELECT id, version_no FROM algorithm_versions WHERE algorithm_id=?", (algorithm_id,)).fetchall()
        current = dict(algorithm) if algorithm else None
        version_rows = [dict(version) for version in versions]
        if next_stage == "REMOTE_RETIRED_LOCAL_CONFLICT":
            return retirement_switch_conflict(row, current, version_rows)
        selected = retirement_switch_target(row, current, version_rows)
        if next_stage == "LOCAL_SWITCHED":
            connection.execute(
                "UPDATE algorithms SET current_version_id=?, algorithm_revision=algorithm_revision+1, updated_at=? WHERE project_id=? AND id=?",
                (selected, self._now(), project_id, algorithm_id),
            )
            connection.execute("DELETE FROM algorithm_versions WHERE algorithm_id=? AND id=?", (algorithm_id, row["retirement_version_id"]))
            AlgorithmSqlStore._bump_revision(connection)

    def get_operation(self, *, project_id: str, operation_id: str) -> dict[str, Any]:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM version_retirements WHERE project_id=? AND operation_id=?",
                (str(project_id), str(operation_id)),
            ).fetchone()
        if row is None:
            raise self._conflict("RETIREMENT_NOT_FOUND", "退役操作不存在", str(operation_id))
        return self._public(row)

    def active_operation(self, *, project_id: str, algorithm_id: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM version_retirements WHERE project_id=? AND algorithm_id=?"
                " AND stage NOT IN ('COMPLETED','CANCELLED')",
                (str(project_id), str(algorithm_id)),
            ).fetchone()
        return self._public(row) if row else None

    def latest_operation(self, *, project_id: str, algorithm_id: str) -> dict[str, Any] | None:
        """Return the unresolved operation, or the most recent retained receipt."""
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM version_retirements WHERE project_id=? AND algorithm_id=?"
                " ORDER BY stage IN ('COMPLETED','CANCELLED'), created_at DESC, operation_id DESC LIMIT 1",
                (str(project_id), str(algorithm_id)),
            ).fetchone()
        return self._public(row) if row else None

    def expired_execution_operations(self, *, project_id: str, limit: int = 20, cleanup: bool = False):
        stages = RECOVERABLE_EXECUTION_STAGES if cleanup else RECOVERABLE_EXECUTION_STAGES[:-2]
        placeholders = ",".join("?" for _ in stages)
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT operation_id FROM version_retirements WHERE project_id=?"
                f" AND stage IN ({placeholders}) AND json_extract(plan_json,'$.contract')=?"
                " AND julianday(lease_expires_at)<=julianday(?)"
                " AND lease_owner NOT LIKE ?"
                " AND (stage NOT IN ('ASSET_CLEANUP_PENDING','CLEANED') OR json_type(plan_json,'$.isolated_cleanup_inventory')='object')"
                " ORDER BY lease_expires_at,operation_id LIMIT ?",
                (str(project_id), *stages, PREPARE_CONTRACT, self._now(),
                 ISOLATED_TASK_OWNER_PREFIX + "%", max(1,min(int(limit),50))),
            ).fetchall()
        return [str(row["operation_id"]) for row in rows]

    def expired_task_admissions(self, *, project_id: str, after: str, limit: int):
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT operation_id FROM version_retirements WHERE project_id=? AND operation_id>?"
                " AND stage='PREPARED' AND gate_state='RETIRING' AND json_extract(plan_json,'$.contract')=?"
                " AND julianday(lease_expires_at)<=julianday(?) AND lease_owner LIKE ?"
                " ORDER BY operation_id LIMIT ?",
                (str(project_id), after, PREPARE_CONTRACT, self._now(),
                 ISOLATED_TASK_OWNER_PREFIX + "%:attempt-1", limit),
            ).fetchall()
        return [str(row["operation_id"]) for row in rows]

    @staticmethod
    def _public(row: sqlite3.Row, *, include_internal: bool = True) -> dict[str, Any]:
        value = dict(row)
        for key in ("plan_json", "remote_receipts_json", "steps_json", "evidence_json"):
            if isinstance(value.get(key), str):
                try:
                    value[key] = json.loads(value[key] or "{}")
                except json.JSONDecodeError as error:
                    raise PlatformError(
                        "RETIREMENT_EVIDENCE_CORRUPT", "退役证据无法解析", key,
                        "请联系管理员检查该操作记录。", 409,
                    ) from error
        if not include_internal:
            value.pop("request_fingerprint", None)
        return value
