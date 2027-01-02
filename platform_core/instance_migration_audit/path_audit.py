"""Offline path dependency and mapping preview command with source coverage."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from .contracts import (
    EXIT_BLOCKED,
    EXIT_INCOMPLETE,
    EXIT_PASS,
    AuditResult,
    asset_record,
    canonical_json,
    finding,
    status_for_exit,
)
from .io import (
    AuditError,
    list_dir_bounded,
    open_readonly_sqlite,
    read_json_if_exists,
    redact_text,
    redact_value,
    require_root,
    safe_join,
    sqlite_table_columns,
    sqlite_table_exists,
)
from .manifest import ManifestOutput
from .path_checks import load_mapping_file, preview_path, validate_mapping_rules

DEFAULT_SOURCE_LIMIT = 5000


def _iter_rows_limited(database, sql: str, params: tuple, limit: int):
    rows = database.execute(sql + " LIMIT ?", (*params, int(limit) + 1)).fetchall()
    truncated = len(rows) > limit
    return rows[:limit], truncated


def _scan_path_sources(
    root: Path,
    *,
    limit: int,
    report: Callable[[dict[str, Any]], None],
    emit_finding: Callable[[Mapping[str, Any]], None],
) -> Iterable[dict[str, Any]]:
    """Yield known path dependencies while recording source coverage/errors."""
    # 1) storage source database
    storage_path = root / "storage" / "storage_sources.sqlite3"
    if storage_path.exists():
        stat = {
            "source": "storage/storage_sources.sqlite3",
            "exists": True,
            "status": "OK",
            "found": 0,
            "processed": 0,
            "truncated": False,
            "error": "",
        }
        try:
            with open_readonly_sqlite(storage_path, root) as db:
                if not sqlite_table_exists(db, "storage_sources") or not {"id", "config_json"} <= set(sqlite_table_columns(db, "storage_sources")):
                    stat["status"] = "SCHEMA_UNSUPPORTED"
                    stat["error"] = "missing storage_sources(id,config_json)"
                    emit_finding(finding(
                        "PATH_SOURCE_DB_SCHEMA_UNSUPPORTED", severity="ERROR",
                        asset_kind="path_source", asset_id="storage/storage_sources.sqlite3",
                        expected="storage_sources(id,config_json)", observed="missing required table/column",
                        evidence_source="storage/storage_sources.sqlite3",
                        impact="无法确认存储根路径依赖",
                    ))
                else:
                    rows, truncated = _iter_rows_limited(db, "SELECT id,config_json FROM storage_sources ORDER BY id", (), limit)
                    stat["truncated"] = truncated
                    if truncated:
                        emit_finding(finding(
                            "PATH_SOURCE_TRUNCATED", severity="UNKNOWN",
                            asset_kind="path_source", asset_id="storage/storage_sources.sqlite3",
                            expected="complete source rows", observed=f"limit={limit} reached with more rows",
                            evidence_source="storage/storage_sources.sqlite3",
                        ))
                    for row in rows:
                        stat["found"] += 1
                        try:
                            config = json.loads(str(row["config_json"] or "{}"))
                        except (TypeError, ValueError) as error:
                            stat["status"] = "ROW_CORRUPT"
                            stat["error"] = f"invalid config_json: {type(error).__name__}"
                            emit_finding(finding(
                                "PATH_SOURCE_ROW_CORRUPT", severity="ERROR",
                                asset_kind="storage_source", asset_id=str(row["id"]),
                                expected="valid config_json", observed=f"invalid JSON: {type(error).__name__}",
                                evidence_source="storage/storage_sources.sqlite3",
                            ))
                            continue
                        if not isinstance(config, dict):
                            stat["status"] = "ROW_CORRUPT"
                            stat["error"] = f"config_json object: {type(config).__name__}"
                            emit_finding(finding(
                                "PATH_SOURCE_ROW_CORRUPT", severity="ERROR",
                                asset_kind="storage_source", asset_id=str(row["id"]),
                                expected="config_json object", observed=type(config).__name__,
                                evidence_source="storage/storage_sources.sqlite3",
                            ))
                            continue
                        if config.get("root"):
                            stat["processed"] += 1
                            yield {
                                "source": "storage_sources.config.root",
                                "project_id": "",
                                "asset_kind": "storage_source",
                                "asset_id": str(row["id"]),
                                "value": config.get("root"),
                            }
        except AuditError as error:
            stat["status"] = f"ERROR:{error.code}"
            stat["error"] = error.code
            code = (
                "PATH_SOURCE_DB_UNSAFE" if error.code in {"WAL_OR_SIDECAR_UNVERIFIED", "PATH_LINK_REJECTED", "SIDECAR_LINK_REJECTED", "PATH_ESCAPE"}
                else "PATH_SOURCE_DB_CORRUPT" if error.exit_code == 1 or error.code.startswith("DB_")
                else "PATH_SOURCE_DB_UNREADABLE"
            )
            emit_finding(finding(
                code, severity="BLOCKER" if error.exit_code == 1 else "ERROR",
                asset_kind="path_source", asset_id="storage/storage_sources.sqlite3",
                expected="safe read-only SQLite with supported schema", observed=error.code,
                evidence_source="storage/storage_sources.sqlite3",
                impact="无法完成路径来源扫描；映射配置正确不能替代来源检查成功",
            ))
        except Exception as error:
            observed = f"{type(error).__name__}"
            stat["status"] = f"ERROR:{observed}"
            stat["error"] = observed
            emit_finding(finding(
                "PATH_SOURCE_DB_UNREADABLE", severity="ERROR",
                asset_kind="path_source", asset_id="storage/storage_sources.sqlite3",
                expected="safe read-only SQLite with supported schema", observed=observed,
                evidence_source="storage/storage_sources.sqlite3",
                impact="无法完成路径来源扫描",
            ))
        report(stat)
    else:
        report({"source": "storage/storage_sources.sqlite3", "exists": False, "status": "ABSENT_OPTIONAL", "found": 0, "processed": 0, "truncated": False, "error": ""})

    # 2) model artifacts database (source_path)
    artifact_db = root / "model_artifacts" / "artifacts.sqlite3"
    if artifact_db.exists():
        stat = {"source": "model_artifacts/artifacts.sqlite3", "exists": True, "status": "OK", "found": 0, "processed": 0, "truncated": False, "error": ""}
        try:
            with open_readonly_sqlite(artifact_db, root) as db:
                if not sqlite_table_exists(db, "model_artifacts") or not {"artifact_id", "project_id", "source_path"} <= set(sqlite_table_columns(db, "model_artifacts")):
                    stat["status"] = "SCHEMA_UNSUPPORTED"
                    stat["error"] = "missing model_artifacts required columns"
                    emit_finding(finding(
                        "PATH_SOURCE_DB_SCHEMA_UNSUPPORTED", severity="ERROR",
                        asset_kind="path_source", asset_id="model_artifacts/artifacts.sqlite3",
                        expected="model_artifacts(artifact_id,project_id,source_path)", observed="missing required table/column",
                        evidence_source="model_artifacts/artifacts.sqlite3",
                    ))
                else:
                    rows, truncated = _iter_rows_limited(
                        db, "SELECT artifact_id,project_id,source_path FROM model_artifacts ORDER BY artifact_id", (), limit,
                    )
                    stat["truncated"] = truncated
                    if truncated:
                        emit_finding(finding(
                            "PATH_SOURCE_TRUNCATED", severity="UNKNOWN",
                            asset_kind="path_source", asset_id="model_artifacts/artifacts.sqlite3",
                            expected="complete artifact rows", observed=f"limit={limit} reached with more rows",
                            evidence_source="model_artifacts/artifacts.sqlite3",
                        ))
                    for row in rows:
                        stat["found"] += 1
                        if row["source_path"]:
                            stat["processed"] += 1
                            yield {
                                "source": "model_artifacts.source_path",
                                "project_id": str(row["project_id"] or ""),
                                "asset_kind": "model_artifact",
                                "asset_id": str(row["artifact_id"]),
                                "value": row["source_path"],
                            }
        except AuditError as error:
            stat["status"] = f"ERROR:{error.code}"
            stat["error"] = error.code
            code = (
                "PATH_SOURCE_DB_UNSAFE" if error.code in {"WAL_OR_SIDECAR_UNVERIFIED", "PATH_LINK_REJECTED", "SIDECAR_LINK_REJECTED", "PATH_ESCAPE"}
                else "PATH_SOURCE_DB_CORRUPT" if error.exit_code == 1 or error.code.startswith("DB_")
                else "PATH_SOURCE_DB_UNREADABLE"
            )
            emit_finding(finding(
                code, severity="BLOCKER" if error.exit_code == 1 else "ERROR",
                asset_kind="path_source", asset_id="model_artifacts/artifacts.sqlite3",
                expected="safe read-only SQLite with supported schema", observed=error.code,
                evidence_source="model_artifacts/artifacts.sqlite3",
                impact="无法完成路径来源扫描",
            ))
        except Exception as error:
            observed = f"{type(error).__name__}"
            stat["status"] = f"ERROR:{observed}"
            stat["error"] = observed
            emit_finding(finding(
                "PATH_SOURCE_DB_UNREADABLE", severity="ERROR",
                asset_kind="path_source", asset_id="model_artifacts/artifacts.sqlite3",
                expected="safe read-only SQLite with supported schema", observed=observed,
                evidence_source="model_artifacts/artifacts.sqlite3",
                impact="无法完成路径来源扫描",
            ))
        report(stat)
    else:
        report({"source": "model_artifacts/artifacts.sqlite3", "exists": False, "status": "ABSENT_OPTIONAL", "found": 0, "processed": 0, "truncated": False, "error": ""})

    # 3) global JSON config files
    for relative in ("deploy_resources.json", "train_servers.json", "external_algorithm_platform/config.json"):
        path = root / relative
        stat = {"source": relative, "exists": path.exists(), "status": "OK", "found": 0, "processed": 0, "truncated": False, "error": ""}
        if not path.exists():
            stat["status"] = "ABSENT_OPTIONAL"
            report(stat)
            continue
        value, error = read_json_if_exists(path, root)
        if error or value is None:
            stat["status"] = f"ERROR:{error or 'INVALID'}"
            stat["error"] = error or "INVALID"
            emit_finding(finding(
                "PATH_SOURCE_CONFIG_CORRUPT", severity="ERROR",
                asset_kind="path_source", asset_id=relative,
                expected="valid JSON configuration", observed=error or "invalid",
                evidence_source=relative, impact="无法从配置文件确认路径依赖",
            ))
            report(stat)
            continue
        if relative.endswith("external_algorithm_platform/config.json"):
            if not isinstance(value, dict):
                stat["status"] = "INVALID_SHAPE"
                stat["error"] = "expected object"
                emit_finding(finding(
                    "PATH_SOURCE_CONFIG_INVALID", severity="ERROR",
                    asset_kind="path_source", asset_id=relative,
                    expected="object configuration", observed=type(value).__name__, evidence_source=relative,
                ))
                report(stat)
                continue
            rows = [value]
        else:
            if not isinstance(value, list):
                stat["status"] = "INVALID_SHAPE"
                stat["error"] = "expected list"
                emit_finding(finding(
                    "PATH_SOURCE_CONFIG_INVALID", severity="ERROR",
                    asset_kind="path_source", asset_id=relative,
                    expected="list configuration", observed=type(value).__name__, evidence_source=relative,
                ))
                report(stat)
                continue
            rows = value
        stat["truncated"] = len(rows) > limit
        if stat["truncated"]:
            emit_finding(finding(
                "PATH_SOURCE_TRUNCATED", severity="UNKNOWN",
                asset_kind="path_source", asset_id=relative,
                expected="complete config entries", observed=f"limit={limit} reached with more entries",
                evidence_source=relative,
            ))
        for index, row in enumerate(rows[:limit]):
            stat["found"] += 1
            if not isinstance(row, Mapping):
                stat["status"] = "ROW_INVALID"
                stat["error"] = f"index={index}"
                emit_finding(finding(
                    "PATH_SOURCE_CONFIG_ROW_INVALID", severity="ERROR",
                    asset_kind="path_source", asset_id=relative,
                    expected="config entry object", observed=f"index={index}", evidence_source=relative,
                ))
                continue
            asset_id = str(row.get("id") or f"entry-{index}")
            keys = ["root", "local_path", "base_url", "url", "endpoint", "api_base", "host", "sdk_root", "tool_root", "python_path", "model_dir"]
            if relative.endswith("external_algorithm_platform/config.json"):
                endpoints = row.get("endpoints")
                if isinstance(endpoints, Mapping):
                    for key, endpoint in endpoints.items():
                        if isinstance(endpoint, str) and endpoint.strip():
                            stat["processed"] += 1
                            yield {"source": f"{relative}.endpoints.{key}", "project_id": "", "asset_kind": "config_reference", "asset_id": asset_id, "value": endpoint}
                for key in ("base_url", "mode"):
                    if key == "base_url" and row.get(key):
                        stat["processed"] += 1
                        yield {"source": f"{relative}.{key}", "project_id": "", "asset_kind": "config_reference", "asset_id": asset_id, "value": row.get(key)}
            else:
                for key in keys:
                    if row.get(key):
                        stat["processed"] += 1
                        yield {"source": f"{relative}.{key}", "project_id": "", "asset_kind": "config_reference", "asset_id": asset_id, "value": row.get(key)}
                if isinstance(row.get("config"), Mapping):
                    for key in ("root", "local_path", "base_url", "url", "endpoint"):
                        if row["config"].get(key):
                            stat["processed"] += 1
                            yield {"source": f"{relative}.config.{key}", "project_id": "", "asset_kind": "config_reference", "asset_id": asset_id, "value": row["config"].get(key)}
        report(stat)

    # 4) projects: algorithms versions and deployment jobs
    projects_root = root / "projects"
    if projects_root.is_dir():
        project_listing = list_dir_bounded(projects_root, root, limit=limit)
        project_report = {
            "source": "projects/", "exists": True, "status": "OK", "found": 0, "processed": 0,
            "truncated": project_listing.truncated, "error": project_listing.error,
            "links_skipped": project_listing.links_skipped,
        }
        if project_listing.error:
            project_report["status"] = f"ERROR:{project_listing.error}"
            emit_finding(finding(
                "PATH_SOURCE_DIRECTORY_UNREADABLE", severity="ERROR" if project_listing.error != "LINK_REJECTED" else "UNKNOWN",
                asset_kind="path_source", asset_id="projects/",
                expected="readable projects directory", observed=project_listing.error,
                evidence_source="projects/", impact="无法扫描项目路径来源",
            ))
        if project_listing.truncated:
            emit_finding(finding(
                "PATH_SOURCE_TRUNCATED", severity="UNKNOWN",
                asset_kind="path_source", asset_id="projects/",
                expected="complete project directories", observed=f"limit={limit} reached with more projects",
                evidence_source="projects/",
            ))
        if project_listing.links_skipped:
            emit_finding(finding(
                "PATH_SOURCE_LINK_REJECTED", severity="UNKNOWN",
                asset_kind="path_source", asset_id="projects/",
                expected="no linked project entries", observed=f"links_skipped={project_listing.links_skipped}",
                evidence_source="projects/",
            ))
        for project_dir in project_listing.items:
            if not project_dir.is_dir():
                continue
            project_report["found"] += 1
            pid = project_dir.name
            algorithms_db = project_dir / "algorithms.sqlite3"
            if algorithms_db.exists():
                stat = {"source": f"projects/{pid}/algorithms.sqlite3", "exists": True, "status": "OK", "found": 0, "processed": 0, "truncated": False, "error": ""}
                try:
                    with open_readonly_sqlite(algorithms_db, root) as db:
                        if not sqlite_table_exists(db, "algorithm_versions") or not {"id", "algorithm_id", "stored_path", "payload_json"} <= set(sqlite_table_columns(db, "algorithm_versions")):
                            stat["status"] = "SCHEMA_UNSUPPORTED"
                            stat["error"] = "missing algorithm_versions required columns"
                            emit_finding(finding(
                                "PATH_SOURCE_DB_SCHEMA_UNSUPPORTED", severity="ERROR",
                                project_id=pid, asset_kind="path_source", asset_id=f"projects/{pid}/algorithms.sqlite3",
                                expected="algorithm_versions(id,algorithm_id,stored_path,payload_json)", observed="missing required table/column",
                                evidence_source=f"projects/{pid}/algorithms.sqlite3",
                            ))
                        else:
                            rows, truncated = _iter_rows_limited(
                                db, "SELECT id,algorithm_id,stored_path,payload_json FROM algorithm_versions ORDER BY id", (), limit,
                            )
                            stat["truncated"] = truncated
                            if truncated:
                                emit_finding(finding(
                                    "PATH_SOURCE_TRUNCATED", severity="UNKNOWN", project_id=pid,
                                    asset_kind="path_source", asset_id=f"projects/{pid}/algorithms.sqlite3",
                                    expected="complete algorithm versions", observed=f"limit={limit} reached with more rows",
                                    evidence_source=f"projects/{pid}/algorithms.sqlite3",
                                ))
                            for row in rows:
                                stat["found"] += 1
                                asset_id = f"{row['algorithm_id']}:{row['id']}"
                                if row["stored_path"]:
                                    stat["processed"] += 1
                                    yield {"source": "algorithm_versions.stored_path", "project_id": pid, "asset_kind": "algorithm_version", "asset_id": asset_id, "value": row["stored_path"]}
                                try:
                                    payload = json.loads(str(row["payload_json"] or "{}"))
                                except ValueError as error:
                                    stat["status"] = "ROW_CORRUPT"
                                    stat["error"] = f"invalid payload_json: {type(error).__name__}"
                                    emit_finding(finding(
                                        "PATH_SOURCE_ROW_CORRUPT", severity="ERROR", project_id=pid,
                                        asset_kind="algorithm_version", asset_id=asset_id,
                                        expected="valid payload_json", observed=f"invalid JSON: {type(error).__name__}",
                                        evidence_source=f"projects/{pid}/algorithms.sqlite3",
                                    ))
                                    continue
                                if not isinstance(payload, dict):
                                    stat["status"] = "ROW_CORRUPT"
                                    stat["error"] = f"payload_json object: {type(payload).__name__}"
                                    emit_finding(finding(
                                        "PATH_SOURCE_ROW_CORRUPT", severity="ERROR", project_id=pid,
                                        asset_kind="algorithm_version", asset_id=asset_id,
                                        expected="payload_json object", observed=type(payload).__name__,
                                        evidence_source=f"projects/{pid}/algorithms.sqlite3",
                                    ))
                                    continue
                                for key in ("pretrained_model_path", "best_path", "last_path"):
                                    if payload.get(key):
                                        stat["processed"] += 1
                                        yield {"source": f"algorithm_versions.payload.{key}", "project_id": pid, "asset_kind": "algorithm_version", "asset_id": asset_id, "value": payload.get(key)}
                                for item in payload.get("verified_models") or []:
                                    if isinstance(item, Mapping) and (item.get("path") or item.get("stored_path")):
                                        stat["processed"] += 1
                                        yield {"source": "algorithm_versions.verified_models.path", "project_id": pid, "asset_kind": "algorithm_version", "asset_id": asset_id, "value": item.get("path") or item.get("stored_path")}
                                for item in payload.get("external_weights") or []:
                                    if isinstance(item, Mapping) and item.get("local_path"):
                                        stat["processed"] += 1
                                        yield {"source": "algorithm_versions.external_weights.local_path", "project_id": pid, "asset_kind": "external_weight", "asset_id": str(item.get("weight_id") or ""), "value": item.get("local_path")}
                except AuditError as error:
                    stat["status"] = f"ERROR:{error.code}"
                    stat["error"] = error.code
                    code = (
                        "PATH_SOURCE_DB_UNSAFE" if error.code in {"WAL_OR_SIDECAR_UNVERIFIED", "PATH_LINK_REJECTED", "SIDECAR_LINK_REJECTED", "PATH_ESCAPE"}
                        else "PATH_SOURCE_DB_CORRUPT" if error.exit_code == 1 or error.code.startswith("DB_")
                        else "PATH_SOURCE_DB_UNREADABLE"
                    )
                    emit_finding(finding(
                        code, severity="BLOCKER" if error.exit_code == 1 else "ERROR", project_id=pid,
                        asset_kind="path_source", asset_id=f"projects/{pid}/algorithms.sqlite3",
                        expected="safe read-only SQLite with supported schema", observed=error.code,
                        evidence_source=f"projects/{pid}/algorithms.sqlite3",
                        impact="无法从算法版本读取路径依赖",
                    ))
                except Exception as error:
                    observed = f"{type(error).__name__}"
                    stat["status"] = f"ERROR:{observed}"
                    stat["error"] = observed
                    emit_finding(finding(
                        "PATH_SOURCE_DB_UNREADABLE", severity="ERROR", project_id=pid,
                        asset_kind="path_source", asset_id=f"projects/{pid}/algorithms.sqlite3",
                        expected="safe read-only SQLite with supported schema", observed=observed,
                        evidence_source=f"projects/{pid}/algorithms.sqlite3",
                        impact="无法从算法版本读取路径依赖",
                    ))
                report(stat)
            for sub in ("deployment/jobs", "deploy/jobs"):
                jobs_dir = project_dir / sub
                if not jobs_dir.is_dir():
                    continue
                listing = list_dir_bounded(jobs_dir, root, limit=limit)
                stat = {
                    "source": f"projects/{pid}/{sub}", "exists": True,
                    "status": "OK" if not listing.error else f"ERROR:{listing.error}",
                    "found": 0, "processed": 0, "truncated": listing.truncated,
                    "error": listing.error, "links_skipped": listing.links_skipped,
                }
                if listing.error:
                    emit_finding(finding(
                        "PATH_SOURCE_DIRECTORY_UNREADABLE", severity="UNKNOWN" if listing.error == "LINK_REJECTED" else "ERROR",
                        project_id=pid, asset_kind="path_source", asset_id=f"projects/{pid}/{sub}",
                        expected="readable job directory", observed=listing.error,
                        evidence_source=f"projects/{pid}/{sub}", impact="无法扫描转换任务路径来源",
                    ))
                if listing.truncated:
                    emit_finding(finding(
                        "PATH_SOURCE_TRUNCATED", severity="UNKNOWN", project_id=pid,
                        asset_kind="path_source", asset_id=f"projects/{pid}/{sub}",
                        expected="complete conversion job directories", observed=f"limit={limit} reached with more entries",
                        evidence_source=f"projects/{pid}/{sub}",
                    ))
                if listing.links_skipped:
                    emit_finding(finding(
                        "PATH_SOURCE_LINK_REJECTED", severity="UNKNOWN", project_id=pid,
                        asset_kind="path_source", asset_id=f"projects/{pid}/{sub}",
                        expected="no linked job entries", observed=f"links_skipped={listing.links_skipped}",
                        evidence_source=f"projects/{pid}/{sub}",
                    ))
                for job_dir in listing.items:
                    if not job_dir.is_dir():
                        continue
                    stat["found"] += 1
                    job_path = job_dir / "job.json"
                    if not job_path.is_file():
                        emit_finding(finding(
                            "PATH_SOURCE_JOB_METADATA_MISSING", severity="ERROR", project_id=pid,
                            asset_kind="conversion_job", asset_id=job_dir.name,
                            expected="job.json", observed="missing",
                            evidence_source=f"projects/{pid}/{sub}",
                        ))
                        continue
                    value, error = read_json_if_exists(job_path, root)
                    if error or not isinstance(value, dict):
                        emit_finding(finding(
                            "PATH_SOURCE_JOB_CORRUPT", severity="ERROR", project_id=pid,
                            asset_kind="conversion_job", asset_id=job_dir.name,
                            expected="valid job.json object", observed=error or "not an object",
                            evidence_source=f"projects/{pid}/{sub}/{job_dir.name}/job.json",
                        ))
                        continue
                    job_id = str(value.get("id") or job_dir.name)
                    for key in ("source_path", "calibration_dir"):
                        if value.get(key):
                            stat["processed"] += 1
                            yield {"source": f"{sub}.job.{key}", "project_id": pid, "asset_kind": "conversion_job", "asset_id": job_id, "value": value.get(key)}
                report(stat)
            for folder in ("request-registrations", "request-closures"):
                evidence_dir = project_dir / "deployment" / folder
                if not evidence_dir.exists():
                    continue
                listing = list_dir_bounded(evidence_dir, root, limit=limit)
                stat = {
                    "source": f"projects/{pid}/deployment/{folder}", "exists": True,
                    "status": "OK" if not listing.error else f"ERROR:{listing.error}",
                    "found": 0, "processed": 0, "truncated": listing.truncated,
                    "error": listing.error, "links_skipped": listing.links_skipped,
                }
                if listing.error:
                    emit_finding(finding(
                        "PATH_SOURCE_DIRECTORY_UNREADABLE",
                        severity="UNKNOWN" if listing.error == "LINK_REJECTED" else "ERROR",
                        project_id=pid, asset_kind="conversion_request_evidence",
                        asset_id=f"projects/{pid}/deployment/{folder}",
                        expected="readable conversion application evidence directory",
                        observed=listing.error,
                        evidence_source=f"projects/{pid}/deployment/{folder}",
                        impact="无法核对转换申请登记/关闭证据",
                    ))
                for path in listing.items:
                    if not path.name.endswith(".json"):
                        continue
                    stat["found"] += 1
                    stat["processed"] += 1
                    value, error = read_json_if_exists(path, root)
                    if error or not isinstance(value, dict):
                        emit_finding(finding(
                            "CONVERSION_REQUEST_EVIDENCE_CORRUPT", severity="ERROR",
                            project_id=pid, asset_kind="conversion_request_evidence",
                            asset_id=path.stem,
                            expected="valid conversion application evidence JSON object",
                            observed=error or "not an object",
                            evidence_source=f"projects/{pid}/deployment/{folder}/{path.name}",
                            impact="正式申请证据损坏，不能当作普通缓存跳过",
                        ))
                    else:
                        expected_schema = ("conversion-request-registration-v1"
                                           if folder == "request-registrations"
                                           else "conversion-request-closure-v1")
                        if (value.get("project_id") != pid or value.get("job_id") != path.stem
                                or value.get("schema") != expected_schema):
                            emit_finding(finding(
                                "CONVERSION_REQUEST_EVIDENCE_IDENTITY_MISMATCH", severity="ERROR",
                                project_id=pid, asset_kind="conversion_request_evidence",
                                asset_id=path.stem,
                                expected="project_id/job_id/schema match evidence location",
                                observed="identity mismatch",
                                evidence_source=f"projects/{pid}/deployment/{folder}/{path.name}",
                                impact="正式申请证据身份不一致，迁移前必须核对",
                            ))
                report(stat)
        report(project_report)
    else:
        report({"source": "projects/", "exists": False, "status": "ABSENT_OPTIONAL", "found": 0, "processed": 0, "truncated": False, "error": ""})


def run_path_check(
    data_dir: str | Path,
    output_dir: str | Path,
    *,
    mapping_file: str | Path,
    max_items: int | None = None,
) -> AuditResult:
    root = require_root(data_dir)
    mapping = load_mapping_file(mapping_file)
    output = ManifestOutput(output_dir, source_root=root, command="path-check", metadata={"scope": {"mapping_file": Path(mapping_file).name, "max_items": max_items}})
    source_reports: list[dict[str, Any]] = []
    limit = int(max_items) if max_items is not None else DEFAULT_SOURCE_LIMIT
    if limit < 1:
        raise AuditError("ARGUMENT_INVALID", "--max-items 必须是正整数")
    try:
        def emit_finding(item: Mapping[str, Any]) -> None:
            safe_item = redact_value(dict(item))
            output.add_sorted_stream(
                "findings",
                {**safe_item, "finding_key": canonical_json([
                    safe_item.get("code"), safe_item.get("project_id"),
                    safe_item.get("asset_kind"), safe_item.get("asset_id"), safe_item.get("observed"),
                ])},
                key_field="finding_key",
            )

        for item in validate_mapping_rules(mapping):
            emit_finding(item)
        for entry in _scan_path_sources(root, limit=limit, report=source_reports.append, emit_finding=emit_finding):
            value = entry["value"]
            if not str(value or "").strip():
                continue
            preview, path_findings = preview_path(value, mapping)
            safe_value = redact_text(str(value))
            stable_key = canonical_json(["path_dependency", entry["source"], entry["project_id"], entry["asset_id"], safe_value])
            base_name = Path(str(value).replace("\\", "/")).name
            output.add_sorted_stream("assets", asset_record(
                kind="path_dependency",
                scope=f"project:{entry['project_id']}" if entry["project_id"] else "platform:path",
                project_id=entry["project_id"],
                asset_id=f"{entry['source']}:{entry['asset_id']}",
                stable_key=stable_key,
                identity={
                    "source": entry["source"], "owner_asset_kind": entry["asset_kind"],
                    "owner_asset_id": entry["asset_id"], "path_kind": preview["source_kind"],
                    "basename": base_name,
                },
                state={
                    "mapping_status": preview["status"],
                    "candidate_target_path": redact_text(str(preview["target"] or "")) or None,
                    "mapping_index": preview["mapping_index"],
                },
                classification="reference_required" if preview["source_kind"] in {"url", "unc", "windows_absolute", "posix_absolute"} else "must_copy",
                evidence_map={
                    "record_exists": "PASS",
                    "reference_resolved": "PASS" if preview["status"] in {"MAPPED", "PORTABLE_RELATIVE"} else "UNKNOWN",
                    "metadata_consistent": "UNKNOWN",
                },
                observed_path=safe_value,
            ))
            for item in path_findings:
                item = dict(item)
                item.setdefault("project_id", entry["project_id"])
                item.setdefault("asset_kind", "path_dependency")
                item.setdefault("asset_id", f"{entry['source']}:{entry['asset_id']}")
                item.setdefault("evidence_source", entry["source"])
                emit_finding(item)
        assets = output.finalize_sorted_stream("assets", output_name="assets.jsonl", dedupe=True)
        findings_stream = output.finalize_sorted_stream("findings", output_name="findings.jsonl", key_field="finding_key", dedupe=True)
        # Count unique persisted findings by streaming the flushed output once;
        # this keeps memory bounded and avoids trusting unsorted self-reports.
        findings_stream.flush()
        blocker_findings = 0
        unknown_findings = 0
        with (output.output_dir / "findings.jsonl").open("r", encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():
                    continue
                record = json.loads(line)
                severity = str(record.get("severity") or "").upper()
                if severity in {"BLOCKER", "ERROR", "FAIL"}:
                    blocker_findings += 1
                elif severity == "UNKNOWN":
                    unknown_findings += 1
        source_errors = [row for row in source_reports if row.get("status") not in {"OK", "ABSENT_OPTIONAL", "EMPTY"}]
        source_truncated = [row for row in source_reports if row.get("truncated")]
        coverage_complete = (
            not source_errors and not source_truncated
            and not any(row.get("links_skipped") for row in source_reports)
            and blocker_findings == 0 and unknown_findings == 0
        )
        exit_code = EXIT_BLOCKED if blocker_findings else (EXIT_INCOMPLETE if unknown_findings or not coverage_complete else EXIT_PASS)
        status = status_for_exit(exit_code)
        summary = [
            "# 迁移路径映射预览报告",
            "",
            f"- 数据根：`{root.name}`",
            f"- 映射文件：`{Path(mapping_file).name}`",
            f"- 结果：**{status}**（exit={exit_code}）",
            f"- 路径依赖条目：{assets.records}",
            f"- 问题条目：{findings_stream.records}",
            f"- 声明的路径来源：{len(source_reports)}，成功/可选缺失：{sum(1 for r in source_reports if r.get('status') in {'OK', 'ABSENT_OPTIONAL'})}，异常/截断：{len(source_errors) + len(source_truncated)}",
            "",
            "## 来源扫描结果",
        ]
        for row in source_reports:
            summary.append(
                f"- `{row.get('source')}`：status={row.get('status')} exists={row.get('exists')} "
                f"found={row.get('found')} processed={row.get('processed')} truncated={row.get('truncated')} "
                f"error={row.get('error') or '-'}"
            )
        summary.extend([
            "",
            "## 边界",
            "- 仅计算候选目标路径，未写回数据库/JSON，未创建或移动目录，未访问外部路径。",
            "- 映射配置正确不代表路径来源扫描成功；数据库损坏/WAL/不支持Schema/配置损坏/截断均保留 finding 与 coverage。",
            "- 映射规则和报告文件不应用于自动改写正式存储或历史路径。",
        ])
        output.write_summary("\n".join(summary))
        output.finish(
            scope={"mapping_file": Path(mapping_file).name, "source_os": mapping["source_os"], "target_os": mapping["target_os"], "max_items": max_items},
            coverage={
                "complete": coverage_complete,
                "truncated": bool(source_truncated),
                "truncated_sections": [row["source"] for row in source_truncated],
                "unsupported_sections": [row["source"] for row in source_reports if "SCHEMA_UNSUPPORTED" in str(row.get("status") or "")],
                "source_reports": source_reports,
            },
            consistency={"state": "STATIC_NOT_PROVEN", "cross_db_snapshot": "NOT_CLAIMED"},
            findings_summary={"blocker_findings": blocker_findings, "unknown_findings": unknown_findings},
            extra={
                "runtime_restore_verified": "NOT_VERIFIED",
                "hardware_verification": "HARDWARE_PENDING",
                "source_reports": source_reports,
                "audit_result": {
                    "status": status, "exit_code": exit_code,
                    "blocking_count": blocker_findings,
                    "unknown_count": unknown_findings,
                    "coverage_complete": coverage_complete,
                },
            },
        )
        return AuditResult(
            status=status, exit_code=exit_code, output_dir=str(output.output_dir),
            counts={"assets": assets.records, "findings": findings_stream.records},
            manifest_path=str(output.output_dir / "manifest.json"),
            message="；".join(sorted({row.get("source", "") for row in source_errors + source_truncated})[:8]),
        )
    except KeyboardInterrupt as error:
        output.abort(error)
        return AuditResult(status="INCOMPLETE", exit_code=EXIT_INCOMPLETE, output_dir=str(output.output_dir), message="路径检查被中断")
    except AuditError as error:
        output.abort(error)
        return AuditResult(status=status_for_exit(error.exit_code), exit_code=error.exit_code, output_dir=str(output.output_dir), message=error.message)
