"""Bounded Sophon candidate result receipt shared by local/remote owners.

A candidate is deliberately distinct from a formal deliverable: it proves the
compiled BMODEL and source ONNX bind to the current attempt and numeric warning
evidence, while remaining ineligible for formal activation or publishing.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from platform_core.conversion import file_record
from platform_core.deployment import sophon_warning

CANDIDATE_RECEIPT_SCHEMA = "sophon-candidate-result-v1"
CANDIDATE_TERMINAL_STATUS = "candidate_ready"
CANDIDATE_COMPILER_STATUS = "NUMERIC_DIFFERENCES_RECORDED"
CANDIDATE_STATUS = "CANDIDATE"
CANDIDATE_EVIDENCE_NAME = "sophon_candidate.json"
CANDIDATE_FILE_LIMIT = 262_144
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_IDENTITY_FIELDS = ("job_id", "project_id", "algorithm_id", "version_id",
                    "artifact_id", "source_sha256", "label_mapping_sha256")


def canonical_json(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False)


def _file_ok(path: Path) -> bool:
    try:
        return path.is_file() and not path.is_symlink() and path.stat().st_size > 0
    except OSError:
        return False


def _record_ok(value) -> bool:
    return (isinstance(value, dict) and isinstance(value.get("name"), str)
            and bool(value["name"]) and isinstance(value.get("sha256"), str)
            and _SHA256.fullmatch(value["sha256"]) is not None
            and type(value.get("size_bytes")) is int and value["size_bytes"] > 0)


def validate_candidate_record(record, *, artifact_path: Path | None = None,
                              onnx_path: Path | None = None,
                              expected_source_identity: dict | None = None,
                              expected_attempt: int | None = None,
                              expected_checkpoint_sha256: str | None = None) -> dict:
    """Fail-closed validation of a candidate receipt and its bound files."""
    if not isinstance(record, dict):
        raise ValueError("候选回执格式无效")
    if record.get("schema") != CANDIDATE_RECEIPT_SCHEMA or record.get("schema_version") != 1:
        raise ValueError("候选回执 schema 无效")
    if (record.get("status") != CANDIDATE_STATUS
            or record.get("terminal_status") != CANDIDATE_TERMINAL_STATUS):
        raise ValueError("候选终态标记无效")
    if record.get("compiler_numeric_status") != CANDIDATE_COMPILER_STATUS:
        raise ValueError("候选数值状态必须是数值差异记录，不能标记为通过")
    if record.get("official_transform_status") not in {"FAILED", "PASSED"}:
        raise ValueError("候选缺少官方对照状态")
    if (record.get("formal_activation_eligible") is not False
            or record.get("hardware_verified") is not False):
        raise ValueError("候选不得具备正式准入或硬件通过资格")
    if record.get("promotion"):
        raise ValueError("候选回执不得包含晋升结果")
    warning = record.get("quality_warning")
    public = sophon_warning.public_warning(warning)
    if public is None or public.get("status") != "failed" or not public.get("differences"):
        raise ValueError("候选缺少有效的数值差异告警")
    artifact, onnx = record.get("artifact"), record.get("onnx")
    if not _record_ok(artifact) or not _record_ok(onnx):
        raise ValueError("候选缺少 BMODEL 或源 ONNX 文件身份")
    for key in ("chip", "precision", "inspection"):
        if not record.get(key):
            raise ValueError(f"候选缺少编译或结构证据：{key}")
    if not isinstance(record.get("source_identity"), dict) or not record["source_identity"]:
        raise ValueError("候选缺少来源身份")
    if type(record.get("attempt")) is not int or record["attempt"] < 1:
        raise ValueError("候选缺少当前转换尝试身份")
    if expected_attempt is not None and record["attempt"] != int(expected_attempt):
        raise ValueError("候选尝试身份与当前任务不一致")
    checkpoint = record.get("checkpoint_identity_sha256")
    if not isinstance(checkpoint, str) or not _SHA256.fullmatch(checkpoint):
        raise ValueError("候选缺少检查点身份摘要")
    if expected_checkpoint_sha256 is not None and checkpoint != expected_checkpoint_sha256:
        raise ValueError("候选检查点身份与当前任务不一致")
    identity = record["source_identity"]
    if expected_source_identity:
        for key in _IDENTITY_FIELDS:
            expected = expected_source_identity.get(key)
            if expected not in (None, ""):
                if identity.get(key) != expected:
                    raise ValueError(f"候选来源身份与当前任务不一致：{key}")
    if artifact_path is not None:
        if not _file_ok(Path(artifact_path)):
            raise ValueError("候选 BMODEL 文件缺失或不是普通文件")
        if file_record(Path(artifact_path)) != artifact:
            raise ValueError("候选 BMODEL 文件摘要与回执不一致")
    if onnx_path is not None:
        if not _file_ok(Path(onnx_path)):
            raise ValueError("候选源 ONNX 文件缺失或不是普通文件")
        if file_record(Path(onnx_path)) != onnx:
            raise ValueError("候选源 ONNX 文件摘要与回执不一致")
    return record


def read_candidate_receipt(path: Path) -> dict:
    path = Path(path)
    if not _file_ok(path) or path.stat().st_size > CANDIDATE_FILE_LIMIT:
        raise ValueError("候选回执文件缺失、为空、过大或为符号链接")
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError("候选回执无法解析") from error
    return validate_candidate_record(record)


def public_candidate_projection(record) -> dict | None:
    """Bounded read-only projection safe for list/detail API responses."""
    if not isinstance(record, dict) or record.get("schema") != CANDIDATE_RECEIPT_SCHEMA:
        return None
    warning = sophon_warning.public_warning(record.get("quality_warning"))
    if warning is None:
        return None
    artifact, onnx = record.get("artifact"), record.get("onnx")
    if not _record_ok(artifact) or not _record_ok(onnx):
        return None
    identity = record.get("source_identity") if isinstance(record.get("source_identity"), dict) else {}
    inspection = record.get("inspection")
    if isinstance(inspection, str):
        inspection = inspection[:4000]
    else:
        inspection = ""
    return {
        "schema": CANDIDATE_RECEIPT_SCHEMA,
        "status": "candidate_ready",
        "terminal_status": CANDIDATE_TERMINAL_STATUS,
        "compiler_status": "passed",
        "artifact_integrity": "verified",
        "structure_status": "passed",
        "numeric_status": "failed",
        "hardware_status": "not_verified",
        "compiler_numeric_status": record.get("compiler_numeric_status"),
        "official_transform_status": record.get("official_transform_status"),
        "chip": str(record.get("chip") or ""),
        "precision": str(record.get("precision") or ""),
        "attempt": record.get("attempt"),
        "source_identity": {key: identity.get(key) for key in _IDENTITY_FIELDS
                            if identity.get(key) not in (None, "")},
        "checkpoint_identity_sha256": record.get("checkpoint_identity_sha256") or "",
        "artifact": {key: artifact.get(key) for key in ("name", "sha256", "size_bytes")},
        "onnx": {key: onnx.get(key) for key in ("name", "sha256", "size_bytes")},
        "inspection": inspection,
        "quality_warning": warning,
        "formal_activation_eligible": False,
        "hardware_verified": False,
        "unfinished_verifications": list(record.get("unfinished_verifications") or []),
    }


def validate_candidate_job(job_dir: Path, job: dict, *, expected_identity: dict | None = None) -> dict:
    """Resolve and validate the candidate receipt for one persisted job.

    Candidate downloads rely on this read-only gate: only a job with the
    candidate_ready terminal status, a bound receipt in artifacts/work, and
    matching artifact/output digests can expose archive download records.
    """
    job_dir = Path(job_dir).resolve()
    if not isinstance(job, dict) or str(job.get("status") or "").lower() != CANDIDATE_TERMINAL_STATUS:
        raise ValueError("任务不是候选终态")
    candidates = [job_dir / "artifacts" / CANDIDATE_EVIDENCE_NAME,
                  job_dir / "work" / CANDIDATE_EVIDENCE_NAME]
    receipt_path = next((path for path in candidates if _file_ok(path)), None)
    if receipt_path is None:
        raise ValueError("候选回执缺失")
    if receipt_path.is_symlink() or receipt_path.resolve().parent not in {
            (job_dir / "artifacts").resolve(), (job_dir / "work").resolve()}:
        raise ValueError("候选回执路径非法")
    record = read_candidate_receipt(receipt_path)
    from platform_core.sophon_runtime import sophon_missing_tpu_reference_blocks_delivery
    for validation_path in (job_dir / "artifacts" / "sophon_validation.json",
                            job_dir / "work" / "sophon_validation.json",
                            job_dir / "artifacts" / "manifest.json"):
        if not validation_path.is_file() or validation_path.is_symlink():
            continue
        try:
            validation = json.loads(validation_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise ValueError("候选官方对照执行证据不可读，拒绝候选下载")
        if sophon_missing_tpu_reference_blocks_delivery(validation):
            raise ValueError("候选缺少本次 attempt 官方 TPU 参考对照执行证据，禁止候选下载")
    warning = record.get("quality_warning") if isinstance(record.get("quality_warning"), dict) else {}
    for item in warning.get("unfinished_verifications") or []:
        if "tpu_ir_reference_missing" in str(item):
            raise ValueError("候选缺少本次 attempt 官方 TPU 参考对照执行证据，禁止候选下载")
    artifact_name = str((record.get("artifact") or {}).get("name") or "")
    onnx_name = str((record.get("onnx") or {}).get("name") or "")
    if any(not name or "/" in name or "\\" in name or ".." in name for name in (artifact_name, onnx_name)):
        raise ValueError("候选产物名称非法")
    artifact_path = job_dir / "artifacts" / artifact_name
    onnx_path = job_dir / "artifacts" / onnx_name
    validate_candidate_record(
        record, artifact_path=artifact_path, onnx_path=onnx_path,
        expected_source_identity=expected_identity,
        expected_attempt=record.get("attempt"),
        expected_checkpoint_sha256=record.get("checkpoint_identity_sha256"),
    )
    public = public_candidate_projection(record)
    if public is None:
        raise ValueError("候选投影无效")
    return public


def candidate_download_records(job_dir: Path, job: dict, *, expected_identity: dict | None = None) -> list[dict]:
    """Return verified candidate file records for the existing download owner."""
    public = validate_candidate_job(job_dir, job, expected_identity=expected_identity)
    job_dir = Path(job_dir).resolve()
    allowed = {public["artifact"]["name"], public["onnx"]["name"], CANDIDATE_EVIDENCE_NAME,
               "sophon_top_supplemental.json", "sophon_quality_warning.json",
               "sophon_fp16_source_comparison.json"}
    records = []
    for output in job.get("outputs") or []:
        if not isinstance(output, dict):
            continue
        name = str(output.get("name") or "")
        raw = Path(str(output.get("path") or "")).resolve()
        if name not in allowed or not _file_ok(raw):
            continue
        if raw.parent != (job_dir / "artifacts").resolve():
            continue
        if raw.name != name:
            continue
        actual = file_record(raw)
        expected_sha = str(output.get("sha256") or "").lower()
        expected_size = output.get("size_bytes")
        if expected_sha and expected_sha != actual["sha256"]:
            continue
        if expected_size is not None and expected_size != actual["size_bytes"]:
            continue
        if name == public["artifact"]["name"] and actual != public["artifact"]:
            continue
        if name == public["onnx"]["name"] and actual != public["onnx"]:
            continue
        records.append({**output, "sha256": actual["sha256"], "size_bytes": actual["size_bytes"]})
    if not any(row["name"] == public["artifact"]["name"] for row in records):
        raise ValueError("候选 BMODEL 未绑定到合法归档输出")
    return records
