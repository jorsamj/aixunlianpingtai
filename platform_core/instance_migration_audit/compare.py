"""Streaming comparison of two manifest directories with integrity checks."""
from __future__ import annotations

import json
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
from .io import AuditError, read_json_if_exists, redact_text, validate_output_dir
from .manifest import ManifestOutput, ManifestValidationError, StreamingSorter, validate_manifest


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


def _asset_sort_key(record: Mapping[str, Any]) -> str:
    return str(record.get("stable_key") or "")


def _rel_sort_key(record: Mapping[str, Any]) -> str:
    return str(record.get("relationship_key") or "")


def _compare_records(
    source: Mapping[str, Any],
    target: Mapping[str, Any],
    *,
    key_name: str,
    kind: str,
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
    if source_path != target_path:
        diffs.append({
            "difference_type": "LEGAL_PATH_CHANGE",
            "severity": "INFO",
            "asset_kind": str(source.get("kind") or kind),
            "asset_id": str(source.get("id") or ""),
            "stable_key": str(source.get(key_name) or ""),
            "source_path": source_path,
            "target_path": target_path,
            "note": "稳定身份与已有摘要未变；仅路径变化，需按路径映射核对目标环境",
        })
    return diffs


def _compare_asset_streams(left: Iterator[dict[str, Any]], right: Iterator[dict[str, Any]]) -> Iterator[dict[str, Any]]:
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
        key_a, key_b = _asset_sort_key(a), _asset_sort_key(b)
        if key_a == key_b:
            yield from _compare_records(a, b, key_name="stable_key", kind="asset")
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
        key_a, key_b = _rel_sort_key(a), _rel_sort_key(b)
        # Detect same relationship with changed role/GT hash before treating
        # the two keys as unrelated broken/extra edges.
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
            # Same relationship key; compare details/qualifier explicitly too.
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


def run_compare(source_dir: str | Path, target_dir: str | Path, output_dir: str | Path) -> AuditResult:
    source_root = Path(source_dir)
    target_root = Path(target_dir)
    validate_output_dir(output_dir, source_root)
    validate_output_dir(output_dir, target_root)
    output = ManifestOutput(output_dir, source_root=None, command="compare", metadata={"scope": {"source": str(source_root.name), "target": str(target_root.name)}})
    findings: list[dict[str, Any]] = []
    diffs_summary = {"diff_count": 0, "diff_types": {}}
    exit_code = EXIT_PASS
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
        source_manifest = target_manifest = None
    except AuditError as error:
        findings.append(finding("MANIFEST_INTEGRITY_FAILED", severity="ERROR", observed=error.code, evidence_source="manifest"))
        exit_code = EXIT_INCOMPLETE
        source_manifest = target_manifest = None
    diff_stream = output.stream("diff.jsonl")
    finding_stream = output.stream("findings.jsonl")
    if source_manifest is not None and target_manifest is not None:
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
        if exit_code != EXIT_TOOL_ERROR:
            try:
                types: dict[str, int] = {}
                source_assets = _iter_sorted_jsonl(source_root / "assets.jsonl", output.work_dir, "source-assets", "stable_key")
                target_assets = _iter_sorted_jsonl(target_root / "assets.jsonl", output.work_dir, "target-assets", "stable_key")
                for diff in _compare_asset_streams(source_assets, target_assets):
                    diff_stream.write_record(diff)
                    types[diff["difference_type"]] = types.get(diff["difference_type"], 0) + 1
                    diffs_summary["diff_count"] += 1
                    if diff["severity"] in {"ERROR", "BLOCKER"}:
                        exit_code = EXIT_BLOCKED
                source_rels = _iter_sorted_jsonl(source_root / "relationships.jsonl", output.work_dir, "source-rels", "relationship_key")
                target_rels = _iter_sorted_jsonl(target_root / "relationships.jsonl", output.work_dir, "target-rels", "relationship_key")
                for diff in _compare_relationship_streams(source_rels, target_rels):
                    diff_stream.write_record(diff)
                    types[diff["difference_type"]] = types.get(diff["difference_type"], 0) + 1
                    diffs_summary["diff_count"] += 1
                    if diff["severity"] in {"ERROR", "BLOCKER"}:
                        exit_code = EXIT_BLOCKED
                diffs_summary["diff_types"] = types
            except Exception as error:
                findings.append(finding("COMPARE_READ_FAILED", severity="ERROR", observed=f"{type(error).__name__}", evidence_source="manifest"))
                exit_code = EXIT_INCOMPLETE
        # Duplicate/validation findings are emitted as findings records.
        if exit_code == EXIT_PASS:
            findings.append(finding(
                "COMPARE_PASS_WITHIN_SCOPE", severity="INFO",
                expected="identities and relationships match in declared scope", observed="no blocking diff",
                evidence_source="manifest",
                impact="仅表示声明范围内清单一致，不等于文件字节已验证或生产可上线",
            ))
    for item in findings:
        finding_stream.write_record(item)
    # Also expose input findings that are UNKNOWN? The manifest coverage check
    # already treats incomplete coverage/unknowns conservatively; write summary.
    status = status_for_exit(exit_code)
    summary_lines = [
        "# 迁移前后清单对账报告",
        "",
        f"- 源清单：`{str(source_root.name)}`",
        f"- 目标清单：`{str(target_root.name)}`",
        f"- 结果：**{status}**（exit={exit_code}）",
        f"- 差异条目数：{diffs_summary['diff_count']}",
        f"- 差异类型：{canonical_json(diffs_summary['diff_types'])}",
        "",
        "## 完整性检查",
        "- 已校验 manifest 格式版本、完成标记、固定文件白名单、文件字节长度、SHA256、JSONL 行合法性、记录数量、重复稳定键、截断与范围。",
        "- 清单摘要只用于识别损坏/变化，不冒充来源签名认证。",
        "- 已有记录摘要一致不代表真实文件字节已验证；本轮未执行真实恢复，`runtime_restore_verified=NOT_VERIFIED`。",
        "",
        "## 问题",
    ]
    for item in findings[:80]:
        summary_lines.append(f"- `{item['code']}` [{item['severity']}] {item.get('observed','')}")
    if not findings:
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
        extra={"comparison_format": "instance-migration-comparison-v1", "diff_count": diffs_summary["diff_count"], "runtime_restore_verified": "NOT_VERIFIED", "hardware_verification": "HARDWARE_PENDING"},
    )
    return AuditResult(
        status=status, exit_code=exit_code, output_dir=str(output.output_dir),
        counts={"diff": diffs_summary["diff_count"], "findings": len(findings)},
        findings_summary={"diff_types": diffs_summary["diff_types"]},
        manifest_path=str(output.output_dir / "manifest.json"),
        message="；".join(diffs_summary["diff_types"].keys()),
    )
