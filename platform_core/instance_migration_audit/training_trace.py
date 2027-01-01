"""Read-only forward/reverse training/material trace commands.

All scope discovery uses the same read-only SQLite helpers and exact project
scope; trace results include only objects related to the requested target.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Iterable, Mapping

from .contracts import AuditResult, finding
from .inventory import run_inventory_or_preflight
from .io import (
    AuditError,
    list_dir_bounded,
    open_readonly_sqlite,
    read_json_if_exists,
    require_root,
    safe_join,
    sqlite_table_columns,
    sqlite_table_exists,
)
from .model_trace import parse_material_selector, parse_model_version_selector

_PROJECT_RE = re.compile(r"^[A-Za-z0-9_-]{1,96}$")
_SENTINEL = "__trace_no_match__"
_FROZEN_ROLES = ("train", "validation", "test")
_MATERIAL_EVIDENCE_TASK_SCAN_BUDGET = 2000
_MODEL_FROZEN_TASK_SCAN_BUDGET = 2000
_FROZEN_SNAPSHOT_CACHE_LIMIT = 16


def _remember_bounded(cache: dict[Any, Any], key: Any, value: Any, *, limit: int) -> None:
    if key not in cache and len(cache) >= limit:
        cache.pop(next(iter(cache)))
    cache[key] = value


def _read_task_payload_freeze(root: Path, task_id: str, payload_ref: str) -> dict[str, Any]:
    result: dict[str, Any] = {
        "payload": {}, "payload_error": "", "freeze": None, "freeze_error": "",
        "freeze_ref": "input-freeze.json", "freeze_ref_declared": False, "declared_snapshot": "",
    }
    try:
        artifacts_root = safe_join(root / "task_runtime" / "artifacts", task_id)
    except AuditError as error:
        result["payload_error"] = error.code
        result["freeze_error"] = error.code
        return result
    if payload_ref:
        try:
            payload_path = safe_join(artifacts_root, payload_ref)
        except AuditError as error:
            result["payload_error"] = error.code
            payload_path = None
        if payload_path is not None:
            value, error = read_json_if_exists(payload_path, root)
            if error:
                result["payload_error"] = error
            elif isinstance(value, Mapping):
                result["payload"] = dict(value)
                result["declared_snapshot"] = str(value.get("snapshot_id") or "")
                freeze_ref = str(value.get("input_freeze_ref") or "").strip()
                result["freeze_ref_declared"] = bool(freeze_ref)
                result["freeze_ref"] = freeze_ref or "input-freeze.json"
            else:
                result["payload_error"] = "NOT_OBJECT"
    else:
        result["payload_error"] = "PAYLOAD_REF_MISSING"
    try:
        freeze_path = safe_join(artifacts_root, result["freeze_ref"])
    except AuditError as error:
        result["freeze_error"] = error.code
        freeze_path = None
    if freeze_path is not None:
        value, error = read_json_if_exists(freeze_path, root)
        if error:
            result["freeze_error"] = error
        elif isinstance(value, Mapping):
            result["freeze"] = dict(value)
        else:
            result["freeze_error"] = "NOT_OBJECT"
    return result


def _trusted_snapshot_members(root: Path, project_dir: Path, snapshot_id: str) -> dict[str, Any]:
    result: dict[str, Any] = {"status": "MISSING_ID", "members": {}, "error": ""}
    if not str(snapshot_id or "").strip():
        return result
    try:
        snapshot_path = safe_join(project_dir / "snapshots", f"{snapshot_id}.json")
    except AuditError as error:
        result["status"] = "PATH_UNSAFE"
        result["error"] = error.code
        return result
    if not snapshot_path.is_file():
        result["status"] = "MISSING"
        return result
    value, error = read_json_if_exists(snapshot_path, root)
    if error or not isinstance(value, Mapping):
        result["status"] = "UNREADABLE"
        result["error"] = error or "NOT_OBJECT"
        return result
    try:
        from ..snapshots import snapshot_content_matches_identity
        identity_ok = bool(snapshot_content_matches_identity(value, snapshot_id))
    except Exception:
        identity_ok = False
    if not identity_ok:
        result["status"] = "IDENTITY_MISMATCH"
        return result
    members: dict[str, list[dict[str, str]]] = {}
    images = value.get("images") if isinstance(value.get("images"), list) else []
    for item in images:
        if not isinstance(item, Mapping):
            continue
        image_id = str(item.get("image_id") or item.get("id") or "")
        role = str(item.get("role") or "")
        if not image_id or role not in _FROZEN_ROLES:
            continue
        members.setdefault(image_id, []).append({
            "role": role,
            "annotation_hash": str(item.get("annotation_hash") or "").strip(),
        })
    result["status"] = "OK"
    result["members"] = members
    return result


def _task_usage_stage_reached(root: Path, task_id: str, task_info: Mapping[str, Any],
                              payload: Mapping[str, Any]) -> bool:
    status = str(task_info.get("status") or "").upper()
    if status in {"SUCCEEDED", "PARTIAL_SUCCESS"}:
        return True
    if isinstance(payload, Mapping) and str(payload.get("training_input_state") or "").upper() == "READY":
        return True
    try:
        artifacts_root = safe_join(root / "task_runtime" / "artifacts", task_id)
    except AuditError:
        return False
    for ref in ("snapshot.json", str(task_info.get("result_ref") or "")):
        if not ref:
            continue
        try:
            path = safe_join(artifacts_root, ref)
        except AuditError:
            continue
        if path.is_file():
            return True
    try:
        checkpoint = safe_join(artifacts_root, "checkpoints/worker.json")
    except AuditError:
        checkpoint = None
    if checkpoint is not None and checkpoint.is_file():
        value, error = read_json_if_exists(checkpoint, root)
        if not error and isinstance(value, Mapping) and str(value.get("stage") or "") in {"snapshot_ready", "committed"}:
            return True
    return False


def _task_frozen_evidence(
    root: Path,
    project_dir: Path,
    task_id: str,
    task_info: Mapping[str, Any],
    snapshot_cache: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    data = _read_task_payload_freeze(root, task_id, str(task_info.get("payload_ref") or ""))
    payload = data["payload"] if isinstance(data["payload"], Mapping) else {}
    reached = _task_usage_stage_reached(root, task_id, task_info, payload)
    algorithm_id = str(payload.get("algorithm_asset_id") or payload.get("asset_algorithm_id") or "") if payload else ""
    result: dict[str, Any] = {
        "reached": reached, "state": "NOT_APPLICABLE", "reason": "not_write_stage",
        "algorithm_id": algorithm_id, "snapshot_id": "", "members": {}, "declared_snapshot": data["declared_snapshot"],
    }
    if not reached:
        return result
    if data["payload_error"]:
        result.update({"state": "UNVERIFIABLE", "reason": f"payload:{data['payload_error']}"})
        return result
    freeze = data["freeze"]
    freeze_error = str(data["freeze_error"] or "")
    if not isinstance(freeze, Mapping):
        if (not data["declared_snapshot"] and not data.get("freeze_ref_declared")
                and not algorithm_id and freeze_error == "NOT_FOUND"):
            result.update({"state": "NOT_APPLICABLE", "reason": "no_frozen_evidence"})
            return result
        corrupt = freeze_error in {"INVALID_JSON", "PATH_LINK_REJECTED", "PATH_ESCAPE"} or freeze_error.startswith("INVALID_JSON:")
        result.update({"state": "CONFLICT" if corrupt else "UNVERIFIABLE",
                       "reason": f"freeze:{freeze_error or 'missing'}"})
        return result
    freeze_snapshot = str(freeze.get("snapshot_id") or "")
    if not freeze_snapshot:
        result.update({"state": "UNVERIFIABLE", "reason": "freeze_snapshot_missing"})
        return result
    declared = str(data["declared_snapshot"] or "")
    if declared and declared != freeze_snapshot:
        result.update({"state": "CONFLICT", "reason": "freeze_snapshot_mismatch",
                       "snapshot_id": freeze_snapshot})
        return result
    snapshot = snapshot_cache.get(freeze_snapshot)
    if snapshot is None:
        snapshot = _trusted_snapshot_members(root, project_dir, freeze_snapshot)
        _remember_bounded(snapshot_cache, freeze_snapshot, snapshot, limit=_FROZEN_SNAPSHOT_CACHE_LIMIT)
    status = str(snapshot.get("status") or "MISSING")
    if status == "IDENTITY_MISMATCH":
        result.update({"state": "IDENTITY_MISMATCH", "reason": "snapshot_identity_mismatch",
                       "snapshot_id": freeze_snapshot})
        return result
    if status != "OK":
        result.update({"state": "UNVERIFIABLE", "reason": f"snapshot:{status}", "snapshot_id": freeze_snapshot})
        return result
    result.update({
        "state": "TRUSTED", "reason": "", "snapshot_id": freeze_snapshot,
        "members": snapshot.get("members") or {},
    })
    return result


def _empty_scope(project_id: str = "") -> dict[str, list[str]]:
    return {
        "projects": [project_id] if project_id else [_SENTINEL],
        "algorithms": [_SENTINEL],
        "versions": [_SENTINEL],
        "tasks": [_SENTINEL],
        "materials": [_SENTINEL],
    }


def _trace_finding(code: str, *, severity: str = "ERROR", project_id: str = "", asset_kind: str = "",
                   asset_id: str = "", expected: str = "", observed: str = "",
                   evidence_source: str = "trace", impact: str = "") -> dict[str, Any]:
    return finding(
        code, severity=severity, project_id=project_id, asset_kind=asset_kind,
        asset_id=asset_id, expected=expected, observed=observed,
        evidence_source=evidence_source, impact=impact,
    )


def _project_dir(root: Path, project_id: str) -> tuple[Path | None, str]:
    if not _PROJECT_RE.match(str(project_id or "")):
        return None, "INVALID_PROJECT_ID"
    try:
        path = safe_join(root / "projects", project_id)
    except AuditError as error:
        return None, error.code
    if not path.is_dir():
        return None, "NOT_FOUND"
    return path, ""


def _fetch_task_info(root: Path, task_ids: Iterable[str]) -> tuple[dict[str, dict[str, Any]], str]:
    ids = sorted({str(item) for item in task_ids if str(item)})
    result: dict[str, dict[str, Any]] = {}
    if not ids:
        return result, ""
    task_db = root / "task_runtime" / "tasks.sqlite3"
    if not task_db.is_file():
        return result, "TASK_DB_MISSING"
    try:
        with open_readonly_sqlite(task_db, root) as db:
            if not sqlite_table_exists(db, "tasks"):
                return result, "TASK_DB_SCHEMA_UNSUPPORTED"
            columns = set(sqlite_table_columns(db, "tasks"))
            if not {"task_id", "project_id", "kind", "status", "payload_ref"} <= columns:
                return result, "TASK_DB_SCHEMA_UNSUPPORTED"
            tombstones = sqlite_table_exists(db, "task_tombstones")
            for start in range(0, len(ids), 200):
                batch = ids[start:start + 200]
                placeholders = ",".join("?" for _ in batch)
                rows = db.execute(
                    f"SELECT task_id,project_id,kind,status,payload_ref,result_ref FROM tasks WHERE task_id IN ({placeholders})",
                    batch,
                ).fetchall()
                for row in rows:
                    result[str(row["task_id"])] = {
                        "project_id": str(row["project_id"] or ""),
                        "kind": str(row["kind"] or ""),
                        "status": str(row["status"] or ""),
                        "payload_ref": str(row["payload_ref"] or ""),
                        "result_ref": str(row["result_ref"] or ""),
                        "tombstone": False,
                    }
                if tombstones:
                    tcols = set(sqlite_table_columns(db, "task_tombstones"))
                    if {"task_id", "project_id", "kind"} <= tcols:
                        rows = db.execute(
                            f"SELECT task_id,project_id,kind FROM task_tombstones WHERE task_id IN ({placeholders})",
                            batch,
                        ).fetchall()
                        for row in rows:
                            result.setdefault(str(row["task_id"]), {
                                "project_id": str(row["project_id"] or ""),
                                "kind": str(row["kind"] or ""),
                                "status": "TOMBSTONE",
                                "payload_ref": "",
                                "result_ref": "",
                                "tombstone": True,
                            })
    except AuditError as error:
        return result, f"TASK_DB_UNREADABLE:{error.code}"
    return result, ""


def _read_algorithms_connection(root: Path, project_dir: Path):
    algorithms_db = project_dir / "algorithms.sqlite3"
    if not algorithms_db.is_file():
        raise AuditError("ALGORITHMS_DB_MISSING", "algorithms.sqlite3 missing")
    connection = open_readonly_sqlite(algorithms_db, root)
    return connection


def _project_algorithm_ids(project_dir: Path, root: Path) -> set[str]:
    db_path = project_dir / "algorithms.sqlite3"
    if not db_path.is_file():
        return set()
    try:
        with open_readonly_sqlite(db_path, root) as db:
            if not sqlite_table_exists(db, "algorithms"):
                return set()
            return {str(row["id"]) for row in db.execute("SELECT id FROM algorithms")}
    except AuditError:
        return set()


def _algorithm_in_other_project(root: Path, exclude_project: str, algorithm_id: str) -> tuple[str, str]:
    projects_root = root / "projects"
    if not projects_root.is_dir():
        return "", ""
    listing = list_dir_bounded(projects_root, root, limit=200)
    if listing.error:
        return "", listing.error
    scan_issues: list[str] = []
    if listing.truncated:
        scan_issues.append("TRUNCATED")
    if listing.links_skipped:
        scan_issues.append(f"LINKS_SKIPPED:{listing.links_skipped}")
    unreadable = 0
    found = ""
    for project_dir in listing.items:
        if project_dir.name == exclude_project or not project_dir.is_dir():
            continue
        db_path = project_dir / "algorithms.sqlite3"
        if not db_path.is_file():
            continue
        try:
            with open_readonly_sqlite(db_path, root) as db:
                if sqlite_table_exists(db, "algorithms"):
                    row = db.execute("SELECT 1 FROM algorithms WHERE id=? LIMIT 1", (algorithm_id,)).fetchone()
                    if row is not None:
                        found = project_dir.name
                        break
        except AuditError:
            unreadable += 1
            continue
    if unreadable:
        scan_issues.append(f"UNREADABLE_DBS:{unreadable}")
    return found, ";".join(scan_issues)


def _resolve_model_trace(root: Path, project_id: str, algorithm_id: str, version_id: str) -> tuple[dict[str, list[str]], list[dict[str, Any]], dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    project_dir, project_error = _project_dir(root, project_id)
    if project_dir is None:
        findings.append(_trace_finding(
            "TRACE_PROJECT_NOT_FOUND", project_id=project_id, asset_kind="project", asset_id=project_id,
            expected="existing project directory", observed=project_error or "missing",
            impact="无法确认模型版本的项目归属",
        ))
        return _empty_scope(), findings, {"target": "model_version", "project_id": project_id, "algorithm_id": algorithm_id, "version_id": version_id}
    algorithms_db = project_dir / "algorithms.sqlite3"
    if not algorithms_db.is_file():
        findings.append(_trace_finding(
            "TRACE_SOURCE_UNREADABLE", project_id=project_id, asset_kind="algorithm",
            asset_id=algorithm_id, expected="algorithms.sqlite3", observed="missing",
            evidence_source=f"projects/{project_id}/algorithms.sqlite3",
            impact="无法确认模型版本是否存在",
        ))
        return _empty_scope(project_id), findings, {"target": "model_version", "project_id": project_id, "algorithm_id": algorithm_id, "version_id": version_id}
    target_row: dict[str, Any] | None = None
    target_payload: dict[str, Any] = {}
    try:
        with open_readonly_sqlite(algorithms_db, root) as db:
            if not sqlite_table_exists(db, "algorithms") or not sqlite_table_exists(db, "algorithm_versions"):
                raise AuditError("ALGORITHMS_SCHEMA_UNSUPPORTED", "required algorithm tables missing")
            if not {"id", "algorithm_id", "training_job_id", "stored_path", "payload_json"} <= set(sqlite_table_columns(db, "algorithm_versions")):
                raise AuditError("ALGORITHMS_SCHEMA_UNSUPPORTED", "algorithm_versions columns incomplete")
            algorithm_row = db.execute("SELECT 1 FROM algorithms WHERE id=? LIMIT 1", (algorithm_id,)).fetchone()
            if algorithm_row is None:
                findings.append(_trace_finding(
                    "TRACE_ALGORITHM_NOT_FOUND", project_id=project_id, asset_kind="algorithm", asset_id=algorithm_id,
                    expected="existing algorithm in project", observed="missing",
                    evidence_source=f"projects/{project_id}/algorithms.sqlite3",
                    impact="无法按指定算法定位模型版本",
                ))
                return _empty_scope(project_id), findings, {"target": "model_version", "project_id": project_id, "algorithm_id": algorithm_id, "version_id": version_id}
            row = db.execute(
                "SELECT id,algorithm_id,training_job_id,stored_path,payload_json FROM algorithm_versions WHERE id=? AND algorithm_id=? LIMIT 1",
                (version_id, algorithm_id),
            ).fetchone()
            if row is None:
                findings.append(_trace_finding(
                    "TRACE_MODEL_VERSION_NOT_FOUND", project_id=project_id,
                    asset_kind="algorithm_version", asset_id=f"{algorithm_id}:{version_id}",
                    expected="existing algorithm version in project/algorithm scope", observed="missing",
                    evidence_source=f"projects/{project_id}/algorithms.sqlite3",
                    impact="目标模型版本不存在，不能输出通过",
                ))
                return _empty_scope(project_id), findings, {"target": "model_version", "project_id": project_id, "algorithm_id": algorithm_id, "version_id": version_id}
            target_row = dict(row)
            try:
                parsed = json.loads(str(row["payload_json"] or "{}"))
            except ValueError:
                findings.append(_trace_finding(
                    "TRACE_VERSION_METADATA_CORRUPT", project_id=project_id,
                    asset_kind="algorithm_version", asset_id=f"{algorithm_id}:{version_id}",
                    expected="valid payload_json", observed="invalid JSON",
                    evidence_source=f"projects/{project_id}/algorithms.sqlite3",
                    impact="模型版本权威元数据不可读",
                ))
                parsed = {}
            target_payload = parsed if isinstance(parsed, dict) else {}

            allowed_versions: set[str] = {version_id}
            allowed_algorithms: set[str] = {algorithm_id}
            allowed_tasks: set[str] = set()
            direct_tasks: set[str] = set()
            snapshot_refs: set[tuple[str, str]] = set()
            project_algorithm_ids = _project_algorithm_ids(project_dir, root)

            def parse_lineage(payload: dict[str, Any]) -> list[tuple[str, str, str]]:
                lineage = payload.get("training_lineage") if isinstance(payload.get("training_lineage"), dict) else {}
                edges: list[tuple[str, str, str]] = []
                base = lineage.get("base") if isinstance(lineage.get("base"), dict) else {}
                if base.get("version_id"):
                    edges.append((str(base.get("algorithm_id") or algorithm_id), str(base.get("version_id")), "base"))
                for item in lineage.get("model_ancestry") or []:
                    if isinstance(item, dict) and item.get("version_id"):
                        edges.append((str(item.get("algorithm_id") or algorithm_id), str(item.get("version_id")), "inheritance"))
                return edges

            visited: set[tuple[str, str]] = set()
            visiting: set[tuple[str, str]] = set()
            finding_keys: set[str] = set()

            def add_finding(code: str, **kwargs):
                key = (code, str(kwargs.get("asset_id") or ""), str(kwargs.get("observed") or ""))
                if key in finding_keys:
                    return
                finding_keys.add(key)
                findings.append(_trace_finding(code, project_id=project_id, **kwargs))

            def resolve_node(node_algo: str, node_version: str, node_payload: dict[str, Any] | None, node_row: dict[str, Any] | None, *, depth: int = 0) -> None:
                key = (node_algo, node_version)
                if depth > 50:
                    add_finding("MODEL_LINEAGE_DEPTH_LIMIT", severity="UNKNOWN", asset_kind="algorithm_version",
                                asset_id=f"{node_algo}:{node_version}", observed="depth > 50")
                    return
                if key in visiting:
                    add_finding("MODEL_LINEAGE_CYCLE", severity="UNKNOWN",
                                asset_kind="algorithm_version", asset_id=f"{node_algo}:{node_version}",
                                expected="acyclic model lineage", observed="cycle detected",
                                impact="血缘追溯安全停止该分支")
                    return
                if key in visited:
                    return
                visiting.add(key)
                if node_row is not None:
                    if node_payload is None:
                        try:
                            parsed = json.loads(str(node_row.get("payload_json") or "{}"))
                        except ValueError:
                            parsed = {}
                        node_payload = parsed if isinstance(parsed, dict) else {}
                    node_lineage = node_payload.get("training_lineage") if isinstance(node_payload.get("training_lineage"), dict) else {}
                    task_id = str(
                        node_row.get("training_job_id")
                        or node_lineage.get("task_id")
                        or (node_payload.get("training_job_id") if node_payload else "")
                        or ""
                    )
                    if task_id:
                        allowed_tasks.add(task_id)
                        if node_algo == algorithm_id and node_version == version_id:
                            direct_tasks.add(task_id)
                    for snapshot_raw in (
                        node_payload.get("snapshot_id"), node_lineage.get("snapshot_id"),
                        node_row.get("snapshot_id") if "snapshot_id" in node_row else "",
                    ):
                        if str(snapshot_raw or ""):
                            snapshot_refs.add((f"{node_algo}:{node_version}", str(snapshot_raw)))
                for parent_algo, parent_version, edge_kind in parse_lineage(node_payload or {}):
                    parent_key = (parent_algo, parent_version)
                    if parent_key in visiting:
                        add_finding("MODEL_LINEAGE_CYCLE", severity="UNKNOWN",
                                    asset_kind="algorithm_version", asset_id=f"{node_algo}:{node_version}",
                                    expected="acyclic model lineage", observed=f"cycle to {parent_algo}:{parent_version}",
                                    impact="血缘追溯安全停止该分支")
                        continue
                    if parent_algo != node_algo or parent_algo not in {algorithm_id}:
                        # Cross-project or foreign-algorithm reference.
                        if parent_algo not in project_algorithm_ids:
                            other_project, scan_issue = _algorithm_in_other_project(root, project_id, parent_algo)
                            if scan_issue:
                                add_finding("TRACE_PROJECT_SCAN_INCOMPLETE", severity="UNKNOWN",
                                            asset_kind="algorithm_version", asset_id=f"{node_algo}:{node_version}",
                                            expected="complete bounded scan for cross-project lineage",
                                            observed=scan_issue, evidence_source="projects/",
                                            impact="跨项目血缘检查不完整，不能断言父算法不存在")
                            if other_project:
                                add_finding("TRACE_MODEL_CROSS_PROJECT_REFERENCE", severity="ERROR",
                                            asset_kind="algorithm_version", asset_id=f"{node_algo}:{node_version}",
                                            expected="same-project parent lineage", observed=f"parent {parent_algo}:{parent_version} belongs to project {other_project}",
                                            evidence_source=f"projects/{project_id}/algorithms.sqlite3",
                                            impact="跨项目血缘引用不能混入当前追溯")
                            else:
                                add_finding("MODEL_LINEAGE_CROSS_PROJECT_OR_MISSING", severity="UNKNOWN",
                                            asset_kind="algorithm_version", asset_id=f"{node_algo}:{node_version}",
                                            expected="existing same-project parent algorithm", observed=f"{parent_algo}:{parent_version}")
                            continue
                    row2 = db.execute(
                        "SELECT id,algorithm_id,training_job_id,stored_path,payload_json FROM algorithm_versions WHERE id=? AND algorithm_id=? LIMIT 1",
                        (parent_version, parent_algo),
                    ).fetchone()
                    if row2 is None:
                        add_finding("MODEL_LINEAGE_PARENT_MISSING", severity="UNKNOWN",
                                    asset_kind="algorithm_version", asset_id=f"{node_algo}:{node_version}",
                                    expected="existing parent model version", observed=f"{parent_algo}:{parent_version}",
                                    evidence_source=f"projects/{project_id}/algorithms.sqlite3",
                                    impact="父版本缺失，继承历史不完整")
                        continue
                    allowed_versions.add(parent_version)
                    allowed_algorithms.add(parent_algo)
                    resolve_node(parent_algo, parent_version, None, dict(row2), depth=depth + 1)
                visiting.discard(key)
                visited.add(key)

            resolve_node(algorithm_id, version_id, target_payload, target_row)
            # Validate task existence and frozen references for target/ancestors.
            if not direct_tasks:
                findings.append(_trace_finding(
                    "TRACE_TRAINING_TASK_MISSING", severity="UNKNOWN",
                    project_id=project_id, asset_kind="algorithm_version",
                    asset_id=f"{algorithm_id}:{version_id}",
                    expected="training task/frozen reference on model version",
                    observed="version has no training_job_id", evidence_source="algorithm_versions.training_job_id",
                    impact="模型版本无法追溯到实际训练任务",
                ))
            tasks_info, task_db_error = _fetch_task_info(root, allowed_tasks)
            if task_db_error:
                findings.append(_trace_finding(
                    "TRACE_SOURCE_UNREADABLE", severity="ERROR", project_id=project_id,
                    asset_kind="task", expected="readable task database", observed=task_db_error,
                    evidence_source="task_runtime/tasks.sqlite3",
                    impact="无法确认模型版本对应训练任务是否存在",
                ))
            else:
                for task_id in sorted(allowed_tasks):
                    if task_id not in tasks_info:
                        code = "TRACE_TRAINING_TASK_NOT_FOUND" if task_id in direct_tasks else "TRACE_ANCESTOR_TASK_NOT_FOUND"
                        findings.append(_trace_finding(
                            code, severity="UNKNOWN", project_id=project_id,
                            asset_kind="task", asset_id=task_id,
                            expected="existing task referenced by model version", observed="missing",
                            evidence_source="task_runtime/tasks.sqlite3",
                            impact="任务/冻结引用缺失，历史关系无法完整证明",
                        ))
                        continue
                    task_info = tasks_info[task_id] or {}
                    task_project = str(task_info.get("project_id") or "")
                    if task_project and task_project != project_id:
                        findings.append(_trace_finding(
                            "TRACE_TRAINING_TASK_PROJECT_MISMATCH", severity="ERROR",
                            project_id=project_id, asset_kind="task", asset_id=task_id,
                            expected=f"task belongs to project {project_id}", observed=task_project,
                            evidence_source="task_runtime/tasks.sqlite3",
                            impact="跨项目任务不能混入当前模型版本追溯",
                        ))
                    task_kind = str(task_info.get("kind") or "").upper()
                    if task_kind and task_kind not in {"TRAINING"}:
                        findings.append(_trace_finding(
                            "TRACE_TRAINING_TASK_KIND_MISMATCH", severity="UNKNOWN",
                            project_id=project_id, asset_kind="task", asset_id=task_id,
                            expected="TRAINING task for algorithm version",
                            observed=task_kind or "empty",
                            evidence_source="task_runtime/tasks.sqlite3",
                            impact="训练版本关联到非训练任务类型，需核实历史关系",
                        ))
            # Frozen snapshot references declared on the target/ancestor versions.
            snapshots_dir = project_dir / "snapshots"
            for snapshot_id in sorted({sid for _version_key, sid in snapshot_refs}):
                try:
                    snapshot_path = safe_join(snapshots_dir, f"{snapshot_id}.json")
                except AuditError:
                    snapshot_path = None
                if snapshot_path is None or not snapshot_path.is_file():
                    findings.append(_trace_finding(
                        "TRACE_FROZEN_SNAPSHOT_MISSING", severity="UNKNOWN",
                        project_id=project_id, asset_kind="training_snapshot", asset_id=snapshot_id,
                        expected="frozen snapshot file under project snapshots",
                        observed="snapshot file missing for traced version lineage",
                        evidence_source=f"projects/{project_id}/snapshots",
                        impact="冻结快照不可验证，历史素材/GT 关系不能完整确认",
                    ))
            # Usage scope: restrict materials/tasks to tasks linked to this version/ancestors.
            # Also derive expected frozen members so a deleted usage row cannot
            # hide the target material from model trace scope.
            usage_materials: set[str] = set()
            task_db_path = root / "task_runtime" / "tasks.sqlite3"
            if allowed_tasks and task_db_path.is_file():
                try:
                    with open_readonly_sqlite(task_db_path, root) as tdb:
                        if sqlite_table_exists(tdb, "training_material_usage"):
                            usage_cols = set(sqlite_table_columns(tdb, "training_material_usage"))
                            if {"task_id", "image_id"} <= usage_cols:
                                for start in range(0, len(allowed_tasks), 200):
                                    batch = sorted(allowed_tasks)[start:start + 200]
                                    placeholders = ",".join("?" for _ in batch)
                                    rows = tdb.execute(
                                        f"SELECT DISTINCT image_id FROM training_material_usage WHERE task_id IN ({placeholders})",
                                        batch,
                                    ).fetchall()
                                    usage_materials.update(str(row["image_id"]) for row in rows if row["image_id"])
                except AuditError:
                    pass
            frozen_snapshot_cache: dict[str, dict[str, Any]] = {}
            frozen_scanned = 0
            for task_id in sorted(allowed_tasks):
                task_info = tasks_info.get(task_id)
                if not task_info or task_info.get("tombstone"):
                    continue
                task_project = str(task_info.get("project_id") or "")
                if task_project and task_project != project_id:
                    continue
                task_kind = str(task_info.get("kind") or "").upper()
                if task_kind and task_kind != "TRAINING":
                    continue
                if frozen_scanned >= _MODEL_FROZEN_TASK_SCAN_BUDGET:
                    findings.append(_trace_finding(
                        "TRACE_MODEL_FROZEN_SCAN_INCOMPLETE", severity="UNKNOWN",
                        project_id=project_id, asset_kind="model_version",
                        asset_id=f"{algorithm_id}:{version_id}",
                        expected="bounded complete frozen evidence scan for traced tasks",
                        observed=f"task_scan_budget={_MODEL_FROZEN_TASK_SCAN_BUDGET} reached",
                        evidence_source="task_runtime/artifacts",
                        impact="未能在安全预算内核对全部关联任务的冻结成员，不能断言无关联素材",
                    ))
                    break
                frozen_scanned += 1
                evidence = _task_frozen_evidence(root, project_dir, task_id, task_info, frozen_snapshot_cache)
                if evidence["state"] == "TRUSTED":
                    usage_materials.update(str(image_id) for image_id in (evidence.get("members") or {}))
                elif evidence["state"] == "CONFLICT":
                    findings.append(_trace_finding(
                        "TRACE_TASK_FREEZE_SNAPSHOT_MISMATCH", severity="ERROR",
                        project_id=project_id, asset_kind="task", asset_id=task_id,
                        expected="task payload and input freeze snapshot identity agree",
                        observed=str(evidence.get("reason") or "conflict"),
                        evidence_source=f"task_runtime/artifacts/{task_id}",
                        impact="任务冻结快照身份冲突，历史训练关联不可信",
                    ))
                elif evidence["state"] == "IDENTITY_MISMATCH":
                    findings.append(_trace_finding(
                        "TRACE_SNAPSHOT_IDENTITY_MISMATCH", severity="ERROR",
                        project_id=project_id, asset_kind="training_snapshot",
                        asset_id=str(evidence.get("snapshot_id") or ""),
                        expected="snapshot content matches snapshot_id",
                        observed="identity mismatch",
                        evidence_source=f"projects/{project_id}/snapshots",
                        impact="冻结快照内容身份与记录摘要不一致",
                    ))
                elif evidence["state"] == "UNVERIFIABLE":
                    findings.append(_trace_finding(
                        "TRACE_TASK_FROZEN_EVIDENCE_UNVERIFIABLE", severity="UNKNOWN",
                        project_id=project_id, asset_kind="task", asset_id=task_id,
                        expected="readable trusted frozen training evidence",
                        observed=str(evidence.get("reason") or "unavailable"),
                        evidence_source=f"task_runtime/artifacts/{task_id}",
                        impact="冻结引用无法安全解析，历史素材关联无法确认",
                    ))
            task_filter = sorted(allowed_tasks) if allowed_tasks else [_SENTINEL]
            material_filter = sorted(usage_materials) if usage_materials else [_SENTINEL]
            return {
                "projects": [project_id],
                "algorithms": sorted(allowed_algorithms),
                "versions": sorted(allowed_versions),
                "tasks": task_filter,
                "materials": material_filter,
            }, findings, {
                "target": "model_version", "project_id": project_id,
                "algorithm_id": algorithm_id, "version_id": version_id,
                "direct_versions": [version_id],
                "inherited_versions": sorted(allowed_versions - {version_id}),
                "direct_tasks": sorted(direct_tasks),
                "inherited_tasks": sorted(allowed_tasks - direct_tasks),
                "all_tasks": sorted(allowed_tasks),
                "versions_in_scope": sorted(allowed_versions), "materials_in_scope": sorted(usage_materials),
            }
    except AuditError as error:
        findings.append(_trace_finding(
            "TRACE_SOURCE_UNREADABLE", severity="ERROR", project_id=project_id,
            asset_kind="algorithm", asset_id=f"{algorithm_id}:{version_id}",
            expected="safe read-only algorithms.sqlite3 with supported schema",
            observed=error.code, evidence_source=f"projects/{project_id}/algorithms.sqlite3",
            impact="无法核实目标模型版本与训练关系",
        ))
        return _empty_scope(project_id), findings, {"target": "model_version", "project_id": project_id, "algorithm_id": algorithm_id, "version_id": version_id}


def _material_exists_in_project(root: Path, project_dir: Path, image_id: str) -> tuple[bool, bool, str]:
    """Return (active_exists, retired_exists, error)."""
    db_path = project_dir / "materials.sqlite3"
    if not db_path.is_file():
        return False, False, "MATERIALS_DB_MISSING"
    try:
        with open_readonly_sqlite(db_path, root) as db:
            if not sqlite_table_exists(db, "materials") or "id" not in set(sqlite_table_columns(db, "materials")):
                return False, False, "MATERIALS_SCHEMA_UNSUPPORTED"
            active = db.execute("SELECT 1 FROM materials WHERE id=? LIMIT 1", (image_id,)).fetchone() is not None
            retired = False
            if sqlite_table_exists(db, "material_retirements") and "image_id" in set(sqlite_table_columns(db, "material_retirements")):
                retired = db.execute("SELECT 1 FROM material_retirements WHERE image_id=? LIMIT 1", (image_id,)).fetchone() is not None
            return active, retired, ""
    except AuditError as error:
        return False, False, f"MATERIALS_DB_UNREADABLE:{error.code}"


def _check_algorithms_exist(
    adb,
    *,
    project_id: str,
    algorithm_ids: Iterable[str],
    findings: list[dict[str, Any]],
) -> None:
    ids = sorted({str(item) for item in algorithm_ids if str(item)})
    if not ids:
        return
    evidence = f"projects/{project_id}/algorithms.sqlite3"
    if not sqlite_table_exists(adb, "algorithms"):
        findings.append(_trace_finding(
            "TRACE_SOURCE_SCHEMA_UNSUPPORTED", severity="UNKNOWN", project_id=project_id,
            asset_kind="algorithm", expected="algorithms table",
            observed="missing algorithms table", evidence_source=evidence,
            impact="无法验证素材/任务关联的算法是否真实存在",
        ))
        return
    for start in range(0, len(ids), 200):
        batch = ids[start:start + 200]
        placeholders = ",".join("?" for _ in batch)
        found = {
            str(row["id"]) for row in adb.execute(
                f"SELECT id FROM algorithms WHERE id IN ({placeholders})", batch,
            )
        }
        for algorithm_id in batch:
            if algorithm_id not in found:
                findings.append(_trace_finding(
                    "TRACE_USAGE_ALGORITHM_MISSING", severity="UNKNOWN",
                    project_id=project_id, asset_kind="algorithm", asset_id=algorithm_id,
                    expected="existing algorithm in project", observed="missing",
                    evidence_source=evidence,
                    impact="训练使用记录关联的算法在当前项目不存在",
                ))


def _resolve_material_trace(root: Path, project_id: str, image_id: str, *, page_size: int = 500) -> tuple[dict[str, list[str]], list[dict[str, Any]], dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    candidate_projects: list[str] = []
    if project_id:
        if not _PROJECT_RE.match(project_id):
            findings.append(_trace_finding(
                "TRACE_PROJECT_NOT_FOUND", project_id=project_id, asset_kind="project", asset_id=project_id,
                observed="invalid project id", evidence_source="trace",
            ))
            return _empty_scope(), findings, {"target": "material", "material_id": image_id}
        candidate_projects = [project_id]
    else:
        project_root = root / "projects"
        if project_root.is_dir():
            listing = list_dir_bounded(project_root, root, limit=500)
            if listing.error:
                findings.append(_trace_finding(
                    "TRACE_SOURCE_UNREADABLE", severity="ERROR",
                    asset_kind="project", expected="readable projects directory",
                    observed=listing.error, evidence_source="projects/",
                    impact="无法确定素材项目归属",
                ))
                return _empty_scope(), findings, {"target": "material", "material_id": image_id}
            if listing.links_skipped:
                findings.append(_trace_finding(
                    "TRACE_PROJECT_SCAN_LINKS_SKIPPED", severity="UNKNOWN",
                    asset_kind="project", expected="no linked project directories",
                    observed=f"links_skipped={listing.links_skipped}", evidence_source="projects/",
                    impact="部分项目目录被安全拒绝读取，不能确定素材归属唯一性",
                ))
            if listing.truncated:
                findings.append(_trace_finding(
                    "TRACE_PROJECT_SCAN_TRUNCATED", severity="UNKNOWN",
                    expected="complete project scan for unqualified material",
                    observed="limit reached", evidence_source="projects/",
                    impact="不能确定全部项目中的同名素材归属",
                ))
            candidate_projects = [item.name for item in listing.items if item.is_dir() and _PROJECT_RE.match(item.name)]
        else:
            findings.append(_trace_finding(
                "TRACE_PROJECT_NOT_FOUND", asset_kind="project", expected="projects directory",
                observed="missing", evidence_source="projects/",
            ))
            return _empty_scope(), findings, {"target": "material", "material_id": image_id}
    matches: list[tuple[str, bool, bool]] = []
    source_error = ""
    for pid in candidate_projects:
        project_dir, error = _project_dir(root, pid)
        if project_dir is None:
            if project_id:
                findings.append(_trace_finding(
                    "TRACE_PROJECT_NOT_FOUND", project_id=pid, asset_kind="project", asset_id=pid,
                    expected="existing project directory", observed=error or "missing",
                    impact="无法确认素材项目归属",
                ))
            continue
        active, retired, error = _material_exists_in_project(root, project_dir, image_id)
        if error:
            source_error = error
            findings.append(_trace_finding(
                "TRACE_SOURCE_UNREADABLE", severity="ERROR", project_id=pid,
                asset_kind="material", asset_id=image_id,
                expected="safe read-only materials.sqlite3", observed=error,
                evidence_source=f"projects/{pid}/materials.sqlite3",
                impact="无法核实素材是否存在及历史引用",
            ))
            continue
        if active or retired:
            matches.append((pid, active, retired))
    if len(matches) > 1:
        findings.append(_trace_finding(
            "TRACE_MATERIAL_AMBIGUOUS", severity="ERROR",
            asset_kind="material", asset_id=image_id,
            expected="unambiguous project:image_id selector",
            observed="matches projects " + ",".join(pid for pid, _a, _r in matches),
            evidence_source="material trace",
            impact="跨项目同名 ID 不能混合追溯",
        ))
        return _empty_scope(), findings, {"target": "material", "material_id": image_id}
    if not matches:
        if not source_error:
            findings.append(_trace_finding(
                "TRACE_MATERIAL_NOT_FOUND", project_id=project_id, asset_kind="material", asset_id=image_id,
                expected="existing material or retirement history in project scope", observed="missing",
                evidence_source="material trace",
                impact="目标素材不存在或不属于指定项目",
            ))
        return _empty_scope(project_id if project_id in candidate_projects else ""), findings, {"target": "material", "material_id": image_id}
    pid, active_exists, retired_exists = matches[0]
    project_dir, _ = _project_dir(root, pid)
    assert project_dir is not None
    if retired_exists and not active_exists:
        findings.append(_trace_finding(
            "TRACE_MATERIAL_RETIRED_ONLY", severity="INFO", project_id=pid,
            asset_kind="material", asset_id=image_id,
            expected="active material or retirement history",
            observed="only retirement history row exists",
            evidence_source=f"projects/{pid}/materials.sqlite3",
            impact="目标素材已退休，仅追溯历史引用与退休证据",
        ))
    # Query usage evidence and coverage from task DB.
    tasks: set[str] = set()
    algorithms: set[str] = set()
    usage_pairs: set[tuple[str, str]] = set()
    evidence_pairs: set[tuple[str, str]] = set()
    frozen_related: set[str] = set()
    usage_row_count = 0
    coverage_unknown = False
    task_db = root / "task_runtime" / "tasks.sqlite3"
    if not task_db.is_file():
        findings.append(_trace_finding(
            "TRACE_SOURCE_UNREADABLE", severity="ERROR", project_id=pid,
            asset_kind="material", asset_id=image_id,
            expected="readable task database for usage history", observed="missing",
            evidence_source="task_runtime/tasks.sqlite3",
            impact="无法追溯素材训练使用历史",
        ))
        return {**_empty_scope(pid), "materials": [image_id]}, findings, {"target": "material", "project_id": pid, "material_id": image_id}
    try:
        with open_readonly_sqlite(task_db, root) as db:
            usage_available = sqlite_table_exists(db, "training_material_usage")
            if usage_available:
                cols = set(sqlite_table_columns(db, "training_material_usage"))
                required_usage_cols = {
                    "project_id", "algorithm_id", "task_id", "snapshot_id",
                    "image_id", "role", "evidence", "generation",
                }
                missing_usage_cols = sorted(required_usage_cols - cols)
                if missing_usage_cols:
                    usage_available = False
                    findings.append(_trace_finding(
                        "TRACE_USAGE_SCHEMA_UNSUPPORTED", severity="UNKNOWN", project_id=pid,
                        asset_kind="material", asset_id=image_id,
                        expected="supported training_material_usage schema",
                        observed=f"missing_columns={','.join(missing_usage_cols)}",
                        evidence_source="task_runtime/tasks.sqlite3:training_material_usage",
                    ))
            if usage_available:
                for row in db.execute(
                    "SELECT DISTINCT task_id,algorithm_id FROM training_material_usage WHERE project_id=? AND image_id=? ORDER BY task_id,algorithm_id",
                    (pid, image_id),
                ):
                    task_value = str(row["task_id"] or "")
                    algorithm_value = str(row["algorithm_id"] or "")
                    if not task_value:
                        continue
                    usage_row_count += 1
                    tasks.add(task_value)
                    if algorithm_value:
                        algorithms.add(algorithm_value)
                        usage_pairs.add((task_value, algorithm_value))
                if sqlite_table_exists(db, "training_usage_coverage"):
                    cov_cols = set(sqlite_table_columns(db, "training_usage_coverage"))
                    if {"project_id", "algorithm_id", "complete"} <= cov_cols:
                        cov_any = False
                        for cov_row in db.execute(
                            "SELECT complete FROM training_usage_coverage WHERE project_id=?", (pid,),
                        ):
                            cov_any = True
                            if not bool(cov_row[0]):
                                coverage_unknown = True
                        if not cov_any:
                            coverage_unknown = True
                        for algorithm_id in sorted(algorithms):
                            cov_row = db.execute(
                                "SELECT complete FROM training_usage_coverage WHERE project_id=? AND algorithm_id=? LIMIT 1",
                                (pid, algorithm_id),
                            ).fetchone()
                            if not cov_row or not bool(cov_row[0]):
                                coverage_unknown = True
                                break
                        # Reverse discovery: tasks whose trusted frozen snapshot
                        # members include the target material. Bounded keyset scan,
                        # no per-material snapshot re-read and explicit budget stop.
                        snapshot_cache: dict[str, dict[str, Any]] = {}
                        seen_tasks = set(tasks)
                        last_task = ""
                        scanned = 0
                        limit_hit = False
                        frozen_issue = False
                        scan_limit = max(1, int(page_size))
                        while True:
                            task_rows = db.execute(
                                "SELECT task_id,project_id,kind,status,payload_ref,result_ref FROM tasks "
                                "WHERE project_id=? AND kind='TRAINING' AND task_id>? ORDER BY task_id LIMIT ?",
                                (pid, last_task, scan_limit),
                            ).fetchall()
                            if not task_rows:
                                break
                            for task_row in task_rows:
                                last_task = str(task_row["task_id"] or "")
                                if last_task in seen_tasks:
                                    continue
                                if scanned >= _MATERIAL_EVIDENCE_TASK_SCAN_BUDGET:
                                    limit_hit = True
                                    break
                                scanned += 1
                                task_info = {
                                    "status": str(task_row["status"] or ""),
                                    "payload_ref": str(task_row["payload_ref"] or ""),
                                    "result_ref": str(task_row["result_ref"] or ""),
                                }
                                evidence = _task_frozen_evidence(
                                    root, project_dir, last_task, task_info, snapshot_cache,
                                )
                                state = evidence["state"]
                                if state == "NOT_APPLICABLE":
                                    continue
                                if state == "CONFLICT":
                                    findings.append(_trace_finding(
                                        "TRACE_TASK_FREEZE_SNAPSHOT_MISMATCH", severity="ERROR",
                                        project_id=pid, asset_kind="task", asset_id=last_task,
                                        expected="task payload and input freeze snapshot identity agree",
                                        observed=str(evidence.get("reason") or "conflict"),
                                        evidence_source=f"task_runtime/artifacts/{last_task}",
                                        impact="任务冻结快照身份冲突，历史素材关联不可信",
                                    ))
                                    frozen_issue = True
                                    continue
                                if state == "IDENTITY_MISMATCH":
                                    findings.append(_trace_finding(
                                        "TRACE_SNAPSHOT_IDENTITY_MISMATCH", severity="ERROR",
                                        project_id=pid, asset_kind="training_snapshot",
                                        asset_id=str(evidence.get("snapshot_id") or ""),
                                        expected="snapshot content matches snapshot_id",
                                        observed="identity mismatch",
                                        evidence_source=f"projects/{pid}/snapshots",
                                        impact="冻结快照内容身份与记录摘要不一致",
                                    ))
                                    frozen_issue = True
                                    continue
                                if state == "UNVERIFIABLE":
                                    findings.append(_trace_finding(
                                        "TRACE_MATERIAL_EVIDENCE_UNVERIFIABLE", severity="UNKNOWN",
                                        project_id=pid, asset_kind="material", asset_id=image_id,
                                        expected="readable trusted frozen evidence for candidate tasks",
                                        observed=f"task={last_task};reason={evidence.get('reason') or 'unavailable'}",
                                        evidence_source=f"task_runtime/artifacts/{last_task}",
                                        impact="冻结引用无法安全解析，不能断言目标素材没有历史关联",
                                    ))
                                    frozen_issue = True
                                    continue
                                if state == "TRUSTED" and image_id in (evidence.get("members") or {}):
                                    tasks.add(last_task)
                                    seen_tasks.add(last_task)
                                    frozen_related.add(last_task)
                                    algorithm_value = str(evidence.get("algorithm_id") or "")
                                    if algorithm_value:
                                        algorithms.add(algorithm_value)
                                        evidence_pairs.add((last_task, algorithm_value))
                            if limit_hit or len(task_rows) < scan_limit:
                                break
                        if limit_hit:
                            findings.append(_trace_finding(
                                "TRACE_MATERIAL_EVIDENCE_SCAN_INCOMPLETE", severity="UNKNOWN",
                                project_id=pid, asset_kind="material", asset_id=image_id,
                                expected="bounded complete frozen evidence scan for material trace",
                                observed=f"task_scan_budget={_MATERIAL_EVIDENCE_TASK_SCAN_BUDGET} reached",
                                evidence_source="task_runtime/artifacts",
                                impact="未能在安全预算内核对全部训练任务的冻结成员，不能断言目标素材无关联",
                            ))
                            frozen_issue = True
                        if frozen_issue:
                            coverage_unknown = True
                        for algorithm_id in sorted(algorithms):
                            cov_row = db.execute(
                                "SELECT complete FROM training_usage_coverage WHERE project_id=? AND algorithm_id=? LIMIT 1",
                                (pid, algorithm_id),
                            ).fetchone()
                            if not cov_row or not bool(cov_row[0]):
                                coverage_unknown = True
                                break
                    else:
                        coverage_unknown = True
                else:
                    coverage_unknown = True
            else:
                coverage_unknown = True
    except AuditError as error:
        findings.append(_trace_finding(
            "TRACE_SOURCE_UNREADABLE", severity="ERROR", project_id=pid,
            asset_kind="material", asset_id=image_id,
            expected="safe read-only tasks.sqlite3", observed=error.code,
            evidence_source="task_runtime/tasks.sqlite3",
            impact="无法追溯素材训练使用历史",
        ))
        coverage_unknown = True
    # Tasks must exist (including tombstones) and be project-scoped.
    tasks_info, task_error = _fetch_task_info(root, tasks)
    if task_error:
        findings.append(_trace_finding(
            "TRACE_SOURCE_UNREADABLE", severity="ERROR", project_id=pid,
            asset_kind="task", expected="readable task database", observed=task_error,
            evidence_source="task_runtime/tasks.sqlite3",
        ))
    else:
        for task_id in sorted(tasks):
            if task_id not in tasks_info:
                findings.append(_trace_finding(
                    "TRACE_USAGE_TASK_MISSING", severity="UNKNOWN", project_id=pid,
                    asset_kind="task", asset_id=task_id,
                    expected="task referenced by training_material_usage", observed="missing",
                    evidence_source="task_runtime/tasks.sqlite3",
                    impact="素材使用历史关联的任务记录缺失",
                ))
            elif tasks_info[task_id].get("project_id") not in {"", pid}:
                findings.append(_trace_finding(
                    "TRACE_USAGE_TASK_PROJECT_MISMATCH", severity="ERROR", project_id=pid,
                    asset_kind="task", asset_id=task_id,
                    expected=f"task belongs to project {pid}", observed=tasks_info[task_id].get("project_id"),
                    evidence_source="task_runtime/tasks.sqlite3",
                    impact="跨项目素材使用关系不能混用",
                ))
    versions: set[str] = set()
    if tasks:
        algorithms_db = project_dir / "algorithms.sqlite3"
        if not algorithms_db.is_file():
            findings.append(_trace_finding(
                "TRACE_SOURCE_UNREADABLE", severity="ERROR", project_id=pid,
                asset_kind="algorithm", expected="algorithms.sqlite3", observed="missing",
                evidence_source=f"projects/{pid}/algorithms.sqlite3",
                impact="无法定位素材使用任务生成的模型版本",
            ))
        else:
            try:
                with open_readonly_sqlite(algorithms_db, root) as adb:
                    if sqlite_table_exists(adb, "algorithm_versions") and {"id", "algorithm_id", "training_job_id"} <= set(sqlite_table_columns(adb, "algorithm_versions")):
                        task_list = sorted(tasks)
                        allowed_pairs = usage_pairs | evidence_pairs
                        for start in range(0, len(task_list), 200):
                            batch = task_list[start:start + 200]
                            placeholders = ",".join("?" for _ in batch)
                            for row in adb.execute(
                                f"SELECT id,algorithm_id,training_job_id FROM algorithm_versions WHERE training_job_id IN ({placeholders})",
                                batch,
                            ):
                                pair = (str(row["training_job_id"]), str(row["algorithm_id"]))
                                if allowed_pairs and pair not in allowed_pairs:
                                    continue
                                versions.add(str(row["id"]))
                                algorithms.add(str(row["algorithm_id"]))
                    else:
                        findings.append(_trace_finding(
                            "TRACE_SOURCE_SCHEMA_UNSUPPORTED", severity="UNKNOWN", project_id=pid,
                            asset_kind="algorithm", expected="algorithm_versions schema", observed="incompatible",
                            evidence_source=f"projects/{pid}/algorithms.sqlite3",
                        ))
                    _check_algorithms_exist(adb, project_id=pid, algorithm_ids=algorithms, findings=findings)
            except AuditError as error:
                findings.append(_trace_finding(
                    "TRACE_SOURCE_UNREADABLE", severity="ERROR", project_id=pid,
                    asset_kind="algorithm", expected="safe read-only algorithms.sqlite3",
                    observed=error.code, evidence_source=f"projects/{pid}/algorithms.sqlite3",
                    impact="无法定位素材使用任务生成的模型版本",
                ))
    if usage_row_count == 0:
        if coverage_unknown:
            findings.append(_trace_finding(
                "TRACE_USAGE_COVERAGE_UNKNOWN", severity="UNKNOWN", project_id=pid,
                asset_kind="material", asset_id=image_id,
                expected="complete historical usage coverage", observed="coverage unknown/incomplete",
                evidence_source="task_runtime/tasks.sqlite3:training_usage_coverage",
                impact="无使用记录不能推导为从未使用",
            ))
        elif not frozen_related:
            findings.append(_trace_finding(
                "TRACE_NO_USAGE_HISTORY", severity="INFO", project_id=pid,
                asset_kind="material", asset_id=image_id,
                expected="material exists in project", observed="no recorded training usage history",
                evidence_source="task_runtime/tasks.sqlite3:training_material_usage",
                impact="对象存在但没有使用历史；不推导为已使用",
            ))
    elif coverage_unknown:
        findings.append(_trace_finding(
            "TRACE_USAGE_COVERAGE_UNKNOWN", severity="UNKNOWN", project_id=pid,
            asset_kind="material", asset_id=image_id,
            expected="complete historical usage coverage", observed="coverage unknown/incomplete",
            evidence_source="task_runtime/tasks.sqlite3:training_usage_coverage",
            impact="部分历史可能缺失，不能证明完整使用历史",
        ))
    # Restrict scope strictly to associated tasks/versions/materials/algorithms.
    return {
        "projects": [pid],
        "materials": [image_id],
        "tasks": sorted(tasks) if tasks else [_SENTINEL],
        "algorithms": sorted(algorithms) if algorithms else [_SENTINEL],
        "versions": sorted(versions) if versions else [_SENTINEL],
    }, findings, {
        "target": "material", "project_id": pid, "material_id": image_id,
        "materials_in_scope": [image_id],
        "active_exists": active_exists, "retired_exists": retired_exists,
        "tasks_in_scope": sorted(tasks), "algorithms_in_scope": sorted(algorithms),
        "versions_in_scope": sorted(versions), "usage_rows": usage_row_count,
        "coverage_unknown": coverage_unknown,
        "frozen_evidence_tasks_in_scope": sorted(frozen_related),
    }


def _resolve_task_trace(root: Path, task_id: str) -> tuple[dict[str, list[str]], list[dict[str, Any]], dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    task_id = str(task_id or "").strip()
    tasks_info, error = _fetch_task_info(root, [task_id])
    if error:
        findings.append(_trace_finding(
            "TRACE_SOURCE_UNREADABLE", severity="ERROR", asset_kind="task", asset_id=task_id,
            expected="readable task database", observed=error,
            evidence_source="task_runtime/tasks.sqlite3", impact="无法确认任务存在性",
        ))
        return _empty_scope(), findings, {"target": "task", "task_id": task_id}
    if task_id not in tasks_info:
        findings.append(_trace_finding(
            "TRACE_TASK_NOT_FOUND", severity="ERROR", asset_kind="task", asset_id=task_id,
            expected="existing task or tombstone", observed="missing",
            evidence_source="task_runtime/tasks.sqlite3", impact="目标任务不存在",
        ))
        return _empty_scope(), findings, {"target": "task", "task_id": task_id}
    info = tasks_info[task_id]
    project_id = str(info.get("project_id") or "")
    if not project_id or _project_dir(root, project_id)[0] is None:
        findings.append(_trace_finding(
            "TRACE_PROJECT_NOT_FOUND", project_id=project_id, asset_kind="task", asset_id=task_id,
            expected="project directory for task", observed="missing", evidence_source="task_runtime/tasks.sqlite3",
        ))
        return {**_empty_scope(project_id), "tasks": [task_id]}, findings, {"target": "task", "task_id": task_id, "project_id": project_id}
    # Collect usage rows and algorithms/versions/materials for this task.
    project_dir, _ = _project_dir(root, project_id)
    assert project_dir is not None
    images: set[str] = set()
    algorithms: set[str] = set()
    coverage_unknown = False
    frozen_issue = False
    frozen_task_evidence: dict[str, Any] = {}
    task_kind = str(info.get("kind") or "").upper()
    if task_kind == "TRAINING" and not info.get("tombstone"):
        frozen_task_evidence = _task_frozen_evidence(root, project_dir, task_id, info, {})
        state = frozen_task_evidence["state"]
        if state == "TRUSTED":
            images.update(str(image_id) for image_id in (frozen_task_evidence.get("members") or {}))
            if frozen_task_evidence.get("algorithm_id"):
                algorithms.add(str(frozen_task_evidence["algorithm_id"]))
        elif state == "CONFLICT":
            frozen_issue = True
            findings.append(_trace_finding(
                "TRACE_TASK_FREEZE_SNAPSHOT_MISMATCH", severity="ERROR",
                project_id=project_id, asset_kind="task", asset_id=task_id,
                expected="task payload and input freeze snapshot identity agree",
                observed=str(frozen_task_evidence.get("reason") or "conflict"),
                evidence_source=f"task_runtime/artifacts/{task_id}",
                impact="任务冻结快照身份冲突，历史训练关联不可信",
            ))
            if frozen_task_evidence.get("algorithm_id"):
                algorithms.add(str(frozen_task_evidence["algorithm_id"]))
        elif state == "IDENTITY_MISMATCH":
            frozen_issue = True
            findings.append(_trace_finding(
                "TRACE_SNAPSHOT_IDENTITY_MISMATCH", severity="ERROR",
                project_id=project_id, asset_kind="training_snapshot",
                asset_id=str(frozen_task_evidence.get("snapshot_id") or ""),
                expected="snapshot content matches snapshot_id",
                observed="identity mismatch",
                evidence_source=f"projects/{project_id}/snapshots",
                impact="冻结快照内容身份与记录摘要不一致",
            ))
            if frozen_task_evidence.get("algorithm_id"):
                algorithms.add(str(frozen_task_evidence["algorithm_id"]))
        elif state == "UNVERIFIABLE":
            frozen_issue = True
            findings.append(_trace_finding(
                "TRACE_TASK_FROZEN_EVIDENCE_UNVERIFIABLE", severity="UNKNOWN",
                project_id=project_id, asset_kind="task", asset_id=task_id,
                expected="readable trusted frozen training evidence",
                observed=str(frozen_task_evidence.get("reason") or "unavailable"),
                evidence_source=f"task_runtime/artifacts/{task_id}",
                impact="冻结引用无法安全解析，历史素材关联无法确认",
            ))
            if frozen_task_evidence.get("algorithm_id"):
                algorithms.add(str(frozen_task_evidence["algorithm_id"]))
        elif frozen_task_evidence.get("algorithm_id"):
            algorithms.add(str(frozen_task_evidence["algorithm_id"]))
    task_db = root / "task_runtime" / "tasks.sqlite3"
    try:
        with open_readonly_sqlite(task_db, root) as db:
            if sqlite_table_exists(db, "training_material_usage"):
                cols = set(sqlite_table_columns(db, "training_material_usage"))
                if {"task_id", "image_id", "algorithm_id"} <= cols:
                    for row in db.execute("SELECT DISTINCT image_id,algorithm_id FROM training_material_usage WHERE task_id=?", (task_id,)):
                        if row["image_id"]:
                            images.add(str(row["image_id"]))
                        if row["algorithm_id"]:
                            algorithms.add(str(row["algorithm_id"]))
                else:
                    coverage_unknown = True
            else:
                coverage_unknown = True
            if sqlite_table_exists(db, "training_usage_coverage") and {"project_id", "algorithm_id", "complete"} <= set(sqlite_table_columns(db, "training_usage_coverage")):
                cov_any = False
                for cov_row in db.execute(
                    "SELECT complete FROM training_usage_coverage WHERE project_id=?", (project_id,),
                ):
                    cov_any = True
                    if not bool(cov_row[0]):
                        coverage_unknown = True
                if not cov_any:
                    coverage_unknown = True
                for algorithm_id in sorted(algorithms):
                    cov_row = db.execute(
                        "SELECT complete FROM training_usage_coverage WHERE project_id=? AND algorithm_id=? LIMIT 1",
                        (project_id, algorithm_id),
                    ).fetchone()
                    if not cov_row or not bool(cov_row[0]):
                        coverage_unknown = True
                        break
            else:
                coverage_unknown = True
    except AuditError as error:
        findings.append(_trace_finding(
            "TRACE_SOURCE_UNREADABLE", severity="ERROR", project_id=project_id,
            asset_kind="task", asset_id=task_id, expected="safe read-only tasks.sqlite3",
            observed=error.code, evidence_source="task_runtime/tasks.sqlite3",
        ))
        coverage_unknown = True
    if not images:
        if coverage_unknown:
            findings.append(_trace_finding(
                "TRACE_USAGE_COVERAGE_UNKNOWN", severity="UNKNOWN", project_id=project_id,
                asset_kind="task", asset_id=task_id, expected="complete historical usage coverage",
                observed="no usage rows and coverage unknown", evidence_source="task_runtime/tasks.sqlite3",
                impact="不能推导为未使用任何素材",
            ))
        elif not frozen_issue:
            findings.append(_trace_finding(
                "TRACE_NO_USAGE_HISTORY", severity="INFO", project_id=project_id,
                asset_kind="task", asset_id=task_id, expected="existing task",
                observed="no training material usage history", evidence_source="task_runtime/tasks.sqlite3",
            ))
    elif coverage_unknown:
        findings.append(_trace_finding(
            "TRACE_USAGE_COVERAGE_UNKNOWN", severity="UNKNOWN", project_id=project_id,
            asset_kind="task", asset_id=task_id, expected="complete historical usage coverage",
            observed="coverage unknown/incomplete", evidence_source="task_runtime/tasks.sqlite3",
        ))
    versions: set[str] = set()
    algorithms_db = project_dir / "algorithms.sqlite3"
    if algorithms_db.is_file():
        try:
            with open_readonly_sqlite(algorithms_db, root) as adb:
                if sqlite_table_exists(adb, "algorithm_versions") and {"id", "algorithm_id", "training_job_id"} <= set(sqlite_table_columns(adb, "algorithm_versions")):
                    for row in adb.execute("SELECT id,algorithm_id FROM algorithm_versions WHERE training_job_id=?", (task_id,)):
                        versions.add(str(row["id"]))
                        algorithms.add(str(row["algorithm_id"]))
                else:
                    findings.append(_trace_finding(
                        "TRACE_SOURCE_SCHEMA_UNSUPPORTED", severity="UNKNOWN", project_id=project_id,
                        asset_kind="algorithm", expected="algorithm_versions schema", observed="incompatible",
                        evidence_source=f"projects/{project_id}/algorithms.sqlite3",
                    ))
                _check_algorithms_exist(adb, project_id=project_id, algorithm_ids=algorithms, findings=findings)
        except AuditError as error:
            findings.append(_trace_finding(
                "TRACE_SOURCE_UNREADABLE", severity="ERROR", project_id=project_id,
                asset_kind="algorithm", expected="safe read-only algorithms.sqlite3",
                observed=error.code, evidence_source=f"projects/{project_id}/algorithms.sqlite3",
            ))
    if info.get("tombstone"):
        findings.append(_trace_finding(
            "TRACE_TASK_TOMBSTONE", severity="INFO", project_id=project_id,
            asset_kind="task", asset_id=task_id,
            expected="task row or historical tombstone", observed="tombstone only",
            evidence_source="task_runtime/tasks.sqlite3",
            impact="仅存在任务墓碑，历史任务本体已删除",
        ))
    return {
        "projects": [project_id],
        "tasks": [task_id],
        "materials": sorted(images) if images else [_SENTINEL],
        "algorithms": sorted(algorithms) if algorithms else [_SENTINEL],
        "versions": sorted(versions) if versions else [_SENTINEL],
    }, findings, {
        "target": "task", "task_id": task_id, "project_id": project_id,
        "task_kind": info.get("kind"), "task_status": info.get("status"),
        "tombstone": bool(info.get("tombstone")),
        "materials_in_scope": sorted(images), "algorithms_in_scope": sorted(algorithms),
        "versions_in_scope": sorted(versions), "coverage_unknown": coverage_unknown,
    }


def run_trace(
    data_dir: str | Path,
    output_dir: str | Path,
    *,
    model_version: str | None = None,
    material: str | None = None,
    task: str | None = None,
    page_size: int = 500,
    content_check: bool = False,
    content_max_files: int | None = None,
    content_max_bytes: int | None = None,
    deep_check: bool = False,
    frozen_copy: bool = False,
) -> AuditResult:
    selectors = [item for item in (model_version, material, task) if item]
    if len(selectors) != 1:
        raise AuditError("TRACE_SELECTOR_REQUIRED", "trace 必须且只能指定 --model-version、--material 或 --task 之一")
    root = require_root(data_dir)
    if model_version:
        parsed = parse_model_version_selector(model_version)
        filters, findings, trace_scope = _resolve_model_trace(root, parsed["project"], parsed["algorithm"], parsed["version"])
    elif material:
        parsed = parse_material_selector(material)
        filters, findings, trace_scope = _resolve_material_trace(
            root, parsed["project"], parsed["material"], page_size=page_size,
        )
    else:
        filters, findings, trace_scope = _resolve_task_trace(root, str(task))
    result = run_inventory_or_preflight(
        root,
        output_dir,
        command="trace",
        projects=filters.get("projects", []),
        algorithms=filters.get("algorithms", []),
        versions=filters.get("versions", []),
        tasks=filters.get("tasks", []),
        materials=filters.get("materials", []),
        page_size=page_size,
        content_check=content_check,
        content_max_files=content_max_files,
        content_max_bytes=content_max_bytes,
        deep_check=deep_check,
        frozen_copy=frozen_copy,
        preflight=False,
        extra_findings=findings,
        extra_manifest={"trace_scope": trace_scope},
    )
    return result
