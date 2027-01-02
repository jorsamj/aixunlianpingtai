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
from .sophon_runtime import (
    DIRECT_ONNX_CLASS_MAPPING_STATUS,
    direct_onnx_label_evidence_verified,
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

_REPAIR_STAGES = ("PRECHECKED", "BACKUP_COMPLETE", "MANIFEST_WRITE_PENDING",
                  "MANIFEST_UPDATED", "JOB_UPDATED", "ARTIFACT_RECONCILED", "REPAIR_COMPLETE")

#: The stage where the sealed manifest bytes are already durable but the stage
#: receipt may not be. Recovery is only allowed when the persisted content is
#: byte-identical to the digest this operation recorded before writing.
_MANIFEST_WRITE_STAGE = "MANIFEST_WRITE_PENDING"

#: Conversion targets map to their one deliverable suffix. A registered artifact
#: only proves this job when it is the deliverable that the sealed manifest names.
_DELIVERABLE_SUFFIX = {
    "onnx": ".onnx", "sophon": ".bmodel", "rockchip": ".rknn",
    "tensorrt": ".engine", "ascend": ".om", "paddle_inference": ".pdmodel",
}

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
    document = manifest.get("source_manifest") if isinstance(manifest.get("source_manifest"), Mapping) else {}
    export = document.get("export") if isinstance(document.get("export"), Mapping) else {}
    documented_source = document.get("source") if isinstance(document.get("source"), Mapping) else {}
    reused_existing_onnx = bool(export.get("reused_existing_onnx") is True)
    direct_evidence = source.get("onnx_label_evidence")
    if not isinstance(direct_evidence, Mapping):
        direct_evidence = documented_source.get("onnx_label_evidence")
    if reused_existing_onnx and isinstance(direct_evidence, Mapping):
        layout = str((source.get("output_contract") or {}).get("layout") or "").strip().lower()
        direct_verified = direct_onnx_label_evidence_verified(
            direct_evidence, labels=labels,
            source_sha256=str(source.get("sha256") or ""),
            algorithm_id=str(source.get("algorithm_id") or ""),
            version_id=str(source.get("version_id") or ""),
            layout=layout)
        mapping_ready = bool(label_ready and direct_verified)
        mapping_status = DIRECT_ONNX_CLASS_MAPPING_STATUS if mapping_ready else "incomplete"
    else:
        # Historical PT manifests (and pre-evidence direct-ONNX manifests) keep
        # their original interpretation and sealed digests.
        mapping_ready = label_ready
        mapping_status = "verified_pt_and_version" if mapping_ready else "incomplete"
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
        if mapping_ready else [],
        "class_mapping_sha256": str(binding.get("mapping_sha256") or "") if mapping_ready else "",
        "class_mapping_status": mapping_status,
        "caller_acknowledged": False,
        "status": "requires_caller_ack" if mapping_ready else "incomplete",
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
    """Read one operation record strictly; a broken record is never "absent"."""
    path = repair_root(job_dir, operation_id) / "repair.json"
    if not path.exists():
        return {}
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        raise ConversionManifestAuditError(
            "REPAIR_EVIDENCE_UNREADABLE", "修复记录无法读取，拒绝按无记录处理", str(error)) from error
    try:
        value = json.loads(text)
    except ValueError as error:
        raise ConversionManifestAuditError(
            "REPAIR_EVIDENCE_CORRUPT", "修复记录 JSON 已损坏，拒绝按无记录处理", str(error)) from error
    if not isinstance(value, dict) or not value:
        raise ConversionManifestAuditError(
            "REPAIR_EVIDENCE_INVALID", "修复记录结构非法，拒绝按无记录处理")
    return value


# --------------------------------------------------------------------------- #
# repair evidence (strict, multi-operation aware)
# --------------------------------------------------------------------------- #
REPAIR_EVIDENCE_ABSENT = "absent"
REPAIR_EVIDENCE_OK = "ok"
REPAIR_EVIDENCE_UNREADABLE = "unreadable"
REPAIR_EVIDENCE_INVALID = "invalid"
REPAIR_EVIDENCE_CONFLICT = "conflict"

#: Fields every persisted operation must carry before it can be trusted.
_REQUIRED_REPAIR_FIELDS = ("repair_id", "job_id", "project_id", "algorithm_id",
                           "version_id", "stage")


def _record_order(record: Mapping[str, Any]) -> float | None:
    """Real operation order from the record's own clock, never the directory name."""
    for key in ("updated_at", "started_at"):
        text = str(record.get(key) or "").strip()
        if not text:
            continue
        try:
            stamp = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except (ValueError, TypeError, OverflowError):
            return None
        if stamp.tzinfo is None:
            return None
        return stamp.timestamp()
    return None


def read_repair_evidence(job_dir: str | Path) -> dict[str, Any]:
    """Strictly read every persisted repair operation for one conversion job.

    A record that exists but cannot be read, cannot be parsed, or does not carry
    the required identity must never be reported as "no repair": that would
    silently restore delivery during an interrupted repair. Ambiguous ordering
    (several unfinished operations) is also refused instead of guessed.
    """
    root = Path(job_dir) / "manifest-repair"
    evidence: dict[str, Any] = {"state": REPAIR_EVIDENCE_ABSENT, "root": str(root),
                                "records": [], "problems": []}
    try:
        if not root.exists():
            return evidence
        if not root.is_dir():
            evidence.update(state=REPAIR_EVIDENCE_INVALID,
                            problems=[{"kind": "invalid", "reason": "修复证据路径不是目录"}])
            return evidence
        entries = sorted(root.iterdir())
    except OSError as error:
        evidence.update(state=REPAIR_EVIDENCE_UNREADABLE,
                        problems=[{"kind": "unreadable", "reason": str(error)}])
        return evidence
    for entry in entries:
        name = entry.name
        if name.startswith("."):
            continue  # atomic-write staging file, not an operation
        try:
            is_dir = entry.is_dir()
        except OSError as error:
            evidence["problems"].append({"repair_id": name, "kind": "unreadable",
                                         "reason": str(error)})
            continue
        if not is_dir:
            evidence["problems"].append({"repair_id": name, "kind": "invalid",
                                         "reason": "修复目录下存在非目录条目"})
            continue
        path = entry / "repair.json"
        if not path.exists():
            evidence["problems"].append({"repair_id": name, "kind": "incomplete",
                                         "reason": "修复操作缺少 repair.json"})
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as error:
            evidence["problems"].append({"repair_id": name, "kind": "unreadable",
                                         "reason": str(error)})
            continue
        try:
            value = json.loads(text)
        except ValueError as error:
            evidence["problems"].append({"repair_id": name, "kind": "corrupt",
                                         "reason": str(error)})
            continue
        if not isinstance(value, dict):
            evidence["problems"].append({"repair_id": name, "kind": "invalid",
                                         "reason": "修复记录不是 JSON object"})
            continue
        missing = [field for field in _REQUIRED_REPAIR_FIELDS
                   if not str(value.get(field) or "").strip()]
        if missing:
            evidence["problems"].append({"repair_id": name, "kind": "invalid",
                                         "reason": "修复记录缺少必要身份：" + ",".join(missing)})
            continue
        if str(value.get("repair_id")) != name:
            evidence["problems"].append({"repair_id": name, "kind": "invalid",
                                         "reason": "修复记录 repair_id 与目录身份不一致"})
            continue
        if str(value.get("job_id")) != Path(job_dir).name:
            evidence["problems"].append({"repair_id": name, "kind": "invalid",
                                         "reason": "修复记录属于其他转换任务"})
            continue
        stage = str(value.get("stage") or "")
        if stage not in _REPAIR_STAGES:
            evidence["problems"].append({"repair_id": name, "kind": "invalid",
                                         "reason": f"修复记录阶段非法：{stage or 'unknown'}"})
            continue
        if _record_order(value) is None:
            evidence["problems"].append({"repair_id": name, "kind": "invalid",
                                         "reason": "修复记录缺少可排序的可信时间"})
            continue
        evidence["records"].append(value)
    if evidence["problems"]:
        evidence["state"] = REPAIR_EVIDENCE_UNREADABLE if any(
            row["kind"] == "unreadable" for row in evidence["problems"]) \
            else REPAIR_EVIDENCE_INVALID
        return evidence
    if not evidence["records"]:
        return evidence
    unfinished = [row for row in evidence["records"]
                  if str(row.get("stage") or "") != "REPAIR_COMPLETE"]
    if len(unfinished) > 1:
        evidence["state"] = REPAIR_EVIDENCE_CONFLICT
        evidence["problems"] = [{"kind": "conflict",
                                 "reason": "同一转换任务存在多个未完成修复操作",
                                 "repair_ids": sorted(str(row.get("repair_id") or "")
                                                      for row in unfinished)}]
        return evidence
    evidence["state"] = REPAIR_EVIDENCE_OK
    evidence["records"] = sorted(evidence["records"],
                                 key=lambda row: (_record_order(row) or 0.0,
                                                  str(row.get("repair_id") or "")))
    return evidence


def repair_evidence_block(evidence: Mapping[str, Any]) -> dict[str, Any]:
    """Delivery block implied by one job's repair evidence (empty when clean)."""
    state = str(evidence.get("state") or REPAIR_EVIDENCE_ABSENT)
    if state in {REPAIR_EVIDENCE_UNREADABLE, REPAIR_EVIDENCE_INVALID,
                 REPAIR_EVIDENCE_CONFLICT}:
        problems = evidence.get("problems") or []
        return {"stage": "REPAIR_STATE_" + state.upper(),
                "repair_id": "",
                "reason": "；".join(f"{row.get('kind') or 'problem'}: {row.get('reason') or ''}"
                                   for row in problems)}
    for record in evidence.get("records") or []:
        stage = str(record.get("stage") or "")
        if stage and stage != "REPAIR_COMPLETE":
            return {"stage": stage, "repair_id": str(record.get("repair_id") or ""),
                    "reason": "历史修复尚未完成"}
    return {}


def newest_repair_record(evidence: Mapping[str, Any]) -> dict[str, Any]:
    """The newest *valid* operation, ordered by its own recorded clock."""
    if str(evidence.get("state") or "") not in {REPAIR_EVIDENCE_OK,
                                                REPAIR_EVIDENCE_CONFLICT}:
        return {}
    records = list(evidence.get("records") or [])
    return dict(records[-1]) if records else {}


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


def _artifact_publication_evidence(data_dir: str | Path, *, project_id: str, algorithm_id: str,
                                   version_id: str, job_id: str) -> list[str]:
    """Publication/archive state persisted by the artifact owner for this job.

    A project without an artifact store has registered nothing, which is not a
    read failure. An existing store that cannot be read is reported as unknown.
    """
    root = Path(data_dir) / "model_artifacts"
    if not (root / "artifacts.sqlite3").is_file():
        # The delivery fence creates the directory itself; only a real store can
        # hold publication rows, so a missing database means "nothing registered".
        return []
    try:
        from .model_artifacts import ModelArtifactRepository

        repository = ModelArtifactRepository(Path(data_dir), read_only=True)
    except Exception as error:
        return [f"Artifact 仓储不可用：{error}"]
    try:
        rows = repository.list(project_id=project_id, algorithm_id=algorithm_id,
                               version_id=version_id, limit=500)
    except Exception as error:
        return [f"Artifact 仓储读取失败：{error}"]
    reasons: list[str] = []
    for row in rows or []:
        metadata = row.get("metadata") if isinstance(row.get("metadata"), Mapping) else {}
        row_job = str(metadata.get("conversion_job_id") or row.get("conversion_job_id") or "")
        if row_job != job_id:
            continue
        if str(row.get("storage_status") or "").upper() == "UPLOADED":
            reasons.append(f"Artifact {row.get('artifact_id')} 已归档")
        if str(row.get("sync_status") or "").strip():
            reasons.append(f"Artifact {row.get('artifact_id')} 已有同步状态")
        if str(row.get("external_weight_id") or "").strip():
            reasons.append(f"Artifact {row.get('artifact_id')} 已绑定远端 Weight")
        state = str(metadata.get("publication_status") or row.get("publication_status") or "")
        if state in _DEPENDENT_PUBLICATION_STATES:
            reasons.append(f"Artifact {row.get('artifact_id')} publication_status={state}")
    return sorted(set(reasons))


def _numeric_evidence_for_job(job_dir: Path, job_id: str) -> list[str]:
    """Bounded read of the numeric-verification owner for this conversion job.

    A verification directory is independent evidence: it survives even when the
    job's own numeric fields were cleared, so the audit must look for it instead
    of trusting ``job.json`` alone. An unreadable receipt is reported as unknown
    rather than as absent.
    """
    root = job_dir.parent.parent / "numeric-validations"
    if not root.is_dir():
        return []
    reasons: list[str] = []
    for index, receipt_path in enumerate(sorted(root.glob("*/request.json"))):
        if index >= 500:  # bounded scan; never decode an unbounded directory
            reasons.append("数值验证目录超出有界扫描范围，是否绑定本任务未知")
            break
        try:
            receipt = _read_json(receipt_path)
        except Exception:
            reasons.append(f"数值验证回执不可读：{receipt_path.parent.name}")
            continue
        if str(receipt.get("conversion_job_id") or "") != job_id:
            continue
        reasons.append(f"存在数值验证回执 {receipt_path.parent.name}")
    return reasons


def _dependent_evidence(job: Mapping[str, Any], manifest: Mapping[str, Any]) -> list[str]:
    """Owner-backed dependent evidence for one job.

    Reading only ``job.json``/``manifest.json`` is not enough: numeric reports,
    archived objects and remote Weight bindings live in their own owners. Any
    read failure fails closed, because "cannot read" is never "does not exist".
    """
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


def audit_job(job_dir: str | Path, *, data_dir: str | Path | None = None,
              project_id: str = "", ignore_open_repair: bool = False) -> dict[str, Any]:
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
            # A stale job pointer is only a legitimate intermediate repair state
            # when a persisted operation, its backup, the old digest and the new
            # digest all agree. Anything else is an unexplained inconsistency.
            evidence = _trusted_repair_evidence(
                job_dir, manifest_digest=item["original_digest"], stale_job_digest=job_digest)
            if evidence:
                item.update(status=REPAIR_PARTIAL, repairable=True,
                            repair_mode="reconcile_job_only", repair=evidence,
                            reasons=["manifest 摘要已合法，job.json 仍引用旧摘要；存在匹配的修复记录与备份"])
            else:
                item.update(status=MANIFEST_JOB_MISMATCH, repairable=False,
                            reasons=["job.json 摘要与 manifest 不一致，且没有可信修复记录，需人工核验"])
            return item
        item["status"] = VALID
        evidence = read_repair_evidence(job_dir)
        block = repair_evidence_block(evidence)
        if not ignore_open_repair and block:
            # A repair that has not finished, or whose evidence cannot be trusted,
            # is not a deliverable conversion even when the manifest looks sealed.
            problems = evidence.get("problems") or []
            item.update(status=REPAIR_PARTIAL,
                        repairable=evidence.get("state") in {REPAIR_EVIDENCE_OK},
                        repair_mode="resume_repair",
                        repair=newest_repair_record(evidence),
                        repair_evidence_state=evidence.get("state"),
                        problems=problems,
                        reasons=[f"历史修复尚未完成或被证据阻断（{block['stage']}）："
                                 f"{block.get('reason') or '阶段未完成'}，不能作为正式交付成果"])
            return item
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
    scope_project = str(project_id or job.get("project_id") or job_dir.parent.parent.name)
    resolved_data_dir = Path(data_dir) if data_dir is not None else job_dir.parent.parent.parent
    if not dependent and not resolved_data_dir.is_dir():
        dependent = ["数据目录不可用，无法核对数值、归档与发布证据"]
    if not dependent:
        dependent.extend(_numeric_evidence_for_job(job_dir, job_dir.name))
        try:
            dependent.extend(_artifact_publication_evidence(
                resolved_data_dir, project_id=scope_project,
                algorithm_id=algorithm_id, version_id=version_id, job_id=job_dir.name))
        except Exception as error:  # unknown evidence is never "no evidence"
            dependent.append(f"依赖证据读取失败：{error}")
    if dependent:
        item.update(status=DEPENDENT_EVIDENCE_REVIEW_REQUIRED, reasons=sorted(set(dependent)))
        return item
    item["legacy_digest"] = legacy_digest
    item["status"] = KNOWN_PRODUCER_ORDER_BUG
    item["repairable"] = True
    item["repair_mode"] = "seal_and_reconcile"
    item["reasons"] = ["inference_contract 在摘要封存后写入，移除该字段即可精确复现原摘要"]
    return item


def _legacy_digest(manifest: Mapping[str, Any]) -> str:
    """The digest this manifest carried before ``inference_contract`` existed."""
    without_contract = {key: value for key, value in manifest.items()
                        if key != "inference_contract"}
    return source_manifest_digest(without_contract)


def _backup_state(job_dir: Path, repair_id: str, *, expected_original_digest: str,
                  stale_job_digest: str = "") -> dict[str, Any]:
    """Prove a complete, identity-matching backup rather than a file's existence.

    Both the manifest and the job record must be preserved, and the backed-up
    manifest must still reproduce the historical digest by the known producer
    defect evidence (removing exactly ``inference_contract``).
    """
    root = repair_root(job_dir, repair_id) / "backup"
    manifest_path = root / "manifest.json"
    job_path = root / "job.json"
    state = {"complete": False, "manifest": str(manifest_path), "job": str(job_path),
             "reason": ""}
    if not manifest_path.is_file():
        state["reason"] = "备份 Manifest 不存在"
        return state
    if not job_path.is_file():
        state["reason"] = "备份 job.json 不存在"
        return state
    manifest = _read_json(manifest_path)
    job = _read_json(job_path)
    if not manifest or not job:
        state["reason"] = "备份文件不可解析"
        return state
    if str(manifest.get("job_id") or "") not in {"", job_dir.name}:
        state["reason"] = "备份 Manifest 属于其他转换任务"
        return state
    want = str(expected_original_digest or "").strip().lower()
    if want:
        try:
            reproduced = _legacy_digest(manifest)
        except ValueError as error:
            state["reason"] = f"备份 Manifest 无法复算历史摘要：{error}"
            return state
        if reproduced != want:
            state["reason"] = "备份 Manifest 无法复现原始历史摘要"
            return state
        if str(manifest.get("manifest_digest") or "").strip().lower() != want:
            state["reason"] = "备份 Manifest 记录的摘要与原始摘要不一致"
            return state
    if stale_job_digest and str(job.get("manifest_digest") or "").strip().lower() != \
            str(stale_job_digest).strip().lower():
        state["reason"] = "备份 job.json 摘要与原始指针不一致"
        return state
    state["complete"] = True
    return state


def _registration_deliverable(registration: Mapping[str, Any], manifest: Mapping[str, Any],
                              target: str) -> dict[str, Any]:
    """Whether a registration really covers this job's sealed deliverable.

    ``registered`` alone is not enough: one unrelated ONNX row must never prove
    that the BMODEL this job produced was registered. The artifact must be the
    target's deliverable suffix and carry the exact SHA256 the manifest sealed.
    """
    state = {"satisfied": False, "reason": "", "required": [], "matched": []}
    suffix = _DELIVERABLE_SUFFIX.get(str(target or "").strip().lower())
    if not suffix:
        state["reason"] = f"未知转换目标 {target or 'unknown'}，无法核对产物身份"
        return state
    outputs = {str(row.get("name") or "").lower(): str(row.get("sha256") or "").lower()
               for row in manifest.get("outputs") or [] if isinstance(row, Mapping)}
    required = [(name, digest) for name, digest in outputs.items() if name.endswith(suffix)]
    state["required"] = [{"name": name, "sha256": digest} for name, digest in required]
    if not required:
        state["reason"] = f"Manifest 没有 {suffix} 正式产物，无法证明登记成功"
        return state
    for row in registration.get("artifacts") or []:
        if not isinstance(row, Mapping):
            continue
        digest = str(row.get("sha256") or "").lower()
        name = str(row.get("file_name") or "").lower()
        job_of_row = str(row.get("conversion_job_id") or "")
        if job_of_row and job_of_row != str(manifest.get("job_id") or ""):
            continue
        if digest and any(digest == wanted for _name, wanted in required) and name.endswith(suffix):
            state["matched"].append(row.get("artifact_id") or "")
    if not state["matched"]:
        state["reason"] = f"登记结果中没有与 Manifest 一致的 {suffix} 产物"
        return state
    state["satisfied"] = True
    return state


def _trusted_repair_evidence(job_dir: Path, *, manifest_digest: str,
                             stale_job_digest: str) -> dict[str, Any]:
    """A persisted repair operation that explains one stale job pointer.

    A legitimate intermediate repair state needs all of: the same job, the
    producer-bug code, a recorded new digest equal to the current manifest
    digest (or the write intent already persisted before the manifest write),
    the recorded old digest equal to the stale job pointer, and a complete
    backup that still reproduces the historical digest.
    """
    evidence = read_repair_evidence(job_dir)
    if str(evidence.get("state") or "") != REPAIR_EVIDENCE_OK:
        # Broken or conflicting evidence is never treated as "no repair".
        return {}
    record = newest_repair_record(evidence)
    if not record:
        return {}
    if str(record.get("job_id") or "") != job_dir.name:
        return {}
    if str(record.get("producer_bug_code") or "") != KNOWN_PRODUCER_ORDER_BUG:
        return {}
    repair_id = str(record.get("repair_id") or "")
    if not _SAFE_ID.fullmatch(repair_id):
        return {}
    repaired = str(record.get("repaired_manifest_digest")
                   or record.get("expected_manifest_digest") or "").strip().lower()
    original = str(record.get("original_manifest_digest") or "").strip().lower()
    if not repaired or not original:
        return {}
    if repaired != str(manifest_digest or "").strip().lower():
        return {}
    if original != str(stale_job_digest or "").strip().lower():
        return {}
    backup = _backup_state(job_dir, repair_id, expected_original_digest=original,
                           stale_job_digest=stale_job_digest)
    if not backup["complete"]:
        return {}
    return record


def audit_conversion_manifests(data_dir: str | Path, *, project_id: str, job_id: str = "",
                               algorithm_id: str = "", version_id: str = "", target: str = "",
                               limit: int = 50) -> dict[str, Any]:
    """Bounded read-only audit over one project's conversion jobs."""
    job_dirs = _candidate_job_dirs(data_dir, project_id=project_id, job_id=job_id,
                                   algorithm_id=algorithm_id, version_id=version_id,
                                   target=target, limit=limit)
    items = []
    for job_dir in job_dirs:
        item = audit_job(job_dir, data_dir=data_dir, project_id=project_id)
        evidence = read_repair_evidence(job_dir)
        item["repair_evidence_state"] = evidence.get("state")
        if evidence.get("problems"):
            item["repair_problems"] = list(evidence["problems"])
        operation = newest_repair_record(evidence)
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
    """The newest valid repair record for one job, if any.

    Diagnostics for broken/conflicting evidence come from ``read_repair_evidence``;
    this convenience accessor never upgrades a broken record into ``{}`` for the
    callers that gate delivery (they use the strict reader directly).
    """
    return newest_repair_record(read_repair_evidence(job_dir))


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


def _repair_projection_gap(job_dir: Path, record: Mapping[str, Any], *,
                           project_id: str = "", algorithm_id: str = "",
                           version_id: str = "") -> dict[str, Any]:
    """Whether the completed operation's derived job projection is still missing.

    Only the two projections this owner is responsible for are checked: the job
    digest pointer and the repair stage it carries. Before any of that, the
    actual Manifest content is verified through the existing digest owner and the
    record must belong to exactly this job and version, so a hidden content edit
    or a foreign operation can never license a rewrite.
    """
    repair_id = str(record.get("repair_id") or "")
    repaired = str(record.get("repaired_manifest_digest") or "").strip().lower()
    if not repaired:
        return {"complete": False, "reason": "修复记录缺少修复后摘要", "writable": False}
    if not _SAFE_ID.fullmatch(repair_id):
        return {"complete": False, "writable": False, "reason": "修复记录 repair_id 非法"}
    if str(record.get("job_id") or "") != job_dir.name:
        return {"complete": False, "writable": False, "reason": "修复记录属于其他转换任务"}
    if str(record.get("producer_bug_code") or "") != KNOWN_PRODUCER_ORDER_BUG:
        return {"complete": False, "writable": False,
                "reason": "修复记录不是已知生产者顺序缺陷的整改"}
    scope = {"project_id": str(record.get("project_id") or ""),
             "algorithm_id": str(record.get("algorithm_id") or ""),
             "version_id": str(record.get("version_id") or "")}
    for key, expected in (("project_id", project_id), ("algorithm_id", algorithm_id),
                          ("version_id", version_id)):
        if not scope[key]:
            return {"complete": False, "writable": False,
                    "reason": f"修复记录缺少{key}身份"}
        if expected and scope[key] != str(expected):
            return {"complete": False, "writable": False,
                    "reason": f"修复记录{key}与当前任务不一致"}
    manifest = _read_json(job_dir / "artifacts" / "manifest.json")
    if not manifest:
        return {"complete": False, "writable": False, "reason": "当前 Manifest 不可读"}
    integrity = verify_source_manifest_digest(manifest)
    if not integrity["present"] or not integrity["valid"]:
        return {"complete": False, "writable": False,
                "reason": "当前 Manifest 的实际不可变内容与记录摘要不一致"}
    if str(integrity.get("recorded") or "").strip().lower() != repaired:
        return {"complete": False, "writable": False,
                "reason": "当前 Manifest 摘要与修复记录不一致，禁止补偿"}
    backup = _backup_state(job_dir, repair_id,
                           expected_original_digest=str(
                               record.get("original_manifest_digest") or ""))
    if not backup["complete"]:
        return {"complete": False, "writable": False,
                "reason": f"原始备份不完整：{backup['reason']}"}
    job = _read_json(job_dir / "job.json")
    job_digest = str(job.get("manifest_digest") or "").strip().lower()
    projection = job.get("manifest_repair") if isinstance(job.get("manifest_repair"), Mapping) else {}
    reasons = []
    if job_digest != repaired:
        reasons.append("job.json 仍指向旧摘要")
    if str(projection.get("repair_id") or "") != repair_id:
        reasons.append("job.json 缺少本次修复的投影")
    elif str(projection.get("stage") or "") != "REPAIR_COMPLETE":
        reasons.append(f"job.json 修复阶段仍为 {projection.get('stage')}")
    elif str(projection.get("repaired_manifest_digest") or "").strip().lower() != repaired:
        reasons.append("job.json 投影的修复后摘要与记录不一致")
    return {"complete": not reasons, "reason": "；".join(reasons), "writable": True}


def _compensate_repair_projection(job_dir: Path, record: dict[str, Any],
                                  gap: Mapping[str, Any], *, actor: str,
                                  project_id: str = "", algorithm_id: str = "",
                                  version_id: str = "") -> dict[str, Any]:
    """Restore the derived job projection of an already completed repair."""
    if not gap.get("writable"):
        raise ConversionManifestAuditError(
            "REPAIR_COMPENSATION_REFUSED", "当前证据不允许补偿修复状态投影", str(gap.get("reason") or ""))
    # Re-verify everything against the current bytes immediately before writing:
    # the caller holds the version fence, so nothing may change underneath.
    fresh = _repair_projection_gap(job_dir, record, project_id=project_id,
                                   algorithm_id=algorithm_id, version_id=version_id)
    if not fresh.get("writable"):
        raise ConversionManifestAuditError(
            "REPAIR_COMPENSATION_REFUSED", "补偿前复核失败，拒绝写入", str(fresh.get("reason") or ""))
    if fresh.get("complete"):
        return record
    gap = fresh
    repair_id = str(record.get("repair_id") or "")
    repaired = str(record.get("repaired_manifest_digest") or "").strip().lower()
    job_file = job_dir / "job.json"
    job = _read_json(job_file)
    manifest = _read_json(job_dir / "artifacts" / "manifest.json")
    job["manifest_digest"] = repaired
    job["manifest_integrity"] = dict(manifest.get("manifest_integrity") or {
        "status": "digest_recorded", "manifest_digest": repaired,
        "schema_version": SOURCE_MANIFEST_SCHEMA_VERSION})
    if isinstance(job.get("execution_evidence"), dict):
        job["execution_evidence"]["manifest_digest"] = repaired
    job["manifest_repair"] = {
        **(dict(job["manifest_repair"]) if isinstance(job.get("manifest_repair"), Mapping) else {}),
        "repair_id": repair_id,
        "original_manifest_digest": str(record.get("original_manifest_digest") or ""),
        "repaired_manifest_digest": repaired,
        "stage": "REPAIR_COMPLETE",
        "repair_reason": str(record.get("repair_reason") or ""),
        "actor": str(actor or record.get("actor") or ""),
    }
    _write_json(job_file, job)
    compensations = list(record.get("compensations") or [])
    compensations.append({"at": datetime.now().astimezone().isoformat(),
                          "reason": str(gap.get("reason") or ""),
                          "actor": str(actor or ""), "restored_stage": "REPAIR_COMPLETE"})
    record = {**record, "compensations": compensations,
              "compensated_at": compensations[-1]["at"]}
    _write_json(repair_root(job_dir, repair_id) / "repair.json", record)
    return record


def _sync_job_repair_stage(job_dir: Path, operation_id: str, stage: str) -> None:
    """Mirror the persisted repair stage onto the job record readers consult.

    The artifact/protection reader has to distinguish a finished repair from one
    that is still open, so the stage must not stay at ``JOB_UPDATED`` forever.
    """
    job_file = job_dir / "job.json"
    job = _read_json(job_file)
    repair = job.get("manifest_repair") if isinstance(job.get("manifest_repair"), Mapping) else {}
    if not repair or str(repair.get("repair_id") or "") != operation_id:
        return
    job["manifest_repair"] = {**dict(repair), "stage": str(stage)}
    _write_json(job_file, job)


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
    evidence = read_repair_evidence(job_dir)
    if str(evidence.get("state") or "") in {REPAIR_EVIDENCE_UNREADABLE,
                                            REPAIR_EVIDENCE_INVALID,
                                            REPAIR_EVIDENCE_CONFLICT}:
        raise ConversionManifestAuditError(
            "REPAIR_EVIDENCE_" + str(evidence.get("state")).upper(),
            "该转换任务的修复证据不可信，拒绝开始或续跑修复",
            "；".join(f"{row.get('kind') or 'problem'}: {row.get('reason') or ''}"
                     for row in evidence.get("problems") or []))
    others = [row for row in evidence.get("records") or []
              if str(row.get("repair_id") or "") != operation_id
              and str(row.get("stage") or "") != "REPAIR_COMPLETE"]
    if others:
        # One job has exactly one open repair operation at a time; a second one
        # would make the delivery state ambiguous.
        raise ConversionManifestAuditError(
            "REPAIR_OPERATION_CONFLICT", "该转换任务已有未完成的修复操作",
            ",".join(sorted(str(row.get("repair_id") or "") for row in others)))
    existing = load_repair_record(job_dir, operation_id)
    preview = audit_job(job_dir, data_dir=data_dir, project_id=project_id)
    plan = {"schema_version": AUDIT_SCHEMA_VERSION, "applied": False, "operation_id": operation_id,
            "project_id": project_id, "job_id": job_dir.name,
            "audit_status": preview.get("status"), "plan": preview}
    if existing:
        _assert_record_identity(job_dir, existing, project_id=project_id,
                                algorithm_id=str(preview.get("algorithm_id") or ""),
                                version_id=str(preview.get("version_id") or ""))
    if existing.get("stage") == "REPAIR_COMPLETE":
        # A finished repair is a completed operation: the same repair_id must be
        # replayable without re-deriving a new digest. A crash between the final
        # stage receipt and its derived job projection is compensated here; a
        # fully consistent replay writes nothing.
        record_project = str(existing.get("project_id") or "")
        algorithm_id = str(existing.get("algorithm_id") or preview.get("algorithm_id") or "")
        version_id = str(existing.get("version_id") or preview.get("version_id") or "")
        if record_project and record_project != str(project_id):
            raise ConversionManifestAuditError(
                "REPAIR_RECORD_MISMATCH", "修复记录属于其他项目，拒绝重放",
                f"record={record_project}; request={project_id}")
        scope = {"project_id": str(project_id), "algorithm_id": algorithm_id,
                 "version_id": version_id}
        gap = _repair_projection_gap(job_dir, existing, **scope)
        if not gap["writable"]:
            raise ConversionManifestAuditError(
                "REPAIR_COMPENSATION_REFUSED", "完成态证据冲突，拒绝补偿或重放", gap["reason"])
        if not gap["complete"]:
            if not apply:
                plan["reused"] = True
                plan["compensation_required"] = True
                plan["compensation_reason"] = gap["reason"]
                plan["next_stage"] = "REPAIR_COMPLETE"
                plan["allowed"] = True
                return plan
            if not algorithm_id or not version_id:
                raise ConversionManifestAuditError(
                    "REPAIR_SCOPE_UNRESOLVED", "已完成修复缺少算法版本身份，无法补偿状态投影")
            supplied = str(actor or existing.get("actor") or "").strip()
            with model_delivery_version_fence(data_dir, project_id, algorithm_id, version_id):
                gap = _repair_projection_gap(job_dir, existing, **scope)
                if not gap["writable"]:
                    raise ConversionManifestAuditError(
                        "REPAIR_COMPENSATION_REFUSED", "补偿前围栏内复核失败，拒绝写入",
                        gap["reason"])
                if not gap["complete"]:
                    existing = _compensate_repair_projection(
                        job_dir, existing, gap, actor=supplied, **scope)
            return {**plan, "applied": False, "reused": True, "compensated": True,
                    "compensation": gap, "repair": existing}
        return {**plan, "applied": False, "reused": True, "repair": existing}
    resume = _resume_stage(preview, existing)
    if not apply:
        plan["next_stage"] = resume["next_stage"]
        plan["allowed"] = resume["allowed"]
        plan["resume_reason"] = resume["reason"]
        return plan
    if not resume["allowed"]:
        raise ConversionManifestAuditError(
            "REPAIR_REFUSED", f"不满足定向修复条件：{preview.get('status')}", resume["reason"])
    acceptable = {str(preview.get("original_digest") or ""),
                  str(existing.get("original_manifest_digest") or ""),
                  str(existing.get("repaired_manifest_digest") or "")} - {""}
    if expected_digest and str(expected_digest).strip().lower() not in acceptable:
        raise ConversionManifestAuditError(
            "REPAIR_DIGEST_CHANGED", "实际摘要与预期的历史摘要不一致，拒绝修复")
    algorithm_id = str(preview.get("algorithm_id") or existing.get("algorithm_id") or "")
    version_id = str(preview.get("version_id") or existing.get("version_id") or "")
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
    stage = str(record.get("stage") or "PRECHECKED")
    manifest_path = Path(str(preview.get("manifest_path") or job_dir / "artifacts" / "manifest.json"))
    # Phase 1 — identity writes under the delivery fence for this exact version.
    # A resume re-validates the same stage evidence inside the fence instead of
    # trusting the pre-fence read.
    if stage in {"PRECHECKED", "BACKUP_COMPLETE", _MANIFEST_WRITE_STAGE, "MANIFEST_UPDATED"}:
        with model_delivery_version_fence(data_dir, project_id, algorithm_id, version_id):
            # Re-read the operation record under the lock: the pre-fence read can
            # already be stale if another operator advanced or replaced it.
            fenced_record = load_repair_record(job_dir, operation_id)
            if fenced_record:
                _assert_record_identity(job_dir, fenced_record, project_id=project_id,
                                        algorithm_id=algorithm_id, version_id=version_id)
                if fenced_record.get("stage") == "REPAIR_COMPLETE":
                    return {**plan, "applied": False, "reused": True, "repair": fenced_record}
                record = fenced_record
                stage = str(record.get("stage") or stage)
            fresh = audit_job(job_dir, data_dir=data_dir, project_id=project_id)
            fenced = _resume_stage(fresh, record)
            if not fenced["allowed"]:
                raise ConversionManifestAuditError(
                    "REPAIR_REFUSED", f"围栏内复核状态变为 {fresh.get('status')}", fenced["reason"])
            manifest = _read_json(manifest_path)
            # The persisted original digest always wins: on a resume the current
            # manifest is already sealed, so ``fresh.original_digest`` is the NEW
            # digest and must never overwrite the historical identity.
            record = _record_stage(
                job_dir, record, "PRECHECKED",
                original_manifest_digest=str(
                    record.get("original_manifest_digest")
                    or fresh.get("original_digest") or ""),
                legacy_digest=str(record.get("legacy_digest")
                                  or fresh.get("legacy_digest") or ""),
                repair_mode=str(record.get("repair_mode") or fresh.get("repair_mode") or ""),
                summary={"time_evidence": fresh.get("time_evidence")})
            original_digest = str(record.get("original_manifest_digest") or "")
            current_job_digest = str(_read_json(job_dir / "job.json").get("manifest_digest") or "")
            backup = _backup_state(job_dir, operation_id,
                                   expected_original_digest=original_digest,
                                   stale_job_digest="" if stage not in {"PRECHECKED", "BACKUP_COMPLETE"}
                                   else current_job_digest)
            if not backup["complete"]:
                # Rewrite only when nothing trustworthy exists; an existing but
                # inconsistent backup is never silently replaced.
                if (repair_root(job_dir, operation_id) / "backup" / "manifest.json").is_file():
                    raise ConversionManifestAuditError(
                        "REPAIR_BACKUP_INCONSISTENT",
                        "既有备份无法复现原始历史摘要，拒绝覆盖或继续修复",
                        backup["reason"])
                created = _backup(job_dir, record, manifest_path, manifest)
                record = _record_stage(job_dir, record, "BACKUP_COMPLETE", **created)
                backup = _backup_state(job_dir, operation_id,
                                       expected_original_digest=original_digest)
                if not backup["complete"]:
                    raise ConversionManifestAuditError(
                        "REPAIR_BACKUP_INCOMPLETE", "原始 Manifest 与 job.json 备份不完整",
                        backup["reason"])
            else:
                record = _record_stage(job_dir, record, "BACKUP_COMPLETE")
            if fresh.get("status") == KNOWN_PRODUCER_ORDER_BUG:
                digest = source_manifest_digest(manifest)
                intent = str(record.get("expected_manifest_digest") or "").strip().lower()
                if intent and intent != digest:
                    raise ConversionManifestAuditError(
                        "REPAIR_WRITE_INTENT_MISMATCH",
                        "重新计算的摘要与本操作已持久化的写入意图不一致，拒绝覆盖 Manifest",
                        f"intent={intent}; recomputed={digest}")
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
                    raise ConversionManifestAuditError(
                        "REPAIR_SELF_CHECK_FAILED", str(outcome.get("reason") or "修复后自校验失败"))
                # Persist the intent BEFORE the manifest replacement: a crash
                # after the write but before the stage receipt then still proves
                # exactly which digest this operation is allowed to recover.
                record = _record_stage(
                    job_dir, record, _MANIFEST_WRITE_STAGE,
                    expected_manifest_digest=digest,
                    manifest_write={"path": str(manifest_path), "digest": digest,
                                    "state": "intent_persisted"})
                _write_json(manifest_path, manifest)
                persisted = _read_json(manifest_path)
                if str(persisted.get("manifest_digest") or "").strip().lower() != digest:
                    raise ConversionManifestAuditError(
                        "REPAIR_WRITE_UNCONFIRMED",
                        "Manifest 写入后未能确认落盘内容与预期摘要一致")
                record = _record_stage(job_dir, record, "MANIFEST_UPDATED",
                                       repaired_manifest_digest=digest,
                                       manifest_write={"path": str(manifest_path),
                                                       "digest": digest,
                                                       "state": "verified"})
            else:
                digest = str(manifest.get("manifest_digest") or "")
                intent = str(record.get("expected_manifest_digest") or "").strip().lower()
                if intent and digest.strip().lower() != intent:
                    raise ConversionManifestAuditError(
                        "REPAIR_WRITE_INTENT_MISMATCH",
                        "当前 Manifest 摘要与本操作记录的写入意图不一致，拒绝续跑",
                        f"intent={intent}; current={digest}")
                record = _record_stage(job_dir, record, "MANIFEST_UPDATED",
                                       repaired_manifest_digest=digest,
                                       note="manifest 已由同一 repair 封存，仅补写派生指针")
            job_file = job_dir / "job.json"
            job = _read_json(job_file)
            if str(job.get("manifest_digest") or "").strip().lower() != digest.lower():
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
            stage = "JOB_UPDATED"
    # Phase 2 — the artifact owner registers this job's artifacts under its own
    # fence. A failure keeps the operation at JOB_UPDATED so the same repair_id
    # can resume without re-sealing or re-deriving anything.
    if stage in {"JOB_UPDATED", "ARTIFACT_RECONCILED"}:
        try:
            from .model_artifacts import refresh_conversion_artifact_registration

            registration = refresh_conversion_artifact_registration(
                data_dir=Path(data_dir), project_id=project_id, algorithm_id=algorithm_id,
                version_id=version_id, conversion_job_id=job_dir.name)
        except Exception as error:  # must not fake a reconciled artifact
            _record_stage(job_dir, record, "JOB_UPDATED", artifact_reconcile_error=str(error))
            raise ConversionManifestAuditError(
                "REPAIR_ARTIFACT_RECONCILE_FAILED",
                "manifest 已重新封存，但 Artifact 登记失败，请按同一 repair_id 重试",
                str(error)) from error
        # Only a real registration of THIS job's deliverable may complete the
        # repair. ``no_matching_artifacts``/``version_missing``/``version_retired``
        # and an unknown status are all unfinished, never a silent success.
        manifest = _read_json(manifest_path)
        target = str(manifest.get("target", {}).get("kind") if isinstance(manifest.get("target"), Mapping)
                     else preview.get("target") or "")
        deliverable = _registration_deliverable(registration, manifest, target)
        status_value = str(registration.get("status") or "")
        if status_value != "registered" or not deliverable["satisfied"]:
            reason = str(registration.get("reason") or deliverable["reason"]
                         or f"Artifact 登记状态 {status_value or 'unknown'} 未完成")
            _record_stage(job_dir, record, "JOB_UPDATED",
                          artifact_registration=dict(registration),
                          artifact_reconcile_error=reason,
                          required_deliverable=deliverable)
            raise ConversionManifestAuditError(
                "REPAIR_ARTIFACT_REGISTRATION_INCOMPLETE",
                "manifest 已重新封存，但本次转换产物尚未取得正式 Artifact 登记，"
                "修复保持未完成，请按同一 repair_id 重试",
                reason)
        record = _record_stage(job_dir, record, "ARTIFACT_RECONCILED",
                               artifact_registration=dict(registration),
                               registered_deliverable_ids=list(deliverable["matched"]))
        _sync_job_repair_stage(job_dir, operation_id, "ARTIFACT_RECONCILED")
    final = audit_job(job_dir, data_dir=data_dir, project_id=project_id,
                      ignore_open_repair=True)
    if final.get("status") != VALID:
        raise ConversionManifestAuditError(
            "REPAIR_VERIFY_FAILED", f"修复后复核状态为 {final.get('status')}",
            "; ".join(final.get("reasons") or []))
    record = _record_stage(job_dir, record, "REPAIR_COMPLETE",
                           final_status=VALID,
                           completed_at=datetime.now().astimezone().isoformat())
    _sync_job_repair_stage(job_dir, operation_id, "REPAIR_COMPLETE")
    return {**plan, "applied": True, "repair": record, "final": final}


def _assert_record_identity(job_dir: Path, record: Mapping[str, Any], *, project_id: str,
                            algorithm_id: str, version_id: str) -> None:
    """A repair record may only ever resume the exact identity it was opened for."""
    mismatches = []
    if str(record.get("job_id") or "") != job_dir.name:
        mismatches.append("job")
    if str(record.get("project_id") or "") != str(project_id):
        mismatches.append("project")
    if algorithm_id and str(record.get("algorithm_id") or "") not in {"", algorithm_id}:
        mismatches.append("algorithm")
    if version_id and str(record.get("version_id") or "") not in {"", version_id}:
        mismatches.append("version")
    if mismatches:
        raise ConversionManifestAuditError(
            "REPAIR_RECORD_MISMATCH",
            "修复记录与当前任务身份不一致，拒绝续跑",
            ",".join(mismatches))


def _resume_stage(preview: Mapping[str, Any], record: Mapping[str, Any]) -> dict[str, Any]:
    """Decide whether this operation may run, and from which persisted stage.

    Resume is driven by the persisted stage evidence, never by "the manifest
    looks valid now". A sealed manifest is only accepted when it is the exact
    digest the same operation recorded, and a stale job pointer only when a
    matching repair record and backup prove it.
    """
    stage = str(record.get("stage") or "")
    status = str(preview.get("status") or "")
    if not record:
        if status == KNOWN_PRODUCER_ORDER_BUG:
            return {"allowed": True, "next_stage": "PRECHECKED", "reason": ""}
        return {"allowed": False, "next_stage": "PRECHECKED",
                "reason": "; ".join(preview.get("reasons") or []) or status}
    expected_new = str(record.get("repaired_manifest_digest")
                       or record.get("expected_manifest_digest") or "").strip().lower()
    current = str(preview.get("original_digest") or "").strip().lower()
    if stage == _MANIFEST_WRITE_STAGE:
        # Window: the intent is durable, so exactly one digest may be recovered.
        # Either the write never happened (manifest still unsealed) or it landed
        # with exactly that digest. Anything else is an unexpected change.
        if status == KNOWN_PRODUCER_ORDER_BUG:
            return {"allowed": True, "next_stage": "MANIFEST_UPDATED", "reason": ""}
        if status in {VALID, REPAIR_PARTIAL} and expected_new and current == expected_new:
            return {"allowed": True, "next_stage": "MANIFEST_UPDATED", "reason": ""}
        return {"allowed": False, "next_stage": stage,
                "reason": "当前 Manifest 内容与此前持久化的写入意图不一致，拒绝恢复"}
    if stage in {"ARTIFACT_RECONCILED", "REPAIR_COMPLETE"}:
        if expected_new and current == expected_new:
            return {"allowed": True, "next_stage": "REPAIR_COMPLETE", "reason": ""}
        return {"allowed": False, "next_stage": stage,
                "reason": "当前 manifest 摘要与本次修复记录不一致，拒绝续跑"}
    if stage == "JOB_UPDATED":
        # The identity writes are already durable; only the artifact stage may
        # still be pending. Accept the recorded digest or our own stale pointer.
        allowed_status = {VALID, REPAIR_PARTIAL}
        if status in allowed_status and (not expected_new or current == expected_new):
            return {"allowed": True, "next_stage": "ARTIFACT_RECONCILED", "reason": ""}
        return {"allowed": False, "next_stage": stage,
                "reason": "; ".join(preview.get("reasons") or []) or status}
    if stage in {"PRECHECKED", "BACKUP_COMPLETE", "MANIFEST_UPDATED"}:
        if status == KNOWN_PRODUCER_ORDER_BUG:
            return {"allowed": True, "next_stage": "MANIFEST_UPDATED", "reason": ""}
        if status in {VALID, REPAIR_PARTIAL} and expected_new and current == expected_new:
            return {"allowed": True, "next_stage": "JOB_UPDATED", "reason": ""}
        return {"allowed": False, "next_stage": stage,
                "reason": "; ".join(preview.get("reasons") or []) or status}
    return {"allowed": False, "next_stage": stage or "PRECHECKED",
            "reason": f"未知修复阶段：{stage or 'unknown'}"}
