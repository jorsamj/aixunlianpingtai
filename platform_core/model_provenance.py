"""Formal model-version provenance owner.

The platform keeps five separate facts: algorithm source, the version's actual
production origin, external publication mapping, PT security eligibility, and
artifact/file integrity. This module only answers the production-origin question;
it never grants security eligibility and never inspects storage.
"""
from __future__ import annotations

from typing import Any, Mapping

LOCAL_TRAINING = "local_training"
EXTERNAL_IMPORT = "external_import"
UNKNOWN = "unknown"

_LOCAL_STATUSES = {"SUCCEEDED", "TRAINED", "COMPLETED", "READY"}


def _text(value: Any) -> str:
    return str(value or "").strip()


def has_local_training_evidence(version: Mapping[str, Any]) -> bool:
    """Trusted local evidence, not a filename, path or a bare origin label.

    New archives carry ``model_origin_evidence`` bound to the task, snapshot and
    artifact digest. Historical versions are accepted only when all formal
    legacy fields agree; task/snapshot verification remains the audit owner's
    responsibility before a repair.
    """
    evidence = version.get("model_origin_evidence")
    if isinstance(evidence, Mapping):
        task_id = _text(evidence.get("task_id"))
        snapshot_id = _text(evidence.get("snapshot_id"))
        artifact_sha = _text(evidence.get("artifact_sha256")).lower()
        try:
            artifact_size = int(evidence.get("artifact_size_bytes") or 0)
        except (TypeError, ValueError):
            artifact_size = 0
        version_task = _text(version.get("task_id") or version.get("job_id"))
        if version_task and version_task != task_id:
            return False
        if _text(version.get("snapshot_id")) and _text(version.get("snapshot_id")) != snapshot_id:
            return False
        if _text(version.get("model_sha256")) and _text(version.get("model_sha256")).lower() != artifact_sha:
            return False
        try:
            version_size = int(version.get("model_size_bytes") or version.get("size_bytes") or 0)
        except (TypeError, ValueError):
            version_size = 0
        if version_size and version_size != artifact_size:
            return False
        return bool(
            _text(evidence.get("source")) == "formal_training_archive"
            and task_id
            and snapshot_id
            and artifact_size > 0
            and len(artifact_sha) == 64
            and all(ch in "0123456789abcdef" for ch in artifact_sha)
        )
    if _text(version.get("model_origin")).lower() != LOCAL_TRAINING:
        return False
    job_id = _text(version.get("training_job_id") or version.get("job_id"))
    snapshot = _text(version.get("snapshot_id"))
    lineage = version.get("training_lineage")
    has_lineage = isinstance(lineage, Mapping) and bool(lineage)
    return bool(
        job_id and snapshot and has_lineage
        and version.get("artifact_verified") is True
        and _text(version.get("stored_path"))
    )


def is_external_version(version: Mapping[str, Any]) -> bool:
    """External origin, unless stronger local training evidence disproves it."""
    if has_local_training_evidence(version):
        return False
    if _text(version.get("model_origin")).lower() == EXTERNAL_IMPORT:
        return True
    if _text(version.get("source_type")).upper() in {"EXTERNAL_IMPORT", "EXTERNAL"}:
        return True
    # Legacy external PT rows may predate model_origin/source_type. Require
    # external PT evidence; pretrained_eligible alone is only a qualification fact.
    if version.get("pretrained_eligible") is True and any(
        _text(version.get(field)) for field in (
            "pretrained_model_path", "pretrained_sha256", "pretrained_source_weight_id",
            "pretrained_security_status",
        )
    ):
        return True
    # Legacy external versions may only carry the remote weight/version identity.
    return bool(_text(version.get("external_version_id") or version.get("external_weight_id")))


def source_origin(version: Mapping[str, Any]) -> str:
    if has_local_training_evidence(version):
        return LOCAL_TRAINING
    if is_external_version(version):
        return EXTERNAL_IMPORT
    return UNKNOWN


def source_label(version: Mapping[str, Any]) -> str:
    return {
        LOCAL_TRAINING: "本平台训练",
        EXTERNAL_IMPORT: "新畅联导入",
    }.get(source_origin(version), "来源待核实")


def is_published_local_version(version: Mapping[str, Any], publication: Mapping[str, Any] | None) -> bool:
    """A publication mapping alone is not local provenance; require training evidence."""
    if not publication or not _text(publication.get("external_algo_version_id")):
        return False
    return has_local_training_evidence(version)
