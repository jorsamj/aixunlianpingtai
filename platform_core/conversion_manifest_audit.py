"""Scoped, read-only-first audit and recoverable repair of conversion manifests.

The only defect class this owner may rewrite is the historical sophon producer
order bug: ``inference_contract`` was added after ``manifest_digest`` had already
been sealed. Everything else stays a real refusal, because a digest mismatch can
also mean corruption, a swapped model file or a cross-version binding.

Repair never re-runs conversion, never touches model weights, never rewrites a
completion time and never invents numeric or hardware evidence. It re-seals the
same immutable identity with the already-present ``inference_contract`` and
updates the *derived* metadata pointers (job.json + artifact projection).
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping

from .conversion import (
    SOURCE_MANIFEST_SCHEMA_VERSION,
    canonical_json_bytes,
    conversion_input_shape,
    source_manifest_digest,
    verify_source_manifest_digest,
)

AUDIT_SCHEMA_VERSION = 1

VALID = "VALID"
KNOWN_PRODUCER_ORDER_BUG = "KNOWN_PRODUCER_ORDER_BUG"
LEGACY_NO_DIGEST = "LEGACY_NO_DIGEST"
SOURCE_IDENTITY_MISMATCH = "SOURCE_IDENTITY_MISMATCH"
ARTIFACT_IDENTITY_MISMATCH = "ARTIFACT_IDENTITY_MISMATCH"
INFERENCE_CONTRACT_MISMATCH = "INFERENCE_CONTRACT_MISMATCH"
MANIFEST_JOB_MISMATCH = "MANIFEST_JOB_MISMATCH"
VERSION_IDENTITY_MISMATCH = "VERSION_IDENTITY_MISMATCH"
TIME_EVIDENCE_UNKNOWN = "TIME_EVIDENCE_UNKNOWN"
DEPENDENT_EVIDENCE_REVIEW_REQUIRED = "DEPENDENT_EVIDENCE_REVIEW_REQUIRED"
REPAIR_PARTIAL = "REPAIR_PARTIAL"
UNSUPPORTED_MISMATCH = "UNSUPPORTED_MISMATCH"
MANIFEST_MISSING = "MANIFEST_MISSING"

REPAIRABLE_STATUSES = frozenset({KNOWN_PRODUCER_ORDER_BUG})

#: Evidence that may be cryptographically tied to the OLD digest. A repair must
#: never silently inherit it, so it blocks on human review instead.
_DEPENDENT_NUMERIC_KEYS = ("numeric_validation", "numeric_status", "numeric_verification_id")
_DEPENDENT_PUBLICATION_STATES = frozenset({
    "synced", "published", "remote_registered", "weight_updated", "weight_created",
})

_REPAIR_STAGES = ("PRECHECKED", "BACKUP_COMPLETE", "MANIFEST_UPDATED", "JOB_UPDATED",
                  "ARTIFACT_RECONCILED", "REPAIR_COMPLETE")

_SAFE_ID = re.compile(r"[A-Za-z0-9._-]{1,160}")


class ConversionManifestAuditError(RuntimeError):
    """A bounded, typed refusal instead of a silent partial repair."""

    def __init__(self, code: str, message: str, detail: str = ""):
        super().__init__(message)
        self.code = code
        self.detail = detail


# --------------------------------------------------------------------------- #
# bounded file identity
# --------------------------------------------------------------------------- #
def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(4 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _write_json(path: Path, value: Mapping[str, Any]) -> None:
    from .annotations import atomic_write_json

    atomic_write_json(path, dict(value))


def _time_is_trusted(value: Any) -> bool:
    text = str(value or "").strip()
    if not text:
        return False
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).tzinfo is not None
    except (TypeError, ValueError, OverflowError):
        return False


def _inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except (OSError, ValueError):
        return False


# --------------------------------------------------------------------------- #
# discovery
# --------------------------------------------------------------------------- #
def project_job_roots(data_dir: str | Path, project_id: str) -> tuple[Path, ...]:
    """Both authoritative conversion roots, matching the artifact reader."""
    if not _SAFE_ID.fullmatch(str(project_id or "")):
        raise ConversionManifestAuditError("AUDIT_SCOPE_INVALID", "项目身份不合法")
    project = Path(data_dir) / "projects" / str(project_id)
    return (project / "deploy" / "jobs", project / "deployment" / "jobs")


def _job_identity(job: Mapping[str, Any]) -> tuple[str, str]:
    trace = job.get("source_trace") if isinstance(job.get("source_trace"), Mapping) else {}
    meta = job.get("source_meta") if isinstance(job.get("source_meta"), Mapping) else {}
    algorithm_id = str(trace.get("algorithm_id") or meta.get("algorithm_id") or "").strip()
    version_id = str(trace.get("version_id") or meta.get("version_id") or "").strip()
    return algorithm_id, version_id


def _candidate_job_dirs(data_dir: str | Path, *, project_id: str, job_id: str = "",
                        algorithm_id: str = "", version_id: str = "", target: str = "",
                        limit: int = 50) -> list[Path]:
    found: list[Path] = []
    for root in project_job_roots(data_dir, project_id):
        if not root.exists():
            continue
        for job_file in sorted(root.glob("*/job.json")):
            job_dir = job_file.parent
            if job_id and job_dir.name != job_id:
                continue
            job = _read_json(job_file)
            if not job:
                continue
            row_algorithm, row_version = _job_identity(job)
            if algorithm_id and row_algorithm != algorithm_id:
                continue
            if version_id and row_version != version_id:
                continue
            if target and str(job.get("target") or "").lower() != target.lower():
                continue
            if job_dir not in found:
                found.append(job_dir)
            if len(found) >= max(1, int(limit)):
                return found
    return found


# --------------------------------------------------------------------------- #
# inference contract reconstruction (immutable inputs only)
# --------------------------------------------------------------------------- #
def rebuild_inference_contract(manifest: Mapping[str, Any]) -> dict[str, Any]:
    """Reconstruct the sophon inference contract from sealed manifest facts.

    Only immutable fields are consulted: ``parameters``, ``source`` (including
    the digest-bound label binding), ``onnx`` and ``outputs``. Mutable evidence
    such as ``execution_evidence`` is never used to decide class readiness, so a
    rewritten execution projection cannot manufacture a matching contract.
    """
    params = manifest.get("parameters") if isinstance(manifest.get("parameters"), Mapping) else {}
    source = manifest.get("source") if isinstance(manifest.get("source"), Mapping) else {}
    onnx = manifest.get("onnx") if isinstance(manifest.get("onnx"), Mapping) else {}
    outputs = [row for row in manifest.get("outputs") or [] if isinstance(row, Mapping)]
    labels = [str(code) for code in (source.get("label_codes") or []) if str(code or "").strip()]
    binding = source.get("label_binding") if isinstance(source.get("label_binding"), Mapping) else {}
    label_ready = (str(binding.get("status") or "") == "verified" and bool(labels)
                   and bool(str(binding.get("mapping_sha256") or "")))
    return {
        "schema_version": 1,
        "model_sha256": next((str(row.get("sha256") or "") for row in outputs
                              if str(row.get("name") or "").endswith(".bmodel")), ""),
        "source_model_sha256": str(source.get("sha256") or ""),
        "input": dict(params.get("preprocessing") or {}),
        "input_shape": [1, 3, *conversion_input_shape(params)],
        "output_names": list(onnx.get("output_names") or []),
        "output_count": onnx.get("output_count"),
        "output_decoder": "unverified_external",
        "postprocessing": {"owner": "caller", "nms": "external", "confidence_threshold": None,
                           "nms_iou_threshold": None, "coordinates": "unverified"},
        "class_mapping": [{"class_id": index, "code": code} for index, code in enumerate(labels)]
        if label_ready else [],
        "class_mapping_sha256": str(binding.get("mapping_sha256") or "") if label_ready else "",
        "class_mapping_status": "verified_pt_and_version" if label_ready else "incomplete",
        "caller_acknowledged": False,
        "status": "requires_caller_ack" if label_ready else "incomplete",
    }


def _canonical_equal(left: Any, right: Any) -> bool:
    try:
        return canonical_json_bytes(left) == canonical_json_bytes(right)
    except ValueError:
        return False


# --------------------------------------------------------------------------- #
# repair record
# --------------------------------------------------------------------------- #
def repair_root(job_dir: Path, operation_id: str) -> Path:
    if not _SAFE_ID.fullmatch(str(operation_id or "")):
        raise ConversionManifestAuditError("REPAIR_OPERATION_INVALID", "repair_id 不合法")
    return job_dir / "manifest-repair" / str(operation_id)


def load_repair_record(job_dir: Path, operation_id: str) -> dict[str, Any]:
    return _read_json(repair_root(job_dir, operation_id) / "repair.json")


def _record_stage(job_dir: Path, record: dict[str, Any], stage: str, **extra: Any) -> dict[str, Any]:
    if stage not in _REPAIR_STAGES:
        raise ConversionManifestAuditError("REPAIR_STAGE_INVALID", "未知修复阶段")
    next_record = {**record, **extra, "stage": stage,
                   "updated_at": datetime.now().astimezone().isoformat()}
    next_record.setdefault("stage_history", [])
    next_record["stage_history"] = [*next_record["stage_history"], {"stage": stage, "at": next_record["updated_at"]}]
    root = repair_root(job_dir, str(next_record.get("repair_id") or ""))
    root.mkdir(parents=True, exist_ok=True)
    _write_json(root / "repair.json", next_record)
    return next_record


# --------------------------------------------------------------------------- #
# audit
# --------------------------------------------------------------------------- #
def _artifact_facts(job_dir: Path, manifest: Mapping[str, Any]) -> dict[str, Any]:
    artifacts = job_dir / "artifacts"
    mismatches: list[dict[str, Any]] = []
    checked = 0
    for row in manifest.get("outputs") or []:
        if not isinstance(row, Mapping):
            mismatches.append({"reason": "产物记录格式无效"})
            continue
        name = str(row.get("name") or "")
        if not name or Path(name).name != name:
            mismatches.append({"name": name, "reason": "产物名称不安全"})
            continue
        path = artifacts / name
        if not _inside(path, artifacts):
            mismatches.append({"name": name, "reason": "产物路径越界"})
            continue
        if not path.is_file():
            mismatches.append({"name": name, "reason": "产物文件不存在"})
            continue
        checked += 1
        digest = _sha256(path)
        size = path.stat().st_size
        if digest != str(row.get("sha256") or ""):
            mismatches.append({"name": name, "reason": "产物 SHA256 与实际文件不一致"})
        if int(row.get("size_bytes") or -1) != size:
            mismatches.append({"name": name, "reason": "产物大小与实际文件不一致"})
    return {"checked": checked, "mismatches": mismatches}


def _dependent_evidence(job: Mapping[str, Any], manifest: Mapping[str, Any]) -> list[str]:
    reasons: list[str] = []
    for container, label in ((job, "job"), (manifest, "manifest")):
        for key in _DEPENDENT_NUMERIC_KEYS:
            value = container.get(key)
            if value not in (None, "", {}, []):
                reasons.append(f"{label}.{key} 已存在数值验证证据")
        verification = container.get("hardware_verification")
        if verification not in (None, "", {}, []):
            reasons.append(f"{label}.hardware_verification 已存在硬件验证证据")
        if container.get("hardware_verified") is True:
            reasons.append(f"{label}.hardware_verified 已登记真实硬件结论")
        state = str(container.get("publication_status") or "")
        if state in _DEPENDENT_PUBLICATION_STATES:
            reasons.append(f"{label}.publication_status={state} 已绑定外部发布")
    return reasons


def audit_job(job_dir: str | Path) -> dict[str, Any]:
    """Classify exactly one conversion job; never writes anything."""
    job_dir = Path(job_dir)
    job = _read_json(job_dir / "job.json")
    algorithm_id, version_id = _job_identity(job)
    item: dict[str, Any] = {
        "job_id": job_dir.name,
        "algorithm_id": algorithm_id,
        "version_id": version_id,
        "target": str(job.get("target") or ""),
        "job_status": str(job.get("status") or ""),
        "flags": [],
        "reasons": [],
        "repairable": False,
        "original_digest": "",
        "recomputed_digest": "",
        "time_evidence": "unknown",
    }
    if not job:
        item.update(status=MANIFEST_JOB_MISMATCH, reasons=["job.json 缺失或不是 JSON object"])
        return item
    manifest_path = Path(str(job.get("manifest_path") or job_dir / "artifacts" / "manifest.json"))
    if not _inside(manifest_path, job_dir):
        item.update(status=UNSUPPORTED_MISMATCH, reasons=["manifest 路径越出任务目录"])
        return item
    item["manifest_path"] = str(manifest_path)
    if not manifest_path.is_file():
        item.update(status=MANIFEST_MISSING, reasons=["转换产物 manifest.json 不存在"])
        return item
    manifest = _read_json(manifest_path)
    if not manifest:
        item.update(status=UNSUPPORTED_MISMATCH, reasons=["manifest.json 不是 JSON object"])
        return item
    item["manifest_job_id"] = str(manifest.get("job_id") or "")
    item["original_digest"] = str(manifest.get("manifest_digest") or "").strip().lower()
    item["completion_time"] = str(manifest.get("completed_at") or manifest.get("created_at") or "")
    item["time_evidence"] = "trusted" if _time_is_trusted(item["completion_time"]) else "unknown"
    if item["time_evidence"] == "unknown":
        item["flags"].append(TIME_EVIDENCE_UNKNOWN)

    integrity = verify_source_manifest_digest(manifest)
    item["recomputed_digest"] = str(integrity.get("recomputed") or "")
    job_digest = str(job.get("manifest_digest") or "").strip().lower()
    if integrity["valid"]:
        if job_digest and job_digest != item["original_digest"]:
            # The manifest itself is sealed; only the derived job pointer is stale.
            item.update(status=REPAIR_PARTIAL, repairable=True, repair_mode="reconcile_job_only",
                        reasons=["manifest 摘要已合法，但 job.json 仍引用旧摘要"])
            return item
        item["status"] = VALID
        return item
    if not integrity["present"]:
        item.update(status=LEGACY_NO_DIGEST, reasons=[str(integrity.get("reason") or "")])
        return item

    recorded = item["original_digest"]
    if item["manifest_job_id"] and item["manifest_job_id"] != job_dir.name:
        remote_job_id = str(job.get("remote_job_id") or "")
        if item["manifest_job_id"] not in {job_dir.name, remote_job_id}:
            item.update(status=MANIFEST_JOB_MISMATCH,
                        reasons=[f"manifest.job_id={item['manifest_job_id']} 与任务身份不一致"])
            return item

    document = manifest.get("source_manifest")
    source = manifest.get("source") if isinstance(manifest.get("source"), Mapping) else {}
    if not isinstance(document, Mapping) or document.get("schema_version") != SOURCE_MANIFEST_SCHEMA_VERSION:
        item.update(status=UNSUPPORTED_MISMATCH, reasons=["缺少合法 source_manifest 结构"])
        return item
    documented_source = document.get("source") if isinstance(document.get("source"), Mapping) else {}
    if documented_source.get("sha256") != source.get("sha256"):
        item.update(status=SOURCE_IDENTITY_MISMATCH,
                    reasons=["source_manifest 源模型 SHA256 与 manifest.source 不一致"])
        return item
    # Two independent records must agree on the bound algorithm version: the
    # manifest's sealed source block and the conversion task's source trace.
    trace = job.get("source_trace") if isinstance(job.get("source_trace"), Mapping) else {}
    for key, label in (("algorithm_id", "算法"), ("version_id", "版本")):
        declared = str(source.get(key) or documented_source.get(key) or "")
        traced = str(trace.get(key) or "")
        if declared and traced and declared != traced:
            item.update(status=VERSION_IDENTITY_MISMATCH,
                        reasons=[f"manifest 与转换任务的{label}身份不一致"])
            return item
    source_path = Path(str(job.get("source_path") or ""))
    if not source_path.is_file():
        item.update(status=SOURCE_IDENTITY_MISMATCH, reasons=["源模型文件不存在，无法复核源身份"])
        return item
    actual_source_sha = _sha256(source_path)
    if actual_source_sha != str(source.get("sha256") or ""):
        item.update(status=SOURCE_IDENTITY_MISMATCH,
                    reasons=["源模型实际 SHA256 与 manifest 记录不一致"])
        return item
    trace = job.get("source_trace") if isinstance(job.get("source_trace"), Mapping) else {}
    if str(trace.get("sha256") or "").strip().lower() not in {"", actual_source_sha}:
        item.update(status=SOURCE_IDENTITY_MISMATCH, reasons=["转换任务记录的源 SHA256 与真实文件不一致"])
        return item

    documented_outputs = sorted(
        (str(row.get("name") or ""), str(row.get("sha256") or ""), row.get("size_bytes"))
        for row in document.get("outputs") or [] if isinstance(row, Mapping)
    )
    actual_outputs = sorted(
        (str(row.get("name") or ""), str(row.get("sha256") or ""), row.get("size_bytes"))
        for row in manifest.get("outputs") or [] if isinstance(row, Mapping)
    )
    if documented_outputs != actual_outputs:
        item.update(status=ARTIFACT_IDENTITY_MISMATCH,
                    reasons=["source_manifest 产物证据与 manifest.outputs 不一致"])
        return item
    artifacts = _artifact_facts(job_dir, manifest)
    item["artifacts"] = artifacts
    if artifacts["mismatches"]:
        item.update(status=ARTIFACT_IDENTITY_MISMATCH,
                    reasons=[row["reason"] for row in artifacts["mismatches"]])
        return item

    contract = manifest.get("inference_contract")
    if not isinstance(contract, Mapping):
        item.update(status=UNSUPPORTED_MISMATCH,
                    reasons=["非算能历史缺陷：manifest 缺少 inference_contract"])
        return item
    try:
        expected = rebuild_inference_contract(manifest)
    except ValueError as error:
        item.update(status=INFERENCE_CONTRACT_MISMATCH, reasons=[f"推理合同无法独立重建：{error}"])
        return item
    if not _canonical_equal(expected, contract):
        item.update(status=INFERENCE_CONTRACT_MISMATCH,
                    reasons=["独立重建的推理合同与 manifest 记录不一致"])
        return item
    without_contract = {key: value for key, value in manifest.items() if key != "inference_contract"}
    try:
        legacy_digest = source_manifest_digest(without_contract)
    except ValueError as error:
        item.update(status=UNSUPPORTED_MISMATCH, reasons=[f"不可变字段无法重算：{error}"])
        return item
    if legacy_digest != recorded:
        item.update(status=UNSUPPORTED_MISMATCH,
                    reasons=["移除 inference_contract 后仍无法复现原摘要，存在其他不可变字段变化"])
        item["legacy_digest"] = legacy_digest
        return item
    job_digest = str(job.get("manifest_digest") or "").strip().lower()
    if job_digest and job_digest != recorded:
        item.update(status=MANIFEST_JOB_MISMATCH, reasons=["job.json 记录的 manifest_digest 与 manifest 不一致"])
        return item
    dependent = _dependent_evidence(job, manifest)
    if dependent:
        item.update(status=DEPENDENT_EVIDENCE_REVIEW_REQUIRED, reasons=dependent)
        return item
    item["legacy_digest"] = legacy_digest
    item["status"] = KNOWN_PRODUCER_ORDER_BUG
    item["repairable"] = True
    item["repair_mode"] = "seal_and_reconcile"
    item["reasons"] = ["inference_contract 在摘要封存后写入，移除该字段即可精确复现原摘要"]
    return item


def audit_conversion_manifests(data_dir: str | Path, *, project_id: str, job_id: str = "",
                               algorithm_id: str = "", version_id: str = "", target: str = "",
                               limit: int = 50) -> dict[str, Any]:
    """Bounded read-only audit over one project's conversion jobs."""
    job_dirs = _candidate_job_dirs(data_dir, project_id=project_id, job_id=job_id,
                                   algorithm_id=algorithm_id, version_id=version_id,
                                   target=target, limit=limit)
    items = []
    for job_dir in job_dirs:
        item = audit_job(job_dir)
        operation = audit_job_repair_state(job_dir)
        if operation:
            item["repair"] = operation
            item["repair_started"] = operation.get("stage") not in (None, "REPAIR_COMPLETE")
        items.append(item)
    counts: dict[str, int] = {}
    for item in items:
        counts[str(item.get("status") or "")] = counts.get(str(item.get("status") or ""), 0) + 1
    return {"schema_version": AUDIT_SCHEMA_VERSION, "read_only": True,
            "scope": {"project_id": project_id, "job_id": job_id, "algorithm_id": algorithm_id,
                      "version_id": version_id, "target": target, "limit": int(limit)},
            "counts": counts, "items": items}


def audit_job_repair_state(job_dir: str | Path) -> dict[str, Any]:
    """Return the newest repair record for one job, if any."""
    root = Path(job_dir) / "manifest-repair"
    if not root.is_dir():
        return {}
    records = []
    for path in sorted(root.glob("*/repair.json")):
        record = _read_json(path)
        if record:
            records.append(record)
    return records[-1] if records else {}


# --------------------------------------------------------------------------- #
# repair
# --------------------------------------------------------------------------- #
def _backup(job_dir: Path, record: dict[str, Any], manifest_path: Path, manifest: Mapping[str, Any]) -> dict[str, Any]:
    root = repair_root(job_dir, str(record["repair_id"]))
    backup = root / "backup"
    backup.mkdir(parents=True, exist_ok=True)
    _write_json(backup / "manifest.json", manifest)
    job_file = job_dir / "job.json"
    job = _read_json(job_file)
    if job:
        _write_json(backup / "job.json", job)
    return {"manifest_backup": str(backup / "manifest.json"),
            "job_backup": str(backup / "job.json") if job else "",
            "original_manifest_digest": str(manifest.get("manifest_digest") or "")}


def repair_conversion_manifest(data_dir: str | Path, *, project_id: str, job_id: str,
                               operation_id: str, reason: str, actor: str,
                               expected_digest: str = "", apply: bool = False) -> dict[str, Any]:
    """Repair one KNOWN_PRODUCER_ORDER_BUG manifest, resumably and idempotently."""
    from .model_artifacts import model_delivery_version_fence

    if not _SAFE_ID.fullmatch(str(operation_id or "")):
        raise ConversionManifestAuditError("REPAIR_OPERATION_INVALID", "repair_id 不合法")
    if not _SAFE_ID.fullmatch(str(job_id or "")):
        raise ConversionManifestAuditError("REPAIR_JOB_INVALID", "conversion job 身份不合法")
    if not str(reason or "").strip():
        raise ConversionManifestAuditError("REPAIR_REASON_REQUIRED", "修复必须记录明确原因")
    job_dirs = _candidate_job_dirs(data_dir, project_id=project_id, job_id=job_id, limit=1)
    if not job_dirs:
        raise ConversionManifestAuditError("REPAIR_JOB_NOT_FOUND", "未找到指定转换任务")
    job_dir = job_dirs[0]
    existing = load_repair_record(job_dir, operation_id)
    preview = audit_job(job_dir)
    plan = {"schema_version": AUDIT_SCHEMA_VERSION, "applied": False, "operation_id": operation_id,
            "project_id": project_id, "job_id": job_dir.name,
            "audit_status": preview.get("status"), "plan": preview}
    if existing.get("stage") == "REPAIR_COMPLETE":
        # A finished repair is a completed operation: the same repair_id must be
        # replayable without re-deriving a new digest or touching the files.
        return {**plan, "applied": False, "reused": True, "repair": existing}
    if not apply:
        plan["next_stage"] = str(existing.get("stage") or "PRECHECKED")
        plan["allowed"] = bool(preview.get("repairable"))
        return plan
    if preview.get("status") != KNOWN_PRODUCER_ORDER_BUG and not preview.get("repairable"):
        raise ConversionManifestAuditError(
            "REPAIR_REFUSED", f"不满足定向修复条件：{preview.get('status')}",
            "; ".join(preview.get("reasons") or []))
    acceptable = {str(preview.get("original_digest") or ""),
                  str(existing.get("original_manifest_digest") or ""),
                  str(existing.get("repaired_manifest_digest") or "")} - {""}
    if expected_digest and str(expected_digest).strip().lower() not in acceptable:
        raise ConversionManifestAuditError(
            "REPAIR_DIGEST_CHANGED", "实际摘要与预期的历史摘要不一致，拒绝修复")
    algorithm_id = str(preview.get("algorithm_id") or "")
    version_id = str(preview.get("version_id") or "")
    if not algorithm_id or not version_id:
        raise ConversionManifestAuditError(
            "REPAIR_SCOPE_UNRESOLVED", "转换任务未绑定算法版本，无法取得交付围栏")

    record = existing or {
        "schema_version": AUDIT_SCHEMA_VERSION,
        "repair_id": operation_id,
        "repair_reason": str(reason),
        "producer_bug_code": KNOWN_PRODUCER_ORDER_BUG,
        "actor": str(actor or ""),
        "project_id": project_id,
        "algorithm_id": algorithm_id,
        "version_id": version_id,
        "job_id": job_dir.name,
        "started_at": datetime.now().astimezone().isoformat(),
        "stage": "PRECHECKED",
    }
    if existing and existing.get("stage") == "REPAIR_COMPLETE":
        return {**plan, "applied": False, "reused": True, "repair": existing}

    manifest_path = Path(str(preview.get("manifest_path") or job_dir / "artifacts" / "manifest.json"))
    # Phase 1 — identity writes under the delivery fence for this exact version.
    with model_delivery_version_fence(data_dir, project_id, algorithm_id, version_id):
        fresh = audit_job(job_dir)
        if fresh.get("status") != KNOWN_PRODUCER_ORDER_BUG and not fresh.get("repairable"):
            if fresh.get("status") == VALID:
                # Another operator already repaired the same job.
                record = _record_stage(job_dir, record, "REPAIR_COMPLETE", result="already_valid",
                                       repaired_manifest_digest=str(fresh.get("original_digest") or ""))
                return {**plan, "applied": False, "reused": True, "repair": record}
            raise ConversionManifestAuditError(
                "REPAIR_REFUSED", f"围栏内复核状态变为 {fresh.get('status')}",
                "; ".join(fresh.get("reasons") or []))
        manifest = _read_json(manifest_path)
        record = _record_stage(job_dir, record, "PRECHECKED",
                               original_manifest_digest=str(fresh.get("original_digest") or record.get("original_manifest_digest") or ""),
                               legacy_digest=str(fresh.get("legacy_digest") or ""),
                               repair_mode=str(fresh.get("repair_mode") or ""),
                               summary={"time_evidence": fresh.get("time_evidence")})
        if not (repair_root(job_dir, operation_id) / "backup" / "manifest.json").is_file():
            backup = _backup(job_dir, record, manifest_path, manifest)
            record = _record_stage(job_dir, record, "BACKUP_COMPLETE", **backup)
        else:
            record = _record_stage(job_dir, record, "BACKUP_COMPLETE")
        # Re-seal by idempotent identity: a resume never re-derives a different
        # digest for an already sealed manifest.
        if fresh.get("status") == KNOWN_PRODUCER_ORDER_BUG:
            digest = source_manifest_digest(manifest)
            manifest["manifest_digest"] = digest
            manifest["manifest_integrity"] = {
                "status": "digest_recorded", "manifest_digest": digest,
                "schema_version": SOURCE_MANIFEST_SCHEMA_VERSION,
            }
            evidence = manifest.get("execution_evidence")
            if isinstance(evidence, dict):
                evidence["manifest_digest"] = digest
            outcome = verify_source_manifest_digest(manifest)
            if not outcome["valid"]:
                raise ConversionManifestAuditError("REPAIR_SELF_CHECK_FAILED",
                                                   str(outcome.get("reason") or "修复后自校验失败"))
            _write_json(manifest_path, manifest)
            record = _record_stage(job_dir, record, "MANIFEST_UPDATED",
                                   repaired_manifest_digest=digest)
        else:
            digest = str(manifest.get("manifest_digest") or "")
            record = _record_stage(job_dir, record, "MANIFEST_UPDATED",
                                   repaired_manifest_digest=digest,
                                   note="manifest 已由同一 repair 封存，仅补写派生指针")
        job_file = job_dir / "job.json"
        job = _read_json(job_file)
        job["manifest_digest"] = digest
        job["manifest_integrity"] = dict(manifest["manifest_integrity"])
        if isinstance(job.get("execution_evidence"), dict):
            job["execution_evidence"]["manifest_digest"] = digest
        job["manifest_repair"] = {
            "repair_id": operation_id,
            "original_manifest_digest": str(record.get("original_manifest_digest") or ""),
            "repaired_manifest_digest": digest,
            "stage": "JOB_UPDATED",
            "repair_reason": str(reason),
            "actor": str(actor or ""),
        }
        _write_json(job_file, job)
        record = _record_stage(job_dir, record, "JOB_UPDATED")
    # Phase 2 — artifact metadata is re-derived by its own formal owner under its
    # own fence, so the repair never writes artifact state directly.
    try:
        from .model_artifacts import record_version_model_metadata

        algorithms_path = Path(data_dir) / "projects" / project_id / "algorithms.json"
        rows = record_version_model_metadata(algorithms_path, algorithm_id, version_id)
        # ``[]`` means the version owner has no artifact row for this identity
        # (for example an unregistered historical version); it is reported as-is
        # instead of being presented as a successful metadata refresh.
        reconcile = {"status": "reconciled" if rows else "no_artifacts_registered",
                     "artifacts_registered": len(rows or [])}
    except Exception as error:  # metadata projection failure must not fake success
        record = _record_stage(job_dir, record, "JOB_UPDATED", artifact_reconcile_error=str(error))
        raise ConversionManifestAuditError(
            "REPAIR_ARTIFACT_RECONCILE_FAILED",
            "manifest 已重新封存，但 Artifact 元数据刷新失败，请按同一 repair_id 重试",
            str(error)) from error
    final = audit_job(job_dir)
    if final.get("status") != VALID:
        raise ConversionManifestAuditError(
            "REPAIR_VERIFY_FAILED", f"修复后复核状态为 {final.get('status')}",
            "; ".join(final.get("reasons") or []))
    record = _record_stage(job_dir, record, "ARTIFACT_RECONCILED", **reconcile)
    record = _record_stage(job_dir, record, "REPAIR_COMPLETE",
                           final_status=VALID, completed_at=datetime.now().astimezone().isoformat())
    return {**plan, "applied": True, "repair": record, "final": final}
