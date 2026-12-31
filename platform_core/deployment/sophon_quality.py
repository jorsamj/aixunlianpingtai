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
CONTENT_IDENTITY_SCHEMA = "sophon-evidence-content-v1"
_CORE_FIELDS = (
    "schema", "category", "action_scope", "stage", "sample_id", "output_name",
    "metric", "details", "failed_tensor", "official_transform_status",
    "official_tolerance", "sdk_version", "contract_sha256",
    "checkpoint_identity_sha256", "identity", "input", "output",
)
# Generated evidence files are normalized by actual bound tensor/file content,
# never by only their filename, timestamped archive bytes or a few metrics.
# The original failure_digest still binds every raw record immutably.
_GENERATED_FILE_IDENTITY_KEYS = frozenset({
    "original_input", "sdk_input", "sdk_onnx_reference", "top_output",
    "mlir", "weights", "report", "sample_input", "sample_output",
})
_NPZ_SLOTS = frozenset({
    "original_input", "sdk_input", "sdk_onnx_reference", "top_output",
    "weights", "sample_input", "sample_output", "input", "output",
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


def _safe_evidence_name(name) -> bool:
    return (isinstance(name, str) and bool(name) and name not in {".", ".."}
            and Path(name).name == name and "\\" not in name and "/" not in name
            and "\x00" not in name)


def _file_sha256(path: Path) -> str:
    digest_value = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest_value.update(chunk)
    return digest_value.hexdigest()


def _npz_content_digest(path: Path) -> tuple[str, int]:
    """Bind tensor keys, shapes, dtypes and actual bytes, excluding ZIP metadata."""
    import numpy as np

    with np.load(path, allow_pickle=False) as archive:
        keys = sorted(archive.files)
        if not keys:
            raise ValueError("NPZ 归档没有张量")
        digest_value = hashlib.sha256()
        for key in keys:
            if not isinstance(key, str) or not key:
                raise ValueError("NPZ 张量键无效")
            value = archive[key]
            if not isinstance(value, np.ndarray) or value.dtype.hasobject:
                raise ValueError(f"NPZ 张量不可安全规范化：{key}")
            metadata = canonical_json({
                "key": key, "shape": list(value.shape), "dtype": value.dtype.str,
            }).encode("utf-8")
            payload = value.tobytes(order="C")
            digest_value.update(len(metadata).to_bytes(8, "big"))
            digest_value.update(metadata)
            digest_value.update(len(payload).to_bytes(8, "big"))
            digest_value.update(payload)
        return digest_value.hexdigest(), len(keys)


def _evidence_slot_records(record) -> dict:
    identity = record.get("identity") if isinstance(record.get("identity"), dict) else {}
    slots = {}
    for key in _GENERATED_FILE_IDENTITY_KEYS:
        value = identity.get(key)
        if isinstance(value, dict) and value.get("name"):
            slots[key] = value
    for key in ("input", "output"):
        value = record.get(key)
        if isinstance(value, dict) and value.get("name"):
            slots[key] = value
    return slots


def evidence_content_identity(record, evidence_root) -> dict:
    """Derive verifiable content identities for generated evidence files.

    NPZ files are normalized by sorted tensor key, Shape, dtype and exact bytes;
    MLIR, report and non-NPZ files require exact bound bytes.  Any missing file,
    raw-record mismatch or unsupported tensor is explicitly unverified so the
    caller rejects the continuation instead of treating names/metrics as proof.
    """
    root = Path(evidence_root).resolve()
    files = {}
    for slot, raw_record in sorted(_evidence_slot_records(record).items()):
        name = str(raw_record.get("name") or "")
        descriptor = {"name": name, "verified": False}
        try:
            if not _safe_evidence_name(name):
                raise ValueError("证据文件名不安全")
            path = root / name
            if path.is_symlink() or not path.is_file():
                raise ValueError("证据文件缺失或不是普通文件")
            actual_sha = _file_sha256(path)
            if raw_record.get("sha256") != actual_sha:
                raise ValueError("证据文件原始摘要与原记录不一致")
            actual_size = path.stat().st_size
            if "size_bytes" in raw_record and (
                    type(raw_record.get("size_bytes")) is not int
                    or raw_record["size_bytes"] != actual_size):
                raise ValueError("证据文件大小与原记录不一致")
            if slot in _NPZ_SLOTS or name.lower().endswith(".npz"):
                content_sha, tensor_count = _npz_content_digest(path)
                descriptor = {
                    "name": name, "kind": "npz", "verified": True,
                    "content_sha256": content_sha, "tensor_count": tensor_count,
                }
            else:
                descriptor = {
                    "name": name, "kind": "raw", "verified": True,
                    "sha256": actual_sha, "size_bytes": actual_size,
                }
        except Exception as error:  # noqa: BLE001 - unverifiable evidence stays fail-closed
            descriptor.update(kind="unverified",
                              reason=f"{type(error).__name__}: {error}"[:300])
        files[slot] = descriptor
    return {"schema": CONTENT_IDENTITY_SCHEMA, "files": files,
            "verified": bool(files) and all(item["verified"] for item in files.values())}


def _content_identity_verified(value) -> bool:
    return (isinstance(value, dict) and value.get("schema") == CONTENT_IDENTITY_SCHEMA
            and isinstance(value.get("files"), dict) and value.get("verified") is True
            and bool(value["files"])
            and all(isinstance(item, dict) and item.get("verified") is True
                    for item in value["files"].values()))


def content_identity_problem(record) -> dict | None:
    """Cheap structural check of stored content proof (no file reads)."""
    content = record.get("content_identity")
    if (not isinstance(content, dict) or content.get("schema") != CONTENT_IDENTITY_SCHEMA
            or not isinstance(content.get("files"), dict)):
        return {
            "code": "quality_evidence_unverified",
            "slots": [],
            "reason": "原失败记录缺少可核验的内容证据，请重新核验原失败证据",
        }
    slots = _evidence_slot_records(record)
    files = content["files"]
    bad = set()
    if content.get("verified") is not True:
        bad.update(slots or {"content_identity"})
    if not slots:
        bad.add("evidence")
    if set(files) != set(slots):
        bad.update(set(slots) - set(files))
        bad.update(set(files) - set(slots))
    for slot, raw_record in slots.items():
        if not isinstance(raw_record, dict):
            bad.add(slot)
            continue
        name = raw_record.get("name")
        descriptor = files.get(slot)
        if (not _safe_evidence_name(name) or not is_digest(raw_record.get("sha256"))
                or type(raw_record.get("size_bytes")) is not int
                or raw_record.get("size_bytes") <= 0):
            bad.add(slot)
            continue
        if not isinstance(descriptor, dict) or descriptor.get("verified") is not True:
            bad.add(slot)
            continue
        if descriptor.get("name") != name:
            bad.add(slot)
            continue
        if slot in _NPZ_SLOTS or str(name).lower().endswith(".npz"):
            if (descriptor.get("kind") != "npz"
                    or not is_digest(descriptor.get("content_sha256"))
                    or type(descriptor.get("tensor_count")) is not int
                    or descriptor.get("tensor_count") < 1):
                bad.add(slot)
        else:
            if (descriptor.get("kind") != "raw"
                    or descriptor.get("sha256") != raw_record.get("sha256")
                    or descriptor.get("size_bytes") != raw_record.get("size_bytes")):
                bad.add(slot)
    if bad:
        slots_text = "、".join(sorted(bad))
        return {
            "code": "quality_evidence_unverified",
            "slots": sorted(bad),
            "reason": f"原失败证据内容未验证或缺失（{slots_text}），请重新核验原失败证据",
        }
    return None


def evidence_metadata_problem(record, evidence_root) -> dict | None:
    """Cheap list/detail hint check: stored proof + stat/size only.

    Large NPZ files are never opened, decompressed or hashed here; full content
    verification happens at first-confirmation submission.
    """
    issue = content_identity_problem(record)
    if issue is not None:
        return issue
    root = Path(evidence_root).resolve()
    slots = _evidence_slot_records(record)
    unavailable = set()
    for slot, raw_record in slots.items():
        try:
            name = str(raw_record.get("name") or "")
            if not _safe_evidence_name(name):
                raise ValueError("unsafe")
            path = root / name
            if path.is_symlink() or not path.is_file():
                raise ValueError("missing")
            info = path.stat()
            if info.st_size <= 0 or info.st_size != raw_record.get("size_bytes"):
                raise ValueError("size")
            if not os.access(path, os.R_OK):
                raise ValueError("unreadable")
        except (OSError, ValueError):
            unavailable.add(slot)
    if unavailable:
        slots_text = "、".join(sorted(unavailable))
        return {
            "code": "quality_evidence_unavailable",
            "slots": sorted(unavailable),
            "reason": f"原失败证据文件缺失、不可读或大小不符（{slots_text}），请重新核验原失败证据",
        }
    return None


def content_identity_verification_problem(value) -> dict | None:
    """Report why a freshly recomputed content identity is not verified."""
    if _content_identity_verified(value):
        return None
    files = value.get("files") if isinstance(value, dict) and isinstance(value.get("files"), dict) else {}
    details = []
    for slot, item in sorted(files.items()):
        if not isinstance(item, dict) or item.get("verified") is not True:
            reason = item.get("reason") if isinstance(item, dict) else "未验证"
            details.append(f"{slot}: {reason or '未验证'}")
    reason = "原失败证据内容复核未通过"
    if details:
        reason += "：" + "；".join(details)
    elif not files:
        reason += "：缺少必要证据文件"
    return {
        "code": "quality_evidence_unverified",
        "slots": sorted(slot for slot, item in files.items()
                        if not isinstance(item, dict) or item.get("verified") is not True),
        "reason": reason[:500],
    }


def build_exception(*, category, stage, sample_id, output_name, metric, details,
                    original_error_code, original_message, original_job_id, attempt,
                    checkpoint_identity, identity, sdk_version, contract,
                    failed_tensor="", official_transform_status="FAILED",
                    official_tolerance="0.99,0.99", input_record=None, output_record=None,
                    evidence_root=None):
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
    if evidence_root is not None:
        record["content_identity"] = evidence_content_identity(record, evidence_root)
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
    if "content_identity" in record:
        content = record["content_identity"]
        if (not isinstance(content, dict) or content.get("schema") != CONTENT_IDENTITY_SCHEMA
                or not isinstance(content.get("files"), dict)):
            raise ValueError("质量异常内容身份格式无效")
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
                       checkpoint_sha256, exception, original_content_identity=None) -> dict:
    validate_exception(exception)
    if exception["failure_digest"] != failure_digest:
        raise ValueError("质量异常摘要不匹配")
    continuation = {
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
    content = (original_content_identity if original_content_identity is not None
               else exception.get("content_identity"))
    if content is not None:
        if not isinstance(content, dict) or content.get("schema") != CONTENT_IDENTITY_SCHEMA:
            raise ValueError("原失败证据内容身份格式无效")
        continuation["original_content_identity"] = content
    return continuation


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
    if "original_content_identity" in value:
        content = value["original_content_identity"]
        if not isinstance(content, dict) or content.get("schema") != CONTENT_IDENTITY_SCHEMA:
            raise ValueError("人工确认原证据内容身份格式无效")
        if ("content_identity" in exception
                and canonical_json(content) != canonical_json(exception["content_identity"])):
            raise ValueError("人工确认原证据内容身份与原始异常记录不一致")
    return value


def matching_identity(record) -> dict:
    """Bind non-generated identity metadata; generated files use content proof."""
    identity = record.get("identity") if isinstance(record.get("identity"), dict) else {}
    return {key: value for key, value in identity.items()
            if key not in _GENERATED_FILE_IDENTITY_KEYS}


def match_digest(record) -> str:
    """Digest the exact failure contract excluding generated file byte records.

    Generated evidence is compared separately by ``evidence_content_identity``
    (NPZ tensor content or exact raw content); source ONNX/tools, stage, sample,
    output, metric, complete numeric details, SDK, contract and checkpoint remain
    exact.  No approximate matching or threshold relaxation is performed.
    """
    value = {key: record.get(key) for key in _MATCH_FIELDS}
    value["identity"] = matching_identity(record)
    return digest(value)


def continuation_matches(continuation, exception, checkpoint_identity) -> bool:
    """True only for the same acknowledged failure with the same actual content."""
    try:
        continuation = validate_continuation(continuation)
        exception = validate_exception(exception)
    except ValueError:
        return False
    if not isinstance(checkpoint_identity, dict) or not checkpoint_identity:
        return False
    if match_digest(continuation["exception"]) != match_digest(exception):
        return False
    expected_checkpoint = digest(checkpoint_identity)
    if (continuation["checkpoint_identity_sha256"] != exception["checkpoint_identity_sha256"]
            or continuation["checkpoint_identity_sha256"] != expected_checkpoint):
        return False
    original = continuation["exception"]
    original_content = continuation.get("original_content_identity")
    if original_content is None:
        original_content = original.get("content_identity")
    new_content = exception.get("content_identity")
    if original_content is not None or new_content is not None:
        if not (_content_identity_verified(original_content)
                and _content_identity_verified(new_content)):
            return False
        return canonical_json(original_content) == canonical_json(new_content)
    # Legacy records without content proof may match only when every raw
    # evidence record is byte-identical; otherwise require re-verification.
    return all(canonical_json(original.get(key)) == canonical_json(exception.get(key))
               for key in ("identity", "input", "output"))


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
