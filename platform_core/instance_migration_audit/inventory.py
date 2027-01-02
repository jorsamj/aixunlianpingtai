"""Streaming, read-only inventory and preflight collectors.

Only the existing read-only IO helpers are used. No business repository is
constructed and no source file is written.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import stat
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping

from . import io as audit_io
from .contracts import (
    EXIT_BLOCKED,
    EXIT_INCOMPLETE,
    EXIT_PASS,
    EXIT_TOOL_ERROR,
    FORMAT_VERSION,
    TOOL_VERSION,
    STATUS_BLOCKED,
    STATUS_INCOMPLETE,
    STATUS_PASS,
    STATUS_TOOL_ERROR,
    AuditResult,
    asset_record,
    canonical_json,
    evidence,
    finding,
    relationship_record,
    sha256_text,
    stable_asset_key,
    status_for_exit,
)
from .io import (
    AuditError,
    ContentCheckBudget,
    ContentCheckBudgetExceeded,
    DatabaseMissing,
    DatabaseUnreadable,
    PathSafetyError,
    UnsafeSQLiteState,
    connect_readonly_sqlite,
    count_rows_bounded,
    file_stamp_and_sidecars,
    hash_file_with_budget,
    inspect_file_content,
    list_dir_bounded,
    inspect_sqlite_safety,
    is_link_like,
    open_readonly_sqlite,
    read_json_if_exists,
    read_text_bounded,
    redact_text,
    redact_value,
    require_root,
    safe_display_path,
    safe_join,
    safe_lstat,
    sqlite_metadata,
    sqlite_required_schema,
    sqlite_table_columns,
    sqlite_table_exists,
)
from .manifest import ManifestOutput, utc_now
from .path_checks import classify_path, load_mapping_file, preview_path, validate_mapping_rules

PROJECT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,96}$")
MATERIAL_READ_VERSIONS = frozenset({5, 6, 7, 8})
ANNOTATION_READ_VERSION = 3
TASK_READ_VERSION = 8
ALGORITHM_SCHEMA_VERSION = 5
ACTIVE_TASK_STATUSES = {"QUEUED", "RUNNING", "AWAITING_CONFIRMATION", "CANCEL_REQUESTED"}
TERMINAL_TASK_STATUSES = {
    "PARTIAL_SUCCESS", "SUCCEEDED", "CANCELLED", "FAILED",
    "BLOCKED_BY_ENVIRONMENT", "BLOCKED_BY_HARDWARE",
}
TERMINAL_CONVERSION_STATUSES = {"done", "completed", "succeeded", "success", "failed", "cancelled", "canceled", "partial_success"}
ACTIVE_ZIP_STATUSES = {"uploading", "paused", "merging", "validating", "selecting", "queued", "waiting", "running", "cancel_requested"}
_ORIGINAL_INVENTORY_HASH = hash_file_with_budget
_ORIGINAL_IO_HASH = audit_io.hash_file_with_budget

# Bounded reverse-verification limits. They only bound one audit pass; hitting
# them yields an explicit UNKNOWN/INCOMPLETE finding, never a silent pass.
USAGE_EXPECTED_TASK_SCAN_BUDGET = 5000
USAGE_EXPECTED_SAMPLE_LIMIT = 10
_USAGE_FROZEN_ROLES = ("train", "validation", "test")

# Unified capability states for the training usage projection and its coverage
# declaration. Consumers must check the needed columns before issuing SQL.
USAGE_SCHEMA_REQUIRED = (
    "project_id", "algorithm_id", "task_id", "snapshot_id", "image_id",
    "role", "tokens_json", "annotation_hash", "evidence", "generation",
)
USAGE_COVERAGE_SCHEMA_REQUIRED = ("project_id", "algorithm_id", "complete")
SCHEMA_STATUS_TABLE_MISSING = "TABLE_MISSING"
SCHEMA_STATUS_TABLE_UNREADABLE = "TABLE_UNREADABLE"
SCHEMA_STATUS_SCHEMA_UNSUPPORTED = "TABLE_PRESENT_SCHEMA_UNSUPPORTED"
SCHEMA_STATUS_SCHEMA_SUPPORTED = "TABLE_PRESENT_SCHEMA_SUPPORTED"


def _sqlite_schema_capability(connection, table: str, required_columns: Iterable[str]) -> dict[str, Any]:
    """Describe one projection table using only read-only metadata queries.

    Returns TABLE_MISSING / TABLE_UNREADABLE / TABLE_PRESENT_SCHEMA_UNSUPPORTED /
    TABLE_PRESENT_SCHEMA_SUPPORTED. Only sqlite3.DatabaseError from metadata
    access is converted into the structured unreadable state; other exceptions
    remain real tool errors and are not swallowed.
    """
    required = tuple(str(column) for column in required_columns)
    table_name = str(table)
    try:
        row = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table_name,),
        ).fetchone()
    except sqlite3.DatabaseError as error:
        return {
            "table": table_name, "status": SCHEMA_STATUS_TABLE_UNREADABLE,
            "columns": [], "missing_columns": sorted(required),
            "error": type(error).__name__,
        }
    if row is None:
        return {
            "table": table_name, "status": SCHEMA_STATUS_TABLE_MISSING,
            "columns": [], "missing_columns": sorted(required), "error": "",
        }
    try:
        rows = connection.execute(f'PRAGMA table_info("{table_name}")').fetchall()
    except sqlite3.DatabaseError as error:
        return {
            "table": table_name, "status": SCHEMA_STATUS_TABLE_UNREADABLE,
            "columns": [], "missing_columns": sorted(required),
            "error": type(error).__name__,
        }
    columns = sorted({str(item[1]) for item in rows if len(item) > 1})
    missing = sorted(set(required) - set(columns))
    if missing:
        return {
            "table": table_name, "status": SCHEMA_STATUS_SCHEMA_UNSUPPORTED,
            "columns": columns, "missing_columns": missing, "error": "",
        }
    return {
        "table": table_name, "status": SCHEMA_STATUS_SCHEMA_SUPPORTED,
        "columns": columns, "missing_columns": [], "error": "",
    }


def training_usage_schema_state(connection) -> dict[str, Any]:
    return _sqlite_schema_capability(connection, "training_material_usage", USAGE_SCHEMA_REQUIRED)


def training_usage_coverage_schema_state(connection) -> dict[str, Any]:
    return _sqlite_schema_capability(connection, "training_usage_coverage", USAGE_COVERAGE_SCHEMA_REQUIRED)


def training_usage_has_columns(connection, required_columns: Iterable[str]) -> tuple[bool, dict[str, Any]]:
    """Check only the columns a specific read actually needs."""
    state = _sqlite_schema_capability(connection, "training_material_usage", tuple(required_columns))
    return state["status"] == SCHEMA_STATUS_SCHEMA_SUPPORTED, state


@dataclass
class Filters:
    projects: list[str] = field(default_factory=list)
    algorithms: list[str] = field(default_factory=list)
    versions: list[str] = field(default_factory=list)
    tasks: list[str] = field(default_factory=list)
    materials: list[str] = field(default_factory=list)
    kinds: list[str] = field(default_factory=list)

    def scope_dict(self) -> dict[str, Any]:
        return {
            "projects": sorted(set(self.projects)),
            "algorithms": sorted(set(self.algorithms)),
            "versions": sorted(set(self.versions)),
            "tasks": sorted(set(self.tasks)),
            "materials": sorted(set(self.materials)),
            "kinds": sorted(set(self.kinds)),
        }

    def is_global(self) -> bool:
        return not any((self.projects, self.algorithms, self.versions, self.tasks, self.materials, self.kinds))

    def accepts_kind(self, kind: str) -> bool:
        return not self.kinds or kind in self.kinds


class Collector:
    def __init__(
        self,
        root: Path,
        output: ManifestOutput,
        *,
        command: str,
        filters: Filters,
        page_size: int = 500,
        max_items: int | None = None,
        content_check: bool = False,
        content_budget: ContentCheckBudget | None = None,
        deep_check: bool = False,
        frozen_copy: bool = False,
        mapping: Mapping[str, Any] | None = None,
        preflight: bool = False,
        extra_findings: Iterable[Mapping[str, Any]] | None = None,
        extra_manifest: Mapping[str, Any] | None = None,
    ):
        self.extra_findings = [dict(item) for item in (extra_findings or [])]
        self.extra_manifest = dict(extra_manifest or {})
        self.root = root
        self.output = output
        self.command = command
        self.filters = filters
        self.page_size = max(1, int(page_size))
        self.max_items = max_items if max_items is None else max(1, int(max_items))
        self.content_check = bool(content_check)
        self.content_budget = content_budget or ContentCheckBudget(max_files=0, max_bytes=0)
        self.content_budget_stopped = False
        self.deep_check = bool(deep_check)
        self.frozen_copy = bool(frozen_copy)
        self.mapping = mapping
        self.preflight = bool(preflight)

        self.asset_count = 0
        self.relationship_count = 0
        self.asset_kind_counts: dict[str, int] = {}
        self.asset_classification_counts: dict[str, int] = {}
        self.relationship_type_counts: dict[str, int] = {}
        self.asset_truncated = False
        self.relationship_truncated = False
        self.finding_counts: dict[str, int] = {}
        self.finding_severity_counts: dict[str, int] = {}
        self.sample_findings: list[dict[str, Any]] = []
        self.coverage_sections: set[str] = set()
        self.unsupported_sections: set[str] = set()
        self.truncated_sections: dict[str, bool] = {}
        self.consistency_notes: list[dict[str, Any]] = []
        self.db_infos: dict[str, dict[str, Any]] = {}
        self.schema_problems: list[dict[str, Any]] = []
        self.content_check_metadata = self.content_budget.metadata()
        self.activity_risks: set[str] = set()
        self.active_projects: set[str] = set()
        self.storage_sources: dict[str, dict[str, Any]] = {}
        self.project_registry: dict[str, dict[str, Any]] = {}
        self.project_ids: list[str] = []
        self.trace_snapshot_ids: set[str] = set()
        self.trace_dataset_revision_ids: set[str] = set()
        self._version_exists_cache: dict[str, bool] = {}
        self._artifact_exists_cache: dict[str, bool | None] = {}
        self._path_findings_recent: dict[str, None] = {}
        self.path_observation_count = 0
        self._usage_task_context_cache: dict[tuple[str, str], dict[str, Any]] = {}
        self._usage_snapshot_cache: dict[tuple[str, str], dict[str, Any]] = {}
        self._usage_material_cache: dict[tuple[str, str], dict[str, Any]] = {}
        self._usage_algorithm_cache: dict[tuple[str, str], dict[str, Any]] = {}
        self._usage_version_snapshot_cache: dict[tuple[str, str, str], list[tuple[str, str]]] = {}
        self._usage_finding_recent: dict[str, None] = {}
        self._version_filter_tasks_cache: dict[str, set[str] | None] = {}

    # -- bounded directory listing ----------------------------------------
    def _bounded_list(
        self,
        directory: Path,
        *,
        limit: int,
        section: str,
        project_id: str = "",
        asset_kind: str = "",
        asset_id: str = "",
        required: bool = False,
    ):
        listing = list_dir_bounded(directory, self.root, limit=limit)
        if listing.error:
            code = "DIRECTORY_LINK_REJECTED" if listing.error == "LINK_REJECTED" else "DIRECTORY_UNREADABLE"
            severity = "UNKNOWN" if listing.error == "LINK_REJECTED" else "ERROR"
            self.unsupported_sections.add(section)
            self.emit_finding(finding(
                code, severity=severity, project_id=project_id,
                asset_kind=asset_kind, asset_id=asset_id,
                expected="readable authorised directory", observed=listing.error,
                evidence_source=safe_display_path(directory, self.root),
                impact="目录内容无法完整核查，不能视为普通空目录",
            ))
        elif listing.links_skipped:
            self.unsupported_sections.add(section)
            self.emit_finding(finding(
                "DIRECTORY_LINK_REJECTED", severity="UNKNOWN", project_id=project_id,
                asset_kind=asset_kind or "directory", asset_id=asset_id,
                expected="no symlink/reparse entries inside scanned directory",
                observed=f"links_skipped={listing.links_skipped}",
                evidence_source=safe_display_path(directory, self.root),
                impact="链接条目未读取，扫描完整性未知",
            ))
        if listing.truncated:
            self.truncated_sections[section] = True
            self.emit_finding(finding(
                "DIRECTORY_TRUNCATED", severity="UNKNOWN", project_id=project_id,
                asset_kind=asset_kind or "directory", asset_id=asset_id,
                expected="complete directory enumeration",
                observed=f"limit={limit} entries reached with more entries remaining",
                evidence_source=safe_display_path(directory, self.root),
                impact="目录扫描被截断，不能宣称完整覆盖",
                details={"section": section, "limit": limit},
            ))
        return listing

    # -- emission ---------------------------------------------------------
    def emit_finding(self, item: Mapping[str, Any]) -> None:
        record = redact_value(dict(item))
        code = str(record.get("code") or "UNCLASSIFIED")
        severity = str(record.get("severity") or "ERROR")
        self.finding_counts[code] = self.finding_counts.get(code, 0) + 1
        self.finding_severity_counts[severity] = self.finding_severity_counts.get(severity, 0) + 1
        if len(self.sample_findings) < 30:
            self.sample_findings.append({
                "code": code, "severity": severity,
                "project_id": record.get("project_id", ""),
                "asset_kind": record.get("asset_kind", ""),
                "asset_id": record.get("asset_id", ""),
                "observed": record.get("observed", ""),
            })
        sort_key = canonical_json([code, record.get("project_id", ""), record.get("asset_kind", ""), record.get("asset_id", ""), record.get("expected", ""), record.get("observed", "")])
        self.output.sorter("findings").add({**record, "finding_key": sort_key}, key_field="finding_key")

    def emit_asset(self, record: Mapping[str, Any]) -> bool:
        if not self.filters.accepts_kind(str(record.get("kind") or "")):
            return True
        if self.max_items is not None and self.asset_count >= self.max_items:
            self.asset_truncated = True
            self.truncated_sections["assets"] = True
            return False
        self.output.add_sorted_stream("assets", record)
        self.asset_count += 1
        kind = str(record.get("kind") or "")
        self.asset_kind_counts[kind] = self.asset_kind_counts.get(kind, 0) + 1
        classification = str(record.get("classification") or "unknown_retain")
        self.asset_classification_counts[classification] = self.asset_classification_counts.get(classification, 0) + 1
        return True

    def emit_relationship(self, record: Mapping[str, Any]) -> None:
        if self.max_items is not None and self.relationship_count >= self.max_items * max(2, 1):
            self.relationship_truncated = True
            self.truncated_sections["relationships"] = True
            return
        rec = dict(record)
        rec["relationship_key"] = canonical_json([
            rec.get("relation"), rec.get("from_kind"), rec.get("from_id"),
            rec.get("to_kind"), rec.get("to_id"), rec.get("scope"), rec.get("qualifier"),
        ])
        self.output.add_sorted_stream("relationships", rec, key_field="relationship_key")
        self.relationship_count += 1
        relation_name = str(rec.get("relation") or "")
        self.relationship_type_counts[relation_name] = self.relationship_type_counts.get(relation_name, 0) + 1

    def relation(
        self,
        relation: str,
        from_kind: str,
        from_id: str,
        to_kind: str,
        to_id: str,
        *,
        scope: str,
        via: str,
        qualifier: Any = None,
        evidence_value: str = "recorded",
        details: Mapping[str, Any] | None = None,
    ) -> None:
        self.emit_relationship(relationship_record(
            relation=relation, from_kind=from_kind, from_id=from_id,
            to_kind=to_kind, to_id=to_id, scope=scope, via=via,
            qualifier=qualifier, evidence_value=evidence_value, details=details,
        ))

    def note_path(self, value: Any, *, source: str, project_id: str = "", asset_kind: str = "", asset_id: str = "") -> dict[str, Any]:
        info = classify_path(value)
        kind = info.get("kind")
        if kind in {"windows_absolute", "posix_absolute", "unc", "url"}:
            observed_path = str(info.get("value") or "")
            self.path_observation_count += 1
            key = canonical_json([source, asset_kind, asset_id, observed_path])
            if key not in self._path_findings_recent:
                if len(self._path_findings_recent) >= 256:
                    self._path_findings_recent.pop(next(iter(self._path_findings_recent)))
                self._path_findings_recent[key] = None
                self.emit_finding(finding(
                    "PATH_ABSOLUTE_REFERENCE", severity="INFO",
                    project_id=project_id, asset_kind=asset_kind, asset_id=asset_id,
                    expected="portable relative path or explicit mapping",
                    observed=f"{kind} via {source}",
                    evidence_source=source, details={"path_kind": kind, "observed_path": redact_text(observed_path)},
                ))
        return info

    def _content_evidence(
        self,
        *,
        project_id: str,
        asset_kind: str,
        asset_id: str,
        local_path: Path | None,
        recorded_sha: str,
        exists: bool | str,
        observed_size_hint: int | None,
        mismatch_code: str,
        evidence_source: str,
        legacy_recorded_default: str = "PASS",
    ) -> tuple[dict[str, Any], dict[str, str]]:
        """Build normalized historical/observed content evidence for one asset.

        Historical identity and this-run physical byte evidence stay independent.
        The actual digest is retained in state as ``observed_sha256`` and is never
        substituted for or written over the recorded database/manifest digest.
        """
        recorded = str(recorded_sha or "").strip().lower()
        hint = int(observed_size_hint) if isinstance(observed_size_hint, int) and not isinstance(observed_size_hint, bool) else None
        state: dict[str, Any] = {
            "recorded_sha256": recorded,
            "observed_sha256": None,
            "observed_size_bytes": hint,
            "content_check": "NOT_VERIFIED",
            "content_check_status": "NOT_RUN",
            "content_check_executed": False,
            "observed_digest_matches_recorded": None,
            "historical_identity_status": "NOT_CHECKED" if recorded else "NOT_PROVEN",
            "physical_bytes_status": "NOT_VERIFIED",
        }
        evidence: dict[str, str] = {
            "recorded_digest_consistent": legacy_recorded_default if recorded else "NOT_APPLICABLE",
            "bytes_verified": "NOT_VERIFIED",
        }
        if not self.content_check:
            return state, evidence
        if exists is not True or local_path is None:
            state["content_check_status"] = (
                "FILE_MISSING" if exists is False
                else "EXTERNAL_UNVERIFIED" if exists == "EXTERNAL_UNVERIFIED"
                else "NOT_RUN"
            )
            return state, evidence
        if self.content_budget_stopped:
            state["content_check_status"] = "BUDGET_EXHAUSTED"
            if recorded:
                evidence["recorded_digest_consistent"] = "UNKNOWN"
            return state, evidence
        patched_hash = None
        if audit_io.hash_file_with_budget is not _ORIGINAL_IO_HASH:
            patched_hash = audit_io.hash_file_with_budget
        elif hash_file_with_budget is not _ORIGINAL_INVENTORY_HASH:
            patched_hash = hash_file_with_budget

        def _inspect_once() -> dict[str, Any]:
            if patched_hash is not None:
                actual = str(patched_hash(local_path, self.root, self.content_budget) or "").strip().lower()
                return {"status": "OK", "sha256": actual, "size": observed_size_hint, "error": ""}
            return inspect_file_content(local_path, self.root, self.content_budget)

        try:
            result = _inspect_once()
        except ContentCheckBudgetExceeded:
            self.content_budget_stopped = True
            state["content_check_status"] = "BUDGET_EXHAUSTED"
            if recorded:
                evidence["recorded_digest_consistent"] = "UNKNOWN"
            self.emit_finding(finding(
                "CONTENT_CHECK_BUDGET_EXCEEDED", severity="UNKNOWN",
                project_id=project_id, asset_kind=asset_kind, asset_id=asset_id,
                expected="within --content-check budget", observed="budget exceeded",
                evidence_source=evidence_source,
                impact="后续文件未做字节验证，不得宣称全量内容验证",
            ))
            return state, evidence
        except PathSafetyError as error:
            state["content_check_status"] = "PATH_UNSAFE"
            if recorded:
                evidence["recorded_digest_consistent"] = "UNKNOWN"
            self.emit_finding(finding(
                "CONTENT_CHECK_PATH_UNSAFE", severity="UNKNOWN",
                project_id=project_id, asset_kind=asset_kind, asset_id=asset_id,
                expected="authorised regular file for content check", observed=error.code,
                evidence_source=evidence_source,
                impact="内容校验未执行，不能输出物理字节已验证",
            ))
            return state, evidence
        except OSError as error:
            state["content_check_status"] = "READ_FAILED"
            if recorded:
                evidence["recorded_digest_consistent"] = "UNKNOWN"
            self.emit_finding(finding(
                "CONTENT_CHECK_READ_FAILED", severity="UNKNOWN",
                project_id=project_id, asset_kind=asset_kind, asset_id=asset_id,
                expected="readable regular file for content check",
                observed=type(error).__name__, evidence_source=evidence_source,
                impact="内容校验失败，不能输出物理字节已验证",
            ))
            return state, evidence
        except Exception as error:
            state["content_check_status"] = "READ_FAILED"
            if recorded:
                evidence["recorded_digest_consistent"] = "UNKNOWN"
            self.emit_finding(finding(
                "CONTENT_CHECK_READ_FAILED", severity="UNKNOWN",
                project_id=project_id, asset_kind=asset_kind, asset_id=asset_id,
                expected="readable regular file for content check",
                observed=type(error).__name__, evidence_source=evidence_source,
                impact="内容校验失败，不能输出物理字节已验证",
            ))
            return state, evidence
        status = str(result.get("status") or "READ_FAILED")
        if status in {"PATH_UNSAFE", "READ_FAILED", "CHANGED_DURING_READ"}:
            state["content_check_status"] = status
            if recorded:
                evidence["recorded_digest_consistent"] = "UNKNOWN"
            code = {
                "PATH_UNSAFE": "CONTENT_CHECK_PATH_UNSAFE",
                "READ_FAILED": "CONTENT_CHECK_READ_FAILED",
                "CHANGED_DURING_READ": "CONTENT_CHECK_UNSTABLE",
            }[status]
            self.emit_finding(finding(
                code, severity="UNKNOWN",
                project_id=project_id, asset_kind=asset_kind, asset_id=asset_id,
                expected="stable readable file during content check",
                observed=str(result.get("error") or status),
                evidence_source=evidence_source,
                impact="内容校验未形成可信通过证据，不能宣称物理字节已验证",
            ))
            return state, evidence
        observed_sha = str(result.get("sha256") or "").strip().lower()
        observed_size = result.get("size")
        state["observed_sha256"] = observed_sha or None
        state["observed_size_bytes"] = int(observed_size) if isinstance(observed_size, int) else None
        state["content_check_executed"] = bool(observed_sha)
        state["physical_bytes_status"] = "VERIFIED" if observed_sha else "NOT_VERIFIED"
        if not observed_sha:
            state["content_check_status"] = "READ_FAILED"
            if recorded:
                evidence["recorded_digest_consistent"] = "UNKNOWN"
            return state, evidence
        if recorded:
            matches = observed_sha == recorded
            state["observed_digest_matches_recorded"] = matches
            state["historical_identity_status"] = "MATCHED" if matches else "CONFLICT"
            if matches:
                state["content_check"] = "PASS"
                state["content_check_status"] = "PASS"
                evidence["bytes_verified"] = "PASS"
                evidence["recorded_digest_consistent"] = "PASS"
            else:
                state["content_check"] = "FAIL"
                state["content_check_status"] = "FAIL"
                evidence["bytes_verified"] = "FAIL"
                evidence["recorded_digest_consistent"] = "FAIL"
                self.emit_finding(finding(
                    mismatch_code, severity="BLOCKER",
                    project_id=project_id, asset_kind=asset_kind, asset_id=asset_id,
                    expected=recorded, observed=observed_sha,
                    evidence_source=evidence_source,
                    impact="实际文件字节与历史记录摘要冲突",
                ))
        else:
            state["content_check"] = "PASS"
            state["content_check_status"] = "PASS"
            state["historical_identity_status"] = "NOT_PROVEN"
            evidence["bytes_verified"] = "PASS"
            evidence["recorded_digest_consistent"] = "NOT_APPLICABLE"
        return state, evidence

    # -- database helpers --------------------------------------------------
    def _open_db(self, path: Path, *, project_id: str = "", asset_kind: str = "database", asset_id: str = "", expected: bool = True):
        info = sqlite_metadata(path, self.root, frozen_copy=self.frozen_copy)
        key = str(path)
        self.db_infos[key] = info.metadata()
        if any(error for error in info.errors if error in {"DB_MISSING", "PATH_ESCAPE", "PATH_LINK_REJECTED", "DB_UNREADABLE", "WAL_OR_SIDECAR_UNVERIFIED", "SIDECAR_LINK_REJECTED"}):
            code = next(error for error in info.errors if error in {"DB_MISSING", "PATH_ESCAPE", "PATH_LINK_REJECTED", "DB_UNREADABLE", "WAL_OR_SIDECAR_UNVERIFIED", "SIDECAR_LINK_REJECTED"})
            if code == "DB_MISSING" and not expected:
                return None
            severity = "ERROR" if code == "DB_MISSING" else "BLOCKER"
            self.emit_finding(finding(
                "DB_MISSING" if code == "DB_MISSING" else code,
                severity=severity, project_id=project_id, asset_kind=asset_kind, asset_id=asset_id,
                expected="safe read-only SQLite database", observed=code,
                evidence_source=safe_display_path(path, self.root),
                impact="对应域无法完成只读检查", next_step="在独立授权下核对源数据库完整性；禁止自动创建、修复或升级",
            ))
            if code == "WAL_OR_SIDECAR_UNVERIFIED":
                self.consistency_notes.append({"path": safe_display_path(path, self.root), "state": "WAL_OR_SIDECAR_UNVERIFIED"})
            return None
        if info.errors and any(error.startswith("DB_CORRUPT") for error in info.errors):
            self.emit_finding(finding(
                "DB_CORRUPT", severity="BLOCKER", project_id=project_id, asset_kind=asset_kind, asset_id=asset_id,
                expected="valid SQLite", observed=",".join(info.errors),
                evidence_source=safe_display_path(path, self.root),
                impact="数据库可能损坏，不能认定数据完整", next_step="保留原文件并走独立备份/恢复评估，禁止自动修复",
            ))
            return None
        self.coverage_sections.add(self._section_for_kind(asset_kind))
        try:
            # Caller's finally block always closes this connection.
            return connect_readonly_sqlite(path, self.root, frozen_copy=self.frozen_copy)
        except AuditError as error:
            self.emit_finding(finding(
                error.code or "DB_UNREADABLE", severity="BLOCKER" if error.exit_code == 1 else "ERROR",
                project_id=project_id, asset_kind=asset_kind, asset_id=asset_id,
                expected="safe read-only SQLite database", observed=error.code,
                evidence_source=safe_display_path(path, self.root),
                impact="对应域无法完成只读检查", next_step="核对权限/损坏/WAL状态，禁止自动修复",
            ))
            return None
        except Exception as error:
            code = "DB_CORRUPT" if isinstance(error, Exception) else "DB_UNREADABLE"
            self.emit_finding(finding(
                "DB_CORRUPT" if "corrupt" in str(error).lower() or "malformed" in str(error).lower() else "DB_UNREADABLE",
                severity="BLOCKER", project_id=project_id, asset_kind=asset_kind, asset_id=asset_id,
                observed=type(error).__name__, evidence_source=safe_display_path(path, self.root),
            ))
            return None

    @staticmethod
    def _section_for_kind(kind: str) -> str:
        return {
            "material": "materials", "annotation": "annotations",
            "algorithm": "algorithms", "algorithm_version": "algorithms",
            "task": "tasks", "task_artifact": "tasks", "conversion_job": "conversions",
            "conversion_request_registration": "conversions",
            "conversion_request_closure": "conversions",
            "model_artifact": "conversions", "publication": "publications",
            "external_weight": "external_weights", "storage_source": "storage",
            "project": "projects", "annotation_candidate": "candidates",
        }.get(kind, kind or "instance")

    def _check_schema(
        self,
        db,
        *,
        tables: Iterable[str],
        columns: Mapping[str, Iterable[str]] | None = None,
        project_id: str = "",
        asset_kind: str = "database",
        asset_id: str = "",
        source: str = "",
    ) -> bool:
        problems = sqlite_required_schema(db, tables, columns)
        if problems:
            self.schema_problems.append({"source": source, "problems": problems})
            self.unsupported_sections.add(asset_kind or source)
            self.emit_finding(finding(
                "DB_SCHEMA_UNSUPPORTED", severity="ERROR",
                project_id=project_id, asset_kind=asset_kind, asset_id=asset_id,
                expected="supported schema containing required tables/columns",
                observed=",".join(problems[:12]), evidence_source=source,
                impact="该数据库无法按当前只读契约解析；不执行自动升级",
                next_step="核对历史版本或独立迁移评估；禁止自动迁移/补列",
                details={"problems": problems},
            ))
            return False
        return True

    def _deep_check(self, db, key: str, *, project_id: str, asset_kind: str, asset_id: str, source: str) -> None:
        if not self.deep_check:
            return
        self.db_infos[key]["deep_check"] = "performed"
        try:
            rows = db.execute("PRAGMA quick_check").fetchall()
            values = [str(row[0]) for row in rows]
            ok = values == ["ok"]
            self.db_infos[key]["deep_check_result"] = "ok" if ok else "failed"
            if not ok:
                self.emit_finding(finding(
                    "DB_DEEP_CHECK_FAILED", severity="BLOCKER",
                    project_id=project_id, asset_kind=asset_kind, asset_id=asset_id,
                    expected="SQLite quick_check ok", observed=values[0] if values else "unknown",
                    evidence_source=source, evidence_level="deep_check",
                ))
            else:
                self.emit_finding(finding(
                    "DB_DEEP_CHECK_PERFORMED", severity="INFO",
                    project_id=project_id, asset_kind=asset_kind, asset_id=asset_id,
                    expected="explicit deep check requested", observed="quick_check ok",
                    evidence_source=source, evidence_level="deep_check",
                    impact="仅证明 SQLite 轻量完整性检查通过，不替代业务/文件字节验证",
                ))
        except Exception as error:
            self.db_infos[key]["deep_check_result"] = f"error:{type(error).__name__}"
            self.emit_finding(finding(
                "DB_DEEP_CHECK_FAILED", severity="UNKNOWN",
                project_id=project_id, asset_kind=asset_kind, asset_id=asset_id,
                observed=type(error).__name__, evidence_source=source,
            ))

    # -- top-level collection ---------------------------------------------
    def collect(self) -> AuditResult:
        for item in self.extra_findings:
            self.emit_finding(item)
        if self.mapping is not None:
            for item in validate_mapping_rules(self.mapping):
                self.emit_finding(item)
        self._collect_project_registry()
        if getattr(self, "empty_instance", False):
            return self._finish()
        self._collect_global_storage_sources()
        self._collect_global_config_references()
        for project_id in self.project_ids:
            self._collect_project(project_id)
        self._collect_task_database()
        self._collect_model_artifacts()
        self._collect_external_publications()
        self._collect_external_weight_cache_orphans()
        if self.command != "trace":
            self._collect_cache_classification()
            self._collect_service_inventory()
        if self.preflight:
            self._collect_database_preflight()
        return self._finish()

    # -- global assets -----------------------------------------------------
    def _collect_global_storage_sources(self) -> None:
        path = self.root / "storage" / "storage_sources.sqlite3"
        db = self._open_db(path, asset_kind="storage_source", asset_id="storage_sources.sqlite3")
        if db is None:
            return
        try:
            if not self._check_schema(
                db,
                tables=("storage_sources",),
                columns={"storage_sources": ("id", "name", "type", "config_json", "secret_ref", "enabled", "is_default")},
                asset_kind="storage_source", asset_id="storage_sources.sqlite3",
                source="storage/storage_sources.sqlite3",
            ):
                return
            self._deep_check(db, str(path), project_id="", asset_kind="storage_source", asset_id="storage_sources.sqlite3", source="storage/storage_sources.sqlite3")
            after = ""
            while True:
                rows = db.execute(
                    "SELECT id,name,type,config_json,secret_ref,runtime_revision,enabled,is_default,health_status,health_message "
                    "FROM storage_sources WHERE id>? ORDER BY id LIMIT ?",
                    (after, self.page_size),
                ).fetchall()
                if not rows:
                    break
                for row in rows:
                    after = str(row["id"])
                    try:
                        config = json.loads(str(row["config_json"] or "{}"))
                    except (TypeError, ValueError):
                        config = {}
                        self.emit_finding(finding(
                            "STORAGE_SOURCE_CONFIG_INVALID", severity="ERROR",
                            asset_kind="storage_source", asset_id=str(row["id"]),
                            evidence_source="storage/storage_sources.sqlite3",
                        ))
                    if not isinstance(config, dict):
                        config = {}
                    root_value = config.get("root")
                    path_info = classify_path(root_value)
                    self.storage_sources[str(row["id"])] = {
                        "id": str(row["id"]), "type": str(row["type"] or ""),
                        "name": str(row["name"] or ""), "root": root_value,
                        "path_kind": path_info.get("kind"), "enabled": bool(row["enabled"]),
                        "is_default": bool(row["is_default"]),
                    }
                    sanitized_config = redact_value({k: v for k, v in config.items() if k not in {"secret", "password", "token", "api_key", "access_key", "secret_key"}})
                    self.emit_asset(asset_record(
                        kind="storage_source",
                        scope="platform:storage",
                        project_id="",
                        asset_id=str(row["id"]),
                        identity={"id": str(row["id"]), "name": str(row["name"] or ""), "type": str(row["type"] or "")},
                        state={
                            "enabled": bool(row["enabled"]), "is_default": bool(row["is_default"]),
                            "health_status": str(row["health_status"] or ""),
                            "secret_configured": bool(str(row["secret_ref"] or "").strip()),
                            "config": sanitized_config,
                        },
                        refs={"path_kind": path_info.get("kind"), "observed_path": redact_value(root_value)},
                        classification="must_copy",
                        evidence_map={
                            "record_exists": "PASS", "reference_resolved": "PASS",
                            "metadata_consistent": "PASS",
                            "recorded_digest_consistent": "NOT_APPLICABLE",
                        },
                        observed_path=str(root_value or ""),
                    ))
                    if path_info.get("kind") in {"windows_absolute", "posix_absolute", "unc"}:
                        if path_info["kind"] == "unc":
                            self.emit_finding(finding(
                                "EXTERNAL_STORAGE_UNVERIFIED", severity="UNKNOWN",
                                asset_kind="storage_source", asset_id=str(row["id"]),
                                expected="local storage root inside authorised migration scope",
                                observed="unc path", evidence_source="storage/storage_sources.sqlite3",
                            ))
                        self.note_path(root_value, source="storage_sources.config.root", asset_kind="storage_source", asset_id=str(row["id"]))
                if len(rows) < self.page_size:
                    break
        finally:
            db.close()

    def _collect_global_config_references(self) -> None:
        files = [
            ("external_algorithm_platform/config.json", "external_platform_config"),
            ("model_artifacts/config.json", "model_artifacts_config"),
            ("deploy_resources.json", "deploy_resources"),
            ("train_servers.json", "train_servers"),
            ("ultralytics_env.json", "ultralytics_env"),
            ("paddle_env.json", "paddle_env"),
            ("prelabel_services.json", "prelabel_services"),
            ("model_configs.json", "model_configs"),
            ("prompt_library.json", "prompt_library"),
        ]
        for relative, asset_id in files:
            path = self.root / relative
            if not path.exists():
                continue
            value, error = read_json_if_exists(path, self.root)
            if error:
                self.emit_finding(finding(
                    "CONFIG_UNREADABLE", severity="ERROR", asset_kind="config_reference", asset_id=relative,
                    expected="readable JSON", observed=error, evidence_source=relative,
                ))
                continue
            sanitized = redact_value(value)
            identity_digest = sha256_text(canonical_json(sanitized))
            connection_scope = ""
            if asset_id == "external_platform_config" and isinstance(value, Mapping):
                base_url = str(value.get("base_url") or "").strip().lower()
                connection_scope = "default" if not base_url else "conn-" + sha256_text(f"changlian|{base_url}")[:16]
            self.emit_asset(asset_record(
                kind="config_reference", scope="platform:config", project_id="", asset_id=asset_id,
                identity={"path": relative, "value_digest": identity_digest},
                state={"summary": sanitized if isinstance(sanitized, (dict, list)) else str(sanitized)[:500], "connection_scope": connection_scope},
                classification="must_copy",
                evidence_map={"record_exists": "PASS", "reference_resolved": "PASS", "metadata_consistent": "PASS", "recorded_digest_consistent": "PASS"},
                observed_path=relative,
            ))
            # extract explicit list configs into individual assets, with credentials masked
            if relative in {"deploy_resources.json", "train_servers.json"} and isinstance(value, list):
                kind = "deploy_resource" if relative == "deploy_resources.json" else "train_server"
                for index, row in enumerate(value):
                    if not isinstance(row, dict):
                        continue
                    rid = str(row.get("id") or f"entry-{index}")
                    self.emit_asset(asset_record(
                        kind=kind, scope="platform:resources", project_id="", asset_id=rid,
                        identity={"id": rid, "mode": str(row.get("mode") or ""), "kind": str(row.get("kind") or row.get("type") or "")},
                        state={"config": redact_value(row)},
                        classification="must_copy",
                        evidence_map={"record_exists": "PASS", "reference_resolved": "PASS", "metadata_consistent": "PASS"},
                        observed_path=relative,
                    ))
                    for key in ("base_url", "url", "endpoint", "api_base", "root", "local_path"):
                        if key in row:
                            self.note_path(row.get(key), source=f"{relative}.{key}", asset_kind=kind, asset_id=rid)

    def _collect_project_registry(self) -> None:
        path = self.root / "projects.json"
        registry: dict[str, dict[str, Any]] = {}
        value, error = read_json_if_exists(path, self.root)
        if not error and isinstance(value, list):
            for index, row in enumerate(value):
                if not isinstance(row, dict):
                    continue
                pid = str(row.get("id") or "").strip()
                if not pid:
                    self.emit_finding(finding(
                        "PROJECT_REGISTRY_INVALID_ENTRY", severity="ERROR",
                        expected="project registry entry with id", observed=f"index={index}",
                        evidence_source="projects.json",
                    ))
                    continue
                if not PROJECT_ID_RE.match(pid):
                    self.emit_finding(finding(
                        "PROJECT_REGISTRY_ID_INVALID", severity="ERROR", asset_kind="project", asset_id=pid,
                        evidence_source="projects.json",
                    ))
                    continue
                if pid in registry:
                    self.emit_finding(finding(
                        "PROJECT_REGISTRY_DUPLICATE_ID", severity="ERROR", asset_kind="project", asset_id=pid,
                        evidence_source="projects.json",
                    ))
                registry[pid] = row
        elif error and error != "NOT_FOUND":
            self.emit_finding(finding(
                "PROJECT_REGISTRY_UNREADABLE", severity="ERROR", asset_kind="project",
                observed=error, evidence_source="projects.json",
            ))
        elif error == "NOT_FOUND":
            self.emit_finding(finding(
                "PROJECT_REGISTRY_MISSING", severity="WARN", asset_kind="project",
                expected="projects.json registry", observed="missing", evidence_source="projects.json",
                impact="需按项目目录继续盘点并报告登记差异",
            ))
        self.project_registry = registry
        projects_dir = self.root / "projects"
        directory_ids: set[str] = set()
        if projects_dir.is_dir():
            listing = self._bounded_list(projects_dir, limit=5000, section="projects", asset_kind="project", asset_id="projects")
            for item in listing.items:
                if item.is_dir() and not is_link_like(item):
                    directory_ids.add(item.name)
        all_ids = set(registry) | directory_ids
        if self.filters.projects:
            selected = list(dict.fromkeys(self.filters.projects))
            for pid in selected:
                if pid not in all_ids:
                    self.emit_finding(finding(
                        "PROJECT_NOT_FOUND", severity="ERROR", project_id=pid, asset_kind="project", asset_id=pid,
                        expected="existing project in authorised data root", observed="missing",
                        evidence_source="projects.json/projects/",
                    ))
        else:
            selected = sorted(all_ids)
        self.project_ids = selected
        if not selected and not any((self.root / name).exists() for name in (
            "task_runtime", "storage", "model_artifacts",
            "external_algorithm_platform", "external_algorithm_publish",
        )) and not any((self.root / name).exists() for name in (
            "projects.json", "deploy_resources.json", "train_servers.json",
        )):
            self.empty_instance = True
            self.emit_finding(finding(
                "EMPTY_INSTANCE", severity="UNKNOWN",
                expected="recognised platform data root", observed="empty or no projects/global owners found",
                evidence_source="data_root",
                impact="空目录不能视为已完成检查或安全迁移实例",
                next_step="确认 --data-dir 指向真实平台数据目录",
            ))
            return

    def _collect_project(self, project_id: str) -> None:
        if not PROJECT_ID_RE.match(project_id):
            self.emit_finding(finding(
                "PROJECT_ID_INVALID", severity="ERROR", project_id=project_id,
                expected="safe project id", observed=project_id, evidence_source="projects/",
            ))
            return
        try:
            project_dir = safe_join(self.root / "projects", project_id)
        except PathSafetyError as error:
            self.emit_finding(finding(
                "PROJECT_PATH_UNSAFE", severity="BLOCKER", project_id=project_id,
                observed=error.code, evidence_source="projects/",
            ))
            return
        scope = f"project:{project_id}"
        registry_row = self.project_registry.get(project_id)
        meta, meta_error = read_json_if_exists(project_dir / "meta.json", self.root)
        meta_sha = ""
        if isinstance(meta, dict):
            meta_sha = sha256_text(canonical_json(redact_value(meta)))
        project_exists = project_dir.is_dir() and not is_link_like(project_dir)
        if not project_exists:
            self.emit_finding(finding(
                "PROJECT_DIRECTORY_MISSING", severity="ERROR", project_id=project_id,
                asset_kind="project", asset_id=project_id,
                expected="projects/<project_id>", observed="missing",
                evidence_source="projects/",
            ))
        self.emit_asset(asset_record(
            kind="project", scope=scope, project_id=project_id, asset_id=project_id,
            identity={
                "id": project_id,
                "registry_present": registry_row is not None,
                "meta_digest": meta_sha,
            },
            state={
                "directory_present": project_exists,
                "registry_present": registry_row is not None,
                "registry_fields": sorted(registry_row.keys()) if registry_row else [],
                "meta_present": isinstance(meta, dict),
                "meta_error": meta_error if meta_error != "NOT_FOUND" else "",
                "label_count": len(meta.get("labels") or []) if isinstance(meta, dict) else None,
                "name": str((meta or {}).get("name") or (registry_row or {}).get("name") or "") if isinstance(meta, dict) else str((registry_row or {}).get("name") or ""),
            },
            classification="must_copy",
            evidence_map={
                "record_exists": "PASS" if project_exists else "FAIL",
                "reference_resolved": "PASS" if project_exists else "FAIL",
                "metadata_consistent": "PASS" if meta_sha and registry_row is not None else ("UNKNOWN" if not meta_sha else "FAIL"),
                "recorded_digest_consistent": "PASS" if meta_sha else "NOT_APPLICABLE",
            },
            observed_path=f"projects/{project_id}",
        ))
        if project_exists and registry_row is None:
            self.emit_finding(finding(
                "PROJECT_NOT_REGISTERED", severity="WARN", project_id=project_id,
                asset_kind="project", asset_id=project_id,
                expected="project registered in projects.json", observed="directory only",
                evidence_source="projects.json/projects/",
            ))
        if registry_row is not None and not project_exists:
            self.emit_finding(finding(
                "PROJECT_DIRECTORY_MISSING_FOR_REGISTRY", severity="ERROR", project_id=project_id,
                asset_kind="project", asset_id=project_id,
                expected="project directory exists", observed="missing",
                evidence_source="projects.json",
            ))
        if meta_error and meta_error != "NOT_FOUND":
            self.emit_finding(finding(
                "PROJECT_META_UNREADABLE", severity="ERROR", project_id=project_id,
                asset_kind="project", asset_id=project_id, observed=meta_error,
                evidence_source=f"projects/{project_id}/meta.json",
            ))
        if project_exists:
            self._collect_project_domain_assets(project_id, project_dir, meta if isinstance(meta, dict) else {})

    def _collect_project_domain_assets(self, project_id: str, project_dir: Path, meta: Mapping[str, Any]) -> None:
        # Algorithm versions are read first so trace snapshots can be limited
        # to the versions in scope without reloading records later.
        self._collect_algorithms(project_id, project_dir)
        self._collect_snapshots_and_revisions(project_id, project_dir)
        self._collect_materials(project_id, project_dir)
        self._collect_annotations(project_id, project_dir)
        self._collect_conversions(project_id, project_dir)
        if self.command != "trace":
            self._collect_conversion_request_evidence(project_id, project_dir)
        if self.command != "trace":
            self._collect_import_workspace(project_id, project_dir)

    # -- project asset domains --------------------------------------------
    def _collect_snapshots_and_revisions(self, project_id: str, project_dir: Path) -> None:
        for folder, kind, id_field in (("snapshots", "training_snapshot", "snapshot_id"), ("dataset_revisions", "dataset_revision", "dataset_revision_id")):
            directory = project_dir / folder
            if not directory.is_dir():
                continue
            listing = self._bounded_list(directory, limit=5000, section=kind, project_id=project_id, asset_kind=kind, asset_id=folder)
            for path in listing.items:
                if not path.name.endswith(".json") or not path.is_file():
                    continue
                value, error = read_json_if_exists(path, self.root)
                if error:
                    asset_id = path.stem
                    self.emit_asset(asset_record(
                        kind=kind, scope=f"project:{project_id}", project_id=project_id, asset_id=asset_id,
                        identity={"file": path.name, "error": error},
                        state={"readable": False, "error": error},
                        classification="must_copy",
                        evidence_map={"record_exists": "PASS", "reference_resolved": "FAIL", "metadata_consistent": "UNKNOWN"},
                        observed_path=safe_display_path(path, self.root),
                    ))
                    self.emit_finding(finding(
                        "SNAPSHOT_UNREADABLE", severity="ERROR", project_id=project_id,
                        asset_kind=kind, asset_id=asset_id, observed=error,
                        evidence_source=safe_display_path(path, self.root),
                    ))
                    continue
                if not isinstance(value, dict):
                    continue
                asset_id = str(value.get(id_field) or path.stem)
                if self.command == "trace" and self.filters.versions:
                    if kind == "training_snapshot" and asset_id not in self.trace_snapshot_ids:
                        continue
                    if kind == "dataset_revision" and asset_id not in self.trace_dataset_revision_ids:
                        continue
                roles = {}
                images = value.get("images")
                if isinstance(images, list):
                    for row in images:
                        if isinstance(row, dict) and row.get("role"):
                            roles[str(row["role"])] = roles.get(str(row["role"]), 0) + 1
                ids = value.get("ids") if isinstance(value.get("ids"), dict) else {}
                roles = {str(role): len(list(members or [])) for role, members in ids.items()} or roles
                if isinstance(images, list):
                    for image in images:
                        if isinstance(image, Mapping) and image.get("role") in {"train", "validation", "test"} and not str(image.get("annotation_hash") or "").strip():
                            self.emit_finding(finding(
                                "FROZEN_GT_EVIDENCE_MISSING", severity="UNKNOWN",
                                project_id=project_id, asset_kind=kind, asset_id=asset_id,
                                expected="frozen snapshot image annotation_hash",
                                observed=f"missing annotation_hash for image {image.get('image_id') or ''}",
                                evidence_source=safe_display_path(path, self.root),
                                impact="历史训练 GT 身份不完整，不得用当前 GT 猜测",
                            ))
                label_schema = value.get("label_schema") if isinstance(value.get("label_schema"), list) else []
                identity = {
                    "id": asset_id,
                    "dataset_revision_id": str(value.get("dataset_revision_id") or ""),
                    "label_schema_digest": sha256_text(canonical_json(label_schema)),
                    "roles": roles,
                }
                # Validate snapshot self identity when the owner has a known
                # content identity function; do not re-hash source files.
                identity_consistent = True
                if kind == "training_snapshot":
                    try:
                        from ..snapshots import snapshot_content_matches_identity
                        identity_consistent = bool(snapshot_content_matches_identity(value, asset_id))
                    except Exception:
                        identity_consistent = None
                if identity_consistent is False:
                    self.emit_finding(finding(
                        "SNAPSHOT_IDENTITY_MISMATCH", severity="ERROR", project_id=project_id,
                        asset_kind=kind, asset_id=asset_id,
                        expected="snapshot content matches snapshot_id", observed="mismatch",
                        evidence_source=safe_display_path(path, self.root),
                    ))
                self.emit_asset(asset_record(
                    kind=kind, scope=f"project:{project_id}", project_id=project_id, asset_id=asset_id,
                    identity=identity,
                    state={
                        "schema_version": value.get("schema_version"),
                        "image_count": len(images) if isinstance(images, list) else None,
                        "role_counts": roles,
                        "frozen": kind == "training_snapshot",
                    },
                    classification="historical_evidence_dependency",
                    evidence_map={
                        "record_exists": "PASS", "reference_resolved": "PASS",
                        "metadata_consistent": "PASS" if identity_consistent is not False else "FAIL",
                        "recorded_digest_consistent": "PASS" if identity_consistent is True else "UNKNOWN",
                        "historical_evidence_complete": "PASS" if kind == "training_snapshot" else "UNKNOWN",
                    },
                    observed_path=safe_display_path(path, self.root),
                ))

    def _collect_algorithms(self, project_id: str, project_dir: Path) -> None:
        algorithms_db = project_dir / "algorithms.sqlite3"
        if not algorithms_db.is_file():
            self.emit_finding(finding(
                "DB_MISSING", severity="ERROR", project_id=project_id,
                asset_kind="algorithm", asset_id="algorithms.sqlite3",
                expected="algorithms.sqlite3", observed="missing",
                evidence_source=f"projects/{project_id}/algorithms.sqlite3",
            ))
        else:
            db = self._open_db(algorithms_db, project_id=project_id, asset_kind="algorithm", asset_id="algorithms.sqlite3")
            if db is not None:
                try:
                    if self._check_schema(
                        db, tables=("algorithms", "algorithm_versions"),
                        columns={
                            "algorithms": ("id", "project_id", "name", "source_type", "provider_type", "current_version_id", "payload_json"),
                            "algorithm_versions": ("id", "algorithm_id", "payload_json"),
                        }, project_id=project_id, asset_kind="algorithm", asset_id="algorithms.sqlite3",
                        source=f"projects/{project_id}/algorithms.sqlite3",
                    ):
                        self._deep_check(db, str(algorithms_db), project_id=project_id, asset_kind="algorithm", asset_id="algorithms.sqlite3", source=f"projects/{project_id}/algorithms.sqlite3")
                        meta_schema = None
                        if sqlite_table_exists(db, "algorithm_store_meta"):
                            row = db.execute("SELECT value FROM algorithm_store_meta WHERE key='schema_version'").fetchone()
                            if row:
                                try:
                                    meta_schema = int(row[0])
                                except ValueError:
                                    meta_schema = None
                        if meta_schema is not None and meta_schema > ALGORITHM_SCHEMA_VERSION:
                            self.emit_finding(finding(
                                "DB_SCHEMA_UNSUPPORTED", severity="ERROR", project_id=project_id,
                                asset_kind="algorithm", asset_id="algorithms.sqlite3",
                                expected=f"schema <= {ALGORITHM_SCHEMA_VERSION}", observed=str(meta_schema),
                                evidence_source=f"projects/{project_id}/algorithms.sqlite3",
                            ))
                        else:
                            self._read_algorithms(db, project_id, project_dir)
                finally:
                    db.close()
        # JSON legacy/backup presence and consistency summary; the SQLite
        # catalog is the current authority, JSON is historical evidence.
        json_path = project_dir / "algorithms.json"
        if json_path.exists():
            value, error = read_json_if_exists(json_path, self.root)
            if error:
                self.emit_finding(finding(
                    "ALGORITHMS_JSON_UNREADABLE", severity="WARN", project_id=project_id,
                    asset_kind="algorithm", asset_id="algorithms.json", observed=error,
                    evidence_source=f"projects/{project_id}/algorithms.json",
                ))
            elif isinstance(value, list):
                self.emit_asset(asset_record(
                    kind="algorithm_legacy_json", scope=f"project:{project_id}", project_id=project_id, asset_id="algorithms.json",
                    identity={"file": "algorithms.json", "algorithm_ids": sorted(str(row.get("id") or "") for row in value if isinstance(row, dict))},
                    state={"count": len(value), "authority": "legacy_not_primary"},
                    classification="historical_evidence_dependency",
                    evidence_map={"record_exists": "PASS", "reference_resolved": "PASS", "metadata_consistent": "PASS"},
                    observed_path=f"projects/{project_id}/algorithms.json",
                ))

    def _read_algorithms(self, db, project_id: str, project_dir: Path) -> None:
        scope = f"project:{project_id}"
        any_versions = False
        # coverage table lives in task DB; checked later through finding map
        after = ""
        algorithms_by_id: dict[str, dict[str, Any]] = {}
        while True:
            rows = db.execute(
                "SELECT id,project_id,name,source_type,provider_type,external_product_id,external_analysis_id,current_version_id,payload_json "
                "FROM algorithms WHERE id>? ORDER BY id LIMIT ?",
                (after, self.page_size),
            ).fetchall()
            if not rows:
                break
            for row in rows:
                after = str(row["id"])
                algo_id = str(row["id"])
                try:
                    payload = json.loads(str(row["payload_json"] or "{}"))
                except ValueError:
                    payload = {}
                if not self._algorithm_in_scope(algo_id, row):
                    continue
                algorithms_by_id[algo_id] = dict(row)
                self.emit_asset(asset_record(
                    kind="algorithm", scope=scope, project_id=project_id, asset_id=algo_id,
                    identity={
                        "id": algo_id, "project_id": project_id,
                        "source_type": str(row["source_type"] or "").upper(),
                        "provider_type": str(row["provider_type"] or "").upper(),
                        "external_product_id": str(row["external_product_id"] or ""),
                        "external_analysis_id": str(row["external_analysis_id"] or ""),
                    },
                    state={"name": str(row["name"] or ""), "current_version_id": str(row["current_version_id"] or ""), "payload_digest": sha256_text(canonical_json(redact_value(payload)))},
                    classification="must_copy",
                    evidence_map={"record_exists": "PASS", "reference_resolved": "PASS", "metadata_consistent": "PASS"},
                    observed_path=f"projects/{project_id}/algorithms.sqlite3",
                ))
            if len(rows) < self.page_size:
                break
        # versions keyset
        after = ""
        while True:
            rows = db.execute(
                "SELECT id,algorithm_id,version_name,training_job_id,frame_work,stored_path,model_name,artifact_verified,trainable,external_algo_version_id,payload_json "
                "FROM algorithm_versions WHERE id>? ORDER BY id LIMIT ?",
                (after, self.page_size),
            ).fetchall() if False else db.execute(
                "SELECT id,algorithm_id,version_name,training_job_id,framework,training_status,stored_path,model_name,artifact_verified,trainable,external_algo_version_id,payload_json "
                "FROM algorithm_versions WHERE id>? ORDER BY id LIMIT ?",
                (after, self.page_size),
            ).fetchall()
            if not rows:
                break
            for row in rows:
                after = str(row["id"])
                version_id = str(row["id"])
                algo_id = str(row["algorithm_id"])
                if algo_id not in algorithms_by_id:
                    continue
                if self.filters.versions and version_id not in self.filters.versions:
                    continue
                try:
                    payload = json.loads(str(row["payload_json"] or "{}"))
                except ValueError:
                    payload = {}
                if not isinstance(payload, dict):
                    payload = {}
                lineage = payload.get("training_lineage") if isinstance(payload.get("training_lineage"), Mapping) else {}
                base = lineage.get("base") if isinstance(lineage.get("base"), Mapping) else {}
                snapshot_id = str(payload.get("snapshot_id") or lineage.get("snapshot_id") or "")
                dataset_revision_id = str(payload.get("dataset_revision_id") or lineage.get("dataset_revision_id") or "")
                training_job_id = str(row["training_job_id"] or lineage.get("task_id") or payload.get("training_job_id") or "")
                stored_path = str(row["stored_path"] or payload.get("stored_path") or "")
                # Preserve parent lineage references as independent relationships.
                lineage_edges: list[dict[str, Any]] = []
                if base.get("algorithm_id") or base.get("version_id"):
                    lineage_edges.append({
                        "algorithm_id": str(base.get("algorithm_id") or algo_id),
                        "version_id": str(base.get("version_id") or ""),
                        "kind": "base",
                    })
                for inherited in lineage.get("model_ancestry") or []:
                    if isinstance(inherited, Mapping):
                        lineage_edges.append({
                            "algorithm_id": str(inherited.get("algorithm_id") or ""),
                            "version_id": str(inherited.get("version_id") or ""),
                            "kind": "inheritance",
                        })
                external_weights = payload.get("external_weights") if isinstance(payload.get("external_weights"), list) else []
                version_identity = {
                    "project_id": project_id,
                    "algorithm_id": algo_id,
                    "version_id": version_id,
                    "training_job_id": training_job_id,
                    "snapshot_id": snapshot_id,
                    "dataset_revision_id": dataset_revision_id,
                    "pretrained_sha256": str(payload.get("pretrained_sha256") or "").lower(),
                    "pretrained_source_weight_id": str(payload.get("pretrained_source_weight_id") or payload.get("external_weight_id") or ""),
                    "external_algo_version_id": str(row["external_algo_version_id"] or payload.get("external_algo_version_id") or ""),
                    "external_product_id": str(algorithms_by_id.get(algo_id, {}).get("external_product_id") or ""),
                    "external_analysis_id": str(algorithms_by_id.get(algo_id, {}).get("external_analysis_id") or ""),
                    "lineage": sorted([(str(edge["algorithm_id"]), str(edge["version_id"]), str(edge["kind"])) for edge in lineage_edges]),
                }
                any_versions = True
                if self.command == "trace":
                    if snapshot_id:
                        self.trace_snapshot_ids.add(snapshot_id)
                    if dataset_revision_id:
                        self.trace_dataset_revision_ids.add(dataset_revision_id)
                self.emit_asset(asset_record(
                    kind="algorithm_version", scope=scope, project_id=project_id, asset_id=f"{algo_id}:{version_id}",
                    identity=version_identity,
                    state={
                        "version_name": str(row["version_name"] or ""),
                        "framework": str(row["framework"] or ""),
                        "training_status": str(row["training_status"] or ""),
                        "artifact_verified": bool(row["artifact_verified"]) if row["artifact_verified"] is not None else None,
                        "trainable": bool(row["trainable"]) if row["trainable"] is not None else None,
                        "pretrained_ready": payload.get("pretrained_ready"),
                        "pretrained_security_status": payload.get("pretrained_security_status"),
                        "verified_model_shas": sorted(str(item.get("sha256") or "") for item in (payload.get("verified_models") or []) if isinstance(item, Mapping)),
                        "lineage": lineage_edges,
                    },
                    classification="must_copy",
                    evidence_map={
                        "record_exists": "PASS", "reference_resolved": "PASS",
                        "metadata_consistent": "PASS",
                        "recorded_digest_consistent": "PASS" if str(payload.get("pretrained_sha256") or "") else "NOT_APPLICABLE",
                    },
                    observed_path=f"projects/{project_id}/algorithms.sqlite3",
                ))
                self.relation("algorithm_has_version", "algorithm", f"{project_id}:{algo_id}", "algorithm_version", f"{project_id}:{algo_id}:{version_id}", scope=scope, via="algorithms.sqlite3")
                if training_job_id:
                    self.relation("version_trained_by_task", "algorithm_version", f"{project_id}:{algo_id}:{version_id}", "task", training_job_id, scope=scope, via="algorithm_versions.training_job_id", qualifier={"project_id": project_id})
                if snapshot_id:
                    self.relation("snapshot_frozen_for_version", "training_snapshot", snapshot_id, "algorithm_version", f"{project_id}:{algo_id}:{version_id}", scope=scope, via="algorithm_versions.payload_json", qualifier={"project_id": project_id})
                for edge in lineage_edges:
                    parent_algo = edge["algorithm_id"]
                    parent_version = edge["version_id"]
                    if not parent_version:
                        continue
                    self.relation("version_inherits_version", "algorithm_version", f"{project_id}:{algo_id}:{version_id}", "algorithm_version", f"{project_id}:{parent_algo}:{parent_version}", scope=scope, via="training_lineage", qualifier={"kind": edge["kind"]})
                    # Resolve in a later pass after all versions are loaded?
                    # Store a marker in state for safe post-check.
                # model files from explicit owner fields
                self._collect_model_files(project_id, algo_id, version_id, payload, stored_path, scope)
                # external weights
                weight_context = dict(payload)
                weight_context["external_product_id"] = str(algorithms_by_id.get(algo_id, {}).get("external_product_id") or payload.get("external_product_id") or "")
                weight_context["external_analysis_id"] = str(algorithms_by_id.get(algo_id, {}).get("external_analysis_id") or payload.get("external_analysis_id") or "")
                weight_context["external_algo_version_id"] = str(row["external_algo_version_id"] or payload.get("external_algo_version_id") or "")
                for weight in external_weights:
                    if isinstance(weight, Mapping):
                        self._collect_external_weight(project_id, algo_id, version_id, weight, weight_context, scope)
                # nested lineage keys not yet loaded: record for resolution in second pass
                for edge in lineage_edges:
                    if edge["version_id"] and edge["algorithm_id"] not in algorithms_by_id:
                        self.emit_finding(finding(
                            "MODEL_LINEAGE_CROSS_PROJECT_OR_MISSING", severity="UNKNOWN",
                            project_id=project_id, asset_kind="algorithm_version", asset_id=f"{algo_id}:{version_id}",
                            expected="same-project parent algorithm", observed=f"{edge['algorithm_id']}:{edge['version_id']}",
                            evidence_source="algorithms.sqlite3", impact="模型血缘关系无法确认，不猜测父版本",
                        ))
            if len(rows) < self.page_size:
                break
        # Second pass: validate lineage references among collected versions
        # (transient per-project graph; no cross-project retained cache).
        if any_versions:
            self._validate_lineage(project_id, db)

    def _algorithm_in_scope(self, algo_id: str, row: Mapping[str, Any]) -> bool:
        if self.filters.algorithms and algo_id not in self.filters.algorithms:
            return False
        return True

    def _validate_lineage(self, project_id: str, db) -> None:
        """Stream versions and validate lineage references and cycles.

        Only a bounded LRU-style cache of parsed edges is kept; the full
        version graph is never loaded into memory.
        """
        edge_cache: dict[tuple[str, str], list[tuple[str, str]]] = {}

        def remember(key: tuple[str, str], value: list[tuple[str, str]]) -> None:
            if key not in edge_cache and len(edge_cache) >= 512:
                edge_cache.pop(next(iter(edge_cache)))
            edge_cache[key] = value

        def children_for(algorithm_id: str, version_id: str) -> list[tuple[str, str]]:
            key = (algorithm_id, version_id)
            if key in edge_cache:
                return edge_cache[key]
            try:
                row = db.execute(
                    "SELECT payload_json FROM algorithm_versions WHERE id=? AND algorithm_id=? LIMIT 1",
                    (version_id, algorithm_id),
                ).fetchone()
            except Exception:
                row = None
            value: list[tuple[str, str]] = []
            if row is not None:
                try:
                    payload = json.loads(str(row["payload_json"] or "{}"))
                except ValueError:
                    payload = {}
                lineage = payload.get("training_lineage") if isinstance(payload, Mapping) else {}
                if isinstance(lineage, Mapping):
                    base = lineage.get("base") if isinstance(lineage.get("base"), Mapping) else {}
                    if base.get("version_id"):
                        value.append((str(base.get("algorithm_id") or algorithm_id), str(base.get("version_id") or "")))
                    for item in lineage.get("model_ancestry") or []:
                        if isinstance(item, Mapping) and item.get("version_id"):
                            value.append((str(item.get("algorithm_id") or algorithm_id), str(item.get("version_id") or "")))
            remember(key, value)
            return value

        def cycle_state(start_algo: str, start_version: str) -> str:
            start = (start_algo, start_version)
            path_set = {start}
            stack: list[tuple[tuple[str, str], list[tuple[str, str]], int]] = [
                (start, children_for(*start), 0)
            ]
            while stack:
                node, children, index = stack[-1]
                if index >= len(children):
                    stack.pop()
                    path_set.discard(node)
                    continue
                parent = children[index]
                stack[-1] = (node, children, index + 1)
                if parent in path_set:
                    return "cycle"
                if len(stack) >= 256:
                    return "depth"
                path_set.add(parent)
                stack.append((parent, children_for(*parent), 0))
            return ""

        after_id = ""
        while True:
            try:
                rows = db.execute(
                    "SELECT id,algorithm_id,payload_json FROM algorithm_versions "
                    "WHERE id>? ORDER BY id LIMIT ?",
                    (after_id, self.page_size),
                ).fetchall()
            except Exception as error:
                is_db_error = "DatabaseError" in type(error).__name__ or "OperationalError" in type(error).__name__
                self.emit_finding(finding(
                    "DB_CORRUPT" if is_db_error else "MODEL_LINEAGE_CHECK_FAILED",
                    severity="BLOCKER" if is_db_error else "UNKNOWN",
                    project_id=project_id, asset_kind="algorithm_version",
                    asset_id="algorithms.sqlite3",
                    expected="readable algorithm_versions for lineage validation",
                    observed=type(error).__name__,
                    evidence_source=f"projects/{project_id}/algorithms.sqlite3",
                ))
                return
            if not rows:
                break
            for row in rows:
                version_id = str(row["id"])
                algorithm_id = str(row["algorithm_id"])
                after_id = version_id
                if self.filters.algorithms and algorithm_id not in self.filters.algorithms:
                    continue
                if self.filters.versions and version_id not in self.filters.versions:
                    continue
                try:
                    payload = json.loads(str(row["payload_json"] or "{}"))
                except ValueError:
                    payload = {}
                lineage = payload.get("training_lineage") if isinstance(payload, Mapping) else {}
                children: list[tuple[str, str]] = []
                if isinstance(lineage, Mapping):
                    base = lineage.get("base") if isinstance(lineage.get("base"), Mapping) else {}
                    if base.get("version_id"):
                        children.append((str(base.get("algorithm_id") or algorithm_id), str(base.get("version_id") or "")))
                    for item in lineage.get("model_ancestry") or []:
                        if isinstance(item, Mapping) and item.get("version_id"):
                            children.append((str(item.get("algorithm_id") or algorithm_id), str(item.get("version_id") or "")))
                remember((algorithm_id, version_id), children)
                for parent_algo, parent_version in children:
                    if not parent_version:
                        continue
                    try:
                        exists_row = db.execute(
                            "SELECT 1 FROM algorithm_versions WHERE id=? AND algorithm_id=? LIMIT 1",
                            (parent_version, parent_algo),
                        ).fetchone()
                    except Exception:
                        exists_row = None
                    if exists_row is None:
                        self.emit_finding(finding(
                            "MODEL_LINEAGE_PARENT_MISSING", severity="UNKNOWN",
                            project_id=project_id, asset_kind="algorithm_version",
                            asset_id=f"{algorithm_id}:{version_id}",
                            expected="existing parent model version",
                            observed=f"{parent_algo}:{parent_version}",
                            evidence_source="algorithms.sqlite3",
                        ))
                state = cycle_state(algorithm_id, version_id)
                if state == "cycle":
                    self.emit_finding(finding(
                        "MODEL_LINEAGE_CYCLE", severity="UNKNOWN",
                        project_id=project_id, asset_kind="algorithm_version",
                        asset_id=f"{algorithm_id}:{version_id}",
                        expected="acyclic model ancestry", observed="cycle detected",
                        evidence_source="algorithms.sqlite3",
                        impact="血缘追溯安全停止该分支",
                    ))
                elif state == "depth":
                    self.emit_finding(finding(
                        "MODEL_LINEAGE_DEPTH_LIMIT", severity="UNKNOWN",
                        project_id=project_id, asset_kind="algorithm_version",
                        asset_id=f"{algorithm_id}:{version_id}",
                        expected="bounded acyclic lineage depth <= 256",
                        observed="lineage depth limit reached",
                        evidence_source="algorithms.sqlite3",
                        impact="血缘深度超限，追溯安全停止该分支",
                    ))
            if len(rows) < self.page_size:
                break

    def _collect_model_files(self, project_id: str, algo_id: str, version_id: str, payload: Mapping[str, Any], stored_path: str, scope: str) -> None:
        refs: list[tuple[str, str, Mapping[str, Any]]] = []
        if stored_path:
            refs.append(("stored_path", stored_path, {}))
        for key in ("pretrained_model_path", "best_path", "last_path"):
            if payload.get(key):
                refs.append((key, str(payload.get(key)), {}))
        for index, item in enumerate(payload.get("verified_models") or []):
            if isinstance(item, Mapping):
                path = str(item.get("path") or item.get("stored_path") or "")
                if path:
                    refs.append((f"verified_{index}", path, item))
        for index, (role, raw_path, extra) in enumerate(refs):
            path_class = classify_path(raw_path)
            kind = path_class["kind"]
            expected_exists = bool(stored_path) or role.startswith("verified_") or payload.get("pretrained_ready") is True
            local_path: Path | None = None
            observed_size_hint: int | None = None
            exists: bool | str = "UNKNOWN"
            error = ""
            if kind == "relative":
                try:
                    local_path = safe_join(self.root, raw_path)
                except PathSafetyError as exc:
                    error = exc.code
                else:
                    stat_info = safe_lstat(local_path, self.root)
                    exists = bool(stat_info and stat_info.get("exists") and stat_info.get("is_file"))
                    if stat_info and isinstance(stat_info.get("size"), int):
                        observed_size_hint = stat_info.get("size")
            elif kind == "posix_absolute" and Path(raw_path).is_absolute():
                # Only stat absolute paths that are actually inside the
                # explicitly authorised root; never inspect host external files.
                try:
                    candidate = Path(raw_path).resolve(strict=False)
                    if candidate == self.root or self.root in candidate.parents:
                        local_path = candidate
                        stat_info = safe_lstat(local_path, self.root)
                        exists = bool(stat_info and stat_info.get("exists") and stat_info.get("is_file"))
                        if stat_info and isinstance(stat_info.get("size"), int):
                            observed_size_hint = stat_info.get("size")
                    else:
                        exists = "UNKNOWN"
                except OSError:
                    exists = "UNKNOWN"
            elif kind == "windows_absolute":
                exists = "UNKNOWN"
            self.note_path(raw_path, source=f"algorithm_version.{role}", project_id=project_id, asset_kind="model_file", asset_id=f"{algo_id}:{version_id}:{role}:{index}")
            model_asset_id = f"{algo_id}:{version_id}:{role}:{index}"
            rec_sha = str(extra.get("sha256") or payload.get("pretrained_sha256") or "").lower()
            content_state, content_evidence = self._content_evidence(
                project_id=project_id,
                asset_kind="model_file",
                asset_id=model_asset_id,
                local_path=local_path,
                recorded_sha=rec_sha,
                exists=exists,
                observed_size_hint=observed_size_hint,
                mismatch_code="MODEL_FILE_DIGEST_CONFLICT",
                evidence_source=safe_display_path(local_path, self.root) if local_path is not None else raw_path,
            )
            if exists is False and expected_exists:
                self.emit_finding(finding(
                    "MODEL_FILE_MISSING", severity="ERROR",
                    project_id=project_id, asset_kind="model_file", asset_id=model_asset_id,
                    expected="existing model file", observed="missing", evidence_source=raw_path,
                    impact="模型版本对应文件可能丢失或路径依赖旧服务器",
                ))
            if exists == "UNKNOWN" and kind in {"windows_absolute", "posix_absolute", "unc", "url"}:
                self.emit_finding(finding(
                    "MODEL_PATH_EXTERNAL_UNVERIFIED", severity="UNKNOWN",
                    project_id=project_id, asset_kind="model_file", asset_id=model_asset_id,
                    expected="path inside authorised data root or explicit mapping",
                    observed=kind, evidence_source=raw_path,
                ))
            self.emit_asset(asset_record(
                kind="model_file", scope=scope, project_id=project_id, asset_id=model_asset_id,
                identity={
                    "algorithm_id": algo_id, "version_id": version_id, "role": role,
                    "sha256": rec_sha, "name": Path(raw_path.replace("\\", "/")).name,
                },
                state={
                    "exists": exists,
                    "size_bytes": extra.get("size_bytes") or extra.get("size"),
                    **content_state,
                },
                classification="must_copy",
                evidence_map={
                    "record_exists": "PASS" if exists is True else ("UNKNOWN" if exists == "UNKNOWN" else "FAIL"),
                    "reference_resolved": "PASS" if exists is True else ("UNKNOWN" if exists == "UNKNOWN" else "FAIL"),
                    "metadata_consistent": "PASS",
                    **content_evidence,
                },
                observed_path=raw_path,
                observed_sha256=content_state.get("observed_sha256"),
                observed_size_bytes=content_state.get("observed_size_bytes"),
            ))
            self.relation("version_has_model_file", "algorithm_version", f"{project_id}:{algo_id}:{version_id}", "model_file", model_asset_id, scope=scope, via="algorithm_versions", qualifier=role)

    def _collect_external_weight(self, project_id: str, algo_id: str, version_id: str, weight: Mapping[str, Any], version_payload: Mapping[str, Any], scope: str) -> None:
        weight_id = str(weight.get("weight_id") or weight.get("id") or "")
        if not weight_id:
            return
        cache_scope = str(weight.get("cache_scope") or "")
        content_key = str(weight.get("content_key") or "")
        asset_id = f"{algo_id}:{version_id}:{cache_scope}:{weight_id}:{content_key}"
        local_path_raw = str(weight.get("local_path") or "")
        local_sha = str(weight.get("local_sha256") or "").lower()
        local_verified_size = weight.get("local_verified_size")
        local_path_info = classify_path(local_path_raw) if local_path_raw else {"kind": "empty"}
        candidate: Path | None = None
        exists: bool | str = "MISSING"
        if local_path_raw:
            if local_path_info["kind"] == "relative":
                try:
                    candidate = safe_join(self.root, local_path_raw)
                except PathSafetyError:
                    candidate = None
            elif local_path_info["kind"] == "posix_absolute" and Path(local_path_raw).is_absolute():
                resolved = Path(local_path_raw).resolve(strict=False)
                if resolved == self.root or self.root in resolved.parents:
                    candidate = resolved
                else:
                    exists = "EXTERNAL_UNVERIFIED"
            elif local_path_info["kind"] == "windows_absolute":
                exists = "EXTERNAL_UNVERIFIED"
        if candidate is None and exists == "MISSING":
            # Try current and legacy cache layouts under data root only.
            for parts in (
                ("external_weight_downloads", cache_scope or "default", weight_id, content_key or "unverified"),
                ("external_weight_downloads", weight_id),
            ):
                if not parts[-1]:
                    continue
                try:
                    base = self.root
                    for part in parts:
                        base = safe_join(base, part)
                    if base.is_dir():
                        listing = self._bounded_list(base, limit=20, section="external_weight_files", project_id=project_id, asset_kind="external_weight", asset_id=asset_id)
                        for item in listing.items:
                            if item.is_file() and item.name.startswith("weight"):
                                candidate = item
                                break
                except PathSafetyError:
                    continue
                if candidate is not None:
                    break
        observed_size_hint: int | None = None
        if candidate is not None:
            stat_info = safe_lstat(candidate, self.root)
            if stat_info and stat_info.get("exists") and stat_info.get("is_file"):
                exists = True
                if isinstance(stat_info.get("size"), int):
                    observed_size_hint = stat_info.get("size")
                if local_verified_size is not None and int(local_verified_size) != int(stat_info.get("size") or 0):
                    self.emit_finding(finding(
                        "EXTERNAL_WEIGHT_SIZE_CONFLICT", severity="ERROR",
                        project_id=project_id, asset_kind="external_weight", asset_id=asset_id,
                        expected=str(local_verified_size), observed=str(stat_info.get("size")),
                        evidence_source=safe_display_path(candidate, self.root),
                    ))
            else:
                exists = False
        elif exists != "EXTERNAL_UNVERIFIED":
            exists = False
        content_state, content_evidence = self._content_evidence(
            project_id=project_id,
            asset_kind="external_weight",
            asset_id=asset_id,
            local_path=candidate,
            recorded_sha=local_sha,
            exists=exists,
            observed_size_hint=observed_size_hint,
            mismatch_code="WEIGHT_DIGEST_CONFLICT",
            evidence_source=safe_display_path(candidate, self.root) if candidate is not None else "algorithms.sqlite3.external_weights",
            legacy_recorded_default="UNKNOWN",
        )
        if exists is False:
            severity = "ERROR" if weight.get("pretrained_ready") is True or weight.get("security_status") == "VERIFIED" else "UNKNOWN"
            self.emit_finding(finding(
                "EXTERNAL_WEIGHT_LOCAL_MISSING", severity=severity,
                project_id=project_id, asset_kind="external_weight", asset_id=asset_id,
                expected="local external weight file", observed="missing",
                evidence_source="algorithms.sqlite3.external_weights",
                impact="外部权重记录存在但本地文件缺失；检查不会自动重新下载",
            ))
        elif exists == "EXTERNAL_UNVERIFIED":
            self.emit_finding(finding(
                "EXTERNAL_WEIGHT_PATH_UNVERIFIED", severity="UNKNOWN",
                project_id=project_id, asset_kind="external_weight", asset_id=asset_id,
                expected="path inside authorised data root", observed=local_path_info["kind"],
                evidence_source="algorithms.sqlite3.external_weights",
            ))
        self.note_path(local_path_raw, source="external_weights.local_path", project_id=project_id, asset_kind="external_weight", asset_id=asset_id)
        self.emit_asset(asset_record(
            kind="external_weight", scope=scope, project_id=project_id, asset_id=asset_id,
            identity={
                "project_id": project_id, "algorithm_id": algo_id, "version_id": version_id,
                "cache_scope": cache_scope, "weight_id": weight_id, "content_key": content_key,
                "local_sha256": local_sha, "local_verified_size": local_verified_size,
                "external_product_id": str(version_payload.get("external_product_id") or ""),
                "external_analysis_id": str(version_payload.get("external_analysis_id") or ""),
                "external_algo_version_id": str(version_payload.get("external_algo_version_id") or ""),
            },
            state={
                "exists": exists,
                "pretrained_ready": version_payload.get("pretrained_ready"),
                "external_weights_status": version_payload.get("external_weights_status"),
                "security_status": weight.get("security_status") or version_payload.get("pretrained_security_status"),
                **content_state,
            },
            classification="reference_required" if exists == "EXTERNAL_UNVERIFIED" else "must_copy",
            evidence_map={
                "record_exists": "PASS", "reference_resolved": "PASS" if exists is True else ("UNKNOWN" if exists == "EXTERNAL_UNVERIFIED" else "FAIL"),
                "metadata_consistent": "UNKNOWN",
                **content_evidence,
            },
            observed_path=local_path_raw or (safe_display_path(candidate, self.root) if candidate else ""),
            observed_sha256=content_state.get("observed_sha256"),
            observed_size_bytes=content_state.get("observed_size_bytes"),
        ))
        self.relation("version_uses_external_weight", "algorithm_version", f"{project_id}:{algo_id}:{version_id}", "external_weight", asset_id, scope=scope, via="algorithm_versions.external_weights", qualifier=weight_id)

    def _collect_materials(self, project_id: str, project_dir: Path) -> None:
        db_path = project_dir / "materials.sqlite3"
        if not db_path.is_file():
            self.emit_finding(finding(
                "DB_MISSING", severity="ERROR", project_id=project_id,
                asset_kind="material", asset_id="materials.sqlite3",
                expected="materials.sqlite3", observed="missing",
                evidence_source=f"projects/{project_id}/materials.sqlite3",
            ))
            return
        db = self._open_db(db_path, project_id=project_id, asset_kind="material", asset_id="materials.sqlite3")
        if db is None:
            return
        try:
            version_row = db.execute("PRAGMA user_version").fetchone()
            user_version = int(version_row[0]) if version_row and version_row[0] is not None else 0
            if user_version not in MATERIAL_READ_VERSIONS:
                self.emit_finding(finding(
                    "DB_SCHEMA_UNSUPPORTED", severity="ERROR", project_id=project_id,
                    asset_kind="material", asset_id="materials.sqlite3",
                    expected=f"material schema in {sorted(MATERIAL_READ_VERSIONS)}", observed=str(user_version),
                    evidence_source=f"projects/{project_id}/materials.sqlite3",
                    impact="不自动升级旧/新 schema",
                ))
                return
            if not self._check_schema(
                db, tables=("materials",),
                columns={"materials": ("id", "storage_source_id", "object_key", "content_sha256", "size_bytes", "processing_status", "payload_json")},
                project_id=project_id, asset_kind="material", asset_id="materials.sqlite3",
                source=f"projects/{project_id}/materials.sqlite3",
            ):
                return
            self._deep_check(db, str(db_path), project_id=project_id, asset_kind="material", asset_id="materials.sqlite3", source=f"projects/{project_id}/materials.sqlite3")
            after = ""
            while True:
                rows = db.execute(
                    "SELECT id,filename,storage_source_id,storage_type,object_key,content_sha256,size_bytes,processing_status,annotated,payload_json "
                    "FROM materials WHERE id>? ORDER BY id LIMIT ?",
                    (after, self.page_size),
                ).fetchall()
                if not rows:
                    break
                for row in rows:
                    after = str(row["id"])
                    image_id = str(row["id"])
                    if self.filters.materials and image_id not in self.filters.materials:
                        continue
                    try:
                        payload = json.loads(str(row["payload_json"] or "{}"))
                    except ValueError:
                        payload = {}
                    if not isinstance(payload, dict):
                        payload = {}
                    storage_id = str(row["storage_source_id"] or "default_local")
                    source_info = self.storage_sources.get(storage_id)
                    root_value = source_info.get("root") if source_info else None
                    local_path: Path | None = None
                    file_state: bool | str = "UNKNOWN"
                    path_kind = "unknown"
                    observed_size_hint: int | None = None
                    if storage_id == "default_local" or (source_info and source_info.get("type") == "local"):
                        if root_value:
                            root_class = classify_path(root_value)
                            path_kind = root_class["kind"]
                            if path_kind == "relative":
                                try:
                                    base = safe_join(self.root, root_value)
                                except PathSafetyError:
                                    base = None
                            elif path_kind in {"posix_absolute", "windows_absolute"}:
                                candidate_root = Path(str(root_value)).expanduser().resolve(strict=False)
                                base = candidate_root if (candidate_root == self.root or self.root in candidate_root.parents) else None
                            else:
                                base = None
                        else:
                            base = project_dir
                        if base is not None:
                            try:
                                local_path = safe_join(base, str(row["object_key"] or ""))
                            except PathSafetyError as exc:
                                local_path = None
                                file_state = "UNSAFE_PATH"
                                self.emit_finding(finding(
                                    "MATERIAL_OBJECT_PATH_UNSAFE", severity="BLOCKER",
                                    project_id=project_id, asset_kind="material", asset_id=image_id,
                                    observed=exc.code, evidence_source=f"projects/{project_id}/materials.sqlite3",
                                ))
                            if local_path is not None:
                                stat_info = safe_lstat(local_path, self.root)
                                file_state = bool(stat_info and stat_info.get("exists") and stat_info.get("is_file"))
                                if stat_info and isinstance(stat_info.get("size"), int):
                                    observed_size_hint = stat_info.get("size")
                                if file_state and row["size_bytes"] is not None and int(row["size_bytes"] or 0) != int(stat_info.get("size") or 0):
                                    self.emit_finding(finding(
                                        "MATERIAL_SIZE_MISMATCH", severity="ERROR",
                                        project_id=project_id, asset_kind="material", asset_id=image_id,
                                        expected=str(row["size_bytes"]), observed=str(stat_info.get("size")),
                                        evidence_source=safe_display_path(local_path, self.root),
                                    ))
                        else:
                            file_state = "EXTERNAL_UNVERIFIED"
                    else:
                        file_state = "EXTERNAL_UNVERIFIED"
                    if file_state is False:
                        self.emit_finding(finding(
                            "MATERIAL_FILE_MISSING", severity="ERROR",
                            project_id=project_id, asset_kind="material", asset_id=image_id,
                            expected="material bytes at storage source object_key", observed="missing",
                            evidence_source=f"projects/{project_id}/materials.sqlite3",
                            details={"storage_source_id": storage_id, "object_key": str(row["object_key"] or "")},
                            impact="取消失败/历史展示/重新训练将缺少原素材",
                        ))
                    elif file_state == "EXTERNAL_UNVERIFIED":
                        self.emit_finding(finding(
                            "EXTERNAL_STORAGE_UNVERIFIED", severity="UNKNOWN",
                            project_id=project_id, asset_kind="material", asset_id=image_id,
                            expected="migrated/reachable storage source", observed=f"source={storage_id};kind={path_kind}",
                            evidence_source=f"projects/{project_id}/materials.sqlite3",
                            impact="外部存储内容未核验，不能宣称完整",
                        ))
                    recorded_sha = str(row["content_sha256"] or "").lower()
                    content_state, content_evidence = self._content_evidence(
                        project_id=project_id,
                        asset_kind="material",
                        asset_id=image_id,
                        local_path=local_path,
                        recorded_sha=recorded_sha,
                        exists=file_state,
                        observed_size_hint=observed_size_hint,
                        mismatch_code="MATERIAL_DIGEST_CONFLICT",
                        evidence_source=safe_display_path(local_path, self.root) if local_path is not None else f"projects/{project_id}/materials.sqlite3",
                    )
                    classification = "must_copy"
                    if payload.get("retired") is True or payload.get("is_retired") is True:
                        classification = "historical_evidence_dependency"
                    self.emit_asset(asset_record(
                        kind="material", scope=f"project:{project_id}", project_id=project_id, asset_id=image_id,
                        identity={
                            "project_id": project_id, "image_id": image_id,
                            "content_sha256": recorded_sha,
                            "size_bytes": int(row["size_bytes"] or 0),
                            "storage_source_id": storage_id,
                            "object_type": str(row["storage_type"] or ""),
                        },
                        state={
                            "filename": str(row["filename"] or ""),
                            "processing_status": str(row["processing_status"] or ""),
                            "annotated": bool(row["annotated"]),
                            "object_key": str(row["object_key"] or ""),
                            "file_state": file_state,
                            "payload_flags": {k: payload.get(k) for k in ("retired", "is_retired", "dataset_id", "annotation_state") if k in payload},
                            **content_state,
                        },
                        refs={"storage_source_id": storage_id},
                        classification=classification,
                        evidence_map={
                            "record_exists": "PASS",
                            "reference_resolved": "PASS" if file_state is True else ("UNKNOWN" if file_state == "EXTERNAL_UNVERIFIED" else "FAIL"),
                            "metadata_consistent": "PASS" if file_state is not False else "UNKNOWN",
                            **content_evidence,
                        },
                        observed_path=safe_display_path(local_path, self.root) if local_path is not None else "",
                        observed_sha256=content_state.get("observed_sha256"),
                        observed_size_bytes=content_state.get("observed_size_bytes"),
                    ))
                    self.relation("material_stored_at", "material", f"{project_id}:{image_id}", "storage_source", storage_id, scope=f"project:{project_id}", via="materials.storage_source_id")
                if len(rows) < self.page_size:
                    break
            # retired material backup rows (historical protection)
            if sqlite_table_exists(db, "material_retirements"):
                self._collect_material_retirements(project_id, db)
        finally:
            db.close()

    def _collect_material_retirements(self, project_id: str, db) -> None:
        scope = f"project:{project_id}"
        if not sqlite_table_exists(db, "material_retirements"):
            return
        columns = set(sqlite_table_columns(db, "material_retirements"))
        select_cols = [name for name in ("task_id", "image_id", "actor_id", "storage_source_id", "object_key", "content_sha256", "retired_at", "reclamation_state", "reclaimed_bytes") if name in columns]
        if "task_id" not in columns or "image_id" not in columns:
            self.emit_finding(finding(
                "MATERIAL_RETIREMENT_SCHEMA_UNSUPPORTED", severity="UNKNOWN",
                project_id=project_id, asset_kind="retired_material",
                expected="task_id,image_id", observed="missing",
                evidence_source=f"projects/{project_id}/materials.sqlite3",
            ))
            return
        after_task, after_image = "", ""
        while True:
            rows = db.execute(
                f"SELECT {','.join(select_cols)} FROM material_retirements "
                "WHERE task_id>? OR (task_id=? AND image_id>?) ORDER BY task_id,image_id LIMIT ?",
                (after_task, after_task, after_image, self.page_size),
            ).fetchall()
            if not rows:
                break
            for row in rows:
                after_task, after_image = str(row["task_id"]), str(row["image_id"])
                if self.filters.materials and str(row["image_id"]) not in self.filters.materials:
                    continue
                asset_id = f"{row['task_id']}:{row['image_id']}"
                self.emit_asset(asset_record(
                    kind="retired_material", scope=scope, project_id=project_id, asset_id=asset_id,
                    identity={
                        "project_id": project_id, "task_id": str(row["task_id"]), "image_id": str(row["image_id"]),
                        "content_sha256": str(row["content_sha256"] or "") if "content_sha256" in row.keys() else "",
                    },
                    state={"reclamation_state": str(row["reclamation_state"] or "") if "reclamation_state" in row.keys() else ""},
                    classification="historical_evidence_dependency",
                    evidence_map={"record_exists": "PASS", "reference_resolved": "PASS", "metadata_consistent": "PASS", "historical_evidence_complete": "PASS"},
                    observed_path=f"projects/{project_id}/materials.sqlite3:material_retirements",
                ))
                if "storage_source_id" in row.keys():
                    self.relation("retired_material_stored_at", "retired_material", f"{project_id}:{asset_id}", "storage_source", str(row["storage_source_id"] or "default_local"), scope=scope, via="material_retirements")
            if len(rows) < self.page_size:
                break

    def _collect_annotations(self, project_id: str, project_dir: Path) -> None:
        scope = f"project:{project_id}"
        db_path = project_dir / "annotations.sqlite3"
        if not db_path.is_file():
            self.emit_finding(finding(
                "DB_MISSING", severity="ERROR", project_id=project_id,
                asset_kind="annotation", asset_id="annotations.sqlite3",
                expected="annotations.sqlite3", observed="missing",
                evidence_source=f"projects/{project_id}/annotations.sqlite3",
            ))
            return
        db = self._open_db(db_path, project_id=project_id, asset_kind="annotation", asset_id="annotations.sqlite3")
        if db is None:
            return
        try:
            version_row = db.execute("PRAGMA user_version").fetchone()
            user_version = int(version_row[0]) if version_row and version_row[0] is not None else 0
            if user_version not in {ANNOTATION_READ_VERSION}:
                self.emit_finding(finding(
                    "DB_SCHEMA_UNSUPPORTED", severity="ERROR", project_id=project_id,
                    asset_kind="annotation", asset_id="annotations.sqlite3",
                    expected=f"annotation schema {ANNOTATION_READ_VERSION}", observed=str(user_version),
                    evidence_source=f"projects/{project_id}/annotations.sqlite3",
                ))
                return
            if not self._check_schema(
                db, tables=("annotations",),
                columns={"annotations": ("image_id", "annotation_state", "version", "content_digest", "boxes_json")},
                project_id=project_id, asset_kind="annotation", asset_id="annotations.sqlite3",
                source=f"projects/{project_id}/annotations.sqlite3",
            ):
                return
            self._deep_check(db, str(db_path), project_id=project_id, asset_kind="annotation", asset_id="annotations.sqlite3", source=f"projects/{project_id}/annotations.sqlite3")
            after = ""
            while True:
                rows = db.execute(
                    "SELECT image_id,annotation_state,version,content_digest,updated_at FROM annotations "
                    "WHERE image_id>? ORDER BY image_id LIMIT ?",
                    (after, self.page_size),
                ).fetchall()
                if not rows:
                    break
                for row in rows:
                    after = str(row["image_id"])
                    image_id = str(row["image_id"])
                    if self.filters.materials and image_id not in self.filters.materials:
                        continue
                    self.emit_asset(asset_record(
                        kind="annotation", scope=scope, project_id=project_id, asset_id=image_id,
                        identity={
                            "project_id": project_id, "image_id": image_id,
                            "annotation_state": str(row["annotation_state"] or ""),
                            "version": int(row["version"] or 0),
                            "content_digest": str(row["content_digest"] or ""),
                        },
                        state={"annotation_state": str(row["annotation_state"] or ""), "version": int(row["version"] or 0), "updated_at": str(row["updated_at"] or "")},
                        classification="must_copy",
                        evidence_map={
                            "record_exists": "PASS", "reference_resolved": "PASS",
                            "metadata_consistent": "PASS",
                            "recorded_digest_consistent": "PASS" if str(row["content_digest"] or "") else "NOT_APPLICABLE",
                        },
                        observed_path=f"projects/{project_id}/annotations.sqlite3",
                    ))
                    self.relation("material_has_formal_gt", "material", f"{project_id}:{image_id}", "annotation", f"{project_id}:{image_id}", scope=scope, via="annotations.image_id", qualifier={"content_digest": str(row["content_digest"] or ""), "version": int(row["version"] or 0)})
                if len(rows) < self.page_size:
                    break
            # Formal candidate commit receipts in annotations DB (keyset paged).
            if sqlite_table_exists(db, "annotation_candidate_commits"):
                cols = set(sqlite_table_columns(db, "annotation_candidate_commits"))
                if {"task_id", "image_id"} <= cols:
                    after_task, after_image = "", ""
                    while True:
                        rows = db.execute(
                            "SELECT task_id,operation_id,image_id,receipt_json FROM annotation_candidate_commits "
                            "WHERE task_id>? OR (task_id=? AND image_id>?) "
                            "ORDER BY task_id,image_id LIMIT ?",
                            (after_task, after_task, after_image, self.page_size),
                        ).fetchall()
                        if not rows:
                            break
                        for row in rows:
                            after_task, after_image = str(row["task_id"]), str(row["image_id"])
                            task_id, image_id = after_task, after_image
                            self.emit_asset(asset_record(
                                kind="formal_candidate_commit", scope=scope, project_id=project_id,
                                asset_id=f"{task_id}:{image_id}",
                                identity={"project_id": project_id, "task_id": task_id, "operation_id": str(row["operation_id"] or ""), "image_id": image_id},
                                state={"receipt_digest": sha256_text(str(row["receipt_json"] or ""))},
                                classification="historical_evidence_dependency",
                                evidence_map={"record_exists": "PASS", "reference_resolved": "PASS", "metadata_consistent": "PASS", "historical_evidence_complete": "UNKNOWN"},
                                observed_path=f"projects/{project_id}/annotations.sqlite3:annotation_candidate_commits",
                            ))
                            self.relation("candidate_operation_committed_to_gt", "annotation_candidate", f"{project_id}:{task_id}:{image_id}", "annotation", f"{project_id}:{image_id}", scope=scope, via="annotation_candidate_commits", qualifier=str(row["operation_id"] or ""))
                            # Candidate store must exist for a committed candidate operation.
                            candidate_db = self.root / "task_runtime" / "artifacts" / task_id / "candidates" / "items.sqlite3"
                            if not candidate_db.is_file():
                                self.emit_finding(finding(
                                    "FORMAL_GT_CANDIDATE_AUDIT_MISSING", severity="ERROR",
                                    project_id=project_id, asset_kind="annotation", asset_id=image_id,
                                    expected="candidate store/receipt for formal candidate commit",
                                    observed=f"task={task_id} candidate store missing",
                                    evidence_source="annotations.sqlite3.annotation_candidate_commits",
                                    impact="正式 GT 的回执关联任务存在，但候选审核记录缺失",
                                ))
                        if len(rows) < self.page_size:
                            break
        finally:
            db.close()

    def _collect_conversions(self, project_id: str, project_dir: Path) -> None:
        scope = f"project:{project_id}"
        for sub in ("deployment/jobs", "deploy/jobs"):
            jobs_dir = project_dir / sub
            if not jobs_dir.is_dir():
                continue
            jobs_listing = self._bounded_list(jobs_dir, limit=5000, section="conversion_jobs", project_id=project_id, asset_kind="conversion_job", asset_id=sub)
            for job_dir in jobs_listing.items:
                if not job_dir.is_dir() or is_link_like(job_dir):
                    continue
                job_path = job_dir / "job.json"
                if not job_path.is_file():
                    self.emit_finding(finding(
                        "CONVERSION_JOB_METADATA_MISSING", severity="ERROR",
                        project_id=project_id, asset_kind="conversion_job", asset_id=job_dir.name,
                        expected="job.json", observed="missing",
                        evidence_source=safe_display_path(job_dir, self.root),
                    ))
                    continue
                value, error = read_json_if_exists(job_path, self.root)
                if error or not isinstance(value, dict):
                    self.emit_finding(finding(
                        "CONVERSION_JOB_UNREADABLE", severity="ERROR",
                        project_id=project_id, asset_kind="conversion_job", asset_id=job_dir.name,
                        observed=error or "not an object", evidence_source=safe_display_path(job_path, self.root),
                    ))
                    continue
                job_id = str(value.get("id") or job_dir.name)
                source_id = str(value.get("source_id") or "")
                source_trace = value.get("source_trace") if isinstance(value.get("source_trace"), Mapping) else {}
                source_algorithm = str(source_trace.get("algorithm_id") or source_trace.get("algorithm_asset_id") or "")
                source_version = str(source_trace.get("version_id") or source_trace.get("version") or "")
                if not source_algorithm or not source_version:
                    parts = source_id.split("::")
                    if len(parts) >= 3 and parts[0] == "version":
                        source_algorithm, source_version = parts[1], parts[2]
                if self.filters.versions and source_version not in self.filters.versions:
                    continue
                if self.filters.algorithms and source_algorithm not in self.filters.algorithms:
                    continue
                status = str(value.get("status") or "").lower()
                self.emit_asset(asset_record(
                    kind="conversion_job", scope=scope, project_id=project_id, asset_id=job_id,
                    identity={
                        "project_id": project_id, "job_id": job_id,
                        "source_id": source_id,
                        "source_algorithm_id": source_algorithm,
                        "source_version_id": source_version,
                        "target": str(value.get("target") or ""),
                        "resource_id": str(value.get("resource_id") or ""),
                        "request_id": str(value.get("request_id") or ""),
                        "request_identity": str(value.get("request_identity") or ""),
                    },
                    state={
                        "status": status, "stage": str(value.get("stage") or ""),
                        "progress": value.get("progress"),
                        "source_path": str(value.get("source_path") or ""),
                        "params": redact_value(value.get("params") or {}),
                    },
                    classification="must_copy" if status in {"done", "completed", "succeeded", "success"} else "historical_evidence_dependency",
                    evidence_map={
                        "record_exists": "PASS",
                        "reference_resolved": "PASS" if (not source_version or source_algorithm) else "UNKNOWN",
                        "metadata_consistent": "PASS",
                        "historical_evidence_complete": "UNKNOWN",
                    },
                    observed_path=safe_display_path(job_dir, self.root),
                ))
                if source_id:
                    self.relation("conversion_reads_source", "conversion_job", f"{project_id}:{job_id}", "algorithm_version", f"{project_id}:{source_algorithm}:{source_version}", scope=scope, via="deployment/jobs/job.json", qualifier={"source_id": source_id})
                if source_version and source_algorithm:
                    if not self._version_exists(project_id, source_algorithm, source_version):
                        self.emit_finding(finding(
                            "CONVERSION_SOURCE_MISSING", severity="ERROR",
                            project_id=project_id, asset_kind="conversion_job", asset_id=job_id,
                            expected=f"algorithm version {source_algorithm}:{source_version}", observed="missing",
                            evidence_source=safe_display_path(job_path, self.root),
                            impact="转换任务上游模型版本缺失或未在当前实例解析",
                        ))
                if status and status not in TERMINAL_CONVERSION_STATUSES:
                    self.activity_risks.add("ACTIVE_EXECUTION")
                    self.active_projects.add(project_id)
                    self.emit_finding(finding(
                        "ACTIVE_CONVERSION_JOB", severity="BLOCKER",
                        project_id=project_id, asset_kind="conversion_job", asset_id=job_id,
                        expected="terminal conversion job before migration", observed=status,
                        evidence_source=safe_display_path(job_path, self.root),
                        impact="转换任务可能仍在执行或等待结果",
                    ))
                # manifest artifacts
                manifest_path = job_dir / "artifacts" / "manifest.json"
                if manifest_path.is_file():
                    manifest, merror = read_json_if_exists(manifest_path, self.root)
                    if merror or not isinstance(manifest, dict):
                        self.emit_finding(finding(
                            "CONVERSION_MANIFEST_UNREADABLE", severity="ERROR",
                            project_id=project_id, asset_kind="conversion_job", asset_id=job_id,
                            observed=merror or "not an object", evidence_source=safe_display_path(manifest_path, self.root),
                        ))
                    else:
                        outputs = manifest.get("outputs") if isinstance(manifest.get("outputs"), list) else []
                        for index, output in enumerate(outputs):
                            if not isinstance(output, Mapping):
                                continue
                            rel = str(output.get("path") or output.get("rel") or "")
                            file_ok: bool | str = "UNKNOWN"
                            local_artifact: Path | None = None
                            if rel:
                                try:
                                    local_artifact = safe_join(job_dir / "artifacts", rel)
                                except PathSafetyError:
                                    self.emit_finding(finding(
                                        "CONVERSION_ARTIFACT_PATH_ESCAPE", severity="BLOCKER",
                                        project_id=project_id, asset_kind="conversion_job", asset_id=job_id,
                                        observed=rel, evidence_source=safe_display_path(manifest_path, self.root),
                                    ))
                                else:
                                    stat_info = safe_lstat(local_artifact, self.root)
                                    file_ok = bool(stat_info and stat_info.get("exists") and stat_info.get("is_file"))
                                    if file_ok is False:
                                        self.emit_finding(finding(
                                            "CONVERSION_ARTIFACT_MISSING", severity="ERROR",
                                            project_id=project_id, asset_kind="conversion_job", asset_id=job_id,
                                            expected="conversion output file", observed=rel,
                                            evidence_source=safe_display_path(manifest_path, self.root),
                                        ))
                                    elif file_ok is True:
                                        recorded = str(output.get("sha256") or "").lower()
                                        observed_size_hint = stat_info.get("size") if stat_info and isinstance(stat_info.get("size"), int) else None
                                        content_state, content_evidence = self._content_evidence(
                                            project_id=project_id,
                                            asset_kind="conversion_artifact_file",
                                            asset_id=f"{job_id}:{index}:{rel}",
                                            local_path=local_artifact,
                                            recorded_sha=recorded,
                                            exists=True,
                                            observed_size_hint=observed_size_hint,
                                            mismatch_code="CONVERSION_ARTIFACT_DIGEST_CONFLICT",
                                            evidence_source=safe_display_path(local_artifact, self.root) if local_artifact is not None else safe_display_path(manifest_path, self.root),
                                        )
                                        self.emit_asset(asset_record(
                                            kind="conversion_artifact_file", scope=scope, project_id=project_id,
                                            asset_id=f"{job_id}:{index}:{rel}",
                                            identity={"job_id": job_id, "path": rel, "sha256": recorded},
                                            state={
                                                "exists": True,
                                                "size_bytes": output.get("size_bytes") or output.get("size"),
                                                **content_state,
                                            },
                                            classification="must_copy",
                                            evidence_map={
                                                "record_exists": "PASS", "reference_resolved": "PASS",
                                                "metadata_consistent": "PASS",
                                                **content_evidence,
                                            },
                                            observed_path=safe_display_path(local_artifact, self.root),
                                            observed_sha256=content_state.get("observed_sha256"),
                                            observed_size_bytes=content_state.get("observed_size_bytes"),
                                        ))
                elif status in {"done", "completed", "succeeded", "success"}:
                    # Successful conversion without manifest source evidence is unknown, not silently accepted.
                    self.emit_finding(finding(
                        "CONVERSION_MANIFEST_MISSING", severity="UNKNOWN",
                        project_id=project_id, asset_kind="conversion_job", asset_id=job_id,
                        expected="artifacts/manifest.json", observed="missing for terminal job",
                        evidence_source=safe_display_path(job_dir, self.root),
                        impact="无法核对产物来源与验证证据",
                    ))

    def _collect_conversion_request_evidence(self, project_id: str, project_dir: Path) -> None:
        """Read-only inventory of formal conversion application evidence.

        Older instances may not have these directories; absence is normal and
        never a migration failure. Records are small formal business evidence,
        not cache; only a non-reversible digest is emitted (never actor plaintext).
        """
        scope = f"project:{project_id}"
        for folder, kind, schema, stamp_key in (
            ("request-registrations", "conversion_request_registration",
             "conversion-request-registration-v1", "registered_at"),
            ("request-closures", "conversion_request_closure",
             "conversion-request-closure-v1", "closed_at"),
        ):
            directory = project_dir / "deployment" / folder
            if not directory.exists():
                continue
            if is_link_like(directory) or not directory.is_dir():
                self.unsupported_sections.add(kind)
                self.emit_finding(finding(
                    "CONVERSION_REQUEST_EVIDENCE_DIRECTORY_INVALID", severity="ERROR",
                    project_id=project_id, asset_kind=kind, asset_id=folder,
                    expected="authorised regular directory",
                    observed=safe_display_path(directory, self.root),
                    evidence_source=safe_display_path(directory, self.root),
                ))
                continue
            listing = self._bounded_list(
                directory, limit=5000, section=kind, project_id=project_id,
                asset_kind=kind, asset_id=folder,
            )
            for path in listing.items:
                if not path.name.endswith(".json"):
                    continue
                if is_link_like(path) or not path.is_file():
                    self.emit_finding(finding(
                        "CONVERSION_REQUEST_EVIDENCE_CORRUPT", severity="ERROR",
                        project_id=project_id, asset_kind=kind, asset_id=path.stem,
                        expected="regular JSON evidence file", observed="not a regular file",
                        evidence_source=safe_display_path(path, self.root),
                    ))
                    continue
                value, error = read_json_if_exists(path, self.root)
                validation_error = ""
                if error or not isinstance(value, Mapping):
                    validation_error = error or "not an object"
                else:
                    required = {"schema", "project_id", "request_id", "job_id", "request_identity",
                                "source_id", "target", "resource_id", "actor_id", stamp_key}
                    if not required <= set(value):
                        validation_error = "missing required identity fields"
                    elif value.get("schema") != schema:
                        validation_error = "schema mismatch"
                    elif value.get("project_id") != project_id or value.get("job_id") != path.stem:
                        validation_error = "project_id or job_id mismatch"
                    elif not re.fullmatch(r"[A-Za-z0-9_-]{12,80}", str(value.get("request_id") or "")):
                        validation_error = "invalid request_id"
                    elif not re.fullmatch(r"[0-9a-f]{64}", str(value.get("request_identity") or "")):
                        validation_error = "invalid request_identity"
                    elif not all(isinstance(value.get(field), str) for field in
                                 ("source_id", "target", "resource_id", "actor_id", stamp_key)):
                        validation_error = "invalid field types"
                    elif not all(str(value.get(field) or "").strip() for field in
                                 ("actor_id", stamp_key, "request_id", "request_identity")):
                        validation_error = "missing actor or timestamp identity"
                    else:
                        expected_job_id = hashlib.sha256(
                            f"conversion\x00{project_id}\x00{value['request_id']}".encode("utf-8")
                        ).hexdigest()[:24]
                        if expected_job_id != path.stem:
                            validation_error = "request_id/job_id digest mismatch"
                evidence_source = safe_display_path(path, self.root)
                asset_id = path.stem
                if validation_error:
                    self.emit_asset(asset_record(
                        kind=kind, scope=scope, project_id=project_id, asset_id=asset_id,
                        identity={
                            "project_id": project_id, "job_id": asset_id,
                            "record_kind": folder, "error": validation_error,
                        },
                        state={"readable": False, "error": validation_error},
                        classification="must_copy",
                        evidence_map={"record_exists": "PASS", "metadata_consistent": "FAIL"},
                        observed_path=evidence_source,
                    ))
                    self.emit_finding(finding(
                        "CONVERSION_REQUEST_EVIDENCE_CORRUPT"
                        if error or not isinstance(value, Mapping) or validation_error in
                        {"missing required identity fields", "schema mismatch", "invalid field types",
                         "missing actor or timestamp identity"}
                        else "CONVERSION_REQUEST_EVIDENCE_IDENTITY_MISMATCH",
                        severity="ERROR", project_id=project_id,
                        asset_kind=kind, asset_id=asset_id,
                        expected="valid conversion application evidence",
                        observed=validation_error, evidence_source=evidence_source,
                        impact="正式申请登记/关闭证据损坏或身份不一致，迁移后必须保留并核对",
                    ))
                    continue
                digest = sha256_text(canonical_json(dict(value)))
                self.emit_asset(asset_record(
                    kind=kind, scope=scope, project_id=project_id, asset_id=asset_id,
                    identity={
                        "project_id": project_id,
                        "job_id": asset_id,
                        "record_kind": folder,
                        "request_id": str(value.get("request_id") or ""),
                        "request_identity": str(value.get("request_identity") or ""),
                        "source_id": str(value.get("source_id") or ""),
                        "target": str(value.get("target") or ""),
                        "resource_id": str(value.get("resource_id") or ""),
                        "sha256": digest,
                    },
                    state={
                        "readable": True,
                        "schema": schema,
                        "recorded_at": str(value.get(stamp_key) or ""),
                    },
                    classification="must_copy",
                    evidence_map={"record_exists": "PASS", "metadata_consistent": "PASS"},
                    observed_path=evidence_source,
                ))

    def _version_exists(self, project_id: str, algorithm_id: str, version_id: str) -> bool:
        """Bounded read-only version lookup; cache never grows without limit."""
        key = f"{project_id}:{algorithm_id}:{version_id}"
        if key in self._version_exists_cache:
            return self._version_exists_cache[key]
        result = False
        try:
            project_dir = safe_join(self.root / "projects", project_id)
            db_path = project_dir / "algorithms.sqlite3"
            if db_path.is_file():
                with open_readonly_sqlite(db_path, self.root, frozen_copy=self.frozen_copy) as adb:
                    if sqlite_table_exists(adb, "algorithm_versions"):
                        result = adb.execute(
                            "SELECT 1 FROM algorithm_versions WHERE id=? AND algorithm_id=? LIMIT 1",
                            (version_id, algorithm_id),
                        ).fetchone() is not None
        except (AuditError, OSError):
            result = False
        if len(self._version_exists_cache) >= 512:
            self._version_exists_cache.pop(next(iter(self._version_exists_cache)))
        self._version_exists_cache[key] = result
        return result

    def _artifact_exists(self, artifact_id: str) -> bool | None:
        """Bounded read-only model artifact lookup; None means unverifiable."""
        if not artifact_id:
            return None
        if artifact_id in self._artifact_exists_cache:
            return self._artifact_exists_cache[artifact_id]
        result: bool | None = None
        try:
            db_path = self.root / "model_artifacts" / "artifacts.sqlite3"
            if db_path.is_file():
                with open_readonly_sqlite(db_path, self.root, frozen_copy=self.frozen_copy) as adb:
                    if sqlite_table_exists(adb, "model_artifacts"):
                        result = adb.execute(
                            "SELECT 1 FROM model_artifacts WHERE artifact_id=? LIMIT 1",
                            (artifact_id,),
                        ).fetchone() is not None
        except (AuditError, OSError):
            result = None
        if len(self._artifact_exists_cache) >= 512:
            self._artifact_exists_cache.pop(next(iter(self._artifact_exists_cache)))
        self._artifact_exists_cache[artifact_id] = result
        return result

    def _collect_import_workspace(self, project_id: str, project_dir: Path) -> None:
        """Check ZIP upload sessions and import jobs against their real lifecycle.

        Reads only metadata JSON (never part contents) and never mutates,
        recovers, cancels, completes or redispatches ZIP work.
        """
        scope = f"project:{project_id}"
        jobs_dir = project_dir / "import_jobs"
        terminal_zip = {"done", "failed", "cancelled", "canceled"}
        active_zip = {"uploading", "paused", "merging", "validating", "selecting", "queued", "waiting", "running"}
        upload_statuses = {"uploading", "paused", "completed", "cancelled", "canceled", "failed"}

        def read_job_file(job_json: Path) -> tuple[dict[str, Any] | None, str]:
            if not job_json.is_file():
                return None, "NOT_FOUND"
            value, error = read_json_if_exists(job_json, self.root)
            if error:
                return None, error
            if not isinstance(value, dict):
                return None, "NOT_OBJECT"
            return value, ""

        def find_job_path(job_id: str) -> tuple[Path | None, bool]:
            if not job_id or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", job_id):
                return None, False
            try:
                active = safe_join(jobs_dir, f"{job_id}/job.json")
            except PathSafetyError:
                active = None
            if active is not None and active.is_file():
                return active, False
            try:
                archived = safe_join(jobs_dir, f".history/{job_id}/job.json")
            except PathSafetyError:
                archived = None
            if archived is not None and archived.is_file():
                return archived, True
            return None, False

        def process_job(job_dir: Path, directory_name: str, *, archived: bool) -> None:
            job_json = job_dir / "job.json"
            source = safe_display_path(job_json if job_json.exists() else job_dir, self.root)
            if not job_json.is_file():
                self.emit_finding(finding(
                    "ZIP_ARCHIVED_JOB_MISSING" if archived else "ZIP_JOB_METADATA_MISSING",
                    severity="UNKNOWN" if archived else "ERROR",
                    project_id=project_id, asset_kind="zip_import_job", asset_id=directory_name,
                    expected="job.json in ZIP job directory", observed="missing",
                    evidence_source=source, impact="ZIP 任务记录无法核验",
                ))
                return
            value, error = read_job_file(job_json)
            if value is None:
                self.emit_finding(finding(
                    "ZIP_ARCHIVED_JOB_CORRUPT" if archived else "ZIP_JOB_CORRUPT",
                    severity="UNKNOWN" if archived else "ERROR",
                    project_id=project_id, asset_kind="zip_import_job", asset_id=directory_name,
                    expected="valid ZIP job JSON object", observed=error or "invalid",
                    evidence_source=source, impact="ZIP 任务元数据损坏，不能判断其真实阶段",
                ))
                self.emit_asset(asset_record(
                    kind="zip_import_job", scope=scope, project_id=project_id, asset_id=directory_name,
                    identity={"project_id": project_id, "job_id": directory_name, "archived": archived, "parse_error": error or "invalid"},
                    state={"readable": False, "error": error or "invalid"},
                    classification="unknown_retain",
                    evidence_map={"record_exists": "PASS", "reference_resolved": "FAIL", "metadata_consistent": "UNKNOWN"},
                    observed_path=source,
                ))
                if not archived:
                    self.activity_risks.add("INSUFFICIENT_EVIDENCE")
                return
            job_id = str(value.get("id") or directory_name)
            if job_id != directory_name:
                self.emit_finding(finding(
                    "ZIP_JOB_IDENTITY_MISMATCH", severity="ERROR",
                    project_id=project_id, asset_kind="zip_import_job", asset_id=directory_name,
                    expected=f"directory job id {directory_name}", observed=job_id,
                    evidence_source=source, impact="ZIP 任务目录与任务身份不一致",
                ))
            if value.get("project_id") is not None and str(value.get("project_id")) != project_id:
                self.emit_finding(finding(
                    "ZIP_JOB_PROJECT_MISMATCH", severity="ERROR",
                    project_id=project_id, asset_kind="zip_import_job", asset_id=job_id,
                    expected=f"project {project_id}", observed=str(value.get("project_id")),
                    evidence_source=source, impact="ZIP 任务项目归属不一致",
                ))
            status = str(value.get("status") or "").strip().lower()
            cancel_requested = bool(value.get("cancel_requested"))
            if archived:
                active = False
            elif status in terminal_zip:
                active = False
            elif status in active_zip:
                active = True
            elif status == "":
                active = True
                self.emit_finding(finding(
                    "ZIP_JOB_STATUS_UNKNOWN", severity="UNKNOWN",
                    project_id=project_id, asset_kind="zip_import_job", asset_id=job_id,
                    expected="known ZIP task status", observed="empty", evidence_source=source,
                    impact="未知任务状态按可能仍会执行处理",
                ))
            else:
                active = True
                self.emit_finding(finding(
                    "ZIP_JOB_STATUS_UNKNOWN", severity="UNKNOWN",
                    project_id=project_id, asset_kind="zip_import_job", asset_id=job_id,
                    expected="known ZIP task status", observed=status, evidence_source=source,
                    impact="未知任务状态按可能仍会执行处理",
                ))
            # cancel_requested takes precedence for non-terminal/cancelling jobs.
            if cancel_requested and status not in {"cancelled", "canceled"}:
                active = True
                self.emit_finding(finding(
                    "ZIP_CANCEL_REQUESTED_ACTIVE", severity="UNKNOWN" if archived else "BLOCKER",
                    project_id=project_id, asset_kind="zip_import_job", asset_id=job_id,
                    expected="finished cancellation or no pending cancel intent",
                    observed=f"cancel_requested=true;status={status or 'empty'}",
                    evidence_source=source,
                    impact="取消意图未完成，任务可能仍会清理/写入分片或收敛状态",
                ))
            if archived and (active or cancel_requested):
                self.emit_finding(finding(
                    "ZIP_ARCHIVED_JOB_NONTERMINAL", severity="UNKNOWN",
                    project_id=project_id, asset_kind="zip_import_job", asset_id=job_id,
                    expected="archived history job in terminal state",
                    observed=f"status={status};cancel_requested={cancel_requested}",
                    evidence_source=source, impact="历史归档中仍存在非终态/取消意图信息",
                ))
            # Cross-check the referenced upload session only for active jobs;
            # terminal history legitimately may have cleaned temporary sessions.
            session_id = str(value.get("upload_session_id") or "")
            if not session_id and not archived and status in {"uploading", "paused"}:
                self.emit_finding(finding(
                    "ZIP_UPLOAD_SESSION_MISSING", severity="ERROR",
                    project_id=project_id, asset_kind="zip_import_job", asset_id=job_id,
                    expected="upload_session_id for active upload task",
                    observed="upload_session_id missing", evidence_source=source,
                    impact="业务任务缺少必要上传会话引用，无法安全继续或核对上传",
                ))
            elif not session_id and not archived and status in {"merging", "validating", "selecting", "queued", "waiting", "running"}:
                self.emit_finding(finding(
                    "ZIP_FINALIZING_UPLOAD_SESSION_MISSING", severity="UNKNOWN",
                    project_id=project_id, asset_kind="zip_import_job", asset_id=job_id,
                    expected="upload_session_id or confirmed cleanup evidence",
                    observed="upload_session_id missing during finalization", evidence_source=source,
                    impact="合并/校验/导入阶段缺少会话引用，需按生命周期核实",
                ))
            if session_id:
                try:
                    upload_json_for_job = safe_join(project_dir / "import_uploads" / session_id, "upload.json")
                except PathSafetyError:
                    upload_json_for_job = None
                upload_exists = bool(upload_json_for_job and upload_json_for_job.is_file())
                if not upload_exists and not archived and status in {"uploading", "paused"}:
                    self.emit_finding(finding(
                        "ZIP_UPLOAD_SESSION_MISSING", severity="ERROR",
                        project_id=project_id, asset_kind="zip_import_job", asset_id=job_id,
                        expected=f"upload session {session_id} for active upload task",
                        observed="upload.json missing", evidence_source=source,
                        impact="业务任务引用必要上传会话但会话缺失，无法安全继续上传",
                    ))
                elif not upload_exists and not archived and status in {"merging", "validating", "selecting", "queued", "waiting", "running"}:
                    self.emit_finding(finding(
                        "ZIP_FINALIZING_UPLOAD_SESSION_MISSING", severity="UNKNOWN",
                        project_id=project_id, asset_kind="zip_import_job", asset_id=job_id,
                        expected=f"upload session evidence {session_id} or confirmed cleanup",
                        observed="upload.json missing during finalization", evidence_source=source,
                        impact="合并/校验/导入阶段缺少会话证据，需按生命周期核实",
                    ))
                if upload_exists and session_id:
                    self.relation(
                        "zip_job_uses_upload_session", "zip_import_job", job_id,
                        "zip_upload_session", session_id, scope=scope,
                        via="import_jobs/job.json.upload_session_id", qualifier=job_id,
                    )
            self.emit_asset(asset_record(
                kind="zip_import_job",
                scope=scope, project_id=project_id,
                asset_id=f"{job_id}:history" if archived else job_id,
                identity={
                    "project_id": project_id, "job_id": job_id,
                    "status": status, "archived": archived,
                    "file_name": str(value.get("file_name") or ""),
                    "upload_session_id": session_id,
                },
                state={
                    "status": status, "cancel_requested": cancel_requested,
                    "progress": value.get("progress"),
                    "history_hidden": bool(value.get("history_hidden")),
                    "finalize_execution_owner": str(value.get("finalize_execution_owner") or ""),
                },
                classification="active_dependency" if active else "historical_evidence_dependency",
                evidence_map={
                    "record_exists": "PASS", "reference_resolved": "PASS" if (not active or archived or not session_id or upload_exists) else "FAIL",
                    "metadata_consistent": "PASS" if job_id == directory_name else "FAIL",
                    "historical_evidence_complete": "UNKNOWN",
                },
                observed_path=source,
            ))
            if active and not archived:
                self.activity_risks.add("ACTIVE_EXECUTION")
                self.active_projects.add(project_id)
                self.emit_finding(finding(
                    "ZIP_TASK_INCOMPLETE", severity="BLOCKER",
                    project_id=project_id, asset_kind="zip_import_job", asset_id=job_id,
                    expected="terminal ZIP job before migration",
                    observed=f"status={status};cancel_requested={cancel_requested}",
                    evidence_source=source,
                    impact="ZIP 上传/合并/校验任务未完成，切换后可能丢失或重复",
                ))

        if jobs_dir.is_dir():
            jobs_listing = self._bounded_list(
                jobs_dir, limit=5000, section="zip_import_jobs", project_id=project_id,
                asset_kind="zip_import_job", asset_id="import_jobs",
            )
            for item in jobs_listing.items:
                if item.name.startswith("."):
                    continue
                if not item.is_dir() or is_link_like(item):
                    continue
                process_job(item, item.name, archived=False)
            history_dir = jobs_dir / ".history"
            if history_dir.is_dir():
                history_listing = self._bounded_list(
                    history_dir, limit=5000, section="zip_import_history", project_id=project_id,
                    asset_kind="zip_import_job", asset_id="import_jobs/.history",
                )
                for item in history_listing.items:
                    if item.name.startswith("."):
                        continue
                    if not item.is_dir() or is_link_like(item):
                        continue
                    process_job(item, item.name, archived=True)
            # .diagnostics is internal diagnostic storage, never a job or
            # migration blocker; only record its existence in coverage/finding
            # boundary when relevant.
            diagnostics = jobs_dir / ".diagnostics"
            if diagnostics.exists() or is_link_like(diagnostics):
                if is_link_like(diagnostics):
                    self.unsupported_sections.add("zip_diagnostics")
                    self.emit_finding(finding(
                        "DIRECTORY_LINK_REJECTED", severity="UNKNOWN", project_id=project_id,
                        asset_kind="zip_diagnostic", asset_id=".diagnostics",
                        expected="authorised non-link diagnostics directory", observed="LINK_REJECTED",
                        evidence_source=safe_display_path(diagnostics, self.root),
                    ))
                else:
                    diagnostics_listing = list_dir_bounded(diagnostics, self.root, limit=200)
                    if diagnostics_listing.error:
                        self.unsupported_sections.add("zip_diagnostics")
                        self.emit_finding(finding(
                            "DIRECTORY_UNREADABLE", severity="UNKNOWN", project_id=project_id,
                            asset_kind="zip_diagnostic", asset_id=".diagnostics",
                            expected="readable diagnostics directory", observed=diagnostics_listing.error,
                            evidence_source=safe_display_path(diagnostics, self.root),
                        ))
                    if diagnostics_listing.links_skipped:
                        self.unsupported_sections.add("zip_diagnostics")
                        self.emit_finding(finding(
                            "DIRECTORY_LINK_REJECTED", severity="UNKNOWN", project_id=project_id,
                            asset_kind="zip_diagnostic", asset_id=".diagnostics",
                            expected="no link entries in diagnostics directory",
                            observed=f"links_skipped={diagnostics_listing.links_skipped}",
                            evidence_source=safe_display_path(diagnostics, self.root),
                        ))
                    if diagnostics_listing.truncated:
                        self.truncated_sections["zip_diagnostics"] = True
                        self.emit_finding(finding(
                            "DIRECTORY_TRUNCATED", severity="UNKNOWN", project_id=project_id,
                            asset_kind="zip_diagnostic", asset_id=".diagnostics",
                            observed="limit=200 diagnostic files", evidence_source=safe_display_path(diagnostics, self.root),
                        ))

        uploads_dir = project_dir / "import_uploads"
        if uploads_dir.is_dir():
            upload_listing = self._bounded_list(
                uploads_dir, limit=5000, section="zip_upload_sessions", project_id=project_id,
                asset_kind="zip_upload_session", asset_id="import_uploads",
            )
            session_count = 0
            for entry in upload_listing.items:
                if entry.name.startswith(".") or not entry.is_dir() or is_link_like(entry):
                    continue
                session_count += 1
                upload_json = entry / "upload.json"
                source = safe_display_path(upload_json if upload_json.exists() else entry, self.root)
                if not upload_json.is_file():
                    self.emit_finding(finding(
                        "ZIP_UPLOAD_METADATA_MISSING", severity="ERROR",
                        project_id=project_id, asset_kind="zip_upload_session", asset_id=entry.name,
                        expected="upload.json for upload session directory", observed="missing",
                        evidence_source=source, impact="上传会话目录无法确认状态/任务归属",
                    ))
                    self.emit_asset(asset_record(
                        kind="zip_upload_session", scope=scope, project_id=project_id, asset_id=entry.name,
                        identity={"project_id": project_id, "upload_id": entry.name, "metadata_present": False},
                        state={"readable": False},
                        classification="unknown_retain",
                        evidence_map={"record_exists": "PASS", "reference_resolved": "FAIL", "metadata_consistent": "UNKNOWN"},
                        observed_path=source,
                    ))
                    continue
                value, error = read_json_if_exists(upload_json, self.root)
                if error or not isinstance(value, dict):
                    self.emit_finding(finding(
                        "ZIP_UPLOAD_METADATA_CORRUPT", severity="ERROR",
                        project_id=project_id, asset_kind="zip_upload_session", asset_id=entry.name,
                        expected="valid upload.json object", observed=error or "not an object",
                        evidence_source=source, impact="上传会话元数据损坏，不能判断是否会继续执行",
                    ))
                    self.emit_asset(asset_record(
                        kind="zip_upload_session", scope=scope, project_id=project_id, asset_id=entry.name,
                        identity={"project_id": project_id, "upload_id": entry.name, "parse_error": error or "invalid"},
                        state={"readable": False, "error": error or "invalid"},
                        classification="unknown_retain",
                        evidence_map={"record_exists": "PASS", "reference_resolved": "FAIL", "metadata_consistent": "UNKNOWN"},
                        observed_path=source,
                    ))
                    self.activity_risks.add("INSUFFICIENT_EVIDENCE")
                    continue
                upload_id = str(value.get("upload_id") or entry.name)
                if upload_id != entry.name:
                    self.emit_finding(finding(
                        "ZIP_UPLOAD_IDENTITY_MISMATCH", severity="ERROR",
                        project_id=project_id, asset_kind="zip_upload_session", asset_id=entry.name,
                        expected=f"directory upload id {entry.name}", observed=upload_id,
                        evidence_source=source, impact="上传会话目录与 upload_id 不一致",
                    ))
                if value.get("project_id") is not None and str(value.get("project_id")) != project_id:
                    self.emit_finding(finding(
                        "ZIP_UPLOAD_PROJECT_MISMATCH", severity="ERROR",
                        project_id=project_id, asset_kind="zip_upload_session", asset_id=upload_id,
                        expected=f"project {project_id}", observed=str(value.get("project_id")),
                        evidence_source=source, impact="上传会话项目归属不一致",
                    ))
                status = str(value.get("status") or "").strip().lower()
                if status not in upload_statuses:
                    self.emit_finding(finding(
                        "ZIP_UPLOAD_STATUS_UNKNOWN", severity="UNKNOWN",
                        project_id=project_id, asset_kind="zip_upload_session", asset_id=upload_id,
                        expected="known upload status", observed=status or "empty",
                        evidence_source=source, impact="未知上传状态按可能仍需风险核查",
                    ))
                upload_cancel_requested = bool(value.get("cancel_requested"))
                if upload_cancel_requested and status not in {"cancelled", "canceled"}:
                    self.activity_risks.add("ACTIVE_EXECUTION")
                    self.active_projects.add(project_id)
                    self.emit_finding(finding(
                        "ZIP_UPLOAD_CANCEL_REQUESTED_ACTIVE", severity="BLOCKER",
                        project_id=project_id, asset_kind="zip_upload_session", asset_id=upload_id,
                        expected="finished cancellation or no pending cancel intent",
                        observed=f"cancel_requested=true;status={status or 'empty'}",
                        evidence_source=source,
                        impact="上传取消意图未完成，会话可能继续写入或清理分片",
                    ))
                job_id = str(value.get("job_id") or upload_id)
                job_path, is_archived = find_job_path(job_id)
                job_record, job_error = (read_job_file(job_path) if job_path else (None, "NOT_FOUND"))
                active_upload = status in {"uploading", "paused"} or status == ""
                if status in {"completed", "cancelled", "canceled"}:
                    active_upload = False
                if job_path is None or job_record is None:
                    if active_upload:
                        self.emit_finding(finding(
                            "ZIP_UPLOAD_SESSION_ORPHAN", severity="ERROR",
                            project_id=project_id, asset_kind="zip_upload_session", asset_id=upload_id,
                            expected=f"matching ZIP job {job_id}",
                            observed="job.json missing" if job_path is None else f"job.json invalid: {job_error}",
                            evidence_source=source,
                            impact="孤立的上传会话没有可核对的业务任务，可能继续写入或占用资产",
                        ))
                        self.activity_risks.add("ACTIVE_EXECUTION")
                        self.active_projects.add(project_id)
                    elif not is_archived and status == "completed":
                        # Completed legacy sessions without current job are
                        # historical evidence, not an active execution blocker.
                        pass
                else:
                    job_status = str(job_record.get("status") or "").lower()
                    job_cancel = bool(job_record.get("cancel_requested"))
                    if job_status in terminal_zip and job_status not in {"cancelled", "canceled"} and active_upload:
                        self.emit_finding(finding(
                            "ZIP_TERMINAL_JOB_ACTIVE_SESSION", severity="UNKNOWN",
                            project_id=project_id, asset_kind="zip_upload_session", asset_id=upload_id,
                            expected="terminal upload session for terminal job",
                            observed=f"job_status={job_status};upload_status={status}",
                            evidence_source=source, impact="已完成业务任务仍存在可继续上传的会话元数据",
                        ))
                    if job_cancel and job_status not in terminal_zip:
                        self.activity_risks.add("ACTIVE_EXECUTION")
                        self.active_projects.add(project_id)
                    elif job_status in terminal_zip and job_status in {"cancelled", "canceled"} and status in {"uploading", "paused"}:
                        # Cancellation intent finished on job, session may be stale cleanup.
                        self.emit_finding(finding(
                            "ZIP_CANCELLED_JOB_ACTIVE_SESSION", severity="UNKNOWN",
                            project_id=project_id, asset_kind="zip_upload_session", asset_id=upload_id,
                            expected="cancelled upload session or cleaned session",
                            observed=f"job_status={job_status};upload_status={status}",
                            evidence_source=source, impact="取消后的会话元数据仍显示可上传状态，需核对清理",
                        ))
                    self.relation(
                        "zip_upload_session_for_job", "zip_upload_session", upload_id,
                        "zip_import_job", f"{job_id}:history" if is_archived else job_id,
                        scope=scope, via="import_uploads/upload.json", qualifier=job_id,
                    )
                classification = "active_dependency" if (active_upload or status == "") else "historical_evidence_dependency"
                self.emit_asset(asset_record(
                    kind="zip_upload_session", scope=scope, project_id=project_id, asset_id=upload_id,
                    identity={
                        "project_id": project_id, "upload_id": upload_id, "job_id": job_id,
                        "dataset_id": str(value.get("dataset_id") or "default"),
                        "file_name": str(value.get("file_name") or ""),
                        "file_size": int(value.get("file_size") or 0),
                        "part_size": int(value.get("part_size") or 0),
                        "total_parts": int(value.get("total_parts") or 0),
                    },
                    state={
                        "status": status, "cancel_requested": bool(value.get("cancel_requested")),
                        "job_exists": job_path is not None and job_record is not None,
                        "job_archived": is_archived,
                    },
                    classification=classification,
                    evidence_map={
                        "record_exists": "PASS",
                        "reference_resolved": "PASS" if job_path is not None and job_record is not None else ("UNKNOWN" if not active_upload else "FAIL"),
                        "metadata_consistent": "PASS" if upload_id == entry.name else "FAIL",
                        "historical_evidence_complete": "UNKNOWN",
                    },
                    observed_path=source,
                ))
            if session_count == 0:
                # Empty uploads directory is legitimate after cleanup; still
                # record its presence without claiming active risk.
                self.emit_asset(asset_record(
                    kind="zip_upload_directory", scope=scope, project_id=project_id, asset_id="import_uploads",
                    identity={"project_id": project_id, "directory": "import_uploads", "session_count": 0},
                    state={"session_count": 0},
                    classification="unknown_retain",
                    evidence_map={"record_exists": "PASS", "reference_resolved": "PASS", "metadata_consistent": "PASS"},
                    observed_path=f"projects/{project_id}/import_uploads",
                ))

    # -- task runtime, usage, candidates, activity ------------------------
    def _collect_task_database(self) -> None:
        path = self.root / "task_runtime" / "tasks.sqlite3"
        db = self._open_db(path, asset_kind="task", asset_id="task_runtime/tasks.sqlite3")
        if db is None:
            self.activity_risks.add("INSUFFICIENT_EVIDENCE")
            self.emit_finding(finding(
                "TASK_DB_UNREADABLE", severity="BLOCKER",
                asset_kind="task", asset_id="task_runtime/tasks.sqlite3",
                expected="readable task database to assess active tasks",
                observed="missing or unreadable", evidence_source="task_runtime/tasks.sqlite3",
                impact="不能认定没有活动任务或外部副作用",
            ))
            return
        try:
            version_row = db.execute("PRAGMA user_version").fetchone()
            user_version = int(version_row[0]) if version_row and version_row[0] is not None else 0
            if user_version != TASK_READ_VERSION:
                self.emit_finding(finding(
                    "DB_SCHEMA_UNSUPPORTED", severity="ERROR",
                    asset_kind="task", asset_id="task_runtime/tasks.sqlite3",
                    expected=f"task schema {TASK_READ_VERSION}", observed=str(user_version),
                    evidence_source="task_runtime/tasks.sqlite3",
                    impact="不自动升级任务库 schema",
                ))
                return
            if not self._check_schema(
                db, tables=("tasks",),
                columns={"tasks": ("task_id", "project_id", "kind", "status", "attempt", "payload_ref", "result_ref", "log_ref")},
                project_id="", asset_kind="task", asset_id="task_runtime/tasks.sqlite3",
                source="task_runtime/tasks.sqlite3",
            ):
                return
            self._deep_check(db, str(path), project_id="", asset_kind="task", asset_id="task_runtime/tasks.sqlite3", source="task_runtime/tasks.sqlite3")
            after = ""
            while True:
                rows = db.execute(
                    "SELECT task_id,project_id,kind,status,priority,queue_rank,resource_key,payload_ref,result_ref,log_ref,progress,stage,attempt,"
                    "lease_token,lease_expires_at,worker_id,process_pid,process_create_time,process_command_hash,created_at,updated_at,finished_at "
                    "FROM tasks WHERE task_id>? ORDER BY task_id LIMIT ?",
                    (after, self.page_size),
                ).fetchall()
                if not rows:
                    break
                for row in rows:
                    after = str(row["task_id"])
                    project_id = str(row["project_id"] or "")
                    task_id = str(row["task_id"])
                    if self.filters.projects and project_id not in self.filters.projects:
                        continue
                    if self.filters.tasks and task_id not in self.filters.tasks:
                        continue
                    status = str(row["status"] or "").upper()
                    if status in ACTIVE_TASK_STATUSES:
                        self.active_projects.add(project_id)
                        self.activity_risks.add("ACTIVE_EXECUTION")
                    lease_present = bool(str(row["lease_token"] or "").strip())
                    if lease_present:
                        self.activity_risks.add("ACTIVE_EXECUTION")
                    if status == "RUNNING" and not row["finished_at"]:
                        self.activity_risks.add("INSUFFICIENT_EVIDENCE")
                    scope = f"project:{project_id}" if project_id else "platform:tasks"
                    self.emit_asset(asset_record(
                        kind="task", scope=scope, project_id=project_id, asset_id=task_id,
                        identity={
                            "task_id": task_id, "project_id": project_id, "kind": str(row["kind"] or ""),
                            "attempt": int(row["attempt"] or 0), "payload_ref": str(row["payload_ref"] or ""),
                            "result_ref": str(row["result_ref"] or ""),
                        },
                        state={
                            "status": status, "stage": str(row["stage"] or ""),
                            "progress": row["progress"], "priority": row["priority"],
                            "resource_key": str(row["resource_key"] or ""),
                            "lease_present": lease_present,
                            "lease_expires_at": row["lease_expires_at"],
                            "worker_id": str(row["worker_id"] or ""),
                            "process_pid": row["process_pid"],
                            "has_process_identity": bool(row["process_create_time"] or row["process_command_hash"]),
                            "finished_at": row["finished_at"],
                        },
                        classification="active_dependency" if status in ACTIVE_TASK_STATUSES or lease_present else "historical_evidence_dependency",
                        evidence_map={
                            "record_exists": "PASS", "reference_resolved": "PASS",
                            "metadata_consistent": "PASS", "historical_evidence_complete": "UNKNOWN",
                        },
                        observed_path="task_runtime/tasks.sqlite3",
                    ))
                    if status in ACTIVE_TASK_STATUSES or lease_present:
                        self.emit_finding(finding(
                            "ACTIVE_TASK_EXECUTION", severity="BLOCKER",
                            project_id=project_id, asset_kind="task", asset_id=task_id,
                            expected="terminal task with completed execution evidence before migration",
                            observed=f"status={status};attempt={row['attempt']};lease={lease_present}",
                            evidence_source="task_runtime/tasks.sqlite3",
                            impact="任务仍可能被原实例执行；新实例启动前必须完成独立停止/排空证明",
                        ))
                    if status == "RUNNING" and (lease_present or row["process_pid"]):
                        self.emit_finding(finding(
                            "STOP_PROOF_MISSING", severity="UNKNOWN",
                            project_id=project_id, asset_kind="task", asset_id=task_id,
                            expected="trusted stop proof / terminal reconciliation", observed="running task has execution evidence",
                            evidence_source="task_runtime/tasks.sqlite3",
                            impact="不能认定原任务已经安全停止",
                        ))
                    self._collect_task_artifacts(project_id, task_id, row)
                    self._collect_candidates_for_task(project_id, task_id)
                if len(rows) < self.page_size:
                    break
            usage_state = training_usage_schema_state(db)
            coverage_state = training_usage_coverage_schema_state(db)
            if usage_state["status"] == SCHEMA_STATUS_SCHEMA_SUPPORTED:
                self._collect_training_usage(db)
                self._verify_expected_training_usage(db)
            elif usage_state["status"] == SCHEMA_STATUS_SCHEMA_UNSUPPORTED:
                self._collect_training_usage(db)
            elif usage_state["status"] == SCHEMA_STATUS_TABLE_UNREADABLE:
                self.unsupported_sections.add("training_usage")
                self.emit_finding(finding(
                    "TRAINING_USAGE_TABLE_UNREADABLE", severity="UNKNOWN",
                    asset_kind="training_usage_projection",
                    asset_id="task_runtime/tasks.sqlite3:training_material_usage",
                    expected="readable training usage projection schema",
                    observed=f"schema metadata error={usage_state.get('error') or 'unreadable'}",
                    evidence_source="task_runtime/tasks.sqlite3:training_material_usage",
                    impact="训练使用记录投影不可读取，不能推断完整或损坏",
                ))
            self._verify_training_usage_structure(db, usage_state, coverage_state)
            if sqlite_table_exists(db, "task_tombstones"):
                self._collect_tombstones(db)
            if sqlite_table_exists(db, "worker_instances"):
                self._collect_worker_instances(db)
            if sqlite_table_exists(db, "execution_resource_holds"):
                self._collect_resource_holds(db)
            self._check_lineage_tasks(db)
        finally:
            db.close()

    @staticmethod
    def _usage_coverage_complete(db, project_id: str, algorithm_id: str) -> bool:
        coverage_state = training_usage_coverage_schema_state(db)
        if coverage_state["status"] != SCHEMA_STATUS_SCHEMA_SUPPORTED:
            return False
        row = db.execute(
            "SELECT complete FROM training_usage_coverage WHERE project_id=? AND algorithm_id=? LIMIT 1",
            (project_id, algorithm_id),
        ).fetchone()
        return bool(row and row[0])

    def _check_lineage_tasks(self, task_db) -> None:
        """Stream algorithm versions and batch-check task/snapshot references.

        No all-version/all-task in-memory index is retained across projects.
        """
        for project_id in self.project_ids:
            if self.filters.projects and project_id not in self.filters.projects:
                continue
            try:
                project_dir = safe_join(self.root / "projects", project_id)
            except PathSafetyError:
                continue
            algorithms_db = project_dir / "algorithms.sqlite3"
            if not algorithms_db.is_file():
                continue
            checked_algorithms: set[str] = set()
            try:
                with open_readonly_sqlite(algorithms_db, self.root, frozen_copy=self.frozen_copy) as adb:
                    if not sqlite_table_exists(adb, "algorithm_versions"):
                        continue
                    cols = set(sqlite_table_columns(adb, "algorithm_versions"))
                    if not {"id", "algorithm_id", "training_job_id", "payload_json"} <= cols:
                        continue
                    after_id = ""
                    while True:
                        rows = adb.execute(
                            "SELECT id,algorithm_id,training_job_id,payload_json FROM algorithm_versions "
                            "WHERE id>? ORDER BY id LIMIT ?",
                            (after_id, self.page_size),
                        ).fetchall()
                        if not rows:
                            break
                        page_tasks: dict[str, str] = {}
                        page_snapshots: list[tuple[str, str, str]] = []
                        for row in rows:
                            after_id = str(row["id"])
                            aid = str(row["algorithm_id"] or "")
                            vid = str(row["id"] or "")
                            if self.filters.algorithms and aid not in self.filters.algorithms:
                                continue
                            if self.filters.versions and vid not in self.filters.versions:
                                continue
                            if aid not in checked_algorithms:
                                checked_algorithms.add(aid)
                                if not self._usage_coverage_complete(task_db, project_id, aid):
                                    self.emit_finding(finding(
                                        "TRAINING_USAGE_COVERAGE_UNKNOWN", severity="UNKNOWN",
                                        project_id=project_id, asset_kind="algorithm", asset_id=aid,
                                        expected="complete historical training usage reconciliation",
                                        observed="coverage row missing or complete=0",
                                        evidence_source="task_runtime/tasks.sqlite3:training_usage_coverage",
                                        impact="缺失记录不能证明素材从未被使用，不自动重建投影",
                                    ))
                            try:
                                payload = json.loads(str(row["payload_json"] or "{}"))
                            except ValueError:
                                payload = {}
                            if not isinstance(payload, dict):
                                payload = {}
                            lineage = payload.get("training_lineage") if isinstance(payload.get("training_lineage"), Mapping) else {}
                            task_id = str(row["training_job_id"] or lineage.get("task_id") or "")
                            snapshot_id = str(payload.get("snapshot_id") or lineage.get("snapshot_id") or "")
                            if task_id:
                                page_tasks[f"{aid}:{vid}"] = task_id
                            if snapshot_id:
                                page_snapshots.append((aid, vid, snapshot_id))
                        if page_tasks:
                            unique_ids = sorted(set(page_tasks.values()))
                            found_tasks: set[str] = set()
                            for start in range(0, len(unique_ids), 200):
                                batch = unique_ids[start:start + 200]
                                placeholders = ",".join("?" for _ in batch)
                                found_tasks.update(str(row[0]) for row in task_db.execute(
                                    f"SELECT task_id FROM tasks WHERE task_id IN ({placeholders})", batch,
                                ))
                                if sqlite_table_exists(task_db, "task_tombstones") and {"task_id"} <= set(sqlite_table_columns(task_db, "task_tombstones")):
                                    found_tasks.update(str(row[0]) for row in task_db.execute(
                                        f"SELECT task_id FROM task_tombstones WHERE task_id IN ({placeholders})", batch,
                                    ))
                            for asset_id, task_id in page_tasks.items():
                                if task_id not in found_tasks:
                                    self.emit_finding(finding(
                                        "TRAINING_TASK_MISSING", severity="UNKNOWN",
                                        project_id=project_id, asset_kind="algorithm_version",
                                        asset_id=asset_id, expected=f"training task {task_id}",
                                        observed="task not found in task database/tombstones",
                                        evidence_source="algorithms.sqlite3/training_job_id",
                                        impact="模型版本与训练任务的历史关联无法解析",
                                    ))
                        for aid, vid, snapshot_id in page_snapshots:
                            try:
                                snapshot_path = safe_join(project_dir / "snapshots", f"{snapshot_id}.json")
                            except PathSafetyError:
                                snapshot_path = None
                            if snapshot_path is None or not snapshot_path.is_file():
                                self.emit_finding(finding(
                                    "TRAINING_SNAPSHOT_MISSING", severity="UNKNOWN",
                                    project_id=project_id, asset_kind="algorithm_version",
                                    asset_id=f"{aid}:{vid}", expected=f"frozen training snapshot {snapshot_id}",
                                    observed="snapshot file not found",
                                    evidence_source=f"projects/{project_id}/snapshots",
                                    impact="模型版本与历史训练素材/GT 的关联证据不完整",
                                ))
                        if len(rows) < self.page_size:
                            break
            except AuditError:
                continue

    def _collect_task_artifacts(self, project_id: str, task_id: str, row: Mapping[str, Any]) -> None:
        scope = f"project:{project_id}" if project_id else "platform:tasks"
        artifacts_root = self.root / "task_runtime" / "artifacts" / task_id
        refs = []
        for ref in (row["payload_ref"], row["result_ref"], row["log_ref"], "checkpoints/worker.json", "snapshot.json", "dataset-revision.json", "input-freeze.json"):
            if ref and not any(existing == ref for existing, _ in refs):
                refs.append((str(ref), "required" if ref in {row["payload_ref"], row["result_ref"], row["log_ref"]} else "optional"))
        for ref, requirement in refs:
            try:
                path = safe_join(artifacts_root, ref)
            except PathSafetyError as error:
                self.emit_finding(finding(
                    "TASK_ARTIFACT_PATH_UNSAFE", severity="BLOCKER",
                    project_id=project_id, asset_kind="task_artifact", asset_id=f"{task_id}:{ref}",
                    observed=error.code, evidence_source="task_runtime/tasks.sqlite3",
                ))
                continue
            stat_info = safe_lstat(path, self.root)
            exists = bool(stat_info and stat_info.get("exists") and stat_info.get("is_file"))
            asset_id = f"{task_id}:{ref}"
            if requirement == "required" and not exists:
                code = "TASK_PAYLOAD_MISSING" if ref == row["payload_ref"] else "TASK_ARTIFACT_MISSING"
                self.emit_finding(finding(
                    code, severity="ERROR", project_id=project_id, asset_kind="task_artifact", asset_id=asset_id,
                    expected="existing task artifact", observed="missing",
                    evidence_source=safe_display_path(artifacts_root, self.root),
                    impact="任务事实链/恢复依赖不完整",
                ))
            if exists or requirement == "required" or ref in {"snapshot.json", "input-freeze.json"}:
                self.emit_asset(asset_record(
                    kind="task_artifact", scope=scope, project_id=project_id, asset_id=asset_id,
                    identity={"task_id": task_id, "ref": ref},
                    state={"exists": exists, "size_bytes": stat_info.get("size") if stat_info else None},
                    classification="historical_evidence_dependency",
                    evidence_map={
                        "record_exists": "PASS" if exists else "FAIL",
                        "reference_resolved": "PASS" if exists else "FAIL",
                        "metadata_consistent": "PASS" if exists else "UNKNOWN",
                        "historical_evidence_complete": "UNKNOWN",
                    },
                    observed_path=safe_display_path(path, self.root),
                ))
                self.relation("task_has_artifact", "task", task_id, "task_artifact", asset_id, scope=scope, via="tasks.payload_ref/result_ref/log_ref", qualifier=ref)
        # Work bundle marker/workspace dependency classification.
        work_bundle = safe_join(artifacts_root, "work/bundle") if (artifacts_root / "work" / "bundle").exists() else None
        if work_bundle is not None:
            marker = safe_join(artifacts_root, "workspace-lifecycle.json")
            marker_present = marker.is_file() and not is_link_like(marker)
            status = str(row["status"] or "").upper()
            active = status in ACTIVE_TASK_STATUSES or bool(str(row["lease_token"] or "").strip())
            classification = "active_dependency" if active else ("possibly_reclaimable" if marker_present else "unknown_retain")
            self.emit_asset(asset_record(
                kind="training_workspace", scope=scope, project_id=project_id, asset_id=f"{task_id}:work/bundle",
                identity={"task_id": task_id, "path": "work/bundle", "marker_present": marker_present},
                state={"task_status": status, "active": active, "marker_present": marker_present},
                classification=classification,
                evidence_map={"record_exists": "PASS", "reference_resolved": "PASS", "metadata_consistent": "UNKNOWN", "historical_evidence_complete": "UNKNOWN"},
                observed_path=safe_display_path(work_bundle, self.root),
            ))
            if not marker_present:
                self.emit_finding(finding(
                    "UNKNOWN_CACHE_OWNER", severity="WARN",
                    project_id=project_id, asset_kind="training_workspace", asset_id=f"{task_id}:work/bundle",
                    expected="workspace ownership marker before cleanup consideration", observed="marker missing",
                    evidence_source=safe_display_path(artifacts_root, self.root),
                    impact="无法证明可重建/可回收，默认保留",
                ))

    def _collect_candidates_for_task(self, project_id: str, task_id: str) -> None:
        artifacts_root = self.root / "task_runtime" / "artifacts" / task_id
        candidates_dir = artifacts_root / "candidates"
        manifest_path = candidates_dir / "manifest.json"
        items_path = candidates_dir / "items.sqlite3"
        legacy_files = []
        if candidates_dir.is_dir() and not is_link_like(candidates_dir):
            candidate_listing = self._bounded_list(
                candidates_dir, limit=200, section="candidate_files", project_id=project_id,
                asset_kind="annotation_candidate_store", asset_id=f"{task_id}:candidates",
            )
            for item in candidate_listing.items:
                if item.name.startswith("page-") and item.name.endswith(".json"):
                    legacy_files.append(item)
        if not items_path.is_file() and not manifest_path.is_file() and not legacy_files:
            # If a committed formal candidate operation references a missing
            # store, the annotation collector already emitted a finding.
            return
        scope = f"project:{project_id}" if project_id else "platform:tasks"
        if not items_path.is_file():
            layout = "legacy_manifest_or_pages" if (manifest_path.is_file() or legacy_files) else "unrecognized"
            self.emit_asset(asset_record(
                kind="annotation_candidate_store", scope=scope, project_id=project_id, asset_id=f"{task_id}:candidates",
                identity={"task_id": task_id, "layout": layout},
                state={"items_sqlite_present": False, "manifest_present": manifest_path.is_file(), "legacy_page_count": len(legacy_files)},
                classification="historical_evidence_dependency",
                evidence_map={"record_exists": "PASS" if manifest_path.is_file() or legacy_files else "UNKNOWN", "reference_resolved": "UNKNOWN", "metadata_consistent": "UNKNOWN", "historical_evidence_complete": "UNKNOWN"},
                observed_path=f"task_runtime/artifacts/{task_id}/candidates",
            ))
            self.emit_finding(finding(
                "CANDIDATE_LAYOUT_UNRECOGNIZED" if layout == "unrecognized" else "CANDIDATE_LEGACY_LAYOUT",
                severity="UNKNOWN" if layout != "unrecognized" else "ERROR",
                project_id=project_id, asset_kind="annotation_candidate_store", asset_id=f"{task_id}:candidates",
                expected="recognized candidate store or legacy mapping contract", observed=layout,
                evidence_source=f"task_runtime/artifacts/{task_id}/candidates",
                impact="候选审核资产无法按当前或已知旧格式完全识别，默认保留",
            ))
            return
        # Check manifest presence and parse metadata only.
        manifest_present = manifest_path.is_file()
        manifest = None
        if manifest_present:
            value, error = read_json_if_exists(manifest_path, self.root)
            if not error and isinstance(value, dict):
                manifest = value
            else:
                self.emit_finding(finding(
                    "CANDIDATE_MANIFEST_UNREADABLE", severity="WARN",
                    project_id=project_id, asset_kind="annotation_candidate_store", asset_id=f"{task_id}:candidates",
                    observed=error or "invalid", evidence_source=safe_display_path(manifest_path, self.root),
                ))
        db = self._open_db(items_path, project_id=project_id, asset_kind="annotation_candidate", asset_id=f"{task_id}:candidates/items.sqlite3")
        if db is None:
            return
        try:
            columns = set(sqlite_table_columns(db, "candidates"))
            required_base = {"ordinal", "image_id", "status", "accepted", "boxes_count", "item_json"}
            if not sqlite_table_exists(db, "candidates") or not required_base <= columns:
                self.emit_finding(finding(
                    "DB_SCHEMA_UNSUPPORTED", severity="ERROR", project_id=project_id,
                    asset_kind="annotation_candidate", asset_id=f"{task_id}:candidates/items.sqlite3",
                    expected="recognized CandidateStore schema", observed=f"columns={sorted(columns)[:12]}",
                    evidence_source=f"task_runtime/artifacts/{task_id}/candidates/items.sqlite3",
                ))
                return
            self._deep_check(db, str(items_path), project_id=project_id, asset_kind="annotation_candidate", asset_id=f"{task_id}:candidates/items.sqlite3", source=f"task_runtime/artifacts/{task_id}/candidates/items.sqlite3")
            # Metadata review revision and store record
            review_revision = None
            metadata_present = sqlite_table_exists(db, "metadata")
            if metadata_present:
                row = db.execute("SELECT value FROM metadata WHERE key='review_revision'").fetchone()
                if row:
                    try:
                        review_revision = int(row[0])
                    except ValueError:
                        review_revision = str(row[0])
            self.emit_asset(asset_record(
                kind="annotation_candidate_store", scope=scope, project_id=project_id, asset_id=f"{task_id}:candidates",
                identity={"task_id": task_id, "review_revision": review_revision, "manifest_digest": sha256_text(canonical_json(redact_value(manifest))) if manifest else ""},
                state={
                    "items_sqlite_present": True, "manifest_present": manifest_present,
                    "schema_columns": sorted(columns),
                    "legacy_columns": not {"review_state", "draft_revision", "draft_json"} <= columns,
                    "candidate_count": count_rows_bounded(db, "candidates"),
                },
                classification="historical_evidence_dependency",
                evidence_map={
                    "record_exists": "PASS", "reference_resolved": "PASS",
                    "metadata_consistent": "PASS" if manifest_present else "UNKNOWN",
                    "historical_evidence_complete": "UNKNOWN",
                },
                observed_path=f"task_runtime/artifacts/{task_id}/candidates/items.sqlite3",
            ))
            if not manifest_present:
                # SQLite exists but the owner manifest is missing: report as
                # incomplete historical audit evidence, not silently complete.
                self.emit_finding(finding(
                    "CANDIDATE_MANIFEST_MISSING", severity="WARN",
                    project_id=project_id, asset_kind="annotation_candidate_store", asset_id=f"{task_id}:candidates",
                    expected="candidates/manifest.json", observed="missing",
                    evidence_source=f"task_runtime/artifacts/{task_id}/candidates/items.sqlite3",
                    impact="候选库仍保留，但候选布局/标签合同证据不完整",
                ))
            # Keyset page candidates by ordinal.
            select_cols = ["ordinal", "image_id", "status", "accepted", "boxes_count", "item_json"]
            for optional in ("review_state", "draft_revision", "draft_json", "review_operation_id"):
                if optional in columns:
                    select_cols.append(optional)
            last_ordinal = 0
            while True:
                rows = db.execute(
                    f"SELECT {','.join(select_cols)} FROM candidates WHERE ordinal>? ORDER BY ordinal LIMIT ?",
                    (last_ordinal, self.page_size),
                ).fetchall()
                if not rows:
                    break
                page_pending_for_formal_gt: list[str] = []
                for row in rows:
                    last_ordinal = int(row["ordinal"])
                    image_id = str(row["image_id"])
                    status = str(row["status"] or "")
                    accepted_raw = row["accepted"]
                    accepted = None if accepted_raw is None else bool(accepted_raw)
                    review_state = str(row["review_state"] if "review_state" in row.keys() else "active")
                    draft_revision = int(row["draft_revision"] or 0) if "draft_revision" in row.keys() else 0
                    draft_present = False
                    draft_sha = ""
                    draft_json = row["draft_json"] if "draft_json" in row.keys() else None
                    if draft_json:
                        draft_present = True
                        draft_sha = sha256_text(str(draft_json))
                    candidate_sha = sha256_text(str(row["item_json"] or ""))
                    if review_state == "active" and accepted is None and status in {"success", "empty"} and draft_revision > 0:
                        page_pending_for_formal_gt.append(image_id)
                    self.emit_asset(asset_record(
                        kind="annotation_candidate", scope=scope, project_id=project_id,
                        asset_id=f"{task_id}:{image_id}",
                        identity={
                            "project_id": project_id, "task_id": task_id, "image_id": image_id,
                            "status": status, "accepted": accepted,
                            "review_state": review_state,
                            "draft_revision": draft_revision,
                            "candidate_digest": candidate_sha,
                            "draft_digest": draft_sha,
                        },
                        state={
                            "ordinal": int(row["ordinal"]), "boxes_count": int(row["boxes_count"] or 0),
                            "accepted": accepted, "review_state": review_state,
                            "draft_revision": draft_revision, "draft_present": draft_present,
                            "review_operation_id": str(row["review_operation_id"] or "") if "review_operation_id" in row.keys() else "",
                            "gt_committed": False,
                        },
                        classification="historical_evidence_dependency",
                        evidence_map={
                            "record_exists": "PASS",
                            "reference_resolved": "UNKNOWN",
                            "metadata_consistent": "PASS",
                            "recorded_digest_consistent": "PASS",
                            "historical_evidence_complete": "UNKNOWN",
                        },
                        observed_path=f"task_runtime/artifacts/{task_id}/candidates/items.sqlite3",
                    ))
                    self.relation("candidate_targets_material", "annotation_candidate", f"{project_id}:{task_id}:{image_id}", "material", f"{project_id}:{image_id}", scope=scope, via="candidates.items.sqlite3", qualifier={"status": status, "review_state": review_state})
                if page_pending_for_formal_gt:
                    self._check_candidate_formal_conflict(project_id, task_id, page_pending_for_formal_gt)
                if len(rows) < self.page_size:
                    break
            # commits rows
            if sqlite_table_exists(db, "commits"):
                commit_cols = set(sqlite_table_columns(db, "commits"))
                if {"image_id", "summary_json"} <= commit_cols:
                    after = ""
                    while True:
                        rows = db.execute("SELECT image_id,summary_json FROM commits WHERE image_id>? ORDER BY image_id LIMIT ?", (after, self.page_size)).fetchall()
                        if not rows:
                            break
                        for row in rows:
                            after = str(row["image_id"])
                            image_id = str(row["image_id"])
                            summary_sha = sha256_text(str(row["summary_json"] or ""))
                            self.emit_asset(asset_record(
                                kind="annotation_candidate_commit", scope=scope, project_id=project_id,
                                asset_id=f"{task_id}:{image_id}",
                                identity={"project_id": project_id, "task_id": task_id, "image_id": image_id, "summary_digest": summary_sha},
                                state={"summary_digest": summary_sha},
                                classification="historical_evidence_dependency",
                                evidence_map={"record_exists": "PASS", "reference_resolved": "UNKNOWN", "metadata_consistent": "PASS", "historical_evidence_complete": "PASS"},
                                observed_path=f"task_runtime/artifacts/{task_id}/candidates/items.sqlite3:commits",
                            ))
                            self.relation("candidate_committed", "annotation_candidate", f"{project_id}:{task_id}:{image_id}", "annotation_candidate_commit", f"{project_id}:{task_id}:{image_id}", scope=scope, via="candidates.commits")
                            self.relation("candidate_commit_targets_formal_gt", "annotation_candidate_commit", f"{project_id}:{task_id}:{image_id}", "annotation", f"{project_id}:{image_id}", scope=scope, via="candidates.commits")
                        if len(rows) < self.page_size:
                            break
            # review transfer receipts outbox
            if sqlite_table_exists(db, "review_transfer_receipts"):
                receipt_cols = set(sqlite_table_columns(db, "review_transfer_receipts"))
                if {"operation_id", "image_id", "status", "receipt_json"} <= receipt_cols:
                    last_op, last_image = "", ""
                    while True:
                        rows = db.execute(
                            "SELECT operation_id,image_id,status,receipt_json FROM review_transfer_receipts "
                            "WHERE operation_id>? OR (operation_id=? AND image_id>?) ORDER BY operation_id,image_id LIMIT ?",
                            (last_op, last_op, last_image, self.page_size),
                        ).fetchall()
                        if not rows:
                            break
                        for row in rows:
                            last_op, last_image = str(row["operation_id"]), str(row["image_id"])
                            op, image_id = last_op, last_image
                            receipt_sha = sha256_text(str(row["receipt_json"] or ""))
                            self.emit_asset(asset_record(
                                kind="annotation_review_receipt", scope=scope, project_id=project_id,
                                asset_id=f"{task_id}:{op}:{image_id}",
                                identity={"project_id": project_id, "task_id": task_id, "operation_id": op, "image_id": image_id, "status": str(row["status"] or ""), "receipt_digest": receipt_sha},
                                state={"status": str(row["status"] or ""), "receipt_digest": receipt_sha},
                                classification="historical_evidence_dependency",
                                evidence_map={"record_exists": "PASS", "reference_resolved": "UNKNOWN", "metadata_consistent": "PASS", "historical_evidence_complete": "PASS"},
                                observed_path=f"task_runtime/artifacts/{task_id}/candidates/items.sqlite3:review_transfer_receipts",
                            ))
                            self.relation("review_receipt_for_candidate", "annotation_review_receipt", f"{project_id}:{task_id}:{op}:{image_id}", "annotation_candidate", f"{project_id}:{task_id}:{image_id}", scope=scope, via="review_transfer_receipts", qualifier=op)
                        if len(rows) < self.page_size:
                            break
        finally:
            db.close()

    def _check_candidate_formal_conflict(self, project_id: str, task_id: str, image_ids: list[str]) -> None:
        if not image_ids:
            return
        project_dir = safe_join(self.root / "projects", project_id)
        annotation_db = project_dir / "annotations.sqlite3"
        if not annotation_db.is_file():
            return
        try:
            with open_readonly_sqlite(annotation_db, self.root) as adb:
                for start in range(0, len(image_ids), 200):
                    batch = image_ids[start:start + 200]
                    rows = adb.execute(
                        f"SELECT image_id FROM annotations WHERE image_id IN ({','.join('?' for _ in batch)})",
                        batch,
                    ).fetchall()
                    for row in rows:
                        image_id = str(row[0])
                        self.emit_finding(finding(
                            "FORMAL_GT_WITH_UNFINISHED_CANDIDATE_REVIEW", severity="UNKNOWN",
                            project_id=project_id, asset_kind="annotation_candidate", asset_id=f"{task_id}:{image_id}",
                            expected="candidate review completed before/with formal GT; draft-only changes are not formal GT",
                            observed="formal GT row exists while candidate is active with draft revision",
                            evidence_source="task_runtime/artifacts/<task>/candidates/items.sqlite3",
                            impact="正式 GT 与候选/草稿审核状态需人工核对，不得把草稿当正式 GT",
                        ))
        except AuditError:
            pass

    @staticmethod
    def _remember_bounded(cache: dict[Any, Any], key: Any, value: Any, *, limit: int) -> None:
        if key not in cache and len(cache) >= limit:
            cache.pop(next(iter(cache)))
        cache[key] = value

    def _emit_usage_finding_once(
        self,
        code: str,
        *,
        severity: str = "ERROR",
        project_id: str = "",
        asset_kind: str = "",
        asset_id: str = "",
        expected: str = "",
        observed: str = "",
        evidence_source: str = "task_runtime/tasks.sqlite3:training_material_usage",
        impact: str = "",
        details: Mapping[str, Any] | None = None,
    ) -> None:
        key = canonical_json([code, project_id, asset_kind, asset_id, expected, observed])
        if key in self._usage_finding_recent:
            return
        if len(self._usage_finding_recent) >= 1024:
            self._usage_finding_recent.pop(next(iter(self._usage_finding_recent)))
        self._usage_finding_recent[key] = None
        self.emit_finding(finding(
            code, severity=severity, project_id=project_id, asset_kind=asset_kind,
            asset_id=asset_id, expected=expected, observed=observed,
            evidence_source=evidence_source, impact=impact, details=details,
        ))

    def _usage_material_status(self, project_id: str, image_id: str) -> dict[str, Any]:
        key = (project_id, image_id)
        cached = self._usage_material_cache.get(key)
        if cached is not None:
            return cached
        result: dict[str, Any] = {"active": False, "retired": [], "content_sha256": "", "error": ""}
        try:
            project_dir = safe_join(self.root / "projects", project_id)
            db_path = project_dir / "materials.sqlite3"
            if not db_path.is_file():
                result["error"] = "MATERIALS_DB_MISSING"
            else:
                with open_readonly_sqlite(db_path, self.root, frozen_copy=self.frozen_copy) as mdb:
                    if not sqlite_table_exists(mdb, "materials"):
                        result["error"] = "MATERIALS_SCHEMA_UNSUPPORTED"
                    else:
                        columns = set(sqlite_table_columns(mdb, "materials"))
                        if "id" not in columns:
                            result["error"] = "MATERIALS_SCHEMA_UNSUPPORTED"
                        else:
                            if "content_sha256" in columns:
                                row = mdb.execute(
                                    "SELECT content_sha256 FROM materials WHERE id=? LIMIT 1", (image_id,),
                                ).fetchone()
                            else:
                                row = mdb.execute("SELECT id FROM materials WHERE id=? LIMIT 1", (image_id,)).fetchone()
                            if row is not None:
                                result["active"] = True
                                if "content_sha256" in columns and row.keys() and "content_sha256" in row.keys():
                                    result["content_sha256"] = str(row["content_sha256"] or "").strip().lower()
                            if sqlite_table_exists(mdb, "material_retirements"):
                                rcols = set(sqlite_table_columns(mdb, "material_retirements"))
                                if {"task_id", "image_id"} <= rcols:
                                    sha_col = "content_sha256" if "content_sha256" in rcols else "''"
                                    rows = mdb.execute(
                                        f"SELECT task_id,image_id,{sha_col} AS retired_sha FROM material_retirements "
                                        "WHERE image_id=? ORDER BY task_id LIMIT 50",
                                        (image_id,),
                                    ).fetchall()
                                    for retired_row in rows:
                                        retired_sha = str(retired_row["retired_sha"] or "").strip().lower()
                                        result["retired"].append({
                                            "task_id": str(retired_row["task_id"] or ""),
                                            "image_id": str(retired_row["image_id"] or ""),
                                            "content_sha256": retired_sha,
                                        })
                                        if not result["content_sha256"] and retired_sha:
                                            result["content_sha256"] = retired_sha
        except (AuditError, PathSafetyError) as error:
            result["error"] = str(getattr(error, "code", "") or type(error).__name__)
        except Exception as error:
            result["error"] = type(error).__name__
        self._remember_bounded(self._usage_material_cache, key, result, limit=512)
        return result

    def _usage_algorithm_status(self, project_id: str, algorithm_id: str) -> dict[str, Any]:
        key = (project_id, algorithm_id)
        cached = self._usage_algorithm_cache.get(key)
        if cached is not None:
            return cached
        result: dict[str, Any] = {"exists": False, "project_id": "", "error": ""}
        try:
            project_dir = safe_join(self.root / "projects", project_id)
            db_path = project_dir / "algorithms.sqlite3"
            if not db_path.is_file():
                result["error"] = "ALGORITHMS_DB_MISSING"
            else:
                with open_readonly_sqlite(db_path, self.root, frozen_copy=self.frozen_copy) as adb:
                    if not sqlite_table_exists(adb, "algorithms"):
                        result["error"] = "ALGORITHMS_SCHEMA_UNSUPPORTED"
                    else:
                        cols = set(sqlite_table_columns(adb, "algorithms"))
                        if "id" not in cols:
                            result["error"] = "ALGORITHMS_SCHEMA_UNSUPPORTED"
                        else:
                            if "project_id" in cols:
                                row = adb.execute(
                                    "SELECT project_id FROM algorithms WHERE id=? LIMIT 1", (algorithm_id,),
                                ).fetchone()
                            else:
                                row = adb.execute("SELECT id FROM algorithms WHERE id=? LIMIT 1", (algorithm_id,)).fetchone()
                            if row is not None:
                                result["exists"] = True
                                result["project_id"] = str(row["project_id"] or "") if "project_id" in row.keys() else project_id
        except (AuditError, PathSafetyError) as error:
            result["error"] = str(getattr(error, "code", "") or type(error).__name__)
        except Exception as error:
            result["error"] = type(error).__name__
        self._remember_bounded(self._usage_algorithm_cache, key, result, limit=512)
        return result

    def _usage_snapshot_evidence(self, project_id: str, snapshot_id: str) -> dict[str, Any]:
        key = (project_id, snapshot_id)
        cached = self._usage_snapshot_cache.get(key)
        if cached is not None:
            return cached
        result: dict[str, Any] = {
            "status": "MISSING", "error": "", "by_image": {}, "role_ids": {},
        }
        if not str(snapshot_id or "").strip():
            result["status"] = "MISSING_ID"
            self._remember_bounded(self._usage_snapshot_cache, key, result, limit=4)
            return result
        try:
            project_dir = safe_join(self.root / "projects", project_id)
            snapshot_path = safe_join(project_dir / "snapshots", f"{snapshot_id}.json")
        except PathSafetyError as error:
            result["status"] = "PATH_UNSAFE"
            result["error"] = error.code
            self._remember_bounded(self._usage_snapshot_cache, key, result, limit=4)
            return result
        if not snapshot_path.is_file():
            result["status"] = "MISSING"
        else:
            value, error = read_json_if_exists(snapshot_path, self.root)
            if error or not isinstance(value, dict):
                result["status"] = "UNREADABLE"
                result["error"] = error or "NOT_OBJECT"
            else:
                try:
                    from ..snapshots import snapshot_content_matches_identity
                    identity_ok = bool(snapshot_content_matches_identity(value, snapshot_id))
                except Exception:
                    identity_ok = False
                if not identity_ok:
                    result["status"] = "IDENTITY_MISMATCH"
                else:
                    result["status"] = "OK"
                    images = value.get("images") if isinstance(value.get("images"), list) else []
                    by_image: dict[str, list[dict[str, Any]]] = {}
                    for item in images:
                        if not isinstance(item, Mapping):
                            continue
                        image_id = str(item.get("image_id") or item.get("id") or "")
                        if not image_id:
                            continue
                        by_image.setdefault(image_id, []).append({
                            "role": str(item.get("role") or ""),
                            "annotation_hash": str(item.get("annotation_hash") or "").strip(),
                            "content_sha256": str(item.get("content_sha256") or "").strip().lower(),
                        })
                    role_ids: dict[str, set[str]] = {}
                    ids = value.get("ids") if isinstance(value.get("ids"), Mapping) else {}
                    for role, members in ids.items():
                        if isinstance(members, list):
                            role_ids[str(role)] = {str(member) for member in members if str(member)}
                    result["by_image"] = by_image
                    result["role_ids"] = role_ids
        self._remember_bounded(self._usage_snapshot_cache, key, result, limit=4)
        return result

    def _usage_task_context(self, db, task_id: str, project_id: str) -> dict[str, Any]:
        key = (project_id, task_id)
        cached = self._usage_task_context_cache.get(key)
        if cached is not None:
            return cached
        ctx: dict[str, Any] = {
            "exists": False, "tombstone": False, "project_id": "", "kind": "",
            "payload_ref": "", "payload": {}, "payload_error": "", "payload_loaded": False,
            "freeze_ref": "", "freeze_ref_declared": False, "freeze": None,
            "freeze_error": "", "declared_snapshot_id": "", "freeze_snapshot_id": "",
            "input_freeze_id": "", "freeze_input_freeze_id": "",
        }
        try:
            row = db.execute(
                "SELECT task_id,project_id,kind,status,payload_ref,result_ref,log_ref "
                "FROM tasks WHERE task_id=? LIMIT 1", (task_id,),
            ).fetchone()
            if row is None:
                if sqlite_table_exists(db, "task_tombstones") and {"task_id", "project_id", "kind"} <= set(sqlite_table_columns(db, "task_tombstones")):
                    tomb = db.execute(
                        "SELECT project_id,kind FROM task_tombstones WHERE task_id=? LIMIT 1", (task_id,),
                    ).fetchone()
                    if tomb is not None:
                        ctx.update({
                            "exists": True, "tombstone": True,
                            "project_id": str(tomb["project_id"] or ""),
                            "kind": str(tomb["kind"] or ""),
                        })
            else:
                ctx.update({
                    "exists": True, "project_id": str(row["project_id"] or ""),
                    "kind": str(row["kind"] or ""), "payload_ref": str(row["payload_ref"] or ""),
                })
                try:
                    artifacts_root = safe_join(self.root / "task_runtime" / "artifacts", task_id)
                except PathSafetyError as error:
                    artifacts_root = None
                    ctx["payload_error"] = error.code
                if artifacts_root is not None and ctx["payload_ref"]:
                    try:
                        payload_path = safe_join(artifacts_root, ctx["payload_ref"])
                    except PathSafetyError as error:
                        payload_path = None
                        ctx["payload_error"] = error.code
                    if payload_path is not None:
                        value, error = read_json_if_exists(payload_path, self.root)
                        if error:
                            ctx["payload_error"] = error
                        elif not isinstance(value, dict):
                            ctx["payload_error"] = "NOT_OBJECT"
                        else:
                            ctx["payload"] = value
                            ctx["payload_loaded"] = True
                elif artifacts_root is not None:
                    ctx["payload_error"] = "PAYLOAD_REF_MISSING"
                payload = ctx["payload"]
                ctx["declared_snapshot_id"] = str(payload.get("snapshot_id") or "")
                ctx["input_freeze_id"] = str(payload.get("input_freeze_id") or "")
                freeze_ref = str(payload.get("input_freeze_ref") or "").strip()
                ctx["freeze_ref_declared"] = bool(freeze_ref)
                ctx["freeze_ref"] = freeze_ref or "input-freeze.json"
                if artifacts_root is not None:
                    try:
                        freeze_path = safe_join(artifacts_root, ctx["freeze_ref"])
                    except PathSafetyError as error:
                        freeze_path = None
                        ctx["freeze_error"] = error.code
                    if freeze_path is not None and freeze_path.is_file():
                        value, error = read_json_if_exists(freeze_path, self.root)
                        if error or not isinstance(value, dict):
                            ctx["freeze_error"] = error or "NOT_OBJECT"
                        else:
                            ctx["freeze"] = value
                            ctx["freeze_snapshot_id"] = str(value.get("snapshot_id") or "")
                            ctx["freeze_input_freeze_id"] = str(value.get("input_freeze_id") or "")
        except AuditError as error:
            ctx["payload_error"] = error.code
        self._remember_bounded(self._usage_task_context_cache, key, ctx, limit=64)
        return ctx

    def _usage_version_snapshots(
        self, project_id: str, algorithm_id: str, task_id: str,
    ) -> list[tuple[str, str]]:
        key = (project_id, algorithm_id, task_id)
        cached = self._usage_version_snapshot_cache.get(key)
        if cached is not None:
            return cached
        result: list[tuple[str, str]] = []
        try:
            project_dir = safe_join(self.root / "projects", project_id)
            db_path = project_dir / "algorithms.sqlite3"
            if db_path.is_file():
                with open_readonly_sqlite(db_path, self.root, frozen_copy=self.frozen_copy) as adb:
                    if sqlite_table_exists(adb, "algorithm_versions"):
                        cols = set(sqlite_table_columns(adb, "algorithm_versions"))
                        if {"id", "algorithm_id", "training_job_id", "payload_json"} <= cols:
                            rows = adb.execute(
                                "SELECT id,payload_json FROM algorithm_versions "
                                "WHERE training_job_id=? AND algorithm_id=? ORDER BY id LIMIT 500",
                                (task_id, algorithm_id),
                            ).fetchall()
                            for row in rows:
                                try:
                                    payload = json.loads(str(row["payload_json"] or "{}"))
                                except ValueError:
                                    payload = {}
                                if not isinstance(payload, Mapping):
                                    payload = {}
                                lineage = payload.get("training_lineage") if isinstance(payload.get("training_lineage"), Mapping) else {}
                                version_snapshot = str(payload.get("snapshot_id") or lineage.get("snapshot_id") or "")
                                if version_snapshot:
                                    result.append((str(row["id"]), version_snapshot))
        except (AuditError, PathSafetyError):
            result = []
        self._remember_bounded(self._usage_version_snapshot_cache, key, result, limit=128)
        return result

    def _validate_training_usage_row(
        self,
        db,
        *,
        project_id: str,
        algorithm_id: str,
        task_id: str,
        snapshot_id: str,
        image_id: str,
        role: str,
        annotation_hash: str,
    ) -> dict[str, Any]:
        material = self._usage_material_status(project_id, image_id)
        algorithm = self._usage_algorithm_status(project_id, algorithm_id)
        task_ctx = self._usage_task_context(db, task_id, project_id)
        evidence_source = "task_runtime/tasks.sqlite3:training_material_usage"

        if not task_ctx["exists"]:
            self._emit_usage_finding_once(
                "TRAINING_USAGE_TASK_MISSING", severity="ERROR", project_id=project_id,
                asset_kind="task", asset_id=task_id,
                expected="existing task row or legitimate tombstone",
                observed="missing", evidence_source=evidence_source,
                impact="训练使用记录关联任务不存在，不能输出完整验收通过",
            )
        elif task_ctx["project_id"] and task_ctx["project_id"] != project_id:
            self._emit_usage_finding_once(
                "TRAINING_USAGE_TASK_PROJECT_MISMATCH", severity="ERROR", project_id=project_id,
                asset_kind="task", asset_id=task_id,
                expected=f"task belongs to project {project_id}",
                observed=task_ctx["project_id"], evidence_source=evidence_source,
                impact="跨项目任务不能作为当前项目训练使用证据",
            )
        elif not task_ctx["tombstone"]:
            payload = task_ctx["payload"]
            if task_ctx["payload_error"]:
                self._emit_usage_finding_once(
                    "TRAINING_USAGE_TASK_PAYLOAD_UNREADABLE", severity="UNKNOWN",
                    project_id=project_id, asset_kind="task", asset_id=task_id,
                    expected="readable frozen task payload", observed=task_ctx["payload_error"],
                    evidence_source=f"task_runtime/artifacts/{task_id}/{task_ctx['payload_ref']}",
                    impact="任务冻结引用不可读，历史训练输入证据不完整",
                )
            else:
                declared_snapshot = str(task_ctx["declared_snapshot_id"] or "")
                if declared_snapshot and declared_snapshot != snapshot_id:
                    self._emit_usage_finding_once(
                        "TRAINING_USAGE_TASK_SNAPSHOT_MISMATCH", severity="ERROR",
                        project_id=project_id, asset_kind="task", asset_id=task_id,
                        expected=f"task snapshot_id={snapshot_id}", observed=declared_snapshot,
                        evidence_source=f"task_runtime/artifacts/{task_id}/{task_ctx['payload_ref']}",
                        impact="任务冻结快照身份与训练使用记录冲突",
                    )
                elif not declared_snapshot:
                    self._emit_usage_finding_once(
                        "TRAINING_TASK_SNAPSHOT_REFERENCE_MISSING", severity="UNKNOWN",
                        project_id=project_id, asset_kind="task", asset_id=task_id,
                        expected="task payload snapshot_id",
                        observed="missing", evidence_source=f"task_runtime/artifacts/{task_id}/{task_ctx['payload_ref']}",
                        impact="任务未声明快照身份，历史训练输入身份无法证明",
                    )
                payload_algorithm = str(payload.get("algorithm_asset_id") or payload.get("asset_algorithm_id") or "")
                if payload_algorithm and payload_algorithm != algorithm_id:
                    self._emit_usage_finding_once(
                        "TRAINING_USAGE_ALGORITHM_TASK_MISMATCH", severity="ERROR",
                        project_id=project_id, asset_kind="task", asset_id=task_id,
                        expected=f"task algorithm {algorithm_id}", observed=payload_algorithm,
                        evidence_source=f"task_runtime/artifacts/{task_id}/{task_ctx['payload_ref']}",
                        impact="任务冻结算法身份与训练使用记录冲突",
                    )
                freeze = task_ctx["freeze"]
                if isinstance(freeze, Mapping):
                    freeze_snapshot = str(task_ctx["freeze_snapshot_id"] or "")
                    if not freeze_snapshot:
                        self._emit_usage_finding_once(
                            "TRAINING_INPUT_FREEZE_SNAPSHOT_MISSING", severity="UNKNOWN",
                            project_id=project_id, asset_kind="task", asset_id=task_id,
                            expected="input freeze snapshot_id", observed="missing",
                            evidence_source=f"task_runtime/artifacts/{task_id}/{task_ctx['freeze_ref']}",
                            impact="任务冻结引用缺少快照身份，历史输入证据不完整",
                        )
                    elif freeze_snapshot != snapshot_id:
                        self._emit_usage_finding_once(
                            "TRAINING_USAGE_FREEZE_SNAPSHOT_MISMATCH", severity="ERROR",
                            project_id=project_id, asset_kind="task", asset_id=task_id,
                            expected=f"usage snapshot_id={snapshot_id}", observed=freeze_snapshot,
                            evidence_source=f"task_runtime/artifacts/{task_id}/{task_ctx['freeze_ref']}",
                            impact="任务冻结引用与训练使用记录快照身份冲突",
                        )
                    if freeze_snapshot and declared_snapshot and freeze_snapshot != declared_snapshot:
                        self._emit_usage_finding_once(
                            "TRAINING_TASK_FREEZE_SNAPSHOT_MISMATCH", severity="ERROR",
                            project_id=project_id, asset_kind="task", asset_id=task_id,
                            expected=f"task snapshot_id={declared_snapshot}", observed=freeze_snapshot,
                            evidence_source=f"task_runtime/artifacts/{task_id}/{task_ctx['freeze_ref']}",
                            impact="任务载荷与输入冻结引用的快照身份冲突",
                        )
                    if task_ctx["input_freeze_id"] and task_ctx["freeze_input_freeze_id"] and task_ctx["input_freeze_id"] != task_ctx["freeze_input_freeze_id"]:
                        self._emit_usage_finding_once(
                            "TRAINING_INPUT_FREEZE_ID_MISMATCH", severity="ERROR",
                            project_id=project_id, asset_kind="task", asset_id=task_id,
                            expected=f"input_freeze_id={task_ctx['input_freeze_id']}",
                            observed=task_ctx["freeze_input_freeze_id"],
                            evidence_source=f"task_runtime/artifacts/{task_id}/{task_ctx['freeze_ref']}",
                            impact="任务载荷与输入冻结引用的冻结身份冲突",
                        )
                else:
                    severity = "ERROR" if task_ctx["freeze_error"] in {"INVALID_JSON", "PATH_LINK_REJECTED", "PATH_ESCAPE"} else "UNKNOWN"
                    self._emit_usage_finding_once(
                        "TRAINING_INPUT_FREEZE_MISSING", severity=severity,
                        project_id=project_id, asset_kind="task", asset_id=task_id,
                        expected=f"readable input freeze {task_ctx['freeze_ref']}",
                        observed=task_ctx["freeze_error"] or "missing",
                        evidence_source=f"task_runtime/artifacts/{task_id}/{task_ctx['freeze_ref']}",
                        impact="任务输入冻结证据缺失或损坏，历史训练关联不完整",
                    )

        if algorithm["error"]:
            self._emit_usage_finding_once(
                "TRAINING_USAGE_ALGORITHM_UNVERIFIABLE", severity="UNKNOWN",
                project_id=project_id, asset_kind="algorithm", asset_id=algorithm_id,
                expected="readable project algorithms.sqlite3", observed=algorithm["error"],
                evidence_source=f"projects/{project_id}/algorithms.sqlite3",
                impact="训练使用记录的算法归属无法验证",
            )
        elif not algorithm["exists"]:
            self._emit_usage_finding_once(
                "TRAINING_USAGE_ALGORITHM_MISSING", severity="ERROR",
                project_id=project_id, asset_kind="algorithm", asset_id=algorithm_id,
                expected="existing algorithm in project", observed="missing",
                evidence_source=f"projects/{project_id}/algorithms.sqlite3",
                impact="训练使用记录关联算法在当前项目不存在",
            )
        elif algorithm["project_id"] and algorithm["project_id"] != project_id:
            self._emit_usage_finding_once(
                "TRAINING_USAGE_ALGORITHM_PROJECT_MISMATCH", severity="ERROR",
                project_id=project_id, asset_kind="algorithm", asset_id=algorithm_id,
                expected=f"algorithm belongs to project {project_id}",
                observed=algorithm["project_id"],
                evidence_source=f"projects/{project_id}/algorithms.sqlite3",
                impact="跨项目算法不能作为当前项目训练使用证据",
            )

        snapshot = self._usage_snapshot_evidence(project_id, snapshot_id)
        snapshot_status = str(snapshot.get("status") or "MISSING")
        if not str(snapshot_id or "").strip() or snapshot_status == "MISSING_ID":
            self._emit_usage_finding_once(
                "TRAINING_USAGE_SNAPSHOT_MISSING", severity="ERROR",
                project_id=project_id, asset_kind="training_snapshot", asset_id=str(snapshot_id or ""),
                expected="non-empty snapshot_id with frozen snapshot file",
                observed="snapshot_id missing", evidence_source=evidence_source,
                impact="训练使用记录缺少快照引用，不能输出完整验收通过",
            )
        elif snapshot_status == "MISSING":
            self._emit_usage_finding_once(
                "TRAINING_USAGE_SNAPSHOT_MISSING", severity="ERROR",
                project_id=project_id, asset_kind="training_snapshot", asset_id=snapshot_id,
                expected=f"projects/{project_id}/snapshots/{snapshot_id}.json",
                observed="missing", evidence_source=f"projects/{project_id}/snapshots",
                impact="训练使用记录引用的冻结快照文件不存在",
            )
        elif snapshot_status in {"UNREADABLE", "PATH_UNSAFE"}:
            self._emit_usage_finding_once(
                "TRAINING_USAGE_SNAPSHOT_UNREADABLE", severity="ERROR",
                project_id=project_id, asset_kind="training_snapshot", asset_id=snapshot_id,
                expected="readable frozen snapshot under project snapshots",
                observed=f"{snapshot_status}:{snapshot.get('error') or ''}",
                evidence_source=f"projects/{project_id}/snapshots",
                impact="训练使用记录引用的冻结快照无法读取",
            )
        elif snapshot_status == "IDENTITY_MISMATCH":
            self._emit_usage_finding_once(
                "TRAINING_USAGE_SNAPSHOT_IDENTITY_MISMATCH", severity="ERROR",
                project_id=project_id, asset_kind="training_snapshot", asset_id=snapshot_id,
                expected="snapshot content matches snapshot_id",
                observed="mismatch", evidence_source=f"projects/{project_id}/snapshots/{snapshot_id}.json",
                impact="冻结快照内容身份与记录摘要不一致",
            )
        elif snapshot_status == "OK":
            if role not in {"train", "validation", "test"}:
                self._emit_usage_finding_once(
                    "TRAINING_USAGE_ROLE_INVALID", severity="ERROR",
                    project_id=project_id, asset_kind="training_snapshot", asset_id=snapshot_id,
                    expected="train/validation/test role", observed=role or "empty",
                    evidence_source=evidence_source, impact="训练素材角色不在合法冻结口径内",
                )
            rows_for_image = list((snapshot.get("by_image") or {}).get(image_id, []))
            role_ids = snapshot.get("role_ids") or {}
            matched = next((item for item in rows_for_image if str(item.get("role") or "") == role), None)
            if role_ids and role in role_ids and image_id not in role_ids[role]:
                self._emit_usage_finding_once(
                    "TRAINING_USAGE_ROLE_MISMATCH", severity="ERROR",
                    project_id=project_id, asset_kind="material", asset_id=image_id,
                    expected=f"snapshot role contains {image_id} in {role}",
                    observed=f"role_ids has image in {sorted(r for r, members in role_ids.items() if image_id in members)}",
                    evidence_source=f"projects/{project_id}/snapshots/{snapshot_id}.json",
                    impact="训练使用记录角色与冻结快照角色不一致",
                )
            if not rows_for_image:
                self._emit_usage_finding_once(
                    "TRAINING_USAGE_SNAPSHOT_IMAGE_MISSING", severity="ERROR",
                    project_id=project_id, asset_kind="material", asset_id=image_id,
                    expected=f"image {image_id} in snapshot {snapshot_id}",
                    observed="missing", evidence_source=f"projects/{project_id}/snapshots/{snapshot_id}.json",
                    impact="训练使用记录引用的素材不在其冻结快照内",
                )
            elif matched is None:
                if any(not str(item.get("role") or "") for item in rows_for_image):
                    matched = rows_for_image[0]
                else:
                    self._emit_usage_finding_once(
                        "TRAINING_USAGE_ROLE_MISMATCH", severity="ERROR",
                        project_id=project_id, asset_kind="material", asset_id=image_id,
                        expected=f"snapshot image role {role}",
                        observed=",".join(sorted({str(item.get("role") or "") for item in rows_for_image})),
                        evidence_source=f"projects/{project_id}/snapshots/{snapshot_id}.json",
                        impact="训练使用记录角色与冻结快照角色不一致",
                    )
            if matched is not None:
                snapshot_hash = str(matched.get("annotation_hash") or "").strip()
                usage_hash = str(annotation_hash or "").strip()
                if snapshot_hash and usage_hash and snapshot_hash != usage_hash:
                    self._emit_usage_finding_once(
                        "TRAINING_USAGE_ANNOTATION_MISMATCH", severity="ERROR",
                        project_id=project_id, asset_kind="material", asset_id=image_id,
                        expected=f"frozen annotation_hash={snapshot_hash}", observed=usage_hash,
                        evidence_source=f"projects/{project_id}/snapshots/{snapshot_id}.json",
                        impact="训练使用记录历史标注身份与冻结快照不一致",
                    )
                elif snapshot_hash and not usage_hash:
                    self._emit_usage_finding_once(
                        "TRAINING_USAGE_ANNOTATION_MISSING", severity="UNKNOWN",
                        project_id=project_id, asset_kind="material", asset_id=image_id,
                        expected=f"frozen annotation_hash={snapshot_hash}", observed="usage annotation_hash missing",
                        evidence_source=evidence_source,
                        impact="训练使用记录缺少历史标注身份，不能宣告历史证据完整",
                    )
                snapshot_content = str(matched.get("content_sha256") or "").strip().lower()
                material_content = str(material.get("content_sha256") or "").strip().lower()
                if snapshot_content and material_content and snapshot_content != material_content:
                    self._emit_usage_finding_once(
                        "TRAINING_USAGE_MATERIAL_CONTENT_MISMATCH", severity="ERROR",
                        project_id=project_id, asset_kind="material", asset_id=image_id,
                        expected=f"frozen content_sha256={snapshot_content}", observed=material_content,
                        evidence_source=f"projects/{project_id}/snapshots/{snapshot_id}.json",
                        impact="冻结快照素材内容摘要与当前/历史素材记录冲突",
                    )

        if material["error"]:
            self._emit_usage_finding_once(
                "TRAINING_USAGE_MATERIAL_UNVERIFIABLE", severity="UNKNOWN",
                project_id=project_id, asset_kind="material", asset_id=image_id,
                expected="readable project material records", observed=material["error"],
                evidence_source=f"projects/{project_id}/materials.sqlite3",
                impact="训练使用记录关联素材归属无法验证",
            )
        elif not material["active"] and not material["retired"]:
            self._emit_usage_finding_once(
                "TRAINING_USAGE_MATERIAL_MISSING", severity="ERROR",
                project_id=project_id, asset_kind="material", asset_id=image_id,
                expected="existing material or legitimate material_retirements history in project",
                observed="missing", evidence_source=evidence_source,
                impact="训练使用关系指向不存在素材，不能输出完整验收通过或保留幽灵关系",
            )

        for version_id, version_snapshot in self._usage_version_snapshots(project_id, algorithm_id, task_id):
            if version_snapshot != snapshot_id:
                self._emit_usage_finding_once(
                    "TRAINING_USAGE_VERSION_SNAPSHOT_MISMATCH", severity="ERROR",
                    project_id=project_id, asset_kind="algorithm_version",
                    asset_id=f"{algorithm_id}:{version_id}",
                    expected=f"usage snapshot_id={snapshot_id}", observed=version_snapshot,
                    evidence_source=f"projects/{project_id}/algorithms.sqlite3",
                    impact="模型版本快照身份与训练使用记录冲突",
                )
        return material

    def _usage_frozen_trust_state(self, project_id: str, ctx: Mapping[str, Any]) -> dict[str, Any]:
        if ctx.get("tombstone"):
            return {"state": "NOT_APPLICABLE", "reason": "tombstone"}
        if ctx.get("payload_error") or not ctx.get("payload_loaded"):
            return {"state": "UNVERIFIABLE", "reason": f"payload:{ctx.get('payload_error') or 'NOT_LOADED'}"}
        declared = str(ctx.get("declared_snapshot_id") or "")
        freeze = ctx.get("freeze")
        freeze_error = str(ctx.get("freeze_error") or "")
        freeze_ref_declared = bool(ctx.get("freeze_ref_declared"))
        if not isinstance(freeze, Mapping):
            if not declared and not freeze_ref_declared and not freeze_error:
                return {"state": "NO_DECLARATION", "reason": "no_frozen_declaration"}
            corrupt = freeze_error in {"INVALID_JSON", "PATH_LINK_REJECTED", "PATH_ESCAPE"} or freeze_error.startswith("INVALID_JSON:")
            return {"state": "CONFLICT" if corrupt else "UNVERIFIABLE",
                    "reason": f"freeze:{freeze_error or 'missing'}"}
        freeze_snapshot = str(ctx.get("freeze_snapshot_id") or "")
        if not freeze_snapshot:
            return {"state": "UNVERIFIABLE", "reason": "freeze_snapshot_missing"}
        if declared and declared != freeze_snapshot:
            return {"state": "CONFLICT", "reason": "freeze_snapshot_mismatch",
                    "snapshot_id": freeze_snapshot}
        if not declared:
            return {"state": "UNVERIFIABLE", "reason": "payload_snapshot_missing",
                    "snapshot_id": freeze_snapshot}
        snapshot = self._usage_snapshot_evidence(project_id, freeze_snapshot)
        snapshot_status = str(snapshot.get("status") or "MISSING")
        if snapshot_status == "IDENTITY_MISMATCH":
            return {"state": "IDENTITY_MISMATCH", "reason": "snapshot_identity_mismatch",
                    "snapshot_id": freeze_snapshot}
        if snapshot_status != "OK":
            return {"state": "UNVERIFIABLE", "reason": f"snapshot:{snapshot_status}",
                    "snapshot_id": freeze_snapshot}
        return {"state": "TRUSTED", "reason": "", "snapshot_id": freeze_snapshot}

    def _verify_training_usage_structure(self, db, usage_state: Mapping[str, Any],
                                         coverage_state: Mapping[str, Any]) -> None:
        """Handle missing/incompatible projection and coverage declarations.

        Applies the real Owner boundary: complete coverage + trusted frozen
        training history + missing projection table is BLOCKED; historical tasks
        whose coverage/frozen evidence cannot be confirmed are UNKNOWN/INCOMPLETE;
        projects with no applicable training history remain compatible (no false
        block); missing/incompatible coverage declarations never assert missing
        rows or historical corruption.
        """
        usage_status = str(usage_state.get("status") or "")
        coverage_status = str(coverage_state.get("status") or "")
        if usage_status == SCHEMA_STATUS_TABLE_UNREADABLE:
            return
        need_usage_missing = usage_status == SCHEMA_STATUS_TABLE_MISSING
        need_coverage_structural = coverage_status != SCHEMA_STATUS_SCHEMA_SUPPORTED
        if not need_usage_missing and not need_coverage_structural:
            return
        if not sqlite_table_exists(db, "tasks"):
            return
        task_columns = set(sqlite_table_columns(db, "tasks"))
        if not {"task_id", "project_id", "kind", "status", "payload_ref", "result_ref"} <= task_columns:
            return
        project_scope = set(
            str(item) for item in self.filters.projects
            if str(item) and str(item) != "__trace_no_match__"
        ) if self.filters.projects else None
        if self.filters.projects and not project_scope:
            return
        projects = sorted(project_scope) if project_scope is not None else list(self.project_ids)
        if project_scope is None:
            extra = [str(row[0]) for row in db.execute(
                "SELECT DISTINCT project_id FROM tasks WHERE project_id<>'' ORDER BY project_id LIMIT 5000"
            ) if str(row[0]) not in projects]
            projects.extend(extra)
        for pid in projects:
            after = ""
            scanned = 0
            table_missing_error: dict[str, Any] | None = None
            table_missing_unknown_reason = ""
            table_missing_task_sample = ""
            table_missing_snapshot = ""
            coverage_history_found = False
            scan_limit_hit = False
            while True:
                rows = db.execute(
                    "SELECT task_id,project_id,kind,status,payload_ref,result_ref FROM tasks "
                    "WHERE project_id=? AND kind='TRAINING' AND task_id>? ORDER BY task_id LIMIT ?",
                    (pid, after, self.page_size),
                ).fetchall()
                if not rows:
                    break
                for raw_row in rows:
                    row = dict(raw_row)
                    after = str(row["task_id"] or "")
                    task_id = after
                    if scanned >= USAGE_EXPECTED_TASK_SCAN_BUDGET:
                        scan_limit_hit = True
                        break
                    scanned += 1
                    ctx = self._usage_task_context(db, task_id, pid)
                    if ctx.get("tombstone"):
                        continue
                    if not self._task_usage_stage_reached(pid, task_id, row, ctx, False):
                        continue
                    trust = self._usage_frozen_trust_state(pid, ctx)
                    if trust["state"] == "NO_DECLARATION":
                        continue
                    payload = ctx.get("payload") if ctx.get("payload_loaded") else {}
                    algorithm_id = ""
                    if isinstance(payload, Mapping):
                        algorithm_id = str(payload.get("algorithm_asset_id") or payload.get("asset_algorithm_id") or "")
                    coverage_complete = bool(
                        algorithm_id and coverage_status == SCHEMA_STATUS_SCHEMA_SUPPORTED
                        and self._usage_coverage_complete(db, pid, algorithm_id)
                    )
                    if need_coverage_structural:
                        coverage_history_found = True
                    if not need_usage_missing:
                        continue
                    if coverage_complete and trust["state"] == "TRUSTED":
                        table_missing_error = {
                            "task_id": task_id,
                            "snapshot_id": str(trust.get("snapshot_id") or ""),
                            "algorithm_id": algorithm_id,
                            "coverage_status": coverage_status,
                        }
                        break
                    if not table_missing_unknown_reason:
                        if not algorithm_id:
                            reason = "algorithm_identity_missing"
                        elif coverage_status != SCHEMA_STATUS_SCHEMA_SUPPORTED:
                            reason = f"coverage_schema_{coverage_status.lower()}"
                        elif not coverage_complete:
                            reason = "coverage_incomplete"
                        else:
                            reason = f"frozen_evidence_{trust['state'].lower()}:{trust.get('reason') or ''}"
                        table_missing_unknown_reason = reason
                        table_missing_task_sample = task_id
                        table_missing_snapshot = str(trust.get("snapshot_id") or "")
                if table_missing_error is not None or scan_limit_hit or len(rows) < self.page_size:
                    break
            if scan_limit_hit:
                if need_usage_missing or need_coverage_structural:
                    self.unsupported_sections.add("training_usage")
                    self._emit_usage_finding_once(
                        "TRAINING_USAGE_STRUCTURE_SCAN_INCOMPLETE", severity="UNKNOWN",
                        project_id=pid, asset_kind="training_usage_projection", asset_id=pid,
                        expected="bounded complete training usage structure verification",
                        observed=f"task_scan_budget={USAGE_EXPECTED_TASK_SCAN_BUDGET} reached",
                        evidence_source="task_runtime/tasks.sqlite3",
                        impact="未能在安全预算内确认训练使用表/覆盖声明与历史任务的关系",
                    )
                continue
            if table_missing_error is not None:
                self.unsupported_sections.add("training_usage")
                self._emit_usage_finding_once(
                    "TRAINING_USAGE_TABLE_MISSING", severity="ERROR",
                    project_id=pid, asset_kind="training_usage_projection", asset_id=pid,
                    expected="training_material_usage projection table present for complete coverage training history",
                    observed=(
                        f"table_missing;task={table_missing_error['task_id']};"
                        f"snapshot={table_missing_error['snapshot_id']};coverage=complete;frozen_evidence=trusted"
                    ),
                    evidence_source="task_runtime/tasks.sqlite3:training_material_usage",
                    impact="完整覆盖声明与可信冻结训练历史存在，但训练使用记录投影表整体缺失，历史训练关联无法核验且不能视为通过",
                    details={
                        "project_id": pid,
                        "table_status": usage_status,
                        "coverage_status": coverage_status,
                        **table_missing_error,
                    },
                )
            elif need_usage_missing and table_missing_unknown_reason:
                self.unsupported_sections.add("training_usage")
                self._emit_usage_finding_once(
                    "TRAINING_USAGE_TABLE_MISSING", severity="UNKNOWN",
                    project_id=pid, asset_kind="training_usage_projection", asset_id=pid,
                    expected="training_material_usage projection table for historical training verification",
                    observed=(
                        f"table_missing;verification_unconfirmed={table_missing_unknown_reason};"
                        f"task={table_missing_task_sample}"
                    ),
                    evidence_source="task_runtime/tasks.sqlite3:training_material_usage",
                    impact="存在需要核验的训练历史且训练使用记录投影表缺失，但覆盖声明或冻结证据不足以判定确定缺失或完整",
                    details={
                        "project_id": pid,
                        "table_status": usage_status,
                        "coverage_status": coverage_status,
                        "task_id": table_missing_task_sample,
                        "snapshot_id": table_missing_snapshot,
                        "reason": table_missing_unknown_reason,
                    },
                )
            if need_coverage_structural and coverage_history_found:
                self.unsupported_sections.add("training_usage_coverage")
                if coverage_status == SCHEMA_STATUS_TABLE_MISSING:
                    code = "TRAINING_USAGE_COVERAGE_MISSING"
                    observed = "training_usage_coverage table missing"
                elif coverage_status == SCHEMA_STATUS_SCHEMA_UNSUPPORTED:
                    code = "TRAINING_USAGE_COVERAGE_SCHEMA_UNSUPPORTED"
                    observed = "missing_columns=" + ",".join(coverage_state.get("missing_columns") or [])
                elif coverage_status == SCHEMA_STATUS_TABLE_UNREADABLE:
                    code = "TRAINING_USAGE_COVERAGE_UNREADABLE"
                    observed = f"schema metadata error={coverage_state.get('error') or 'unreadable'}"
                else:
                    code = "TRAINING_USAGE_COVERAGE_UNKNOWN"
                    observed = f"status={coverage_status}"
                self._emit_usage_finding_once(
                    code, severity="UNKNOWN",
                    project_id=pid, asset_kind="training_usage_coverage", asset_id=pid,
                    expected="readable supported training_usage_coverage coverage declaration",
                    observed=observed,
                    evidence_source="task_runtime/tasks.sqlite3:training_usage_coverage",
                    impact="历史训练任务存在但覆盖声明缺失、不兼容或不可读取，不能推断完整性，也不得错误认定确定丢失",
                    details={
                        "project_id": pid,
                        "coverage_schema_status": coverage_status,
                        "columns": coverage_state.get("columns") or [],
                        "missing_columns": coverage_state.get("missing_columns") or [],
                    },
                )

    def _collect_training_usage(self, db) -> None:
        usage_state = training_usage_schema_state(db)
        columns = set(usage_state.get("columns") or [])
        if usage_state["status"] != SCHEMA_STATUS_SCHEMA_SUPPORTED:
            self.unsupported_sections.add("training_usage")
            if usage_state["status"] == SCHEMA_STATUS_SCHEMA_UNSUPPORTED:
                self.emit_finding(finding(
                    "TRAINING_USAGE_SCHEMA_UNSUPPORTED", severity="ERROR",
                    expected="training_material_usage projection schema",
                    observed=(
                        f"missing_columns={','.join(usage_state.get('missing_columns') or [])};"
                        f"columns={sorted(columns)[:12]}"
                    ),
                    evidence_source="task_runtime/tasks.sqlite3:training_material_usage",
                    details={
                        "missing_columns": usage_state.get("missing_columns") or [],
                        "table_status": usage_state["status"],
                    },
                ))
            elif usage_state["status"] == SCHEMA_STATUS_TABLE_UNREADABLE:
                self.emit_finding(finding(
                    "TRAINING_USAGE_TABLE_UNREADABLE", severity="UNKNOWN",
                    expected="readable training_material_usage projection schema",
                    observed=f"schema metadata error={usage_state.get('error') or 'unreadable'}",
                    evidence_source="task_runtime/tasks.sqlite3:training_material_usage",
                ))
            return
        last_task, last_image, last_role = "", "", ""
        count = 0
        while True:
            rows = db.execute(
                "SELECT project_id,algorithm_id,task_id,snapshot_id,image_id,role,tokens_json,annotation_hash,evidence,generation "
                "FROM training_material_usage "
                "WHERE task_id>? OR (task_id=? AND image_id>?) OR (task_id=? AND image_id=? AND role>?) "
                "ORDER BY task_id,image_id,role LIMIT ?",
                (last_task, last_task, last_image, last_task, last_image, last_role, self.page_size),
            ).fetchall()
            if not rows:
                break
            for row in rows:
                last_task, last_image, last_role = str(row["task_id"]), str(row["image_id"]), str(row["role"])
                count += 1
                project_id = str(row["project_id"] or "")
                if self.filters.projects and project_id not in self.filters.projects:
                    continue
                if self.filters.algorithms and str(row["algorithm_id"]) not in self.filters.algorithms:
                    continue
                if self.filters.materials and str(row["image_id"]) not in self.filters.materials:
                    continue
                if self.filters.tasks and str(row["task_id"]) not in self.filters.tasks:
                    continue
                scope = f"project:{project_id}"
                task_id = str(row["task_id"])
                image_id = str(row["image_id"])
                role = str(row["role"])
                qualifier = {
                    "algorithm_id": str(row["algorithm_id"]),
                    "snapshot_id": str(row["snapshot_id"]),
                    "role": role,
                    "annotation_hash": str(row["annotation_hash"] or ""),
                    "evidence": int(row["evidence"] or 0),
                    "generation": int(row["generation"] or 0),
                }
                material_status = self._validate_training_usage_row(
                    db,
                    project_id=project_id,
                    algorithm_id=str(row["algorithm_id"]),
                    task_id=task_id,
                    snapshot_id=str(row["snapshot_id"]),
                    image_id=image_id,
                    role=role,
                    annotation_hash=str(row["annotation_hash"] or ""),
                )
                if material_status.get("active"):
                    self.relation(
                        "task_uses_material", "task", task_id, "material", f"{project_id}:{image_id}",
                        scope=scope, via="training_material_usage", qualifier=qualifier, details=qualifier,
                    )
                elif material_status.get("retired"):
                    for retired in material_status.get("retired") or []:
                        retired_task = str(retired.get("task_id") or "")
                        retired_qualifier = {
                            **qualifier,
                            "material_state": "retired",
                            "retirement_task_id": retired_task,
                        }
                        self.relation(
                            "task_uses_material", "task", task_id, "retired_material",
                            f"{project_id}:{retired_task}:{image_id}",
                            scope=scope, via="training_material_usage",
                            qualifier=retired_qualifier, details=retired_qualifier,
                        )
            if len(rows) < self.page_size:
                break

    def _task_usage_stage_reached(self, project_id: str, task_id: str, row: Mapping[str, Any],
                                  ctx: Mapping[str, Any], has_usage: bool) -> bool:
        """Conservative proof that a formal training task reached usage write.

        A task only reserves/records training_material_usage when the worker
        persists the frozen snapshot (or TRAINING_PREPARE performs it). A task
        still queued, or one that failed/cancelled before that point, legitimately
        has no rows and must not be reported as missing.
        """
        if has_usage:
            return True
        status = str(row.get("status") or "").upper()
        if status in {"SUCCEEDED", "PARTIAL_SUCCESS"}:
            return True
        payload = ctx.get("payload") if ctx.get("payload_loaded") else {}
        if isinstance(payload, Mapping) and str(payload.get("training_input_state") or "").upper() == "READY":
            return True
        try:
            artifacts_root = safe_join(self.root / "task_runtime" / "artifacts", task_id)
        except PathSafetyError:
            return False
        for ref in ("snapshot.json", str(row.get("result_ref") or "")):
            if not ref:
                continue
            try:
                path = safe_join(artifacts_root, ref)
            except PathSafetyError:
                continue
            if path.is_file():
                return True
        try:
            checkpoint = safe_join(artifacts_root, "checkpoints/worker.json")
        except PathSafetyError:
            checkpoint = None
        if checkpoint is not None and checkpoint.is_file():
            value, error = read_json_if_exists(checkpoint, self.root)
            if not error and isinstance(value, Mapping) and str(value.get("stage") or "") in {"snapshot_ready", "committed"}:
                return True
        return False

    def _version_filter_tasks(self, project_id: str) -> set[str] | None:
        """Task ids referenced by an explicit --version filter, if any."""
        cached = self._version_filter_tasks_cache.get(project_id)
        if project_id in self._version_filter_tasks_cache:
            return cached
        versions = sorted({str(item) for item in self.filters.versions
                           if str(item) and str(item) != "__trace_no_match__"})
        if not versions:
            self._version_filter_tasks_cache[project_id] = None
            return None
        algorithm_filter = {str(item) for item in self.filters.algorithms
                            if str(item) and str(item) != "__trace_no_match__"}
        tasks: set[str] = set()
        try:
            project_dir = safe_join(self.root / "projects", project_id)
            db_path = project_dir / "algorithms.sqlite3"
            if db_path.is_file():
                with open_readonly_sqlite(db_path, self.root, frozen_copy=self.frozen_copy) as adb:
                    if sqlite_table_exists(adb, "algorithm_versions"):
                        cols = set(sqlite_table_columns(adb, "algorithm_versions"))
                        if {"id", "algorithm_id", "training_job_id", "payload_json"} <= cols:
                            for start in range(0, len(versions), 200):
                                batch = versions[start:start + 200]
                                placeholders = ",".join("?" for _ in batch)
                                rows = adb.execute(
                                    f"SELECT id,algorithm_id,training_job_id,payload_json FROM algorithm_versions WHERE id IN ({placeholders})",
                                    batch,
                                ).fetchall()
                                for row in rows:
                                    if algorithm_filter and str(row["algorithm_id"] or "") not in algorithm_filter:
                                        continue
                                    task_id = str(row["training_job_id"] or "")
                                    if not task_id:
                                        try:
                                            payload = json.loads(str(row["payload_json"] or "{}"))
                                        except ValueError:
                                            payload = {}
                                        if isinstance(payload, Mapping):
                                            lineage = payload.get("training_lineage") if isinstance(payload.get("training_lineage"), Mapping) else {}
                                            task_id = str(lineage.get("task_id") or "")
                                    if task_id:
                                        tasks.add(task_id)
        except (AuditError, PathSafetyError):
            self._version_filter_tasks_cache[project_id] = None
            return None
        self._version_filter_tasks_cache[project_id] = tasks
        return tasks

    def _verify_expected_training_usage(self, db) -> None:
        """Reverse check: trusted frozen evidence must have matching usage rows.

        Only complete-coverage scopes with authoritative frozen evidence can
        assert a row is missing. Old coverage gaps, unverifiable frozen evidence,
        legal tombstones and tasks that never reached the usage-write stage are
        not reported as missing.
        """
        usage_state = training_usage_schema_state(db)
        if usage_state["status"] != SCHEMA_STATUS_SCHEMA_SUPPORTED:
            return
        if not sqlite_table_exists(db, "tasks"):
            return
        task_columns = set(sqlite_table_columns(db, "tasks"))
        if not {"task_id", "project_id", "kind", "status", "payload_ref", "result_ref"} <= task_columns:
            return
        task_filter_values = [str(item) for item in self.filters.tasks if str(item) and str(item) != "__trace_no_match__"]
        if self.filters.tasks and not task_filter_values:
            return
        algorithm_filter = sorted({str(item) for item in self.filters.algorithms
                                   if str(item) and str(item) != "__trace_no_match__"})
        if self.filters.algorithms and not algorithm_filter:
            return
        material_filter = {str(item) for item in self.filters.materials
                           if str(item) and str(item) != "__trace_no_match__"}
        project_scope = set(str(item) for item in self.filters.projects if str(item) and str(item) != "__trace_no_match__") if self.filters.projects else None
        if self.filters.projects and not project_scope:
            return
        task_filter = set(task_filter_values) if task_filter_values else None

        def iter_training_rows():
            select_sql = (
                "SELECT task_id,project_id,kind,status,payload_ref,result_ref FROM tasks "
            )
            if task_filter is not None:
                ids = sorted(task_filter)
                batch_size = max(1, min(self.page_size, 200))
                for start in range(0, len(ids), batch_size):
                    batch = ids[start:start + batch_size]
                    placeholders = ",".join("?" for _ in batch)
                    rows = db.execute(
                        select_sql + f"WHERE task_id IN ({placeholders}) ORDER BY task_id", batch,
                    ).fetchall()
                    for row in rows:
                        yield row
                return
            projects = sorted(project_scope) if project_scope is not None else list(self.project_ids)
            # Include task rows for project ids that have no registry entry when
            # the caller requested a full inventory: they are still in scope.
            if project_scope is None:
                extra = [str(row[0]) for row in db.execute(
                    "SELECT DISTINCT project_id FROM tasks WHERE project_id<>'' ORDER BY project_id LIMIT 5000"
                ) if str(row[0]) not in projects]
                projects.extend(extra)
            for pid in projects:
                after = ""
                while True:
                    rows = db.execute(
                        select_sql + "WHERE project_id=? AND kind='TRAINING' AND task_id>? ORDER BY task_id LIMIT ?",
                        (pid, after, self.page_size),
                    ).fetchall()
                    if not rows:
                        break
                    for row in rows:
                        after = str(row["task_id"])
                        yield row
                    if len(rows) < self.page_size:
                        break

        scanned = 0
        for raw_row in iter_training_rows():
            row = dict(raw_row)
            task_id = str(row["task_id"] or "")
            project_id = str(row["project_id"] or "")
            if str(row["kind"] or "").upper() != "TRAINING":
                continue
            if project_scope is not None and project_id not in project_scope:
                continue
            if task_filter is not None and task_id not in task_filter:
                continue
            if scanned >= USAGE_EXPECTED_TASK_SCAN_BUDGET:
                self._emit_usage_finding_once(
                    "TRAINING_USAGE_EXPECTED_SCAN_LIMIT", severity="UNKNOWN",
                    project_id=project_id, asset_kind="task", asset_id=task_id,
                    expected="bounded complete reverse verification of training usage",
                    observed=f"task_scan_budget={USAGE_EXPECTED_TASK_SCAN_BUDGET} reached",
                    evidence_source="task_runtime/tasks.sqlite3",
                    impact="未能在安全预算内完成冻结证据到训练使用记录的反向核验",
                )
                break
            scanned += 1
            self._verify_expected_training_usage_task(db, project_id, task_id, row, algorithm_filter, material_filter)

    def _verify_expected_training_usage_task(
        self,
        db,
        project_id: str,
        task_id: str,
        row: Mapping[str, Any],
        algorithm_filter: list[str],
        material_filter: set[str],
    ) -> None:
        has_usage = db.execute(
            "SELECT 1 FROM training_material_usage WHERE task_id=? LIMIT 1", (task_id,),
        ).fetchone() is not None
        ctx = self._usage_task_context(db, task_id, project_id)
        if ctx.get("tombstone"):
            return
        if not self._task_usage_stage_reached(project_id, task_id, row, ctx, has_usage):
            return
        version_tasks = self._version_filter_tasks(project_id)
        if version_tasks is not None and task_id not in version_tasks:
            return
        payload = ctx.get("payload") if ctx.get("payload_loaded") else {}
        algorithm_id = ""
        if isinstance(payload, Mapping):
            algorithm_id = str(payload.get("algorithm_asset_id") or payload.get("asset_algorithm_id") or "")
        if not algorithm_id:
            meta = db.execute(
                "SELECT DISTINCT algorithm_id FROM training_material_usage WHERE task_id=? AND project_id=? LIMIT 2",
                (task_id, project_id),
            ).fetchall()
            if len(meta) == 1:
                algorithm_id = str(meta[0]["algorithm_id"] or "")
        if (not algorithm_id and not has_usage and ctx.get("payload_loaded")
                and not ctx.get("declared_snapshot_id") and not ctx.get("freeze_ref_declared")
                and not isinstance(ctx.get("freeze"), Mapping) and not ctx.get("freeze_error")):
            # Legacy task without any frozen input declaration/snapshot: there is
            # no authoritative expected member set to reverse-check.
            return
        if algorithm_id and algorithm_filter and algorithm_id not in algorithm_filter:
            return
        if not algorithm_id:
            if algorithm_filter:
                return
            self._emit_usage_finding_once(
                "TRAINING_USAGE_EXPECTED_ROW_UNVERIFIABLE", severity="UNKNOWN",
                project_id=project_id, asset_kind="task", asset_id=task_id,
                expected="authoritative algorithm identity for expected training usage",
                observed="task payload has no algorithm identity",
                evidence_source=f"task_runtime/artifacts/{task_id}/payload",
                impact="无法确认冻结训练输入应生成的训练使用记录",
            )
            return
        if not self._usage_coverage_complete(db, project_id, algorithm_id):
            # Legacy/incomplete coverage never proves absence or corruption.
            return
        if ctx.get("payload_error") or not ctx.get("payload_loaded"):
            self._emit_usage_finding_once(
                "TRAINING_USAGE_EXPECTED_ROW_UNVERIFIABLE", severity="UNKNOWN",
                project_id=project_id, asset_kind="task", asset_id=task_id,
                expected="readable frozen task payload for expected usage rows",
                observed=f"payload_error={ctx.get('payload_error') or 'NOT_LOADED'}",
                evidence_source=f"task_runtime/artifacts/{task_id}/{ctx.get('payload_ref') or ''}",
                impact="任务冻结声明不可读，无法确认应有训练使用记录",
            )
            return
        freeze = ctx.get("freeze")
        freeze_error = str(ctx.get("freeze_error") or "")
        freeze_ref = str(ctx.get("freeze_ref") or "input-freeze.json")
        if not isinstance(freeze, Mapping):
            if freeze_error in {"INVALID_JSON", "PATH_LINK_REJECTED", "PATH_ESCAPE"} or freeze_error.startswith("INVALID_JSON:"):
                self._emit_usage_finding_once(
                    "TRAINING_INPUT_FREEZE_MISSING", severity="ERROR",
                    project_id=project_id, asset_kind="task", asset_id=task_id,
                    expected=f"readable input freeze {freeze_ref}",
                    observed=freeze_error or "missing",
                    evidence_source=f"task_runtime/artifacts/{task_id}/{freeze_ref}",
                    impact="任务输入冻结证据损坏或路径不安全，历史训练关联不能通过",
                )
            else:
                self._emit_usage_finding_once(
                    "TRAINING_USAGE_EXPECTED_ROW_UNVERIFIABLE", severity="UNKNOWN",
                    project_id=project_id, asset_kind="task", asset_id=task_id,
                    expected=f"readable trusted input freeze {freeze_ref}",
                    observed=freeze_error or "missing",
                    evidence_source=f"task_runtime/artifacts/{task_id}/{freeze_ref}",
                    impact="缺少可靠冻结引用，不能断言应有记录缺失或完整",
                )
            return
        declared_snapshot = str(ctx.get("declared_snapshot_id") or "")
        freeze_snapshot = str(ctx.get("freeze_snapshot_id") or "")
        if not freeze_snapshot:
            self._emit_usage_finding_once(
                "TRAINING_INPUT_FREEZE_SNAPSHOT_MISSING", severity="UNKNOWN",
                project_id=project_id, asset_kind="task", asset_id=task_id,
                expected="input freeze snapshot_id", observed="missing",
                evidence_source=f"task_runtime/artifacts/{task_id}/{freeze_ref}",
                impact="任务冻结引用缺少快照身份，历史输入证据不完整",
            )
            return
        if declared_snapshot and declared_snapshot != freeze_snapshot:
            self._emit_usage_finding_once(
                "TRAINING_TASK_FREEZE_SNAPSHOT_MISMATCH", severity="ERROR",
                project_id=project_id, asset_kind="task", asset_id=task_id,
                expected=f"task snapshot_id={declared_snapshot}", observed=freeze_snapshot,
                evidence_source=f"task_runtime/artifacts/{task_id}/{freeze_ref}",
                impact="任务载荷与输入冻结引用的快照身份冲突",
            )
            return
        if not declared_snapshot:
            self._emit_usage_finding_once(
                "TRAINING_USAGE_EXPECTED_ROW_UNVERIFIABLE", severity="UNKNOWN",
                project_id=project_id, asset_kind="task", asset_id=task_id,
                expected="task payload snapshot_id", observed="missing",
                evidence_source=f"task_runtime/artifacts/{task_id}/{ctx.get('payload_ref') or ''}",
                impact="任务未声明快照身份，无法确认应有训练使用记录",
            )
            return
        snapshot = self._usage_snapshot_evidence(project_id, freeze_snapshot)
        snapshot_status = str(snapshot.get("status") or "MISSING")
        if snapshot_status == "IDENTITY_MISMATCH":
            self._emit_usage_finding_once(
                "TRAINING_USAGE_SNAPSHOT_IDENTITY_MISMATCH", severity="ERROR",
                project_id=project_id, asset_kind="training_snapshot", asset_id=freeze_snapshot,
                expected="snapshot content matches snapshot_id", observed="mismatch",
                evidence_source=f"projects/{project_id}/snapshots/{freeze_snapshot}.json",
                impact="冻结快照内容身份与记录摘要不一致",
            )
            return
        if snapshot_status != "OK":
            self._emit_usage_finding_once(
                "TRAINING_USAGE_EXPECTED_ROW_UNVERIFIABLE", severity="UNKNOWN",
                project_id=project_id, asset_kind="task", asset_id=task_id,
                expected=f"verified frozen snapshot {freeze_snapshot}",
                observed=f"snapshot_status={snapshot_status}",
                evidence_source=f"projects/{project_id}/snapshots/{freeze_snapshot}.json",
                impact="冻结引用无法安全解析/校验，不能断言应有记录缺失或完整",
            )
            return

        expected: dict[tuple[str, str], str] = {}
        duplicate_conflict = False
        for image_id, items in sorted((snapshot.get("by_image") or {}).items()):
            for item in items:
                role = str(item.get("role") or "")
                if role not in _USAGE_FROZEN_ROLES:
                    continue
                key = (str(image_id), role)
                annotation_hash = str(item.get("annotation_hash") or "").strip()
                if key in expected and expected[key] != annotation_hash:
                    duplicate_conflict = True
                else:
                    expected.setdefault(key, annotation_hash)
        if duplicate_conflict:
            self._emit_usage_finding_once(
                "TRAINING_USAGE_EXPECTED_ROW_UNVERIFIABLE", severity="UNKNOWN",
                project_id=project_id, asset_kind="task", asset_id=task_id,
                expected="unique frozen snapshot member role identity",
                observed="duplicate image/role with conflicting annotation_hash",
                evidence_source=f"projects/{project_id}/snapshots/{freeze_snapshot}.json",
                impact="冻结成员集自身冲突，无法逐项核对训练使用记录",
            )
            return
        scoped_keys = {key for key in expected if not material_filter or key[0] in material_filter}
        if not scoped_keys:
            return
        matched: set[tuple[str, str]] = set()
        misplaced_samples: list[dict[str, Any]] = []
        misplaced_count = 0
        observed_rows = 0
        last_image, last_role = "", ""
        while True:
            rows = db.execute(
                "SELECT project_id,algorithm_id,task_id,snapshot_id,image_id,role,annotation_hash "
                "FROM training_material_usage "
                "WHERE task_id=? AND (image_id>? OR (image_id=? AND role>?)) "
                "ORDER BY image_id,role LIMIT ?",
                (task_id, last_image, last_image, last_role, self.page_size),
            ).fetchall()
            if not rows:
                break
            for actual in rows:
                last_image, last_role = str(actual["image_id"]), str(actual["role"])
                observed_rows += 1
                key = (last_image, last_role)
                identity_ok = (
                    str(actual["project_id"] or "") == project_id
                    and str(actual["algorithm_id"] or "") == algorithm_id
                    and str(actual["task_id"] or "") == task_id
                    and str(actual["snapshot_id"] or "") == freeze_snapshot
                )
                if identity_ok and key in expected:
                    if key in scoped_keys:
                        matched.add(key)
                else:
                    misplaced_count += 1
                    if len(misplaced_samples) < USAGE_EXPECTED_SAMPLE_LIMIT:
                        misplaced_samples.append({
                            "image_id": last_image, "role": last_role,
                            "observed_project_id": str(actual["project_id"] or ""),
                            "observed_algorithm_id": str(actual["algorithm_id"] or ""),
                            "observed_snapshot_id": str(actual["snapshot_id"] or ""),
                            "expected_snapshot_id": freeze_snapshot,
                        })
            if len(rows) < self.page_size:
                break
        missing = sorted(scoped_keys - matched)
        if not missing:
            return
        missing_by_role: dict[str, int] = {}
        for _image_id, role in missing:
            missing_by_role[role] = missing_by_role.get(role, 0) + 1
        missing_samples = [
            {"image_id": image_id, "role": role, "annotation_hash": expected[(image_id, role)]}
            for image_id, role in missing[:USAGE_EXPECTED_SAMPLE_LIMIT]
        ]
        details = {
            "project_id": project_id,
            "algorithm_id": algorithm_id,
            "task_id": task_id,
            "snapshot_id": freeze_snapshot,
            "expected_count": len(scoped_keys),
            "observed_row_count": observed_rows,
            "matched_count": len(matched),
            "missing_count": len(missing),
            "misplaced_count": misplaced_count,
            "missing_by_role": dict(sorted(missing_by_role.items())),
            "missing_samples": missing_samples,
            "misplaced_samples": misplaced_samples,
            "source": f"projects/{project_id}/snapshots/{freeze_snapshot}.json",
        }
        sample_text = ",".join(f"{image_id}:{role}" for image_id, role in missing[:5])
        self._emit_usage_finding_once(
            "TRAINING_USAGE_EXPECTED_ROW_MISSING", severity="ERROR",
            project_id=project_id, asset_kind="task", asset_id=task_id,
            expected="each frozen snapshot member role has a matching training_material_usage row",
            observed=(
                f"task={task_id};snapshot={freeze_snapshot};missing={len(missing)};"
                f"expected={len(scoped_keys)};matched={len(matched)};samples={sample_text}"
            ),
            evidence_source="task_runtime/tasks.sqlite3:training_material_usage",
            impact="完整覆盖声明与可信冻结证据表明应存在训练使用记录，反向核查发现缺失，历史训练关联不完整",
            details=details,
        )

    def _collect_tombstones(self, db) -> None:
        columns = set(sqlite_table_columns(db, "task_tombstones"))
        if not {"task_id", "project_id", "kind"} <= columns:
            self.emit_finding(finding("TASK_TOMBSTONE_SCHEMA_UNSUPPORTED", severity="UNKNOWN", evidence_source="task_runtime/tasks.sqlite3"))
            return
        after = ""
        while True:
            rows = db.execute(
                "SELECT task_id,project_id,kind,attempt,deleted_at FROM task_tombstones WHERE task_id>? ORDER BY task_id LIMIT ?",
                (after, self.page_size),
            ).fetchall()
            if not rows:
                break
            for row in rows:
                after = str(row["task_id"])
                project_id = str(row["project_id"] or "")
                if self.filters.projects and project_id not in self.filters.projects:
                    continue
                self.emit_asset(asset_record(
                    kind="task_tombstone", scope=f"project:{project_id}", project_id=project_id,
                    asset_id=str(row["task_id"]),
                    identity={"task_id": str(row["task_id"]), "project_id": project_id, "kind": str(row["kind"] or ""), "attempt": int(row["attempt"] or 0)},
                    state={"deleted_at": str(row["deleted_at"] or "")},
                    classification="historical_evidence_dependency",
                    evidence_map={"record_exists": "PASS", "reference_resolved": "PASS", "metadata_consistent": "PASS", "historical_evidence_complete": "PASS"},
                    observed_path="task_runtime/tasks.sqlite3:task_tombstones",
                ))
            if len(rows) < self.page_size:
                break

    def _collect_worker_instances(self, db) -> None:
        columns = set(sqlite_table_columns(db, "worker_instances"))
        if not {"worker_id", "owner_token", "expires_at"} <= columns:
            return
        after = ""
        while True:
            rows = db.execute(
                "SELECT worker_id,owner_token,node_id,pid,hostname,build_id,roles,task_kinds,started_at,heartbeat_at,expires_at "
                "FROM worker_instances WHERE worker_id>? ORDER BY worker_id LIMIT ?",
                (after, self.page_size),
            ).fetchall()
            if not rows:
                break
            for row in rows:
                after = str(row["worker_id"])
                self.emit_asset(asset_record(
                    kind="worker_instance", scope="platform:workers", project_id="", asset_id=after,
                    identity={"worker_id": after, "node_id": str(row["node_id"] or ""), "pid": row["pid"], "build_id": str(row["build_id"] or "")},
                    state={"hostname": str(row["hostname"] or ""), "roles": str(row["roles"] or ""), "task_kinds": str(row["task_kinds"] or ""), "started_at": str(row["started_at"] or ""), "heartbeat_at": str(row["heartbeat_at"] or ""), "expires_at": str(row["expires_at"] or ""), "owner_token_stored": bool(row["owner_token"])},
                    classification="active_dependency",
                    evidence_map={"record_exists": "PASS", "reference_resolved": "UNKNOWN", "metadata_consistent": "PASS", "historical_evidence_complete": "UNKNOWN"},
                    observed_path="task_runtime/tasks.sqlite3:worker_instances",
                ))
                self.emit_finding(finding(
                    "WORKER_INSTANCE_PRESENT", severity="WARN", asset_kind="worker_instance", asset_id=after,
                    expected="no active worker before migration switch", observed="worker instance row present",
                    evidence_source="task_runtime/tasks.sqlite3:worker_instances",
                    impact="迁移前需独立确认旧 Worker 已排空停止",
                ))
            if len(rows) < self.page_size:
                break

    def _collect_resource_holds(self, db) -> None:
        columns = set(sqlite_table_columns(db, "execution_resource_holds"))
        if not {"task_id", "node_id", "state"} <= columns:
            return
        after = ""
        while True:
            rows = db.execute(
                "SELECT task_id,node_id,assignment_generation,execution_attempt,gpu_uuid,state,updated_at "
                "FROM execution_resource_holds WHERE task_id>? ORDER BY task_id LIMIT ?",
                (after, self.page_size),
            ).fetchall()
            if not rows:
                break
            for row in rows:
                after = str(row["task_id"])
                self.emit_asset(asset_record(
                    kind="execution_resource_hold", scope="platform:tasks", project_id="", asset_id=after,
                    identity={"task_id": after, "node_id": str(row["node_id"] or ""), "assignment_generation": row["assignment_generation"], "execution_attempt": row["execution_attempt"], "gpu_uuid": str(row["gpu_uuid"] or "")},
                    state={"state": str(row["state"] or ""), "updated_at": str(row["updated_at"] or "")},
                    classification="active_dependency",
                    evidence_map={"record_exists": "PASS", "reference_resolved": "UNKNOWN", "metadata_consistent": "PASS", "historical_evidence_complete": "UNKNOWN"},
                    observed_path="task_runtime/tasks.sqlite3:execution_resource_holds",
                ))
                self.emit_finding(finding(
                    "EXECUTION_RESOURCE_HOLD_PRESENT", severity="BLOCKER",
                    asset_kind="execution_resource_hold", asset_id=after,
                    expected="no unresolved GPU/resource hold before migration", observed=str(row["state"] or ""),
                    evidence_source="task_runtime/tasks.sqlite3:execution_resource_holds",
                    impact="存在未释放的执行资源归属",
                ))
            if len(rows) < self.page_size:
                break

    def _collect_service_inventory(self) -> None:
        path = self.root / "task_runtime" / "tasks.sqlite3"
        if not path.is_file():
            return
        try:
            with open_readonly_sqlite(path, self.root) as db:
                if sqlite_table_exists(db, "service_nodes"):
                    cols = set(sqlite_table_columns(db, "service_nodes"))
                    if {"node_id"} <= cols:
                        after = ""
                        while True:
                            rows = db.execute(
                                "SELECT * FROM service_nodes WHERE node_id>? ORDER BY node_id LIMIT ?",
                                (after, self.page_size),
                            ).fetchall()
                            if not rows:
                                break
                            for row in rows:
                                record = dict(row)
                                after = str(record.get("node_id"))
                                token_present = bool(record.get("token_hash"))
                                public = {k: redact_value(v) for k, v in record.items() if k not in {"token_hash"}}
                                self.emit_asset(asset_record(
                                    kind="service_node", scope="platform:nodes", project_id="", asset_id=after,
                                    identity={"node_id": after, "enabled": bool(record.get("enabled"))},
                                    state={"public": public, "token_configured": token_present, "hostname": str(record.get("hostname") or "")},
                                    classification="must_copy",
                                    evidence_map={"record_exists": "PASS", "reference_resolved": "PASS", "metadata_consistent": "PASS"},
                                    observed_path="task_runtime/tasks.sqlite3:service_nodes",
                                ))
                            if len(rows) < self.page_size:
                                break
        except AuditError:
            return

    def _collect_cache_classification(self) -> None:
        cache_root = self.root / "cache"
        if not cache_root.is_dir():
            return
        material_cache = cache_root / "materials"
        if material_cache.is_dir():
            material_cache_listing = self._bounded_list(
                material_cache, limit=200, section="cache_materials", asset_kind="cache_item", asset_id="cache/materials",
            )
            self.emit_asset(asset_record(
                kind="cache_item", scope="platform:cache", project_id="", asset_id="cache/materials",
                identity={"path": "cache/materials"},
                state={"entries_bounded": len(material_cache_listing.items), "truncated_listing": material_cache_listing.truncated},
                classification="unknown_retain",
                evidence_map={"record_exists": "PASS", "reference_resolved": "UNKNOWN", "metadata_consistent": "UNKNOWN", "historical_evidence_complete": "UNKNOWN"},
                observed_path="cache/materials",
            ))
            self.emit_finding(finding(
                "UNKNOWN_CACHE_OWNER", severity="WARN",
                asset_kind="cache_item", asset_id="cache/materials",
                expected="proven owner/rebuildability before cleanup", observed="material cache directory present",
                evidence_source="cache/materials", impact="默认保留；本轮不执行清理",
            ))
        bundles = cache_root / "training-bundles"
        if bundles.is_dir():
            bundle_projects_listing = self._bounded_list(
                bundles, limit=1000, section="training_bundle_projects",
                asset_kind="cache_item", asset_id="cache/training-bundles",
            )
            for project_dir in bundle_projects_listing.items:
                if not project_dir.is_dir() or is_link_like(project_dir):
                    continue
                pid = project_dir.name
                if self.filters.projects and pid not in self.filters.projects:
                    continue
                snapshot_listing = self._bounded_list(
                    project_dir, limit=5000, section="training_bundles",
                    project_id=pid, asset_kind="cache_item", asset_id=f"training-bundles/{pid}",
                )
                for snapshot_dir in snapshot_listing.items:
                    if not snapshot_dir.is_dir() or is_link_like(snapshot_dir):
                        continue
                    snapshot_id = snapshot_dir.name
                    snapshot_file = self.root / "projects" / pid / "snapshots" / f"{snapshot_id}.json"
                    batch_active = pid in self.active_projects
                    complete = snapshot_file.is_file() and (snapshot_dir / "manifest.json").is_file()
                    classification = "active_dependency" if batch_active else ("rebuildable_with_evidence" if complete else "unknown_retain")
                    self.emit_asset(asset_record(
                        kind="cache_item", scope=f"project:{pid}", project_id=pid,
                        asset_id=f"training-bundles/{pid}/{snapshot_id}",
                        identity={"project_id": pid, "snapshot_id": snapshot_id},
                        state={"snapshot_metadata_present": snapshot_file.is_file(), "manifest_present": (snapshot_dir / "manifest.json").is_file(), "active_project": batch_active},
                        classification=classification,
                        evidence_map={
                            "record_exists": "PASS", "reference_resolved": "PASS" if snapshot_file.is_file() else "UNKNOWN",
                            "metadata_consistent": "UNKNOWN",
                            "historical_evidence_complete": "UNKNOWN",
                        },
                        observed_path=f"cache/training-bundles/{pid}/{snapshot_id}",
                    ))
                    if batch_active:
                        self.emit_finding(finding(
                            "ACTIVE_CACHE_DEPENDENCY", severity="WARN",
                            project_id=pid, asset_kind="cache_item", asset_id=f"training-bundles/{pid}/{snapshot_id}",
                            expected="no active task dependency", observed="project has active tasks",
                            evidence_source="cache/training-bundles", impact="不得建议清理该缓存",
                        ))
                    elif not complete:
                        self.emit_finding(finding(
                            "UNKNOWN_CACHE_OWNER", severity="WARN",
                            project_id=pid, asset_kind="cache_item", asset_id=f"training-bundles/{pid}/{snapshot_id}",
                            expected="snapshot metadata and cache manifest present", observed="incomplete evidence",
                            evidence_source="cache/training-bundles", impact="默认保留，不估算可回收空间",
                        ))


    def _collect_model_artifacts(self) -> None:
        path = self.root / "model_artifacts" / "artifacts.sqlite3"
        if not path.is_file():
            return
        db = self._open_db(path, asset_kind="model_artifact", asset_id="model_artifacts/artifacts.sqlite3")
        if db is None:
            return
        try:
            if not self._check_schema(
                db, tables=("model_artifacts",),
                columns={"model_artifacts": ("artifact_id", "project_id", "algorithm_id", "version_id", "target", "sha256", "size_bytes", "source_path", "storage_source_id", "object_key", "storage_status")},
                asset_kind="model_artifact", asset_id="model_artifacts/artifacts.sqlite3",
                source="model_artifacts/artifacts.sqlite3",
            ):
                return
            self._deep_check(db, str(path), project_id="", asset_kind="model_artifact", asset_id="model_artifacts/artifacts.sqlite3", source="model_artifacts/artifacts.sqlite3")
            after = ""
            while True:
                rows = db.execute(
                    "SELECT artifact_id,project_id,algorithm_id,version_id,artifact_kind,target,chip_code,conversion_job_id,file_name,source_path,sha256,size_bytes,storage_source_id,object_key,public_url,storage_status,metadata_json,created_at "
                    "FROM model_artifacts WHERE artifact_id>? ORDER BY artifact_id LIMIT ?",
                    (after, self.page_size),
                ).fetchall()
                if not rows:
                    break
                for row in rows:
                    after = str(row["artifact_id"])
                    project_id = str(row["project_id"] or "")
                    if self.filters.projects and project_id not in self.filters.projects:
                        continue
                    if self.filters.versions and str(row["version_id"] or "") not in self.filters.versions:
                        continue
                    if self.filters.algorithms and str(row["algorithm_id"] or "") not in self.filters.algorithms:
                        continue
                    artifact_id = str(row["artifact_id"])
                    source_path = str(row["source_path"] or "")
                    source_exists: bool | str = "UNKNOWN"
                    candidate_path: Path | None = None
                    observed_size_hint: int | None = None
                    if source_path:
                        pclass = classify_path(source_path)
                        if pclass["kind"] == "posix_absolute" and Path(source_path).is_absolute():
                            candidate = Path(source_path).resolve(strict=False)
                            if candidate == self.root or self.root in candidate.parents:
                                candidate_path = candidate
                                stat_info = safe_lstat(candidate, self.root)
                                source_exists = bool(stat_info and stat_info.get("exists") and stat_info.get("is_file"))
                                if stat_info and isinstance(stat_info.get("size"), int):
                                    observed_size_hint = stat_info.get("size")
                            else:
                                source_exists = "EXTERNAL_UNVERIFIED"
                        elif pclass["kind"] == "windows_absolute":
                            source_exists = "EXTERNAL_UNVERIFIED"
                        else:
                            try:
                                candidate = safe_join(self.root, source_path)
                            except PathSafetyError:
                                candidate = None
                            if candidate is not None:
                                candidate_path = candidate
                                stat_info = safe_lstat(candidate, self.root)
                                source_exists = bool(stat_info and stat_info.get("exists") and stat_info.get("is_file"))
                                if stat_info and isinstance(stat_info.get("size"), int):
                                    observed_size_hint = stat_info.get("size")
                    storage_status = str(row["storage_status"] or "")
                    if source_path and source_exists is False:
                        self.emit_finding(finding(
                            "MODEL_ARTIFACT_SOURCE_MISSING", severity="ERROR",
                            project_id=project_id, asset_kind="model_artifact", asset_id=artifact_id,
                            expected="model artifact source file", observed=source_path,
                            evidence_source="model_artifacts/artifacts.sqlite3",
                        ))
                    elif source_path and source_exists == "EXTERNAL_UNVERIFIED":
                        self.emit_finding(finding(
                            "MODEL_ARTIFACT_SOURCE_UNVERIFIED", severity="UNKNOWN",
                            project_id=project_id, asset_kind="model_artifact", asset_id=artifact_id,
                            expected="source path inside authorised data root", observed="absolute/external path",
                            evidence_source="model_artifacts/artifacts.sqlite3",
                        ))
                    self.note_path(source_path, source="model_artifacts.source_path", project_id=project_id, asset_kind="model_artifact", asset_id=artifact_id)
                    try:
                        metadata = json.loads(str(row["metadata_json"] or "{}"))
                    except ValueError:
                        metadata = {}
                    recorded_sha = str(row["sha256"] or "").lower()
                    content_state, content_evidence = self._content_evidence(
                        project_id=project_id,
                        asset_kind="model_artifact",
                        asset_id=artifact_id,
                        local_path=candidate_path,
                        recorded_sha=recorded_sha,
                        exists=source_exists,
                        observed_size_hint=observed_size_hint,
                        mismatch_code="MODEL_ARTIFACT_DIGEST_CONFLICT",
                        evidence_source=safe_display_path(candidate_path, self.root) if candidate_path is not None else "model_artifacts/artifacts.sqlite3",
                    )
                    self.emit_asset(asset_record(
                        kind="model_artifact", scope=f"project:{project_id}" if project_id else "platform:artifacts",
                        project_id=project_id, asset_id=artifact_id,
                        identity={
                            "artifact_id": artifact_id, "project_id": project_id,
                            "algorithm_id": str(row["algorithm_id"] or ""), "version_id": str(row["version_id"] or ""),
                            "artifact_kind": str(row["artifact_kind"] or ""), "target": str(row["target"] or ""),
                            "chip_code": str(row["chip_code"] or ""), "sha256": recorded_sha,
                            "size_bytes": int(row["size_bytes"] or 0),
                            "conversion_job_id": str(row["conversion_job_id"] or ""),
                            "storage_source_id": str(row["storage_source_id"] or ""),
                            "object_key": str(row["object_key"] or ""),
                        },
                        state={
                            "file_name": str(row["file_name"] or ""),
                            "storage_status": storage_status,
                            "source_exists": source_exists,
                            "metadata": redact_value(metadata),
                            **content_state,
                        },
                        classification="must_copy",
                        evidence_map={
                            "record_exists": "PASS", "reference_resolved": "PASS" if source_exists is True else ("UNKNOWN" if source_exists == "EXTERNAL_UNVERIFIED" else "FAIL"),
                            "metadata_consistent": "PASS",
                            **content_evidence,
                        },
                        observed_path=source_path,
                        observed_sha256=content_state.get("observed_sha256"),
                        observed_size_bytes=content_state.get("observed_size_bytes"),
                    ))
                    if row["conversion_job_id"]:
                        self.relation("conversion_job_produced_artifact", "conversion_job", f"{project_id}:{row['conversion_job_id']}", "model_artifact", artifact_id, scope=f"project:{project_id}", via="model_artifacts.conversion_job_id")
                    if row["storage_source_id"]:
                        self.relation("model_artifact_stored_at", "model_artifact", artifact_id, "storage_source", str(row["storage_source_id"]), scope=f"project:{project_id}", via="model_artifacts.storage_source_id")
                    version_key = f"{project_id}:{row['algorithm_id']}:{row['version_id']}"
                    self.relation("version_has_model_artifact", "algorithm_version", version_key, "model_artifact", artifact_id, scope=f"project:{project_id}", via="model_artifacts", qualifier={"artifact_kind": str(row["artifact_kind"] or ""), "target": str(row["target"] or "")})
                if len(rows) < self.page_size:
                    break
        finally:
            db.close()

    def _collect_external_publications(self) -> None:
        path = self.root / "external_algorithm_publish" / "publications.sqlite3"
        if not path.is_file():
            return
        db = self._open_db(path, asset_kind="publication", asset_id="external_algorithm_publish/publications.sqlite3")
        if db is None:
            return
        try:
            self._deep_check(db, str(path), project_id="", asset_kind="publication", asset_id="external_algorithm_publish/publications.sqlite3", source="external_algorithm_publish/publications.sqlite3")
            if sqlite_table_exists(db, "external_version_publications"):
                cols = set(sqlite_table_columns(db, "external_version_publications"))
                if {"publication_key", "project_id", "algorithm_id", "version_id"} <= cols:
                    after = ""
                    while True:
                        rows = db.execute(
                            "SELECT publication_key,provider,project_id,algorithm_id,version_id,external_product_id,external_analysis_id,version_name,version_no,external_algo_version_id,status,attempts,last_operation_id,created_at,updated_at,published_at "
                            "FROM external_version_publications WHERE publication_key>? ORDER BY publication_key LIMIT ?",
                            (after, self.page_size),
                        ).fetchall()
                        if not rows:
                            break
                        for row in rows:
                            after = str(row["publication_key"])
                            project_id = str(row["project_id"] or "")
                            if self.filters.projects and project_id not in self.filters.projects:
                                continue
                            if self.filters.versions and str(row["version_id"] or "") not in self.filters.versions:
                                continue
                            if self.filters.algorithms and str(row["algorithm_id"] or "") not in self.filters.algorithms:
                                continue
                            key = str(row["publication_key"])
                            status = str(row["status"] or "").upper()
                            version_id = str(row["version_id"] or "")
                            algorithm_id = str(row["algorithm_id"] or "")
                            publication_version_exists = self._version_exists(project_id, algorithm_id, version_id)
                            self.emit_asset(asset_record(
                                kind="publication", scope=f"project:{project_id}", project_id=project_id, asset_id=key,
                                identity={
                                    "publication_key": key, "provider": str(row["provider"] or ""),
                                    "project_id": project_id, "algorithm_id": algorithm_id, "version_id": version_id,
                                    "external_product_id": str(row["external_product_id"] or ""),
                                    "external_analysis_id": str(row["external_analysis_id"] or ""),
                                    "external_algo_version_id": str(row["external_algo_version_id"] or ""),
                                },
                                state={
                                    "status": status, "attempts": int(row["attempts"] or 0),
                                    "external_algo_version_id": str(row["external_algo_version_id"] or ""),
                                    "last_operation_id": str(row["last_operation_id"] or ""),
                                    "published_at": row["published_at"],
                                },
                                classification="historical_evidence_dependency",
                                evidence_map={
                                    "record_exists": "PASS",
                                    "reference_resolved": "PASS" if publication_version_exists else "UNKNOWN",
                                    "metadata_consistent": "PASS",
                                    "historical_evidence_complete": "UNKNOWN",
                                },
                                observed_path="external_algorithm_publish/publications.sqlite3:external_version_publications",
                            ))
                            self.relation("publication_of_version", "publication", key, "algorithm_version", f"{project_id}:{algorithm_id}:{version_id}", scope=f"project:{project_id}", via="external_version_publications")
                            if status in {"UNKNOWN", "PENDING", "PARTIAL"}:
                                self.activity_risks.add("EXTERNAL_SIDE_EFFECT_UNKNOWN")
                                self.emit_finding(finding(
                                    "PUBLICATION_RECEIPT_UNKNOWN", severity="UNKNOWN" if status != "PENDING" else "WARN",
                                    project_id=project_id, asset_kind="publication", asset_id=key,
                                    expected="confirmed terminal publication receipt", observed=status,
                                    evidence_source="external_algorithm_publish/publications.sqlite3",
                                    impact="外部发送结果未确认，禁止自动重试或重新发送",
                                    next_step="通过原请求身份独立核验外部状态",
                                ))
                                if status == "UNKNOWN":
                                    self.emit_finding(finding(
                                        "EXTERNAL_SIDE_EFFECT_UNKNOWN", severity="BLOCKER",
                                        project_id=project_id, asset_kind="publication", asset_id=key,
                                        observed="UNKNOWN publication", evidence_source="external_algorithm_publish/publications.sqlite3",
                                        impact="存在外部副作用未知，必须先核验原发布请求",
                                    ))
                            if not publication_version_exists and (self.root / "projects" / project_id / "algorithms.sqlite3").is_file():
                                self.emit_finding(finding(
                                    "PUBLICATION_VERSION_MISSING", severity="ERROR",
                                    project_id=project_id, asset_kind="publication", asset_id=key,
                                    expected=f"algorithm version {algorithm_id}:{version_id}", observed="version missing",
                                    evidence_source="external_algorithm_publish/publications.sqlite3",
                                ))
                        if len(rows) < self.page_size:
                            break
            if sqlite_table_exists(db, "external_artifact_publications"):
                cols = set(sqlite_table_columns(db, "external_artifact_publications"))
                if {"mapping_id", "artifact_id", "publication_key", "provider"} <= cols:
                    after = ""
                    while True:
                        rows = db.execute(
                            "SELECT mapping_id,provider,artifact_id,publication_key,external_weight_id,compute_platform_id,remote_chip_code,sync_status,attempts,last_error,active,superseded_by_artifact_id "
                            "FROM external_artifact_publications WHERE mapping_id>? ORDER BY mapping_id LIMIT ?",
                            (after, self.page_size),
                        ).fetchall()
                        if not rows:
                            break
                        for row in rows:
                            after = str(row["mapping_id"])
                            mapping_id = after
                            sync_status = str(row["sync_status"] or "").upper()
                            artifact_id = str(row["artifact_id"] or "")
                            artifact_exists = self._artifact_exists(artifact_id)
                            # Project scope comes from publication row or is empty.
                            proj_row = db.execute("SELECT project_id FROM external_version_publications WHERE publication_key=?", (str(row["publication_key"] or ""),)).fetchone() if sqlite_table_exists(db, "external_version_publications") else None
                            project_id = str(proj_row[0] or "") if proj_row else ""
                            if self.filters.projects and project_id not in self.filters.projects:
                                continue
                            self.emit_asset(asset_record(
                                kind="publication_artifact", scope=f"project:{project_id}" if project_id else "platform:publish",
                                project_id=project_id, asset_id=mapping_id,
                                identity={"mapping_id": mapping_id, "provider": str(row["provider"] or ""), "artifact_id": artifact_id, "publication_key": str(row["publication_key"] or ""), "external_weight_id": str(row["external_weight_id"] or ""), "compute_platform_id": str(row["compute_platform_id"] or ""), "remote_chip_code": str(row["remote_chip_code"] or ""), "active": bool(row["active"])},
                                state={"sync_status": sync_status, "attempts": int(row["attempts"] or 0), "superseded_by_artifact_id": str(row["superseded_by_artifact_id"] or "")},
                                classification="historical_evidence_dependency",
                                evidence_map={"record_exists": "PASS", "reference_resolved": "PASS" if artifact_exists is True else ("UNKNOWN" if artifact_exists is None else "FAIL"), "metadata_consistent": "PASS", "historical_evidence_complete": "UNKNOWN"},
                                observed_path="external_algorithm_publish/publications.sqlite3:external_artifact_publications",
                            ))
                            if artifact_id and artifact_exists is False:
                                self.emit_finding(finding(
                                    "PUBLICATION_ARTIFACT_MISSING", severity="ERROR",
                                    project_id=project_id, asset_kind="publication_artifact", asset_id=mapping_id,
                                    expected=f"model artifact {artifact_id}", observed="missing",
                                    evidence_source="external_algorithm_publish/publications.sqlite3",
                                ))
                            if sync_status == "UNKNOWN":
                                self.activity_risks.add("EXTERNAL_SIDE_EFFECT_UNKNOWN")
                                self.emit_finding(finding(
                                    "PUBLICATION_RECEIPT_UNKNOWN", severity="UNKNOWN",
                                    project_id=project_id, asset_kind="publication_artifact", asset_id=mapping_id,
                                    expected="confirmed terminal sync status", observed="UNKNOWN",
                                    evidence_source="external_algorithm_publish/publications.sqlite3",
                                    impact="外部写入结果未知，禁止自动重复发送",
                                ))
                            self.relation("publication_sent_artifact", "publication", str(row["publication_key"] or ""), "model_artifact", artifact_id, scope=f"project:{project_id}" if project_id else "platform:publish", via="external_artifact_publications", qualifier=mapping_id)
                        if len(rows) < self.page_size:
                            break
            if sqlite_table_exists(db, "external_model_artifacts"):
                cols = set(sqlite_table_columns(db, "external_model_artifacts"))
                if {"artifact_id", "publication_key"} <= cols:
                    after = ""
                    while True:
                        legacy_rows = db.execute(
                            "SELECT artifact_id,publication_key,project_id,algorithm_id,version_id,source_sha256,upload_status,sync_status "
                            "FROM external_model_artifacts WHERE artifact_id>? ORDER BY artifact_id LIMIT ?",
                            (after, self.page_size),
                        ).fetchall()
                        if not legacy_rows:
                            break
                        for row in legacy_rows:
                            after = str(row["artifact_id"])
                            project_id = str(row["project_id"] or "")
                            if self.filters.projects and project_id not in self.filters.projects:
                                continue
                            self.emit_asset(asset_record(
                                kind="legacy_publication_artifact", scope=f"project:{project_id}", project_id=project_id,
                                asset_id=str(row["artifact_id"]),
                                identity={"artifact_id": str(row["artifact_id"]), "publication_key": str(row["publication_key"] or ""), "sha256": str(row["source_sha256"] or ""), "algorithm_id": str(row["algorithm_id"] or ""), "version_id": str(row["version_id"] or "")},
                                state={"upload_status": str(row["upload_status"] or ""), "sync_status": str(row["sync_status"] or "")},
                                classification="historical_evidence_dependency",
                                evidence_map={"record_exists": "PASS", "reference_resolved": "UNKNOWN", "metadata_consistent": "PASS", "historical_evidence_complete": "UNKNOWN"},
                                observed_path="external_algorithm_publish/publications.sqlite3:external_model_artifacts",
                            ))
                        if len(legacy_rows) < self.page_size:
                            break
        finally:
            db.close()

    def _collect_external_weight_cache_orphans(self) -> None:
        base = self.root / "external_weight_downloads"
        if not base.is_dir() or is_link_like(base):
            return
        # Bounded shallow discovery only; no recursive hashing and no deletion.
        base_listing = self._bounded_list(
            base, limit=500, section="external_weight_downloads",
            asset_kind="external_weight_cache", asset_id="external_weight_downloads",
        )
        entries = base_listing.items
        for scope_dir in entries:
            if scope_dir.name.startswith("_") or not scope_dir.is_dir():
                continue
            scope_listing = self._bounded_list(
                scope_dir, limit=500, section="external_weight_scope",
                asset_kind="external_weight_cache", asset_id=scope_dir.name,
            )
            for weight_dir in scope_listing.items:
                if not weight_dir.is_dir() or is_link_like(weight_dir):
                    continue
                weight_id = weight_dir.name
                weight_listing = self._bounded_list(
                    weight_dir, limit=200, section="external_weight_content",
                    asset_kind="external_weight_cache", asset_id=weight_id,
                )
                for content_dir in weight_listing.items:
                    if not content_dir.is_dir():
                        continue
                    content_listing = self._bounded_list(
                        content_dir, limit=20, section="external_weight_files",
                        asset_kind="external_weight_cache", asset_id=f"{weight_id}:{content_dir.name}",
                    )
                    weight_files = [p for p in content_listing.items if p.is_file() and p.name.startswith("weight")]
                    if not weight_files:
                        continue
                    asset_id = f"{scope_dir.name}:{weight_id}:{content_dir.name}"
                    self.emit_asset(asset_record(
                        kind="external_weight_cache", scope="platform:external_weights", project_id="", asset_id=asset_id,
                        identity={"cache_scope": scope_dir.name, "weight_id": weight_id, "content_key": content_dir.name, "filename": weight_files[0].name, "size_bytes": safe_lstat(weight_files[0], self.root).get("size") if safe_lstat(weight_files[0], self.root) else None},
                        state={"file_present": True, "record_linked_verified": False},
                        classification="rebuildable_with_evidence",
                        evidence_map={"record_exists": "PASS", "reference_resolved": "UNKNOWN", "metadata_consistent": "UNKNOWN", "recorded_digest_consistent": "UNKNOWN", "bytes_verified": "NOT_VERIFIED"},
                        observed_path=safe_display_path(content_dir, self.root),
                    ))
                    self.emit_finding(finding(
                        "EXTERNAL_WEIGHT_CACHE_ORPHAN_UNVERIFIED", severity="UNKNOWN",
                        asset_kind="external_weight_cache", asset_id=asset_id,
                        expected="matching formal external weight record", observed="cache bytes present; record binding not verified",
                        evidence_source="external_weight_downloads",
                        impact="不能仅凭缓存目录判断可删除或归属",
                    ))

    def _collect_database_preflight(self) -> None:
        # Additional explicit preflight checks: consistency summary and
        # isolated-copy declaration; no integrity scan unless deep_check.
        if self.content_budget_stopped:
            self.emit_finding(finding(
                "CONTENT_CHECK_INCOMPLETE", severity="UNKNOWN",
                expected="all selected files verified", observed="budget stopped",
                evidence_source="preflight",
                impact="只完成部分字节验证",
            ))

    def _verify_source_stability(self) -> None:
        changed: list[str] = []
        for path_key, info in sorted(self.db_infos.items()):
            display = safe_display_path(Path(path_key), self.root)
            if not info.get("exists") or not info.get("opened"):
                continue
            if not info.get("stable", True):
                changed.append(display)
                continue
            expected_stamp = info.get("stamp_after") or info.get("stamp_before")
            expected_sidecars = info.get("sidecars_after")
            if expected_stamp is None:
                continue
            current = file_stamp_and_sidecars(Path(path_key))
            if current.get("stamp") != expected_stamp or current.get("sidecars") != expected_sidecars:
                changed.append(display)
        if changed:
            unique = sorted(set(changed))
            self.consistency_notes.append({"state": "SOURCE_CHANGED_DURING_READ", "paths": unique})
            self.emit_finding(finding(
                "SOURCE_CHANGED_DURING_READ", severity="ERROR",
                expected="stable source during one read", observed=",".join(unique[:5]),
                evidence_source="inventory/preflight",
                impact="检查期间源数据发生变化，不输出完整一致结论",
                details={"paths": unique[:20]},
            ))

    def _finish(self) -> AuditResult:
        self._verify_source_stability()
        # Finalize sorted streams. Duplicate keys are recorded as findings and
        # still remain in JSONL so compare rejects duplicates.
        def asset_duplicate(key: str, record: Mapping[str, Any]) -> None:
            self.emit_finding(finding(
                "DUPLICATE_ASSET_KEY", severity="ERROR",
                project_id=str(record.get("project_id") or ""),
                asset_kind=str(record.get("kind") or ""), asset_id=str(record.get("id") or ""),
                expected="unique stable_key", observed=key,
                evidence_source="inventory", impact="重复身份不得静默覆盖",
            ))
        def relationship_duplicate(key: str, record: Mapping[str, Any]) -> None:
            self.emit_finding(finding(
                "DUPLICATE_RELATIONSHIP_KEY", severity="ERROR",
                project_id=str(record.get("scope") or ""),
                asset_kind=str(record.get("from_kind") or ""), asset_id=str(record.get("from_id") or ""),
                expected="unique relationship_key", observed=key,
                evidence_source="inventory", impact="重复关系不得静默覆盖",
            ))
        if self.truncated_sections or self.asset_truncated or self.relationship_truncated:
            self.emit_finding(finding(
                "INVENTORY_TRUNCATED", severity="UNKNOWN",
                expected="complete declared scope", observed="read limit/truncation reached",
                evidence_source="inventory",
                details={"truncated_sections": dict(self.truncated_sections)},
                impact="不得输出完整通过或完整对账",
            ))
        activity_recommendation = "ALLOW_OFFLINE_CHECK"
        if "ACTIVE_EXECUTION" in self.activity_risks:
            activity_recommendation = "ACTIVE_EXECUTION"
        elif "EXTERNAL_SIDE_EFFECT_UNKNOWN" in self.activity_risks:
            activity_recommendation = "EXTERNAL_SIDE_EFFECT_UNKNOWN"
        elif "INSUFFICIENT_EVIDENCE" in self.activity_risks:
            activity_recommendation = "INSUFFICIENT_EVIDENCE"
        elif any(note.get("state") in {"SOURCE_CHANGED_DURING_READ", "WAL_OR_SIDECAR_UNVERIFIED"} for note in self.consistency_notes):
            activity_recommendation = "NEEDS_CONSISTENT_STOP_WINDOW"
        output_assets = self.output.finalize_sorted_stream("assets", output_name="assets.jsonl", duplicate_finding_callback=asset_duplicate)
        output_rel = self.output.finalize_sorted_stream("relationships", output_name="relationships.jsonl", key_field="relationship_key", duplicate_finding_callback=relationship_duplicate)
        output_findings = self.output.finalize_sorted_stream("findings", output_name="findings.jsonl", key_field="finding_key")
        # Also include findings emitted by duplicate callbacks which were added
        # before finalize_sorted_stream("findings") is called (above order is
        # assets -> relationships -> findings; safe).
        findings_total = output_findings.records
        severity_counts = dict(self.finding_severity_counts)
        # Coverage and consistency contract
        truncated = bool(self.asset_truncated or self.relationship_truncated or self.truncated_sections)
        external_unknown = any(
            code in {"EXTERNAL_STORAGE_UNVERIFIED", "EXTERNAL_WEIGHT_PATH_UNVERIFIED", "EXTERNAL_WEIGHT_CACHE_ORPHAN_UNVERIFIED",
                     "CANDIDATE_LAYOUT_UNRECOGNIZED", "MODEL_PATH_EXTERNAL_UNVERIFIED", "CONTENT_CHECK_BUDGET_EXCEEDED",
                     "CONTENT_CHECK_INCOMPLETE"}
            for code in self.finding_counts
        )
        incomplete_unknown = any(
            severity_counts.get(sev, 0) > 0 for sev in ("UNKNOWN",)
        ) or external_unknown or truncated
        blocked = any(sev in severity_counts for sev in ("BLOCKER", "ERROR", "FAIL"))
        if blocked:
            exit_code = EXIT_BLOCKED
        elif incomplete_unknown:
            exit_code = EXIT_INCOMPLETE
        else:
            exit_code = EXIT_PASS
        status = status_for_exit(exit_code)
        coverage = {
            "complete": not truncated and not external_unknown and not any(
                self.unsupported_sections
            ) and severity_counts.get("UNKNOWN", 0) == 0 and severity_counts.get("FAIL", 0) == 0,
            "truncated": truncated,
            "truncated_sections": dict(self.truncated_sections),
            "included_sections": sorted(self.coverage_sections),
            "unsupported_sections": sorted(self.unsupported_sections),
            "consistency": "CROSS_DB_SNAPSHOT_NOT_CLAIMED",
            "content_check": self.content_budget.metadata(),
        }
        consistency = {
            "state": "CHANGED_DURING_READ" if any(note.get("state") == "SOURCE_CHANGED_DURING_READ" for note in self.consistency_notes) else "STATIC_NOT_PROVEN",
            "cross_db_snapshot": "NOT_CLAIMED",
            "wal_or_sidecar": sorted({note.get("path") for note in self.consistency_notes if note.get("state") == "WAL_OR_SIDECAR_UNVERIFIED" and note.get("path")}),
            "source_changed": changed_paths if False else [],
            "frozen_copy_declared": self.frozen_copy,
            "database_probes": self.db_infos,
        }
        scope = {
            "mode": "filtered" if not self.filters.is_global() else "full",
            "selection": self.filters.scope_dict(),
            "data_root_label": safe_display_path(self.root, self.root) or self.root.name,
            "page_size": self.page_size,
            "max_items": self.max_items,
        }
        # summary (bounded; aggregate counters only, never all records)
        kind_summary = ", ".join(f"{key}={value}" for key, value in sorted(self.asset_kind_counts.items())) or "(none)"
        class_summary = ", ".join(f"{key}={value}" for key, value in sorted(self.asset_classification_counts.items())) or "(none)"
        relation_summary = ", ".join(f"{key}={value}" for key, value in sorted(self.relationship_type_counts.items())) or "(none)"
        summary_lines = [
            "# 畅联云算法训练平台 服务器迁移安全预检报告",
            "",
            "## 一、检查范围与证据等级",
            f"- 命令：`{self.command}`",
            f"- 数据根标识：`{scope['data_root_label']}`",
            f"- 范围：{scope['mode']}；过滤器：{canonical_json(scope['selection'])}",
            f"- 结果：**{status}**（exit={exit_code}）",
            "- 跨库一致性：未声明原子快照；仅记录单库只读观察与稳定性证据。",
            "- 字节验证：默认未执行；仅显式 `--content-check` 且在预算内执行。",
            "- 恢复/运行验证：本轮未执行，`runtime_restore_verified=NOT_VERIFIED`；硬件验证 `HARDWARE_PENDING`。",
            "- 证据分维度独立表达：record_exists / reference_resolved / metadata_consistent / recorded_digest_consistent / bytes_verified / historical_evidence_complete / business_relation_consistent / runtime_restore_verified。",
            "- 内容证据规范化字段：state.recorded_sha256（历史记录）/ state.observed_sha256（本次实际读取）/ state.observed_size_bytes（本次实际大小）/ state.content_check_executed / state.historical_identity_status / state.physical_bytes_status；历史身份与本次物理字节验证独立保留。",
            "",
            "## 二、实例及项目概况",
            f"- 项目数量：{len(self.project_ids)}（{', '.join(self.project_ids[:20]) or '无'}）",
            f"- 资产条目：{output_assets.records}；关系条目：{output_rel.records}；问题条目：{findings_total}",
            f"- 截断：{truncated}；覆盖范围：{', '.join(sorted(self.coverage_sections)) or '(none)'}",
            f"- 资产类型统计：{kind_summary}",
            "",
            "## 三、必须迁移的正式资产",
            f"- 分类统计：{class_summary}",
            "- must_copy / historical_evidence_dependency / reference_required 资产需按清单保留原件及关系证据。",
            "",
            "## 四、外部存储及原服务器依赖",
            "- 外部存储、UNC/URL、绝对路径及挂载依赖仅记录为引用或未验证，不主动连接外部服务。",
            f"- 路径相关观察：{self.path_observation_count} 条已知字段路径记录。",
            "",
            "## 五、素材与正式GT关联",
            f"- 素材/标注/候选相关关系：{relation_summary}",
            "- 候选与草稿不是正式 GT；正式 GT 与冻结历史 GT 差异不自动判定为损坏。",
            "",
            "## 六、训练任务与模型历史",
            "- 训练 usage 保留 project/algorithm/version/task/snapshot/image/role/annotation_hash/evidence/generation 关系；不得把选择直接当作实际训练完成。",
            f"- 训练 usage 覆盖与历史关联风险详见 findings.jsonl；关系总数：{output_rel.records}。",
            "",
            "## 七、新畅联权重及交付历史",
            "- 外部算法/权重/发布记录按外部身份与本地文件/产物关系检查；不下载、不重试发布、不自动重绑定。",
            "",
            "## 八、转换产物与验证证据",
            "- 转换任务、manifest、产物文件、模型产物记录与发布映射分别登记；保留 HARDWARE_PENDING/UNKNOWN 原状态。",
            "",
            "## 九、活动任务及切换阻断",
            f"- 活动风险分类：{activity_recommendation}",
            f"- 活动风险标签：{', '.join(sorted(self.activity_risks)) or '无'}",
            "- 本轮只报告建议，不暂停/取消任务、不清理租约、不启动服务。",
            "",
            "## 十、可重建缓存及待核实资产",
            "- 缓存/工作区按现有证据分类；未知归属默认保留，不执行删除或回收，不估算无依据的可回收空间。",
            "",
            "## 十一、迁移风险与缺失内容",
        ]
        for severity in sorted(severity_counts):
            summary_lines.append(f"- {severity}: {severity_counts[severity]}")
        if self.finding_counts:
            summary_lines.append("- 主要问题代码（有界示例）：")
            for code, count in sorted(self.finding_counts.items(), key=lambda item: (-item[1], item[0]))[:40]:
                summary_lines.append(f"  - `{code}` × {count}")
        if self.sample_findings:
            summary_lines.append("- 代表性明细（最多 30 条，完整内容见 findings.jsonl）：")
            for item in self.sample_findings[:30]:
                summary_lines.append(
                    f"  - `{item['code']}` [{item['severity']}] project={item['project_id'] or '-'} "
                    f"asset={item['asset_kind'] or '-'}:{item['asset_id'] or '-'} observed={item['observed']}"
                )
        summary_lines.extend([
            "",
            "## 十二、迁移前后差异及对账结果",
            "- 本命令生成源/目标清单；请使用 `compare --source <manifest-dir> --target <manifest-dir> --output <dir>` 进行流式对账。",
            "- 对账通过仅限声明范围与现有证据，不代表实际文件字节或目标运行已验证。",
            "",
            "## 十三、尚未验证事项与迁移阻断",
            "- 本报告仅代表当前声明范围内的只读检查结果，不代表生产服务器可直接迁移上线。",
            "- 正式迁移仍需独立备份、停机一致性窗口、恢复演练、目标环境配置及明确授权。",
            "- 未执行真实字节校验（除非显式 --content-check 且预算内）、未执行真实恢复、未验证外部存储/硬件/生产环境。",
            "",
        ])
        self.output.write_summary("\n".join(summary_lines))
        # Count findings again after duplicate callbacks already applied.
        manifest = self.output.finish(
            scope=scope,
            coverage=coverage,
            consistency=consistency,
            findings_summary={"by_code": dict(self.finding_counts), "by_severity": severity_counts},
            extra={
                "evidence_dimensions": list(("record_exists", "reference_resolved", "metadata_consistent", "recorded_digest_consistent", "bytes_verified", "historical_evidence_complete", "business_relation_consistent", "runtime_restore_verified")),
                "hardware_verification": "HARDWARE_PENDING",
                "runtime_restore_verified": "NOT_VERIFIED",
                "activity_risks": sorted(self.activity_risks),
                "activity_recommendation": activity_recommendation,
                "content_check": self.content_budget.metadata(),
                "content_evidence_contract": "observed-sha256-size-v1",
                "deep_check_requested": self.deep_check,
                "frozen_copy_declared": self.frozen_copy,
                "audit_result": {
                    "status": status,
                    "exit_code": exit_code,
                    "findings_by_severity": severity_counts,
                    "blocking_count": sum(severity_counts.get(key, 0) for key in ("BLOCKER", "ERROR", "FAIL")),
                    "unknown_count": int(severity_counts.get("UNKNOWN", 0)),
                    "coverage_complete": coverage["complete"],
                    "truncated": truncated,
                },
                **self.extra_manifest,
            },
        )
        return AuditResult(
            status=status, exit_code=exit_code, output_dir=str(self.output.output_dir),
            counts={"assets": output_assets.records, "relationships": output_rel.records, "findings": findings_total},
            findings_summary=severity_counts, manifest_path=str(self.output.output_dir / "manifest.json"),
            message="；".join(sorted(self.finding_counts)[:8]),
        )


def project_id_is_unknown(active_projects: set[str]) -> bool:
    return not bool(active_projects)


def run_inventory_or_preflight(
    data_dir: str | Path,
    output_dir: str | Path,
    *,
    command: str = "inventory",
    projects: Iterable[str] | None = None,
    algorithms: Iterable[str] | None = None,
    versions: Iterable[str] | None = None,
    tasks: Iterable[str] | None = None,
    materials: Iterable[str] | None = None,
    kinds: Iterable[str] | None = None,
    page_size: int = 500,
    max_items: int | None = None,
    content_check: bool = False,
    content_max_files: int | None = None,
    content_max_bytes: int | None = None,
    deep_check: bool = False,
    frozen_copy: bool = False,
    mapping_file: str | Path | None = None,
    preflight: bool = False,
    extra_findings: Iterable[Mapping[str, Any]] | None = None,
    extra_manifest: Mapping[str, Any] | None = None,
) -> AuditResult:
    root = require_root(data_dir)
    mapping = None
    if mapping_file:
        mapping = load_mapping_file(mapping_file)
    if content_check:
        max_files = int(content_max_files or 0)
        max_bytes = int(content_max_bytes or 0)
        if max_files <= 0 or max_bytes <= 0:
            raise AuditError("CONTENT_CHECK_BUDGET_REQUIRED", "--content-check 必须同时提供明确的正整数 --content-max-files 与 --content-max-bytes")
    budget = ContentCheckBudget(max_files=int(content_max_files or 0), max_bytes=int(content_max_bytes or 0)) if content_check else ContentCheckBudget(max_files=0, max_bytes=0)
    filters = Filters(
        projects=list(projects or []), algorithms=list(algorithms or []),
        versions=list(versions or []), tasks=list(tasks or []),
        materials=list(materials or []), kinds=list(kinds or []),
    )
    output = ManifestOutput(
        output_dir, source_root=root, command=command,
        metadata={"scope": {"selection": filters.scope_dict()}},
    )
    collector = Collector(
        root, output, command=command, filters=filters, page_size=page_size,
        max_items=max_items, content_check=content_check, content_budget=budget,
        deep_check=deep_check, frozen_copy=frozen_copy, mapping=mapping, preflight=preflight,
        extra_findings=extra_findings, extra_manifest=extra_manifest,
    )
    try:
        return collector.collect()
    except KeyboardInterrupt as error:
        manifest = output.abort(error)
        if manifest is not None:
            return AuditResult(
                status=STATUS_INCOMPLETE, exit_code=EXIT_INCOMPLETE,
                output_dir=str(output.output_dir), manifest_path=str(output.output_dir / "manifest.json"),
                message="检查被中断，报告标记为未完成",
            )
        raise
    except AuditError as error:
        manifest = output.abort(error)
        result = AuditResult(
            status=status_for_exit(error.exit_code), exit_code=error.exit_code,
            output_dir=str(output.output_dir),
            manifest_path=str(output.output_dir / "manifest.json") if manifest else "",
            message=error.message,
        )
        return result
    except Exception as error:
        output.abort(error)
        return AuditResult(
            status=STATUS_TOOL_ERROR, exit_code=EXIT_TOOL_ERROR,
            output_dir=str(output.output_dir), message=f"{type(error).__name__}: {redact_text(error)}",
        )
