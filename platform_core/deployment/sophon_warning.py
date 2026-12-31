"""Structured Sophon numeric-comparison warning evidence.

This path records pure numeric tolerance differences and lets the existing
conversion flow continue to its own candidate/validation Owner.  It is not a
numeric pass, formal activation, hardware acceptance or publishing approval,
and it is isolated from the historical manual-confirmation exception flow.
"""

from __future__ import annotations

import hashlib
import json
import re

WARNING_SCHEMA = "sophon-numeric-quality-warning-v1"
WARNING_SUMMARY = "数值对照有差异，转换继续"
WARNING_STATUS = "failed"
WARNING_CHECKS = ("coordinates", "scores", "thresholds", "nms")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_ABSOLUTE_PATH = re.compile(r"(?i)(?:[A-Za-z]:[\\/]|\\\\)[^\s,;]+")
_UNIX_PATH = re.compile(r"(?<!\w)/(?:[\w.\-]+/)*[\w.\-]+")


def canonical_json(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False)


def digest(value) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def _safe_text(value, limit=512):
    text = str(value if value is not None else "")
    text = _ABSOLUTE_PATH.sub("[路径已隐藏]", text)
    text = _UNIX_PATH.sub("[路径已隐藏]", text)
    return text[:limit]


def _safe_record(record, *, limit=512):
    if not isinstance(record, dict):
        return None
    name = record.get("name")
    if not isinstance(name, str) or not name:
        return None
    safe = {"name": _safe_text(name.rsplit("/", 1)[-1].rsplit("\\", 1)[-1], 240)}
    if isinstance(record.get("sha256"), str) and _SHA256.fullmatch(record["sha256"]):
        safe["sha256"] = record["sha256"]
    if type(record.get("size_bytes")) is int and record["size_bytes"] >= 0:
        safe["size_bytes"] = record["size_bytes"]
    return safe


def _safe_scalar(value):
    if value is None or type(value) in (bool, int, float):
        if type(value) is float and not (-float("inf") < value < float("inf")):
            return None
        return value
    if isinstance(value, str):
        return _safe_text(value)
    if isinstance(value, list):
        return [_safe_scalar(item) for item in value[:32]]
    if isinstance(value, dict):
        return {str(key)[:80]: _safe_scalar(item) for key, item in list(value.items())[:64]}
    return _safe_text(value)


def _safe_details(value):
    if not isinstance(value, dict):
        return {}
    safe = {}
    for key, item in value.items():
        if not isinstance(key, str):
            continue
        safe[key] = _safe_scalar(item)
    return safe


def _difference(entry):
    if not isinstance(entry, dict):
        return None
    details = _safe_details(entry.get("details"))
    checks = entry.get("checks") if isinstance(entry.get("checks"), dict) else {}
    actual = entry.get("actual", details.get("max_abs_error", details.get("mean_abs_error")))
    threshold = entry.get("reference_threshold", details.get("budget"))
    return {
        "schema": str(entry.get("schema") or "sophon-numeric-difference-v1"),
        "category": "numeric_tolerance",
        "status": "failed",
        "metric": _safe_text(entry.get("metric") or "numeric_tolerance", 120),
        "message": _safe_text(entry.get("message") or "", 800),
        "stage": _safe_text(entry.get("stage") or "", 160),
        "sample_id": _safe_text(entry.get("sample_id") or "", 120),
        "output_name": _safe_text(entry.get("output_name") or "", 160),
        "verification": _safe_text(entry.get("verification") or "", 120),
        "actual": _safe_scalar(actual),
        "reference_threshold": _safe_scalar(threshold),
        "details": details,
        "checks": {str(key): str(val) for key, val in checks.items()
                   if isinstance(key, str) and isinstance(val, str)},
        "input": _safe_record(entry.get("input")),
        "output": _safe_record(entry.get("output")),
    }


def _sample_row(sample):
    if not isinstance(sample, dict):
        return None
    failed = False
    checks = {}
    for verification in ("source_vs_top", "source_vs_sdk_reference", "sdk_reference_vs_top"):
        metrics = sample.get(verification)
        if not isinstance(metrics, dict):
            continue
        if metrics.get("differences"):
            failed = True
        for name, item in (metrics.get("checks") or {}).items():
            if isinstance(item, dict):
                status = str(item.get("status") or "not_run")
                if checks.get(name) != "failed":
                    checks[name] = status
    return {
        "id": _safe_text(sample.get("id") or "", 120),
        "status": "failed" if failed else "passed",
        "checks": checks,
    }


def _unexecuted_checks(differences, sample_rows):
    names = []
    for item in differences:
        details = item.get("details") or {}
        if details.get("thresholds_checked") is False and "thresholds" not in names:
            names.append("thresholds")
        if details.get("nms_checked") is False and "nms" not in names:
            names.append("nms")
    for sample in sample_rows:
        for name, status in (sample.get("checks") or {}).items():
            if status == "not_run" and name not in names:
                names.append(name)
    return names


def build_numeric_warning(*, differences, samples, official, contract=None,
                          source_identity=None, attempt=0,
                          checkpoint_identity_sha256="",
                          unfinished_verifications=None) -> dict:
    safe_differences = []
    for item in differences or []:
        safe = _difference(item)
        if safe is not None:
            safe_differences.append(safe)
    if not safe_differences:
        raise ValueError("数值质量告警至少需要一条结构化差异")
    sample_rows = []
    for sample in samples or []:
        safe = _sample_row(sample)
        if safe is not None:
            sample_rows.append(safe)
    official = official if isinstance(official, dict) else {}
    identity = source_identity if isinstance(source_identity, dict) else {}
    warning = {
        "schema": WARNING_SCHEMA,
        "status": WARNING_STATUS,
        "summary": WARNING_SUMMARY,
        "conversion_continues": True,
        "numeric_verification": "failed",
        "hardware_verified": False,
        "formal_activation_eligible": False,
        "official": {
            "transform_status": _safe_text(official.get("transform_status") or "FAILED", 40),
            "exit_code": _safe_scalar(official.get("exit_code")),
            "tolerance": _safe_text(official.get("tolerance") or "0.99,0.99", 80),
            "failed_tensors": [_safe_text(item, 160) for item in
                               (official.get("failed_tensors") or [])[:16]],
            "original_compared": _safe_scalar(official.get("original_compared")),
        },
        "sdk_version": _safe_text(official.get("sdk_version") or "", 160),
        "attempt": int(attempt or 0),
        "source_identity": {
            key: _safe_scalar(identity.get(key))
            for key in ("job_id", "project_id", "algorithm_id", "version_id",
                        "artifact_id", "source_sha256")
            if identity.get(key) not in (None, "")
        },
        "checkpoint_identity_sha256": (
            checkpoint_identity_sha256
            if isinstance(checkpoint_identity_sha256, str)
            and _SHA256.fullmatch(checkpoint_identity_sha256) else ""
        ),
        "contract_sha256": digest(contract) if contract is not None else "",
        "differences": safe_differences,
        "unexecuted_checks": _unexecuted_checks(safe_differences, sample_rows),
        "unfinished_verifications": [
            _safe_text(item, 160) for item in (unfinished_verifications or [])[:16]
        ],
        "samples": sample_rows,
    }
    return warning


def public_warning(value):
    """Bounded read-only projection safe for list/detail API and both UIs."""
    if not isinstance(value, dict) or value.get("schema") != WARNING_SCHEMA:
        return None
    safe_differences = []
    for item in (value.get("differences") or [])[:32]:
        safe = _difference(item)
        if safe is not None:
            safe_differences.append(safe)
    if not safe_differences:
        return None
    samples = []
    for sample in (value.get("samples") or [])[:32]:
        row = _sample_row(sample)
        if row is not None:
            samples.append(row)
    official = value.get("official") if isinstance(value.get("official"), dict) else {}
    identity = value.get("source_identity") if isinstance(value.get("source_identity"), dict) else {}
    checkpoint = value.get("checkpoint_identity_sha256")
    return {
        "schema": WARNING_SCHEMA,
        "status": WARNING_STATUS,
        "summary": WARNING_SUMMARY,
        "conversion_continues": True,
        "numeric_verification": "failed",
        "hardware_verified": False,
        "formal_activation_eligible": False,
        "official": {
            "transform_status": _safe_text(official.get("transform_status") or "FAILED", 40),
            "exit_code": _safe_scalar(official.get("exit_code")),
            "tolerance": _safe_text(official.get("tolerance") or "0.99,0.99", 80),
            "failed_tensors": [_safe_text(item, 160) for item in
                               (official.get("failed_tensors") or [])[:16]],
            "original_compared": _safe_scalar(official.get("original_compared")),
        },
        "sdk_version": _safe_text(value.get("sdk_version") or "", 160),
        "attempt": int(value.get("attempt") or 0),
        "source_identity": {
            key: _safe_scalar(identity.get(key))
            for key in ("job_id", "project_id", "algorithm_id", "version_id",
                        "artifact_id", "source_sha256")
            if identity.get(key) not in (None, "")
        },
        "checkpoint_identity_sha256": (
            checkpoint if isinstance(checkpoint, str) and _SHA256.fullmatch(checkpoint) else ""
        ),
        "contract_sha256": (
            value.get("contract_sha256")
            if isinstance(value.get("contract_sha256"), str)
            and _SHA256.fullmatch(value.get("contract_sha256")) else ""
        ),
        "differences": safe_differences,
        "unexecuted_checks": [str(item) for item in (value.get("unexecuted_checks") or [])[:8]],
        "unfinished_verifications": [
            _safe_text(item, 160) for item in (value.get("unfinished_verifications") or [])[:16]
        ],
        "samples": samples,
    }
