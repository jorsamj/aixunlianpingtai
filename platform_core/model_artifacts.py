from __future__ import annotations

import hashlib
import shutil
import json
import mimetypes
import re
import sqlite3
import requests
import tempfile
import uuid
from contextlib import closing, contextmanager
from contextvars import ContextVar
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence
from urllib.parse import quote, urlsplit

from filelock import FileLock, Timeout
from pydantic import BaseModel, Field

from .algorithm_repository import open_retirement_mutation_store
from .algorithms import list_algorithms, resolve_current_version_id
from .conversion import source_manifest_summary, verify_source_manifest_digest
from .sophon_runtime import sophon_missing_tpu_reference_blocks_delivery
from .model_metadata import model_metadata
from .errors import PlatformError
from .secrets import SecretCredentialStore, KeyringSecretStore, secret_ref
from .storage import (
    StorageProviderFactory, StorageSourceRepository, open_default_storage_source_repository,
    storage_source_lifecycle_fence,
)

_active_model_delivery = ContextVar("active_model_delivery", default=None)


def model_delivery_is_reserved(data_dir, project_id, algorithm_id, version_id):
    active = _active_model_delivery.get()
    return bool(active and active[0] == (Path(data_dir).resolve(), project_id, algorithm_id, version_id))


def apply_model_delivery_writeback(data_dir, project_id, algorithm_id, version_id, write):
    if not model_delivery_is_reserved(data_dir, project_id, algorithm_id, version_id):
        raise PlatformError("RESERVATION_REQUIRED", "状态回写需要当前版本预约", version_id, "请通过正式业务入口重试。", 409)
    _, reservation = _active_model_delivery.get()
    path = Path(data_dir) / "projects" / project_id / "algorithms.json"
    store, scope = open_retirement_mutation_store(path)
    return store.apply_delivery_writeback(**scope, reservation=reservation, write=write)


def authorize_model_delivery_effect(data_dir, project_id, algorithm_id, version_id, kind, natural_key, *, request_digest=""):
    if not model_delivery_is_reserved(data_dir, project_id, algorithm_id, version_id):
        raise PlatformError(
            "RESERVATION_REQUIRED", "副作用需要当前版本预约",
            str(natural_key), "请通过正式业务入口重试。", 409,
        )
    _, reservation = _active_model_delivery.get()
    path = Path(data_dir) / "projects" / project_id / "algorithms.json"
    store, scope = open_retirement_mutation_store(path)
    effect_id = uuid.uuid4().hex

    def record(observation=None):
        store.record_delivery_effect(
            **scope, reservation=reservation, effect_id=effect_id,
            kind=kind, natural_key=natural_key, request_digest=request_digest, observation=observation,
        )

    record()
    return record


@contextmanager
def model_delivery_reservation(data_dir, project_id, algorithm_id, version_id, reservation):
    steps = reservation.get("steps") or reservation.get("steps_json") or []
    if (
        not reservation.get("reservation_id") or reservation.get("state") != "ACTIVE"
        or reservation.get("project_id") != project_id or reservation.get("algorithm_id") != algorithm_id
        or f"version:{version_id}" not in steps
    ):
        raise ValueError("Model delivery requires an active retirement reservation")
    identity = (Path(data_dir).resolve(), project_id, algorithm_id, version_id)
    marker = _active_model_delivery.set((identity, {**reservation, "version_id": version_id}))
    try:
        yield
    finally:
        _active_model_delivery.reset(marker)


def _open_repair_evidence(job: Mapping[str, Any], job_dir: Path | None) -> dict[str, Any]:
    """Unfinished or untrustworthy historical repair evidence for one job.

    Two sources are consulted so the delivery block exists before the first
    manifest replacement: the *durable* ``manifest-repair/<operation>/repair.json``
    evidence and its derived ``job.json`` projection. A record that exists but
    cannot be read, cannot be parsed, or carries an inconsistent identity is a
    block, never "no repair".
    """
    projection = job.get("manifest_repair") if isinstance(job.get("manifest_repair"), Mapping) else {}
    if job_dir is not None:
        from .conversion_manifest_audit import (
            REPAIR_EVIDENCE_ABSENT,
            read_repair_evidence,
            repair_evidence_block,
        )

        try:
            evidence = read_repair_evidence(job_dir)
        except Exception as error:  # never silently look like "no repair"
            return {"stage": "REPAIR_STATE_UNREADABLE", "repair_id": "",
                    "reason": str(error)[:300]}
        block = repair_evidence_block(evidence)
        if block:
            return block
        if str(evidence.get("state") or "") != REPAIR_EVIDENCE_ABSENT:
            records = evidence.get("records") or []
            newest_id = str(records[-1].get("repair_id") or "") if records else ""
            projection_id = str(projection.get("repair_id") or "")
            projection_stage = str(projection.get("stage") or "")
            if (projection_stage and projection_stage != "REPAIR_COMPLETE"
                    and (not newest_id or not projection_id or projection_id == newest_id)):
                return {"stage": projection_stage,
                        "repair_id": projection_id or newest_id,
                        "reason": "job.json 投影的修复阶段尚未完成"}
            return {}
    if projection:
        projection_stage = str(projection.get("stage") or "")
        if projection_stage and projection_stage != "REPAIR_COMPLETE":
            return {"stage": projection_stage,
                    "repair_id": str(projection.get("repair_id") or ""),
                    "reason": "job.json 投影的修复阶段尚未完成"}
    return {}


def conversion_completion_rank(metadata, job_id="", sha256=""):
    """Order only timezone-qualified task completion facts; never file mtime."""
    raw=str(metadata.get("finished_at") or "")
    try:
        stamp=datetime.fromisoformat(raw.replace("Z","+00:00"))
        if stamp.tzinfo is None: return None
        return (stamp.timestamp(),str(job_id),str(sha256))
    except (ValueError,TypeError,OverflowError):
        return None


SUCCESSFUL_CONVERSION_STATUSES = {
    "done", "finished", "completed", "success", "succeeded", "partial_success", "blocked_by_hardware",
}

ARTIFACT_OSS_SOURCE_ID = "model_artifact_oss"
ARTIFACT_OSS_SOURCE_NAME = "算法与转换结果 OSS"

_DELIVERABLE_SUFFIXES: dict[str, frozenset[str]] = {
    "onnx": frozenset({".onnx"}),
    "rockchip": frozenset({".rknn"}),
    "tensorrt": frozenset({".engine"}),
    "sophon": frozenset({".bmodel"}),
    "ascend": frozenset({".om"}),
    "cambricon": frozenset({".magicmind", ".mm_model", ".mm"}),
}


def _is_conversion_deliverable(target: str, path: Path) -> bool:
    candidate = Path(path)
    if candidate.name.lower() == "manifest.json":
        return False
    suffixes = _DELIVERABLE_SUFFIXES.get(str(target or "").strip().lower())
    return True if suffixes is None else candidate.suffix.lower() in suffixes


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _numeric_evidence_projection(
    job: Mapping[str, Any] | None, *, project_id: str, algorithm_id: str, version_id: str,
    job_id: str, artifact_sha: str, manifest_digest: str, source_sha: str,
    onnx_sha: str,
) -> dict[str, Any]:
    """Bounded read-only projection of the conversion record's numeric evidence.

    The conversion job stays the single Owner. Published evidence is promoted
    only while its bound conversion identity still equals this artifact's
    current identity; a stale binding is downgraded to explicit unavailable so
    an old verdict is never presented as the current artifact's quality proof.
    """
    job = job if isinstance(job, Mapping) else {}
    numeric_status = str(job.get("numeric_status") or "")
    publication_status = str(job.get("publication_status") or "")
    numeric = job.get("numeric_validation")
    projection: dict[str, Any] = {}
    binding_status = "unavailable"
    if isinstance(numeric, Mapping):
        projection = {key: numeric.get(key) for key in (
            "verification_id", "request_verification_id", "status", "verdict", "raw_verdict",
            "detection_status", "sample_count", "protocol", "hardware_verified", "ground_truth_used",
            "completed_at", "result_ref", "evidence_ref", "content_digest", "identity_digest",
            "identity_status", "binding_status",
        ) if key in numeric}
        bound = numeric.get("identity") if isinstance(numeric.get("identity"), Mapping) else None
        if isinstance(bound, Mapping):
            from .deployment.numeric_consistency import (
                VERIFICATION_IDENTITY_FIELDS, compare_verification_identity,
            )
            current = {
                "project_id": str(project_id or ""),
                "algorithm_id": str(algorithm_id or ""),
                "version_id": str(version_id or ""),
                "conversion_job_id": str(job_id or ""),
                "source_pt_sha256": str(source_sha or ""),
                "onnx_sha256": str(onnx_sha or ""),
                "target_artifact_sha256": str(artifact_sha or ""),
                "manifest_digest": str(manifest_digest or ""),
            }
            current["status"] = "verified" if all(
                str(current.get(key) or "") for key in VERIFICATION_IDENTITY_FIELDS) else "unavailable"
            comparison = compare_verification_identity(bound, current)
            binding_status = comparison["binding_status"]
            projection["binding_status"] = binding_status
            projection["identity_digest"] = str(numeric.get("identity_digest") or "")
            if comparison["stale"]:
                numeric_status = "unavailable"
                publication_status = "blocked_numeric_stale"
                projection["status"] = "stale"
                projection["stale_reason"] = comparison["reason"][:512]
        else:
            projection["binding_status"] = "unavailable"
    return {
        "numeric_status": numeric_status,
        "publication_status": publication_status,
        "numeric_validation": projection,
        "numeric_validation_binding_status": binding_status,
    }


# ---------------------------------------------------------------------------
# N5.3: read-only delivery quality preflight for publish/activation consumers.
# Model SHA, manifest digest, numeric evidence identity/summary, runtime and
# hardware status are all consumed explicitly. Attachment delivery of a legal
# but unverified model stays allowed, but it can never be presented as formal
# activation or as an accepted hardware verification.
# ---------------------------------------------------------------------------
DELIVERY_QUALITY_SCHEMA = "delivery-quality-preflight-v1"
_ORIGINAL_TARGETS = frozenset({"original", "training", "best", "last"})


def _dry_run_operation_guard(
    algorithm: Mapping[str, Any],
    operation_id: str,
    expected_current_version_id: str | None,
    current_version_id: str,
    *,
    action: str,
    target_version_id: str,
) -> dict[str, Any]:
    """Read-only operation_id / stale-request / duplicate guard for dry-runs."""
    operations = algorithm.get("version_operations")
    operations = operations if isinstance(operations, list) else []
    existing = None
    if str(operation_id or ""):
        existing = next(
            (row for row in operations
             if isinstance(row, Mapping) and str(row.get("id") or "") == str(operation_id)),
            None,
        )
    guard: dict[str, Any] = {
        "already_applied": False, "operation_conflict": False,
        "stale_request": False, "code": "", "reason": "",
        "existing_operation_id": str(existing.get("id") or "") if isinstance(existing, Mapping) else "",
    }
    if (expected_current_version_id is not None
            and str(expected_current_version_id) != str(current_version_id)):
        guard.update(
            stale_request=True, code="ALGORITHM_VERSION_CONFLICT",
            reason="请求基于的当前版本已变化，迟到请求必须重新确认，不得按旧版本计划执行",
        )
        return guard
    if isinstance(existing, Mapping):
        same = (str(existing.get("action") or "") == action
                and str(existing.get("to_version_id") or "") == str(target_version_id))
        if same:
            guard.update(
                already_applied=True, code="OPERATION_ALREADY_APPLIED",
                reason="同一 operation_id 已完成，重复请求不得再次变更状态",
            )
        else:
            guard.update(
                operation_conflict=True, code="OPERATION_ID_CONFLICT",
                reason="operation_id 已用于其他操作，拒绝复用",
            )
    return guard


_QUALITY_HASH = re.compile(r"[0-9a-f]{64}")


def _quality_text(value: Any) -> str:
    return str(value or "").strip()


def _quality_hex(value: Any) -> str:
    text = _quality_text(value).lower()
    return text if _QUALITY_HASH.fullmatch(text) else ""


def _quality_safe_id(value: Any) -> str:
    text = _quality_text(value)
    return text if re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", text) and text not in {".", ".."} else ""


def _quality_deployment_roots(data_dir: str | Path, project_id: str) -> list[Path]:
    base = Path(data_dir)
    roots: list[Path] = []
    project = _quality_safe_id(project_id)
    if project:
        roots.extend([
            base / "projects" / project / "deployment",
            base / "projects" / project / "deploy",
        ])
        if base.name == project:
            roots.extend([base / "deployment", base / "deploy"])
    roots.extend([base / "deployment", base / "deploy"])
    roots.append(base)
    unique: list[Path] = []
    seen: set[str] = set()
    for root in roots:
        key = str(root)
        if key not in seen:
            seen.add(key)
            unique.append(root)
    return unique


def _quality_job_version_identity(job: Mapping[str, Any]) -> tuple[set[str], set[str]]:
    algorithms: set[str] = set()
    versions: set[str] = set()
    for node in (job.get("source_trace"), job.get("source_meta"), job):
        if not isinstance(node, Mapping):
            continue
        algorithm = _quality_text(node.get("algorithm_id"))
        version = _quality_text(node.get("version_id"))
        if algorithm:
            algorithms.add(algorithm)
        if version:
            versions.add(version)
    source_id = _quality_text(job.get("source_id"))
    trace = job.get("source_trace")
    if isinstance(trace, Mapping) and _quality_text(trace.get("source_id")):
        source_id = _quality_text(trace.get("source_id"))
    if source_id.startswith("version::"):
        parts = source_id.split("::")
        if len(parts) == 3 and parts[1] and parts[2]:
            algorithms.add(parts[1])
            versions.add(parts[2])
    return algorithms, versions


def _quality_output_shas(records: Any, predicate) -> set[str]:
    found: set[str] = set()
    for row in records or []:
        if not isinstance(row, Mapping):
            continue
        name = _quality_text(row.get("name")) or Path(_quality_text(row.get("path"))).name
        path = _quality_text(row.get("path"))
        if predicate(name, path):
            digest = _quality_hex(row.get("sha256"))
            if digest:
                found.add(digest)
    return found


def _quality_authority(
    data_dir: str | Path,
    artifact: Mapping[str, Any],
    metadata: Mapping[str, Any],
) -> dict[str, Any]:
    """Resolve the authoritative conversion identity behind one artifact row."""
    project = _quality_text(artifact.get("project_id"))
    algorithm = _quality_text(artifact.get("algorithm_id"))
    version = _quality_text(artifact.get("version_id"))
    job_id = _quality_text(artifact.get("conversion_job_id"))
    target = _quality_text(artifact.get("target")).lower()
    artifact_sha = _quality_hex(artifact.get("sha256"))
    missing: list[str] = []
    conflicts: list[str] = []
    job: Mapping[str, Any] | None = None
    job_dir: Path | None = None
    deployment_root: Path | None = None
    job_reason = ""
    roots = _quality_deployment_roots(data_dir, project)
    if not all((project, algorithm, version, job_id)):
        missing.append("IDENTITY_FIELDS_MISSING")
    if job_id and not _quality_safe_id(job_id):
        conflicts.append("CONVERSION_RECORD_IDENTITY_MISMATCH")
    elif job_id:
        for root in roots:
            try:
                candidate_dir = (root / "jobs" / job_id).resolve()
                candidate_dir.relative_to(root.resolve())
            except (OSError, RuntimeError, ValueError):
                continue
            candidate = candidate_dir / "job.json"
            if not candidate.is_file():
                continue
            loaded = _json_load(candidate, None)
            if not isinstance(loaded, dict):
                job_reason = "CONVERSION_RECORD_UNREADABLE"
                break
            if _quality_text(loaded.get("id")) and _quality_text(loaded.get("id")) != job_id:
                conflicts.append("CONVERSION_RECORD_IDENTITY_MISMATCH")
                break
            if _quality_text(loaded.get("project_id")) and project and _quality_text(loaded.get("project_id")) != project:
                conflicts.append("CONVERSION_RECORD_IDENTITY_MISMATCH")
                break
            job = loaded
            job_dir = candidate_dir
            deployment_root = root
            break
        if job is None and not job_reason and "CONVERSION_RECORD_IDENTITY_MISMATCH" not in conflicts:
            job_reason = "CONVERSION_RECORD_UNAVAILABLE"
        if job_reason:
            missing.append(job_reason)
        if job is not None:
            algorithms, versions = _quality_job_version_identity(job)
            if len(algorithms) > 1 or len(versions) > 1:
                conflicts.append("CONVERSION_RECORD_IDENTITY_MISMATCH")
            if algorithm and algorithms and algorithms != {algorithm}:
                conflicts.append("CONVERSION_RECORD_IDENTITY_MISMATCH")
            if version and versions and versions != {version}:
                conflicts.append("CONVERSION_RECORD_IDENTITY_MISMATCH")
            job_target = _quality_text(job.get("target")).lower()
            if target and job_target and target != job_target:
                conflicts.append("CONVERSION_RECORD_IDENTITY_MISMATCH")
    manifest: Mapping[str, Any] | None = None
    manifest_digest = ""
    source_sha = ""
    onnx_sha = ""
    target_sha = ""
    job_dir = job_dir
    if job is not None and job_dir is not None:
        trace = job.get("source_trace")
        trace = trace if isinstance(trace, Mapping) else {}
        source_sha = _quality_hex(trace.get("sha256"))
        if trace.get("sha256") and not source_sha:
            conflicts.append("SOURCE_PT_SHA_INVALID")
        manifest_path = _quality_text(job.get("manifest_path"))
        resolved_manifest: Path | None = None
        if manifest_path:
            candidate_manifest = Path(manifest_path)
            if not candidate_manifest.is_absolute():
                candidate_manifest = job_dir / candidate_manifest
            try:
                resolved_manifest = candidate_manifest.resolve()
                resolved_manifest.relative_to(job_dir.resolve())
            except (OSError, RuntimeError, ValueError):
                conflicts.append("MANIFEST_PATH_INVALID")
                resolved_manifest = None
        else:
            fallback = (job_dir / "artifacts" / "manifest.json").resolve()
            try:
                fallback.relative_to(job_dir.resolve())
                if fallback.is_file():
                    resolved_manifest = fallback
            except (OSError, RuntimeError, ValueError):
                resolved_manifest = None
        if resolved_manifest is not None and resolved_manifest.is_file():
            loaded_manifest = _json_load(resolved_manifest, None)
            if not isinstance(loaded_manifest, dict):
                conflicts.append("MANIFEST_UNREADABLE")
            else:
                manifest = loaded_manifest
        elif manifest_path and resolved_manifest is not None:
            missing.append("MANIFEST_UNAVAILABLE")
        job_manifest_digest = _quality_hex(job.get("manifest_digest"))
        manifest_recorded = ""
        if manifest is not None:
            integrity = verify_source_manifest_digest(manifest)
            recorded = _quality_hex(manifest.get("manifest_digest"))
            if integrity.get("present") and not integrity.get("valid"):
                conflicts.append("MANIFEST_DIGEST_MISMATCH")
            elif integrity.get("valid"):
                manifest_recorded = recorded
            if job_manifest_digest and manifest_recorded and job_manifest_digest != manifest_recorded:
                conflicts.append("MANIFEST_DIGEST_CONFLICT")
            manifest_digest = manifest_recorded or job_manifest_digest
            manifest_job = _quality_text(manifest.get("job_id"))
            if manifest_job and manifest_job != job_id:
                conflicts.append("MANIFEST_JOB_IDENTITY_MISMATCH")
            source_block = manifest.get("source")
            if isinstance(source_block, Mapping):
                manifest_source = _quality_hex(source_block.get("sha256"))
                if manifest_source and source_sha and manifest_source != source_sha:
                    conflicts.append("MANIFEST_SOURCE_SHA_MISMATCH")
        else:
            manifest_digest = job_manifest_digest
        artifact_manifest_digest = _quality_hex(metadata.get("manifest_digest"))
        if manifest_digest and artifact_manifest_digest and manifest_digest != artifact_manifest_digest:
            conflicts.append("MANIFEST_DIGEST_CONFLICT")
        artifact_source = _quality_hex(metadata.get("source_sha256"))
        if source_sha and artifact_source and source_sha != artifact_source:
            conflicts.append("SOURCE_ARTIFACT_IDENTITY_MISMATCH")
        file_name = Path(_quality_text(artifact.get("file_name"))).name
        source_path = _quality_text(artifact.get("source_path"))
        resolved_source: Path | None = None
        if source_path:
            try:
                resolved_source = Path(source_path).resolve()
            except (OSError, RuntimeError):
                resolved_source = None

        def matches_artifact(name: str, path: str) -> bool:
            if file_name and name == file_name:
                return True
            if path and resolved_source is not None:
                try:
                    if Path(path).resolve() == resolved_source:
                        return True
                except (OSError, RuntimeError):
                    pass
            return False

        manifest_outputs = manifest.get("outputs") if isinstance(manifest, Mapping) else []
        job_outputs = job.get("outputs") if isinstance(job, Mapping) else []
        target_shas = _quality_output_shas(manifest_outputs, matches_artifact) | _quality_output_shas(job_outputs, matches_artifact)
        if not target_shas:
            if target == "onnx":
                target_shas = _quality_output_shas(manifest_outputs, lambda name, path: name.lower().endswith(".onnx")) | _quality_output_shas(job_outputs, lambda name, path: name.lower().endswith(".onnx"))
            else:
                target_shas = _quality_output_shas(manifest_outputs, lambda name, path: bool(name) and not name.lower().endswith((".onnx", ".json", ".yml", ".yaml"))) | _quality_output_shas(job_outputs, lambda name, path: bool(name) and not name.lower().endswith((".onnx", ".json", ".yml", ".yaml")))
        if len(target_shas) > 1:
            conflicts.append("TARGET_ARTIFACT_SHA_CONFLICT")
        elif len(target_shas) == 1:
            target_sha = next(iter(target_shas))
        onnx_shas = _quality_output_shas(manifest_outputs, lambda name, path: name.lower().endswith(".onnx")) | _quality_output_shas(job_outputs, lambda name, path: name.lower().endswith(".onnx"))
        onnx_block = manifest.get("onnx") if isinstance(manifest, Mapping) else None
        if isinstance(onnx_block, Mapping):
            manifest_onnx = _quality_hex(onnx_block.get("sha256"))
            if manifest_onnx:
                onnx_shas.add(manifest_onnx)
        if len(onnx_shas) > 1:
            conflicts.append("ONNX_SHA_CONFLICT")
        elif len(onnx_shas) == 1:
            onnx_sha = next(iter(onnx_shas))
        if target == "onnx" and target_sha and onnx_sha and target_sha != onnx_sha:
            conflicts.append("TARGET_ARTIFACT_SHA_CONFLICT")
        if target == "onnx" and not target_sha and onnx_sha:
            target_sha = onnx_sha
        if not source_sha:
            missing.append("IDENTITY_FIELDS_MISSING")
        if not onnx_sha:
            missing.append("IDENTITY_FIELDS_MISSING")
        if not target_sha:
            missing.append("IDENTITY_FIELDS_MISSING")
        if not manifest_digest:
            missing.append("IDENTITY_FIELDS_MISSING")
        if artifact_sha and target_sha and artifact_sha != target_sha:
            conflicts.append("MODEL_SHA_MISMATCH")
    else:
        if job is None and not job_reason and "CONVERSION_RECORD_IDENTITY_MISMATCH" not in conflicts and job_id:
            missing.append("CONVERSION_RECORD_UNAVAILABLE")
        if not artifact_sha:
            missing.append("MODEL_SHA_INVALID")
    expected_identity = {
        "project_id": project,
        "algorithm_id": algorithm,
        "version_id": version,
        "conversion_job_id": job_id,
        "source_pt_sha256": source_sha,
        "onnx_sha256": onnx_sha,
        "target_artifact_sha256": target_sha,
        "manifest_digest": manifest_digest,
    }
    entrance_root = deployment_root
    if entrance_root is None:
        entrance_root = roots[-1]
    return {
        "job": job,
        "job_dir": job_dir,
        "deployment_root": entrance_root,
        "manifest": manifest,
        "expected_identity": expected_identity,
        "identity_missing": list(dict.fromkeys(missing)),
        "identity_conflicts": list(dict.fromkeys(conflicts)),
    }


def _quality_hardware_verified(job: Mapping[str, Any] | None, manifest: Mapping[str, Any] | None, artifact: Mapping[str, Any]) -> bool:
    if not isinstance(job, Mapping) or not isinstance(manifest, Mapping):
        return False
    target = _quality_text(artifact.get("target")).lower()
    if target not in {"rockchip", "rknn"}:
        return False
    if job.get("hardware_verified") is not True or manifest.get("hardware_verified") is not True:
        return False
    job_verification = job.get("hardware_verification")
    manifest_verification = manifest.get("hardware_verification")
    if not isinstance(manifest_verification, Mapping):
        return False
    if job_verification is not None and not isinstance(job_verification, Mapping):
        return False
    if isinstance(job_verification, Mapping):
        for field in ("task_id", "node_id", "model_sha256"):
            if not _quality_text(manifest_verification.get(field)) or _quality_text(job_verification.get(field)) != _quality_text(manifest_verification.get(field)):
                return False
    else:
        for field in ("task_id", "node_id", "model_sha256"):
            if not _quality_text(manifest_verification.get(field)):
                return False
    artifact_sha = _quality_hex(artifact.get("sha256"))
    if not artifact_sha or _quality_hex(manifest_verification.get("model_sha256")) != artifact_sha:
        return False
    size = artifact.get("size_bytes")
    verified_size = manifest_verification.get("model_size_bytes")
    if verified_size is not None:
        try:
            if type(size) is not int or int(size) != int(verified_size):
                return False
        except (TypeError, ValueError):
            return False
    chip = _quality_text(manifest_verification.get("chip")).lower()
    params = job.get("params") if isinstance(job.get("params"), Mapping) else {}
    job_chip = _quality_text(params.get("chip") or params.get("soc_version")).lower()
    if not chip or (job_chip and chip != job_chip):
        return False
    if not _quality_text(manifest_verification.get("verified_at")):
        return False
    return True


def delivery_artifact_quality_preflight(
    data_dir: str | Path, artifact: Mapping[str, Any],
) -> dict[str, Any]:
    """Fail-closed, read-only delivery-quality preflight for one artifact row.

    Never mutates state, never contacts a device or external platform. Returns
    ``formal_activation_eligible`` only when every consumed identity (model
    bytes SHA, conversion identity, manifest digest) and the immutable numeric
    evidence are all readable, current and mutually bound; otherwise the row is
    explicitly an ``UNVERIFIED_ATTACHMENT`` whose archive/download delivery
    remains allowed.
    """
    artifact = artifact if isinstance(artifact, Mapping) else {}
    metadata = artifact.get("metadata") if isinstance(artifact.get("metadata"), Mapping) else {}
    target = str(artifact.get("target") or "").strip().lower()
    original = target in _ORIGINAL_TARGETS
    model_sha = str(artifact.get("sha256") or "").strip().lower()
    manifest_digest = str(metadata.get("manifest_digest") or "").strip().lower()
    integrity_status = str(metadata.get("manifest_integrity_status") or "unverified")
    conversion_identity_verified = metadata.get("conversion_identity_verified") is True
    runtime_verified = metadata.get("runtime_verified") is True
    hardware_verified = False
    numeric = metadata.get("numeric_validation") if isinstance(metadata.get("numeric_validation"), Mapping) else {}
    numeric_status = str(metadata.get("numeric_status") or "unavailable")
    reasons: list[str] = []
    detail: dict[str, Any] = {}
    model_present = False
    model_sha_matches = False
    try:
        source_path = Path(str(artifact.get("source_path") or ""))
        if str(artifact.get("source_path") or "").strip() and source_path.is_file() and model_sha:
            model_present = True
            model_sha_matches = _sha256(source_path) == model_sha
    except (OSError, ValueError):
        model_present = False
    if not model_present:
        reasons.append("MODEL_BYTES_MISSING")
    elif not model_sha_matches:
        reasons.append("MODEL_SHA_MISMATCH")
    numeric_evidence: dict[str, Any] = {}
    numeric_eligible = False
    identity_conflict = False
    if not original:
        authority = _quality_authority(data_dir, artifact, metadata)
        expected_identity = authority["expected_identity"]
        if (
            authority["job"] is not None
            and authority["manifest"] is not None
            and model_present
            and model_sha_matches
            and not authority["identity_conflicts"]
        ):
            hardware_verified = _quality_hardware_verified(authority["job"], authority["manifest"], artifact)
        if target == "cambricon":
            reasons.append("CAMBRICON_FORMAL_DELIVERY_UNAVAILABLE")
        if not conversion_identity_verified:
            reasons.append("CONVERSION_IDENTITY_UNVERIFIED")
        if integrity_status != "digest_verified" or not manifest_digest:
            reasons.append("MANIFEST_DIGEST_UNVERIFIED")
        reasons.extend(authority["identity_missing"])
        reasons.extend(authority["identity_conflicts"])
        identity_conflict = bool(authority["identity_conflicts"]) or any(
            reason in {"MODEL_SHA_MISMATCH", "MANIFEST_DIGEST_MISMATCH", "MANIFEST_DIGEST_CONFLICT"}
            for reason in authority["identity_conflicts"]
        )
        evidence_ref = str(numeric.get("evidence_ref") or "").strip()
        if not evidence_ref:
            reasons.append("NUMERIC_EVIDENCE_MISSING")
            if numeric_status == "consistent":
                reasons.append("NUMERIC_STATUS_WITHOUT_EVIDENCE")
        else:
            try:
                from .deployment.numeric_consistency import (
                    assert_delivery_quality_eligibility, evidence_path_from_ref,
                )
                evidence_roots: list[Path] = []
                root = authority.get("deployment_root")
                if isinstance(root, Path):
                    evidence_roots.append(root)
                for candidate_root in _quality_deployment_roots(
                    data_dir, str(artifact.get("project_id") or ""),
                ):
                    if candidate_root not in evidence_roots:
                        evidence_roots.append(candidate_root)
                path = None
                for evidence_root in evidence_roots:
                    candidate_path = evidence_path_from_ref(evidence_root, evidence_ref)
                    if candidate_path is None:
                        continue
                    if path is None or candidate_path.is_file():
                        path = candidate_path
                    if candidate_path.is_file():
                        break
                directory = path.parent.parent if path is not None else None
                verdict = (assert_delivery_quality_eligibility(
                               directory, expected_identity=expected_identity)
                           if directory is not None else {
                               "eligible": False, "code": "EVIDENCE_REF_UNSAFE",
                               "reasons": ["证据引用路径越界"], "verification_id": "",
                               "content_digest": "", "evidence_status": "unavailable"})
                numeric_evidence = {
                    "eligible": bool(verdict.get("eligible")),
                    "code": str(verdict.get("code") or ""),
                    "reasons": list(verdict.get("reasons") or [])[:8],
                    "verification_id": str(verdict.get("verification_id") or ""),
                    "content_digest": str(verdict.get("content_digest") or ""),
                    "evidence_ref": evidence_ref,
                    "verdict": str(verdict.get("verdict") or "unavailable"),
                    "detection_status": str(verdict.get("detection_status") or "unavailable"),
                    "sample_count": verdict.get("sample_count"),
                    "binding_status": str(verdict.get("binding_status") or "unavailable"),
                    "identity_status": str(verdict.get("identity_status") or "unavailable"),
                    "manifest_digest": str(verdict.get("manifest_digest") or ""),
                }
                numeric_eligible = numeric_evidence["eligible"]
                bound_id = str(numeric.get("verification_id") or "")
                if numeric_evidence["verification_id"] and bound_id and \
                        bound_id != numeric_evidence["verification_id"]:
                    numeric_eligible = False
                    reasons.append("PROJECTION_BINDING_MISMATCH")
                bound_digest = str(numeric.get("content_digest") or "")
                if numeric_evidence["content_digest"] and bound_digest and \
                        bound_digest != numeric_evidence["content_digest"]:
                    numeric_eligible = False
                    reasons.append("PROJECTION_DIGEST_MISMATCH")
                if not numeric_eligible:
                    verdict_code = str(numeric_evidence["code"] or "NUMERIC_EVIDENCE_NOT_ELIGIBLE")
                    if verdict_code not in reasons:
                        reasons.append(verdict_code)
            except Exception as error:  # noqa: BLE001 - preflight never breaks delivery
                numeric_evidence = {"eligible": False, "code": "ELIGIBILITY_CHECK_FAILED",
                                    "reasons": [f"{type(error).__name__}: {error}"[:300]]}
                reasons.append("ELIGIBILITY_CHECK_FAILED")
        if not runtime_verified:
            reasons.append("RUNTIME_VERIFICATION_UNAVAILABLE")
    formal_activation_eligible = not original and not reasons and numeric_eligible
    if original:
        formal_activation_eligible = not reasons
    trusted_remote = (
        metadata.get("object_identity_verified") is True
        and bool(artifact.get("object_key"))
        and str(artifact.get("storage_status") or "").upper() == "UPLOADED"
    )
    deliverable_identity = (model_present and model_sha_matches) or (trusted_remote and not model_present)
    attachment_allowed = bool(
        target != "cambricon"
        and not identity_conflict
        and deliverable_identity
    )
    detail.update({
        "schema": DELIVERY_QUALITY_SCHEMA,
        "target": target,
        "numeric_required": not original,
        "model_sha256": model_sha,
        "model_sha_matches": model_sha_matches,
        "model_bytes_present": model_present,
        "manifest_digest": manifest_digest,
        "manifest_integrity_status": integrity_status,
        "conversion_identity_verified": conversion_identity_verified,
        "numeric_status": numeric_status,
        "numeric_status_alone_is_sufficient": False,
        "numeric_evidence": numeric_evidence,
        "runtime_verified": runtime_verified,
        "hardware_verified": bool(hardware_verified),
        "hardware_acceptance": "VERIFIED" if hardware_verified else "NOT_VERIFIED",
        "present_as_hardware_accepted": bool(hardware_verified),
        "formal_activation_eligible": bool(formal_activation_eligible),
        "present_as_formal_activation": bool(formal_activation_eligible),
        "attachment_delivery_allowed": attachment_allowed,
        "delivery_presentation": (
            "FORMAL_ACTIVATION" if formal_activation_eligible else "UNVERIFIED_ATTACHMENT"
        ),
        "code": reasons[0] if reasons else "",
        "reasons": list(dict.fromkeys(reasons)),
    })
    return detail



def _safe_segment(value: Any, fallback: str = "item") -> str:
    import re
    text = re.sub(r"[^A-Za-z0-9._-]+", "-", str(value or "").strip()).strip("-._")
    return (text or fallback)[:120]


@contextmanager
def model_delivery_version_fence(
    data_dir: str | Path,
    project_id: str,
    algorithm_id: str,
    version_id: str,
    *,
    timeout: float = 120.0,
):
    """Cross-process fence for one algorithm-version delivery lifecycle."""
    identity = hashlib.sha256(
        f"{project_id}:{algorithm_id}:{version_id}".encode("utf-8")
    ).hexdigest()[:32]
    root = Path(data_dir) / "model_artifacts" / "version-fences"
    root.mkdir(parents=True, exist_ok=True)
    lock = FileLock(str(root / f"{identity}.lock"), timeout=max(0.0, float(timeout)))
    try:
        lock.acquire()
    except Timeout as error:
        raise PlatformError(
            "MODEL_DELIVERY_VERSION_BUSY",
            "算法版本交付状态正在变更",
            f"project={project_id}; algorithm={algorithm_id}; version={version_id}",
            "请等待当前发布、归档或版本退役事务完成后重试。",
            409,
        ) from error
    try:
        yield
    finally:
        try:
            lock.release()
        except Exception:
            pass


@contextmanager
def conversion_catalog_fence(data_dir, *, timeout=30):
    """Serialize dictionary identity changes with conversion admission and binding writes."""
    root=Path(data_dir)/"model_artifacts"
    root.mkdir(parents=True,exist_ok=True)
    try:
        with FileLock(str(root/".conversion-catalog.lock"),timeout=timeout): yield
    except Timeout as error:
        raise PlatformError("CATALOG_BUSY","厂商芯片配置正在变更","", "请稍后重试同一操作。",409) from error


def _json_load(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


class ModelArtifactConfigPayload(BaseModel):
    storage_source_id: str = ""
    root_prefix: str = ""
    # Read-only migration input for callers that have not yet moved to
    # root_prefix. New durable config writes only root_prefix.
    object_prefix: str = ""
    # Legacy request compatibility only. Stable public URL now belongs to the
    # selected StorageSource and is never written to artifact binding config.
    public_base_url: str = ""
    auto_upload_enabled: bool = True


class StorageTestPayload(BaseModel):
    storage_source_id: str
    public_base_url: str = ""


class ArtifactOSSConfigPayload(BaseModel):
    endpoint: str
    bucket: str
    access_key_id: str = ""
    access_key_secret: str = ""
    public_base_url: str = ""
    root_prefix: str = "changlian-ai/artifacts"


DEFAULT_CONFIG: dict[str, Any] = {
    "schema_version": 3,
    "storage_source_id": "",
    "root_prefix": "changlian-ai/artifacts",
    "auto_upload_enabled": True,
    "updated_at": None,
}


def _normalize_artifact_oss_endpoint(value: Any, bucket: Any) -> str:
    text = str(value or "").strip().rstrip("/")
    if not text:
        return ""
    if "://" not in text:
        text = "https://" + text
    try:
        parsed = urlsplit(text)
        hostname = parsed.hostname
        parsed_port = parsed.port  # Access validates invalid/non-numeric ports.
    except ValueError as error:
        raise PlatformError(
            "MODEL_ARTIFACT_OSS_ENDPOINT_INVALID",
            "算法产物 OSS Endpoint 格式不正确",
            "Endpoint 主机名或端口无效。",
            "Endpoint 请填写区域服务地址，例如 https://oss-cn-hangzhou.aliyuncs.com；Bucket 单独填写。",
            422,
        ) from error
    if parsed.scheme.lower() not in {"http", "https"} or not hostname:
        raise PlatformError(
            "MODEL_ARTIFACT_OSS_ENDPOINT_INVALID",
            "算法产物 OSS Endpoint 格式不正确",
            str(value or ""),
            "Endpoint 请填写区域服务地址，例如 https://oss-cn-hangzhou.aliyuncs.com；Bucket 单独填写。",
            422,
        )
    if parsed.username or parsed.password or parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
        raise PlatformError(
            "MODEL_ARTIFACT_OSS_ENDPOINT_INVALID",
            "算法产物 OSS Endpoint 不能包含对象路径、参数或账号信息",
            str(value or ""),
            "Endpoint 只填写区域服务地址；Bucket 与对象目录请分别填写。",
            422,
        )

    host = str(parsed.hostname or "").strip(".").lower()
    bucket_name = str(bucket or "").strip().lower()
    # oss2.Bucket() adds the Bucket name to a standard OSS endpoint. If the
    # user pastes the Bucket domain here as well, e.g.
    # new24hlink.oss-cn-hangzhou.aliyuncs.com, the SDK would otherwise request
    # new24hlink.new24hlink.oss-cn-hangzhou.aliyuncs.com.
    if bucket_name and host.startswith(bucket_name + "."):
        host = host[len(bucket_name) + 1:]
    port = f":{parsed_port}" if parsed_port is not None else ""
    return f"{parsed.scheme.lower()}://{host}{port}"


def _canonical_prefix(value: Any, default: str = "changlian-ai/artifacts") -> str:
    text = str(value or default).replace("\\", "/").strip().strip("/")
    parts = [part for part in text.split("/") if part]
    if not parts or any(part in {".", ".."} for part in parts):
        raise PlatformError(
            "MODEL_ARTIFACT_ROOT_PREFIX_INVALID",
            "算法产物根目录不合法",
            str(value or ""),
            "请填写 Bucket 内的安全相对目录，例如 changlian-ai/artifacts/。",
            422,
        )
    return "/".join(parts)


def _required_artifact_identity(value: Any, field: str) -> str:
    identity = str(value or "").strip()
    if not identity:
        raise PlatformError(
            "MODEL_ARTIFACT_IDENTITY_REQUIRED",
            "算法产物缺少稳定身份",
            f"{field} 为空",
            "生成正式 Object Key 前必须提供非空 project_id、algorithm_id 和 version_id。",
            422,
        )
    return _safe_segment(identity, field.removesuffix("_id"))


def build_artifact_object_key(
    *,
    root_prefix: str,
    project_id: Any,
    algorithm_id: Any,
    version_id: Any,
    target: Any,
    chip_code: Any = "",
    sha256: Any,
    file_name: Any,
) -> str:
    """Build the final Bucket-relative immutable artifact object key."""
    root = _canonical_prefix(root_prefix)
    stable_project_id = _required_artifact_identity(project_id, "project_id")
    stable_algorithm_id = _required_artifact_identity(algorithm_id, "algorithm_id")
    stable_version_id = _required_artifact_identity(version_id, "version_id")
    normalized_target = str(target or "original").strip().lower()
    normalized_chip = str(chip_code or "").strip().lower()
    if normalized_target in {"original", "training", "best", "last"}:
        artifact_directory = ["training"]
    elif normalized_target == "onnx":
        artifact_directory = ["onnx"]
    elif normalized_target in {"rockchip", "rknn"}:
        if not normalized_chip:
            raise PlatformError(
                "MODEL_ARTIFACT_CHIP_REQUIRED",
                "RKNN 产物缺少芯片身份",
                "chip_code 为空",
                "生成 RKNN Object Key 前必须提供真实芯片型号。",
                422,
            )
        artifact_directory = ["rknn", _safe_segment(normalized_chip, "chip").lower()]
    elif normalized_target in {"report", "reports", "training-report", "metrics"}:
        artifact_directory = ["reports"]
    else:
        artifact_directory = ["conversions", _safe_segment(normalized_target, "artifact").lower()]
        if normalized_chip:
            artifact_directory.append(_safe_segment(normalized_chip, "chip").lower())
    digest = str(sha256 or "").strip().lower()
    if re.fullmatch(r"[0-9a-f]{64}", digest) is None:
        raise PlatformError(
            "MODEL_ARTIFACT_HASH_INVALID",
            "算法产物 SHA256 无效",
            f"sha256={digest or '<empty>'}",
            "生成不可变 Object Key 前必须提供完整的 64 位 hexadecimal SHA256。",
            422,
        )
    immutable_name = f"{digest}-{_safe_segment(Path(str(file_name or 'model.bin')).name, 'model.bin')}"
    return "/".join([
        root,
        "projects", stable_project_id,
        "algorithms", stable_algorithm_id,
        "versions", stable_version_id,
        *artifact_directory,
        immutable_name,
    ])


def build_public_url(public_base_url: Any, object_key: Any) -> str:
    """Join a StorageSource long-lived public root with one final object key."""
    base_url = str(public_base_url or "").strip().rstrip("/")
    key = str(object_key or "").replace("\\", "/").lstrip("/")
    if not base_url or not key:
        return ""
    if not base_url.startswith(("http://", "https://")):
        raise PlatformError(
            "MODEL_ARTIFACT_PUBLIC_URL_INVALID",
            "算法产物长期访问根地址格式不正确",
            base_url,
            "请在 StorageSource 填写以 http:// 或 https:// 开头的 OSS Bucket 域名或 CDN 域名。",
            422,
        )
    return f"{base_url}/{quote(key, safe='/-._~')}"


_SCHEMA = """
CREATE TABLE IF NOT EXISTS model_artifacts (
    artifact_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    algorithm_id TEXT NOT NULL,
    version_id TEXT NOT NULL,
    artifact_kind TEXT NOT NULL,
    target TEXT NOT NULL,
    chip_code TEXT NOT NULL DEFAULT '',
    conversion_job_id TEXT NOT NULL DEFAULT '',
    file_name TEXT NOT NULL,
    source_path TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    storage_source_id TEXT NOT NULL DEFAULT '',
    object_key TEXT NOT NULL DEFAULT '',
    public_url TEXT NOT NULL DEFAULT '',
    storage_status TEXT NOT NULL DEFAULT 'PENDING',
    storage_error TEXT NOT NULL DEFAULT '',
    uploaded_at TEXT,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_model_artifacts_version
ON model_artifacts(project_id, algorithm_id, version_id, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_model_artifacts_storage_status
ON model_artifacts(storage_status, updated_at);
"""


class ModelArtifactRepository:
    def __init__(self, data_dir: str | Path, *, read_only: bool = False):
        self.root = Path(data_dir) / "model_artifacts"
        self.read_only = read_only
        self.db_path = self.root / "artifacts.sqlite3"
        self.config_path = self.root / "config.json"
        self.lock = FileLock(str(self.root / ".config.lock"), timeout=30)
        if read_only:
            return
        self.root.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as database:
            database.executescript(_SCHEMA)
            self._migrate_schema(database)

    @staticmethod
    def _migrate_schema(database: sqlite3.Connection) -> None:
        columns = {
            str(row["name"])
            for row in database.execute("PRAGMA table_info(model_artifacts)").fetchall()
        }
        if "chip_code" not in columns:
            database.execute(
                "ALTER TABLE model_artifacts ADD COLUMN chip_code TEXT NOT NULL DEFAULT ''"
            )
        if "public_url" not in columns:
            database.execute(
                "ALTER TABLE model_artifacts ADD COLUMN public_url TEXT NOT NULL DEFAULT ''"
            )
        rows = database.execute(
            "SELECT artifact_id, chip_code, metadata_json FROM model_artifacts"
        ).fetchall()
        for row in rows:
            if str(row["chip_code"] or "").strip():
                continue
            try:
                metadata = json.loads(str(row["metadata_json"] or "{}"))
            except (TypeError, json.JSONDecodeError):
                metadata = {}
            chip = str(
                metadata.get("chip_code")
                or metadata.get("chip")
                or metadata.get("soc_version")
                or ""
            ).strip().lower()
            if chip:
                database.execute(
                    "UPDATE model_artifacts SET chip_code = ? WHERE artifact_id = ?",
                    (chip, str(row["artifact_id"])),
                )
        database.execute("DROP INDEX IF EXISTS ux_model_artifacts_identity")
        database.execute(
            """
            CREATE UNIQUE INDEX ux_model_artifacts_identity
            ON model_artifacts(
                project_id, algorithm_id, version_id, target, chip_code, sha256
            )
            """
        )
        database.execute(
            """
            CREATE INDEX IF NOT EXISTS ix_model_artifacts_conversion_job
            ON model_artifacts(project_id, conversion_job_id)
            """
        )

    def _connect(self) -> sqlite3.Connection:
        if self.read_only:
            database = sqlite3.connect(self.db_path.resolve().as_uri() + "?mode=ro", uri=True, timeout=5, isolation_level=None)
            database.row_factory = sqlite3.Row
            return database
        database = sqlite3.connect(self.db_path, timeout=5, isolation_level=None)
        database.row_factory = sqlite3.Row
        database.execute("PRAGMA journal_mode=WAL")
        database.execute("PRAGMA busy_timeout=5000")
        return database

    def conversion_catalog(self):
        with closing(self._connect()) as database:
            database.execute("CREATE TABLE IF NOT EXISTS conversion_catalog (id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL, payload_json TEXT NOT NULL)")
            database.execute("CREATE TABLE IF NOT EXISTS conversion_catalog_operations (operation_id TEXT PRIMARY KEY, request_digest TEXT NOT NULL, result_json TEXT NOT NULL, before_json TEXT NOT NULL, after_json TEXT NOT NULL, created_at TEXT NOT NULL)")
            row=database.execute("SELECT revision,payload_json FROM conversion_catalog WHERE id=1").fetchone()
        return {**json.loads(row["payload_json"]),"revision":row["revision"]} if row else {"vendors":[],"chips":[],"revision":0}

    @staticmethod
    def _catalog_snapshot(database):
        row=database.execute("SELECT revision,payload_json FROM conversion_catalog WHERE id=1").fetchone()
        return {**json.loads(row["payload_json"]),"revision":row["revision"]} if row else {"vendors":[],"chips":[],"revision":0}

    @staticmethod
    def _commit_catalog(database, previous, value, *, allow_delete=False, allow_rebind=False):
        from .compute_platform_catalog import validate_conversion_catalog
        clean=validate_conversion_catalog(value)
        for kind in ("vendors","chips"):
            old={r["id"]:r for r in previous[kind]}
            if not allow_delete and set(old)-{r["id"] for r in clean[kind]}:
                raise ValueError("已有字典身份不可删除，请停用以保留历史追溯")
            identity_fields=("template_id",) if kind=="vendors" else ("vendor_id","code","sdk_code")
            for row in clean[kind]:
                prior=old.get(row["id"])
                if not allow_rebind and prior and any(row[k]!=prior[k] for k in identity_fields):
                    raise ValueError("已有字典身份不可改挂，请停用旧条目并创建新身份")
                if not prior or row["name"]!=prior["name"]:
                    name=str(row["name"]).strip().casefold()
                    peers=[r for r in clean[kind] if r["id"]!=row["id"] and (kind=="vendors" or r["vendor_id"]==row["vendor_id"])]
                    if any(str(r["name"]).strip().casefold()==name for r in peers):
                        raise PlatformError("CATALOG_DUPLICATE_NAME","同一范围内名称已存在",str(row["name"]),"请使用不同名称。",409)
        revision=previous["revision"]+1
        database.execute("INSERT INTO conversion_catalog(id,revision,payload_json) VALUES(1,?,?) ON CONFLICT(id) DO UPDATE SET revision=excluded.revision,payload_json=excluded.payload_json",
            (revision,json.dumps(clean,ensure_ascii=False)))
        return {**clean,"revision":revision}

    def save_conversion_catalog(self, payload, *, expected_revision):
        self.conversion_catalog()
        with conversion_catalog_fence(self.root.parent), closing(self._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            previous=self._catalog_snapshot(database)
            if type(expected_revision) is not int or expected_revision!=previous["revision"]:
                raise ValueError("字典revision已变化，请刷新后重试（并发保护）")
            result=self._commit_catalog(database,previous,payload)
            database.commit()
            return result

    def conversion_catalog_references(self, entity, identity, *, diagnostic=False):
        from .conversion_catalog_references import catalog_references
        if entity not in {"vendors","chips"}: raise PlatformError("CATALOG_INVALID_REQUEST","字典类型非法",entity,status_code=422)
        with conversion_catalog_fence(self.root.parent):
            catalog=self.conversion_catalog()
            row=next((r for r in catalog[entity] if r["id"]==identity),None)
            if not row: raise PlatformError("CATALOG_NOT_FOUND","记录不存在",identity,status_code=404)
            try:
                references=catalog_references(self.root.parent,catalog,entity,row)
            except PlatformError as error:
                if not diagnostic or error.code!="CATALOG_REFERENCE_CHECK_FAILED":raise
                references={"check_status":"UNVERIFIED","can_delete":False,"reference_count":None,"references":[],
                    "diagnostic":{"code":error.code,"message":error.message,"detail":error.detail,"solution":error.solution}}
            return {"entity":entity,"id":identity,"revision":catalog["revision"],**({"record":dict(row)} if diagnostic else {}),**references}

    def conversion_catalog_operation(self, operation_id):
        self.conversion_catalog()
        with closing(self._connect()) as database:
            row=database.execute("SELECT * FROM conversion_catalog_operations WHERE operation_id=?",(str(operation_id),)).fetchone()
        if not row: raise PlatformError("CATALOG_OPERATION_NOT_FOUND","未找到已确认的操作回执",str(operation_id),status_code=404)
        return {**json.loads(row["result_json"]),"before":json.loads(row["before_json"]),"after":json.loads(row["after_json"]),"created_at":row["created_at"]}

    def mutate_conversion_catalog(self, payload):
        from .compute_platform_catalog import new_conversion_catalog_record
        from .conversion_catalog_references import catalog_references
        entity=payload.get("entity");action=payload.get("action");operation_id=str(payload.get("operation_id") or "")
        allowed={"entity","action","operation_id","expected_revision","id","record","confirm_delete"}
        if set(payload)-allowed or entity not in {"vendors","chips"} or action not in {"create","update","delete","enable","disable"} or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}",operation_id):
            raise PlatformError("CATALOG_INVALID_REQUEST","字典操作参数非法","需要合法entity/action/operation_id",status_code=422)
        values=payload.get("record") or {}
        if not isinstance(values,dict) or (action not in {"create","update"} and values): raise PlatformError("CATALOG_VALIDATION_FAILED","当前操作配置字段非法","",status_code=422)
        digest=hashlib.sha256(json.dumps(payload,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()
        self.conversion_catalog()
        with conversion_catalog_fence(self.root.parent), closing(self._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            receipt=database.execute("SELECT request_digest,result_json FROM conversion_catalog_operations WHERE operation_id=?",(operation_id,)).fetchone()
            if receipt:
                if receipt["request_digest"]!=digest: raise PlatformError("CATALOG_OPERATION_CONFLICT","同一操作标识不能提交不同内容",operation_id,"请核对原操作回执。",409)
                database.rollback()
                return {**json.loads(receipt["result_json"]),"replayed":True}
            previous=self._catalog_snapshot(database)
            if type(payload.get("expected_revision")) is not int or payload["expected_revision"]!=previous["revision"]:
                raise PlatformError("CATALOG_REVISION_CONFLICT","字典revision已变化，请刷新后重试","", "请重新读取当前记录，禁止覆盖其他用户的修改。",409)
            identity=str(payload.get("id") or "")
            before=next((r for r in previous[entity] if r["id"]==identity),None)
            if action!="create" and not before: raise PlatformError("CATALOG_NOT_FOUND","记录不存在",identity,status_code=404)
            if action=="create" and identity: raise PlatformError("CATALOG_INVALID_REQUEST","新增记录不能指定稳定ID",identity,status_code=422)
            after=None;rebind=False
            if action=="create":
                try: after=new_conversion_catalog_record(previous,entity,values)
                except ValueError as error: raise PlatformError("CATALOG_VALIDATION_FAILED",str(error),"",status_code=422) from error
            elif action=="delete":
                if payload.get("confirm_delete") is not True: raise PlatformError("CATALOG_DELETE_CONFIRMATION_REQUIRED","请确认物理删除","",status_code=422)
            else:
                if "id" in values: raise PlatformError("CATALOG_ID_IMMUTABLE","稳定ID不可修改",identity,status_code=422)
                after={**before,**values}
                if action in {"enable","disable"}: after["enabled"]=action=="enable"
                fields=("template_id",) if entity=="vendors" else ("vendor_id","code","sdk_code")
                rebind=any(after.get(k)!=before.get(k) for k in fields)
            if action=="delete" or rebind:
                refs=catalog_references(self.root.parent,previous,entity,before)
                if not refs["can_delete"]: raise PlatformError("CATALOG_REFERENCED","存在业务引用，不能物理删除或改挂",json.dumps(refs,ensure_ascii=False),refs["solution"],409)
            candidate={"vendors":list(previous["vendors"]),"chips":list(previous["chips"])}
            if action=="create": candidate[entity].append(after)
            else: candidate[entity]=[after if r["id"]==identity else r for r in candidate[entity] if action!="delete" or r["id"]!=identity]
            if after is not None:
                if not isinstance(after.get("name"),str): raise PlatformError("CATALOG_VALIDATION_FAILED","名称必须是文本","",status_code=422)
                after["name"]=after["name"].strip()
            try: saved=self._commit_catalog(database,previous,candidate,allow_delete=action=="delete",allow_rebind=rebind)
            except ValueError as error:
                code="CATALOG_DUPLICATE_CODE" if "编码重复" in str(error) else "CATALOG_VALIDATION_FAILED"
                raise PlatformError(code,str(error),"",status_code=422) from error
            result={"ok":True,"operation_id":operation_id,"entity":entity,"action":action,"id":(after or before)["id"],"item":after,"revision":saved["revision"],"replayed":False}
            database.execute("INSERT INTO conversion_catalog_operations VALUES(?,?,?,?,?,?)",(operation_id,digest,json.dumps(result,ensure_ascii=False),json.dumps(before,ensure_ascii=False),json.dumps(after,ensure_ascii=False),utc_now()))
            database.commit()
            return result


    def config(self) -> dict[str, Any]:
        with self.lock:
            stored = _json_load(self.config_path, {})
        result = dict(DEFAULT_CONFIG)
        if isinstance(stored, dict):
            result.update(stored)
        root_prefix = _canonical_prefix(
            result.get("root_prefix") or result.get("object_prefix") or DEFAULT_CONFIG["root_prefix"]
        )
        result["schema_version"] = 3
        result["root_prefix"] = root_prefix
        # Compatibility read alias only; config.json has one durable owner.
        result["object_prefix"] = root_prefix
        result.pop("public_base_url", None)
        # Model delivery is a platform invariant once a storage source is configured.
        result["auto_upload_enabled"] = True
        return result

    def save_config(self, payload: ModelArtifactConfigPayload) -> dict[str, Any]:
        prefix = _canonical_prefix(payload.root_prefix or payload.object_prefix)
        body = {
            "schema_version": 3,
            "storage_source_id": str(payload.storage_source_id or "").strip(),
            "root_prefix": prefix,
            "auto_upload_enabled": True,
            "updated_at": utc_now(),
        }
        with self.lock:
            temporary = self.config_path.with_suffix(".tmp")
            temporary.write_text(json.dumps(body, ensure_ascii=False, indent=2), encoding="utf-8")
            temporary.replace(self.config_path)
        return self.config()

    def version_display(self, project_id: str, algorithm_id: str, version_id: str) -> dict:
        """Existing registrations only; no discovery, uploads, file hashing or probes."""
        from .model_asset_views import filename, text
        args=(str(project_id),str(algorithm_id),str(version_id))
        with closing(self._connect()) as database:
            database.execute('BEGIN')
            total=database.execute('SELECT COUNT(*) FROM model_artifacts WHERE project_id=? AND algorithm_id=? AND version_id=?',args).fetchone()[0]
            rows=database.execute('SELECT artifact_id,artifact_kind,target,chip_code,conversion_job_id,file_name,sha256,size_bytes,storage_source_id,storage_status,uploaded_at,created_at,updated_at FROM model_artifacts WHERE project_id=? AND algorithm_id=? AND version_id=? ORDER BY created_at DESC,artifact_id LIMIT 20',args).fetchall()
            database.commit()
        return {'items':[{**{key:text(value) for key,value in dict(row).items()},'file_name':filename(row['file_name'])} for row in rows],'total':total,'truncated':total>len(rows)}

    def get(self, artifact_id: str) -> dict[str, Any] | None:
        with closing(self._connect()) as database:
            row = database.execute("SELECT * FROM model_artifacts WHERE artifact_id = ?", (str(artifact_id),)).fetchone()
        return self._public(row) if row else None

    def find_identity(
        self,
        project_id: str,
        algorithm_id: str,
        version_id: str,
        target: str,
        chip_code: str,
        sha256: str,
    ) -> dict[str, Any] | None:
        with closing(self._connect()) as database:
            row = database.execute(
                """
                SELECT * FROM model_artifacts
                WHERE project_id=? AND algorithm_id=? AND version_id=?
                  AND target=? AND chip_code=? AND sha256=?
                """,
                (
                    str(project_id), str(algorithm_id), str(version_id),
                    str(target), str(chip_code or "").strip().lower(),
                    str(sha256 or "").strip().lower(),
                ),
            ).fetchone()
        return self._public(row) if row else None

    def list_by_conversion_job(
        self,
        project_id: str,
        conversion_job_id: str,
    ) -> list[dict[str, Any]]:
        job_id = str(conversion_job_id or "").strip()
        if not job_id:
            return []
        with closing(self._connect()) as database:
            rows = database.execute(
                """
                SELECT * FROM model_artifacts
                WHERE project_id=? AND conversion_job_id=?
                ORDER BY created_at, artifact_id
                """,
                (str(project_id), job_id),
            ).fetchall()
        return [self._public(row) for row in rows]

    @staticmethod
    def _public(row: sqlite3.Row | Mapping[str, Any]) -> dict[str, Any]:
        value = dict(row)
        try:
            value["metadata"] = json.loads(value.pop("metadata_json") or "{}")
        except (TypeError, json.JSONDecodeError):
            value["metadata"] = {}
        return value

    def _refuse_retired_version(
        self, project_id: str, algorithm_id: str, version_id: str,
    ) -> None:
        from .algorithm_repository import refuse_retired_version_mutation

        json_path = self.root.parent / "projects" / str(project_id) / "algorithms.json"
        refuse_retired_version_mutation(json_path, str(algorithm_id), str(version_id))

    def upsert(self, discovered: Mapping[str, Any]) -> dict[str, Any]:
        return self._mutate_index(
            str(discovered["project_id"]), str(discovered["algorithm_id"]), str(discovered["version_id"]),
            str(discovered["artifact_id"]), lambda: self._upsert(discovered),
        )

    def _mutate_index(self, project_id: str, algorithm_id: str, version_id: str, natural_key: str, mutate):
        from .version_retirement_store import issue_delivery_evidence

        self._refuse_retired_version(project_id, algorithm_id, version_id)
        def write_index():
            observe = authorize_model_delivery_effect(
                self.root.parent, project_id, algorithm_id, version_id, "artifact_index", natural_key,
            )
            result = mutate()
            if result.get("artifact_id") and (
                result["project_id"], result["algorithm_id"], result["version_id"],
            ) == (project_id, algorithm_id, version_id):
                observe({"artifact_id": result["artifact_id"], "sha256": result["sha256"],
                         "storage_status": result["storage_status"]})
            return result

        if model_delivery_is_reserved(self.root.parent, project_id, algorithm_id, version_id):
            return write_index()
        path = self.root.parent / "projects" / project_id / "algorithms.json"
        store, scope = open_retirement_mutation_store(path)
        reservation = store.reserve(
            **scope, algorithm_id=algorithm_id, version_id=version_id,
            writer="model_artifact", kind="artifact_index", owner="model_artifact",
            steps=["index", f"version:{version_id}"],
        )
        with model_delivery_reservation(self.root.parent, project_id, algorithm_id, version_id, reservation):
            result = write_index()
        persisted = self.get(str(result.get("artifact_id") or ""))
        if persisted and persisted == result and (
            persisted["project_id"], persisted["algorithm_id"], persisted["version_id"],
        ) == (project_id, algorithm_id, version_id):
            proof = {
                "verdict": "done", "natural_key": persisted["artifact_id"],
                "project_id": project_id, "algorithm_id": algorithm_id, "version_id": version_id,
                "sha256": persisted["sha256"], "storage_status": persisted["storage_status"],
            }
            store.complete_reservation(
                **scope, reservation_id=reservation["reservation_id"], token=reservation["token"],
                evidence=issue_delivery_evidence(reservation, {"index": proof}),
            )
        return result

    def _upsert(self, discovered: Mapping[str, Any]) -> dict[str, Any]:
        stamp = utc_now()
        metadata = dict(discovered.get("metadata") or {})
        chip_code = str(
            discovered.get("chip_code")
            or metadata.get("chip_code")
            or metadata.get("chip")
            or metadata.get("soc_version")
            or ""
        ).strip().lower()
        requested_artifact_id = str(discovered["artifact_id"])
        project_id = str(discovered["project_id"])
        algorithm_id = str(discovered["algorithm_id"])
        version_id = str(discovered["version_id"])
        target = str(discovered.get("target") or "unknown")
        digest = str(discovered["sha256"])
        with closing(self._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            existing = database.execute(
                """
                SELECT artifact_id, metadata_json
                FROM model_artifacts
                WHERE project_id = ? AND algorithm_id = ? AND version_id = ?
                  AND target = ? AND chip_code = ? AND sha256 = ?
                """,
                (project_id, algorithm_id, version_id, target, chip_code, digest),
            ).fetchone()
            if existing is None and target == "original":
                aliases = database.execute("""SELECT artifact_id, metadata_json, source_path FROM model_artifacts
                    WHERE project_id=? AND algorithm_id=? AND version_id=? AND target IN ('training','best','last')
                    AND chip_code=? AND sha256=?""", (project_id,algorithm_id,version_id,chip_code,digest)).fetchall()
                if len(aliases) > 1:
                    primary = [r for r in aliases if str(r["source_path"]) == str(discovered.get("source_path") or "")]
                    if len(primary) == 1:
                        aliases = primary
                if len(aliases) > 1:
                    raise PlatformError("MODEL_ARTIFACT_IDENTITY_AMBIGUOUS", "历史模型身份不唯一", version_id, "请人工核对，禁止复制Artifact。", 409)
                existing = aliases[0] if aliases else None
            if existing is None and database.execute("SELECT 1 FROM model_artifacts WHERE artifact_id=?", (requested_artifact_id,)).fetchone():
                raise PlatformError("MODEL_ARTIFACT_IDENTITY_CONFLICT", "Artifact ID与模型文件身份冲突", requested_artifact_id,
                    "禁止覆盖其他版本、芯片或文件SHA对应的模型记录。", 409)
            artifact_id = (
                str(existing["artifact_id"])
                if existing is not None
                else requested_artifact_id
            )
            # Only the frozen model contract survives a sparse delivery/storage
            # refresh. Other task-owned metadata retains replacement semantics.
            previous = json.loads(existing["metadata_json"] or "{}") if existing is not None else {}
            # External Weight identity may have multiple valid bindings to the
            # same version-scoped physical asset. Each binding keeps its own
            # source fields while the existing byte and storage identity stays unique.
            external_weights = dict(previous.get("external_weight_bindings") or {})
            for source in (previous, metadata):
                if source.get("downloaded_from") != "changlian_external_weight" or not source.get("external_weight_id"):
                    continue
                binding = {key: str(source.get(key) or "") for key in (
                    "cache_scope", "external_product_id", "external_version_id", "external_weight_id",
                    "external_created_at", "external_updated_at", "external_file_name",
                )}
                identity = json.dumps([binding[key] for key in ("cache_scope", "external_version_id", "external_weight_id")])
                external_weights[identity] = binding
            if external_weights:
                metadata["downloaded_from"] = "changlian_external_weight"
                metadata["external_weight_bindings"] = external_weights
            for identity in ("local_vendor_id", "local_chip_id"):
                if previous.get(identity) and metadata.get(identity) and previous[identity] != metadata[identity]:
                    raise PlatformError("MODEL_ARTIFACT_LOCAL_IDENTITY_CONFLICT", "相同文件身份携带冲突的本地厂商或芯片ID", identity,
                                        "保留原资产及发布关系，请核对转换任务身份；禁止覆盖历史元数据。", 409)
            owned = {"tags", "class_mapping", "label_source", "label_validation_status", "label_error", "label_version_id",
                     "image_width", "image_height", "yolo_version", "precision", "conversion_params", "source_artifact_id",
                     "local_vendor_id", "local_chip_id", "sdk_chip_code", "template_id", "template_version", "constraint_id", "resource_id", "sdk_version", "parameter_sources",
                     "manifest_path", "sdk_name", "model_io", "model_validation_status",
                     "source_sha256", "validation_status", "conversion_status", "runtime_verified", "hardware_verified",
                     "snapshot_id", "task_id", "framework", "framework_version", "finished_at", "last_label_conflict", "training_precision", "class_count",
                     "remote_training", "object_identity_verified", "execution_generation", "role", "conversion_identity_verified",
                     # Frozen source-manifest identity and its bounded projection:
                     # a sparse delivery refresh must never erase them, and a later
                     # conflicting identity is still rejected above.
                     "manifest_digest", "manifest_integrity_status", "manifest_legacy", "source_manifest",
                     "numeric_status", "publication_status", "numeric_validation",
                     "numeric_validation_binding_status"}
            for key in owned:
                if metadata.get(key) is None and key in previous:
                    metadata[key] = previous[key]
            old_tags = previous.get("tags")
            new_tags = dict(discovered.get("metadata") or {}).get("tags")
            if old_tags:
                if new_tags and new_tags != old_tags:
                    metadata.update(tags=old_tags, class_mapping=previous.get("class_mapping"), class_count=len(old_tags),
                        label_source=previous.get("label_source", "historical_artifact"),
                        label_validation_status="CONFLICT", label_error="同一模型身份的冻结类别发生冲突，禁止覆盖或自动补齐",
                        last_label_conflict={"stored_tags":old_tags,"incoming_tags":new_tags})
                elif not new_tags:
                    metadata["tags"] = old_tags
                    if metadata.get("label_validation_status") != "CONFLICT":
                        for key in ("class_mapping", "label_source", "label_validation_status", "label_error"):
                            if key in previous: metadata[key] = previous[key]
            elif not new_tags:
                metadata.pop("tags", None)
            metadata["metadata_missing"] = [key for key in ("image_width","image_height","yolo_version","tags") if not metadata.get(key)]
            if metadata.get("label_validation_status") == "CONFLICT" and "tags" not in metadata["metadata_missing"]:
                metadata["metadata_missing"].append("tags")
            metadata["metadata_complete"] = not metadata["metadata_missing"]
            values = (
                artifact_id, project_id, algorithm_id, version_id,
                str(discovered.get("artifact_kind") or "conversion"),
                target, chip_code, str(discovered.get("conversion_job_id") or ""),
                str(discovered["file_name"]), str(discovered["source_path"]), digest,
                int(discovered["size_bytes"]),
                json.dumps(metadata, ensure_ascii=False, sort_keys=True), stamp, stamp,
            )
            database.execute(
                """
                INSERT INTO model_artifacts (
                    artifact_id, project_id, algorithm_id, version_id, artifact_kind, target,
                    chip_code, conversion_job_id, file_name, source_path, sha256, size_bytes,
                    metadata_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(artifact_id) DO UPDATE SET
                    source_path=excluded.source_path,
                    file_name=excluded.file_name,
                    size_bytes=excluded.size_bytes,
                    chip_code=excluded.chip_code,
                    conversion_job_id=CASE
                        WHEN TRIM(excluded.conversion_job_id) <> ''
                        THEN excluded.conversion_job_id
                        ELSE conversion_job_id
                    END,
                    metadata_json=excluded.metadata_json,
                    updated_at=excluded.updated_at
                """,
                values,
            )
            database.commit()
        return self.get(artifact_id) or {}

    def patch(self, artifact_id: str, **changes: Any) -> dict[str, Any]:
        allowed = {"storage_source_id", "object_key", "public_url", "storage_status", "storage_error", "uploaded_at", "updated_at"}
        values = {key: value for key, value in changes.items() if key in allowed}
        values.setdefault("updated_at", utc_now())
        if not values:
            return self.get(artifact_id) or {}
        owner = self.get(artifact_id)
        if owner is None:
            raise KeyError(artifact_id)
        return self._mutate_index(
            owner["project_id"], owner["algorithm_id"], owner["version_id"],
            str(artifact_id), lambda: self._patch(artifact_id, values),
        )

    def _patch(self, artifact_id: str, values: Mapping[str, Any]) -> dict[str, Any]:
        sql = "UPDATE model_artifacts SET " + ", ".join(f"{key} = ?" for key in values) + " WHERE artifact_id = ?"
        with closing(self._connect()) as database:
            database.execute(sql, (*values.values(), str(artifact_id)))
        row = self.get(artifact_id)
        if row is None:
            raise KeyError(artifact_id)
        return row

    def list(
        self,
        *,
        project_id: str = "",
        algorithm_id: str = "",
        version_id: str = "",
        status: str = "",
        limit: int = 100,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        clauses = ["1=1"]
        args: list[Any] = []
        if project_id:
            clauses.append("project_id = ?")
            args.append(str(project_id))
        if algorithm_id:
            clauses.append("algorithm_id = ?")
            args.append(str(algorithm_id))
        if version_id:
            clauses.append("version_id = ?")
            args.append(str(version_id))
        if status:
            clauses.append("storage_status = ?")
            args.append(str(status).upper())
        args.extend([max(1, min(500, int(limit))), max(0, int(offset))])
        sql = "SELECT * FROM model_artifacts WHERE " + " AND ".join(clauses) + " ORDER BY updated_at DESC LIMIT ? OFFSET ?"
        with closing(self._connect()) as database:
            rows = database.execute(sql, args).fetchall()
        return [self._public(row) for row in rows]

    def version_artifacts(self, project_id: str, algorithm_id: str, version_id: str) -> list[dict[str, Any]]:
        """Read every artifact in one exact version scope without display truncation."""
        return self.retirement_version_artifacts(project_id, algorithm_id, version_id)

    def retirement_version_artifacts(self, project_id: str, algorithm_id: str, version_id: str) -> list[dict[str, Any]]:
        """Read all records in the exact version scope from one SQLite snapshot."""
        if not all((project_id, algorithm_id, version_id)):
            raise ValueError("retirement asset lookup requires a complete version identity")
        with closing(self._connect()) as database:
            rows = database.execute(
                """SELECT * FROM model_artifacts
                    WHERE project_id = ? AND algorithm_id = ? AND version_id = ?
                    ORDER BY artifact_id""", (project_id, algorithm_id, version_id),
            ).fetchall()
        return [self._public(row) for row in rows]

    def retirement_object_candidates(self, object_key: str, artifact_id: str) -> int:
        """Count other catalog records with the same key, including storage aliases."""
        if not object_key or not artifact_id:
            raise ValueError("object reference lookup requires the stored key and artifact ID")
        with closing(self._connect()) as database:
            row = database.execute(
                "SELECT COUNT(*) FROM model_artifacts WHERE object_key = ? AND artifact_id <> ?",
                (object_key, artifact_id),
            ).fetchone()
        return int(row[0])

    def retirement_object_reference_rows(
        self, object_key: str, artifact_id: str, *, limit: int = 50,
    ) -> list[dict[str, Any]]:
        """Bounded projection of the *other* records that share one object key.

        ``retirement_object_candidates`` stays authoritative for "how many"; these
        rows only let the retirement preflight show *why* an object is shared.
        """
        if not object_key or not artifact_id:
            raise ValueError("object reference lookup requires the stored key and artifact ID")
        fields = ("artifact_id", "project_id", "algorithm_id", "version_id",
                  "storage_source_id", "bucket", "object_key")
        with closing(self._connect()) as database:
            rows = database.execute(
                f"SELECT {', '.join(fields)} FROM model_artifacts"
                " WHERE object_key = ? AND artifact_id <> ? ORDER BY artifact_id LIMIT ?",
                (object_key, artifact_id, max(1, min(200, int(limit)))),
            ).fetchall()
        return [{field: row[field] for field in fields} for row in rows]

    def retirement_object_address_counts(self, addresses: Sequence[tuple[str, str]]) -> dict[tuple[str, str], int]:
        """Count catalog rows at exact source and storage-relative key pairs."""
        if not addresses:
            return {}
        with closing(self._connect()) as database:
            rows = database.execute(
                """SELECT a.storage_source_id, a.object_key, COUNT(*) AS total
                     FROM model_artifacts a JOIN json_each(?) AS wanted
                       ON a.storage_source_id=json_extract(wanted.value, '$[0]')
                      AND a.object_key=json_extract(wanted.value, '$[1]')
                    GROUP BY a.storage_source_id, a.object_key""",
                (json.dumps(sorted(set(addresses))),),
            ).fetchall()
        return {(row["storage_source_id"], row["object_key"]):int(row["total"]) for row in rows}

    def retirement_cache_candidates(self, project_id: str, file_paths: Sequence[str]) -> list[dict[str, Any]]:
        """Read exact catalog references while keeping other project identities private."""
        paths = tuple(dict.fromkeys(file_paths))
        if not project_id or not paths:
            return []
        with closing(self._connect()) as database:
            rows = database.execute(
                """WITH matches AS (
                       SELECT artifact_id, algorithm_id, version_id, project_id
                         FROM model_artifacts WHERE source_path IN (SELECT value FROM json_each(?))
                   )
                   SELECT artifact_id, algorithm_id, version_id, NULL AS other_count
                     FROM matches WHERE project_id = ?
                   UNION ALL
                   SELECT NULL, NULL, NULL, COUNT(*) FROM matches WHERE project_id <> ? HAVING COUNT(*) > 0
                   ORDER BY artifact_id""", (json.dumps(paths), project_id, project_id),
            ).fetchall()
        return [
            {"kind":"CROSS_PROJECT_ARTIFACT", "count":row["other_count"]} if row["other_count"] is not None else
            {field: row[field] for field in ("artifact_id", "algorithm_id", "version_id")}
            for row in rows
        ]


    def list_external_imports(
        self,
        *,
        project_id: str,
        algorithm_id: str = "",
        version_id: str = "",
        target: str = "",
        chip_code: str = "",
        marker: str = "changlian_external_weight",
        limit: int = 20,
        offset: int = 0,
    ) -> dict[str, Any]:
        """Page imported external conversion artifacts with an authoritative total.

        This is the ModelArtifact owner's own query: the import marker and the
        conversion kind are filtered in SQL (not by truncating a fixed page in
        memory), so a project with more rows than one page still reaches them all.
        """
        clauses = [
            "project_id = ?",
            "artifact_kind = 'conversion'",
            "metadata_json LIKE ?",
        ]
        args: list[Any] = [str(project_id), f'%"downloaded_from": "{marker}"%']
        if algorithm_id:
            clauses.append("algorithm_id = ?")
            args.append(str(algorithm_id))
        if version_id:
            clauses.append("version_id = ?")
            args.append(str(version_id))
        if target:
            clauses.append("target = ?")
            args.append(str(target))
        if chip_code:
            clauses.append("LOWER(chip_code) = ?")
            args.append(str(chip_code).lower())
        where = " AND ".join(clauses)
        source = """model_artifacts
            LEFT JOIN json_each(CASE WHEN json_valid(metadata_json)
                THEN json_extract(metadata_json, '$.external_weight_bindings') ELSE NULL END) AS binding"""
        bounded = max(1, min(500, int(limit)))
        offset = max(0, int(offset))
        with closing(self._connect()) as database:
            total = int(database.execute(
                f"SELECT COUNT(*) FROM {source} WHERE {where}", args,
            ).fetchone()[0])
            rows = database.execute(
                f"SELECT model_artifacts.*, binding.key AS binding_key, binding.value AS binding_data FROM {source} WHERE {where} "
                "ORDER BY created_at DESC, artifact_id DESC, binding.key LIMIT ? OFFSET ?",
                (*args, bounded, offset),
            ).fetchall()
        items = []
        for row in rows:
            item = self._public(row)
            binding_key = item.pop("binding_key")
            binding_data = item.pop("binding_data")
            if binding_key:
                weight = json.loads(binding_data)
                item["metadata"].update(weight)
                item["file_name"] = weight.get("external_file_name") or item["file_name"]
                item["external_import_identity"] = hashlib.sha256(str(binding_key).encode("utf-8")).hexdigest()[:16]
            items.append(item)
        return {"items": items, "total": total}

    def delete_version(
        self, project_id: str, algorithm_id: str, version_id: str,
    ) -> list[dict[str, Any]]:
        """Delete canonical ModelArtifact rows owned by one exact algorithm version."""
        with closing(self._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            rows = database.execute(
                """
                SELECT * FROM model_artifacts
                WHERE project_id = ? AND algorithm_id = ? AND version_id = ?
                ORDER BY created_at, artifact_id
                """,
                (str(project_id), str(algorithm_id), str(version_id)),
            ).fetchall()
            database.execute(
                """
                DELETE FROM model_artifacts
                WHERE project_id = ? AND algorithm_id = ? AND version_id = ?
                """,
                (str(project_id), str(algorithm_id), str(version_id)),
            )
            database.commit()
        return [self._public(row) for row in rows]

    def delete_algorithm(self, project_id: str, algorithm_id: str) -> list[dict[str, Any]]:
        """Delete canonical ModelArtifact rows owned by one project algorithm."""
        with closing(self._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            rows = database.execute(
                """
                SELECT * FROM model_artifacts
                WHERE project_id = ? AND algorithm_id = ?
                ORDER BY created_at, artifact_id
                """,
                (str(project_id), str(algorithm_id)),
            ).fetchall()
            database.execute(
                "DELETE FROM model_artifacts WHERE project_id = ? AND algorithm_id = ?",
                (str(project_id), str(algorithm_id)),
            )
            database.commit()
        return [self._public(row) for row in rows]

    def summary(self, *, project_id: str = "") -> dict[str, int]:
        clause = "WHERE project_id = ?" if project_id else ""
        args = (str(project_id),) if project_id else ()
        with closing(self._connect()) as database:
            row = database.execute(
                f"""
                SELECT COUNT(*) AS total,
                       SUM(CASE WHEN storage_status='UPLOADED' THEN 1 ELSE 0 END) AS uploaded,
                       SUM(CASE WHEN storage_status='FAILED' THEN 1 ELSE 0 END) AS failed,
                       SUM(CASE WHEN storage_status IN ('PENDING','UPLOADING') THEN 1 ELSE 0 END) AS pending
                FROM model_artifacts {clause}
                """,
                args,
            ).fetchone()
        return {
            "total": int(row["total"] or 0),
            "uploaded": int(row["uploaded"] or 0),
            "failed": int(row["failed"] or 0),
            "pending": int(row["pending"] or 0),
        }


class ModelArtifactService:
    def __init__(
        self,
        *,
        data_dir: str | Path,
        project_dir: Callable[[str], Path],
        algorithms_file: Callable[[str], Path],
        storage_sources_factory: Callable[[], StorageSourceRepository],
        storage_credentials_factory: Callable[[], SecretCredentialStore],
    ):
        self.data_dir = Path(data_dir)
        self.project_dir = project_dir
        self.algorithms_file = algorithms_file
        self.storage_sources_factory = storage_sources_factory
        self.storage_credentials_factory = storage_credentials_factory
        self.repository = ModelArtifactRepository(self.data_dir)

    def _current_version(
        self,
        project_id: str,
        algorithm_id: str,
        version_id: str,
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        algorithm = next(
            (
                row for row in list_algorithms(self.algorithms_file(str(project_id)))
                if str(row.get("id") or "") == str(algorithm_id)
            ),
            None,
        )
        if algorithm is None:
            return None, None
        version = next(
            (
                row for row in (algorithm.get("versions") or [])
                if isinstance(row, Mapping)
                and str(row.get("id") or "") == str(version_id)
            ),
            None,
        )
        return dict(algorithm), dict(version) if version is not None else None

    def public_config(self) -> dict[str, Any]:
        config = self.repository.config()
        credentials = self.storage_credentials_factory()
        repository = self.storage_sources_factory()
        sources = []
        for source in repository.list():
            state = credentials.public_state(source.secret_ref) if source.secret_ref else {"configured": False, "masked": ""}
            sources.append(source.to_public_dict(
                secret_configured=bool(state.get("configured")),
                secret_masked=str(state.get("masked") or ""),
            ))

        selected_id = str(config.get("storage_source_id") or "").strip()
        selected = repository.get(selected_id) if selected_id else None
        selected_state = (
            credentials.public_state(selected.secret_ref)
            if selected is not None and selected.secret_ref
            else {"configured": False, "masked": ""}
        )
        artifact_storage = {
            "source_id": str(selected.id if selected is not None else ""),
            "dedicated": bool(selected is not None and selected.id == ARTIFACT_OSS_SOURCE_ID),
            "configured": bool(selected is not None and str(selected.type or "").lower() == "oss"),
            "endpoint": str(selected.config.get("endpoint") or "") if selected is not None else "",
            "bucket": str(selected.config.get("bucket") or "") if selected is not None else "",
            "public_base_url": str(selected.config.get("public_base_url") or "") if selected is not None else "",
            "credential_configured": bool(selected_state.get("configured")),
            "credential_masked": str(selected_state.get("masked") or ""),
        }
        return {
            "config": config,
            "artifact_storage": artifact_storage,
            "storage_sources": sources,
            "summary": self.repository.summary(),
        }

    def _assert_artifact_storage_mutation_idle(self) -> None:
        """Existing durable tasks pin provider identity; prevent destructive config edits."""
        db_path = self.data_dir / "task_runtime" / "tasks.sqlite3"
        if not db_path.is_file():
            return
        from .task_runtime import TaskKind, TaskRepository, TaskStatus
        active = TaskRepository(db_path).list(
            kinds=(TaskKind.TRAINING, TaskKind.MODEL_CONVERSION),
            statuses=(TaskStatus.QUEUED, TaskStatus.RUNNING, TaskStatus.CANCEL_REQUESTED),
            limit=1,
        ).items
        if active:
            task = active[0]
            raise PlatformError(
                "MODEL_ARTIFACT_STORAGE_ACTIVE_TASK",
                "存在活动训练或转换任务，暂不能更改算法产物存储配置",
                f"kind={task.kind.value}; task_id={task.task_id}",
                "请等待相关训练与转换任务结束后再修改 Bucket、Endpoint、归档前缀或凭据。",
                409,
            )

    def save_config(self, payload: ModelArtifactConfigPayload) -> dict[str, Any]:
        """Apply legacy binding changes under the existing source lifecycle fence."""
        with storage_source_lifecycle_fence(
            self.data_dir / "storage" / "storage_sources.sqlite3",
        ):
            previous = self.repository.config()
            requested_root = _canonical_prefix(
                payload.root_prefix or payload.object_prefix or "changlian-ai/artifacts"
            )
            if (
                str(previous.get("storage_source_id") or "") != str(payload.storage_source_id or "")
                or _canonical_prefix(previous.get("root_prefix") or "") != requested_root
                or bool(previous.get("auto_upload_enabled")) != bool(payload.auto_upload_enabled)
            ):
                self._assert_artifact_storage_mutation_idle()
            return self._save_config_under_source_fence(payload)

    def _save_config_under_source_fence(self, payload: ModelArtifactConfigPayload) -> dict[str, Any]:
        source_id = str(payload.storage_source_id or "").strip()
        if source_id:
            source = self.storage_sources_factory().get(source_id)
            if source is None:
                raise PlatformError("MODEL_STORAGE_SOURCE_NOT_FOUND", "算法与转换结果存储源不存在", source_id, "请先在存储配置中创建该存储源。", 404)
            if not source.enabled:
                raise PlatformError("MODEL_STORAGE_SOURCE_DISABLED", "算法与转换结果存储源已停用", source_id, "请启用存储源后再保存。", 409)
        return self.repository.save_config(payload)


    def save_artifact_oss_config(self, payload: ArtifactOSSConfigPayload) -> dict[str, Any]:
        """Prevent active remote training/conversion from losing its OSS provider."""
        with storage_source_lifecycle_fence(
            self.data_dir / "storage" / "storage_sources.sqlite3",
        ):
            current = self.storage_sources_factory().get(ARTIFACT_OSS_SOURCE_ID)
            stored = self.repository.config()
            endpoint = _normalize_artifact_oss_endpoint(
                str(payload.endpoint or "").strip(), str(payload.bucket or "").strip(),
            )
            destructive = (
                current is None
                or str(current.config.get("endpoint") or "") != endpoint
                or str(current.config.get("bucket") or "") != str(payload.bucket or "").strip()
                or str(current.config.get("public_base_url") or "").rstrip("/") != str(payload.public_base_url or "").strip().rstrip("/")
                or _canonical_prefix(stored.get("root_prefix") or "") != _canonical_prefix(
                    payload.root_prefix or "changlian-ai/artifacts"
                )
                or bool(payload.access_key_id or payload.access_key_secret)
            )
            if destructive:
                self._assert_artifact_storage_mutation_idle()
            return self._save_artifact_oss_config_under_source_fence(payload)

    def _save_artifact_oss_config_under_source_fence(
        self, payload: ArtifactOSSConfigPayload,
    ) -> dict[str, Any]:
        endpoint = str(payload.endpoint or "").strip()
        bucket = str(payload.bucket or "").strip()
        public_base_url = str(payload.public_base_url or "").strip().rstrip("/")
        root_prefix = _canonical_prefix(payload.root_prefix or "changlian-ai/artifacts")
        access_key_id = str(payload.access_key_id or "").strip()
        access_key_secret = str(payload.access_key_secret or "")

        if not endpoint:
            raise PlatformError(
                "MODEL_ARTIFACT_OSS_ENDPOINT_REQUIRED",
                "请填写算法产物 OSS Endpoint",
                "endpoint 为空",
                "请填写例如 https://oss-cn-hangzhou.aliyuncs.com。",
                422,
            )
        if not bucket:
            raise PlatformError(
                "MODEL_ARTIFACT_OSS_BUCKET_REQUIRED",
                "请填写算法产物 OSS Bucket",
                "bucket 为空",
                "请填写算法与转换结果实际归档使用的 Bucket。",
                422,
            )
        endpoint = _normalize_artifact_oss_endpoint(endpoint, bucket)
        if public_base_url and not public_base_url.startswith(("http://", "https://")):
            raise PlatformError(
                "MODEL_ARTIFACT_PUBLIC_URL_INVALID",
                "算法产物长期访问地址格式不正确",
                public_base_url,
                "长期访问地址必须以 http:// 或 https:// 开头。",
                422,
            )
        if bool(access_key_id) != bool(access_key_secret):
            raise PlatformError(
                "MODEL_ARTIFACT_OSS_CREDENTIAL_INCOMPLETE",
                "AccessKey ID 与 AccessKey Secret 必须同时填写",
                "只填写了一个凭据字段",
                "若已有凭据可两个都留空；如需更换，请同时填写新的 AccessKey ID 与 AccessKey Secret。",
                422,
            )

        repository = self.storage_sources_factory()
        credentials = self.storage_credentials_factory()
        current = repository.get(ARTIFACT_OSS_SOURCE_ID)
        reference = (
            current.secret_ref
            if current is not None and current.secret_ref
            else secret_ref("storage-source", ARTIFACT_OSS_SOURCE_ID)
        )

        new_credentials: dict[str, str] | None = None
        if access_key_id and access_key_secret:
            new_credentials = {
                "access_key_id": access_key_id,
                "access_key_secret": access_key_secret,
            }
        elif current is None:
            # One-time migration aid only: if the old artifact binding reused
            # a material OSS source, clone its credential into the dedicated
            # artifact source. Subsequent edits are fully independent.
            previous_id = str(self.repository.config().get("storage_source_id") or "").strip()
            previous = repository.get(previous_id) if previous_id else None
            if previous is not None and str(previous.type or "").lower() == "oss" and previous.secret_ref:
                inherited = credentials.get(previous.secret_ref) or {}
                if inherited.get("access_key_id") and inherited.get("access_key_secret"):
                    new_credentials = {
                        "access_key_id": str(inherited["access_key_id"]),
                        "access_key_secret": str(inherited["access_key_secret"]),
                    }

        if current is None and new_credentials is None:
            raise PlatformError(
                "MODEL_ARTIFACT_OSS_CREDENTIAL_REQUIRED",
                "请填写算法产物 OSS 的 AccessKey",
                "独立算法产物 OSS 尚未配置凭据",
                "首次保存请在“算法与转换结果存储”中直接填写 AccessKey ID 和 AccessKey Secret；不再依赖素材存储。",
                422,
            )
        if current is not None and str(current.type or "").lower() != "oss":
            raise PlatformError(
                "MODEL_ARTIFACT_OSS_SOURCE_CONFLICT",
                "算法产物专用存储源类型冲突",
                f"{ARTIFACT_OSS_SOURCE_ID} type={current.type}",
                "请删除冲突的系统存储源后重新保存算法产物 OSS 配置。",
                409,
            )

        source_config = {
            "endpoint": endpoint,
            "bucket": bucket,
            "prefix": "",
            "public_base_url": public_base_url,
            "protect_existing_objects": True,
            "usage": "model_artifact",
        }
        if current is None:
            try:
                repository.create({
                    "id": ARTIFACT_OSS_SOURCE_ID,
                    "name": ARTIFACT_OSS_SOURCE_NAME,
                    "type": "oss",
                    "config": source_config,
                    "secret_ref": reference,
                    "enabled": True,
                })
                if new_credentials is not None:
                    credentials.set(reference, new_credentials)
            except Exception:
                created = repository.get(ARTIFACT_OSS_SOURCE_ID)
                if created is not None:
                    try:
                        repository.delete(ARTIFACT_OSS_SOURCE_ID)
                    except Exception:
                        pass
                raise
        else:
            repository.update(ARTIFACT_OSS_SOURCE_ID, {
                "name": ARTIFACT_OSS_SOURCE_NAME,
                "config": source_config,
                "secret_ref": reference,
                "enabled": True,
            })
            if new_credentials is not None:
                credentials.set(reference, new_credentials)

        self.repository.save_config(ModelArtifactConfigPayload(
            storage_source_id=ARTIFACT_OSS_SOURCE_ID,
            root_prefix=root_prefix,
            auto_upload_enabled=True,
        ))
        return self.public_config()

    def _provider(self, project_id: str, source_id: str):
        source = self.storage_sources_factory().get(source_id)
        if source is None:
            raise PlatformError("MODEL_STORAGE_SOURCE_NOT_FOUND", "算法与转换结果存储源不存在", source_id, "请到“存储配置 → 算法与转换结果存储”重新选择存储源。", 404)
        secret: Mapping[str, str] = {}
        if source.secret_ref:
            secret = self.storage_credentials_factory().get(source.secret_ref) or {}
        # Artifact object_key is already the final Bucket-relative key. Keep a
        # StorageSource prefix available for material callers, but never apply
        # that provider namespace a second time to canonical artifact keys.
        artifact_source = replace(
            source,
            config={**source.config, "prefix": ""},
        )
        return StorageProviderFactory(
            data_dir=self.data_dir,
            project_dir=self.project_dir(project_id),
            credentials={source.id: secret},
        ).create(artifact_source)

    def public_url(self, artifact: Mapping[str, Any]) -> str:
        """Return a stable externally reachable object URL, never an expiring signed URL."""
        config = self.repository.config()
        source_id = str(artifact.get("storage_source_id") or config.get("storage_source_id") or "").strip()
        source = self.storage_sources_factory().get(source_id) if source_id else None
        if source is None:
            return ""
        base_url = str(source.config.get("public_base_url") or "").strip().rstrip("/")
        object_key = str(artifact.get("object_key") or "").replace("\\", "/").lstrip("/")
        return build_public_url(base_url, object_key)

    def test_storage(self, source_id: str, _legacy_public_base_url: str = "") -> dict[str, Any]:
        source_id = str(source_id or "").strip()
        if not source_id:
            raise PlatformError("MODEL_STORAGE_SOURCE_REQUIRED", "请选择算法与转换结果存储源", "storage_source_id 为空", "请选择 OSS / MinIO / S3 / 本地存储源后测试。", 422)
        source = self.storage_sources_factory().get(source_id)
        if source is None:
            raise PlatformError("MODEL_STORAGE_SOURCE_NOT_FOUND", "算法与转换结果存储源不存在", source_id, "请先在存储配置中创建该存储源。", 404)
        public_base_url = str(source.config.get("public_base_url") or "").strip().rstrip("/")
        probe_project = "_model_artifact_probe"
        self.project_dir(probe_project).mkdir(parents=True, exist_ok=True)
        provider = self._provider(probe_project, source_id)
        health = provider.health_check()
        if not health.ok:
            raise PlatformError(
                "MODEL_STORAGE_HEALTH_AUTH_FAILED",
                "算法产物存储认证或 Bucket 访问失败",
                str(health.message or ""),
                "请检查 Endpoint、Bucket、AccessKey ID、AccessKey Secret 和 Bucket 权限。",
                503,
            )
        probe_id = uuid.uuid4().hex
        root_prefix = str(self.repository.config().get("root_prefix") or "changlian-ai/artifacts")
        key = f"{_canonical_prefix(root_prefix)}/.changlian-health-check/{probe_id}.txt"
        payload = b"model-artifact-storage-healthcheck"
        with tempfile.NamedTemporaryFile("wb", delete=False) as stream:
            stream.write(payload)
            temporary = Path(stream.name)
        direct_url = ""
        direct_url_reachable = False
        stages = {
            "authenticated": True,
            "written": False,
            "stat_checked": False,
            "read_checked": False,
            "deleted": False,
            "public_url_checked": False,
        }
        operation_error: Exception | None = None
        try:
            meta = provider.upload(key, temporary, content_type="text/plain", metadata={"purpose": "healthcheck"})
            stages["written"] = True
            checked = provider.stat(key)
            if int(checked.size_bytes) != int(meta.size_bytes) or int(checked.size_bytes) <= 0:
                raise RuntimeError("写入后对象大小校验失败")
            stages["stat_checked"] = True
            reader = provider.open_reader(key)
            try:
                content = reader.read()
            finally:
                close = getattr(reader, "close", None)
                if callable(close):
                    close()
            if content != payload:
                raise RuntimeError("读取内容与写入内容不一致")
            stages["read_checked"] = True
            if public_base_url:
                direct_url = build_public_url(public_base_url, key)
                try:
                    response = requests.get(
                        direct_url,
                        headers={"Range": "bytes=0-0", "Cache-Control": "no-cache"},
                        timeout=10,
                        allow_redirects=False,
                    )
                except requests.RequestException as error:
                    raise PlatformError(
                        "MODEL_ARTIFACT_PUBLIC_URL_UNREACHABLE",
                        "OSS 长期访问地址无法读取测试文件",
                        str(error),
                        "OSS 凭据读写正常，但畅联云使用的 filePath 当前不可访问。请检查公网/专网连通、Bucket 权限或 CDN 域名。",
                        409,
                    ) from error
                if response.status_code not in {200, 206}:
                    raise PlatformError(
                        "MODEL_ARTIFACT_PUBLIC_URL_UNREACHABLE",
                        "OSS 长期访问地址无法读取测试文件",
                        f"HTTP {response.status_code}",
                        "OSS 凭据读写正常，但长期链接无法直接读取。若 Bucket 为私有，请配置畅联云可访问的专用域名/CDN/网关，而不要写会过期的临时签名 URL。",
                        409,
                    )
                direct_url_reachable = True
                stages["public_url_checked"] = True
        except Exception as error:
            operation_error = error
        finally:
            try:
                provider.delete(key)
                if provider.exists(key):
                    raise RuntimeError("DELETE 后测试对象仍然存在")
                stages["deleted"] = True
            except Exception as error:
                temporary.unlink(missing_ok=True)
                raise PlatformError(
                    "MODEL_STORAGE_HEALTH_DELETE_FAILED",
                    "OSS 测试对象删除失败",
                    str(error),
                    "测试对象未能确认删除，连接测试不会返回成功；请检查 Bucket 删除权限并清理 .changlian-health-check/。",
                    409,
                ) from error
            temporary.unlink(missing_ok=True)
        if operation_error is not None:
            if isinstance(operation_error, PlatformError):
                raise operation_error
            raise PlatformError(
                "MODEL_STORAGE_HEALTH_ROUNDTRIP_FAILED",
                "OSS 写入、读取或校验失败",
                str(operation_error),
                "请检查 Endpoint、Bucket、凭据以及对象的 PUT、HEAD/STAT、GET 权限。",
                503,
            ) from operation_error
        return {
            "ok": True,
            "storage_source_id": source_id,
            "health": getattr(health, "status", None) or "AVAILABLE",
            "stages": stages,
            "public_url_checked": bool(public_base_url),
            "public_url_reachable": direct_url_reachable,
            "message": (
                "OSS 读写与长期访问地址测试均通过"
                if public_base_url and direct_url_reachable
                else "写入、读取元数据和删除测试通过；尚未测试长期访问地址"
            ),
            "tested_at": utc_now(),
        }

    def test_artifact_storage(self, source_id: str, _legacy_public_base_url: str = "") -> dict[str, Any]:
        """Probe artifact object capabilities without requiring OSS Bucket metadata access."""
        return self._artifact_storage_capability_probe(source_id)

    def _artifact_storage_capability_probe(self, source_id: str) -> dict[str, Any]:
        source_id = str(source_id or "").strip()
        if not source_id:
            raise PlatformError(
                "MODEL_STORAGE_SOURCE_REQUIRED",
                "请选择算法与转换结果存储源",
                "storage_source_id 为空",
                "请选择 OSS / MinIO / S3 / 本地存储源后测试。",
                422,
            )
        source = self.storage_sources_factory().get(source_id)
        if source is None:
            raise PlatformError(
                "MODEL_STORAGE_SOURCE_NOT_FOUND",
                "算法与转换结果存储源不存在",
                source_id,
                "请先在存储配置中创建该存储源。",
                404,
            )

        public_base_url = str(source.config.get("public_base_url") or "").strip().rstrip("/")
        probe_project = "_model_artifact_probe"
        self.project_dir(probe_project).mkdir(parents=True, exist_ok=True)
        provider = self._provider(probe_project, source_id)

        # Artifact storage is judged by object capability on the final
        # root_prefix. For OSS, health_check() is exactly GetBucketInfo, so any
        # failure here is metadata diagnostic only; PUT/STAT/GET/DELETE and
        # public URL checks below still fail closed. Generic/material storage
        # keeps its stricter health contract in test_storage().
        health = provider.health_check()
        is_oss = str(source.type or "").strip().lower() == "oss"
        health_text = str(getattr(health, "message", "") or "")
        normalized_health = health_text.lower().replace(" ", "")
        metadata_access_denied = bool(
            is_oss
            and not health.ok
            and (
                "accessdenied" in normalized_health
                or "forbidden" in normalized_health
                or "doesnotbelongtoyou" in normalized_health
                or re.search(r"(?<!\d)403(?!\d)", health_text)
            )
        )
        if not is_oss and not health.ok:
            raise PlatformError(
                "MODEL_STORAGE_HEALTH_AUTH_FAILED",
                "算法产物存储认证或访问失败",
                health_text,
                "请检查存储配置、凭据和访问权限。",
                503,
            )

        bucket_info_checked: bool | None = bool(health.ok) if is_oss else None
        if metadata_access_denied:
            warning = "Bucket 元信息查询无权限，但对象级完整读写测试已通过，不影响算法产物存储。"
        elif is_oss and not health.ok:
            warning = (
                "Bucket 元信息查询失败，仅作为诊断；最终对象级完整读写测试已通过。"
                + (f" 元信息诊断：{health_text}" if health_text else "")
            )
        else:
            warning = ""

        probe_id = uuid.uuid4().hex
        root_prefix = str(self.repository.config().get("root_prefix") or "changlian-ai/artifacts")
        key = f"{_canonical_prefix(root_prefix)}/.changlian-health-check/{probe_id}.txt"
        payload = b"model-artifact-storage-healthcheck"
        with tempfile.NamedTemporaryFile("wb", delete=False) as stream:
            stream.write(payload)
            temporary = Path(stream.name)

        direct_url_reachable = False
        stages = {
            "authenticated": True,
            "bucket_info_checked": bucket_info_checked,
            "written": False,
            "stat_checked": False,
            "read_checked": False,
            "deleted": False,
            "public_url_checked": False,
        }
        operation_error: Exception | None = None
        object_confirmed = False
        write_attempted = False

        try:
            write_attempted = True
            try:
                meta = provider.upload(
                    key,
                    temporary,
                    content_type="text/plain",
                    metadata={"purpose": "healthcheck"},
                )
                stages["written"] = True
                object_confirmed = True
            except Exception as error:
                detail = str(getattr(error, "detail", "") or error)
                if re.search(r"(?:^|[:\s])stat(?:\s*:|\b)", detail, re.IGNORECASE):
                    # OSSStorageProvider.upload() performs PUT followed by stat().
                    # If that nested stat fails, the object may already exist and
                    # must be cleaned up before returning the read-permission error.
                    object_confirmed = True
                    raise PlatformError(
                        "MODEL_STORAGE_OBJECT_STAT_FAILED",
                        "算法产物测试对象读取权限不足（STAT）",
                        detail,
                        f"已尝试写入 {key}，但无法读取对象元信息；请确认 RAM 对最终算法产物目录拥有 HEAD/STAT/GET 权限。",
                        409,
                    ) from error
                raise PlatformError(
                    "MODEL_STORAGE_OBJECT_WRITE_FAILED",
                    "算法产物测试对象写入失败（PUT）",
                    detail,
                    f"请确认 RAM 对最终算法产物目录 {key.rsplit('/', 1)[0]}/ 拥有对象写入权限。",
                    409,
                ) from error

            try:
                checked = provider.stat(key)
            except Exception as error:
                raise PlatformError(
                    "MODEL_STORAGE_OBJECT_STAT_FAILED",
                    "算法产物测试对象读取权限不足（STAT）",
                    str(getattr(error, "detail", "") or error),
                    "PUT 已成功，但无法读取对象元信息；请确认 RAM 具备 HEAD/STAT/GET 权限。",
                    409,
                ) from error
            if int(checked.size_bytes) != int(meta.size_bytes) or int(checked.size_bytes) <= 0:
                raise PlatformError(
                    "MODEL_STORAGE_OBJECT_STAT_MISMATCH",
                    "算法产物测试对象元信息校验失败",
                    "写入后对象大小校验失败",
                    "请确认对象存储未被代理、网关或生命周期规则改写。",
                    409,
                )
            stages["stat_checked"] = True

            try:
                reader = provider.open_reader(key)
                try:
                    content = reader.read()
                finally:
                    close = getattr(reader, "close", None)
                    if callable(close):
                        close()
            except Exception as error:
                raise PlatformError(
                    "MODEL_STORAGE_OBJECT_READ_FAILED",
                    "算法产物测试对象读取失败（GET）",
                    str(getattr(error, "detail", "") or error),
                    "对象已写入且 STAT 成功，但 GET 失败；请确认 RAM 对最终算法产物目录拥有对象读取权限。",
                    409,
                ) from error
            if content != payload:
                raise PlatformError(
                    "MODEL_STORAGE_OBJECT_CONTENT_MISMATCH",
                    "算法产物测试对象内容校验失败",
                    "GET 返回内容与 PUT 内容不一致",
                    "请检查 OSS/CDN/网关缓存或对象改写策略。",
                    409,
                )
            stages["read_checked"] = True

            if public_base_url:
                direct_url = build_public_url(public_base_url, key)
                try:
                    response = requests.get(
                        direct_url,
                        headers={"Range": "bytes=0-0", "Cache-Control": "no-cache"},
                        timeout=10,
                        allow_redirects=False,
                    )
                except requests.RequestException as error:
                    raise PlatformError(
                        "MODEL_ARTIFACT_PUBLIC_URL_UNREACHABLE",
                        "新畅联 filePath 不可访问",
                        str(error),
                        "对象级读写已通过，但新畅联最终使用的长期 filePath 当前不可访问。请检查公网/专网连通、Bucket 访问策略、CDN 或网关。",
                        409,
                    ) from error
                try:
                    if response.status_code not in {200, 206}:
                        raise PlatformError(
                            "MODEL_ARTIFACT_PUBLIC_URL_UNREACHABLE",
                            "新畅联 filePath 不可访问",
                            f"HTTP {response.status_code}",
                            "对象级读写已通过，但长期 URL 无法直接读取。若 Bucket 为私有，请配置新畅联可长期访问的域名/CDN/网关；不可使用会过期的临时签名 URL。",
                            409,
                        )
                    direct_url_reachable = True
                    stages["public_url_checked"] = True
                finally:
                    close = getattr(response, "close", None)
                    if callable(close):
                        close()
        except Exception as error:
            operation_error = error
        finally:
            cleanup_error: Exception | None = None
            if object_confirmed:
                try:
                    provider.delete(key)
                    if provider.exists(key):
                        raise RuntimeError("DELETE 后测试对象仍然存在")
                    stages["deleted"] = True
                except Exception as error:
                    cleanup_error = error
            elif write_attempted and operation_error is not None:
                # PUT may have reached OSS before the client observed an error.
                # Best-effort cleanup must never hide the primary PUT failure.
                try:
                    provider.delete(key)
                except Exception:
                    pass
            temporary.unlink(missing_ok=True)

            if cleanup_error is not None:
                raise PlatformError(
                    "MODEL_STORAGE_OBJECT_DELETE_FAILED",
                    "算法产物测试对象删除失败（DELETE）",
                    str(getattr(cleanup_error, "detail", "") or cleanup_error),
                    "测试对象未能确认删除；请确认 RAM 对最终算法产物目录拥有删除权限，并清理 .changlian-health-check/。",
                    409,
                ) from cleanup_error

        if operation_error is not None:
            if isinstance(operation_error, PlatformError):
                raise operation_error
            raise PlatformError(
                "MODEL_STORAGE_HEALTH_ROUNDTRIP_FAILED",
                "算法产物对象级完整读写测试失败",
                str(operation_error),
                "请检查最终算法产物目录的 PUT、HEAD/STAT、GET、DELETE 权限。",
                503,
            ) from operation_error

        base_message = (
            "对象级写入、读取、删除及新畅联长期 URL 测试均通过"
            if public_base_url and direct_url_reachable
            else "对象级写入、读取和删除测试通过；尚未配置长期访问地址"
        )
        message = f"{base_message}；{warning}" if warning else base_message
        return {
            "ok": True,
            "storage_source_id": source_id,
            "health": "AVAILABLE",
            "bucket_info_checked": bucket_info_checked,
            "warning": warning,
            "probe_object_key": key,
            "stages": stages,
            "public_url_checked": bool(public_base_url),
            "public_url_reachable": direct_url_reachable,
            "message": message,
            "tested_at": utc_now(),
        }


    def _conversion_jobs(self, project_id: str, algorithm_id: str, version_id: str) -> list[dict[str, Any]]:
        project = self.project_dir(project_id)
        # The Agent commit root is authoritative when the same durable task ID
        # also exists in the legacy/control-plane deployment root.
        roots = (project / "deploy" / "jobs", project / "deployment" / "jobs")
        rows: list[dict[str, Any]] = []
        seen: set[str] = set()
        for root in roots:
            for job_file in root.glob("*/job.json") if root.exists() else ():
                job = _json_load(job_file, {})
                if not isinstance(job, dict):
                    continue
                source = job.get("source_meta") or {}
                trace = job.get("source_trace") or {}
                exact = (
                    (str(source.get("algorithm_id") or "") == str(algorithm_id) and str(source.get("version_id") or "") == str(version_id))
                    or (str(trace.get("algorithm_id") or "") == str(algorithm_id) and str(trace.get("version_id") or "") == str(version_id))
                    or str(job.get("source_id") or "") == f"version::{algorithm_id}::{version_id}"
                )
                identity = str(job.get("id") or job_file.resolve())
                if exact and identity not in seen:
                    seen.add(identity)
                    rows.append(job)
        return rows

    def discover_version_artifacts(self, project_id: str, algorithm: Mapping[str, Any], version: Mapping[str, Any]) -> list[dict[str, Any]]:
        algorithm_id = str(algorithm.get("id") or "")
        version_id = str(version.get("id") or "")
        candidates: list[tuple[str, str, Path, str, dict[str, Any]]] = []
        frozen_metadata = model_metadata(self.data_dir, version, algorithm=algorithm)
        conversion_jobs = self._conversion_jobs(project_id, algorithm_id, version_id)
        jobs_by_id = {str(row.get("id") or ""): row for row in conversion_jobs if isinstance(row, dict)}
        for key in ("stored_path", "best_path", "last_path", "path"):
            raw = str(version.get(key) or "").strip()
            if raw:
                candidates.append(("original", "original", Path(raw).expanduser(), "", {"version_field": key, **frozen_metadata}))
        for job in conversion_jobs:
            status = str(job.get("status") or "").strip().lower()
            if status and status not in SUCCESSFUL_CONVERSION_STATUSES:
                continue
            target = str(job.get("target") or "converted").strip().lower() or "converted"
            if target == "sophon" and sophon_missing_tpu_reference_blocks_delivery(job):
                continue
            params = job.get("params") or {}
            chip = str(params.get("chip") or params.get("soc_version") or "")
            for output in job.get("outputs") or []:
                if not isinstance(output, dict) or output.get("available") is False:
                    continue
                raw = str(output.get("path") or "").strip()
                if raw:
                    output_path = Path(raw).expanduser()
                    if _is_conversion_deliverable(target, output_path):
                        candidate_metadata = {
                                **model_metadata(self.data_dir, version, params, algorithm=algorithm),
                                "chip_code": chip,
                                "requested_parameters": dict(job.get("requested_params") or {}),
                                "conversion_parameters": dict(params),
                                "finished_at":str(job.get("conversion_finished_at") or job.get("finished_at") or ""),
                                "remote_job_id":str(job.get("remote_job_id") or ""),
                                "conversion_output_sha256":str(output.get("sha256") or ""),
                                "conversion_output_size":output.get("size_bytes"),
                                "source_sha256": str((job.get("source_trace") or {}).get("sha256") or ""),
                                "validation_status": str(job.get("validation_status") or ""),
                                "conversion_status": str(job.get("conversion_status") or status),
                                "runtime_verified": job.get("runtime_verified") is True,
                                "hardware_verified": job.get("hardware_verified") is True,
                                # Remote legacy jobs extracted the manifest but
                                # did not persist its absolute path.
                                "manifest_path": str(job.get("manifest_path") or (
                                    output_path.parent / "manifest.json"
                                    if job.get("remote_job_id")
                                    and (output_path.parent / "manifest.json").is_file() else ""
                                )),
                        }
                        if target == "cambricon":
                            candidate_metadata["magicmind_job_evidence"] = dict(job.get("execution_evidence") or {})
                        candidates.append((
                            "conversion", target, output_path, str(job.get("id") or ""),
                            candidate_metadata,
                        ))
        seen: set[tuple[str, str, str]] = set()
        result: list[dict[str, Any]] = []
        for kind, target, path, job_id, metadata in candidates:
            try:
                path = path.resolve()
            except (OSError, RuntimeError):
                continue
            if not path.is_file() or path.stat().st_size <= 0:
                continue
            digest = _sha256(path)
            if kind == "conversion":
                # A remote download can hash its own bytes, but that alone
                # cannot establish the remote conversion task/source identity.
                # Remote conversion requires the bound manifest checked below.
                metadata["conversion_identity_verified"]=bool(
                    not metadata.get("remote_job_id")
                    and metadata.get("conversion_output_sha256")==digest
                    and metadata.get("conversion_output_size")==path.stat().st_size
                )
            if kind == "conversion" and metadata.get("manifest_path"):
                manifest = _json_load(Path(metadata["manifest_path"]), {})
                outputs = [r for r in manifest.get("outputs",[]) if Path(str(r.get("name") or "")).name==path.name] if isinstance(manifest,dict) else []
                source_sha = str(metadata.get("source_sha256") or "")
                # The remote receiver pins the second ID before accepting the
                # archive. Never accept a foreign manifest merely by file name.
                accepted_job_ids = {job_id}
                if metadata.get("remote_job_id"):
                    accepted_job_ids.add(metadata["remote_job_id"])
                manifest_job_id = str(manifest.get("job_id") or "")
                matches = (len(outputs)==1 and outputs[0].get("sha256")==digest and outputs[0].get("size_bytes")==path.stat().st_size
                           and bool(manifest_job_id) and manifest_job_id in accepted_job_ids
                           and source_sha and (manifest.get("source") or {}).get("sha256")==source_sha)
                if target == "sophon" and sophon_missing_tpu_reference_blocks_delivery(manifest):
                    matches = False
                    metadata["manifest_integrity_status"] = "tpu_reference_official_comparison_unexecuted"
                    metadata["manifest_digest"] = ""
                    continue
                # A historical repair that has not finished is never a delivery
                # candidate. The durable repair record is read as well, because
                # a crash between the manifest replacement and the job.json
                # projection would otherwise leave this job looking deliverable.
                repair = _open_repair_evidence(
                    job,
                    Path(metadata["manifest_path"]).parent.parent
                    if metadata.get("manifest_path") else None)
                if matches and repair:
                    matches = False
                    metadata["manifest_integrity_status"] = "repair_incomplete"
                    metadata["manifest_digest"] = ""
                    metadata["manifest_repair_stage"] = str(repair.get("stage") or "")
                    metadata["manifest_repair_id"] = str(repair.get("repair_id") or "")
                integrity = verify_source_manifest_digest(manifest) if isinstance(manifest, dict) else {
                    "present": False, "valid": False, "recorded": "", "reason": "manifest 不是 JSON object"}
                if matches and integrity["present"] and not integrity["valid"]:
                    # A recorded digest that no longer matches the immutable
                    # fields means tampering/corruption: never trust its IO data.
                    matches = False
                    metadata["manifest_integrity_status"] = "digest_mismatch"
                    metadata["manifest_digest"] = ""
                elif matches and integrity["present"]:
                    document = manifest.get("source_manifest")
                    if not isinstance(document, Mapping) or document.get("schema_version") != 1:
                        matches = False
                        metadata["manifest_integrity_status"] = "source_manifest_missing"
                        metadata["manifest_digest"] = ""
                    else:
                        documented_source = document.get("source") if isinstance(document.get("source"), Mapping) else {}
                        if documented_source.get("sha256") != (manifest.get("source") or {}).get("sha256"):
                            matches = False
                            metadata["manifest_integrity_status"] = "source_manifest_sha_mismatch"
                            metadata["manifest_digest"] = ""
                if matches:
                    metadata["conversion_identity_verified"]=True
                    metadata["manifest_digest"] = str(integrity.get("recorded") or "")
                    # Missing digest is an explicit legacy state, never "verified".
                    metadata["manifest_integrity_status"] = "digest_verified" if integrity["present"] else "legacy_unverified_digest"
                    metadata["manifest_legacy"] = not integrity["present"]
                    if integrity["present"]:
                        metadata["source_manifest"] = source_manifest_summary(manifest)
                    # Numeric/publication state is a bounded read-only projection of
                    # the existing conversion job; the job remains the single Owner.
                    # The projection is promoted only when the published evidence is
                    # still bound to this exact artifact identity.
                    onnx_sha = digest if target == "onnx" else str(
                        (manifest.get("onnx") or {}).get("sha256")
                        or next((row.get("sha256") for row in (manifest.get("outputs") or [])
                                 if isinstance(row, Mapping)
                                 and str(row.get("name") or "").lower().endswith(".onnx")), "")
                    )
                    projected_numeric = _numeric_evidence_projection(
                        jobs_by_id.get(job_id) or job,
                        project_id=project_id, algorithm_id=algorithm_id, version_id=version_id,
                        job_id=job_id, artifact_sha=digest,
                        manifest_digest=str(integrity.get("recorded") or ""),
                        source_sha=source_sha, onnx_sha=onnx_sha,
                    )
                    metadata["numeric_status"] = projected_numeric["numeric_status"]
                    metadata["publication_status"] = projected_numeric["publication_status"]
                    metadata["numeric_validation_binding_status"] = projected_numeric["numeric_validation_binding_status"]
                    if projected_numeric["numeric_validation"]:
                        metadata["numeric_validation"] = projected_numeric["numeric_validation"]
                    # Conversion worker emits its manifest after producing
                    # outputs; only its timezone-qualified timestamp is trusted.
                    # Never guess a zone for legacy job times or file mtimes.
                    completion=next((stamp for stamp in (
                        manifest.get("completed_at"),manifest.get("created_at")
                    ) if conversion_completion_rank({"finished_at":stamp or ""}) is not None),None)
                    if completion:
                        metadata["finished_at"]=str(completion)
                        metadata["completion_evidence_source"]="bound_conversion_manifest"
                    onnx = manifest.get("onnx") or {}
                    shapes = onnx.get("input_shapes") or []
                    if target == "onnx" and isinstance(shapes,list) and len(shapes)==1 and isinstance(shapes[0],(list,tuple)) and len(shapes[0])==4:
                        height, width = shapes[0][2:]
                        if type(height) is int and type(width) is int and 32<=height<=8192 and 32<=width<=8192:
                            metadata.update(image_height=height, image_width=width)
                    execution = manifest.get("execution_evidence") or {}
                    compiled_model = None
                    if target == "cambricon" and isinstance(execution, Mapping):
                        magicmind_evidence = execution.get("magicmind")
                        if isinstance(magicmind_evidence, Mapping):
                            input_types = magicmind_evidence.get("input_dtypes")
                            output_types = magicmind_evidence.get("output_dtypes")
                            compiled_model = {
                                "interface_contract": str(magicmind_evidence.get("interface_contract") or ""),
                                "input_dtypes": list(input_types) if isinstance(input_types, (list, tuple)) else [],
                                "output_dtypes": list(output_types) if isinstance(output_types, (list, tuple)) else [],
                                "precision": "fp16",
                            }
                    metadata["model_io"] = {"onnx":{k:onnx[k] for k in ("input_shapes","input_names","output_names","output_count") if k in onnx},"compiled_model":compiled_model}
                    metadata["execution_evidence"] = dict(execution) if isinstance(execution, Mapping) else {}
                    metadata["execution_evidence_note"] = "" if isinstance(execution, Mapping) else "可选执行证据格式无效，已忽略；文件身份核验不受影响"
                    tool = manifest.get("tool") or {}
                    metadata.update(sdk_name=str(tool.get("name") or ""),sdk_version=str(tool.get("version") or ""),
                                    model_validation_status=str((manifest.get("sophon_validation") or {}).get("model_validation_status") or "unknown"),
                                    manifest_metadata_error="")
                else:
                    metadata["conversion_identity_verified"]=False
                    metadata.setdefault("manifest_digest", "")
                    metadata.setdefault("manifest_integrity_status", "unverified")
                    metadata["manifest_metadata_error"] = (
                        "Manifest与真实产物SHA/大小、任务或源模型不匹配，未采信其模型IO信息"
                        if metadata.get("manifest_integrity_status") in {"unverified", ""}
                        else "Manifest的不可变摘要或 source_manifest 与真实产物/源模型不匹配，未采信其模型IO信息"
                    )
            if target == "cambricon":
                from .cambricon_artifact import verify_magicmind_artifact
                if (not isinstance(metadata.get("execution_evidence"), Mapping)
                        and isinstance(metadata.get("magicmind_job_evidence"), Mapping)):
                    metadata["execution_evidence"] = dict(metadata["magicmind_job_evidence"])
                candidate = {
                    "target": target, "chip_code": str(metadata.get("chip_code") or "").strip().lower(),
                    "file_name": path.name, "source_path": str(path),
                    "sha256": digest, "size_bytes": path.stat().st_size, "metadata": metadata,
                }
                verdict = verify_magicmind_artifact(candidate)
                metadata.pop("magicmind_job_evidence", None)
                if not verdict["valid"]:
                    continue
                metadata["magicmind_format"] = {
                    key: verdict[key] for key in (
                        "valid", "suffix", "legacy", "format", "chip",
                        "interface_contract", "input_dtypes", "output_dtypes",
                    )
                }
                model_io = metadata.get("model_io") if isinstance(metadata.get("model_io"), Mapping) else {"onnx": {}}
                metadata["model_io"] = {
                    **dict(model_io),
                    "compiled_model": {
                        "interface_contract": verdict["interface_contract"],
                        "input_dtypes": list(verdict["input_dtypes"]),
                        "output_dtypes": list(verdict["output_dtypes"]),
                        "precision": "fp16",
                    },
                }
            chip_code = str(metadata.get("chip_code") or "").strip().lower()
            artifact_id = hashlib.sha256(
                f"{project_id}:{algorithm_id}:{version_id}:{target}:{chip_code}:{digest}".encode("utf-8")
            ).hexdigest()[:32]
            result.append({
                "artifact_id": artifact_id,
                "project_id": project_id,
                "algorithm_id": algorithm_id,
                "version_id": version_id,
                "artifact_kind": kind,
                "target": target,
                "chip_code": chip_code,
                "conversion_job_id": job_id,
                "file_name": path.name,
                "source_path": str(path),
                "sha256": digest,
                "size_bytes": path.stat().st_size,
                "metadata": metadata,
            })
        # The same bytes can be compiled by several tasks. Choose their proven
        # latest completion deterministically, without changing content identity.
        result.sort(key=lambda row:conversion_completion_rank(row.get("metadata") or {},row.get("conversion_job_id"),row["sha256"]) or (0,"",""),reverse=True)
        unique=[]
        for row in result:
            identity=(row["target"],row["chip_code"],row["sha256"])
            if identity not in seen:
                seen.add(identity);unique.append(row)
        result=unique
        # Link only an evidenced source digest, never the first PT found.
        originals = [r for r in result if r["target"] == "original"]
        stored = self.repository.list(project_id=project_id,algorithm_id=algorithm_id,version_id=version_id,limit=500)
        for row in result:
            if row["target"] == "original":
                continue
            digest = str(row["metadata"].get("source_sha256") or "")
            sources = [r for r in originals if r["sha256"] == digest]
            if len(sources) == 1:
                existing = [r for r in stored if r["target"] in {"original","training","best","last"} and r["sha256"]==digest]
                if len(existing) <= 1:
                    row["metadata"]["source_artifact_id"] = existing[0]["artifact_id"] if existing else sources[0]["artifact_id"]
        return result

    def register_version_metadata(self, project_id, algorithm_id, version_id):
        """Persist local facts without configuring or contacting any remote target."""
        with model_delivery_version_fence(self.data_dir, project_id, algorithm_id, version_id):
            return self._register_version_metadata_under_fence(project_id,algorithm_id,version_id)

    def _register_version_metadata_under_fence(self, project_id, algorithm_id, version_id):
        algorithm, version = self._current_version(project_id, algorithm_id, version_id)
        if not algorithm or not version or algorithm.get("external_delete_pending") is True:
            return []
        rows = []
        stored_rows = self.repository.list(project_id=project_id,algorithm_id=algorithm_id,version_id=version_id,limit=500)
        for item in self.discover_version_artifacts(project_id, algorithm, version):
            targets = {"original","training","best","last"} if item["target"]=="original" else {item["target"]}
            candidates = [r for r in stored_rows if r["target"] in targets and r["sha256"]==item["sha256"]
                          and str(r.get("chip_code") or "").lower()==str(item.get("chip_code") or "").lower()]
            if len(candidates)>1:
                candidates = [r for r in candidates if r.get("source_path")==item["source_path"]]
            if len(candidates)>1:
                raise PlatformError("MODEL_ARTIFACT_IDENTITY_AMBIGUOUS", "模型元数据补齐身份不唯一", version_id, "请人工核对原Artifact。", 409)
            # Metadata repair never renames/rebinds a delivered file or object.
            value = {**candidates[0], "metadata":item["metadata"]} if candidates else item
            rows.append(self.repository.upsert(value))
        found = {r["artifact_id"] for r in rows}
        for stored in self.repository.list(project_id=project_id,algorithm_id=algorithm_id,version_id=version_id,limit=500):
            meta = stored.get("metadata") or {}
            if (stored["artifact_id"] not in found and meta.get("object_identity_verified") is True
                    and meta.get("task_id") == str(version.get("task_id") or version.get("job_id") or "")
                    and stored.get("storage_status") == "UPLOADED"):
                rows.append(self.repository.upsert({**stored,"metadata":{**meta,**model_metadata(self.data_dir,version,algorithm=algorithm)}}))
        return rows

    def ensure_uploaded(self, discovered: Mapping[str, Any], *, force: bool = False) -> dict[str, Any]:
        from .version_retirement_store import issue_delivery_evidence

        project_id = str(discovered["project_id"])
        algorithm_id = str(discovered["algorithm_id"])
        version_id = str(discovered["version_id"])
        if model_delivery_is_reserved(self.data_dir, project_id, algorithm_id, version_id):
            return self._ensure_uploaded_reserved(discovered, force=force)
        self.repository._refuse_retired_version(project_id, algorithm_id, version_id)
        store, scope = open_retirement_mutation_store(self.algorithms_file(project_id))
        reservation = store.reserve(
            **scope, algorithm_id=algorithm_id, version_id=version_id,
            writer="model_artifact", kind="artifact_upload", owner="model_artifact",
            steps=["upload", f"version:{version_id}"], ttl_seconds=3600,
        )
        with model_delivery_reservation(self.data_dir, project_id, algorithm_id, version_id, reservation):
            result = self._ensure_uploaded_reserved(discovered, force=force)
        persisted = self.repository.get(str(result["artifact_id"]))
        status = result.get("storage_status")
        if (
            persisted and status in ("UPLOADED", "PENDING")
            and persisted.get("project_id") == project_id
            and persisted.get("algorithm_id") == algorithm_id
            and persisted.get("version_id") == version_id
            and all(persisted.get(field) == result.get(field) for field in (
                "sha256", "size_bytes", "object_key", "storage_source_id", "storage_status",
            ))
            and (status == "PENDING" or (persisted.get("object_key") and persisted.get("storage_source_id")))
        ):
            proof = {
                "verdict": "done" if status == "UPLOADED" else "not_applied",
                "natural_key": persisted["artifact_id"],
                "project_id": project_id, "algorithm_id": algorithm_id, "version_id": version_id,
                "sha256": persisted["sha256"], "object_key": persisted["object_key"],
                "storage_source_id": persisted["storage_source_id"],
            }
            store.complete_reservation(
                **scope, reservation_id=reservation["reservation_id"], token=reservation["token"],
                evidence=issue_delivery_evidence(reservation, {"upload": proof}),
            )
        return result

    def _ensure_uploaded_reserved(self, discovered: Mapping[str, Any], *, force: bool) -> dict[str, Any]:
        row = self.repository.upsert(discovered)
        config = self.repository.config()
        source_id = str(config.get("storage_source_id") or "").strip()
        if not source_id:
            return self.repository.patch(str(row["artifact_id"]), storage_status="PENDING", storage_error="尚未配置算法与转换结果存储源")
        provider = self._provider(str(row["project_id"]), source_id)
        source_path = Path(str(row["source_path"])).resolve()
        if not source_path.is_file() or source_path.stat().st_size <= 0:
            return self.repository.patch(str(row["artifact_id"]), storage_status="FAILED", storage_error="模型源文件不存在")
        root_prefix = str(config.get("root_prefix") or "changlian-ai/artifacts")
        object_key = str(row.get("object_key") or "")
        if not object_key or str(row.get("storage_source_id") or "") != source_id:
            object_key = build_artifact_object_key(
                root_prefix=root_prefix,
                project_id=row["project_id"],
                algorithm_id=row["algorithm_id"],
                version_id=row["version_id"],
                target=row["target"],
                chip_code=row.get("chip_code") or "",
                sha256=row["sha256"],
                file_name=row["file_name"],
            )
        if not force and str(row.get("storage_status") or "").upper() == "UPLOADED" and str(row.get("storage_source_id") or "") == source_id:
            try:
                meta = provider.stat(object_key)
                if int(meta.size_bytes) == int(row["size_bytes"]) and (not meta.sha256 or str(meta.sha256) == str(row["sha256"])):
                    public_url = self.public_url(row)
                    if public_url != str(row.get("public_url") or ""):
                        return self.repository.patch(str(row["artifact_id"]), public_url=public_url)
                    return row
            except Exception:
                pass
        self.repository.patch(str(row["artifact_id"]), storage_source_id=source_id, object_key=object_key, storage_status="UPLOADING", storage_error="")
        observe_upload = None
        try:
            if provider.exists(object_key):
                meta = provider.stat(object_key)
                if int(meta.size_bytes) != int(row["size_bytes"]) or (meta.sha256 and str(meta.sha256) != str(row["sha256"])):
                    raise RuntimeError("同名对象已存在但内容校验不一致")
            else:
                upload_metadata = {
                    "sha256": str(row["sha256"]),
                    "algorithm": str(row["algorithm_id"]),
                    "version": str(row["version_id"]),
                    "target": str(row["target"]),
                }
                chip_code = str(row.get("chip_code") or "").strip()
                if chip_code:
                    # OSS custom metadata header names must stay transport-safe.
                    # Underscores can be dropped by intermediaries / OSS while
                    # still being included in the client-side signature, which
                    # yields SignatureDoesNotMatch. Use the canonical hyphenated
                    # header name instead: x-oss-meta-chip-code.
                    upload_metadata["chip-code"] = chip_code
                observe_upload = authorize_model_delivery_effect(
                    self.data_dir, str(row["project_id"]), str(row["algorithm_id"]), str(row["version_id"]),
                    "storage_upload", f"{source_id}:{object_key}",
                )
                meta = provider.upload(
                    object_key,
                    source_path,
                    content_type=mimetypes.guess_type(source_path.name)[0] or "application/octet-stream",
                    metadata=upload_metadata,
                )
            if int(meta.size_bytes) != int(row["size_bytes"]):
                raise RuntimeError("上传后文件大小校验失败")
            if meta.sha256 and str(meta.sha256) != str(row["sha256"]):
                raise RuntimeError("上传后 SHA256 校验失败")
        except Exception as error:
            return self.repository.patch(
                str(row["artifact_id"]), storage_source_id=source_id, object_key=object_key,
                storage_status="FAILED", storage_error=str(error)[:2000],
            )
        uploaded = self.repository.patch(
            str(row["artifact_id"]), storage_source_id=source_id, object_key=object_key,
            storage_status="UPLOADED", storage_error="", uploaded_at=utc_now(),
        )
        public_url = self.public_url(uploaded)
        if public_url:
            uploaded = self.repository.patch(str(row["artifact_id"]), public_url=public_url)
        if observe_upload is not None:
            observe_upload({"artifact_id": uploaded["artifact_id"], "sha256": uploaded["sha256"],
                            "size_bytes": uploaded["size_bytes"], "object_key": object_key})
        return uploaded

    def register_verified_remote_artifact(
        self,
        *,
        project_id: str,
        algorithm_id: str,
        version_id: str,
        target: str,
        file_name: str,
        sha256: str,
        size_bytes: int,
        storage_source_id: str,
        object_key: str,
        source_path: str = "",
        artifact_kind: str = "original",
        metadata: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Register an object already uploaded by a fenced remote execution.

        The object is re-stat'ed here and must expose exact server-visible
        SHA256 + size evidence. This never trusts an Agent-reported object key
        alone and never performs a second upload through the control plane.
        """
        digest = str(sha256 or "").strip().lower()
        if len(digest) != 64 or any(ch not in "0123456789abcdef" for ch in digest):
            raise PlatformError(
                "MODEL_REMOTE_ARTIFACT_HASH_INVALID",
                "远程模型资产哈希无效",
                f"sha256={digest or '<empty>'}",
                "请重新上传模型资产并完成 SHA256 校验。",
                422,
            )
        try:
            expected_size = int(size_bytes)
        except (TypeError, ValueError) as error:
            raise PlatformError(
                "MODEL_REMOTE_ARTIFACT_SIZE_INVALID",
                "远程模型资产大小无效",
                f"size_bytes={size_bytes!r}",
                "请重新上传模型资产并完成文件大小校验。",
                422,
            ) from error
        if expected_size <= 0:
            raise PlatformError(
                "MODEL_REMOTE_ARTIFACT_SIZE_INVALID",
                "远程模型资产大小无效",
                f"size_bytes={expected_size}",
                "请重新上传模型资产并完成文件大小校验。",
                422,
            )
        source_id = str(storage_source_id or "").strip()
        key = str(object_key or "").strip()
        if not source_id or not key:
            raise PlatformError(
                "MODEL_REMOTE_ARTIFACT_OBJECT_INVALID",
                "远程模型资产对象引用不完整",
                f"storage_source_id={source_id!r}, object_key={key!r}",
                "请重新执行远程训练模型上传。",
                422,
            )
        config = self.repository.config()
        configured_source = str(config.get("storage_source_id") or "").strip()
        if not configured_source or configured_source != source_id:
            raise PlatformError(
                "MODEL_REMOTE_ARTIFACT_STORAGE_MISMATCH",
                "远程模型资产未写入当前统一模型存储",
                f"expected={configured_source or '<missing>'}, actual={source_id}",
                "请确认“存储配置 → 算法与转换结果存储”后重新执行远程训练。",
                409,
            )
        provider = self._provider(str(project_id), source_id)
        try:
            object_meta = provider.stat(key)
        except Exception as error:
            raise PlatformError(
                "MODEL_REMOTE_ARTIFACT_NOT_FOUND",
                "远程模型资产对象不可用",
                str(error),
                "请重新上传模型文件后再完成训练归档。",
                409,
            ) from error
        actual_sha = str(object_meta.sha256 or "").strip().lower()
        if int(object_meta.size_bytes) != expected_size or not actual_sha or actual_sha != digest:
            raise PlatformError(
                "MODEL_REMOTE_ARTIFACT_EVIDENCE_MISMATCH",
                "远程模型资产完整性校验失败",
                (
                    f"expected_size={expected_size}, actual_size={int(object_meta.size_bytes)}; "
                    f"expected_sha256={digest}, actual_sha256={actual_sha or '<missing>'}"
                ),
                "请重新上传模型文件；禁止使用缺少服务端 SHA256 元数据的对象。",
                409,
            )
        artifact_metadata = {**dict(metadata or {}), "object_identity_verified": True}
        chip_code = str(
            artifact_metadata.get("chip_code")
            or artifact_metadata.get("chip")
            or artifact_metadata.get("soc_version")
            or ""
        ).strip().lower()
        artifact_id = hashlib.sha256(
            f"{project_id}:{algorithm_id}:{version_id}:{target}:{chip_code}:{digest}".encode("utf-8")
        ).hexdigest()[:32]
        row = self.repository.upsert({
            "artifact_id": artifact_id,
            "project_id": str(project_id),
            "algorithm_id": str(algorithm_id),
            "version_id": str(version_id),
            "artifact_kind": str(artifact_kind or "original"),
            "target": str(target or "original"),
            "chip_code": chip_code,
            "conversion_job_id": "",
            "file_name": Path(str(file_name or "model.pt")).name,
            "source_path": str(source_path or ""),
            "sha256": digest,
            "size_bytes": expected_size,
            "metadata": artifact_metadata,
        })
        uploaded = self.repository.patch(
            str(row["artifact_id"]),
            storage_source_id=source_id,
            object_key=key,
            storage_status="UPLOADED",
            storage_error="",
            uploaded_at=utc_now(),
        )
        public_url = self.public_url(uploaded)
        if public_url:
            uploaded = self.repository.patch(str(row["artifact_id"]), public_url=public_url)
        return uploaded

    def conversion_job_artifact_references(
        self,
        project_id: str,
        conversion_job: Mapping[str, Any],
    ) -> list[dict[str, Any]]:
        """Resolve canonical references owned by a conversion record."""
        project_id = str(project_id or "").strip()
        job_id = str(conversion_job.get("id") or "").strip()
        if not project_id or not job_id:
            return []
        found = {
            str(row["artifact_id"]): row
            for row in self.repository.list_by_conversion_job(project_id, job_id)
        }
        algorithm_id = ""
        version_id = ""
        for source in (conversion_job.get("source_trace"), conversion_job.get("source_meta")):
            if not isinstance(source, Mapping):
                continue
            candidate_algorithm = str(source.get("algorithm_id") or "").strip()
            candidate_version = str(source.get("version_id") or "").strip()
            if candidate_algorithm and candidate_version:
                algorithm_id, version_id = candidate_algorithm, candidate_version
                break
        if not algorithm_id or not version_id:
            source_id = str(conversion_job.get("source_id") or "").strip()
            match = re.fullmatch(r"version::([^:]+)::([^:]+)", source_id)
            if match:
                algorithm_id, version_id = match.group(1), match.group(2)
        if not algorithm_id or not version_id:
            return list(found.values())
        algorithm = next(
            (item for item in list_algorithms(self.algorithms_file(project_id))
             if str(item.get("id") or "") == algorithm_id),
            None,
        )
        version = next(
            (item for item in ((algorithm or {}).get("versions") or [])
             if isinstance(item, Mapping) and str(item.get("id") or "") == version_id),
            None,
        )
        if algorithm is None or version is None:
            return list(found.values())
        for discovered in self.discover_version_artifacts(project_id, algorithm, version):
            if str(discovered.get("conversion_job_id") or "") != job_id:
                continue
            row = self.repository.find_identity(
                project_id, algorithm_id, version_id,
                str(discovered.get("target") or ""),
                str(discovered.get("chip_code") or ""),
                str(discovered.get("sha256") or ""),
            )
            if row is not None:
                found[str(row["artifact_id"])] = row
        return [found[key] for key in sorted(found)]

    def refresh_conversion_artifacts(
        self,
        project_id: str,
        algorithm_id: str,
        version_id: str,
        conversion_job_id: str,
    ) -> list[dict[str, Any]]:
        """Refresh canonical conversion metadata under the version delivery fence."""
        project_id = str(project_id or "").strip()
        algorithm_id = str(algorithm_id or "").strip()
        version_id = str(version_id or "").strip()
        conversion_job_id = str(conversion_job_id or "").strip()
        if not project_id or not algorithm_id or not version_id or not conversion_job_id:
            return []
        with model_delivery_version_fence(
            self.data_dir, project_id, algorithm_id, version_id,
        ):
            algorithm, version = self._current_version(
                project_id, algorithm_id, version_id,
            )
            if (
                algorithm is None
                or version is None
                or algorithm.get("external_delete_pending") is True
            ):
                # Board validation may finish while rollback/external retirement
                # is purging this version. Never recreate a canonical row after
                # the version delivery lifecycle has retired it.
                return []
            matches = [item for item in self.discover_version_artifacts(project_id, algorithm, version)
                       if str(item.get("conversion_job_id") or "") == conversion_job_id]
            if not matches:
                return []
            if model_delivery_is_reserved(self.data_dir, project_id, algorithm_id, version_id):
                return [self.repository.upsert(item) for item in matches]
            from .version_retirement_store import issue_delivery_evidence

            store, scope = open_retirement_mutation_store(self.algorithms_file(project_id))
            reservation = store.reserve(
                **scope, algorithm_id=algorithm_id, version_id=version_id, writer="conversion_archive",
                kind="conversion_archive", owner=conversion_job_id, steps=["artifacts"],
            )
            with model_delivery_reservation(self.data_dir, project_id, algorithm_id, version_id, reservation):
                rows = [self.repository.upsert(item) for item in matches]
            persisted = [self.repository.get(row["artifact_id"]) for row in rows]
            if all(row and row["conversion_job_id"] == conversion_job_id and row["sha256"] == original["sha256"]
                   and (row["project_id"], row["algorithm_id"], row["version_id"]) == (project_id, algorithm_id, version_id)
                   for row, original in zip(persisted, rows)):
                proof = {"verdict": "done", "natural_key": conversion_job_id, "project_id": project_id,
                         "algorithm_id": algorithm_id, "version_id": version_id,
                         "artifact_ids": [row["artifact_id"] for row in rows]}
                store.complete_reservation(**scope, reservation_id=reservation["reservation_id"], token=reservation["token"],
                                           evidence=issue_delivery_evidence(reservation, {"artifacts": proof}))
            return rows

    def ingest_version(self, project_id: str, algorithm: Mapping[str, Any], version: Mapping[str, Any]) -> dict[str, int]:
        summary = {"discovered": 0, "uploaded": 0, "failed": 0, "pending": 0}
        algorithm_id = str(algorithm.get("id") or "").strip()
        version_id = str(version.get("id") or "").strip()
        if not algorithm_id or not version_id:
            return summary
        with model_delivery_version_fence(
            self.data_dir, str(project_id), algorithm_id, version_id,
        ):
            current_algorithm, current_version = self._current_version(
                str(project_id), algorithm_id, version_id,
            )
            if (
                current_algorithm is None
                or current_version is None
                or current_algorithm.get("external_delete_pending") is True
            ):
                # run_auto_upload_once may hold a stale list snapshot while a
                # concurrent rollback/delete or external hard-delete retires
                # this version. Never revive a canonical row/object after purge.
                return summary
            for item in self.discover_version_artifacts(
                str(project_id), current_algorithm, current_version,
            ):
                summary["discovered"] += 1
                row = self.ensure_uploaded(item)
                status = str(row.get("storage_status") or "PENDING").upper()
                if status == "UPLOADED":
                    summary["uploaded"] += 1
                elif status == "FAILED":
                    summary["failed"] += 1
                else:
                    summary["pending"] += 1
        return summary

    def run_auto_upload_once(self) -> dict[str, int]:
        summary = {"versions": 0, "discovered": 0, "uploaded": 0, "failed": 0, "pending": 0}
        config = self.repository.config()
        if not bool(config.get("auto_upload_enabled")) or not str(config.get("storage_source_id") or "").strip():
            return summary
        projects = _json_load(self.data_dir / "projects.json", [])
        if not isinstance(projects, list):
            return summary
        for project in projects:
            project_id = str(project.get("id") or "") if isinstance(project, dict) else ""
            if not project_id:
                continue
            for algorithm in list_algorithms(self.algorithms_file(project_id)):
                for version in algorithm.get("versions") or []:
                    if not isinstance(version, dict) or version.get("artifact_verified") is not True:
                        continue
                    summary["versions"] += 1
                    current = self.ingest_version(project_id, algorithm, version)
                    for key in ("discovered", "uploaded", "failed", "pending"):
                        summary[key] += current[key]
        return summary

    def _purge_remote_objects(
        self,
        project_id: str,
        rows: list[Mapping[str, Any]],
        *,
        error_code: str,
        message: str,
        solution: str,
    ) -> int:
        """Delete immutable delivery objects before their canonical rows."""
        remote_deleted = 0
        errors: list[str] = []
        for row in rows:
            source_id = str(row.get("storage_source_id") or "").strip()
            object_key = str(row.get("object_key") or "").strip()
            if not source_id or not object_key:
                continue
            try:
                provider = self._provider(str(project_id), source_id)
                if provider.exists(object_key):
                    provider.delete(object_key)
                remote_deleted += 1
            except Exception as error:
                errors.append(
                    f"{row.get('artifact_id') or '-'} {object_key}: {error}"
                )
        if errors:
            raise PlatformError(
                error_code,
                message,
                "；".join(errors[:10]),
                solution,
                409,
            )
        return remote_deleted

    def purge_version(
        self, project_id: str, algorithm_id: str, version_id: str,
    ) -> dict[str, Any]:
        """Purge one version's immutable objects before dropping canonical rows."""
        rows: list[dict[str, Any]] = []
        offset = 0
        while True:
            page = self.repository.list(
                project_id=str(project_id),
                algorithm_id=str(algorithm_id),
                version_id=str(version_id),
                limit=500,
                offset=offset,
            )
            rows.extend(page)
            if len(page) < 500:
                break
            offset += len(page)
        remote_deleted = self._purge_remote_objects(
            str(project_id),
            rows,
            error_code="ALGORITHM_VERSION_ARTIFACT_PURGE_FAILED",
            message="算法版本模型成果清理失败",
            solution=(
                "请检查算法与转换结果存储的删除权限后重试版本清理；"
                "平台不会在远端对象删除结果不确定时删除对应 ModelArtifact 记录。"
            ),
        )
        removed = self.repository.delete_version(
            str(project_id), str(algorithm_id), str(version_id),
        )
        return {
            "artifacts_deleted": len(removed),
            "remote_objects_deleted": remote_deleted,
        }

    def purge_algorithm(self, project_id: str, algorithm_id: str) -> dict[str, Any]:
        """Remove model-delivery objects and rows for a deleted algorithm.

        Remote objects are deleted before metadata rows so a storage permission
        failure cannot silently orphan an object while reporting the purge done.
        The operation is idempotent: already-missing objects are accepted.
        """
        rows: list[dict[str, Any]] = []
        offset = 0
        while True:
            page = self.repository.list(
                project_id=str(project_id),
                algorithm_id=str(algorithm_id),
                limit=500,
                offset=offset,
            )
            rows.extend(page)
            if len(page) < 500:
                break
            offset += len(page)
        remote_deleted = self._purge_remote_objects(
            str(project_id),
            rows,
            error_code="EXTERNAL_ALGORITHM_ARTIFACT_PURGE_FAILED",
            message="外部算法模型成果清理失败",
            solution=(
                "请检查算法与转换结果存储的删除权限后重新同步；"
                "平台不会在模型成果未清理完成时删除算法主记录。"
            ),
        )
        removed = self.repository.delete_algorithm(str(project_id), str(algorithm_id))
        return {
            "artifacts_deleted": len(removed),
            "remote_objects_deleted": remote_deleted,
        }

    def purge_confirmed_artifact(self, frozen: Mapping[str, Any], recovery_dir: Path, *, before_delete=None) -> None:
        """One verified cleanup-plan item, with a checked local recovery copy.

        Called only under the existing delivery version fence. A canonical key
        and absence of other references are required even for historic rows.
        Unknown/shared ownership fails closed instead of guessing a prefix.
        """
        artifact_id = str(frozen["artifact_id"])
        from .external_algorithm_cleanup import assert_safe_cleanup_path
        recovery_dir = Path(recovery_dir)
        backup = recovery_dir / (artifact_id + ".bin")
        if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}", artifact_id):
            raise PlatformError("EXTERNAL_CLEANUP_ARTIFACT_INVALID", "产物身份非法", "", "请核对清理计划。", 409)
        assert_safe_cleanup_path(backup, self.data_dir)
        def verified_backup():
            if backup.is_symlink() or not backup.is_file():
                return False
            digest = hashlib.sha256()
            with backup.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
            return backup.stat().st_size == int(frozen["size_bytes"]) and digest.hexdigest() == frozen["sha256"]
        with closing(self.repository._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            current = db.execute("SELECT * FROM model_artifacts WHERE artifact_id=?", (artifact_id,)).fetchone()
            if current is None:
                if verified_backup():
                    return
                raise PlatformError("EXTERNAL_CLEANUP_ARTIFACT_CHANGED", "产物记录已变化且没有可信恢复副本", "", "请核验清理回执。", 409)
            for key in ("project_id", "algorithm_id", "version_id", "sha256", "storage_source_id", "object_key", "source_path", "size_bytes"):
                if str(current[key] or "") != str(frozen.get(key) or ""):
                    raise PlatformError("EXTERNAL_CLEANUP_ARTIFACT_CHANGED", "产物身份已变化", "", "请重新核验清理计划。", 409)
            source_id, key = str(current["storage_source_id"] or ""), str(current["object_key"] or "")
            provider = None
            if source_id or key:
                expected = build_artifact_object_key(
                    root_prefix=self.repository.config().get("root_prefix") or "changlian-ai/artifacts",
                    project_id=current["project_id"], algorithm_id=current["algorithm_id"], version_id=current["version_id"],
                    target=current["target"], chip_code=current["chip_code"], sha256=current["sha256"], file_name=current["file_name"],
                )
                if not source_id or key != expected:
                    raise PlatformError("EXTERNAL_CLEANUP_OBJECT_UNVERIFIED", "OSS对象归属未验证", "", "保留对象并核对完整身份。", 409)
                shared = db.execute("SELECT 1 FROM model_artifacts WHERE storage_source_id=? AND object_key=? AND artifact_id<>? LIMIT 1", (source_id, key, artifact_id)).fetchone()
                if shared:
                    raise PlatformError("EXTERNAL_CLEANUP_OBJECT_SHARED", "OSS对象仍有其他产物引用", "", "保留共享对象并核对引用。", 409)
                provider = self._provider(str(current["project_id"]), source_id)
            if not verified_backup():
                recovery_dir.mkdir(parents=True, exist_ok=True)
                temporary = backup.with_suffix(".partial")
                assert_safe_cleanup_path(temporary, self.data_dir)
                if provider and provider.exists(key):
                    provider.download(key, temporary)
                else:
                    source_path = Path(str(current["source_path"]))
                    assert_safe_cleanup_path(source_path, self.project_dir(str(current["project_id"])))
                    if source_path.is_symlink() or not source_path.is_file():
                        raise PlatformError("EXTERNAL_CLEANUP_BACKUP_MISSING", "缺少可验证的模型恢复副本", "", "保留产物记录并人工核验。", 409)
                    shutil.copyfile(source_path, temporary)
                temporary.replace(backup)
                if not verified_backup():
                    raise PlatformError("EXTERNAL_CLEANUP_BACKUP_INVALID", "模型恢复副本校验失败", "", "保留产物并核对SHA。", 409)
            if provider and provider.exists(key):
                # An existing recovery copy cannot authorize deleting an object
                # that was replaced since a failed attempt.
                verification = backup.with_suffix(".verify")
                assert_safe_cleanup_path(verification, self.data_dir)
                provider.download(key, verification)
                digest = hashlib.sha256()
                with verification.open("rb") as stream:
                    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                        digest.update(chunk)
                if verification.stat().st_size != int(frozen["size_bytes"]) or digest.hexdigest() != frozen["sha256"]:
                    raise PlatformError("EXTERNAL_CLEANUP_OBJECT_CHANGED", "OSS对象内容已变化", "", "保留对象并核验恢复副本。", 409)
                verification.unlink()
                if before_delete:
                    before_delete()
                provider.delete(key)
                if provider.exists(key):
                    raise PlatformError("EXTERNAL_CLEANUP_OBJECT_DELETE_UNCONFIRMED", "OSS对象删除未确认", "", "保留记录并重试清理。", 409)
            if before_delete:
                before_delete()
            db.execute("DELETE FROM model_artifacts WHERE artifact_id=?", (artifact_id,))
            db.commit()

    def retry(self, artifact_id: str) -> dict[str, Any]:
        initial = self.repository.get(artifact_id)
        if initial is None:
            raise PlatformError("MODEL_ARTIFACT_NOT_FOUND", "模型资产不存在", artifact_id, "请刷新模型资产列表。", 404)
        project_id = str(initial.get("project_id") or "")
        algorithm_id = str(initial.get("algorithm_id") or "")
        version_id = str(initial.get("version_id") or "")
        with model_delivery_version_fence(
            self.data_dir, project_id, algorithm_id, version_id,
        ):
            row = self.repository.get(artifact_id)
            if row is None:
                raise PlatformError("MODEL_ARTIFACT_NOT_FOUND", "模型资产不存在", artifact_id, "请刷新模型资产列表。", 404)
            algorithm, version = self._current_version(
                project_id, algorithm_id, version_id,
            )
            if algorithm is not None and algorithm.get("external_delete_pending") is True:
                raise PlatformError(
                    "MODEL_ARTIFACT_ALGORITHM_RETIRING",
                    "外部算法正在退役，不能重新上传模型资产",
                    f"artifact={artifact_id}; algorithm={algorithm_id}",
                    "请等待新畅联同步完成；远端已删除算法的本地产物不会被重新创建。",
                    409,
                )
            if version is None:
                raise PlatformError(
                    "MODEL_ARTIFACT_VERSION_RETIRED",
                    "算法版本已退役，不能重新上传模型资产",
                    f"artifact={artifact_id}; version={version_id}",
                    "请刷新模型资产列表；版本退役后的产物只能由版本级清理/审计流程处理。",
                    409,
                )
            discovered = {
                "artifact_id": row["artifact_id"], "project_id": row["project_id"], "algorithm_id": row["algorithm_id"],
                "version_id": row["version_id"], "artifact_kind": row["artifact_kind"], "target": row["target"],
                "conversion_job_id": row.get("conversion_job_id") or "", "file_name": row["file_name"],
                "source_path": row["source_path"], "sha256": row["sha256"], "size_bytes": row["size_bytes"],
                "metadata": row.get("metadata") or {},
            }
            return self.ensure_uploaded(discovered, force=True)

    def deployment_activation_dry_run(
        self,
        project_id: str,
        algorithm_id: str,
        version_id: str,
        *,
        operation_id: str = "",
        expected_current_version_id: str | None = None,
    ) -> dict[str, Any]:
        """Read-only deployment activation plan; never mutates state or calls devices.

        Covers operation_id idempotency, duplicate/lost-response requests, late
        requests bound to an obsolete current version and concurrency conflicts
        (the observed current pointer is returned so a caller can pass it back as
        ``expected_current_version_id``). No real device or external platform is
        contacted; hardware acceptance is explicitly NOT_VERIFIED.
        """
        result: dict[str, Any] = {
            "schema": "deployment-activation-dry-run-v1",
            "dry_run": True,
            "state_unchanged": True,
            "would_change_state": False,
            "operation_id": str(operation_id or ""),
            "project_id": str(project_id or ""),
            "algorithm_id": str(algorithm_id or ""),
            "version_id": str(version_id or ""),
            "current_version_id": "",
            "expected_current_version_id": (
                None if expected_current_version_id is None else str(expected_current_version_id)
            ),
            "already_current": False,
            "idempotent": False,
            "already_applied": False,
            "stale_request": False,
            "operation_conflict": False,
            "activation_eligible": False,
            "artifacts": [],
            "formal_activation_artifacts": [],
            "unverified_attachment_artifacts": [],
            "hardware_acceptance": "NOT_VERIFIED",
            "device_calls": False,
            "external_platform_calls": False,
            "dependency_check": "NOT_EVALUATED",
            "blockers": [],
            "code": "",
            "side_effects": [],
        }
        try:
            algorithm, version = self._current_version(project_id, algorithm_id, version_id)
        except Exception as error:  # noqa: BLE001 - dry-run returns a plan, never crashes
            result.update(code="PLAN_UNAVAILABLE",
                          blockers=[f"{type(error).__name__}: {error}"[:300]])
            return result
        if algorithm is None:
            result.update(code="ALGORITHM_NOT_FOUND", blockers=["算法不存在"])
            return result
        try:
            current = resolve_current_version_id(algorithm) or ""
        except Exception as error:  # noqa: BLE001
            result.update(code="ALGORITHM_CURRENT_VERSION_INVALID",
                          blockers=[f"{type(error).__name__}: {error}"[:300]])
            return result
        result["current_version_id"] = str(current)
        guard = _dry_run_operation_guard(
            algorithm, operation_id, expected_current_version_id, current,
            action="activate", target_version_id=version_id,
        )
        result.update(
            already_applied=guard["already_applied"],
            stale_request=guard["stale_request"],
            operation_conflict=guard["operation_conflict"],
            code=guard["code"],
        )
        if guard["code"]:
            result["idempotent"] = bool(guard["already_applied"])
            result["blockers"].append(guard["reason"] or guard["code"])
            return result
        if version is None:
            result.update(code="ALGORITHM_VERSION_NOT_FOUND", blockers=["版本不存在"])
            return result
        result["already_current"] = str(current) == str(version_id)
        discovered = self.discover_version_artifacts(project_id, algorithm, version)
        formal: list[str] = []
        attachments: list[str] = []
        for item in discovered:
            preflight = delivery_artifact_quality_preflight(self.data_dir, item)
            artifact_id = str(item.get("artifact_id") or "")
            result["artifacts"].append({
                "artifact_id": artifact_id,
                "target": str(item.get("target") or ""),
                "file_name": str(item.get("file_name") or ""),
                "sha256": str(item.get("sha256") or ""),
                "formal_activation_eligible": bool(preflight["formal_activation_eligible"]),
                "attachment_delivery_allowed": bool(preflight["attachment_delivery_allowed"]),
                "delivery_presentation": preflight["delivery_presentation"],
                "hardware_acceptance": preflight["hardware_acceptance"],
                "code": preflight["code"],
                "reasons": list(preflight["reasons"])[:6],
            })
            if preflight["formal_activation_eligible"]:
                formal.append(artifact_id)
            elif preflight["attachment_delivery_allowed"]:
                attachments.append(artifact_id)
        result["formal_activation_artifacts"] = formal
        result["unverified_attachment_artifacts"] = attachments
        blockers = result["blockers"]
        if not discovered:
            blockers.append("NO_DELIVERABLE_ARTIFACTS")
        original_ready = any(
            row["formal_activation_eligible"] and row["target"] in _ORIGINAL_TARGETS
            for row in result["artifacts"]
        )
        if discovered and not original_ready:
            blockers.append("ORIGINAL_MODEL_NOT_DELIVERABLE")
        result["activation_eligible"] = not blockers
        if result["already_current"] and not blockers:
            result["idempotent"] = True
            result["code"] = "ALGORITHM_VERSION_ALREADY_CURRENT"
        result["would_change_state"] = bool(result["activation_eligible"] and not result["already_current"])
        return result

    def rollback_dry_run(
        self,
        project_id: str,
        algorithm_id: str,
        target_version_id: str,
        *,
        operation_id: str = "",
        expected_current_version_id: str | None = None,
    ) -> dict[str, Any]:
        """Read-only rollback plan (product invariant: rollback deletes current).

        Returns the deletion/pointer plan and operation_id/concurrency guards
        without changing the algorithm pointer, version rows, artifacts, remote
        archives or any real device. ``state_unchanged`` is always True for the
        dry-run itself; ``would_change_state`` describes the real operation.
        """
        result: dict[str, Any] = {
            "schema": "deployment-rollback-dry-run-v1",
            "dry_run": True,
            "state_unchanged": True,
            "would_change_state": False,
            "operation_id": str(operation_id or ""),
            "project_id": str(project_id or ""),
            "algorithm_id": str(algorithm_id or ""),
            "target_version_id": str(target_version_id or ""),
            "current_version_id": "",
            "expected_current_version_id": (
                None if expected_current_version_id is None else str(expected_current_version_id)
            ),
            "idempotent": False,
            "already_applied": False,
            "stale_request": False,
            "operation_conflict": False,
            "deleted_version_id": "",
            "deletion_artifacts": [],
            "remote_delete": "DRY_RUN_NOT_PERFORMED",
            "cleanup": "DRY_RUN_NOT_PERFORMED",
            "hardware_acceptance": "NOT_VERIFIED",
            "device_calls": False,
            "external_platform_calls": False,
            "dependency_check": "NOT_EVALUATED",
            "blockers": [],
            "code": "",
            "side_effects": [],
        }
        try:
            algorithm, _ = self._current_version(project_id, algorithm_id, target_version_id)
        except Exception as error:  # noqa: BLE001
            result.update(code="PLAN_UNAVAILABLE",
                          blockers=[f"{type(error).__name__}: {error}"[:300]])
            return result
        if algorithm is None:
            result.update(code="ALGORITHM_NOT_FOUND", blockers=["算法不存在"])
            return result
        try:
            current = resolve_current_version_id(algorithm) or ""
        except Exception as error:  # noqa: BLE001
            result.update(code="ALGORITHM_CURRENT_VERSION_INVALID",
                          blockers=[f"{type(error).__name__}: {error}"[:300]])
            return result
        result["current_version_id"] = str(current)
        versions = [row for row in (algorithm.get("versions") or []) if isinstance(row, Mapping)]
        target = next((row for row in versions if str(row.get("id") or "") == str(target_version_id)), None)
        guard = _dry_run_operation_guard(
            algorithm, operation_id, expected_current_version_id, current,
            action="rollback_and_delete", target_version_id=target_version_id,
        )
        result.update(
            already_applied=guard["already_applied"],
            stale_request=guard["stale_request"],
            operation_conflict=guard["operation_conflict"],
            code=guard["code"],
        )
        if guard["code"]:
            result["idempotent"] = bool(guard["already_applied"])
            result["blockers"].append(guard["reason"] or guard["code"])
            return result
        if target is None:
            result.update(code="ALGORITHM_VERSION_NOT_FOUND", blockers=["目标版本不存在"])
            return result
        if str(current) == str(target_version_id):
            result.update(code="ALGORITHM_VERSION_ALREADY_CURRENT", idempotent=True,
                          blockers=["目标版本已经是当前版本"])
            return result
        current_version = next(
            (row for row in versions if str(row.get("id") or "") == str(current)), None,
        )
        if current_version is not None:
            for item in self.discover_version_artifacts(
                project_id, algorithm, dict(current_version),
            ):
                preflight = delivery_artifact_quality_preflight(self.data_dir, item)
                result["deletion_artifacts"].append({
                    "artifact_id": str(item.get("artifact_id") or ""),
                    "target": str(item.get("target") or ""),
                    "file_name": str(item.get("file_name") or ""),
                    "sha256": str(item.get("sha256") or ""),
                    "delivery_presentation": preflight["delivery_presentation"],
                })
        result["deleted_version_id"] = str(current)
        result["would_change_state"] = True
        return result

    def download(self, artifact_id: str):
        row = self.repository.get(artifact_id)
        if row is None or str(row.get("storage_status") or "").upper() != "UPLOADED":
            raise PlatformError("MODEL_ARTIFACT_NOT_FOUND", "模型资产不存在或尚未上传", artifact_id, "请重新执行资产上传。", 404)
        provider = self._provider(str(row["project_id"]), str(row["storage_source_id"]))
        return row, provider


def record_version_model_metadata(algorithms_path, algorithm_id, version_id):
    """Training/conversion completion uses the existing canonical asset owner."""
    path = Path(algorithms_path)
    if path.parent.parent.name != "projects":
        return []
    data_dir = path.parent.parent.parent
    service = ModelArtifactService(data_dir=data_dir, project_dir=lambda pid: data_dir / "projects" / pid,
        algorithms_file=lambda pid: data_dir / "projects" / pid / "algorithms.json",
        storage_sources_factory=lambda: open_default_storage_source_repository(data_dir),
        storage_credentials_factory=lambda: SecretCredentialStore(KeyringSecretStore()))  # never accessed during metadata registration
    return service.register_version_metadata(path.parent.name, str(algorithm_id), str(version_id))


def register_risk_confirmed_conversion_artifact(
    data_dir, *, project_id: str, algorithm_id: str, version_id: str,
    conversion_job_id: str, manifest_path: Path, artifact_record: Mapping[str, Any],
    confirmation_record: Mapping[str, Any], source_sha256: str, params: Mapping[str, Any],
    finished_at: str = "",
) -> dict[str, Any]:
    """Explicit artifact owner entry for one risk-confirmed same-attempt BModel.

    Bypasses only the generic successful-status discovery gate; it still uses
    the same version delivery fence, reservation store and canonical artifact
    repository. Never touches other artifacts in the version.
    """
    from .algorithms import list_algorithms
    from .conversion import file_record, verify_source_manifest_digest
    from .version_retirement_store import issue_delivery_evidence

    data_dir = Path(data_dir)
    project_id = str(project_id or "").strip()
    algorithm_id = str(algorithm_id or "").strip()
    version_id = str(version_id or "").strip()
    conversion_job_id = str(conversion_job_id or "").strip()
    if not (project_id and algorithm_id and version_id and conversion_job_id):
        return {"status": "rejected", "reason": "风险确认产物缺少项目/算法/版本/job 绑定"}
    manifest_path = Path(manifest_path)
    if manifest_path.is_symlink() or not manifest_path.is_file() or manifest_path.stat().st_size > 2 * 1024 * 1024:
        return {"status": "rejected", "reason": "归档清单缺失、过大或为符号链接"}
    try:
        manifest = _json_load(manifest_path, {})
    except Exception:
        manifest = {}
    if not isinstance(manifest, dict):
        return {"status": "rejected", "reason": "归档清单格式无效"}
    integrity = verify_source_manifest_digest(manifest)
    if not (integrity.get("present") and integrity.get("valid")):
        return {"status": "rejected", "reason": f"归档清单摘要未通过：{integrity.get('reason') or '未记录'}"}
    if str(manifest.get("job_id") or "") != conversion_job_id:
        return {"status": "rejected", "reason": "归档清单 job 身份与当前确认不一致"}
    manifest_confirmation = manifest.get("risk_confirmation")
    if (not isinstance(manifest_confirmation, Mapping)
            or str(manifest_confirmation.get("confirmation_id") or "")
            != str(confirmation_record.get("confirmation_id") or "")
            or int(manifest_confirmation.get("attempt") or 0)
            != int(confirmation_record.get("attempt") or 0)):
        return {"status": "rejected", "reason": "归档清单风险确认身份与当前确认不一致"}
    if str((manifest.get("source") or {}).get("sha256") or "") != str(source_sha256 or ""):
        return {"status": "rejected", "reason": "归档清单源模型摘要与当前确认不一致"}
    document = manifest.get("source_manifest")
    if not isinstance(document, Mapping) or document.get("schema_version") != 1 or \
            (document.get("source") or {}).get("sha256") != str(source_sha256 or ""):
        return {"status": "rejected", "reason": "归档清单 source_manifest 与源身份不一致"}
    artifact_path = Path(str(artifact_record.get("path") or ""))
    if artifact_path.is_symlink() or not artifact_path.is_file():
        return {"status": "rejected", "reason": "确认的 BModel 归档文件缺失"}
    actual = file_record(artifact_path)
    if (actual["name"] != artifact_record.get("name") or actual["sha256"] != artifact_record.get("sha256")
            or actual["size_bytes"] != artifact_record.get("size_bytes")):
        return {"status": "rejected", "reason": "确认的 BModel 归档身份在登记前发生变化"}
    outputs = [row for row in (manifest.get("outputs") or []) if isinstance(row, Mapping)]
    matching = [row for row in outputs if row.get("name") == actual["name"]
                and row.get("sha256") == actual["sha256"] and row.get("size_bytes") == actual["size_bytes"]]
    if len(matching) != 1:
        return {"status": "rejected", "reason": "归档清单未唯一绑定本次确认的 BModel"}
    algorithms_path = data_dir / "projects" / project_id / "algorithms.json"
    algorithms = list_algorithms(algorithms_path)
    algorithm = next((row for row in algorithms if str(row.get("id") or "") == algorithm_id), None)
    version = next((row for row in (algorithm or {}).get("versions") or []
                    if str(row.get("id") or "") == version_id), None)
    if algorithm is None or version is None:
        return {"status": "version_missing", "reason": "目标算法版本不存在"}
    if (algorithm.get("external_delete_pending") is True or version.get("retired") is True
            or str(version.get("retirement_status") or "").lower() in {"retired", "retiring"}):
        return {"status": "version_retired", "reason": "目标版本处于退休或删除中，禁止重新登记产物"}
    service = ModelArtifactService(
        data_dir=data_dir,
        project_dir=lambda pid: data_dir / "projects" / str(pid),
        algorithms_file=lambda pid: data_dir / "projects" / str(pid) / "algorithms.json",
        storage_sources_factory=lambda: open_default_storage_source_repository(data_dir),
        storage_credentials_factory=lambda: SecretCredentialStore(KeyringSecretStore()),
    )
    from .model_metadata import model_metadata
    chip_code = str(params.get("chip") or "").strip().lower()
    target = "sophon"
    artifact_id = hashlib.sha256(
        f"{project_id}:{algorithm_id}:{version_id}:{target}:{chip_code}:{actual['sha256']}".encode("utf-8")
    ).hexdigest()[:32]
    evidence = confirmation_record.get("evidence") if isinstance(confirmation_record.get("evidence"), Mapping) else {}
    contract_labels = list(evidence.get("labels") or [])
    if (not contract_labels
            or any(not isinstance(item, str) or not item.strip() for item in contract_labels)):
        return {"status": "rejected", "reason": "确认回执缺少独立核验的标签顺序"}
    metadata = {
        **model_metadata(data_dir, version, dict(params), algorithm=algorithm),
        "chip_code": chip_code,
        "requested_parameters": dict(params),
        "conversion_parameters": dict(params),
        "finished_at": finished_at,
        "conversion_output_sha256": actual["sha256"],
        "conversion_output_size": actual["size_bytes"],
        "source_sha256": str(source_sha256 or ""),
        "validation_status": "risk_confirmed_numeric_difference",
        "conversion_status": "risk_confirmed",
        "runtime_verified": False,
        "hardware_verified": False,
        "manifest_path": str(manifest_path),
        "manifest_digest": str(integrity.get("recorded") or ""),
        "manifest_integrity_status": "digest_verified",
        "conversion_identity_verified": True,
        "numeric_status": "failed",
        "publication_status": "not_published",
        "numeric_validation_binding_status": "risk_confirmed_diagnostic_only",
        "source_manifest": source_manifest_summary(manifest),
        "model_io": {
            "onnx": {key: (manifest.get("onnx") or {}).get(key)
                     for key in ("input_shapes", "input_names", "output_names", "output_count")
                     if key in (manifest.get("onnx") or {})},
            "compiled_model": None,
        },
        "risk_confirmation": {
            "confirmation_id": str(confirmation_record.get("confirmation_id") or ""),
            "confirmed_by": str(confirmation_record.get("confirmed_by") or ""),
            "confirmed_at": str(confirmation_record.get("confirmed_at") or ""),
            "evidence_digest": str(confirmation_record.get("evidence_digest") or ""),
            "job_id": conversion_job_id,
            "attempt": int(confirmation_record.get("attempt") or 0),
            "artifact_sha256": actual["sha256"],
        },
    }
    if metadata.get("label_validation_status") == "CONFLICT":
        return {"status": "rejected", "reason": "目标版本标签合同与确认标签冲突"}
    if metadata.get("tags"):
        if list(metadata["tags"]) != contract_labels:
            return {"status": "rejected", "reason": "目标版本标签顺序与独立核验标签不一致"}
    else:
        metadata.update({
            "tags": contract_labels,
            "class_mapping": [{"class_id": index, "code": code}
                              for index, code in enumerate(contract_labels)],
            "class_count": len(contract_labels),
            "label_source": "risk_confirmed_source_contract",
            "label_validation_status": "VERIFIED",
            "label_error": "",
        })
    discovered = {
        "artifact_id": artifact_id, "project_id": project_id, "algorithm_id": algorithm_id,
        "version_id": version_id, "artifact_kind": "conversion", "target": target,
        "chip_code": chip_code, "conversion_job_id": conversion_job_id,
        "file_name": actual["name"], "source_path": str(artifact_path),
        "sha256": actual["sha256"], "size_bytes": actual["size_bytes"], "metadata": metadata,
    }
    with model_delivery_version_fence(data_dir, project_id, algorithm_id, version_id):
        if model_delivery_is_reserved(data_dir, project_id, algorithm_id, version_id):
            rows = [service.repository.upsert(discovered)]
        else:
            store, scope = open_retirement_mutation_store(algorithms_path)
            reservation = store.reserve(
                **scope, algorithm_id=algorithm_id, version_id=version_id,
                writer="conversion_archive", kind="conversion_archive",
                owner=conversion_job_id, steps=["artifacts", f"version:{version_id}"],
                ttl_seconds=3600,
            )
            with model_delivery_reservation(data_dir, project_id, algorithm_id, version_id, reservation):
                rows = [service.repository.upsert(discovered)]
            persisted = service.repository.get(rows[0]["artifact_id"])
            if (persisted and persisted.get("conversion_job_id") == conversion_job_id
                    and persisted.get("sha256") == actual["sha256"]
                    and (persisted.get("project_id"), persisted.get("algorithm_id"),
                         persisted.get("version_id")) == (project_id, algorithm_id, version_id)):
                proof = {"verdict": "done", "natural_key": conversion_job_id,
                         "project_id": project_id, "algorithm_id": algorithm_id,
                         "version_id": version_id, "artifact_ids": [persisted["artifact_id"]]}
                store.complete_reservation(
                    **scope, reservation_id=reservation["reservation_id"], token=reservation["token"],
                    evidence=issue_delivery_evidence(reservation, {"artifacts": proof}),
                )
    row = service.repository.get(rows[0]["artifact_id"])
    if row is None:
        return {"status": "failed", "reason": "风险确认产物登记后未读回"}
    return {
        "status": "registered", "artifact_id": str(row["artifact_id"]),
        "artifact": {
            "artifact_id": str(row["artifact_id"]), "file_name": row["file_name"],
            "sha256": row["sha256"], "size_bytes": row["size_bytes"],
            "source_path": row["source_path"], "storage_status": row["storage_status"],
            "target": row["target"], "chip_code": row["chip_code"],
        },
        "reason": "",
    }


def refresh_conversion_artifact_registration(
    data_dir, project_id, algorithm_id, version_id, conversion_job_id,
) -> dict[str, Any]:
    """Register one conversion job's artifacts and report what really happened.

    ``ModelArtifactService.refresh_conversion_artifacts`` returns an empty list
    both for an unreachable/retired version and for a job whose outputs matched
    nothing. Neither may be reported as a successful registration, so this owner
    turns the result into one explicit status plus the stable artifact identities.
    """
    data_dir = Path(data_dir)
    project_id = str(project_id or "").strip()
    algorithm_id = str(algorithm_id or "").strip()
    version_id = str(version_id or "").strip()
    conversion_job_id = str(conversion_job_id or "").strip()
    result: dict[str, Any] = {
        "status": "not_bound", "artifacts_registered": 0, "artifact_ids": [],
        "reason": "转换任务未绑定正式算法版本", "error_code": "",
    }
    if not (project_id and algorithm_id and version_id and conversion_job_id):
        return result
    algorithms_path = data_dir / "projects" / project_id / "algorithms.json"
    try:
        algorithms = list_algorithms(algorithms_path)
    except Exception as error:  # an unreadable catalog is never "nothing to register"
        result.update(status="failed", error_code=type(error).__name__,
                      reason=f"算法目录无法读取：{error}"[:300])
        return result
    algorithm = next((row for row in algorithms if str(row.get("id") or "") == algorithm_id), None)
    version = next((row for row in (algorithm or {}).get("versions") or []
                    if str(row.get("id") or "") == version_id), None)
    if algorithm is None or version is None:
        result.update(status="version_missing", reason="目标算法版本不存在，未登记任何产物")
        return result
    if (algorithm.get("external_delete_pending") is True or version.get("retired") is True
            or str(version.get("retirement_status") or "").lower() in {"retired", "retiring"}):
        result.update(status="version_retired", reason="目标版本处于退休或删除中，禁止重新登记产物")
        return result
    service = ModelArtifactService(
        data_dir=data_dir,
        project_dir=lambda pid: data_dir / "projects" / str(pid),
        algorithms_file=lambda pid: data_dir / "projects" / str(pid) / "algorithms.json",
        storage_sources_factory=lambda: open_default_storage_source_repository(data_dir),
        storage_credentials_factory=lambda: SecretCredentialStore(KeyringSecretStore()))
    try:
        rows = service.refresh_conversion_artifacts(
            project_id, algorithm_id, version_id, conversion_job_id)
    except Exception as error:
        result.update(status="failed", error_code=type(error).__name__, reason=str(error)[:300])
        return result
    if not rows:
        if model_delivery_is_reserved(data_dir, project_id, algorithm_id, version_id):
            result.update(status="version_retired",
                          reason="版本交付已被退休预约占用，未登记产物")
        else:
            result.update(status="no_matching_artifacts",
                          reason="当前转换任务没有可登记的正式产物")
        return result
    result.update(status="registered", artifacts_registered=len(rows),
                  artifact_ids=[str(row.get("artifact_id") or "") for row in rows][:32],
                  artifacts=[{
                      "artifact_id": str(row.get("artifact_id") or ""),
                      "target": str(row.get("target") or ""),
                      "file_name": str(row.get("file_name") or ""),
                      "sha256": str(row.get("sha256") or "").lower(),
                      "size_bytes": row.get("size_bytes"),
                      "storage_status": str(row.get("storage_status") or ""),
                      "conversion_job_id": str((row.get("metadata") or {}).get("conversion_job_id")
                                               or row.get("conversion_job_id") or ""),
                  } for row in rows][:32],
                  reason="")
    return result
