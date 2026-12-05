"""Authoritative service-node registry and authenticated Agent heartbeat contract.

The control plane owns desired node state. Agents only report observed resource
and runtime truth here; scheduling remains with the existing durable runtime so
this layer does not create a second scheduler or weaken task lease/fencing.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import socket
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from typing import Any, Mapping
from urllib.parse import urlsplit

from .task_runtime import WorkerInstanceService
from .task_runtime.models import utc_now


SUPPORTED_NODE_CAPABILITIES = (
    "training",
    "material-import",
    "cleaning",
    "annotation",
    "video",
    "conversion",
    "conversion.rknn",
    "deployment-test",
    "deployment-test.rknn",
    "model-upload",
    "execution-slots:2",
)
HEARTBEAT_TTL_SECONDS = 45
_NODE_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS service_nodes (
    node_id TEXT PRIMARY KEY,
    display_name TEXT NOT NULL,
    connection_mode TEXT NOT NULL CHECK(connection_mode IN ('local','agent')),
    placement TEXT NOT NULL DEFAULT 'unclassified' CHECK(placement IN ('center','edge','unclassified')),
    agent_url TEXT NOT NULL DEFAULT '',
    enabled INTEGER NOT NULL DEFAULT 1,
    allowed_capabilities TEXT NOT NULL DEFAULT '[]',
    token_hash TEXT NOT NULL,
    token_version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    last_heartbeat_at TEXT,
    hostname TEXT NOT NULL DEFAULT '',
    os_name TEXT NOT NULL DEFAULT '',
    os_version TEXT NOT NULL DEFAULT '',
    architecture TEXT NOT NULL DEFAULT '',
    agent_version TEXT NOT NULL DEFAULT '',
    build_id TEXT NOT NULL DEFAULT '',
    reported_capabilities TEXT NOT NULL DEFAULT '[]',
    resource_json TEXT NOT NULL DEFAULT '{}',
    runtime_json TEXT NOT NULL DEFAULT '{}',
    process_json TEXT NOT NULL DEFAULT '{}',
    active_tasks_json TEXT NOT NULL DEFAULT '[]',
    last_error TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_service_nodes_enabled_heartbeat
    ON service_nodes(enabled,last_heartbeat_at);
"""


class ServiceNodeError(RuntimeError):
    def __init__(self, code: str, message: str, status_code: int = 400):
        self.code = str(code)
        self.status_code = int(status_code)
        super().__init__(str(message))


def _text(value: object, *, field: str, limit: int, required: bool = False) -> str:
    result = str(value or "").strip()
    if required and not result:
        raise ServiceNodeError("NODE_FIELD_REQUIRED", f"{field} is required", 422)
    if len(result) > limit:
        raise ServiceNodeError("NODE_FIELD_TOO_LONG", f"{field} exceeds {limit} characters", 422)
    return result


def _node_id(value: object) -> str:
    result = _text(value, field="node_id", limit=128, required=True)
    if not _NODE_ID_PATTERN.fullmatch(result):
        raise ServiceNodeError(
            "INVALID_NODE_ID",
            "node_id must use letters, digits, '.', '_', ':', or '-'",
            422,
        )
    return result


def _capabilities(value: object) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, (list, tuple, set, frozenset)):
        raise ServiceNodeError("INVALID_NODE_CAPABILITIES", "capabilities must be an array", 422)
    result = tuple(sorted({str(item or "").strip().lower() for item in value if str(item or "").strip()}))
    unknown = sorted(set(result) - set(SUPPORTED_NODE_CAPABILITIES))
    if unknown:
        raise ServiceNodeError(
            "UNSUPPORTED_NODE_CAPABILITY",
            "unsupported node capabilities: " + ", ".join(unknown),
            422,
        )
    return result


def _mapping(value: object, *, field: str, max_bytes: int = 131072) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise ServiceNodeError("INVALID_NODE_HEARTBEAT", f"{field} must be an object", 422)
    result = dict(value)
    encoded = json.dumps(result, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    if len(encoded) > max_bytes:
        raise ServiceNodeError("INVALID_NODE_HEARTBEAT", f"{field} exceeds {max_bytes} bytes", 422)
    return result


def _task_ids(value: object) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > 256:
        raise ServiceNodeError("INVALID_NODE_HEARTBEAT", "active_tasks must be an array of at most 256 items", 422)
    return [_text(item, field="active_tasks", limit=160, required=True) for item in value]


def _dump(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _load(value: object, fallback):
    try:
        return json.loads(str(value or ""))
    except (TypeError, ValueError):
        return fallback


def _time(value: object) -> datetime | None:
    if not value:
        return None
    try:
        result = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if result.tzinfo is None:
        result = result.replace(tzinfo=timezone.utc)
    return result.astimezone(timezone.utc)


def _token_hash(node_id: str, token: str) -> str:
    return hashlib.sha256(f"service-node:v1:{node_id}:{token}".encode()).hexdigest()


def _new_token(node_id: str) -> tuple[str, str]:
    token = secrets.token_urlsafe(32)
    return token, _token_hash(node_id, token)


def verify_service_node_token(node_id: str, token: str, expected_hash: str) -> bool:
    """Compare one Agent token against an already-read authoritative hash."""
    key = _node_id(node_id)
    supplied = _text(token, field="agent_token", limit=512, required=True)
    return hmac.compare_digest(str(expected_hash or ""), _token_hash(key, supplied))


def probe_service_node_address(
    agent_url: object,
    *,
    timeout_seconds: float = 2.0,
    connector=None,
) -> dict[str, Any]:
    """Probe configured Agent address reachability without conflating it with heartbeat truth."""
    raw = _text(agent_url, field="agent_url", limit=1000)
    if not raw:
        return {
            "tested": False,
            "reachable": None,
            "target": "",
            "error": "未配置 Agent 地址，无法测试网络可达性",
        }
    candidate = raw if "://" in raw else f"http://{raw}"
    try:
        parsed = urlsplit(candidate)
        scheme = str(parsed.scheme or "").lower()
        if scheme not in {"http", "https", "ws", "wss", "tcp"}:
            raise ValueError("Agent 地址仅支持 http/https/ws/wss/tcp")
        host = str(parsed.hostname or "").strip()
        if not host:
            raise ValueError("Agent 地址缺少主机名")
        port = parsed.port
        if port is None:
            if scheme in {"https", "wss"}:
                port = 443
            elif scheme in {"http", "ws"}:
                port = 80
            else:
                raise ValueError("tcp Agent 地址必须明确端口")
    except ValueError as error:
        return {
            "tested": False,
            "reachable": None,
            "target": raw,
            "error": str(error),
        }

    timeout = max(0.2, min(float(timeout_seconds or 2.0), 10.0))
    connect = connector or socket.create_connection
    target = f"{host}:{port}"
    connection = None
    try:
        connection = connect((host, int(port)), timeout=timeout)
    except (OSError, TimeoutError) as error:
        return {
            "tested": True,
            "reachable": False,
            "target": target,
            "error": str(error) or error.__class__.__name__,
        }
    finally:
        if connection is not None:
            try:
                connection.close()
            except Exception:
                pass
    return {
        "tested": True,
        "reachable": True,
        "target": target,
        "error": "",
    }


class ServiceNodeRepository:
    def __init__(self, task_repository, *, heartbeat_ttl_seconds: int = HEARTBEAT_TTL_SECONDS):
        self.task_repository = task_repository
        self.heartbeat_ttl_seconds = max(10, int(heartbeat_ttl_seconds))
        with closing(self.task_repository._connect()) as database:
            database.executescript(_SCHEMA)
            # Placement is a physical topology choice, never an inference from
            # local/agent connection mode. Existing rows remain unclassified.
            columns = {str(column["name"]) for column in database.execute("PRAGMA table_info(service_nodes)")}
            if "placement" not in columns:
                database.execute(
                    "ALTER TABLE service_nodes ADD COLUMN placement TEXT NOT NULL DEFAULT 'unclassified'"
                )
                database.commit()

    def _row(self, node_id: str):
        with closing(self.task_repository._connect()) as database:
            return database.execute(
                "SELECT * FROM service_nodes WHERE node_id=?", (_node_id(node_id),)
            ).fetchone()

    def _require_row(self, node_id: str):
        row = self._row(node_id)
        if row is None:
            raise ServiceNodeError("SERVICE_NODE_NOT_FOUND", "service node not found", 404)
        return row

    def _runtime_projection(self, now: datetime | None = None):
        workers = WorkerInstanceService(self.task_repository).list_runtime(
            now=now or datetime.now(timezone.utc)
        )
        workers_by_node: dict[str, list[dict[str, Any]]] = {}
        worker_to_node: dict[str, str] = {}
        for worker in workers:
            node_id = str(worker.get("node_id") or "")
            worker_id = str(worker.get("worker_id") or "")
            if not node_id or not worker_id:
                continue
            workers_by_node.setdefault(node_id, []).append(worker)
            worker_to_node[worker_id] = node_id

        tasks_by_node: dict[str, list[dict[str, Any]]] = {}
        if worker_to_node:
            with closing(self.task_repository._connect()) as database:
                rows = database.execute(
                    """
                    SELECT task_id,kind,status,stage,progress,worker_id,lease_expires_at
                      FROM tasks
                     WHERE status IN ('RUNNING','CANCEL_REQUESTED') AND worker_id IS NOT NULL
                     ORDER BY updated_at ASC, task_id ASC
                    """
                ).fetchall()
            for row in rows:
                node_id = worker_to_node.get(str(row["worker_id"] or ""))
                if node_id is None:
                    continue
                tasks_by_node.setdefault(node_id, []).append({
                    "task_id": str(row["task_id"]),
                    "kind": str(row["kind"]),
                    "status": str(row["status"]),
                    "stage": str(row["stage"]),
                    "progress": float(row["progress"] or 0.0),
                    "worker_id": str(row["worker_id"]),
                    "lease_expires_at": row["lease_expires_at"],
                })
        return workers_by_node, tasks_by_node

    def _public_row(self, row, *, now: datetime, workers=None, durable_tasks=None) -> dict[str, Any]:
        heartbeat = _time(row["last_heartbeat_at"])
        age = None if heartbeat is None else max(0.0, (now - heartbeat).total_seconds())
        reachable = age is not None and age <= self.heartbeat_ttl_seconds
        enabled = bool(row["enabled"])
        status = (
            "DISABLED" if not enabled else
            "UNKNOWN" if heartbeat is None and row["last_heartbeat_at"] else
            "NEVER_CONNECTED" if heartbeat is None else
            "ONLINE" if reachable else
            "OFFLINE"
        )
        allowed = tuple(_load(row["allowed_capabilities"], []))
        reported = tuple(_load(row["reported_capabilities"], []))
        effective = sorted(set(allowed) & set(reported)) if enabled and reachable else []
        return {
            "node_id": str(row["node_id"]),
            "display_name": str(row["display_name"]),
            "connection_mode": str(row["connection_mode"]),
            "placement": str(row["placement"] or "unclassified"),
            "agent_url": str(row["agent_url"]),
            "enabled": enabled,
            "status": status,
            "online": bool(enabled and reachable),
            "reachable": bool(reachable),
            "heartbeat_age_seconds": age,
            "heartbeat_ttl_seconds": self.heartbeat_ttl_seconds,
            "allowed_capabilities": list(allowed),
            "reported_capabilities": list(reported),
            "effective_capabilities": effective,
            "token_version": int(row["token_version"]),
            "created_at": str(row["created_at"]),
            "updated_at": str(row["updated_at"]),
            "last_heartbeat_at": row["last_heartbeat_at"],
            "hostname": str(row["hostname"]),
            "os_name": str(row["os_name"]),
            "os_version": str(row["os_version"]),
            "architecture": str(row["architecture"]),
            "agent_version": str(row["agent_version"]),
            "build_id": str(row["build_id"]),
            "resources": _load(row["resource_json"], {}),
            "runtime": _load(row["runtime_json"], {}),
            "process": _load(row["process_json"], {}),
            "reported_active_tasks": _load(row["active_tasks_json"], []),
            "last_error": str(row["last_error"] or ""),
            "workers": list(workers or []),
            "durable_tasks": list(durable_tasks or []),
        }

    def list_public(self, *, now: datetime | None = None) -> list[dict[str, Any]]:
        current = now or datetime.now(timezone.utc)
        with closing(self.task_repository._connect()) as database:
            rows = database.execute(
                "SELECT * FROM service_nodes ORDER BY display_name COLLATE NOCASE,node_id"
            ).fetchall()
        workers, tasks = self._runtime_projection(current)
        return [
            self._public_row(
                row,
                now=current,
                workers=workers.get(str(row["node_id"]), []),
                durable_tasks=tasks.get(str(row["node_id"]), []),
            )
            for row in rows
        ]

    def get_execution_admission(self, node_id: str, *, now: datetime | None = None) -> dict[str, Any]:
        """Authenticated executor admission without unrelated Worker/task scans.

        Capability, enablement and heartbeat truth come from the same canonical
        service_nodes row as get_public. Worker projections are only needed
        when rendering the node-management view, not on every Agent poll.
        """
        current = now or datetime.now(timezone.utc)
        return self._public_row(self._require_row(node_id), now=current)

    def get_public(self, node_id: str, *, now: datetime | None = None) -> dict[str, Any]:
        current = now or datetime.now(timezone.utc)
        row = self._require_row(node_id)
        workers, tasks = self._runtime_projection(current)
        key = str(row["node_id"])
        return self._public_row(
            row,
            now=current,
            workers=workers.get(key, []),
            durable_tasks=tasks.get(key, []),
        )

    def connectivity_snapshot(self, node_id: str, *, now: datetime | None = None) -> dict[str, Any]:
        """Test configured address reachability and report Agent heartbeat as separate truth."""
        node = self.get_public(node_id, now=now)
        status = str(node.get("status") or "")
        heartbeat_online = bool(node.get("enabled") and node.get("reachable") and node.get("online"))
        network = probe_service_node_address(node.get("agent_url"))
        if network.get("reachable") is True:
            network_message = "Agent 地址网络可达"
        elif network.get("reachable") is False:
            network_message = "Agent 地址网络不可达"
        else:
            network_message = str(network.get("error") or "未配置 Agent 地址，无法测试网络可达性")
        if heartbeat_online:
            heartbeat_message = "Agent 心跳正常"
        elif status == "DISABLED":
            heartbeat_message = "服务节点已停用"
        elif status == "NEVER_CONNECTED":
            heartbeat_message = "尚未建立过心跳连接"
        elif status == "OFFLINE":
            heartbeat_message = "Agent 心跳已超时"
        else:
            heartbeat_message = "Agent 心跳状态未知"
        return {
            "node_id": str(node.get("node_id") or ""),
            "connected": heartbeat_online,
            "network_tested": bool(network.get("tested")),
            "network_reachable": network.get("reachable"),
            "network_target": str(network.get("target") or ""),
            "network_error": str(network.get("error") or ""),
            "authentication_status": "NOT_CHECKED",
            "heartbeat_online": heartbeat_online,
            "heartbeat_status": status,
            "status": status,
            "heartbeat_age_seconds": node.get("heartbeat_age_seconds"),
            "heartbeat_ttl_seconds": node.get("heartbeat_ttl_seconds"),
            "checked_at": utc_now(),
            "message": heartbeat_message,
            "heartbeat_message": heartbeat_message,
        }

    def create(self, payload: Mapping[str, Any]) -> tuple[dict[str, Any], str]:
        body = dict(payload or {})
        node_id = _node_id(body.get("node_id"))
        name = _text(body.get("display_name") or node_id, field="display_name", limit=120, required=True)
        mode = _text(body.get("connection_mode") or "agent", field="connection_mode", limit=16, required=True).lower()
        if mode not in {"local", "agent"}:
            raise ServiceNodeError("INVALID_CONNECTION_MODE", "connection_mode must be local or agent", 422)
        placement = str(body.get("placement") or "unclassified").strip().lower()
        if placement not in {"center", "edge", "unclassified"}:
            raise ServiceNodeError("INVALID_NODE_PLACEMENT", "placement must be center/edge/unclassified", 422)
        token, token_hash = _new_token(node_id)
        now = utc_now()
        try:
            with closing(self.task_repository._connect()) as database:
                database.execute("BEGIN IMMEDIATE")
                database.execute(
                    """
                    INSERT INTO service_nodes
                        (node_id,display_name,connection_mode,placement,agent_url,enabled,allowed_capabilities,
                         token_hash,token_version,created_at,updated_at)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        node_id,
                        name,
                        mode,
                        placement,
                        _text(body.get("agent_url"), field="agent_url", limit=1000),
                        int(bool(body.get("enabled", True))),
                        _dump(_capabilities(body.get("allowed_capabilities"))),
                        token_hash,
                        1,
                        now,
                        now,
                    ),
                )
                database.commit()
        except sqlite3.IntegrityError as error:
            raise ServiceNodeError("SERVICE_NODE_EXISTS", "service node already exists", 409) from error
        return self.get_public(node_id), token

    def update(self, node_id: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        key = _node_id(node_id)
        self._require_row(key)
        body = dict(payload or {})
        updates: list[str] = []
        values: list[object] = []
        if "display_name" in body:
            updates.append("display_name=?")
            values.append(_text(body.get("display_name"), field="display_name", limit=120, required=True))
        if "connection_mode" in body:
            mode = _text(body.get("connection_mode"), field="connection_mode", limit=16, required=True).lower()
            if mode not in {"local", "agent"}:
                raise ServiceNodeError("INVALID_CONNECTION_MODE", "connection_mode must be local or agent", 422)
            updates.append("connection_mode=?")
            values.append(mode)
        if "placement" in body:
            placement = str(body.get("placement") or "unclassified").strip().lower()
            if placement not in {"center", "edge", "unclassified"}:
                raise ServiceNodeError("INVALID_NODE_PLACEMENT", "placement must be center/edge/unclassified", 422)
            updates.append("placement=?")
            values.append(placement)
        if "agent_url" in body:
            updates.append("agent_url=?")
            values.append(_text(body.get("agent_url"), field="agent_url", limit=1000))
        if "enabled" in body:
            updates.append("enabled=?")
            values.append(int(bool(body.get("enabled"))))
        if "allowed_capabilities" in body:
            updates.append("allowed_capabilities=?")
            values.append(_dump(_capabilities(body.get("allowed_capabilities"))))
        if not updates:
            return self.get_public(key)
        updates.append("updated_at=?")
        values.extend([utc_now(), key])
        with closing(self.task_repository._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            database.execute(f"UPDATE service_nodes SET {','.join(updates)} WHERE node_id=?", values)
            database.commit()
        return self.get_public(key)

    def rotate_token(self, node_id: str) -> tuple[dict[str, Any], str]:
        key = _node_id(node_id)
        row = self._require_row(key)
        token, token_hash = _new_token(key)
        with closing(self.task_repository._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            database.execute(
                "UPDATE service_nodes SET token_hash=?,token_version=?,updated_at=? WHERE node_id=?",
                (token_hash, int(row["token_version"]) + 1, utc_now(), key),
            )
            database.commit()
        return self.get_public(key), token

    def authenticate(self, node_id: str, token: str) -> None:
        """Verify one Agent token without exposing the persisted token hash."""
        key = _node_id(node_id)
        row = self._require_row(key)
        if not verify_service_node_token(key, token, str(row["token_hash"])):
            raise ServiceNodeError("INVALID_NODE_TOKEN", "invalid service node token", 401)

    def heartbeat(self, node_id: str, token: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        key = _node_id(node_id)
        self.authenticate(key, token)
        body = dict(payload or {})
        now = utc_now()
        values = (
            now,
            now,
            _text(body.get("hostname"), field="hostname", limit=255),
            _text(body.get("os_name"), field="os_name", limit=120),
            _text(body.get("os_version"), field="os_version", limit=255),
            _text(body.get("architecture"), field="architecture", limit=120),
            _text(body.get("agent_version"), field="agent_version", limit=120),
            _text(body.get("build_id"), field="build_id", limit=255),
            _dump(_capabilities(body.get("reported_capabilities"))),
            _dump(_mapping(body.get("resources"), field="resources")),
            _dump(_mapping(body.get("runtime"), field="runtime")),
            _dump(_mapping(body.get("process"), field="process")),
            _dump(_task_ids(body.get("active_tasks"))),
            _text(body.get("last_error"), field="last_error", limit=4000),
            key,
        )
        with closing(self.task_repository._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            database.execute(
                """
                UPDATE service_nodes
                   SET last_heartbeat_at=?,updated_at=?,hostname=?,os_name=?,os_version=?,architecture=?,
                       agent_version=?,build_id=?,reported_capabilities=?,resource_json=?,runtime_json=?,
                       process_json=?,active_tasks_json=?,last_error=?
                 WHERE node_id=?
                """,
                values,
            )
            database.commit()
        return self.get_public(key)

    def delete(self, node_id: str) -> None:
        key = _node_id(node_id)
        self._require_row(key)
        now = utc_now()
        with closing(self.task_repository._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            live_workers = int(database.execute(
                "SELECT COUNT(*) FROM worker_instances WHERE node_id=? AND expires_at>?",
                (key, now),
            ).fetchone()[0])
            active_tasks = int(database.execute(
                """
                SELECT COUNT(*) FROM tasks
                 WHERE status IN ('RUNNING','CANCEL_REQUESTED')
                   AND worker_id IN (SELECT worker_id FROM worker_instances WHERE node_id=?)
                """,
                (key,),
            ).fetchone()[0])
            if live_workers or active_tasks:
                database.rollback()
                raise ServiceNodeError(
                    "SERVICE_NODE_BUSY",
                    "disable the node and wait for active workers/tasks to stop before deleting it",
                    409,
                )
            database.execute("DELETE FROM service_nodes WHERE node_id=?", (key,))
            database.commit()


def _bearer(value: object) -> str:
    raw = str(value or "").strip()
    if not raw.lower().startswith("bearer ") or not raw[7:].strip():
        raise ServiceNodeError("NODE_TOKEN_REQUIRED", "Bearer service node token is required", 401)
    return raw[7:].strip()


def service_node_router(task_repository):
    from fastapi import APIRouter, Body, Header, HTTPException

    router = APIRouter(prefix="/api/v63/service-nodes")

    def registry() -> ServiceNodeRepository:
        return ServiceNodeRepository(task_repository())

    def invoke(function, *args):
        try:
            return function(*args)
        except ServiceNodeError as error:
            raise HTTPException(
                status_code=error.status_code,
                detail={"code": error.code, "message": str(error)},
            ) from error

    @router.get("/capabilities")
    def capabilities():
        return {"items": list(SUPPORTED_NODE_CAPABILITIES)}

    @router.get("")
    def list_nodes():
        return {"items": registry().list_public(), "supported_capabilities": list(SUPPORTED_NODE_CAPABILITIES)}

    @router.post("", status_code=201)
    def create_node(payload: dict = Body(...)):
        node, token = invoke(registry().create, payload)
        return {"node": node, "agent_token": token, "token_version": node["token_version"]}

    # The control host is observed, never silently registered as a training Agent.
    # Reuse the existing Agent sampler with bounded, read-only cache.
    controller_cache: dict[str, Any] = {"expires": 0.0, "snapshot": None}

    @router.get("/controller-snapshot")
    def controller_snapshot():
        import os
        import time
        from .node_agent_runtime import collect_local_snapshot

        now = time.monotonic()
        if controller_cache["snapshot"] is not None and now < controller_cache["expires"]:
            return controller_cache["snapshot"]
        host = collect_local_snapshot(
            data_dir=os.environ.get("MC_DATA_DIR") or os.environ.get("DATA_DIR") or None,
            runtime_probe={"source": "controller"},
        )
        result = {
            "name": "控制端（本机）",
            "sampled_at": host["sampled_at"],
            "resources": host["resources"],
            "scheduler_admission": "not_evaluated",
        }
        controller_cache.update(snapshot=result, expires=time.monotonic() + 30)
        return result

    @router.get("/{node_id}")
    def get_node(node_id: str):
        return invoke(registry().get_public, node_id)

    @router.patch("/{node_id}")
    def update_node(node_id: str, payload: dict = Body(...)):
        return invoke(registry().update, node_id, payload)

    @router.post("/{node_id}/connectivity-test")
    def test_node_connectivity(node_id: str):
        return {"ok": True, **invoke(registry().connectivity_snapshot, node_id)}


    @router.delete("/{node_id}")
    def delete_node(node_id: str):
        invoke(registry().delete, node_id)
        return {"ok": True, "node_id": node_id}

    @router.post("/{node_id}/rotate-token")
    def rotate_node_token(node_id: str):
        node, token = invoke(registry().rotate_token, node_id)
        return {"node": node, "agent_token": token, "token_version": node["token_version"]}

    @router.post("/{node_id}/heartbeat")
    def heartbeat(
        node_id: str,
        payload: dict = Body(...),
        authorization: str | None = Header(default=None),
    ):
        try:
            token = _bearer(authorization)
        except ServiceNodeError as error:
            raise HTTPException(
                status_code=error.status_code,
                detail={"code": error.code, "message": str(error)},
            ) from error
        node = invoke(registry().heartbeat, node_id, token, payload)
        return {
            "ok": True,
            "node": node,
            "desired": {
                "enabled": node["enabled"],
                "allowed_capabilities": node["allowed_capabilities"],
            },
        }

    return router


__all__ = [
    "HEARTBEAT_TTL_SECONDS",
    "SUPPORTED_NODE_CAPABILITIES",
    "ServiceNodeError",
    "ServiceNodeRepository",
    "service_node_router",
    "verify_service_node_token",
    "probe_service_node_address",
]
