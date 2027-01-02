"""Read-only audit and formal repair of polluted model production origins."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from .model_provenance import (
    EXTERNAL_IMPORT,
    LOCAL_TRAINING,
    UNKNOWN,
    archive_row_for_source,
    has_formal_archive_binding,
    is_external_version,
    selected_source_path,
)


def _formal_result_artifact(
    version: Mapping[str, Any], result: Mapping[str, Any],
) -> dict[str, Any]:
    """Identity of the selected original artifact as the *formal training result* states it.

    A pre-migration version's own digest is only a claim. The durable task result
    carries ``verified_models`` plus ``best_model_ref``/``last_model_ref`` and is
    the independent evidence a repair may rely on.
    """
    rows: dict[str, dict[str, Any]] = {}
    for row in result.get("verified_models") or []:
        if not isinstance(row, Mapping):
            continue
        ref = str(row.get("ref") or "").strip()
        sha = str(row.get("sha256") or "").strip().lower()
        try:
            size = int(row.get("size_bytes") or 0)
        except (TypeError, ValueError):
            size = 0
        if ref and len(sha) == 64 and all(ch in "0123456789abcdef" for ch in sha) and size > 0:
            rows[ref] = {"ref": ref, "sha256": sha, "size_bytes": size}
    if not rows:
        return {"status": "insufficient", "reason": "legacy_result_archive_missing"}
    selected = selected_source_path(version)
    preferred: list[str] = []
    selected_row = archive_row_for_source(version, selected)
    if isinstance(selected_row, Mapping):
        ref = str(selected_row.get("ref") or "").strip()
        if ref in rows:
            preferred.append(ref)
    for key in ("best_model_ref", "last_model_ref"):
        ref = str(result.get(key) or "").strip()
        if ref and ref in rows and ref not in preferred:
            preferred.append(ref)
    if not preferred and selected:
        from pathlib import Path

        wanted = Path(selected).name.lower()
        for ref in rows:
            name = Path(ref).name.lower()
            stripped = name.split("_", 1)[1] if "_" in name else ""
            if name == wanted or (stripped and stripped == wanted):
                preferred.append(ref)
                break
    if not preferred:
        return {"status": "conflict", "reason": "legacy_result_artifact_ambiguous"}
    return {"status": "verified", **rows[preferred[0]]}


def _archived_artifact_identity(version: Mapping[str, Any]) -> tuple[str, int]:
    """Digest of the *selected* original artifact, never a guessed first row.

    ``verified_models`` holds one row per archived training output and best/last
    digests normally differ. The recorded selection (``stored_path``/``best_path``
    /``last_path`` order, the same order conversion resolves) decides which row
    is this version's formal original artifact. A version-level digest is only
    used when no archived row describes the selected file unambiguously.
    """
    selected = selected_source_path(version)
    matched = archive_row_for_source(version, selected)
    sha = str((matched or {}).get("sha256") or "").strip().lower()
    try:
        size = int((matched or {}).get("size_bytes") or 0)
    except (TypeError, ValueError):
        size = 0
    if len(sha) == 64 and all(ch in "0123456789abcdef" for ch in sha) and size > 0:
        return sha, size
    rows = [
        row for row in (version.get("verified_models") or [])
        if isinstance(row, Mapping) and row.get("verified") is not False
    ]
    if len(rows) > 1:
        # Several archived outputs and no provable correspondence: refuse to
        # guess rather than bind the wrong digest to the selected artifact.
        return "", 0
    sha = str(version.get("model_sha256") or "").strip().lower()
    try:
        size = int(version.get("model_size_bytes") or version.get("size_bytes") or 0)
    except (TypeError, ValueError):
        size = 0
    if len(sha) == 64 and all(ch in "0123456789abcdef" for ch in sha) and size > 0:
        return sha, size
    return "", 0


def _version_task_key(version: Mapping[str, Any]) -> str:
    """The training task a version belongs to, using the same identity order as the audit."""
    return str(
        version.get("training_job_id")
        or version.get("task_id")
        or version.get("job_id")
        or ""
    ).strip()


def _task_evidence(task_repository, artifacts, project_id: str, algorithm_id: str, version: Mapping[str, Any]) -> dict[str, Any]:
    job_id = _version_task_key(version)
    if not job_id:
        return {"status": "missing", "reason": "training_job_id_missing"}
    task = task_repository.get(job_id)
    if task is None:
        return {"status": "missing", "reason": "training_task_missing", "task_id": job_id}
    if str(task.project_id) != str(project_id):
        return {"status": "conflict", "reason": "training_task_project_mismatch", "task_id": job_id}
    if str(getattr(task.kind, "value", task.kind)) != "TRAINING":
        return {"status": "conflict", "reason": "training_task_kind_mismatch", "task_id": job_id}
    if str(getattr(task.status, "value", task.status)).upper() != "SUCCEEDED":
        return {"status": "insufficient", "reason": "training_task_not_succeeded", "task_id": job_id}
    try:
        payload = artifacts.read_json(job_id, task.payload_ref, default={}) or {}
    except Exception:
        return {"status": "missing", "reason": "training_task_payload_unreadable", "task_id": job_id}
    payload_algorithm = str(payload.get("algorithm_asset_id") or payload.get("asset_algorithm_id") or "").strip()
    if not payload_algorithm:
        return {"status": "insufficient", "reason": "training_task_algorithm_missing", "task_id": job_id}
    if payload_algorithm != str(algorithm_id):
        return {"status": "conflict", "reason": "training_task_algorithm_mismatch", "task_id": job_id}
    try:
        result = artifacts.read_json(job_id, "result.json", default={}) or {}
    except Exception:
        return {"status": "missing", "reason": "training_result_unreadable", "task_id": job_id}
    result_version = str(result.get("version_id") or "").strip()
    if result_version and result_version != str(version.get("id") or ""):
        return {"status": "conflict", "reason": "training_result_version_mismatch", "task_id": job_id}
    result_snapshot = str(result.get("snapshot_id") or "").strip()
    if result_snapshot and result_snapshot != str(version.get("snapshot_id") or ""):
        return {"status": "conflict", "reason": "training_result_snapshot_mismatch", "task_id": job_id}
    version_evidence = version.get("model_origin_evidence")
    result_evidence = result.get("model_origin_evidence")
    evidence = result_evidence if isinstance(result_evidence, Mapping) else version_evidence
    if not isinstance(evidence, Mapping):
        # Pre-migration versions have no model_origin_evidence. Recover only
        # when the formal task, snapshot, lineage and archived artifact still
        # agree; never infer from a bare file name/path.
        lineage = version.get("training_lineage")
        lineage = lineage if isinstance(lineage, Mapping) else {}
        if (str(version.get("task_id") or version.get("job_id") or "") != job_id
                or not str(version.get("snapshot_id") or "").strip()
                or str(lineage.get("task_id") or "") != job_id
                or str(lineage.get("snapshot_id") or "") != str(version.get("snapshot_id") or "")):
            return {"status": "insufficient", "reason": "formal_archive_evidence_missing", "task_id": job_id}
        if not has_formal_archive_binding(version):
            return {"status": "insufficient", "reason": "legacy_formal_archive_binding_missing", "task_id": job_id}
        # Prove the selected original artifact from the independent formal
        # training result, then reject a version whose own digest disagrees.
        formal = _formal_result_artifact(version, result)
        if formal["status"] != "verified":
            return {"status": formal["status"], "reason": formal["reason"], "task_id": job_id}
        declared_sha, declared_size = _archived_artifact_identity(version)
        if declared_sha and (
            declared_sha != formal["sha256"] or declared_size != formal["size_bytes"]
        ):
            return {"status": "conflict", "reason": "legacy_archive_artifact_conflict", "task_id": job_id}
        evidence = {
            "task_id": job_id, "snapshot_id": str(version.get("snapshot_id") or ""),
            "artifact_sha256": formal["sha256"], "artifact_size_bytes": formal["size_bytes"],
            "artifact_ref": formal["ref"],
            "source": "legacy_formal_training_archive",
        }
    if str(evidence.get("task_id") or "") != job_id:
        return {"status": "conflict", "reason": "archive_task_mismatch", "task_id": job_id}
    evidence_snapshot = str(evidence.get("snapshot_id") or "").strip()
    if not evidence_snapshot or evidence_snapshot != str(version.get("snapshot_id") or ""):
        return {"status": "conflict", "reason": "archive_snapshot_mismatch", "task_id": job_id}
    artifact_sha = str(evidence.get("artifact_sha256") or "").strip().lower()
    try:
        artifact_size = int(evidence.get("artifact_size_bytes") or 0)
    except (TypeError, ValueError):
        artifact_size = 0
    if len(artifact_sha) != 64 or any(ch not in "0123456789abcdef" for ch in artifact_sha) or artifact_size <= 0:
        return {"status": "insufficient", "reason": "archive_artifact_identity_invalid", "task_id": job_id}
    stored_path = str(version.get("stored_path") or version.get("best_path") or "").strip()
    file_state = "missing"
    if stored_path:
        try:
            path = Path(stored_path)
            file_state = "present" if path.is_file() else "missing"
            if path.is_file():
                if int(path.stat().st_size) != artifact_size:
                    return {"status": "conflict", "reason": "archive_artifact_size_mismatch", "task_id": job_id}
                digest = hashlib.sha256()
                with path.open("rb") as stream:
                    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                        digest.update(chunk)
                if digest.hexdigest() != artifact_sha:
                    return {"status": "conflict", "reason": "archive_artifact_sha_mismatch", "task_id": job_id}
        except OSError:
            file_state = "unreadable"
    return {
        "status": "verified", "reason": "formal_training_archive",
        "task_id": job_id, "result_version_id": result_version,
        "snapshot_id": result_snapshot, "artifact_sha256": artifact_sha,
        "artifact_size_bytes": artifact_size, "file_state": file_state,
        # Legacy recovery names the archived output the identity was proven from.
        "artifact_ref": str(evidence.get("artifact_ref") or ""),
    }


def audit_model_origins(
    *, repository, task_repository, artifacts, project_id: str, algorithm_id: str,
    limit: int = 50, cursor: str = "",
) -> dict[str, Any]:
    algorithm = repository.read_one(algorithm_id)
    if not algorithm:
        raise ValueError("algorithm not found")
    versions = sorted(
        (dict(row) for row in algorithm.get("versions") or []),
        key=lambda row: str(row.get("id") or ""),
    )
    task_owners: dict[str, list[str]] = {}
    for version in versions:
        task_key = _version_task_key(version)
        if task_key:
            task_owners.setdefault(task_key, []).append(str(version.get("id") or ""))
    items = []
    for version in versions:
        version_id = str(version.get("id") or "")
        if cursor and version_id <= cursor:
            continue
        if len(items) >= max(1, min(int(limit), 200)):
            break
        current = str(version.get("model_origin") or "") or UNKNOWN
        evidence = _task_evidence(task_repository, artifacts, project_id, algorithm_id, version)
        task_key = _version_task_key(version)
        candidate = bool(
            task_key
            and (str(version.get("snapshot_id") or "").strip() or version.get("training_lineage"))
        )
        if evidence["status"] == "conflict":
            classification = "conflict"
        elif task_key and len(task_owners.get(task_key) or []) > 1:
            classification = "conflict"
        elif current == LOCAL_TRAINING and evidence["status"] == "verified" and candidate:
            classification = "already_local"
        elif evidence["status"] == "verified" and candidate:
            classification = "repairable"
        elif task_key or str(version.get("training_status") or "").strip():
            classification = "insufficient"
        elif is_external_version(version):
            classification = "external"
        else:
            classification = "insufficient"
        items.append({
            "version_id": version_id,
            "version_name": str(version.get("version_name") or ""),
            "current_origin": current,
            "suggested_origin": LOCAL_TRAINING if classification == "repairable" else current,
            "classification": classification,
            "evidence": {
                "model_origin": current,
                "source_type": str(version.get("source_type") or ""),
                "training_status": str(version.get("training_status") or ""),
                "snapshot_id": str(version.get("snapshot_id") or ""),
                "training_lineage": bool(version.get("training_lineage")),
                "task": evidence,
            },
        })
    next_cursor = items[-1]["version_id"] if len(items) >= max(1, min(int(limit), 200)) else ""
    return {
        "ok": True, "project_id": project_id, "algorithm_id": algorithm_id,
        "items": items, "next_cursor": next_cursor,
        "counts": {key: sum(1 for item in items if item["classification"] == key)
                   for key in ("already_local", "repairable", "external", "insufficient", "conflict")},
        "read_only": True,
    }


def repair_model_origins(
    *, repository, task_repository, artifacts, data_dir: Path,
    project_id: str, algorithm_id: str, limit: int = 50, cursor: str = "",
    actor_id: str = "",
) -> dict[str, Any]:
    audit = audit_model_origins(
        repository=repository, task_repository=task_repository, artifacts=artifacts,
        project_id=project_id, algorithm_id=algorithm_id, limit=limit, cursor=cursor,
    )
    repaired = []
    audit_path = Path(data_dir) / "model_provenance_audit" / f"{project_id}__{algorithm_id}.jsonl"
    audit_path.parent.mkdir(parents=True, exist_ok=True)
    for item in audit["items"]:
        if item["classification"] != "repairable":
            continue
        version_id = item["version_id"]
        from .model_artifacts import model_delivery_version_fence
        with model_delivery_version_fence(Path(data_dir), project_id, algorithm_id, version_id):
            live = repository.read_one(algorithm_id) or {}
            current = next((row for row in live.get("versions") or []
                            if str(row.get("id") or "") == version_id), None)
            if current is None:
                continue
            if str(current.get("model_origin") or "") == LOCAL_TRAINING:
                continue
            # Re-read task ownership from the live catalog inside the fence. A
            # version that no longer is the single owner of its training task
            # must never be silently repaired.
            live_task_key = _version_task_key(current)
            audited_task_key = str(
                ((item.get("evidence") or {}).get("task") or {}).get("task_id") or ""
            ).strip()
            if not live_task_key or live_task_key != audited_task_key:
                continue
            live_owners = [
                str(row.get("id") or "")
                for row in live.get("versions") or []
                if isinstance(row, Mapping)
                and _version_task_key(row) == live_task_key
            ]
            if live_owners != [version_id]:
                continue
            recheck = _task_evidence(task_repository, artifacts, project_id, algorithm_id, current)
            candidate = bool(
                live_task_key
                and (str(current.get("snapshot_id") or "").strip() or current.get("training_lineage"))
            )
            if recheck["status"] != "verified" or not candidate:
                continue
            now = datetime.now(timezone.utc).isoformat()
            evidence_digest = hashlib.sha256(json.dumps(
                {"item": item["evidence"], "task": recheck},
                ensure_ascii=False, sort_keys=True, separators=(",", ":"),
            ).encode("utf-8")).hexdigest()
            base_record = {
                "repaired_at": now, "actor_id": str(actor_id or ""),
                "project_id": project_id, "algorithm_id": algorithm_id,
                "version_id": version_id, "from": item["current_origin"],
                "to": LOCAL_TRAINING, "evidence": item["evidence"],
                "task_evidence": recheck, "evidence_digest": evidence_digest,
            }
            with audit_path.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps({**base_record, "result": "pending"},
                                        ensure_ascii=False, sort_keys=True) + "\n")
            origin_evidence = {
                "schema_version": 1,
                "source": "formal_training_archive",
                "project_id": project_id,
                "algorithm_id": algorithm_id,
                "task_id": str(recheck["task_id"]),
                "snapshot_id": str(recheck["snapshot_id"]),
                "artifact_sha256": str(recheck["artifact_sha256"]),
                "artifact_size_bytes": int(recheck["artifact_size_bytes"]),
                "training_lineage_present": bool(current.get("training_lineage")),
            }
            expected_fields = {}
            for field in ("model_origin", "snapshot_id", "task_id", "job_id", "training_job_id"):
                if field in current:
                    expected_fields[field] = current.get(field)
            try:
                repository.patch_version(
                    algorithm_id, version_id,
                    {"model_origin": LOCAL_TRAINING, "model_origin_evidence": origin_evidence},
                    now=now,
                    expected=expected_fields,
                )
            except Exception as error:
                with audit_path.open("a", encoding="utf-8") as stream:
                    stream.write(json.dumps({**base_record, "result": "failed",
                                             "error": str(error)[:500]},
                                            ensure_ascii=False, sort_keys=True) + "\n")
                raise
        record = {**base_record, "result": "repaired"}
        with audit_path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
        repaired.append(record)
    return {**audit, "repaired": repaired, "repaired_count": len(repaired), "read_only": False}
