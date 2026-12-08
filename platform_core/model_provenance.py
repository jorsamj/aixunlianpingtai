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
        # The evidence must prove the identity of *this* version, not merely be
        # present. A local-training archive always records both the producing
        # task and the frozen snapshot on the version row.
        version_task = _text(version.get("task_id") or version.get("job_id") or version.get("training_job_id"))
        if not version_task or version_task != task_id:
            return False
        version_snapshot = _text(version.get("snapshot_id"))
        if not version_snapshot or version_snapshot != snapshot_id:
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
    return has_formal_archive_binding(version)


def has_formal_archive_binding(version: Mapping[str, Any]) -> bool:
    """A pre-migration local row must still prove it came from a formal training archive.

    Legacy rows have no archive digest, so the compatibility path may only accept
    a version whose producing task, frozen snapshot and archived outputs are all
    recorded and agree with its lineage. A bare file path, an origin label or a
    filename is not evidence and must never enter the compatibility branch.
    """
    task_id = _text(
        version.get("training_job_id")
        or version.get("task_id")
        or version.get("job_id")
    )
    snapshot_id = _text(version.get("snapshot_id"))
    lineage = version.get("training_lineage")
    lineage = lineage if isinstance(lineage, Mapping) else {}
    rows = [
        row for row in (version.get("verified_models") or [])
        if isinstance(row, Mapping) and row.get("verified") is not False
    ]
    if not (task_id and snapshot_id and rows and version.get("artifact_verified") is True):
        return False
    if _text(lineage.get("task_id")) != task_id:
        return False
    if _text(lineage.get("snapshot_id")) != snapshot_id:
        return False
    return bool(selected_source_path(version))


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


#: Path fields, in resolution order, that can be the formal local conversion source.
LOCAL_SOURCE_PATH_FIELDS = ("stored_path", "best_path", "last_path", "pretrained_model_path")


def selected_source_path(version: Mapping[str, Any]) -> str:
    for field in LOCAL_SOURCE_PATH_FIELDS:
        value = _text(version.get(field))
        if value:
            return value
    return ""


def valid_archive_digest(row: Mapping[str, Any]) -> bool:
    sha = _text(row.get("sha256")).lower()
    try:
        size = int(row.get("size_bytes") or 0)
    except (TypeError, ValueError):
        size = 0
    return bool(
        len(sha) == 64 and all(ch in "0123456789abcdef" for ch in sha) and size > 0
    )


def archive_row_for_source(version: Mapping[str, Any], selected: str) -> Mapping[str, Any] | None:
    """Return the verified archive row that describes the *selected* artifact.

    A training archive keeps one row per copied output (``outputs/00_best.pt``,
    ``outputs/01_last.pt``) and those digests may differ. Taking the first row
    would bind a different file than the one that will be converted.
    """
    from pathlib import Path

    rows = [
        row for row in (version.get("verified_models") or [])
        if isinstance(row, Mapping)
        and row.get("verified") is not False
        and valid_archive_digest(row)
    ]
    if not rows:
        return None
    if not selected:
        return rows[0] if len(rows) == 1 else None
    wanted = Path(selected).name.lower()
    candidates: list[tuple[int, Mapping[str, Any]]] = []
    for row in rows:
        ref = _text(row.get("ref") or row.get("file_name") or row.get("path"))
        if not ref:
            continue
        name = Path(ref).name.lower()
        if name == wanted:
            candidates.append((0, row))
            continue
        # Archived refs carry an ordering prefix (``00_best.pt``) while a
        # historical ``stored_path`` may keep the bare source name.
        stripped = name.split("_", 1)[1] if "_" in name else ""
        if stripped and (stripped == wanted or wanted.endswith(stripped)):
            candidates.append((1, row))
        elif name.endswith(wanted) or wanted.endswith(name):
            candidates.append((2, row))
    if not candidates:
        return rows[0] if len(rows) == 1 else None
    candidates.sort(key=lambda item: item[0])
    if len(candidates) > 1 and candidates[0][0] == candidates[1][0]:
        return None
    return candidates[0][1]
