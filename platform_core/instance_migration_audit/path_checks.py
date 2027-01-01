"""Path classification and read-only mapping preview (no writes to source)."""
from __future__ import annotations

import ntpath
import posixpath
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Mapping

from .contracts import finding
from .io import AuditError, read_json_if_exists, redact_value

_URL_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")
_WIN_DRIVE_RE = re.compile(r"^[A-Za-z]:[\\/]")
_CONTAINER_HINTS = ("/proc/", "/sys/", "/dev/", "/var/run/", "/run/", "/app/", "/workspace/", "/mnt/")


def classify_path(value: Any, *, source_os: str = "auto") -> dict[str, Any]:
    text = str(value or "").strip()
    if not text:
        return {"kind": "empty", "value": ""}
    if _URL_RE.match(text):
        scheme = text.split("://", 1)[0].lower()
        return {"kind": "url", "scheme": scheme, "value": text}
    if text.startswith("\\\\") or (text.startswith("//") and re.match(r"^//[^/]+/[^/]+", text)):
        return {"kind": "unc", "value": text, "namespace": "windows_network"}
    if _WIN_DRIVE_RE.match(text):
        return {"kind": "windows_absolute", "value": text, "drive": text[:2].upper()}
    if text.startswith("/"):
        container = any(text.startswith(prefix) or text == prefix.rstrip("/") for prefix in _CONTAINER_HINTS)
        return {"kind": "posix_absolute", "value": text, "container_hint": container}
    windows = PureWindowsPath(text)
    posix = PurePosixPath(text.replace("\\", "/"))
    if windows.drive or windows.root or posix.is_absolute() or ".." in posix.parts or ".." in windows.parts:
        return {"kind": "unsafe_relative", "value": text}
    return {"kind": "relative", "value": text}


def path_matches_source(value: str, kind: str, source_os: str) -> bool:
    if kind == "windows_absolute":
        return source_os in {"windows", "auto", "mixed"} and bool(_WIN_DRIVE_RE.match(value))
    if kind == "posix_absolute":
        return source_os in {"linux", "posix", "darwin", "auto", "mixed"} and value.startswith("/")
    return kind in {"relative", "url", "unc"}


def load_mapping_file(path: str | Path) -> dict[str, Any]:
    file_path = Path(path)
    if not file_path.is_file():
        raise AuditError("MAPPING_FILE_MISSING", "路径映射文件不存在")
    import json
    try:
        value = json.loads(file_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise AuditError("MAPPING_FILE_INVALID", "路径映射文件不是有效 JSON", details={"error": redact_value(str(error))}) from error
    if not isinstance(value, dict) or value.get("version") != 1:
        raise AuditError("MAPPING_FORMAT_UNSUPPORTED", "路径映射格式版本不支持")
    source_os = str(value.get("source_os") or "auto").lower()
    target_os = str(value.get("target_os") or "auto").lower()
    if source_os not in {"auto", "linux", "windows", "posix", "darwin", "mixed"}:
        raise AuditError("MAPPING_SOURCE_OS_INVALID", "source_os 无效")
    if target_os not in {"auto", "linux", "windows", "posix", "darwin", "mixed"}:
        raise AuditError("MAPPING_TARGET_OS_INVALID", "target_os 无效")
    rules = value.get("rules")
    if not isinstance(rules, list):
        raise AuditError("MAPPING_RULES_INVALID", "rules 必须是列表")
    normalized = []
    for index, row in enumerate(rules):
        if not isinstance(row, dict):
            raise AuditError("MAPPING_RULE_INVALID", "映射规则必须是对象", details={"index": index})
        source = str(row.get("from") or "").strip()
        target = str(row.get("to") or "").strip()
        if not source or not target:
            raise AuditError("MAPPING_RULE_INVALID", "映射规则缺少 from/to", details={"index": index})
        kind = str(row.get("kind") or "directory")
        if _URL_RE.match(source) or _URL_RE.match(target):
            raise AuditError("MAPPING_URL_NOT_SUPPORTED", "路径映射不接受 URL", details={"index": index})
        normalized.append({"from": source, "to": target, "kind": kind, "index": index})
    return {"version": 1, "source_os": source_os, "target_os": target_os, "rules": normalized}


def _strip_trailing(path: str, source_os: str) -> str:
    normalized = path.replace("\\", "/") if source_os == "windows" else path
    return normalized.rstrip("/") if normalized != "/" else "/"


def _is_abs_for(value: str, source_os: str) -> str:
    if _WIN_DRIVE_RE.match(value):
        return "windows_absolute"
    if value.startswith("\\\\") or value.startswith("//"):
        return "unc"
    if value.startswith("/"):
        return "posix_absolute"
    return "relative"


def validate_mapping_rules(mapping: Mapping[str, Any]) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    rules = list(mapping.get("rules") or [])
    source_os = str(mapping.get("source_os") or "auto")
    target_os = str(mapping.get("target_os") or "auto")
    seen_targets: dict[str, str] = {}
    for rule in rules:
        source, target = str(rule["from"]), str(rule["to"])
        source_kind = classify_path(source, source_os=source_os)["kind"]
        if source_kind not in {"windows_absolute", "posix_absolute", "unc", "relative"}:
            findings.append(finding(
                "PATH_MAPPING_INVALID_SOURCE", severity="ERROR",
                expected="absolute or portable relative source root", observed=source_kind,
                evidence_source="mapping.rules", details={"index": rule.get("index"), "from": source},
            ))
        if ".." in PurePosixPath(target.replace("\\", "/")).parts:
            findings.append(finding(
                "PATH_MAPPING_ESCAPE", severity="BLOCKER",
                expected="target without parent traversal", observed=target,
                evidence_source="mapping.rules", details={"index": rule.get("index")},
            ))
        key = target.lower() if target_os == "windows" else target
        if key in seen_targets and seen_targets[key] != source:
            findings.append(finding(
                "PATH_MAPPING_TARGET_CONFLICT", severity="BLOCKER",
                expected="unique target per source", observed=target,
                evidence_source="mapping.rules",
                details={"sources": [seen_targets[key], source], "target": target},
            ))
        seen_targets[key] = source
    normalized = [(str(rule["from"]).rstrip("/\\") or "/", str(rule["to"]).rstrip("/\\") or "/", rule.get("index")) for rule in rules]
    for i, (left_from, left_to, left_index) in enumerate(normalized):
        for right_from, right_to, right_index in normalized[i + 1:]:
            if left_to == right_to:
                continue
            if left_from.startswith(right_from + "/") or right_from.startswith(left_from + "/"):
                findings.append(finding(
                    "PATH_MAPPING_PREFIX_OVERLAP", severity="WARN",
                    expected="deterministic longest prefix",
                    observed="overlapping prefixes",
                    evidence_source="mapping.rules",
                    details={"left": left_from, "right": right_from, "left_index": left_index, "right_index": right_index},
                ))
            if left_from == right_from and left_to != right_to:
                findings.append(finding(
                    "PATH_MAPPING_SOURCE_CONFLICT", severity="BLOCKER",
                    expected="one target per source", observed=left_from,
                    evidence_source="mapping.rules",
                    details={"targets": [left_to, right_to]},
                ))
    if source_os == "linux" and target_os == "windows":
        findings.append(finding(
            "PATH_MAPPING_OS_CASE_CHANGE", severity="WARN",
            expected="case-sensitive source to case-insensitive target review",
            observed="linux -> windows", evidence_source="mapping.rules",
        ))
    return findings


def preview_path(
    value: Any,
    mapping: Mapping[str, Any],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Compute a candidate target path; never touches the filesystem."""
    classification = classify_path(value, source_os=str(mapping.get("source_os") or "auto"))
    source_os = str(mapping.get("source_os") or "auto")
    target_os = str(mapping.get("target_os") or "auto")
    source_text = classification.get("value", "")
    kind = classification["kind"]
    result: dict[str, Any] = {"source": source_text, "source_kind": kind, "target": None, "mapping_index": None, "status": "NOT_MAPPED"}
    findings: list[dict[str, Any]] = []
    if kind == "empty":
        result["status"] = "EMPTY"
        return result, findings
    if kind in {"url", "unc"}:
        result["status"] = "EXTERNAL_REFERENCE"
        findings.append(finding(
            "PATH_EXTERNAL_REFERENCE", severity="UNKNOWN",
            expected="local mapped path or explicit external dependency",
            observed=kind, evidence_source="path-check",
            details={"value": redact_value(source_text), "mapping": redact_value(mapping)},
        ))
        return result, findings
    if kind == "unsafe_relative":
        result["status"] = "ILLEGAL_RELATIVE"
        findings.append(finding(
            "PATH_ILLEGAL_RELATIVE", severity="BLOCKER",
            expected="safe relative path", observed=source_text,
            evidence_source="path-check",
        ))
        return result, findings
    source_norm = _strip_trailing(source_text.replace("\\", "/") if kind == "relative" else source_text, "windows" if kind == "windows_absolute" else "linux")
    matches = []
    for rule in mapping.get("rules") or []:
        rule_from = str(rule["from"])
        rule_kind = classify_path(rule_from, source_os=source_os)["kind"]
        if kind == "relative" and rule_kind != "relative":
            continue
        if kind != "relative" and rule_kind == "relative":
            continue
        base = _strip_trailing(rule_from.replace("\\", "/") if rule_kind == "relative" else rule_from, "windows" if _WIN_DRIVE_RE.match(rule_from) else "linux")
        if kind == "windows_absolute":
            equal = source_norm.lower() == base.lower()
            prefix = source_norm.lower().startswith(base.lower() + "/")
        else:
            equal = source_norm == base
            prefix = source_norm.startswith(base.rstrip("/") + "/") if base != "/" else True
        if equal or prefix:
            matches.append((len(base), rule))
    if not matches:
        if kind == "relative":
            result["target"] = source_text.replace("\\", "/") if target_os in {"linux", "posix"} else source_text
            result["status"] = "PORTABLE_RELATIVE"
            return result, findings
        result["status"] = "UNMAPPED_ABSOLUTE"
        findings.append(finding(
            "PATH_UNMAPPED_ABSOLUTE", severity="UNKNOWN",
            expected="explicit mapping or external dependency declaration",
            observed=source_text, evidence_source="path-check",
            details={"source_kind": kind},
        ))
        return result, findings
    matches.sort(key=lambda item: (-item[0], int(item[1].get("index") or 0)))
    longest = matches[0][0]
    top = [rule for length, rule in matches if length == longest]
    targets = {str(rule["to"]) for rule in top}
    if len(targets) > 1:
        result["status"] = "CONFLICT"
        findings.append(finding(
            "PATH_MAPPING_CONFLICT", severity="BLOCKER",
            expected="unique mapping", observed="conflicting same-length rules",
            evidence_source="path-check", details={"source": source_text, "targets": sorted(targets)},
        ))
        return result, findings
    rule = top[0]
    rule_from = str(rule["from"])
    rule_kind = classify_path(rule_from, source_os=source_os)["kind"]
    base = _strip_trailing(rule_from.replace("\\", "/") if rule_kind == "relative" else rule_from, "windows" if _WIN_DRIVE_RE.match(rule_from) else "linux")
    suffix = source_norm[len(base):].lstrip("/")
    target_base = str(rule["to"]).rstrip("/\\")
    if not suffix:
        target = target_base
    else:
        separator = "\\" if _WIN_DRIVE_RE.match(target_base) or target_os == "windows" else "/"
        target = target_base + separator + suffix
    result["target"] = target
    result["mapping_index"] = rule.get("index")
    result["status"] = "MAPPED"
    return result, findings
