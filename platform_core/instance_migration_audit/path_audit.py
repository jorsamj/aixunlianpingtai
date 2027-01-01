"""Offline path dependency and mapping preview command."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable, Mapping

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
    open_readonly_sqlite,
    read_json_if_exists,
    redact_text,
    redact_value,
    require_root,
    safe_join,
    safe_list_dir,
    safe_lstat,
    sqlite_table_columns,
    sqlite_table_exists,
)
from .manifest import ManifestOutput
from .path_checks import classify_path, load_mapping_file, preview_path, validate_mapping_rules


def _candidate_paths(root: Path, *, limit_per_source: int = 5000) -> Iterable[dict[str, Any]]:
    # 1) storage source configured roots
    storage_db = root / "storage" / "storage_sources.sqlite3"
    if storage_db.is_file():
        try:
            with open_readonly_sqlite(storage_db, root) as db:
                if sqlite_table_exists(db, "storage_sources") and "config_json" in set(sqlite_table_columns(db, "storage_sources")):
                    count = 0
                    for row in db.execute("SELECT id,config_json FROM storage_sources ORDER BY id"):
                        count += 1
                        if count > limit_per_source:
                            break
                        try:
                            config = json.loads(str(row["config_json"] or "{}"))
                        except ValueError:
                            continue
                        if isinstance(config, dict) and config.get("root"):
                            yield {"source": "storage_sources.config.root", "project_id": "", "asset_kind": "storage_source", "asset_id": str(row["id"]), "value": config.get("root")}
        except AuditError:
            pass
    # 2) global JSON config files (known fields only)
    for relative in ("deploy_resources.json", "train_servers.json", "external_algorithm_platform/config.json"):
        path = root / relative
        if not path.is_file():
            continue
        value, error = read_json_if_exists(path, root)
        if error or value is None:
            continue
        rows = value if isinstance(value, list) else [value]
        for index, row in enumerate(rows[:limit_per_source]):
            if not isinstance(row, Mapping):
                continue
            asset_id = str(row.get("id") or f"entry-{index}")
            for key in ("root", "local_path", "base_url", "url", "endpoint", "api_base", "host", "sdk_root", "tool_root", "python_path", "model_dir"):
                if row.get(key):
                    yield {"source": f"{relative}.{key}", "project_id": "", "asset_kind": "config_reference", "asset_id": asset_id, "value": row.get(key)}
            if isinstance(row.get("config"), Mapping):
                for key in ("root", "local_path", "base_url", "url", "endpoint"):
                    if row["config"].get(key):
                        yield {"source": f"{relative}.config.{key}", "project_id": "", "asset_kind": "config_reference", "asset_id": asset_id, "value": row["config"].get(key)}
            endpoints = row.get("endpoints")
            if isinstance(endpoints, Mapping):
                for key, endpoint in endpoints.items():
                    if isinstance(endpoint, str):
                        yield {"source": f"{relative}.endpoints.{key}", "project_id": "", "asset_kind": "config_reference", "asset_id": asset_id, "value": endpoint}
    # 3) global model artifact source paths (known column, read-only)
    artifact_db = root / "model_artifacts" / "artifacts.sqlite3"
    if artifact_db.is_file():
        try:
            with open_readonly_sqlite(artifact_db, root) as db:
                if sqlite_table_exists(db, "model_artifacts") and {"artifact_id", "source_path"} <= set(sqlite_table_columns(db, "model_artifacts")):
                    count = 0
                    for row in db.execute("SELECT artifact_id,project_id,source_path FROM model_artifacts ORDER BY artifact_id"):
                        count += 1
                        if count > limit_per_source:
                            break
                        if row["source_path"]:
                            yield {"source": "model_artifacts.source_path", "project_id": str(row["project_id"] or ""), "asset_kind": "model_artifact", "asset_id": str(row["artifact_id"]), "value": row["source_path"]}
        except AuditError:
            pass
    # 4) project algorithm version model/weight paths and deployment job paths
    projects_root = root / "projects"
    for project_dir in safe_list_dir(projects_root, root, limit=500) if projects_root.is_dir() else []:
        if not project_dir.is_dir():
            continue
        pid = project_dir.name
        algorithms_db = project_dir / "algorithms.sqlite3"
        if algorithms_db.is_file():
            try:
                with open_readonly_sqlite(algorithms_db, root) as db:
                    if sqlite_table_exists(db, "algorithm_versions") and "payload_json" in set(sqlite_table_columns(db, "algorithm_versions")):
                        count = 0
                        for row in db.execute("SELECT id,algorithm_id,stored_path,payload_json FROM algorithm_versions ORDER BY id"):
                            count += 1
                            if count > limit_per_source:
                                break
                            asset_id = f"{row['algorithm_id']}:{row['id']}"
                            if row["stored_path"]:
                                yield {"source": "algorithm_versions.stored_path", "project_id": pid, "asset_kind": "algorithm_version", "asset_id": asset_id, "value": row["stored_path"]}
                            try:
                                payload = json.loads(str(row["payload_json"] or "{}"))
                            except ValueError:
                                payload = {}
                            if isinstance(payload, dict):
                                for key in ("pretrained_model_path", "best_path", "last_path"):
                                    if payload.get(key):
                                        yield {"source": f"algorithm_versions.payload.{key}", "project_id": pid, "asset_kind": "algorithm_version", "asset_id": asset_id, "value": payload.get(key)}
                                for item in payload.get("verified_models") or []:
                                    if isinstance(item, Mapping) and (item.get("path") or item.get("stored_path")):
                                        yield {"source": "algorithm_versions.verified_models.path", "project_id": pid, "asset_kind": "algorithm_version", "asset_id": asset_id, "value": item.get("path") or item.get("stored_path")}
                                for item in payload.get("external_weights") or []:
                                    if isinstance(item, Mapping) and item.get("local_path"):
                                        yield {"source": "algorithm_versions.external_weights.local_path", "project_id": pid, "asset_kind": "external_weight", "asset_id": str(item.get("weight_id") or ""), "value": item.get("local_path")}
            except AuditError:
                pass
        for sub in ("deployment/jobs", "deploy/jobs"):
            jobs_dir = project_dir / sub
            if not jobs_dir.is_dir():
                continue
            for job_dir in safe_list_dir(jobs_dir, root, limit=1000):
                job_path = job_dir / "job.json"
                if not job_path.is_file():
                    continue
                value, error = read_json_if_exists(job_path, root)
                if error or not isinstance(value, dict):
                    continue
                job_id = str(value.get("id") or job_dir.name)
                for key in ("source_path", "calibration_dir"):
                    if value.get(key):
                        yield {"source": f"{sub}.job.{key}", "project_id": pid, "asset_kind": "conversion_job", "asset_id": job_id, "value": value.get(key)}


def run_path_check(data_dir: str | Path, output_dir: str | Path, *, mapping_file: str | Path) -> AuditResult:
    root = require_root(data_dir)
    mapping = load_mapping_file(mapping_file)
    output = ManifestOutput(output_dir, source_root=root, command="path-check", metadata={"scope": {"mapping_file": Path(mapping_file).name}})
    findings_count = {"blocker": 0, "unknown": 0}
    try:
        def emit_finding(item: Mapping[str, Any]) -> None:
            safe_item = redact_value(dict(item))
            output.add_sorted_stream("findings", {**safe_item, "finding_key": canonical_json([safe_item.get("code"), safe_item.get("asset_kind"), safe_item.get("asset_id"), safe_item.get("observed")])}, key_field="finding_key")
            if item.get("severity") in {"BLOCKER", "ERROR", "FAIL"}:
                findings_count["blocker"] += 1
            elif item.get("severity") == "UNKNOWN":
                findings_count["unknown"] += 1
        for item in validate_mapping_rules(mapping):
            emit_finding(item)
        seen: set[str] = set()
        for entry in _candidate_paths(root):
            value = entry["value"]
            if not str(value or "").strip():
                continue
            preview, path_findings = preview_path(value, mapping)
            safe_value = redact_text(str(value))
            stable_key = canonical_json(["path_dependency", entry["source"], entry["project_id"], entry["asset_id"], safe_value])
            if stable_key in seen:
                continue
            seen.add(stable_key)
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
                state={"mapping_status": preview["status"], "candidate_target_path": redact_text(str(preview["target"] or "")) or None, "mapping_index": preview["mapping_index"]},
                classification="reference_required" if preview["source_kind"] in {"url", "unc", "windows_absolute", "posix_absolute"} else "must_copy",
                evidence_map={"record_exists": "PASS", "reference_resolved": "PASS" if preview["status"] in {"MAPPED", "PORTABLE_RELATIVE"} else "UNKNOWN", "metadata_consistent": "UNKNOWN"},
                observed_path=safe_value,
            ))
            for item in path_findings:
                item = dict(item)
                item.setdefault("project_id", entry["project_id"])
                item.setdefault("asset_kind", "path_dependency")
                item.setdefault("asset_id", f"{entry['source']}:{entry['asset_id']}")
                item.setdefault("evidence_source", entry["source"])
                emit_finding(item)
            if preview["status"] in {"UNMAPPED_ABSOLUTE", "ILLEGAL_RELATIVE", "CONFLICT"}:
                # Ensure non-pass even if finding dedup/severity handling changes.
                if preview["status"] == "CONFLICT":
                    findings_count["blocker"] += 1
                else:
                    findings_count["unknown"] += 1
        assets = output.finalize_sorted_stream("assets", output_name="assets.jsonl")
        findings_stream = output.finalize_sorted_stream("findings", output_name="findings.jsonl", key_field="finding_key")
        exit_code = EXIT_BLOCKED if findings_count["blocker"] else (EXIT_INCOMPLETE if findings_count["unknown"] else EXIT_PASS)
        status = status_for_exit(exit_code)
        summary = [
            "# 迁移路径映射预览报告",
            "",
            f"- 数据根：`{root.name}`",
            f"- 映射文件：`{Path(mapping_file).name}`",
            f"- 结果：**{status}**（exit={exit_code}）",
            f"- 路径依赖条目：{assets.records}",
            f"- 问题条目：{findings_stream.records}",
            "",
            "- 仅计算候选目标路径，未写回数据库/JSON，未创建或移动目录，未访问外部路径。",
            "- 映射规则和报告文件不应用于自动改写正式存储或历史路径。",
        ]
        output.write_summary("\n".join(summary))
        output.finish(
            scope={"mapping_file": Path(mapping_file).name, "source_os": mapping["source_os"], "target_os": mapping["target_os"]},
            coverage={"complete": True, "truncated": False},
            consistency={"state": "STATIC_NOT_PROVEN", "cross_db_snapshot": "NOT_CLAIMED"},
            findings_summary={"blocker_findings": findings_count["blocker"], "unknown_findings": findings_count["unknown"]},
            extra={"runtime_restore_verified": "NOT_VERIFIED", "hardware_verification": "HARDWARE_PENDING"},
        )
        return AuditResult(
            status=status, exit_code=exit_code, output_dir=str(output.output_dir),
            counts={"assets": assets.records, "findings": findings_stream.records},
            manifest_path=str(output.output_dir / "manifest.json"),
        )
    except KeyboardInterrupt as error:
        output.abort(error)
        return AuditResult(status="INCOMPLETE", exit_code=EXIT_INCOMPLETE, output_dir=str(output.output_dir), message="路径检查被中断")
    except AuditError as error:
        output.abort(error)
        return AuditResult(status=status_for_exit(error.exit_code), exit_code=error.exit_code, output_dir=str(output.output_dir), message=error.message)
