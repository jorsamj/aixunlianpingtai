"""Streaming comparison of two manifest directories with full integrity and
input-audit-health checks. A zero difference count is reported independently
from the final migration acceptance status.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Iterator, Mapping

from .contracts import (
    EXIT_BLOCKED,
    EXIT_INCOMPLETE,
    EXIT_PASS,
    EXIT_TOOL_ERROR,
    STATUS_BLOCKED,
    STATUS_INCOMPLETE,
    STATUS_PASS,
    STATUS_TOOL_ERROR,
    AuditResult,
    canonical_json,
    finding,
    status_for_exit,
)
from .io import AuditError, redact_text, validate_output_dir
from .manifest import ManifestOutput, ManifestValidationError, StreamingSorter, validate_manifest
from .path_checks import load_mapping_file, preview_path, validate_mapping_rules

_HEALTH_RANK = {"PASS": 0, "INCOMPLETE": 1, "BLOCKED": 2}
_BLOCKING_SEVERITIES = {"BLOCKER", "ERROR", "FAIL"}


def _iter_jsonl(path: Path) -> Iterator[dict[str, Any]]:
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            yield json.loads(line)


def _iter_sorted_jsonl(path: Path, work_dir: Path, name: str, key_field: str, *, chunk_records: int = 1000) -> Iterator[dict[str, Any]]:
    sorter = StreamingSorter(work_dir / f"compare-{name}", name, chunk_records=chunk_records)
    try:
        for record in _iter_jsonl(path):
            sorter.add(record, key_field=key_field)
        yield from sorter.sorted_records()
    finally:
        sorter.cleanup()


def _worse_health(left: str, right: str) -> str:
    return left if _HEALTH_RANK.get(left, 1) >= _HEALTH_RANK.get(right, 1) else right


def _inspect_findings(path: Path, manifest: Mapping[str, Any], side: str) -> dict[str, Any]:
    """Stream input findings and verify their self-reported summary.

    Never loads all findings into memory. Only bounded severity/count maps and
    bounded code samples are retained.
    """
    by_severity: dict[str, int] = {}
    blocking_codes: list[str] = []
    unknown_codes: list[str] = []
    total = 0
    for record in _iter_jsonl(path):
        total += 1
        severity = str(record.get("severity") or "ERROR").upper()
        by_severity[severity] = by_severity.get(severity, 0) + 1
        code = str(record.get("code") or "")
        if severity in _BLOCKING_SEVERITIES and len(blocking_codes) < 50:
            if code not in blocking_codes:
                blocking_codes.append(code)
        elif severity == "UNKNOWN" and len(unknown_codes) < 50:
            if code not in unknown_codes:
                unknown_codes.append(code)
    blocking_count = sum(by_severity.get(sev, 0) for sev in _BLOCKING_SEVERITIES)
    unknown_count = int(by_severity.get("UNKNOWN", 0))
    coverage = manifest.get("coverage") if isinstance(manifest.get("coverage"), Mapping) else {}
    consistency = manifest.get("consistency") if isinstance(manifest.get("consistency"), Mapping) else {}
    truncated = bool(coverage.get("truncated"))
    unsupported = list(coverage.get("unsupported_sections") or [])
    coverage_complete = coverage.get("complete") is True
    base_status = (
        "BLOCKED" if blocking_count
        else "INCOMPLETE" if (unknown_count or not coverage_complete or truncated or unsupported)
        else "PASS"
    )
    issues: list[str] = []
    consistency_issues: list[str] = []
    summary = manifest.get("findings_summary")
    if not isinstance(summary, Mapping) or not isinstance(summary.get("by_severity"), Mapping):
        issues.append(f"{side}:FINDINGS_SUMMARY_MISSING")
    else:
        reported = summary.get("by_severity")
        normalized = {str(k).upper(): int(v) for k, v in reported.items() if int(v or 0) > 0}
        if normalized != by_severity:
            issues.append(f"{side}:FINDINGS_SUMMARY_MISMATCH")
    audit = manifest.get("audit_result")
    audit_status = ""
    if not isinstance(audit, Mapping) or not isinstance(audit.get("findings_by_severity"), Mapping):
        issues.append(f"{side}:AUDIT_RESULT_MISSING")
    else:
        audit_status = str(audit.get("status") or "").upper()
        normalized_audit = {str(k).upper(): int(v) for k, v in audit["findings_by_severity"].items() if int(v or 0) > 0}
        if normalized_audit != by_severity:
            issues.append(f"{side}:AUDIT_RESULT_FINDINGS_MISMATCH")
        if audit_status != base_status:
            consistency_issues.append(f"{side}:AUDIT_RESULT_STATUS_MISMATCH")
        if audit.get("blocking_count") != blocking_count:
            consistency_issues.append(f"{side}:AUDIT_RESULT_BLOCKING_COUNT_MISMATCH")
        if audit.get("unknown_count") != unknown_count:
            consistency_issues.append(f"{side}:AUDIT_RESULT_UNKNOWN_COUNT_MISMATCH")
        if bool(audit.get("coverage_complete")) != coverage_complete:
            consistency_issues.append(f"{side}:AUDIT_RESULT_COVERAGE_MISMATCH")
        if bool(audit.get("truncated")) != truncated:
            consistency_issues.append(f"{side}:AUDIT_RESULT_TRUNCATED_MISMATCH")
        expected_exit = {"PASS": 0, "BLOCKED": 1, "INCOMPLETE": 3}.get(base_status, 3)
        if audit.get("exit_code") != expected_exit:
            consistency_issues.append(f"{side}:AUDIT_RESULT_EXIT_CODE_MISMATCH")

    health = "PASS"
    reasons: list[str] = []
    if blocking_count:
        health = "BLOCKED"
        reasons.append(f"blocking_findings={blocking_count}")
    if unknown_count or not coverage_complete or truncated or unsupported:
        health = _worse_health(health, "INCOMPLETE")
        if unknown_count:
            reasons.append(f"unknown_findings={unknown_count}")
        if not coverage_complete:
            reasons.append("coverage_incomplete")
        if truncated:
            reasons.append("coverage_truncated")
        if unsupported:
            reasons.append("unsupported_sections=" + ",".join(str(x) for x in unsupported[:20]))
    activity_risks = [str(item) for item in (manifest.get("activity_risks") or [])]
    activity_recommendation = str(manifest.get("activity_recommendation") or "")
    if "ACTIVE_EXECUTION" in activity_risks or activity_recommendation == "ACTIVE_EXECUTION":
        health = _worse_health(health, "BLOCKED")
        reasons.append("activity_risk=ACTIVE_EXECUTION")
    elif activity_risks or activity_recommendation not in {"", "ALLOW_OFFLINE_CHECK"}:
        health = _worse_health(health, "INCOMPLETE")
        reasons.append(
            "activity_risks=" + ",".join(sorted(set(activity_risks))[:20])
            + (f";activity_recommendation={activity_recommendation}" if activity_recommendation else "")
        )
    if consistency_issues:
        health = _worse_health(health, "INCOMPLETE")
        reasons.append("manifest_consistency_mismatch")
    if audit_status == "BLOCKED":
        health = _worse_health(health, "BLOCKED")
        reasons.append("manifest_audit_status=BLOCKED")
    elif audit_status in {"INCOMPLETE", "TOOL_ERROR"}:
        health = _worse_health(health, "INCOMPLETE")
        reasons.append(f"manifest_audit_status={audit_status}")
    consistency_state = str(consistency.get("state") or "")
    if consistency_state == "CHANGED_DURING_READ":
        health = _worse_health(health, "INCOMPLETE")
        reasons.append("consistency_changed_during_read")
    wal_or_sidecar = consistency.get("wal_or_sidecar")
    if wal_or_sidecar:
        health = _worse_health(health, "BLOCKED")
        reasons.append("wal_or_sidecar_unverified")
    return {
        "side": side,
        "health": health,
        "findings_total": total,
        "findings_by_severity": by_severity,
        "blocking_count": blocking_count,
        "unknown_count": unknown_count,
        "blocking_codes_sample": blocking_codes,
        "unknown_codes_sample": unknown_codes,
        "coverage_complete": coverage_complete,
        "truncated": truncated,
        "unsupported_sections": unsupported,
        "audit_status": audit_status,
        "summary_issues": issues,
        "consistency_issues": consistency_issues,
        "reasons": reasons,
    }


_STATE_HEALTH_FIELDS = frozenset({
    "exists", "file_state", "storage_status",
    "pretrained_ready", "security_status", "sync_status", "status", "accepted",
    "review_state", "draft_revision", "draft_present", "gt_committed",
    "annotation_state", "processing_status", "annotated", "object_key",
    "external_algo_version_id", "active", "marker_present", "truncated_listing",
    "registry_present", "meta_present", "review_revision", "file_exists",
    "source_exists", "storage_status", "upload_status",
})


def _state_health(record: Mapping[str, Any]) -> dict[str, Any]:
    state = record.get("state") if isinstance(record.get("state"), Mapping) else {}
    result: dict[str, Any] = {}
    for key in sorted(_STATE_HEALTH_FIELDS):
        if key in state:
            value = state.get(key)
            # Keep comparison bounded and credential-free; skip large maps.
            if isinstance(value, (str, int, float, bool)) or value is None:
                result[key] = value
    return result


def _observed_content(record: Mapping[str, Any]) -> dict[str, Any]:
    state = record.get("state") if isinstance(record.get("state"), Mapping) else {}
    observed = str(state.get("observed_sha256") or record.get("observed_sha256") or "").strip().lower()
    trusted = bool(re.fullmatch(r"[0-9a-f]{64}", observed)) and state.get("content_check_executed") is True
    recorded = str(state.get("recorded_sha256") or "").strip().lower()
    evidence = record.get("evidence") if isinstance(record.get("evidence"), Mapping) else {}
    claimed = (
        str(evidence.get("bytes_verified") or "").upper() in {"PASS", "FAIL"}
        or str(state.get("content_check") or "").upper() in {"PASS", "FAIL"}
        or str(state.get("content_check_status") or "").upper() in {"PASS", "FAIL"}
    )
    return {
        "trusted": trusted,
        "observed_sha256": observed if trusted else "",
        "observed_size_bytes": state.get("observed_size_bytes") if isinstance(state.get("observed_size_bytes"), int) and not isinstance(state.get("observed_size_bytes"), bool) else None,
        "recorded_sha256": recorded,
        "content_check_status": str(state.get("content_check_status") or ""),
        "historical_identity_status": str(state.get("historical_identity_status") or ""),
        "physical_bytes_status": str(state.get("physical_bytes_status") or ""),
        "legacy_claim_without_observed": claimed and not trusted,
    }


def _normalize_compare_path(value: Any, target_os: str) -> str:
    text = str(value or "").replace("\\", "/")
    return text.lower() if target_os == "windows" else text


def _compare_evidence(source: Mapping[str, Any], target: Mapping[str, Any], kind: str) -> list[dict[str, Any]]:
    sa = source.get("evidence") if isinstance(source.get("evidence"), Mapping) else {}
    ta = target.get("evidence") if isinstance(target.get("evidence"), Mapping) else {}
    diffs: list[dict[str, Any]] = []
    changed: dict[str, dict[str, Any]] = {}
    for dimension in sorted(set(sa) | set(ta)):
        sv, tv = sa.get(dimension), ta.get(dimension)
        if sv != tv:
            changed[dimension] = {"source": sv, "target": tv}
    if changed:
        has_fail = any("FAIL" in {str(v["source"]), str(v["target"])} for v in changed.values())
        diffs.append({
            "difference_type": "EVIDENCE_LEVEL_CHANGED",
            "severity": "ERROR" if has_fail else "UNKNOWN",
            "asset_kind": kind,
            "asset_id": str(source.get("id") or ""),
            "stable_key": str(source.get("stable_key") or ""),
            "changed_dimensions": changed,
            "note": "独立证据维度不一致；未执行内容校验/恢复验证不得外推为已通过",
        })
    return diffs


def _compare_records(
    source: Mapping[str, Any],
    target: Mapping[str, Any],
    *,
    key_name: str,
    kind: str,
    mapping: Mapping[str, Any] | None = None,
    mapping_usable: bool = False,
) -> list[dict[str, Any]]:
    """Return diff entries for two records sharing one stable key."""
    diffs: list[dict[str, Any]] = []
    source_identity = source.get("identity") if isinstance(source.get("identity"), Mapping) else {}
    target_identity = target.get("identity") if isinstance(target.get("identity"), Mapping) else {}
    source_path = str(source.get("observed_path") or "")
    target_path = str(target.get("observed_path") or "")
    if canonical_json(source_identity) != canonical_json(target_identity):
        changed = sorted(
            key for key in set(source_identity) | set(target_identity)
            if source_identity.get(key) != target_identity.get(key)
        )
        if kind == "asset":
            if any(key in {"content_sha256", "sha256", "sha"} for key in changed):
                difference = "CONTENT_DIGEST_CONFLICT"
            elif any("weight" in key or "pretrained" in key for key in changed):
                difference = "WEIGHT_IDENTITY_CHANGED"
            elif any("external_weight" in key or "publication" in key for key in changed):
                difference = "DELIVERY_IDENTITY_CHANGED"
            elif any(key in {"roles", "annotations", "content_digest", "version"} for key in changed):
                difference = "GT_RELATION_CHANGED" if "annotation" in str(source.get("kind")) else "SAMPLE_ROLE_CHANGED"
            elif any(key in {"storage_source_id", "object_key"} for key in changed):
                difference = "STORAGE_REFERENCE_CHANGED"
            else:
                difference = "IDENTITY_MISMATCH"
        else:
            difference = "RELATION_DETAIL_CHANGED"
        diffs.append({
            "difference_type": difference,
            "severity": "ERROR" if difference not in {"RELATION_DETAIL_CHANGED"} else "WARN",
            "asset_kind": str(source.get("kind") or kind),
            "asset_id": str(source.get("id") or ""),
            "stable_key": str(source.get(key_name) or ""),
            "changed_fields": changed[:50],
            "source_digest": canonical_json(source_identity),
            "target_digest": canonical_json(target_identity),
            "evidence_dimensions_source": source.get("evidence", {}),
            "evidence_dimensions_target": target.get("evidence", {}),
        })
    if kind == "asset":
        source_obs = _observed_content(source)
        target_obs = _observed_content(target)
        if source_obs["trusted"] and target_obs["trusted"]:
            if (source_obs["observed_sha256"] != target_obs["observed_sha256"]
                    or (source_obs["observed_size_bytes"] is not None
                        and target_obs["observed_size_bytes"] is not None
                        and source_obs["observed_size_bytes"] != target_obs["observed_size_bytes"])):
                diffs.append({
                    "difference_type": "CONTENT_DIGEST_CONFLICT",
                    "severity": "ERROR",
                    "conflict": "SOURCE_TARGET_OBSERVED_DIGEST",
                    "asset_kind": str(source.get("kind") or "asset"),
                    "asset_id": str(source.get("id") or ""),
                    "stable_key": str(source.get(key_name) or ""),
                    "recorded_sha256_source": source_obs["recorded_sha256"],
                    "recorded_sha256_target": target_obs["recorded_sha256"],
                    "observed_sha256_source": source_obs["observed_sha256"],
                    "observed_sha256_target": target_obs["observed_sha256"],
                    "observed_size_bytes_source": source_obs["observed_size_bytes"],
                    "observed_size_bytes_target": target_obs["observed_size_bytes"],
                    "note": "两端本次实际读取的物理字节摘要不一致，拒绝完整通过",
                })
        elif source_obs["trusted"] != target_obs["trusted"]:
            diffs.append({
                "difference_type": "CONTENT_EVIDENCE_INCOMPLETE",
                "severity": "UNKNOWN",
                "asset_kind": str(source.get("kind") or "asset"),
                "asset_id": str(source.get("id") or ""),
                "stable_key": str(source.get(key_name) or ""),
                "source_observed": source_obs["trusted"],
                "target_observed": target_obs["trusted"],
                "source_content_check_status": source_obs["content_check_status"],
                "target_content_check_status": target_obs["content_check_status"],
                "note": "仅单侧具备可信实际内容摘要，不能宣称两端实际字节已经完成验证",
            })
        for side, obs in (("source", source_obs), ("target", target_obs)):
            if obs["trusted"] and obs["recorded_sha256"] and obs["observed_sha256"] != obs["recorded_sha256"]:
                diffs.append({
                    "difference_type": "CONTENT_DIGEST_CONFLICT",
                    "severity": "ERROR",
                    "conflict": "OBSERVED_DIFFERS_RECORDED",
                    "side": side,
                    "asset_kind": str(source.get("kind") or "asset"),
                    "asset_id": str(source.get("id") or ""),
                    "stable_key": str(source.get(key_name) or ""),
                    "recorded_sha256": obs["recorded_sha256"],
                    "observed_sha256": obs["observed_sha256"],
                    "observed_size_bytes": obs["observed_size_bytes"],
                    "note": "本次实际读取摘要与历史记录摘要冲突",
                })
        if source_obs["legacy_claim_without_observed"] or target_obs["legacy_claim_without_observed"]:
            diffs.append({
                "difference_type": "CONTENT_EVIDENCE_LEGACY_UNVERIFIED",
                "severity": "UNKNOWN",
                "asset_kind": str(source.get("kind") or "asset"),
                "asset_id": str(source.get("id") or ""),
                "stable_key": str(source.get(key_name) or ""),
                "source_legacy_claim": source_obs["legacy_claim_without_observed"],
                "target_legacy_claim": target_obs["legacy_claim_without_observed"],
                "note": "旧清单缺少规范化实际摘要字段，不能视为已具有实际内容校验证据",
            })
        source_health = _state_health(source)
        target_health = _state_health(target)
        if canonical_json(source_health) != canonical_json(target_health):
            diffs.append({
                "difference_type": "ASSET_STATE_CHANGED",
                "severity": "ERROR",
                "asset_kind": str(source.get("kind") or "asset"),
                "asset_id": str(source.get("id") or ""),
                "stable_key": str(source.get(key_name) or ""),
                "changed_fields": sorted(
                    key for key in set(source_health) | set(target_health)
                    if source_health.get(key) != target_health.get(key)
                )[:50],
                "source_state": source_health,
                "target_state": target_health,
            })
        diffs.extend(_compare_evidence(source, target, str(source.get("kind") or "asset")))
    if source_path != target_path:
        legal = False
        reason = "no reliable path mapping supplied"
        mapping_index = None
        if mapping_usable and mapping is not None and source_path and target_path:
            preview, preview_findings = preview_path(source_path, mapping)
            blocking = [item for item in preview_findings if str(item.get("severity") or "").upper() in {"BLOCKER", "ERROR", "FAIL"}]
            if preview.get("status") == "MAPPED" and not blocking:
                target_os = str(mapping.get("target_os") or "auto").lower()
                if _normalize_compare_path(preview.get("target"), target_os) == _normalize_compare_path(target_path, target_os):
                    legal = True
                    mapping_index = preview.get("mapping_index")
                else:
                    reason = "mapped target does not equal target manifest path"
            else:
                reason = "mapping does not resolve source path to target path"
        if legal:
            diffs.append({
                "difference_type": "LEGAL_PATH_CHANGE",
                "severity": "INFO",
                "asset_kind": str(source.get("kind") or kind),
                "asset_id": str(source.get("id") or ""),
                "stable_key": str(source.get(key_name) or ""),
                "source_path": source_path,
                "target_path": target_path,
                "mapping_index": mapping_index,
                "note": "提供映射依据且源路径映射结果与目标路径一致；仅路径变化",
            })
        else:
            diffs.append({
                "difference_type": "PATH_CHANGE_UNVERIFIED",
                "severity": "UNKNOWN",
                "asset_kind": str(source.get("kind") or kind),
                "asset_id": str(source.get("id") or ""),
                "stable_key": str(source.get(key_name) or ""),
                "source_path": source_path,
                "target_path": target_path,
                "reason": reason,
                "note": "路径变化未证明合法，保持待核实，不输出 LEGAL_PATH_CHANGE",
            })
    return diffs


def _compare_asset_streams(
    left: Iterator[dict[str, Any]],
    right: Iterator[dict[str, Any]],
    *,
    mapping: Mapping[str, Any] | None = None,
    mapping_usable: bool = False,
    content_stats: dict[str, int] | None = None,
) -> Iterator[dict[str, Any]]:
    a = next(left, None)
    b = next(right, None)
    while a is not None or b is not None:
        if a is not None and b is None:
            yield {
                "difference_type": "ASSET_MISSING", "severity": "ERROR",
                "asset_kind": str(a.get("kind") or ""), "asset_id": str(a.get("id") or ""),
                "stable_key": str(a.get("stable_key") or ""),
                "source_digest": canonical_json(a.get("identity") or {}),
                "target_digest": "",
            }
            a = next(left, None)
            continue
        if b is not None and a is None:
            yield {
                "difference_type": "EXTRA_ASSET", "severity": "ERROR",
                "asset_kind": str(b.get("kind") or ""), "asset_id": str(b.get("id") or ""),
                "stable_key": str(b.get("stable_key") or ""),
                "source_digest": "", "target_digest": canonical_json(b.get("identity") or {}),
            }
            b = next(right, None)
            continue
        key_a, key_b = str(a.get("stable_key") or ""), str(b.get("stable_key") or "")
        if key_a == key_b:
            if content_stats is not None:
                source_obs = _observed_content(a)
                target_obs = _observed_content(b)
                content_stats["compared_pairs"] = content_stats.get("compared_pairs", 0) + 1
                if source_obs["trusted"] and target_obs["trusted"]:
                    content_stats["both_observed"] = content_stats.get("both_observed", 0) + 1
                    if source_obs["observed_sha256"] != target_obs["observed_sha256"]:
                        content_stats["observed_conflicts"] = content_stats.get("observed_conflicts", 0) + 1
                elif source_obs["trusted"] != target_obs["trusted"]:
                    content_stats["one_side_observed"] = content_stats.get("one_side_observed", 0) + 1
                else:
                    content_stats["no_side_observed"] = content_stats.get("no_side_observed", 0) + 1
                if source_obs["legacy_claim_without_observed"] or target_obs["legacy_claim_without_observed"]:
                    content_stats["legacy_missing_observed"] = content_stats.get("legacy_missing_observed", 0) + 1
            yield from _compare_records(a, b, key_name="stable_key", kind="asset", mapping=mapping, mapping_usable=mapping_usable)
            a = next(left, None)
            b = next(right, None)
        elif key_a < key_b:
            yield {
                "difference_type": "ASSET_MISSING", "severity": "ERROR",
                "asset_kind": str(a.get("kind") or ""), "asset_id": str(a.get("id") or ""),
                "stable_key": key_a, "source_digest": canonical_json(a.get("identity") or {}), "target_digest": "",
            }
            a = next(left, None)
        else:
            yield {
                "difference_type": "EXTRA_ASSET", "severity": "ERROR",
                "asset_kind": str(b.get("kind") or ""), "asset_id": str(b.get("id") or ""),
                "stable_key": key_b, "source_digest": "", "target_digest": canonical_json(b.get("identity") or {}),
            }
            b = next(right, None)


def _compare_relationship_streams(left: Iterator[dict[str, Any]], right: Iterator[dict[str, Any]]) -> Iterator[dict[str, Any]]:
    a = next(left, None)
    b = next(right, None)
    while a is not None or b is not None:
        if a is not None and b is None:
            yield {
                "difference_type": "RELATION_BROKEN", "severity": "ERROR",
                "asset_kind": str(a.get("from_kind") or ""), "asset_id": str(a.get("from_id") or ""),
                "relationship_key": str(a.get("relationship_key") or ""),
                "relation": str(a.get("relation") or ""),
                "source": a, "target": None,
            }
            a = next(left, None)
            continue
        if b is not None and a is None:
            yield {
                "difference_type": "RELATION_EXTRA", "severity": "WARN",
                "asset_kind": str(b.get("from_kind") or ""), "asset_id": str(b.get("from_id") or ""),
                "relationship_key": str(b.get("relationship_key") or ""),
                "relation": str(b.get("relation") or ""),
                "source": None, "target": b,
            }
            b = next(right, None)
            continue
        key_a, key_b = str(a.get("relationship_key") or ""), str(b.get("relationship_key") or "")
        if isinstance(a, Mapping) and isinstance(b, Mapping) and a.get("relation") == b.get("relation") == "task_uses_material":
            qa = a.get("qualifier") if isinstance(a.get("qualifier"), Mapping) else {}
            qb = b.get("qualifier") if isinstance(b.get("qualifier"), Mapping) else {}
            if (a.get("from_id") == b.get("from_id") and a.get("to_id") == b.get("to_id")
                    and a.get("scope") == b.get("scope")
                    and qa.get("snapshot_id") == qb.get("snapshot_id")):
                base_a = {k: v for k, v in qa.items() if k not in {"role", "annotation_hash"}}
                base_b = {k: v for k, v in qb.items() if k not in {"role", "annotation_hash"}}
                if base_a == base_b and qa.get("role") != qb.get("role"):
                    yield {
                        "difference_type": "SAMPLE_ROLE_CHANGED", "severity": "ERROR",
                        "asset_kind": "task", "asset_id": str(a.get("from_id") or ""),
                        "relationship_key": key_a, "source": a, "target": b,
                        "changed_fields": ["role"],
                    }
                    a = next(left, None)
                    b = next(right, None)
                    continue
                if base_a == base_b and qa.get("role") == qb.get("role") and qa.get("annotation_hash") != qb.get("annotation_hash"):
                    yield {
                        "difference_type": "GT_RELATION_CHANGED", "severity": "ERROR",
                        "asset_kind": "task", "asset_id": str(a.get("from_id") or ""),
                        "relationship_key": key_a, "source": a, "target": b,
                        "changed_fields": ["annotation_hash"],
                    }
                    a = next(left, None)
                    b = next(right, None)
                    continue
        if key_a == key_b:
            sa = {k: v for k, v in a.items() if k != "relationship_key"}
            sb = {k: v for k, v in b.items() if k != "relationship_key"}
            if canonical_json(sa) != canonical_json(sb):
                yield {
                    "difference_type": "RELATION_DETAIL_CHANGED", "severity": "WARN",
                    "asset_kind": str(a.get("from_kind") or ""), "asset_id": str(a.get("from_id") or ""),
                    "relationship_key": key_a,
                    "changed_fields": sorted(k for k in set(sa) | set(sb) if sa.get(k) != sb.get(k)),
                    "source": sa, "target": sb,
                }
            a = next(left, None)
            b = next(right, None)
        elif key_a < key_b:
            yield {
                "difference_type": "RELATION_BROKEN", "severity": "ERROR",
                "asset_kind": str(a.get("from_kind") or ""), "asset_id": str(a.get("from_id") or ""),
                "relationship_key": key_a, "relation": str(a.get("relation") or ""),
                "source": a, "target": None,
            }
            a = next(left, None)
        else:
            yield {
                "difference_type": "RELATION_EXTRA", "severity": "WARN",
                "asset_kind": str(b.get("from_kind") or ""), "asset_id": str(b.get("from_id") or ""),
                "relationship_key": key_b, "relation": str(b.get("relation") or ""),
                "source": None, "target": b,
            }
            b = next(right, None)


def _input_health_findings(source_audit: Mapping[str, Any], target_audit: Mapping[str, Any]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for side, audit in (("SOURCE", source_audit), ("TARGET", target_audit)):
        health = str(audit.get("health") or "INCOMPLETE")
        if audit.get("summary_issues"):
            result.append(finding(
                f"{side}_MANIFEST_AUDIT_INCONSISTENT", severity="ERROR",
                expected="input findings summary matches actual findings",
                observed=",".join(str(item) for item in audit.get("summary_issues") or [])[:500],
                evidence_source=f"{side.lower()}.findings.jsonl",
                impact="输入清单自报审计结果与实际内容不一致，禁止完整通过",
            ))
            health = "BLOCKED"
        if audit.get("consistency_issues"):
            result.append(finding(
                f"{side}_AUDIT_CONSISTENCY_INCONSISTENT", severity="UNKNOWN",
                expected="input manifest coverage/counts match actual findings",
                observed=",".join(str(item) for item in audit.get("consistency_issues") or [])[:500],
                evidence_source=f"{side.lower()}.manifest.json",
                impact="输入清单自报字段与实际 findings/coverage 不一致，不得视为完整通过",
            ))
            health = _worse_health(health, "INCOMPLETE")
        if health == "PASS":
            continue
        code = f"{side}_AUDIT_BLOCKED" if health == "BLOCKED" else f"{side}_AUDIT_INCOMPLETE"
        result.append(finding(
            code,
            severity="ERROR" if health == "BLOCKED" else "UNKNOWN",
            expected="input manifest audit healthy (no blocking/necessary unknown)",
            observed=f"health={health}; blocking={audit.get('blocking_count')}; unknown={audit.get('unknown_count')}; reasons={';'.join(audit.get('reasons') or [])}",
            evidence_source=f"{side.lower()}.findings.jsonl",
            impact="输入端存在缺失/损坏/未决风险，差异数量不能替代迁移验收结论",
            details={
                "side": side,
                "health": health,
                "blocking_codes_sample": audit.get("blocking_codes_sample") or [],
                "unknown_codes_sample": audit.get("unknown_codes_sample") or [],
                "coverage_complete": audit.get("coverage_complete"),
                "truncated": audit.get("truncated"),
                "unsupported_sections": audit.get("unsupported_sections") or [],
            },
        ))
    return result


def run_compare(
    source_dir: str | Path,
    target_dir: str | Path,
    output_dir: str | Path,
    *,
    mapping_file: str | Path | None = None,
) -> AuditResult:
    source_root = Path(source_dir)
    target_root = Path(target_dir)
    validate_output_dir(output_dir, source_root)
    validate_output_dir(output_dir, target_root)
    mapping: dict[str, Any] | None = None
    mapping_usable = False
    mapping_error: str = ""
    mapping_validation_findings: list[dict[str, Any]] = []
    if mapping_file:
        try:
            mapping = load_mapping_file(mapping_file)
            mapping_validation_findings = validate_mapping_rules(mapping)
            mapping_usable = not any(
                str(item.get("severity") or "").upper() in {"BLOCKER", "ERROR", "FAIL"}
                for item in mapping_validation_findings
            )
        except AuditError as error:
            mapping_error = error.message
            mapping_usable = False
    output = ManifestOutput(output_dir, source_root=None, command="compare", metadata={"scope": {"source": str(source_root.name), "target": str(target_root.name)}})
    finding_stream = output.stream("findings.jsonl")
    streamed_findings = 0
    findings: list[dict[str, Any]] = []
    diffs_summary = {"diff_count": 0, "diff_types": {}}
    content_stats: dict[str, int] = {
        "compared_pairs": 0, "both_observed": 0, "observed_conflicts": 0,
        "one_side_observed": 0, "no_side_observed": 0, "legacy_missing_observed": 0,
    }
    exit_code = EXIT_PASS
    source_manifest: dict[str, Any] | None = None
    target_manifest: dict[str, Any] | None = None
    input_issues: list[str] = []
    try:
        source_manifest = validate_manifest(source_root, require_inventory=True)
        target_manifest = validate_manifest(target_root, require_inventory=True)
    except ManifestValidationError as error:
        for issue in error.issues[:100]:
            findings.append(finding(
                "MANIFEST_INTEGRITY_FAILED", severity="ERROR", expected="valid complete manifest and files",
                observed=issue, evidence_source="manifest", impact="禁止输出完整对账通过",
            ))
        exit_code = EXIT_INCOMPLETE
    except AuditError as error:
        findings.append(finding("MANIFEST_INTEGRITY_FAILED", severity="ERROR", observed=error.code, evidence_source="manifest"))
        exit_code = EXIT_INCOMPLETE

    source_audit: dict[str, Any] = {"side": "source", "health": "INCOMPLETE"} if source_manifest is None else {}
    target_audit: dict[str, Any] = {"side": "target", "health": "INCOMPLETE"} if target_manifest is None else {}
    if source_manifest is not None and target_manifest is not None:
        source_audit = _inspect_findings(source_root / "findings.jsonl", source_manifest, "source")
        target_audit = _inspect_findings(target_root / "findings.jsonl", target_manifest, "target")
        if source_audit.get("summary_issues"):
            input_issues.extend(source_audit["summary_issues"])
        if target_audit.get("summary_issues"):
            input_issues.extend(target_audit["summary_issues"])
        if mapping_error:
            findings.append(finding("COMPARE_MAPPING_INVALID", severity="ERROR", observed=redact_text(mapping_error), evidence_source="mapping"))
            exit_code = EXIT_INCOMPLETE
        for item in mapping_validation_findings:
            findings.append(dict(item))
            if str(item.get("severity") or "").upper() in {"BLOCKER", "ERROR", "FAIL"}:
                exit_code = EXIT_INCOMPLETE
        if source_manifest.get("format_version") != target_manifest.get("format_version"):
            findings.append(finding("MANIFEST_FORMAT_INCOMPATIBLE", severity="ERROR", observed="source/target format differ", evidence_source="manifest"))
            exit_code = EXIT_INCOMPLETE
        source_scope = source_manifest.get("scope") if isinstance(source_manifest.get("scope"), Mapping) else {}
        target_scope = target_manifest.get("scope") if isinstance(target_manifest.get("scope"), Mapping) else {}
        if canonical_json(source_scope.get("selection", {})) != canonical_json(target_scope.get("selection", {})):
            findings.append(finding(
                "COMPARE_SCOPE_MISMATCH", severity="ERROR",
                expected="same declared scope on source and target", observed="scope selection differs",
                evidence_source="manifest", impact="范围不同禁止输出完整对账通过",
            ))
            exit_code = EXIT_INCOMPLETE
        for side, manifest in (("source", source_manifest), ("target", target_manifest)):
            coverage = manifest.get("coverage") if isinstance(manifest.get("coverage"), Mapping) else {}
            if coverage.get("complete") is not True or manifest.get("completed") is not True:
                findings.append(finding(
                    "COVERAGE_INCOMPLETE", severity="UNKNOWN",
                    expected="complete non-truncated manifest on both sides", observed=f"{side} coverage incomplete/truncated",
                    evidence_source="manifest", impact="不得输出完整对账通过",
                ))
                exit_code = EXIT_INCOMPLETE
            truncated = coverage.get("truncated")
            if truncated:
                findings.append(finding("MANIFEST_TRUNCATED", severity="ERROR", observed=f"{side} truncated={truncated}", evidence_source="manifest"))
                exit_code = EXIT_INCOMPLETE
            if not isinstance(manifest.get("files", {}).get("assets.jsonl"), Mapping):
                findings.append(finding("MANIFEST_REQUIRED_FILE_MISSING", severity="ERROR", observed=f"{side} assets.jsonl", evidence_source="manifest"))
                exit_code = EXIT_INCOMPLETE
        # Preserve input health independently from diff count.
        for audit in (source_audit, target_audit):
            if str(audit.get("health") or "") == "BLOCKED":
                exit_code = EXIT_BLOCKED if exit_code != EXIT_TOOL_ERROR else exit_code
            elif str(audit.get("health") or "") in {"INCOMPLETE", "PASS"} and exit_code == EXIT_PASS and str(audit.get("health")) == "INCOMPLETE":
                exit_code = EXIT_INCOMPLETE
        findings.extend(_input_health_findings(source_audit, target_audit))
        for issue in input_issues:
            if not any(row.get("code", "").endswith("MANIFEST_AUDIT_INCONSISTENT") for row in findings):
                findings.append(finding(
                    "INPUT_AUDIT_MANIFEST_INCONSISTENT", severity="ERROR",
                    expected="input manifest findings/audit result match actual findings",
                    observed=",".join(input_issues)[:500], evidence_source="manifest",
                    impact="输入清单自报结果不一致，禁止完整通过",
                ))
            exit_code = EXIT_BLOCKED if exit_code != EXIT_TOOL_ERROR else exit_code
        if exit_code != EXIT_TOOL_ERROR:
            try:
                types: dict[str, int] = {}
                source_assets = _iter_sorted_jsonl(source_root / "assets.jsonl", output.work_dir, "source-assets", "stable_key")
                target_assets = _iter_sorted_jsonl(target_root / "assets.jsonl", output.work_dir, "target-assets", "stable_key")
                diff_stream_write = output.stream("diff.jsonl")
                for diff in _compare_asset_streams(
                    source_assets, target_assets, mapping=mapping,
                    mapping_usable=mapping_usable, content_stats=content_stats,
                ):
                    diff_stream_write.write_record(diff)
                    types[diff["difference_type"]] = types.get(diff["difference_type"], 0) + 1
                    diffs_summary["diff_count"] += 1
                    sev = str(diff.get("severity") or "").upper()
                    if diff["difference_type"] in {
                        "CONTENT_DIGEST_CONFLICT", "CONTENT_EVIDENCE_INCOMPLETE",
                        "CONTENT_EVIDENCE_LEGACY_UNVERIFIED",
                    }:
                        streamed_findings += 1
                        finding_stream.write_record(finding(
                            diff["difference_type"], severity=diff.get("severity") or "UNKNOWN",
                            asset_kind=str(diff.get("asset_kind") or ""),
                            asset_id=str(diff.get("asset_id") or ""),
                            expected=(
                                "两端可信实际内容摘要一致"
                                if diff["difference_type"] == "CONTENT_DIGEST_CONFLICT"
                                else "两端具有可信实际内容摘要或显式兼容证据"
                            ),
                            observed=canonical_json({
                                key: diff.get(key) for key in (
                                    "conflict", "side", "recorded_sha256_source", "recorded_sha256_target",
                                    "observed_sha256_source", "observed_sha256_target", "source_observed",
                                    "target_observed", "source_content_check_status", "target_content_check_status",
                                ) if key in diff
                            })[:500],
                            evidence_source="compare",
                            impact=str(diff.get("note") or "实际内容对账未通过"),
                        ))
                    if sev in {"ERROR", "BLOCKER", "FAIL"}:
                        exit_code = EXIT_BLOCKED if exit_code != EXIT_TOOL_ERROR else exit_code
                    elif sev == "UNKNOWN":
                        if exit_code == EXIT_PASS:
                            exit_code = EXIT_INCOMPLETE
                source_rels = _iter_sorted_jsonl(source_root / "relationships.jsonl", output.work_dir, "source-rels", "relationship_key")
                target_rels = _iter_sorted_jsonl(target_root / "relationships.jsonl", output.work_dir, "target-rels", "relationship_key")
                for diff in _compare_relationship_streams(source_rels, target_rels):
                    diff_stream_write.write_record(diff)
                    types[diff["difference_type"]] = types.get(diff["difference_type"], 0) + 1
                    diffs_summary["diff_count"] += 1
                    sev = str(diff.get("severity") or "").upper()
                    if sev in {"ERROR", "BLOCKER", "FAIL"}:
                        exit_code = EXIT_BLOCKED if exit_code != EXIT_TOOL_ERROR else exit_code
                    elif sev == "UNKNOWN" and exit_code == EXIT_PASS:
                        exit_code = EXIT_INCOMPLETE
                diffs_summary["diff_types"] = types
            except Exception as error:
                findings.append(finding("COMPARE_READ_FAILED", severity="ERROR", observed=f"{type(error).__name__}", evidence_source="manifest"))
                exit_code = EXIT_INCOMPLETE
        if exit_code == EXIT_PASS:
            findings.append(finding(
                "COMPARE_PASS_WITHIN_SCOPE", severity="INFO",
                expected="identities and relationships match in declared scope",
                observed="no blocking or unverified difference; input audit healthy",
                evidence_source="manifest",
                impact="仅表示声明范围内记录一致且输入审计无阻断，不代表实际文件字节全部验证或生产可上线",
            ))
    # Ensure diff stream exists even on early manifest validation failures.
    diff_stream = output.stream("diff.jsonl")
    finding_stream = output.stream("findings.jsonl")
    for item in findings:
        finding_stream.write_record(item)
    content_status = (
        "CONFLICT" if content_stats["observed_conflicts"] or diffs_summary["diff_types"].get("CONTENT_DIGEST_CONFLICT")
        else "INCOMPLETE" if (
            content_stats["one_side_observed"] or content_stats["legacy_missing_observed"]
            or diffs_summary["diff_types"].get("CONTENT_EVIDENCE_INCOMPLETE")
            or diffs_summary["diff_types"].get("CONTENT_EVIDENCE_LEGACY_UNVERIFIED")
        )
        else "BOTH_SIDES_OBSERVED_COMPARED" if content_stats["both_observed"] > 0
        else "NOT_EXECUTED_METADATA_ONLY" if content_stats["compared_pairs"] > 0
        else "NOT_AVAILABLE"
    )
    status = status_for_exit(exit_code)
    assessment = (
        "BLOCKED" if exit_code == EXIT_BLOCKED else
        "INCOMPLETE" if exit_code == EXIT_INCOMPLETE else
        "PASS_WITHIN_DECLARED_SCOPE" if exit_code == EXIT_PASS else "TOOL_ERROR"
    )
    summary_lines = [
        "# 迁移前后清单对账报告",
        "",
        f"- 源清单：`{str(source_root.name)}`",
        f"- 目标清单：`{str(target_root.name)}`",
        f"- 结果：**{status}**（exit={exit_code}）",
        f"- 差异条目数：{diffs_summary['diff_count']}",
        f"- 差异类型：{canonical_json(diffs_summary['diff_types'])}",
        f"- 源端输入审计：{source_audit.get('health', 'INCOMPLETE')}（blocking={source_audit.get('blocking_count', '?')}, unknown={source_audit.get('unknown_count', '?')}, coverage={source_audit.get('coverage_complete', '?')}, truncated={source_audit.get('truncated', '?')}）",
        f"- 目标端输入审计：{target_audit.get('health', 'INCOMPLETE')}（blocking={target_audit.get('blocking_count', '?')}, unknown={target_audit.get('unknown_count', '?')}, coverage={target_audit.get('coverage_complete', '?')}, truncated={target_audit.get('truncated', '?')}）",
        f"- 实际内容对账：**{content_status}**（双方观测={content_stats['both_observed']}，摘要冲突={content_stats['observed_conflicts']}，单侧观测={content_stats['one_side_observed']}，旧清单缺实际摘要={content_stats['legacy_missing_observed']}，双方均未观测={content_stats['no_side_observed']}）",
        f"- 迁移验收结论：**{assessment}**",
        "",
        "## 差异数量与验收结论",
        "- 差异数量仅表示两端清单中按稳定身份比较出的差异条数；即使差异数量为 0（包括两端相同缺失/相同损坏），也不能替代迁移验收通过。",
        "- 源/目标任一输入存在 BLOCKER/ERROR/FAIL 时验收结论为 BLOCKED；存在关键 UNKNOWN、覆盖不完整、截断、证据维度不一致或未证明合法的路径变化时为 INCOMPLETE；仅两端输入审计健康且声明范围内无阻断/未核实差异时才为 PASS_WITHIN_DECLARED_SCOPE。",
        "",
        "## 完整性检查",
        "- 已校验 manifest 格式版本、manifest_id 非空规范 SHA256、完成标记、固定文件白名单、文件字节长度、SHA256、JSONL 行合法性、记录数量、重复稳定键、截断与范围。",
        "- 已独立流式核验源/目标 findings.jsonl 与 manifest 自报 findings/audit_result 摘要；不接受自报结果替代实际内容。",
        "- 已有记录摘要一致不代表真实文件字节已验证；仅当两端均具可信 `observed_sha256` 且摘要一致时，才对该资产声明本次实际内容一致，历史身份（MATCHED/NOT_PROVEN/NOT_CHECKED）独立保留。",
        "- 旧清单缺少 `observed_sha256`/`observed_size_bytes` 时按兼容处理，但不视为具备实际内容校验证据；未执行真实恢复，`runtime_restore_verified=NOT_VERIFIED`。",
        "",
        "## 问题",
    ]
    for item in findings[:80]:
        summary_lines.append(f"- `{item['code']}` [{item['severity']}] {item.get('observed','')}")
    if streamed_findings:
        summary_lines.append(f"- 另有 {streamed_findings} 条实际内容对账问题写入 findings.jsonl。")
    if not findings and not streamed_findings:
        summary_lines.append("- 无额外问题（完整差异见 diff.jsonl）。")
    summary_lines.extend([
        "",
        "## 边界",
        "- 本对账不执行迁移、不修复引用、不修改任何数据库或资产。",
        "- 通过仅限当前声明范围；生产切换仍需备份、冻结窗口、恢复演练及授权。",
    ])
    output.write_summary("\n".join(summary_lines))
    manifest = output.finish(
        scope={"source": str(source_root.name), "target": str(target_root.name)},
        coverage={"complete": source_manifest is not None and target_manifest is not None, "truncated": False},
        consistency={"state": "COMPARE_METADATA_ONLY", "cross_db_snapshot": "NOT_CLAIMED"},
        findings_summary={"diff_types": diffs_summary["diff_types"], "blocking": exit_code in {EXIT_BLOCKED, EXIT_TOOL_ERROR}},
        extra={
            "comparison_format": "instance-migration-comparison-v1",
            "diff_count": diffs_summary["diff_count"],
            "difference_count": diffs_summary["diff_count"],
            "diff_types": diffs_summary["diff_types"],
            "migration_assessment": assessment,
            "content_comparison": {
                **content_stats,
                "status": content_status,
                "actual_source_target_bytes_verified": (
                    content_status == "BOTH_SIDES_OBSERVED_COMPARED"
                    and exit_code == EXIT_PASS
                ),
                "historical_identity_verified": False,
            },
            "source_audit": {k: v for k, v in source_audit.items() if k not in {"summary_issues"}},
            "target_audit": {k: v for k, v in target_audit.items() if k not in {"summary_issues"}},
            "audit_result": {
                "status": status,
                "exit_code": exit_code,
                "difference_count": diffs_summary["diff_count"],
                "migration_assessment": assessment,
                "content_comparison_status": content_status,
            },
            "runtime_restore_verified": "NOT_VERIFIED",
            "hardware_verification": "HARDWARE_PENDING",
        },
    )
    return AuditResult(
        status=status, exit_code=exit_code, output_dir=str(output.output_dir),
        counts={"diff": diffs_summary["diff_count"], "findings": len(findings) + streamed_findings},
        findings_summary={"diff_types": diffs_summary["diff_types"], "assessment": assessment},
        manifest_path=str(output.output_dir / "manifest.json"),
        message="；".join(diffs_summary["diff_types"].keys()) or assessment,
    )
