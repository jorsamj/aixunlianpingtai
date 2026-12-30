"""Bounded human-confirmed continuation for pure Sophon quality failures.

The original failed job, its metrics and terminal state remain immutable.  A
confirmation authorises a *new* conversion attempt to reuse a formally bound
ONNX checkpoint and continue past the exact same quality exception only.  It
is never a numeric pass, formal activation or hardware acceptance.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

EXCEPTION_SCHEMA = "sophon-quality-exception-v1"
CONTINUATION_SCHEMA = "sophon-quality-continuation-v1"
DECISION_SCHEMA = "sophon-quality-decision-v1"
ACTION = "continue_compile"
CONTINUATION_ERROR_CODE = "SOPHON_QUALITY_EXCEPTION_CANDIDATE"
CONTINUATION_ERROR_MESSAGE = "已按人工确认继续编译候选，原质量异常保留，候选尚未验证通过"
CONTINUATION_SOLUTION = (
    "原失败任务、指标和阈值保持不变；人工确认仅授权继续编译候选，"
    "不代表数值通过、正式启用、硬件验收或外发资格。"
)

_DIGEST = re.compile(r"^[0-9a-f]{64}$")
_CORE_FIELDS = (
    "schema", "category", "action_scope", "stage", "sample_id", "output_name",
    "metric", "details", "failed_tensor", "official_transform_status",
    "official_tolerance", "sdk_version", "contract_sha256",
    "checkpoint_identity_sha256", "identity", "input", "output",
)
# These records name generated archives/artifacts.  Their ZIP/MLIR container
# bytes can differ between identical reruns (for example numpy/zip timestamps)
# while the semantic inputs, outputs, contract and source bytes are unchanged.
# The original failure_digest still binds all of them immutably.  Continuation
# matching compares the stable failure semantics plus file names, never the
# volatile container hashes; numeric details remain exact (no approximate match).
_GENERATED_FILE_IDENTITY_KEYS = frozenset({
    "original_input", "sdk_input", "sdk_onnx_reference", "top_output",
    "mlir", "weights", "report", "sample_input", "sample_output",
})
_MATCH_FIELDS = tuple(key for key in _CORE_FIELDS if key not in {"identity", "input", "output"})


def canonical_json(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False)


def digest(value) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def is_digest(value) -> bool:
    return isinstance(value, str) and _DIGEST.fullmatch(value) is not None


def _core(record):
    return {key: record.get(key) for key in _CORE_FIELDS}


def build_exception(*, category, stage, sample_id, output_name, metric, details,
                    original_error_code, original_message, original_job_id, attempt,
                    checkpoint_identity, identity, sdk_version, contract,
                    failed_tensor="", official_transform_status="FAILED",
                    official_tolerance="0.99,0.99", input_record=None, output_record=None):
    checkpoint_identity = checkpoint_identity if isinstance(checkpoint_identity, dict) else {}
    record = {
        "schema": EXCEPTION_SCHEMA,
        "category": category,
        "action_scope": ACTION,
        "stage": stage,
        "sample_id": sample_id or "",
        "output_name": output_name or "",
        "metric": metric or "",
        "details": dict(details or {}),
        "failed_tensor": failed_tensor or "",
        "official_transform_status": official_transform_status,
        "official_tolerance": official_tolerance,
        "sdk_version": str(sdk_version or ""),
        "contract_sha256": digest(contract) if contract is not None else "",
        "checkpoint_identity_sha256": digest(checkpoint_identity) if checkpoint_identity else "",
        "identity": dict(identity or {}),
        "input": dict(input_record) if isinstance(input_record, dict) else None,
        "output": dict(output_record) if isinstance(output_record, dict) else None,
        "original_error_code": str(original_error_code or ""),
        "original_message": str(original_message or ""),
        "original_job_id": str(original_job_id or ""),
        "attempt": int(attempt or 0),
        "preserved_failure": True,
        "hardware_verified": False,
        "formal_activation_eligible": False,
    }
    record["failure_digest"] = digest(_core(record))
    return record


def validate_exception(record) -> dict:
    if not isinstance(record, dict) or record.get("schema") != EXCEPTION_SCHEMA:
        raise ValueError("质量异常证据格式无效")
    if record.get("category") != "numeric_tolerance" or record.get("action_scope") != ACTION:
        raise ValueError("只有纯质量对照数值容差异常可以人工确认续转")
    if record.get("preserved_failure") is not True:
        raise ValueError("质量异常未保留原失败标记")
    if not record.get("metric") or not isinstance(record.get("details"), dict):
        raise ValueError("质量异常缺少指标或明细")
    if not is_digest(record.get("failure_digest")):
        raise ValueError("质量异常摘要无效")
    expected = digest(_core(record))
    if record["failure_digest"] != expected:
        raise ValueError("质量异常证据摘要与内容不一致")
    if not record.get("original_job_id") or int(record.get("attempt") or 0) < 1:
        raise ValueError("质量异常缺少原任务或尝试身份")
    if not is_digest(record.get("checkpoint_identity_sha256")) or not isinstance(record.get("identity"), dict):
        raise ValueError("质量异常缺少检查点或文件身份")
    return record


def decision_id(project_id: str, original_job_id: str, attempt: int,
                failure_digest: str, checkpoint_sha256: str) -> str:
    if not project_id or not original_job_id or int(attempt or 0) < 1:
        raise ValueError("人工确认缺少项目、原任务或尝试身份")
    if not is_digest(failure_digest) or not is_digest(checkpoint_sha256):
        raise ValueError("人工确认缺少有效的异常或检查点摘要")
    return digest({
        "schema": DECISION_SCHEMA, "project_id": str(project_id),
        "original_job_id": str(original_job_id), "attempt": int(attempt),
        "failure_digest": failure_digest, "checkpoint_sha256": checkpoint_sha256,
        "action": ACTION,
    })


def build_continuation(*, project_id, original_job_id, attempt, failure_digest,
                       checkpoint_sha256, exception) -> dict:
    validate_exception(exception)
    if exception["failure_digest"] != failure_digest:
        raise ValueError("质量异常摘要不匹配")
    return {
        "schema": CONTINUATION_SCHEMA,
        "action": ACTION,
        "decision_id": decision_id(project_id, original_job_id, attempt,
                                   failure_digest, checkpoint_sha256),
        "original_job_id": str(original_job_id),
        "original_attempt": int(attempt),
        "failure_digest": failure_digest,
        "checkpoint_sha256": checkpoint_sha256,
        "checkpoint_identity_sha256": exception["checkpoint_identity_sha256"],
        "exception": exception,
        "acknowledged": True,
    }


def validate_continuation(value) -> dict:
    if not isinstance(value, dict) or value.get("schema") != CONTINUATION_SCHEMA:
        raise ValueError("人工确认续转合同格式无效")
    if value.get("action") != ACTION or value.get("acknowledged") is not True:
        raise ValueError("人工确认动作或风险确认标记无效")
    exception = validate_exception(value.get("exception"))
    if (value.get("failure_digest") != exception["failure_digest"]
            or value.get("original_job_id") != exception["original_job_id"]
            or int(value.get("original_attempt") or 0) != int(exception["attempt"])
            or value.get("checkpoint_identity_sha256") != exception["checkpoint_identity_sha256"]
            or not is_digest(value.get("checkpoint_sha256")) or not is_digest(value.get("decision_id"))):
        raise ValueError("人工确认与原失败证据或检查点身份不一致")
    return value


def matching_identity(record) -> dict:
    """Normalize only generated-file container records to their stable names."""
    identity = record.get("identity") if isinstance(record.get("identity"), dict) else {}
    normalized = {}
    for key, value in identity.items():
        if key in _GENERATED_FILE_IDENTITY_KEYS:
            normalized[key] = {"name": value.get("name") if isinstance(value, dict) else None}
        else:
            normalized[key] = value
    for key in ("input", "output"):
        value = record.get(key)
        if isinstance(value, dict):
            normalized[f"{key}_name"] = value.get("name")
    return normalized


def match_digest(record) -> str:
    """Digest the exact stable failure contract used for continuation matching.

    Unlike ``failure_digest`` (which remains immutable evidence identity), this
    excludes only generated archive byte hashes.  Source ONNX/tools, stage,
    sample, output, metric, numeric details, SDK, contract and checkpoint
    identity remain exact; any changed value fails closed.
    """
    value = {key: record.get(key) for key in _MATCH_FIELDS}
    value["identity"] = matching_identity(record)
    return digest(value)


def continuation_matches(continuation, exception, checkpoint_identity) -> bool:
    """True only for the same acknowledged failure on the same checkpoint contract."""
    try:
        continuation = validate_continuation(continuation)
        exception = validate_exception(exception)
    except ValueError:
        return False
    if not isinstance(checkpoint_identity, dict) or not checkpoint_identity:
        return False
    return (
        match_digest(continuation["exception"]) == match_digest(exception)
        and continuation["checkpoint_identity_sha256"] == exception["checkpoint_identity_sha256"]
        == digest(checkpoint_identity)
    )


def decision_dir(job_dir: Path) -> Path:
    return Path(job_dir) / "quality-continuations"


def decision_path(job_dir: Path, value: str) -> Path:
    if not is_digest(value):
        raise ValueError("决策 ID 无效")
    directory = decision_dir(job_dir)
    return directory / f"{value}.json"


def decision_lock_path(job_dir: Path, value: str) -> Path:
    if not is_digest(value):
        raise ValueError("决策 ID 无效")
    return decision_dir(job_dir) / f"{value}.lock"


def read_decision(job_dir: Path, value: str) -> dict | None:
    path = decision_path(job_dir, value)
    if not path.is_file() or path.is_symlink() or path.stat().st_size > 2_097_152:
        return None
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if (not isinstance(record, dict) or record.get("schema") != DECISION_SCHEMA
            or record.get("decision_id") != value or record.get("action") != ACTION):
        return None
    return record


def write_decision(job_dir: Path, value: str, record: dict) -> None:
    path = decision_path(job_dir, value)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        raise ValueError("决策记录不能是符号链接")
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        temporary.write_text(canonical_json(record), encoding="utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def validate_confirmation_payload(confirmation, *, original_job_id, attempt,
                                  failure_digest, checkpoint_sha256) -> dict:
    if not isinstance(confirmation, dict) or confirmation.get("schema") != CONTINUATION_SCHEMA:
        raise ValueError("人工确认请求格式无效")
    if confirmation.get("action") != ACTION or confirmation.get("acknowledged") is not True:
        raise ValueError("必须明确确认仅继续编译候选的风险范围")
    if (confirmation.get("original_job_id") != original_job_id
            or int(confirmation.get("attempt") or 0) != int(attempt)
            or confirmation.get("failure_digest") != failure_digest
            or confirmation.get("checkpoint_sha256") != checkpoint_sha256):
        raise ValueError("人工确认与当前原任务失败证据或检查点身份不一致")
    return confirmation
