"""Shared contracts for the read-only instance migration audit.

All fields in this module describe *audit tool output*. They never create a
business owner, database, task, migration action or external side effect.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

FORMAT_VERSION = "instance-migration-manifest-v1"
COMPARISON_FORMAT_VERSION = "instance-migration-comparison-v1"
TOOL_VERSION = "1.0.0"

EXIT_PASS = 0
EXIT_BLOCKED = 1
EXIT_TOOL_ERROR = 2
EXIT_INCOMPLETE = 3

STATUS_PASS = "PASS"
STATUS_BLOCKED = "BLOCKED"
STATUS_TOOL_ERROR = "TOOL_ERROR"
STATUS_INCOMPLETE = "INCOMPLETE"

EVIDENCE_STATES = ("PASS", "FAIL", "UNKNOWN", "NOT_VERIFIED", "NOT_APPLICABLE")
EVIDENCE_DIMENSIONS = (
    "record_exists",
    "reference_resolved",
    "metadata_consistent",
    "recorded_digest_consistent",
    "bytes_verified",
    "historical_evidence_complete",
    "business_relation_consistent",
    "runtime_restore_verified",
)

# ``runtime_restore_verified`` is an independent dimension and is never PASS
# from this offline audit tool. Hardware evidence is kept separately.
DEFAULT_EVIDENCE = {
    "record_exists": "UNKNOWN",
    "reference_resolved": "UNKNOWN",
    "metadata_consistent": "UNKNOWN",
    "recorded_digest_consistent": "UNKNOWN",
    "bytes_verified": "NOT_VERIFIED",
    "historical_evidence_complete": "UNKNOWN",
    "business_relation_consistent": "UNKNOWN",
    "runtime_restore_verified": "NOT_VERIFIED",
}

CLASSIFICATIONS = (
    "must_copy",
    "reference_required",
    "rebuildable_with_evidence",
    "active_dependency",
    "historical_evidence_dependency",
    "possibly_reclaimable",
    "unknown_retain",
)

ALLOWED_OUTPUT_FILES = frozenset({
    "assets.jsonl",
    "relationships.jsonl",
    "findings.jsonl",
    "diff.jsonl",
    "summary.md",
})

INVENTORY_REQUIRED_FILES = ("assets.jsonl", "relationships.jsonl", "findings.jsonl", "summary.md")


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def stable_asset_key(kind: str, *identity: Any) -> str:
    """Unambiguous stable key; never join raw values with a delimiter."""
    return canonical_json(["asset", str(kind), *identity])


def stable_relationship_key(relationship: Mapping[str, Any]) -> str:
    """Relationship identity is independent from asset identity."""
    return canonical_json([
        "relationship",
        str(relationship.get("relation") or ""),
        str(relationship.get("from_kind") or ""),
        str(relationship.get("from_id") or ""),
        str(relationship.get("to_kind") or ""),
        str(relationship.get("to_id") or ""),
        str(relationship.get("scope") or ""),
        relationship.get("qualifier") or "",
    ])


def evidence(**overrides: str) -> dict[str, str]:
    result = dict(DEFAULT_EVIDENCE)
    for key, value in overrides.items():
        if key not in result:
            raise ValueError(f"unknown evidence dimension: {key}")
        if value not in EVIDENCE_STATES:
            raise ValueError(f"invalid evidence state for {key}: {value}")
        result[key] = value
    result["runtime_restore_verified"] = "NOT_VERIFIED"
    return result


def asset_record(
    *,
    kind: str,
    scope: str,
    project_id: str,
    asset_id: str,
    identity: Mapping[str, Any],
    stable_key: str | None = None,
    state: Mapping[str, Any] | None = None,
    refs: Mapping[str, Any] | None = None,
    classification: str = "unknown_retain",
    evidence_map: Mapping[str, str] | None = None,
    observed_path: str = "",
    observed_sha256: str | None = None,
    observed_size_bytes: int | None = None,
) -> dict[str, Any]:
    if classification not in CLASSIFICATIONS:
        raise ValueError(f"invalid classification: {classification}")
    ev = dict(DEFAULT_EVIDENCE)
    if evidence_map:
        ev.update(evidence_map)
    ev["runtime_restore_verified"] = "NOT_VERIFIED"
    record = {
        "kind": str(kind),
        "scope": str(scope),
        "stable_key": stable_key or stable_asset_key(kind, scope, asset_id),
        "project_id": str(project_id),
        "id": str(asset_id),
        "identity": dict(identity),
        "state": dict(state or {}),
        "refs": dict(refs or {}),
        "classification": classification,
        "evidence": ev,
        "observed_path": str(observed_path or ""),
    }
    if observed_sha256 is not None or observed_size_bytes is not None:
        record["observed_sha256"] = observed_sha256
        record["observed_size_bytes"] = observed_size_bytes
    return record


def relationship_record(
    *,
    relation: str,
    from_kind: str,
    from_id: str,
    to_kind: str,
    to_id: str,
    scope: str,
    via: str,
    qualifier: Any = None,
    evidence_value: str = "UNKNOWN",
    details: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    record = {
        "relation": str(relation),
        "from_kind": str(from_kind),
        "from_id": str(from_id),
        "to_kind": str(to_kind),
        "to_id": str(to_id),
        "scope": str(scope),
        "via": str(via),
        "qualifier": qualifier,
        "evidence": str(evidence_value),
        "details": dict(details or {}),
    }
    record["relationship_key"] = stable_relationship_key(record)
    return record


def finding(
    code: str,
    *,
    severity: str = "ERROR",
    project_id: str = "",
    asset_kind: str = "",
    asset_id: str = "",
    expected: str = "",
    observed: str = "",
    evidence_source: str = "",
    evidence_level: str = "recorded",
    impact: str = "",
    next_step: str = "",
    requires_authorization: bool = False,
    details: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "code": str(code),
        "severity": str(severity),
        "project_id": str(project_id),
        "asset_kind": str(asset_kind),
        "asset_id": str(asset_id),
        "expected": str(expected),
        "observed": str(observed),
        "evidence_source": str(evidence_source),
        "evidence_level": str(evidence_level),
        "impact": str(impact),
        "next_step": str(next_step),
        "requires_authorization": bool(requires_authorization),
        "details_redacted": dict(details or {}),
    }


@dataclass
class AuditResult:
    status: str
    exit_code: int
    output_dir: str
    counts: dict[str, Any] = field(default_factory=dict)
    findings_summary: dict[str, int] = field(default_factory=dict)
    manifest_path: str = ""
    message: str = ""


def status_for_exit(exit_code: int) -> str:
    return {
        EXIT_PASS: STATUS_PASS,
        EXIT_BLOCKED: STATUS_BLOCKED,
        EXIT_TOOL_ERROR: STATUS_TOOL_ERROR,
        EXIT_INCOMPLETE: STATUS_INCOMPLETE,
    }.get(exit_code, STATUS_TOOL_ERROR)


def exit_for_status(status: str) -> int:
    return {
        STATUS_PASS: EXIT_PASS,
        STATUS_BLOCKED: EXIT_BLOCKED,
        STATUS_TOOL_ERROR: EXIT_TOOL_ERROR,
        STATUS_INCOMPLETE: EXIT_INCOMPLETE,
    }.get(status, EXIT_TOOL_ERROR)


def manifest_required_files() -> Sequence[str]:
    return INVENTORY_REQUIRED_FILES
