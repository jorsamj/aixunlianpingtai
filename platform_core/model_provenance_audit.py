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
    is_external_version,
)


def _task_evidence(task_repository, artifacts, project_id: str, algorithm_id: str, version: Mapping[str, Any]) -> dict[str, Any]:
    job_id = str(version.get("training_job_id") or version.get("job_id") or "").strip()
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
    return {"status": "verified", "reason": "succeeded_training_task", "task_id": job_id}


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
    items = []
    for version in versions:
        version_id = str(version.get("id") or "")
        if cursor and version_id <= cursor:
            continue
        if len(items) >= max(1, min(int(limit), 200)):
            break
        current = str(version.get("model_origin") or "") or UNKNOWN
        evidence = _task_evidence(task_repository, artifacts, project_id, algorithm_id, version)
        candidate = bool(
            str(version.get("training_job_id") or version.get("job_id") or "").strip()
            and (str(version.get("snapshot_id") or "").strip() or version.get("training_lineage"))
        )
        if evidence["status"] == "conflict":
            classification = "conflict"
        elif current == LOCAL_TRAINING and evidence["status"] == "verified" and candidate:
            classification = "already_local"
        elif evidence["status"] == "verified" and candidate:
            classification = "repairable"
        elif str(version.get("training_job_id") or version.get("job_id") or "").strip() or str(version.get("training_status") or "").strip():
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
            recheck = _task_evidence(task_repository, artifacts, project_id, algorithm_id, current)
            candidate = bool(
                str(current.get("training_job_id") or current.get("job_id") or "").strip()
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
            try:
                repository.patch_version(
                    algorithm_id, version_id, {"model_origin": LOCAL_TRAINING},
                    now=now, expected={"model_origin": str(current.get("model_origin") or "")},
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
