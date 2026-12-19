"""Cross-domain delete evidence for a storage source (U2 / A3).

Deleting a configured storage source is not a configuration-only action: the
materials that reference it, the model artifacts that record it and the physical
objects that live behind it must all be proven released first. A zero reference
count alone is *not* proof that objects were retired.

This module builds the evidence the PostgreSQL storage-source provider requires
(:meth:`PostgresStorageSourceRepository.delete`). It implements the material side
for real (indexed per-project counts, bounded by the caller's project list) and
requires the other domains to supply their own proofs:

* ``artifact_reference_counter(source)`` - owned by the model-artifact domain;
* ``physical_retirement_probe(source)`` - owned by the storage/NAS/OSS/S3
  retirement procedure, returning ``{"status": "RETIRED", "proof": <digest>}``.

An owner that is unavailable (callback missing, raising, or returning an
unexpected shape) makes the evidence incomplete, and the delete must be refused.
Neither callback is implemented by this batch, so a production delete still has
no end-to-end evidence path - that limitation is reported, not hidden.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from .storage.source_repository import (
    DEFAULT_SCOPE,
    StorageSource,
    storage_source_config_digest,
)


class DeleteEvidenceError(RuntimeError):
    """The evidence needed to authorise deleting a source is unavailable."""

    def __init__(self, code: str, message: str, *, detail: str = ""):
        super().__init__(message)
        self.code = str(code)
        self.detail = str(detail or "")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _material_reference_count(project_path: Path, source_id: str) -> int:
    database_path = Path(project_path) / "materials.sqlite3"
    if not database_path.is_file():
        if (Path(project_path) / "meta.json").is_file():
            raise DeleteEvidenceError(
                "STORAGE_SOURCE_DELETE_EVIDENCE_OWNER_UNAVAILABLE",
                "the project material store is not initialized",
                detail=f"project={Path(project_path).name}",
            )
        return 0
    with sqlite3.connect(f"{database_path.resolve().as_uri()}?mode=ro", uri=True) as database:
        try:
            row = database.execute(
                "SELECT COUNT(*) FROM materials WHERE storage_source_id=?",
                (str(source_id),),
            ).fetchone()
        except sqlite3.Error as error:
            raise DeleteEvidenceError(
                "STORAGE_SOURCE_DELETE_EVIDENCE_OWNER_UNAVAILABLE",
                "the material store could not be read",
                detail=f"project={Path(project_path).name} error={error}",
            ) from error
    return int(row[0] if row else 0)


def retirement_manifest_probe(
    source: StorageSource, manifest: Mapping[str, Any],
) -> dict[str, Any]:
    """Build a retirement proof from an operator-supplied deletion manifest.

    The manifest must name the same source/config and mark every listed object
    RETIRED. The proof digest is the SHA256 of the canonical manifest, so the
    evidence can be audited without contacting the storage backend.
    """
    if str(manifest.get("source_id") or "") != str(source.id):
        raise DeleteEvidenceError(
            "STORAGE_SOURCE_DELETE_RETIREMENT_UNPROVEN",
            "the retirement manifest belongs to another source",
        )
    if str(manifest.get("config_digest") or "") != storage_source_config_digest(source):
        raise DeleteEvidenceError(
            "STORAGE_SOURCE_DELETE_RETIREMENT_UNPROVEN",
            "the retirement manifest was produced for another configuration",
        )
    objects = manifest.get("objects")
    if not isinstance(objects, list):
        raise DeleteEvidenceError(
            "STORAGE_SOURCE_DELETE_RETIREMENT_UNPROVEN",
            "the retirement manifest has no object inventory",
        )
    normalized = []
    for row in objects:
        if not isinstance(row, Mapping) or not str(row.get("object_key") or "").strip():
            raise DeleteEvidenceError(
                "STORAGE_SOURCE_DELETE_RETIREMENT_UNPROVEN",
                "the retirement manifest contains an invalid object entry",
            )
        if str(row.get("status") or "").upper() != "RETIRED":
            raise DeleteEvidenceError(
                "STORAGE_SOURCE_DELETE_RETIREMENT_UNPROVEN",
                "not every manifest object is retired",
                detail=f"object={row.get('object_key')}",
            )
        normalized.append({"object_key": str(row["object_key"]), "status": "RETIRED"})
    canonical = json.dumps(
        {"source_id": str(source.id), "config_digest": storage_source_config_digest(source),
         "objects": sorted(normalized, key=lambda row: row["object_key"])},
        sort_keys=True, separators=(",", ":"), ensure_ascii=False,
    )
    return {
        "status": "DECLARED_RETIRED",
        "evidence_class": "OPERATOR_DECLARATION",
        "trusted": False,
        "source_id": str(source.id),
        "config_digest": storage_source_config_digest(source),
        "object_count": len(normalized),
        "declared_objects": len(normalized),
        "proof": hashlib.sha256(canonical.encode()).hexdigest(),
    }


def model_artifact_reference_counter(
    data_dir: str | Path,
    project_ids: Iterable[str] | None = None,
) -> Callable[[StorageSource], int]:
    """Read-only ModelArtifact reference counter over the global Owner store."""
    database_path = Path(data_dir) / "model_artifacts" / "artifacts.sqlite3"

    def count(source: StorageSource) -> int:
        if not database_path.parent.exists():
            return 0
        if not database_path.is_file():
            raise DeleteEvidenceError(
                "STORAGE_SOURCE_DELETE_EVIDENCE_OWNER_UNAVAILABLE",
                "the model-artifact store is not initialized",
                detail=str(database_path),
            )
        with sqlite3.connect(f"{database_path.resolve().as_uri()}?mode=ro", uri=True) as database:
            try:
                row = database.execute(
                    "SELECT COUNT(*) FROM model_artifacts WHERE storage_source_id=?",
                    (str(source.id),),
                ).fetchone()
            except sqlite3.Error as error:
                raise DeleteEvidenceError(
                    "STORAGE_SOURCE_DELETE_EVIDENCE_OWNER_UNAVAILABLE",
                    "the model-artifact store could not be read",
                    detail=str(error),
                ) from error
        return int(row[0] if row else 0)

    return count


def collect_reference_evidence(
    source: StorageSource,
    *,
    projects_root: str | Path | None = None,
    project_ids: Iterable[str] | None = None,
    material_count: Callable[[str, str], int] | None = None,
    max_projects: int = 500,
) -> dict[str, int]:
    """Read-only cross-domain reference counts, without physical retirement proof."""
    source_id = str(source.id)
    project_list = [str(value) for value in (project_ids or [])]
    if not project_list and projects_root is not None:
        root = Path(projects_root)
        if root.is_dir():
            children = [child.name for child in sorted(root.iterdir()) if child.is_dir()]
            if len(children) > int(max_projects):
                raise DeleteEvidenceError(
                    "STORAGE_SOURCE_DELETE_EVIDENCE_INCOMPLETE",
                    "the project scan is unbounded",
                    detail=f"projects={len(children)} limit={int(max_projects)}",
                )
            project_list = children
    if material_count is None and (projects_root is None or not project_list):
        raise DeleteEvidenceError(
            "STORAGE_SOURCE_DELETE_EVIDENCE_INCOMPLETE",
            "the material project scope could not be established",
        )
    materials = 0
    for project_id in project_list:
        if material_count is not None:
            materials += int(material_count(project_id, source_id))
        else:
            materials += _material_reference_count(Path(projects_root) / project_id, source_id)
    data_root = (
        Path(projects_root).parent
        if Path(projects_root).name == "projects"
        else Path(projects_root)
    )
    artifacts = model_artifact_reference_counter(
        data_root,
    )(source) if projects_root is not None else 0
    publications = (
        external_publication_reference_counter(data_root)(source)
        if projects_root is not None else 0
    )
    return {
        "material_references": materials,
        "artifact_references": artifacts,
        "publication_references": publications,
    }


def external_publication_reference_counter(
    data_dir: str | Path,
) -> Callable[[StorageSource], int]:
    """Read-only count of external-publication assets bound to a storage source."""
    database_path = Path(data_dir) / "external_algorithm_publish" / "publications.sqlite3"

    def count(source: StorageSource) -> int:
        if not database_path.parent.exists():
            return 0
        if not database_path.is_file():
            raise DeleteEvidenceError(
                "STORAGE_SOURCE_DELETE_EVIDENCE_OWNER_UNAVAILABLE",
                "the external-publication store is not initialized",
                detail=str(database_path),
            )
        with sqlite3.connect(f"{database_path.resolve().as_uri()}?mode=ro", uri=True) as database:
            try:
                row = database.execute(
                    "SELECT COUNT(*) FROM external_model_artifacts WHERE storage_source_id=?",
                    (str(source.id),),
                ).fetchone()
            except sqlite3.Error as error:
                raise DeleteEvidenceError(
                    "STORAGE_SOURCE_DELETE_EVIDENCE_OWNER_UNAVAILABLE",
                    "the external-publication store could not be read",
                    detail=str(error),
                ) from error
        return int(row[0] if row else 0)

    return count


def validate_physical_retirement(
    source: StorageSource, proof: Mapping[str, Any],
) -> dict[str, Any]:
    """Validate an attested physical-retirement proof against this source identity.

    A free-form status string is not proof. The attestation must name the same
    source, the same config digest, report zero remaining objects and carry a
    non-empty proof digest.
    """
    value = dict(proof or {})
    expected_digest = storage_source_config_digest(source)
    if str(value.get("evidence_class") or "") != "TRUSTED_PHYSICAL_PROBE":
        raise DeleteEvidenceError(
            "STORAGE_SOURCE_DELETE_RETIREMENT_UNPROVEN",
            "operator declarations are not trusted physical retirement evidence",
        )
    if str(value.get("status") or "").upper() != "RETIRED":
        raise DeleteEvidenceError(
            "STORAGE_SOURCE_DELETE_RETIREMENT_UNPROVEN",
            "the physical objects are not proven retired",
            detail=f"status={value.get('status')!r}",
        )
    if str(value.get("source_id") or "") != str(source.id):
        raise DeleteEvidenceError(
            "STORAGE_SOURCE_DELETE_RETIREMENT_UNPROVEN",
            "the retirement proof belongs to another source",
            detail=f"proof_source={value.get('source_id')!r}",
        )
    if str(value.get("config_digest") or "") != expected_digest:
        raise DeleteEvidenceError(
            "STORAGE_SOURCE_DELETE_RETIREMENT_UNPROVEN",
            "the retirement proof was produced for another configuration",
        )
    objects = value.get("object_count")
    if type(objects) is not int or objects != 0:
        raise DeleteEvidenceError(
            "STORAGE_SOURCE_DELETE_RETIREMENT_UNPROVEN",
            "the retirement proof does not prove zero remaining objects",
            detail=f"object_count={objects!r}",
        )
    proof_digest = str(value.get("proof") or "").strip()
    if not proof_digest:
        raise DeleteEvidenceError(
            "STORAGE_SOURCE_DELETE_RETIREMENT_UNPROVEN",
            "the retirement proof digest is empty",
        )
    return {
        "status": "RETIRED",
        "evidence_class": "TRUSTED_PHYSICAL_PROBE",
        "source_id": str(source.id),
        "config_digest": expected_digest,
        "object_count": 0,
        "proof": proof_digest,
    }


def collect_delete_evidence(
    source: StorageSource,
    *,
    projects_root: str | Path | None = None,
    project_ids: Iterable[str] | None = None,
    scope: str = DEFAULT_SCOPE,
    material_count: Callable[[str, str], int] | None = None,
    artifact_reference_counter: Callable[[StorageSource], int] | None = None,
    physical_retirement_probe: Callable[[StorageSource], Mapping[str, Any]] | None = None,
    max_projects: int = 500,
) -> dict[str, Any]:
    """Build the delete evidence for one source, or refuse to guess.

    ``material_count(project_id, source_id)`` defaults to the indexed
    read-only indexed material count of each project; passing it
    explicitly keeps the function usable from a caller that already batching the
    project scan. ``project_ids`` bounds the scan; a projects root without an
    explicit id list is enumerated in a bounded way and refused beyond
    ``max_projects`` instead of scanning an unbounded directory.
    """
    source_id = str(source.id)
    project_list = [str(value) for value in (project_ids or [])]
    if not project_list and projects_root is not None:
        root = Path(projects_root)
        if root.is_dir():
            children = [child.name for child in sorted(root.iterdir()) if child.is_dir()]
            if len(children) > int(max_projects):
                raise DeleteEvidenceError(
                    "STORAGE_SOURCE_DELETE_EVIDENCE_INCOMPLETE",
                    "the project scan is unbounded",
                    detail=f"projects={len(children)} limit={int(max_projects)}",
                )
            project_list = children
    if material_count is None:
        if projects_root is None or not project_list:
            raise DeleteEvidenceError(
                "STORAGE_SOURCE_DELETE_EVIDENCE_INCOMPLETE",
                "the material project scope could not be established",
                detail=(
                    "an empty or unproven project list is not zero references; "
                    "pass projects_root or an explicit complete project_ids list"
                ),
            )
        missing = [
            project_id
            for project_id in project_list
            if not (Path(projects_root) / project_id).is_dir()
        ]
        if missing:
            raise DeleteEvidenceError(
                "STORAGE_SOURCE_DELETE_EVIDENCE_INCOMPLETE",
                "the material project scope is incomplete",
                detail=f"missing_projects={missing}",
            )
    materials = 0
    for project_id in project_list:
        if material_count is not None:
            materials += int(material_count(project_id, source_id))
            continue
        materials += _material_reference_count(Path(projects_root) / project_id, source_id)

    if artifact_reference_counter is None and projects_root is not None and project_list:
        data_root = (
            Path(projects_root).parent
            if Path(projects_root).name == "projects"
            else Path(projects_root)
        )
        artifact_reference_counter = model_artifact_reference_counter(data_root)
    if artifact_reference_counter is None:
        raise DeleteEvidenceError(
            "STORAGE_SOURCE_DELETE_EVIDENCE_OWNER_UNAVAILABLE",
            "the model-artifact owner is unavailable for this delete",
            detail="artifact_reference_counter is required",
        )
    try:
        artifacts = int(artifact_reference_counter(source))
    except DeleteEvidenceError:
        raise
    except Exception as error:  # noqa: BLE001 - an unavailable owner is not "zero"
        raise DeleteEvidenceError(
            "STORAGE_SOURCE_DELETE_EVIDENCE_OWNER_UNAVAILABLE",
            "the model-artifact owner could not answer",
            detail=str(error),
        ) from error

    publications = 0
    if projects_root is not None:
        publication_root = (
            Path(projects_root).parent
            if Path(projects_root).name == "projects"
            else Path(projects_root)
        )
        publications = int(external_publication_reference_counter(publication_root)(source))

    if physical_retirement_probe is None:
        raise DeleteEvidenceError(
            "STORAGE_SOURCE_DELETE_EVIDENCE_OWNER_UNAVAILABLE",
            "the storage retirement procedure is unavailable for this delete",
            detail="physical_retirement_probe is required",
        )
    try:
        retirement = dict(physical_retirement_probe(source) or {})
    except Exception as error:  # noqa: BLE001 - an unavailable owner is not "retired"
        raise DeleteEvidenceError(
            "STORAGE_SOURCE_DELETE_EVIDENCE_OWNER_UNAVAILABLE",
            "the storage retirement procedure could not answer",
            detail=str(error),
        ) from error
    retirement = validate_physical_retirement(source, retirement)

    return {
        "scope": str(scope),
        "source_id": source_id,
        "config_digest": storage_source_config_digest(source),
        "operation_id": str(uuid.uuid4().hex),
        "source_revision": int(source.runtime_revision),
        "material_references": materials,
        "artifact_references": artifacts,
        "publication_references": publications,
        "physical_retirement": dict(retirement),
        "checked_at": _now(),
        "projects_scanned": len(project_list),
    }
