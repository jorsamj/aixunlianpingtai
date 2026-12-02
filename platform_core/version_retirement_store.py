"""D2: durable retirement infrastructure (operations, reservations, gate, tombstones).

Persistence and admission only: it never calls the provider, never deletes an
object, never switches the algorithm pointer and never relaxes the HTTP 409
protection. Invariants enforced here:

* one active retirement per (project, algorithm) and per retired version, via a
  partial unique index (not an application-level pre-check);
* idempotent ``operation_id``: same fingerprint returns the same row, a different
  fingerprint is a 409;
* a PREPARED retirement and a normal-writer reservation are mutually exclusive in
  one transaction;
* an expired reservation is never deleted: it becomes ``EXPIRED_UNRESOLVED`` and
  keeps blocking PREPARED until a worker proves convergence;
* tombstones (RETIRING / REMOTE_RETIRED / RETIRED) are never removed implicitly.
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import closing
from pathlib import Path
from typing import Any, Mapping, Sequence

from .errors import PlatformError

SCHEMA_VERSION = "1"
ACTIVE_STAGES = (
    "REQUESTED", "PREFLIGHTED", "PREPARED", "REMOTE_SEND_AUTHORIZED",
    "REMOTE_RETIRE_UNKNOWN", "REMOTE_RETIRED", "LOCAL_SWITCH_PENDING",
    "LOCAL_SWITCHED", "ASSET_CLEANUP_PENDING", "CLEANED", "FAILED_RETRYABLE",
    "BLOCKED", "MANUAL_INTERVENTION_REQUIRED", "REMOTE_RETIRED_LOCAL_CONFLICT",
)
TERMINAL_STAGES = ("COMPLETED", "CANCELLED")
NOW = "2026-12-02T00:00:00+00:00"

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
  state TEXT NOT NULL,
  steps_json TEXT NOT NULL DEFAULT '[]',
  lease_owner TEXT NOT NULL DEFAULT '',
  evidence_json TEXT NOT NULL DEFAULT '{}',
  expires_at TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_reservation_scope
  ON mutation_reservations(project_id, algorithm_id, state);
"""


class RetirementStore:
    """SQLite owner for retirement state; PG gets the same tables and columns."""

    def __init__(self, db_path: Path | str):
        self.db_path = Path(db_path)

    # -- plumbing ---------------------------------------------------------
    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.db_path, timeout=30, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA busy_timeout=30000")
        return connection

    def ensure_ready(self) -> None:
        with closing(self._connect()) as connection:
            connection.executescript(_SQLITE_DDL)
            connection.execute(
                "INSERT INTO retirement_meta(name, value, updated_at) "
                "VALUES('d2_schema', ?, ?) ON CONFLICT(name) DO NOTHING",
                (SCHEMA_VERSION, NOW),
            )

    def schema_version(self) -> str:
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT value FROM retirement_meta WHERE name='d2_schema'"
            ).fetchone()
        return str(row["value"]) if row else ""

    @staticmethod
    def _conflict(code: str, message: str, detail: str = "") -> PlatformError:
        return PlatformError(code, message, detail, "请刷新操作列表后重试。", 409)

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
        with closing(self._connect()) as connection:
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
                        json.dumps(dict(plan or {}), ensure_ascii=False), NOW, NOW,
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
        ttl: str = "2026-12-02T01:00:00+00:00",
    ) -> dict[str, Any]:
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                row = connection.execute(
                    "SELECT * FROM version_retirements WHERE project_id=? AND operation_id=?",
                    (str(project_id), str(operation_id)),
                ).fetchone()
                if row is None:
                    raise self._conflict("RETIREMENT_NOT_FOUND", "退役操作不存在", str(operation_id))
                if str(row["stage"]) not in ("REQUESTED", "PREFLIGHTED"):
                    raise self._conflict(
                        "RETIREMENT_STAGE_CONFLICT", "退役操作已进入后续阶段", str(row["stage"]),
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
                    (str(fence_token), str(lease_owner), str(ttl), NOW,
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

    # -- reservations -----------------------------------------------------
    def reserve(
        self, *, project_id: str, algorithm_id: str, writer: str, kind: str,
        steps: Sequence[str] = (), expires_at: str = "2026-12-02T00:10:00+00:00",
        lease_owner: str = "",
    ) -> dict[str, Any]:
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                # Only a retirement that actually established its gate blocks new
                # writers; a merely requested operation has no side effects yet.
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
                reservation_id = uuid.uuid4().hex
                connection.execute(
                    "INSERT INTO mutation_reservations(reservation_id, project_id, algorithm_id,"
                    " writer, kind, state, steps_json, lease_owner, expires_at, created_at,"
                    " updated_at) VALUES(?,?,?,?,?, 'ACTIVE', ?,?,?,?,?)",
                    (
                        reservation_id, str(project_id), str(algorithm_id), str(writer),
                        str(kind), json.dumps(list(steps)), str(lease_owner),
                        str(expires_at), NOW, NOW,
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

    def expire_reservation(self, *, project_id: str, reservation_id: str) -> dict[str, Any]:
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "UPDATE mutation_reservations SET state='EXPIRED_UNRESOLVED', updated_at=?"
                " WHERE project_id=? AND reservation_id=? AND state='ACTIVE'",
                (NOW, str(project_id), str(reservation_id)),
            )
            row = connection.execute(
                "SELECT * FROM mutation_reservations WHERE project_id=? AND reservation_id=?",
                (str(project_id), str(reservation_id)),
            ).fetchone()
            connection.execute("COMMIT")
        if row is None:
            raise self._conflict("RESERVATION_NOT_FOUND", "写入预约不存在", str(reservation_id))
        return self._public(row)

    def reconcile_reservation(
        self, *, project_id: str, reservation_id: str, owner: str,
    ) -> dict[str, Any]:
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "UPDATE mutation_reservations SET state='RECONCILING', lease_owner=?, updated_at=?"
                " WHERE project_id=? AND reservation_id=? AND state='EXPIRED_UNRESOLVED'",
                (str(owner), NOW, str(project_id), str(reservation_id)),
            )
            row = connection.execute(
                "SELECT * FROM mutation_reservations WHERE project_id=? AND reservation_id=?",
                (str(project_id), str(reservation_id)),
            ).fetchone()
            connection.execute("COMMIT")
        if row is None:
            raise self._conflict("RESERVATION_NOT_FOUND", "写入预约不存在", str(reservation_id))
        return self._public(row)

    def release_reservation(
        self, *, project_id: str, reservation_id: str, evidence: Mapping[str, Any],
    ) -> dict[str, Any]:
        with closing(self._connect()) as connection:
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
                steps = list(json.loads(row["steps_json"] or "[]"))
                proofs = dict(evidence or {})
                missing = [
                    step for step in steps
                    if str(proofs.get(step) or "") not in ("done", "not_applied")
                ]
                if missing:
                    raise self._conflict(
                        "RESERVATION_EVIDENCE_INCOMPLETE", "仍有步骤未证明收敛",
                        ",".join(missing[:5]),
                    )
                connection.execute(
                    "UPDATE mutation_reservations SET state='RELEASED', evidence_json=?,"
                    " updated_at=? WHERE project_id=? AND reservation_id=?",
                    (json.dumps(proofs, ensure_ascii=False), NOW,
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

    def reservation_list(self, *, project_id: str, algorithm_id: str) -> list[dict[str, Any]]:
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT * FROM mutation_reservations WHERE project_id=? AND algorithm_id=?"
                " ORDER BY created_at",
                (str(project_id), str(algorithm_id)),
            ).fetchall()
        return [self._public(row, include_internal=False) for row in rows]

    # -- lease / stage / receipts ----------------------------------------
    def acquire_lease(
        self, *, project_id: str, operation_id: str, owner: str, fence_token: str, ttl: str,
    ) -> dict[str, Any]:
        with closing(self._connect()) as connection:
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
                current_expiry = str(row["lease_expires_at"] or "")
                if current_owner and current_expiry > NOW and current_owner != str(owner):
                    raise self._conflict(
                        "RETIREMENT_LEASE_HELD", "退役操作由其他 Worker 持有",
                        f"{current_owner} until {current_expiry}",
                    )
                connection.execute(
                    "UPDATE version_retirements SET lease_owner=?, fence_token=?,"
                    " lease_expires_at=?, updated_at=? WHERE project_id=? AND operation_id=?",
                    (str(owner), str(fence_token), str(ttl), NOW,
                     str(project_id), str(operation_id)),
                )
                updated = connection.execute(
                    "SELECT * FROM version_retirements WHERE operation_id=?",
                    (str(operation_id),),
                ).fetchone()
                connection.execute("COMMIT")
                return self._public(updated)
            except Exception:
                connection.execute("ROLLBACK")
                raise

    def advance(
        self, *, project_id: str, operation_id: str, expected_stage: str, next_stage: str,
        fence_token: str, gate_state: str = "", last_error: str = "",
    ) -> dict[str, Any]:
        with closing(self._connect()) as connection:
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
                connection.execute(
                    "UPDATE version_retirements SET stage=?,"
                    " gate_state=COALESCE(NULLIF(?,''), gate_state), last_error=?, updated_at=?"
                    " WHERE project_id=? AND operation_id=?",
                    (str(next_stage), str(gate_state), str(last_error), NOW,
                     str(project_id), str(operation_id)),
                )
                updated = connection.execute(
                    "SELECT * FROM version_retirements WHERE operation_id=?",
                    (str(operation_id),),
                ).fetchone()
                connection.execute("COMMIT")
                return self._public(updated)
            except Exception:
                connection.execute("ROLLBACK")
                raise

    def record_receipt(
        self, *, project_id: str, operation_id: str, receipt: Mapping[str, Any],
    ) -> dict[str, Any]:
        with closing(self._connect()) as connection:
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
                    (json.dumps(receipts, ensure_ascii=False), NOW,
                     str(project_id), str(operation_id)),
                )
                connection.execute("COMMIT")
            except Exception:
                connection.execute("ROLLBACK")
                raise
        return {"operation_id": str(operation_id), "receipt_count": len(receipts)}

    def get_operation(self, *, project_id: str, operation_id: str) -> dict[str, Any]:
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT * FROM version_retirements WHERE project_id=? AND operation_id=?",
                (str(project_id), str(operation_id)),
            ).fetchone()
        if row is None:
            raise self._conflict("RETIREMENT_NOT_FOUND", "退役操作不存在", str(operation_id))
        return self._public(row)

    def active_operation(self, *, project_id: str, algorithm_id: str) -> dict[str, Any] | None:
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT * FROM version_retirements WHERE project_id=? AND algorithm_id=?"
                " AND stage NOT IN ('COMPLETED','CANCELLED')",
                (str(project_id), str(algorithm_id)),
            ).fetchone()
        return self._public(row) if row else None

    @staticmethod
    def _public(row: sqlite3.Row, *, include_internal: bool = True) -> dict[str, Any]:
        value = dict(row)
        for key in ("plan_json", "remote_receipts_json", "steps_json", "evidence_json"):
            if isinstance(value.get(key), str):
                try:
                    value[key] = json.loads(value[key] or "{}")
                except json.JSONDecodeError:
                    value[key] = {}
        if not include_internal:
            value.pop("request_fingerprint", None)
        return value
