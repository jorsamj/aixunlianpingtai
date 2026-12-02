"""A5 bridge: retirement state inside the algorithm authority database.

The retirement tables share the algorithm SQLite database, so ``PREPARED`` (the
operation row, the mutation gate and the RETIRING tombstone) commits in one
``BEGIN IMMEDIATE`` transaction with the checks on the algorithm row. That is a real
same-database transaction, not two independent databases read then written.

This module owns exactly three things:
* applying the retirement schema to the authority database;
* the per-algorithm ``algorithm_revision`` column (D4 base);
* ``prepare_retirement``: the single place that may establish the gate.
"""
from __future__ import annotations

import re
import sqlite3
from typing import Any, Mapping, Sequence

from .errors import PlatformError
from .version_retirement_schema import ensure_schema
from .version_retirement_store import read_tombstone, upsert_tombstone

_VERSION_NO = re.compile(r"^\d+(?:\.\d+)*$")


def _conflict(code: str, message: str, detail: str = "") -> PlatformError:
    return PlatformError(code, message, detail, "请刷新后重试。", 409)


def validate_retirement_replacement(
    algorithms: Sequence[Mapping[str, Any]], existing_ids: set[str], tombstones: Sequence,
) -> None:
    """Validate the incoming graph against tombstones before replacing catalog rows."""
    if not tombstones:
        return
    retired_algorithms = {row["algorithm_id"] for row in tombstones}
    retired_versions = {row["version_id"] for row in tombstones}
    retired_external_versions = {
        row["external_algo_version_id"] for row in tombstones if row["external_algo_version_id"]
    }
    for algorithm in algorithms:
        algorithm_id = str(algorithm["id"])
        if algorithm_id not in existing_ids and algorithm_id in retired_algorithms:
            raise _conflict("ALGORITHM_IDENTITY_RETIRED", "算法身份已退役，禁止重新创建", algorithm_id)
        current = str(algorithm.get("current_version_id") or "").strip()
        if current in retired_versions:
            raise _conflict("ALGORITHM_VERSION_RETIRED", "算法版本已退役", current)
        for version in algorithm.get("versions") or []:
            if not isinstance(version, Mapping):
                continue
            version_id = str(version.get("id") or "").strip()
            external_ids = {
                str(version.get(key) or "").strip()
                for key in ("external_version_id", "external_algo_version_id")
            }
            if version_id in retired_versions or external_ids & retired_external_versions:
                raise _conflict("ALGORITHM_VERSION_RETIRED", "算法版本已退役", version_id)


def ensure_authority_schema(connection: sqlite3.Connection, *, now: str) -> None:
    """Add the retirement tables and the per-algorithm revision column.

    The caller owns the transaction (the authority store opens one so the base
    schema, the retirement schema and the version marker commit together);
    ``ensure_schema`` joins it. Nothing is marked complete here - the caller
    writes the readiness marker only after this returns and the structures are
    verified.
    """
    ensure_schema(connection, now=now)
    columns = {
        str(row[1])
        for row in connection.execute("PRAGMA table_info(algorithms)").fetchall()
    }
    if "algorithm_revision" not in columns:
        connection.execute(
            "ALTER TABLE algorithms ADD COLUMN algorithm_revision INTEGER NOT NULL DEFAULT 0"
        )
        columns = {
            str(row[1])
            for row in connection.execute("PRAGMA table_info(algorithms)").fetchall()
        }
    if "algorithm_revision" not in columns:
        raise PlatformError(
            "ALGORITHM_AUTHORITY_SCHEMA_INCOMPLETE",
            "算法权威库缺少算法级 revision 列",
            "algorithms.algorithm_revision",
            "请先完成数据库升级，未完成前不允许退役执行。",
            409,
        )


def algorithm_revision(connection: sqlite3.Connection, project_id: str, algorithm_id: str) -> int:
    row = connection.execute(
        "SELECT algorithm_revision FROM algorithms WHERE project_id=? AND id=?",
        (str(project_id), str(algorithm_id)),
    ).fetchone()
    if row is None:
        raise _conflict("ALGORITHM_NOT_FOUND", "算法不存在", str(algorithm_id))
    return int(row[0] or 0)


def bump_algorithm_revision(
    connection: sqlite3.Connection, project_id: str, algorithm_id: str,
) -> int:
    """Called inside the writer's own transaction, right next to the change."""
    connection.execute(
        "UPDATE algorithms SET algorithm_revision = algorithm_revision + 1"
        " WHERE project_id=? AND id=?",
        (str(project_id), str(algorithm_id)),
    )
    return algorithm_revision(connection, project_id, algorithm_id)


def _business_key(row: Mapping[str, Any]) -> tuple[int, ...] | None:
    raw = str(row.get("version_no") or row.get("external_version_no") or "").strip()
    if not _VERSION_NO.match(raw):
        return None
    parts = [int(part) for part in raw.split(".")]
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


def authoritative_previous_version_id(
    versions: Sequence[Mapping[str, Any]], current_version_id: str,
) -> str:
    """The adjacent surviving version below the **persisted** current version.

    The current version is the durable ``algorithms.current_version_id``, never
    "the highest business number in the list": a project whose current pointer is
    V3 may still hold V5 as history, and rolling V3 back must not jump to V5.
    Versions are ordered by their business number, so gaps are legal (V1, V3, V5
    makes V3 the adjacent predecessor of V5). A current pointer that names no
    real row cannot be resolved and is refused instead of guessed.
    """
    parsed: list[tuple[tuple[int, ...], str]] = []
    for row in versions:
        key = _business_key(row)
        if key is None:
            raise _conflict(
                "VERSION_NUMBER_INVALID", "存在无法解析的业务版本号",
                str(row.get("id") or ""),
            )
        parsed.append((key, str(row.get("id") or "")))
    keys = [key for key, _ in parsed]
    if len(set(keys)) != len(keys):
        raise _conflict("VERSION_NUMBER_DUPLICATE", "业务版本号重复，无法判定上一版本", "")
    wanted = str(current_version_id or "")
    if not wanted:
        raise _conflict(
            "ALGORITHM_CURRENT_VERSION_MISSING", "缺少持久化当前版本，无法判定上一版本", "",
        )
    current_key = next((key for key, version_id in parsed if version_id == wanted), None)
    if current_key is None:
        raise _conflict(
            "ALGORITHM_CURRENT_VERSION_MISSING", "持久化当前版本不在版本列表中",
            wanted,
        )
    below = [(key, version_id) for key, version_id in parsed if key < current_key]
    if not below:
        return ""
    return max(below, key=lambda item: item[0])[1]


def require_retirement_target(
    versions: Sequence[Mapping[str, Any]], current: str, action: str,
    retirement_version_id: str, target_version_id: str,
) -> None:
    version_ids = {str(version["id"]) for version in versions}
    if not current or current not in version_ids or retirement_version_id not in version_ids:
        raise _conflict("RETIREMENT_PLAN_STALE", "当前版本或退役版本不存在", retirement_version_id)
    if action in ("delete_version", "delete"):
        if retirement_version_id == current:
            raise _conflict(
                "ALGORITHM_CURRENT_VERSION_DELETE_FORBIDDEN", "不能直接删除当前版本",
                retirement_version_id,
            )
        if target_version_id:
            raise _conflict("RETIREMENT_PLAN_STALE", "历史版本删除不能切换当前版本", target_version_id)
        return
    if action != "rollback":
        raise _conflict("RETIREMENT_ACTION_INVALID", "退役动作非法", action)
    if retirement_version_id != current:
        raise _conflict("RETIREMENT_PLAN_STALE", "预检计划退役的不是当前版本", retirement_version_id)
    previous = authoritative_previous_version_id(versions, current)
    if not previous:
        raise _conflict("NO_PREVIOUS_VERSION", "没有可回退的上一相邻版本", current)
    if target_version_id != previous:
        raise _conflict(
            "CROSS_VERSION_ROLLBACK_FORBIDDEN", "只允许回退到上一相邻存续版本",
            f"target={target_version_id}; allowed={previous}",
        )


def retirement_tombstone(
    connection: sqlite3.Connection, *, project_id: str, algorithm_id: str, version_id: str,
) -> dict[str, Any] | None:
    """Permanent retirement evidence for one stable version identity."""
    return read_tombstone(
        connection,
        project_id=project_id,
        algorithm_id=algorithm_id,
        version_id=version_id,
    )


def is_version_retired(
    connection: sqlite3.Connection, *, project_id: str, algorithm_id: str, version_id: str,
) -> bool:
    return retirement_tombstone(
        connection,
        project_id=project_id,
        algorithm_id=algorithm_id,
        version_id=version_id,
    ) is not None


def prepare_retirement(
    connection: sqlite3.Connection,
    *,
    project_id: str,
    algorithm_id: str,
    operation_id: str,
    expected_current_version_id: str,
    expected_algorithm_revision: int,
    lease_owner: str,
    fence_token: str,
    lease_expires_at: str,
    now: str,
) -> dict[str, Any]:
    """PREPARED inside the authority transaction; the caller owns the transaction."""
    algorithm = connection.execute(
        "SELECT current_version_id, algorithm_revision FROM algorithms"
        " WHERE project_id=? AND id=?",
        (str(project_id), str(algorithm_id)),
    ).fetchone()
    if algorithm is None:
        raise _conflict("ALGORITHM_NOT_FOUND", "算法不存在", str(algorithm_id))
    persisted_current = str(algorithm[0] or "")
    if persisted_current != str(expected_current_version_id or ""):
        raise _conflict(
            "ALGORITHM_VERSION_CONFLICT", "持久化当前版本与请求不一致",
            f"persisted={persisted_current or '<none>'}; expected={expected_current_version_id or '<none>'}",
        )
    persisted_revision = int(algorithm[1] or 0)
    if persisted_revision != int(expected_algorithm_revision):
        raise _conflict(
            "ALGORITHM_REVISION_CONFLICT", "算法已发生变化",
            f"persisted={persisted_revision}; expected={expected_algorithm_revision}",
        )

    operation_row = connection.execute(
        "SELECT * FROM version_retirements WHERE project_id=? AND operation_id=?",
        (str(project_id), str(operation_id)),
    ).fetchone()
    if operation_row is None:
        raise _conflict("RETIREMENT_NOT_FOUND", "退役操作不存在", str(operation_id))
    names = [description[0] for description in connection.execute(
        "SELECT * FROM version_retirements WHERE 1=0").description]
    operation = dict(zip(names, operation_row))
    if str(operation["algorithm_id"]) != str(algorithm_id):
        raise _conflict("RETIREMENT_SCOPE_MISMATCH", "操作不属于该算法", str(algorithm_id))
    if str(operation["stage"]) != "PREFLIGHTED":
        raise _conflict("RETIREMENT_STAGE_CONFLICT", "只有通过预检的操作可以进入退役",
                        str(operation["stage"]))
    if str(operation["expected_current_version_id"] or "") not in ("", persisted_current):
        raise _conflict("RETIREMENT_PLAN_STALE", "预检计划的当前版本已过期",
                        str(operation["expected_current_version_id"]))
    if int(operation["expected_algorithm_revision"] or 0) != persisted_revision:
        raise _conflict(
            "RETIREMENT_PLAN_STALE", "预检计划的算法版本已过期",
            f"plan={operation['expected_algorithm_revision']}; actual={persisted_revision}",
        )

    other = connection.execute(
        "SELECT operation_id FROM version_retirements WHERE project_id=? AND algorithm_id=?"
        " AND stage NOT IN ('COMPLETED','CANCELLED') AND operation_id!=?",
        (str(project_id), str(algorithm_id), str(operation_id)),
    ).fetchone()
    if other is not None:
        raise _conflict("RETIREMENT_ALREADY_IN_PROGRESS", "存在冲突的退役操作",
                        str(other[0]))

    blocking = connection.execute(
        "SELECT reservation_id, state FROM mutation_reservations"
        " WHERE project_id=? AND algorithm_id=? AND state!='RELEASED' LIMIT 1",
        (str(project_id), str(algorithm_id)),
    ).fetchone()
    if blocking is not None:
        raise _conflict("MUTATION_RESERVATION_ACTIVE", "存在未收敛的写入预约",
                        f"{blocking[0]}:{blocking[1]}")

    version_cursor = connection.execute(
        "SELECT id, version_no FROM algorithm_versions WHERE algorithm_id=?",
        (str(algorithm_id),),
    )
    version_names = [description[0] for description in version_cursor.description]
    versions = [dict(zip(version_names, row)) for row in version_cursor.fetchall()]
    require_retirement_target(
        versions, persisted_current, str(operation["action"]),
        str(operation["retirement_version_id"]), str(operation["target_version_id"] or ""),
    )

    connection.execute(
        "UPDATE version_retirements SET stage='PREPARED', gate_state='RETIRING',"
        " fence_token=?, lease_owner=?, lease_expires_at=?, updated_at=?"
        " WHERE project_id=? AND operation_id=?",
        (str(fence_token), str(lease_owner), str(lease_expires_at), str(now),
         str(project_id), str(operation_id)),
    )
    external = connection.execute(
        "SELECT COALESCE(NULLIF(TRIM(json_extract(payload_json, '$.external_version_id')), ''),"
        " external_algo_version_id) FROM algorithm_versions"
        " WHERE algorithm_id=? AND id=?",
        (str(algorithm_id), str(operation["retirement_version_id"])),
    ).fetchone()
    # The RETIRING tombstone commits with the gate and the operation row: a
    # crash can never leave a gate without the permanent evidence behind it.
    upsert_tombstone(
        connection,
        project_id=str(project_id),
        algorithm_id=str(algorithm_id),
        version_id=str(operation["retirement_version_id"]),
        state="RETIRING",
        operation_id=str(operation_id),
        now=str(now),
        external_algo_version_id=str((external[0] if external else "") or ""),
    )
    cursor = connection.execute(
        "SELECT * FROM version_retirements WHERE operation_id=?", (str(operation_id),),
    )
    names = [description[0] for description in cursor.description]
    updated = cursor.fetchone()
    return dict(zip(names, updated))
