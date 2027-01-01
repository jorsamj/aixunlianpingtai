"""Small isolated fixtures built from existing owner schemas (test-only)."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

from platform_core.algorithm_sql_store import AlgorithmSqlStore
from platform_core.annotation_candidates import CandidateStore
from platform_core.annotation_repository import AnnotationRepository
from platform_core.external_algorithm_publish import ExternalPublicationRepository
from platform_core.material_repository import MaterialRepository
from platform_core.model_artifacts import ModelArtifactRepository
from platform_core.snapshots import build_snapshot, persist_dataset_revision, persist_snapshot
from platform_core.storage.source_repository import StorageSourceRepository
from platform_core.task_runtime import ArtifactStore, TaskRepository
from platform_core.training_material_usage import TrainingMaterialUsage
from platform_core.training_splits import SplitManifest, SplitMode


def _connect(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    return db


def finalize_sqlite(path: Path) -> None:
    """Make a fixture DB a closed, static DELETE-mode database.

    Existing owners create WAL databases; the audit intentionally refuses WAL
    databases unless an isolated frozen copy is explicitly declared. Tests that
    need a normal static fixture checkpoint and switch to DELETE mode.
    """
    db = sqlite3.connect(path)
    try:
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        db.execute("PRAGMA journal_mode=DELETE")
    finally:
        db.close()
    for suffix in ("-wal", "-shm", "-journal"):
        sidecar = Path(str(path) + suffix)
        if sidecar.exists():
            sidecar.unlink()


def finalize_tree(root: Path) -> None:
    for path in root.rglob("*.sqlite3"):
        if path.is_file():
            finalize_sqlite(path)


def create_project(root: Path, project_id: str, *, name: str = "测试项目") -> Path:
    (root / "projects" / project_id).mkdir(parents=True, exist_ok=True)
    projects_file = root / "projects.json"
    rows = []
    if projects_file.exists():
        try:
            rows = json.loads(projects_file.read_text(encoding="utf-8"))
            if not isinstance(rows, list):
                rows = []
        except ValueError:
            rows = []
    if not any(isinstance(row, dict) and str(row.get("id")) == project_id for row in rows):
        rows.append({"id": project_id, "name": name})
    projects_file.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    return root / "projects" / project_id


def write_meta(project_dir: Path, *, name: str = "测试项目", labels: list[dict[str, Any]] | None = None) -> None:
    (project_dir / "meta.json").write_text(json.dumps({
        "id": project_dir.name, "name": name,
        "labels": labels or [{"code": "smoke", "display_name": "烟雾", "class_id": 0}],
    }, ensure_ascii=False), encoding="utf-8")


def seed_storage(root: Path, *, root_value: str | None = None) -> None:
    path = root / "storage" / "storage_sources.sqlite3"
    repo = StorageSourceRepository(path)
    if root_value:
        with _connect(path) as db:
            db.execute("UPDATE storage_sources SET config_json=? WHERE id='default_local'", (json.dumps({"root": root_value}),))
            db.commit()
    finalize_sqlite(path)


def seed_materials(project_dir: Path, *, materials: list[dict[str, Any]]) -> None:
    repo = MaterialRepository(project_dir)
    db = _connect(project_dir / "materials.sqlite3")
    try:
        for index, item in enumerate(materials):
            image_id = str(item["id"])
            filename = str(item.get("filename") or f"{image_id}.jpg")
            object_key = str(item.get("object_key") or f"materials/{filename}")
            payload = dict(item.get("payload") or {})
            if item.get("retired"):
                db.execute(
                    "INSERT INTO material_retirements(task_id,image_id,actor_id,storage_source_id,object_key,content_sha256,payload_json,annotation_json,retired_at,reclamation_state,reclaimed_bytes) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,0)",
                    (str(item.get("retired_task") or "retire-task"), image_id, "tester", "default_local", object_key,
                     str(item.get("sha256") or ""), json.dumps(payload), "{}", "2026-01-01T00:00:00Z", "DEFERRED_SAFETY_UNVERIFIED"),
                )
            if item.get("retired_only"):
                continue
            db.execute(
                "INSERT INTO materials(id,filename,storage_source_id,storage_type,object_key,content_sha256,size_bytes,processing_status,annotated,payload_json,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (image_id, filename, str(item.get("storage_source_id") or "default_local"),
                 str(item.get("storage_type") or "local"), object_key, str(item.get("sha256") or ""),
                 int(item.get("size_bytes") or 0), str(item.get("processing_status") or "ready"),
                 1 if item.get("annotated") else 0, json.dumps(payload, ensure_ascii=False),
                 "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z"),
            )
        db.commit()
    finally:
        db.close()
    finalize_sqlite(project_dir / "materials.sqlite3")


def seed_annotations(project_dir: Path, *, annotations: list[dict[str, Any]]) -> None:
    AnnotationRepository(project_dir)
    db = _connect(project_dir / "annotations.sqlite3")
    try:
        for item in annotations:
            image_id = str(item["image_id"])
            db.execute(
                "INSERT OR REPLACE INTO annotations(image_id,annotation_state,version,content_digest,boxes_json,scope_json,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (image_id, str(item.get("state") or "annotated"), int(item.get("version") or 1),
                 str(item.get("digest") or "gt-digest-1"), str(item.get("boxes_json") or "[]"),
                 str(item.get("scope_json") or "[]"), "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z"),
            )
        commit_rows = [item.get("commit_row") for item in annotations if item.get("commit_row")]
        if commit_rows:
            db.execute("CREATE TABLE IF NOT EXISTS annotation_candidate_commits (task_id TEXT NOT NULL, operation_id TEXT NOT NULL, image_id TEXT NOT NULL, receipt_json TEXT NOT NULL, PRIMARY KEY(task_id, image_id))")
            for row in commit_rows:
                db.execute("INSERT OR REPLACE INTO annotation_candidate_commits(task_id,operation_id,image_id,receipt_json) VALUES(?,?,?,?)", tuple(row))
        db.commit()
    finally:
        db.close()
    finalize_sqlite(project_dir / "annotations.sqlite3")


def seed_training_snapshot(
    project_dir: Path,
    *,
    images: list[dict[str, Any]],
    label_schema: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Create one real V3 frozen snapshot using the existing snapshot Owner."""
    schema = label_schema or [{"code": "smoke", "class_id": 0}]
    ids: dict[str, list[str]] = {"train": [], "validation": [], "test": []}
    content_hashes: dict[str, str] = {}
    groups: dict[str, str] = {}
    normalized: list[dict[str, Any]] = []
    for raw in images:
        image = dict(raw)
        image_id = str(image["id"])
        role = str(image.get("role") or "train")
        if role not in ids:
            raise ValueError(f"unsupported split role: {role}")
        if "boxes" not in image and image.get("annotation_state") != "confirmed_empty":
            image["boxes"] = [{"label": "smoke", "x1": 1, "y1": 1, "x2": 2, "y2": 2}]
        image.setdefault("annotation_state", "annotated" if image.get("boxes") else "confirmed_empty")
        image.setdefault("annotation_scope", ["smoke"] if image.get("annotation_state") == "annotated" else ["*"])
        content_hash = str(image.get("content_sha256") or "").strip().lower()
        if not content_hash:
            raise ValueError("snapshot test image requires content_sha256")
        if not image.get("annotation_hash"):
            image["annotation_hash"] = "gt-1"
        ids[role].append(image_id)
        content_hashes[image_id] = content_hash
        groups[image_id] = image_id
        normalized.append(image)
    total = sum(len(value) for value in ids.values())
    manifest = SplitManifest(
        mode=SplitMode.INDEPENDENT_TEST_SET,
        ids={role: tuple(values) for role, values in ids.items()},
        counts={"train": len(ids["train"]), "validation": len(ids["validation"]), "test": len(ids["test"]), "total": total},
        requested={},
        actual_ratios={},
        groups=groups,
        content_hashes=content_hashes,
        test_seed=0,
        validation_seed=0,
    )
    snapshot = build_snapshot(normalized, manifest, schema)
    persist_snapshot(project_dir / "snapshots", snapshot)
    persist_dataset_revision(project_dir / "dataset_revisions", snapshot)
    return snapshot


def training_freeze_document(snapshot: dict[str, Any]) -> dict[str, Any]:
    return {
        "snapshot_id": str(snapshot["snapshot_id"]),
        "dataset_revision_id": str(snapshot.get("dataset_revision_id") or ""),
        "images": [dict(row) for row in (snapshot.get("images") or []) if isinstance(row, dict)],
        "label_schema": [dict(row) for row in (snapshot.get("label_schema") or []) if isinstance(row, dict)],
    }


def seed_algorithms(project_dir: Path, *, algorithms: list[dict[str, Any]]) -> None:
    json_path = project_dir / "algorithms.json"
    if not json_path.exists():
        json_path.write_text("[]", encoding="utf-8")
    store = AlgorithmSqlStore(json_path)
    store.ensure_ready()
    db = _connect(project_dir / "algorithms.sqlite3")
    try:
        for algo in algorithms:
            algo_id = str(algo["id"])
            db.execute(
                "INSERT OR REPLACE INTO algorithms(id,project_id,name,current_version_id,source_type,provider_type,external_product_id,external_analysis_id,payload_json,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (algo_id, project_dir.name, str(algo.get("name") or algo_id),
                 str((algo.get("versions") or [{}])[-1].get("id") or ""),
                 str(algo.get("source_type") or "LOCAL"), str(algo.get("provider_type") or ""),
                 str(algo.get("external_product_id") or ""), str(algo.get("external_analysis_id") or ""),
                 json.dumps(algo.get("payload") or {}, ensure_ascii=False),
                 "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z"),
            )
            for version in algo.get("versions") or []:
                payload = dict(version.get("payload") or {})
                db.execute(
                    "INSERT OR REPLACE INTO algorithm_versions(id,algorithm_id,version_name,training_job_id,framework,training_status,stored_path,model_name,artifact_verified,trainable,external_algo_version_id,payload_json,created_at,finished_at,sort_index) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (str(version["id"]), algo_id, str(version.get("name") or version["id"]),
                     str(version.get("training_job_id") or payload.get("training_job_id") or ""),
                     str(version.get("framework") or payload.get("framework") or "ultralytics"),
                     str(version.get("training_status") or payload.get("training_status") or "SUCCEEDED"),
                     str(version.get("stored_path") or payload.get("stored_path") or ""),
                     str(version.get("model_name") or payload.get("model_name") or ""),
                     1 if version.get("artifact_verified", True) else 0,
                     1 if version.get("trainable", False) else 0,
                     str(version.get("external_algo_version_id") or payload.get("external_algo_version_id") or ""),
                     json.dumps(payload, ensure_ascii=False),
                     "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", 0),
                )
        db.commit()
    finally:
        db.close()
    finalize_sqlite(project_dir / "algorithms.sqlite3")


def seed_tasks(root: Path, *, tasks: list[dict[str, Any]], usage: list[dict[str, Any]] | None = None,
               coverage: list[tuple[str, str, bool]] | None = None) -> Path:
    task_db = root / "task_runtime" / "tasks.sqlite3"
    repo = TaskRepository(task_db)
    TrainingMaterialUsage(repo).ensure_schema_ready()
    db = _connect(task_db)
    try:
        for task in tasks:
            task_id = str(task["task_id"])
            project_id = str(task["project_id"])
            payload_ref = str(task.get("payload_ref") or f"payloads/{task_id}.json")
            result_ref = task.get("result_ref")
            log_ref = str(task.get("log_ref") or "logs/task.log")
            status = str(task.get("status") or "SUCCEEDED")
            db.execute(
                "INSERT OR REPLACE INTO tasks(task_id,project_id,kind,status,priority,queue_rank,resource_key,required_capabilities,payload_ref,result_ref,log_ref,progress,stage,current_item,attempt,retry_of,error,accepted,process_pid,process_create_time,process_command_hash,worker_id,lease_token,lease_expires_at,created_at,updated_at,finished_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (task_id, project_id, str(task.get("kind") or "TRAINING"), status,
                 int(task.get("priority") or 50), int(task.get("queue_rank") or 0),
                 str(task.get("resource_key") or "cpu"), "[]", payload_ref, result_ref, log_ref,
                 float(task.get("progress") or 0), str(task.get("stage") or "done"),
                 None, int(task.get("attempt") or 0), None, task.get("error"), None,
                 task.get("process_pid"), task.get("process_create_time"), task.get("process_command_hash"),
                 task.get("worker_id"), task.get("lease_token"), task.get("lease_expires_at"),
                 "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", task.get("finished_at", "2026-01-01T01:00:00Z")),
            )
            artifacts_root = root / "task_runtime" / "artifacts" / task_id
            (artifacts_root / Path(payload_ref).parent).mkdir(parents=True, exist_ok=True)
            (artifacts_root / payload_ref).write_text(json.dumps(task.get("payload") or {}, ensure_ascii=False), encoding="utf-8")
            if result_ref:
                (artifacts_root / Path(result_ref).parent).mkdir(parents=True, exist_ok=True)
                (artifacts_root / result_ref).write_text(json.dumps(task.get("result") or {}, ensure_ascii=False), encoding="utf-8")
            (artifacts_root / Path(log_ref).parent).mkdir(parents=True, exist_ok=True)
            (artifacts_root / log_ref).write_text("log\n", encoding="utf-8")
            for optional_ref, content in (task.get("extra_artifacts") or {}).items():
                path = artifacts_root / optional_ref
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content if isinstance(content, str) else json.dumps(content, ensure_ascii=False), encoding="utf-8")
        for row in usage or []:
            db.execute(
                "INSERT OR REPLACE INTO training_material_usage(project_id,algorithm_id,task_id,snapshot_id,image_id,role,tokens_json,annotation_hash,evidence,generation) "
                "VALUES(?,?,?,?,?,?,?,?,?,?)",
                (str(row["project_id"]), str(row["algorithm_id"]), str(row["task_id"]), str(row["snapshot_id"]),
                 str(row["image_id"]), str(row["role"]), str(row.get("tokens_json") or "[]"),
                 str(row.get("annotation_hash") or ""), int(row.get("evidence") or 0), int(row.get("generation") or 0)),
            )
        for pid, algo_id, complete in coverage or []:
            db.execute("INSERT OR REPLACE INTO training_usage_coverage(project_id,algorithm_id,complete) VALUES(?,?,?)", (pid, algo_id, 1 if complete else 0))
        db.commit()
    finally:
        db.close()
    finalize_sqlite(task_db)
    return task_db


def seed_candidate_store(root: Path, task_id: str, *, candidates: list[dict[str, Any]],
                         receipts: list[dict[str, Any]] | None = None,
                         commits: list[dict[str, Any]] | None = None,
                         manifest: bool = True) -> Path:
    artifacts = ArtifactStore(root / "task_runtime" / "artifacts")
    store = CandidateStore(artifacts, task_id=task_id)
    store.initialize(labels=["smoke"], total_images=max(1, len(candidates)))
    if not manifest:
        candidate_manifest = root / "task_runtime" / "artifacts" / task_id / "candidates" / "manifest.json"
        if candidate_manifest.exists():
            candidate_manifest.unlink()
    path = store.path
    finalize_sqlite(path) if path.exists() else None
    db = _connect(path)
    try:
        for row in candidates:
            image_id = str(row["image_id"])
            item = {"image_id": image_id, "status": row.get("status", "success"),
                    "accepted": row.get("accepted"), "boxes": row.get("boxes", [])}
            db.execute(
                "INSERT OR REPLACE INTO candidates(ordinal,image_id,status,accepted,boxes_count,item_json,review_state,draft_revision,draft_json,review_operation_id) "
                "VALUES(?,?,?,?,?,?,?,?,?,?)",
                (int(row.get("ordinal") or 1), image_id, str(row.get("status", "success")),
                 row.get("accepted"), len(item["boxes"]), json.dumps(item, ensure_ascii=False),
                 str(row.get("review_state") or "active"), int(row.get("draft_revision") or 0),
                 json.dumps(row["draft"], ensure_ascii=False) if row.get("draft") is not None else None,
                 str(row.get("review_operation_id") or "")),
            )
        for row in receipts or []:
            db.execute(
                "INSERT OR REPLACE INTO review_transfer_receipts(operation_id,image_id,status,receipt_json) VALUES(?,?,?,?)",
                (str(row["operation_id"]), str(row["image_id"]), str(row.get("status") or "pending"), json.dumps(row.get("receipt") or {})),
            )
        for row in commits or []:
            db.execute("INSERT OR REPLACE INTO commits(image_id,summary_json) VALUES(?,?)", (str(row["image_id"]), json.dumps(row.get("summary") or {})))
        db.execute("INSERT OR REPLACE INTO metadata(key,value) VALUES('review_revision',?)", (str(len(candidates) + len(receipts or [])),))
        db.commit()
    finally:
        db.close()
    finalize_sqlite(path)
    return path


def seed_model_artifacts(root: Path, *, artifacts: list[dict[str, Any]]) -> None:
    repo = ModelArtifactRepository(root)
    path = root / "model_artifacts" / "artifacts.sqlite3"
    db = _connect(path)
    try:
        for row in artifacts:
            db.execute(
                "INSERT OR REPLACE INTO model_artifacts(artifact_id,project_id,algorithm_id,version_id,artifact_kind,target,chip_code,conversion_job_id,file_name,source_path,sha256,size_bytes,storage_source_id,object_key,public_url,storage_status,storage_error,uploaded_at,metadata_json,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (str(row["artifact_id"]), str(row.get("project_id") or "p1"), str(row.get("algorithm_id") or "a"),
                 str(row.get("version_id") or "v1"), str(row.get("artifact_kind") or "converted"),
                 str(row.get("target") or "rknn"), str(row.get("chip_code") or "rk3588"),
                 str(row.get("conversion_job_id") or ""), str(row.get("file_name") or "model.rknn"),
                 str(row.get("source_path") or ""),
                 str(row["sha256"]) if row.get("sha256") is not None else "a" * 64,
                 int(row.get("size_bytes") or 0), str(row.get("storage_source_id") or "default_local"),
                 str(row.get("object_key") or ""), "", str(row.get("storage_status") or "UPLOADED"),
                 "", None, json.dumps(row.get("metadata") or {}), "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z"),
            )
        db.commit()
    finally:
        db.close()
    finalize_sqlite(path)


def seed_publications(root: Path, *, publications: list[dict[str, Any]], artifact_publications: list[dict[str, Any]] | None = None) -> None:
    repo = ExternalPublicationRepository(root)
    path = root / "external_algorithm_publish" / "publications.sqlite3"
    db = _connect(path)
    try:
        for row in publications:
            db.execute(
                "INSERT OR REPLACE INTO external_version_publications(publication_key,provider,project_id,algorithm_id,version_id,external_product_id,external_analysis_id,version_name,version_no,external_algo_version_id,status,last_error,attempts,created_at,updated_at,published_at,remote_checked_at,remote_check_error,last_operation_id,last_requested_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (str(row["publication_key"]), str(row.get("provider") or "CHANG_LIAN"),
                 str(row.get("project_id") or "p1"), str(row.get("algorithm_id") or "a"),
                 str(row.get("version_id") or "v1"), str(row.get("external_product_id") or "prod-1"),
                 str(row.get("external_analysis_id") or "ana-1"), str(row.get("version_name") or "v1"),
                 str(row.get("version_no") or "1"), str(row.get("external_algo_version_id") or ""),
                 str(row.get("status") or "PUBLISHED"), str(row.get("last_error") or ""),
                 int(row.get("attempts") or 1), "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z",
                 row.get("published_at"), None, "", "", None),
            )
        for row in artifact_publications or []:
            db.execute(
                "INSERT OR REPLACE INTO external_artifact_publications(mapping_id,provider,artifact_id,publication_key,external_weight_id,compute_platform_id,remote_chip_code,sync_status,synced_payload_json,attempts,last_error,active,superseded_by_artifact_id,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (str(row["mapping_id"]), str(row.get("provider") or "CHANG_LIAN"),
                 str(row["artifact_id"]), str(row["publication_key"]), str(row.get("external_weight_id") or "w-1"),
                 str(row.get("compute_platform_id") or "rknn"), str(row.get("remote_chip_code") or "rk3588"),
                 str(row.get("sync_status") or "PUBLISHED"), "{}", int(row.get("attempts") or 1),
                 str(row.get("last_error") or ""), 1, "", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z"),
            )
        db.commit()
    finally:
        db.close()
    finalize_sqlite(path)


def default_instance(root: Path, *, project_id: str = "p1", with_gt: bool = True,
                     active_task: bool = False) -> Path:
    """Two tiny projects (one main) with real owner schemas and no WAL."""
    project_dir = create_project(root, project_id)
    write_meta(project_dir)
    seed_storage(root)
    material_file = project_dir / "materials" / "img1.jpg"
    material_file.parent.mkdir(parents=True, exist_ok=True)
    material_file.write_bytes(b"image-one")
    seed_materials(project_dir, materials=[{
        "id": "img1", "filename": "img1.jpg", "object_key": "materials/img1.jpg",
        "sha256": hashlib.sha256(b"image-one").hexdigest(),
        "size_bytes": material_file.stat().st_size, "annotated": with_gt,
    }])
    if with_gt:
        seed_annotations(project_dir, annotations=[{"image_id": "img1", "digest": "gt-1", "version": 1}])
    else:
        seed_annotations(project_dir, annotations=[])
    content_hash = hashlib.sha256(b"image-one").hexdigest()
    snapshot = seed_training_snapshot(project_dir, images=[{
        "id": "img1", "role": "train", "content_sha256": content_hash,
        "annotation_hash": "gt-1", "annotation_state": "annotated",
        "annotation_scope": ["smoke"],
    }])
    snapshot_id = str(snapshot["snapshot_id"])
    freeze = training_freeze_document(snapshot)
    seed_algorithms(project_dir, algorithms=[{
        "id": "a", "name": "算法甲", "source_type": "LOCAL",
        "versions": [{"id": "v1", "training_job_id": "task-done", "training_status": "SUCCEEDED",
                      "artifact_verified": True, "trainable": True,
                      "payload": {"snapshot_id": snapshot_id,
                                  "dataset_revision_id": str(snapshot.get("dataset_revision_id") or "")}}],
    }])
    task_status = "RUNNING" if active_task else "SUCCEEDED"
    seed_tasks(root, tasks=[{
        "task_id": "task-done", "project_id": project_id, "kind": "TRAINING",
        "status": task_status, "payload_ref": "payloads/task.json", "result_ref": "result.json",
        "lease_token": "lease-secret" if active_task else None,
        "lease_expires_at": "2099-01-01T00:00:00Z" if active_task else None,
        "finished_at": None if active_task else "2026-01-01T01:00:00Z",
        "payload": {
            "algorithm_asset_id": "a", "snapshot_id": snapshot_id,
            "dataset_revision_id": str(snapshot.get("dataset_revision_id") or ""),
            "input_freeze_ref": "input-freeze.json",
        },
        "extra_artifacts": {"input-freeze.json": freeze},
    }], usage=[{
        "project_id": project_id, "algorithm_id": "a", "task_id": "task-done",
        "snapshot_id": snapshot_id, "image_id": "img1", "role": "train",
        "annotation_hash": "gt-1", "evidence": 2, "generation": 1,
    }], coverage=[(project_id, "a", True)])
    return root
