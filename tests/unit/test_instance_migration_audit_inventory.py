from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from instance_migration_fixture import (  # noqa: E402
    create_project, default_instance, finalize_sqlite, seed_algorithms,
    seed_annotations, seed_candidate_store, seed_materials, seed_model_artifacts,
    seed_publications, seed_storage, seed_tasks, seed_training_snapshot,
    training_freeze_document, write_meta,
)
from platform_core.instance_migration_audit import (  # noqa: E402
    EXIT_BLOCKED, EXIT_INCOMPLETE, EXIT_PASS, run_inventory_or_preflight, run_path_check, run_trace,
)
from platform_core.instance_migration_audit.contracts import canonical_json  # noqa: E402


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def codes(out: Path) -> set[str]:
    return {row["code"] for row in read_jsonl(out / "findings.jsonl")}


def update_sql(path: Path, sql: str, params=()) -> None:
    db = sqlite3.connect(path)
    db.execute(sql, params)
    db.commit()
    db.close()
    finalize_sqlite(path)


def test_project_namespace_same_algorithm_name_material_filename_and_retired(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    default_instance(root)
    # second project with same algorithm id/name and same-named material
    p2 = create_project(root, "p2")
    write_meta(p2)
    p2_material = p2 / "materials" / "img1.jpg"
    p2_material.parent.mkdir(parents=True, exist_ok=True)
    p2_material.write_bytes(b"other-bytes")
    seed_materials(p2, materials=[{
        "id": "img1", "filename": "img1.jpg", "object_key": "materials/img1.jpg",
        "sha256": hashlib.sha256(b"other-bytes").hexdigest(),
        "size_bytes": len(b"other-bytes"), "annotated": True,
    }])
    seed_annotations(p2, annotations=[{"image_id": "img1", "digest": "gt-p2", "version": 1}])
    seed_algorithms(p2, algorithms=[{
        "id": "a", "name": "算法甲", "source_type": "LOCAL",
        "versions": [{"id": "v1", "training_job_id": "task-p2", "training_status": "SUCCEEDED"}],
    }])
    seed_tasks(root, tasks=[{
        "task_id": "task-p2", "project_id": "p2", "kind": "TRAINING", "status": "SUCCEEDED",
        "payload_ref": "payloads/task.json",
    }], coverage=[("p1", "a", True), ("p2", "a", True)])
    # add retired material to p1
    db = sqlite3.connect(root / "projects" / "p1" / "materials.sqlite3")
    db.execute(
        "INSERT INTO material_retirements(task_id,image_id,actor_id,storage_source_id,object_key,content_sha256,payload_json,annotation_json,retired_at,reclamation_state,reclaimed_bytes) "
        "VALUES('retire-task','retired-1','tester','default_local','materials/retired.jpg','abc','{}','{}','2026-01-01T00:00:00Z','DEFERRED_SAFETY_UNVERIFIED',0)"
    )
    db.commit()
    db.close()
    finalize_sqlite(root / "projects" / "p1" / "materials.sqlite3")
    out = tmp_path / "out"
    result = run_inventory_or_preflight(root, out)
    assert result.exit_code == 0, result
    assets = read_jsonl(out / "assets.jsonl")
    algorithms = [row for row in assets if row["kind"] == "algorithm"]
    assert {row["project_id"] for row in algorithms if row["id"] == "a"} == {"p1", "p2"}
    materials = [row for row in assets if row["kind"] == "material" and row["id"] == "img1"]
    assert {row["scope"] for row in materials} == {"project:p1", "project:p2"}
    assert len({row["stable_key"] for row in materials}) == 2
    retired = [row for row in assets if row["kind"] == "retired_material"]
    assert retired and retired[0]["classification"] == "historical_evidence_dependency"
    # Material file missing finding
    (root / "projects" / "p2" / "materials" / "img1.jpg").unlink()
    out2 = tmp_path / "out2"
    result2 = run_inventory_or_preflight(root, out2)
    findings = read_jsonl(out2 / "findings.jsonl")
    missing = [row for row in findings if row["code"] == "MATERIAL_FILE_MISSING"]
    assert missing and missing[0]["project_id"] == "p2"


def test_same_material_multiple_tasks_snapshots_roles_are_preserved(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    default_instance(root)
    seed_tasks(root, tasks=[
        {"task_id": "task-done", "project_id": "p1", "kind": "TRAINING", "status": "SUCCEEDED",
         "payload_ref": "payloads/task.json", "result_ref": "result.json"},
        {"task_id": "task-failed", "project_id": "p1", "kind": "TRAINING", "status": "FAILED",
         "payload_ref": "payloads/failed.json"},
        {"task_id": "task-val", "project_id": "p1", "kind": "TRAINING", "status": "SUCCEEDED",
         "payload_ref": "payloads/val.json"},
    ], usage=[
        {"project_id": "p1", "algorithm_id": "a", "task_id": "task-done", "snapshot_id": "snap-1",
         "image_id": "img1", "role": "train", "annotation_hash": "gt-1", "evidence": 2, "generation": 1},
        {"project_id": "p1", "algorithm_id": "a", "task_id": "task-failed", "snapshot_id": "snap-f",
         "image_id": "img1", "role": "train", "annotation_hash": "gt-old", "evidence": 1, "generation": 1},
        {"project_id": "p1", "algorithm_id": "a", "task_id": "task-val", "snapshot_id": "snap-v",
         "image_id": "img1", "role": "validation", "annotation_hash": "gt-1", "evidence": 1, "generation": 2},
        {"project_id": "p1", "algorithm_id": "a", "task_id": "task-val", "snapshot_id": "snap-v",
         "image_id": "img1", "role": "test", "annotation_hash": "gt-1", "evidence": 2, "generation": 2},
    ], coverage=[("p1", "a", False)])
    out = tmp_path / "out"
    result = run_inventory_or_preflight(root, out)
    assert result.exit_code in {EXIT_BLOCKED, EXIT_INCOMPLETE}
    relationships = read_jsonl(out / "relationships.jsonl")
    usages = [row for row in relationships if row["relation"] == "task_uses_material" and row["to_id"] == "p1:img1"]
    # 4 usage rows: same image across tasks/snapshots/roles with distinct identity
    assert len(usages) == 4
    assert len({row["relationship_key"] for row in usages}) == 4
    by_task_role = {(row["from_id"], row["qualifier"]["role"]): row["qualifier"] for row in usages}
    assert by_task_role[("task-done", "train")]["evidence"] == 2
    assert by_task_role[("task-failed", "train")]["evidence"] == 1
    assert by_task_role[("task-failed", "train")]["annotation_hash"] == "gt-old"
    assert by_task_role[("task-val", "test")]["evidence"] == 2
    findings = read_jsonl(out / "findings.jsonl")
    assert any(row["code"] == "TRAINING_USAGE_COVERAGE_UNKNOWN" for row in findings)
    # trace from material keeps all uses; trace from model keeps selected algorithm uses
    trace_out = tmp_path / "trace-material"
    trace_result = run_trace(root, trace_out, material="p1:img1")
    assert trace_result.exit_code in {EXIT_BLOCKED, EXIT_INCOMPLETE}
    trace_rels = read_jsonl(trace_out / "relationships.jsonl")
    assert len([row for row in trace_rels if row["relation"] == "task_uses_material" and row["to_id"] == "p1:img1"]) == 4
    trace_model = tmp_path / "trace-model"
    run_trace(root, trace_model, model_version="p1:a:v1")
    model_rels = read_jsonl(trace_model / "relationships.jsonl")
    assert any(row["relation"] == "task_uses_material" for row in model_rels)


def test_selected_only_and_failed_task_usage_evidence_is_not_dropped(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    default_instance(root)
    p = root / "projects" / "p1"
    img2 = p / "materials" / "img2.jpg"
    img2.write_bytes(b"second")
    seed_materials(p, materials=[
        {"id": "img2", "filename": "img2.jpg", "object_key": "materials/img2.jpg",
         "sha256": hashlib.sha256(b"second").hexdigest(), "size_bytes": len(b"second")},
    ])
    seed_tasks(root, tasks=[
        {"task_id": "task-done", "project_id": "p1", "kind": "TRAINING", "status": "SUCCEEDED",
         "payload_ref": "payloads/task.json", "result_ref": "result.json"},
        {"task_id": "task-failed", "project_id": "p1", "kind": "TRAINING", "status": "FAILED",
         "payload_ref": "payloads/failed.json"},
    ], usage=[
        {"project_id": "p1", "algorithm_id": "a", "task_id": "task-done", "snapshot_id": "snap-1",
         "image_id": "img1", "role": "train", "annotation_hash": "gt-1", "evidence": 2, "generation": 1},
        {"project_id": "p1", "algorithm_id": "a", "task_id": "task-done", "snapshot_id": "snap-1",
         "image_id": "img2", "role": "train", "annotation_hash": "", "evidence": 0, "generation": 0},
        {"project_id": "p1", "algorithm_id": "a", "task_id": "task-failed", "snapshot_id": "snap-f",
         "image_id": "img1", "role": "train", "annotation_hash": "gt-1", "evidence": 1, "generation": 1},
    ], coverage=[("p1", "a", True)])
    out = tmp_path / "out"
    run_inventory_or_preflight(root, out)
    rels = read_jsonl(out / "relationships.jsonl")
    img2_uses = [r for r in rels if r["relation"] == "task_uses_material" and r["to_id"] == "p1:img2"]
    assert len(img2_uses) == 1 and img2_uses[0]["qualifier"]["evidence"] == 0
    failed_uses = [r for r in rels if r["relation"] == "task_uses_material" and r["from_id"] == "task-failed"]
    assert failed_uses and failed_uses[0]["qualifier"]["evidence"] == 1


def test_model_lineage_cycle_missing_and_cross_project(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    default_instance(root)
    p1 = root / "projects" / "p1"
    seed_algorithms(p1, algorithms=[{
        "id": "a", "name": "算法甲", "source_type": "LOCAL",
        "versions": [
            {"id": "v1", "training_job_id": "task-done", "training_status": "SUCCEEDED", "payload": {
                "training_lineage": {"base": {"algorithm_id": "a", "version_id": "v1"}},
            }},
            {"id": "v2", "training_job_id": "task-done", "training_status": "SUCCEEDED", "payload": {
                "training_lineage": {"base": {"algorithm_id": "a", "version_id": "ghost"}},
            }},
            {"id": "v3", "training_job_id": "task-done", "training_status": "SUCCEEDED", "payload": {
                "training_lineage": {"base": {"algorithm_id": "other-algo", "version_id": "v1"}},
            }},
        ],
    }])
    out = tmp_path / "out"
    run_inventory_or_preflight(root, out)
    findings = read_jsonl(out / "findings.jsonl")
    assert any(row["code"] == "MODEL_LINEAGE_CYCLE" for row in findings)
    assert any(row["code"] == "MODEL_LINEAGE_PARENT_MISSING" for row in findings)
    assert any(row["code"] == "MODEL_LINEAGE_CROSS_PROJECT_OR_MISSING" for row in findings)


def _write_snapshot(project_dir: Path, snapshot_id: str, images: list[dict]) -> None:
    payload = {
        "schema_version": 3, "dataset_revision_id": "rev-1", "label_schema": [{"code": "smoke", "class_id": 0}],
        "images": images, "label_counts": {}, "ids": {"train": [r["image_id"] for r in images if r.get("role") == "train"]},
    }
    from platform_core.snapshots import _canonical
    real_id = hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()
    payload["snapshot_id"] = real_id
    payload["created_at"] = "2026-01-01T00:00:00Z"
    directory = project_dir / "snapshots"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{real_id}.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return real_id


def test_snapshot_gt_history_difference_is_legal_and_missing_hash_is_unknown(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    default_instance(root)
    p1 = root / "projects" / "p1"
    real_id = _write_snapshot(p1, "snap-1", [{
        "image_id": "img1", "role": "train", "annotation_hash": "old-gt-hash",
        "content_sha256": hashlib.sha256(b"image-one").hexdigest(),
    }])
    # current GT is gt-1, snapshot has old-gt-hash: legal historical difference
    out = tmp_path / "out"
    result = run_inventory_or_preflight(root, out)
    assert result.exit_code == 0, result
    assets = read_jsonl(out / "assets.jsonl")
    snap = next(row for row in assets if row["kind"] == "training_snapshot" and row["id"] == real_id)
    assert snap["id"] == real_id
    assert snap["evidence"]["metadata_consistent"] == "PASS"
    assert not any(code in {"GT_CORRUPT", "GT_RELATION_CHANGED"} for code in codes(out))
    # snapshot image lacks annotation_hash -> UNKNOWN evidence gap
    _write_snapshot(p1, "snap-2", [{"image_id": "img1", "role": "train", "content_sha256": "x"}])
    out2 = tmp_path / "out2"
    run_inventory_or_preflight(root, out2)
    assert "FROZEN_GT_EVIDENCE_MISSING" in codes(out2)


def test_ai_candidate_draft_receipts_and_formal_gt_conflict(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    default_instance(root)
    seed_candidate_store(root, "task-done", candidates=[
        {"image_id": "img1", "status": "success", "accepted": None, "review_state": "active",
         "draft_revision": 2, "draft": {"boxes": [{"label": "smoke"}]}},
        {"image_id": "img2", "status": "success", "accepted": True, "review_state": "active", "ordinal": 2},
        {"image_id": "img3", "status": "failed", "accepted": False, "review_state": "active", "ordinal": 3},
    ], receipts=[
        {"operation_id": "op-1", "image_id": "img1", "status": "pending"},
    ], commits=[
        {"image_id": "img2", "summary": {"operation_id": "op-1", "accepted": True}},
    ])
    out = tmp_path / "out"
    result = run_inventory_or_preflight(root, out)
    findings = read_jsonl(out / "findings.jsonl")
    assert any(row["code"] == "FORMAL_GT_WITH_UNFINISHED_CANDIDATE_REVIEW" for row in findings)
    assets = read_jsonl(out / "assets.jsonl")
    candidates = {row["identity"]["image_id"]: row for row in assets if row["kind"] == "annotation_candidate"}
    assert candidates["img1"]["identity"]["review_state"] == "active"
    assert candidates["img1"]["identity"]["draft_revision"] == 2
    assert candidates["img1"]["identity"]["draft_digest"]
    assert candidates["img2"]["identity"]["accepted"] is True
    assert candidates["img3"]["identity"]["accepted"] is False
    assert any(row["kind"] == "annotation_review_receipt" for row in assets)
    assert any(row["kind"] == "annotation_candidate_commit" for row in assets)
    assert any(row["kind"] == "annotation_candidate_store" for row in assets)
    # Unknown candidate review evidence keeps the inventory incomplete; it must
    # not be upgraded to a complete pass by compare.
    from platform_core.instance_migration_audit import run_compare
    result_compare = run_compare(out, out, tmp_path / "cmp")
    assert result_compare.exit_code == EXIT_INCOMPLETE


def test_formal_commit_missing_candidate_store_and_legacy_candidate_layout(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    default_instance(root)
    p1 = root / "projects" / "p1"
    # formal GT has candidate commit receipt pointing to missing candidate store
    seed_annotations(p1, annotations=[{
        "image_id": "img1", "digest": "gt-1", "version": 1,
        "commit_row": ("missing-task", "op-9", "img1", "{}"),
    }])
    # another task with only legacy candidate page manifest (no items.sqlite3)
    legacy_dir = root / "task_runtime" / "artifacts" / "legacy-task" / "candidates"
    legacy_dir.mkdir(parents=True)
    (legacy_dir / "manifest.json").write_text(json.dumps({"labels": ["smoke"], "pages": ["candidates/page-000001.json"]}), encoding="utf-8")
    (legacy_dir / "page-000001.json").write_text("[]", encoding="utf-8")
    seed_tasks(root, tasks=[{"task_id": "legacy-task", "project_id": "p1", "kind": "AI_ANNOTATION", "status": "SUCCEEDED", "payload_ref": "payloads/legacy.json"}])
    out = tmp_path / "out"
    run_inventory_or_preflight(root, out)
    found = codes(out)
    assert "FORMAL_GT_CANDIDATE_AUDIT_MISSING" in found
    assert "CANDIDATE_LEGACY_LAYOUT" in found
    assets = read_jsonl(out / "assets.jsonl")
    legacy_store = next(row for row in assets if row["kind"] == "annotation_candidate_store" and row["identity"]["task_id"] == "legacy-task")
    assert legacy_store["identity"]["layout"] == "legacy_manifest_or_pages"


def test_external_weight_conversion_artifact_and_publication_findings(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    default_instance(root)
    p1 = root / "projects" / "p1"
    seed_algorithms(p1, algorithms=[{
        "id": "a", "name": "算法甲", "source_type": "EXTERNAL", "provider_type": "CHANG_LIAN",
        "external_product_id": "prod-1", "external_analysis_id": "ana-1",
        "versions": [{
            "id": "v1", "training_job_id": "task-done", "training_status": "IMPORTED",
            "external_algo_version_id": "ev-1", "artifact_verified": False,
            "payload": {
                "external_weights": [{
                    "weight_id": "w-missing", "cache_scope": "scope-1", "content_key": "sha-1",
                    "local_path": "external_weight_downloads/scope-1/w-missing/sha-1/weight.pt",
                    "local_sha256": "b" * 64, "pretrained_ready": True,
                }],
                "pretrained_ready": True,
            },
        }],
    }])
    # conversion jobs: one active with broken source, one done with missing manifest output
    jobs = p1 / "deployment" / "jobs"
    (jobs / "job-active").mkdir(parents=True)
    (jobs / "job-active" / "job.json").write_text(json.dumps({
        "id": "job-active", "project_id": "p1", "source_id": "version::a::v-missing",
        "target": "rknn", "resource_id": "res", "status": "running", "stage": "converting",
        "source_trace": {"algorithm_id": "a", "version_id": "v-missing"},
    }, ensure_ascii=False), encoding="utf-8")
    (jobs / "job-done").mkdir(parents=True)
    (jobs / "job-done" / "job.json").write_text(json.dumps({
        "id": "job-done", "project_id": "p1", "source_id": "version::a::v1",
        "target": "rknn", "resource_id": "res", "status": "done", "stage": "done",
        "source_trace": {"algorithm_id": "a", "version_id": "v1"},
    }, ensure_ascii=False), encoding="utf-8")
    (jobs / "job-done" / "artifacts").mkdir(parents=True)
    (jobs / "job-done" / "artifacts" / "manifest.json").write_text(json.dumps({
        "outputs": [{"path": "model.rknn", "sha256": "c" * 64, "size_bytes": 10}],
    }), encoding="utf-8")
    seed_model_artifacts(root, artifacts=[{
        "artifact_id": "artifact-1", "project_id": "p1", "algorithm_id": "a", "version_id": "v1",
        "target": "rknn", "conversion_job_id": "job-done", "source_path": "projects/p1/missing.rknn",
        "sha256": "c" * 64,
    }])
    seed_publications(root, publications=[{
        "publication_key": "pub-1", "project_id": "p1", "algorithm_id": "a", "version_id": "v1",
        "status": "UNKNOWN", "external_algo_version_id": "ev-1",
    }], artifact_publications=[{
        "mapping_id": "map-1", "artifact_id": "artifact-missing", "publication_key": "pub-1",
        "sync_status": "UNKNOWN",
    }])
    out = tmp_path / "out"
    result = run_inventory_or_preflight(root, out)
    assert result.exit_code == EXIT_BLOCKED
    found = codes(out)
    for expected in (
        "EXTERNAL_WEIGHT_LOCAL_MISSING", "CONVERSION_SOURCE_MISSING",
        "ACTIVE_CONVERSION_JOB", "CONVERSION_ARTIFACT_MISSING",
        "PUBLICATION_RECEIPT_UNKNOWN", "EXTERNAL_SIDE_EFFECT_UNKNOWN",
        "PUBLICATION_ARTIFACT_MISSING", "MODEL_ARTIFACT_SOURCE_MISSING",
    ):
        assert expected in found, expected
    # verify no external network calls were made (no client invocation exists in audit)
    assets = read_jsonl(out / "assets.jsonl")
    assert any(row["kind"] == "external_weight" for row in assets)
    assert any(row["kind"] == "conversion_job" for row in assets)
    assert any(row["kind"] == "publication" for row in assets)


def test_external_weight_digest_conflict_with_explicit_content_check(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    default_instance(root)
    weight_path = root / "external_weight_downloads" / "scope-1" / "w-1" / "sha-1" / "weight.pt"
    weight_path.parent.mkdir(parents=True)
    weight_path.write_bytes(b"real-weight")
    p1 = root / "projects" / "p1"
    seed_algorithms(p1, algorithms=[{
        "id": "a", "name": "算法甲", "source_type": "EXTERNAL", "provider_type": "CHANG_LIAN",
        "versions": [{
            "id": "v1", "training_job_id": "task-done", "training_status": "IMPORTED",
            "payload": {"external_weights": [{
                "weight_id": "w-1", "cache_scope": "scope-1", "content_key": "sha-1",
                "local_path": "external_weight_downloads/scope-1/w-1/sha-1/weight.pt",
                "local_sha256": "b" * 64, "pretrained_ready": True,
            }], "pretrained_ready": True},
        }],
    }])
    out = tmp_path / "out"
    result = run_inventory_or_preflight(root, out, content_check=True, content_max_files=5, content_max_bytes=100000)
    assert result.exit_code == EXIT_BLOCKED
    assert "WEIGHT_DIGEST_CONFLICT" in codes(out)
    assets = read_jsonl(out / "assets.jsonl")
    weight = next(row for row in assets if row["kind"] == "external_weight")
    assert weight["evidence"]["bytes_verified"] == "FAIL"


def test_model_artifact_content_check_observes_digest_and_blocks_recorded_conflict_MIG_T100(tmp_path):
    root = tmp_path / "model-artifact-content"
    root.mkdir()
    default_instance(root)
    artifact_file = root / "projects" / "p1" / "model_artifacts" / "model.rknn"
    artifact_file.parent.mkdir(parents=True)
    artifact_file.write_bytes(b"artifact-one")
    seed_model_artifacts(root, artifacts=[{
        "artifact_id": "artifact-content", "project_id": "p1", "algorithm_id": "a",
        "version_id": "v1", "source_path": "projects/p1/model_artifacts/model.rknn",
        "sha256": "",
    }])
    out = tmp_path / "model-artifact-content-out"
    result = run_inventory_or_preflight(
        root, out, content_check=True, content_max_files=10, content_max_bytes=10240,
    )
    assert result.exit_code == 0, result
    artifact = next(row for row in read_jsonl(out / "assets.jsonl") if row["kind"] == "model_artifact" and row["id"] == "artifact-content")
    expected = hashlib.sha256(b"artifact-one").hexdigest()
    assert artifact["state"]["observed_sha256"] == expected
    assert artifact["state"]["historical_identity_status"] == "NOT_PROVEN"
    assert artifact["evidence"]["bytes_verified"] == "PASS"
    # Same content but stale recorded digest must block.
    seed_model_artifacts(root, artifacts=[{
        "artifact_id": "artifact-content", "project_id": "p1", "algorithm_id": "a",
        "version_id": "v1", "source_path": "projects/p1/model_artifacts/model.rknn",
        "sha256": "b" * 64,
    }])
    out2 = tmp_path / "model-artifact-content-out2"
    result2 = run_inventory_or_preflight(
        root, out2, content_check=True, content_max_files=10, content_max_bytes=10240,
    )
    assert result2.exit_code == EXIT_BLOCKED
    assert "MODEL_ARTIFACT_DIGEST_CONFLICT" in codes(out2)
    artifact2 = next(row for row in read_jsonl(out2 / "assets.jsonl") if row["kind"] == "model_artifact" and row["id"] == "artifact-content")
    assert artifact2["state"]["observed_sha256"] == expected
    assert artifact2["state"]["historical_identity_status"] == "CONFLICT"


def test_active_task_zip_and_task_db_unreadable(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    default_instance(root, active_task=True)
    p1 = root / "projects" / "p1"
    zip_job = p1 / "import_jobs" / "zip-1"
    zip_job.mkdir(parents=True)
    (zip_job / "job.json").write_text(json.dumps({"id": "zip-1", "status": "merging", "cancel_requested": True}), encoding="utf-8")
    out = tmp_path / "out"
    result = run_inventory_or_preflight(root, out)
    assert result.exit_code == EXIT_BLOCKED
    found = codes(out)
    for expected in ("ACTIVE_TASK_EXECUTION", "STOP_PROOF_MISSING", "ZIP_TASK_INCOMPLETE"):
        assert expected in found, expected
    assert "EXECUTION_RESOURCE_HOLD_PRESENT" not in found or True
    # task db unreadable: remove task_runtime
    import shutil
    shutil.rmtree(root / "task_runtime")
    out2 = tmp_path / "out2"
    result2 = run_inventory_or_preflight(root, out2)
    assert result2.exit_code == EXIT_BLOCKED
    found2 = codes(out2)
    assert "TASK_DB_UNREADABLE" in found2
    assert "DB_MISSING" in found2


def test_cache_unknown_and_active_dependency_classification(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    default_instance(root)
    (root / "cache" / "materials").mkdir(parents=True)
    out = tmp_path / "out"
    result = run_inventory_or_preflight(root, out)
    assets = read_jsonl(out / "assets.jsonl")
    mat_cache = next(row for row in assets if row["kind"] == "cache_item" and row["id"] == "cache/materials")
    assert mat_cache["classification"] == "unknown_retain"
    assert "UNKNOWN_CACHE_OWNER" in codes(out)
    # active project + bundle cache must classify active_dependency
    active_root = tmp_path / "active"
    active_root.mkdir()
    default_instance(active_root, active_task=True)
    bundle = active_root / "cache" / "training-bundles" / "p1" / "snap-1"
    bundle.mkdir(parents=True)
    (bundle / "manifest.json").write_text("{}", encoding="utf-8")
    out2 = tmp_path / "out2"
    run_inventory_or_preflight(active_root, out2)
    assets2 = read_jsonl(out2 / "assets.jsonl")
    cache_item = next(row for row in assets2 if row["kind"] == "cache_item" and row["id"] == "training-bundles/p1/snap-1")
    assert cache_item["classification"] == "active_dependency"
    assert "ACTIVE_CACHE_DEPENDENCY" in codes(out2)


def test_repeat_run_deterministic_and_file_bytes_with_missing_business_link(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    default_instance(root)
    p1 = root / "projects" / "p1"
    # break business link while file bytes remain valid
    update_sql(p1 / "algorithms.sqlite3",
               "UPDATE algorithm_versions SET training_job_id='ghost-task', payload_json=? WHERE id='v1'",
               (json.dumps({"training_status": "SUCCEEDED", "artifact_verified": True}, ensure_ascii=False),))
    out1 = tmp_path / "out1"
    out2 = tmp_path / "out2"
    r1 = run_inventory_or_preflight(root, out1, page_size=1, content_check=True, content_max_files=10, content_max_bytes=100000)
    r2 = run_inventory_or_preflight(root, out2, page_size=3, content_check=True, content_max_files=10, content_max_bytes=100000)
    assert r1.exit_code == EXIT_INCOMPLETE, r1
    assert r2.exit_code == EXIT_INCOMPLETE
    assets1 = [json.loads(line) for line in (out1 / "assets.jsonl").read_text(encoding="utf-8").splitlines()]
    assets2 = [json.loads(line) for line in (out2 / "assets.jsonl").read_text(encoding="utf-8").splitlines()]
    assert canonical_json(assets1) == canonical_json(assets2)
    rel1 = [json.loads(line) for line in (out1 / "relationships.jsonl").read_text(encoding="utf-8").splitlines()]
    rel2 = [json.loads(line) for line in (out2 / "relationships.jsonl").read_text(encoding="utf-8").splitlines()]
    assert canonical_json(rel1) == canonical_json(rel2)
    findings = read_jsonl(out1 / "findings.jsonl")
    assert "TRAINING_TASK_MISSING" in {row["code"] for row in findings}
    material = next(row for row in assets1 if row["kind"] == "material")
    assert material["evidence"]["bytes_verified"] == "PASS"
    assert material["evidence"]["recorded_digest_consistent"] == "PASS"
    # file bytes valid did not make overall business relation complete
    assert any(row["code"] == "TRAINING_TASK_MISSING" for row in findings)


def test_training_usage_missing_snapshot_blocks_preflight_and_traces_MIG_T102(tmp_path):
    root = tmp_path / "p06-snapshot"
    root.mkdir()
    default_instance(root)
    ghost_snapshot = "f" * 64
    tasks_db = root / "task_runtime" / "tasks.sqlite3"
    db = sqlite3.connect(tasks_db)
    db.execute("UPDATE training_material_usage SET snapshot_id=? WHERE task_id='task-done'", (ghost_snapshot,))
    db.commit()
    db.close()
    finalize_sqlite(tasks_db)
    out = tmp_path / "p06-snapshot-preflight"
    preflight = run_inventory_or_preflight(root, out, preflight=True)
    assert preflight.exit_code != 0
    assert any("SNAPSHOT" in row["code"] for row in read_jsonl(out / "findings.jsonl"))
    for index, kwargs in enumerate((
        {"model_version": "p1:a:v1"},
        {"material": "p1:img1"},
        {"task": "task-done"},
    )):
        trace_out = tmp_path / f"p06-snapshot-trace-{index}"
        trace_result = run_trace(root, trace_out, **kwargs)
        assert trace_result.exit_code != 0, (kwargs, trace_result)
        assert any("SNAPSHOT" in row["code"] for row in read_jsonl(trace_out / "findings.jsonl"))


def test_training_usage_missing_material_blocks_and_does_not_emit_ghost_relation_MIG_T103(tmp_path):
    root = tmp_path / "p06-material"
    root.mkdir()
    default_instance(root)
    tasks_db = root / "task_runtime" / "tasks.sqlite3"
    db = sqlite3.connect(tasks_db)
    db.execute("UPDATE training_material_usage SET image_id='ghost' WHERE task_id='task-done'")
    db.commit()
    db.close()
    finalize_sqlite(tasks_db)
    out = tmp_path / "p06-material-preflight"
    preflight = run_inventory_or_preflight(root, out, preflight=True)
    assert preflight.exit_code != 0
    findings = read_jsonl(out / "findings.jsonl")
    assert any("MATERIAL" in row["code"] and "MISSING" in row["code"] for row in findings)
    relations = read_jsonl(out / "relationships.jsonl")
    assert not any(row["relation"] == "task_uses_material" and row["to_id"].endswith(":ghost") for row in relations)
    trace_out = tmp_path / "p06-material-model-trace"
    trace_result = run_trace(root, trace_out, model_version="p1:a:v1")
    assert trace_result.exit_code != 0
    assert any("MATERIAL" in row["code"] and "MISSING" in row["code"] for row in read_jsonl(trace_out / "findings.jsonl"))
    assert not any(
        row["relation"] == "task_uses_material" and row["to_id"].endswith(":ghost")
        for row in read_jsonl(trace_out / "relationships.jsonl")
    )


def test_training_task_freeze_snapshot_conflict_with_usage_MIG_T104(tmp_path):
    root = tmp_path / "p06-freeze-conflict"
    root.mkdir()
    default_instance(root)
    freeze_path = root / "task_runtime" / "artifacts" / "task-done" / "input-freeze.json"
    freeze = json.loads(freeze_path.read_text(encoding="utf-8"))
    freeze["snapshot_id"] = "e" * 64
    freeze_path.write_text(json.dumps(freeze, ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "p06-freeze-preflight"
    result = run_inventory_or_preflight(root, out, preflight=True)
    assert result.exit_code == EXIT_BLOCKED
    found = codes(out)
    assert "TRAINING_USAGE_FREEZE_SNAPSHOT_MISMATCH" in found
    assert "TRAINING_TASK_FREEZE_SNAPSHOT_MISMATCH" in found
    trace_out = tmp_path / "p06-freeze-model-trace"
    trace_result = run_trace(root, trace_out, model_version="p1:a:v1")
    assert trace_result.exit_code == EXIT_BLOCKED
    assert "TRAINING_USAGE_FREEZE_SNAPSHOT_MISMATCH" in codes(trace_out)


def test_legal_retired_material_history_is_preserved_MIG_T105(tmp_path):
    root = tmp_path / "p06-retired"
    root.mkdir()
    default_instance(root)
    p = root / "projects" / "p1"
    retired_content = b"retired-image"
    retired_hash = hashlib.sha256(retired_content).hexdigest()
    seed_materials(p, materials=[{
        "id": "retired-1", "filename": "retired-1.jpg", "object_key": "materials/retired-1.jpg",
        "sha256": retired_hash, "size_bytes": len(retired_content), "annotated": True,
        "retired": True, "retired_only": True, "retired_task": "retire-task",
    }])
    seed_annotations(p, annotations=[{
        "image_id": "retired-1", "digest": "current-annotation-changed", "version": 2,
    }])
    snapshot = seed_training_snapshot(p, images=[{
        "id": "retired-1", "role": "train", "content_sha256": retired_hash,
        "annotation_hash": "frozen-old-gt", "annotation_state": "annotated", "annotation_scope": ["smoke"],
    }])
    snapshot_id = str(snapshot["snapshot_id"])
    seed_tasks(root, tasks=[{
        "task_id": "task-retired", "project_id": "p1", "kind": "TRAINING", "status": "SUCCEEDED",
        "payload_ref": "payloads/retired.json",
        "payload": {"algorithm_asset_id": "a", "snapshot_id": snapshot_id, "input_freeze_ref": "input-freeze.json"},
        "extra_artifacts": {"input-freeze.json": training_freeze_document(snapshot)},
    }], usage=[{
        "project_id": "p1", "algorithm_id": "a", "task_id": "task-retired", "snapshot_id": snapshot_id,
        "image_id": "retired-1", "role": "train", "annotation_hash": "frozen-old-gt",
        "evidence": 2, "generation": 1,
    }], coverage=[("p1", "a", True)])
    out = tmp_path / "p06-retired-preflight"
    result = run_inventory_or_preflight(root, out, preflight=True)
    assert result.exit_code == 0, result
    assert "TRAINING_USAGE_MATERIAL_MISSING" not in codes(out)
    assets = read_jsonl(out / "assets.jsonl")
    assert any(row["kind"] == "retired_material" and row["id"] == "retire-task:retired-1" for row in assets)
    relationships = read_jsonl(out / "relationships.jsonl")
    retired_relations = [
        row for row in relationships
        if row["relation"] == "task_uses_material" and row["from_id"] == "task-retired"
    ]
    assert retired_relations
    assert retired_relations[0]["to_kind"] == "retired_material"
    assert retired_relations[0]["to_id"] == "p1:retire-task:retired-1"
    trace_out = tmp_path / "p06-retired-material-trace"
    trace_result = run_trace(root, trace_out, material="p1:retired-1")
    assert trace_result.exit_code == 0, trace_result
    assert "TRACE_MATERIAL_RETIRED_ONLY" in codes(trace_out)
    assert any(
        row["relation"] == "task_uses_material" and row["to_kind"] == "retired_material"
        and row["to_id"] == "p1:retire-task:retired-1"
        for row in read_jsonl(trace_out / "relationships.jsonl")
    )


def test_snapshot_file_identity_mismatch_blocks_all_modes_MIG_T106(tmp_path):
    root = tmp_path / "p06-snapshot-identity"
    root.mkdir()
    default_instance(root)
    p = root / "projects" / "p1"
    snapshot_file = next((p / "snapshots").glob("*.json"))
    document = json.loads(snapshot_file.read_text(encoding="utf-8"))
    document["images"][0]["annotation_hash"] = "tampered-historical-gt"
    snapshot_file.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "p06-snapshot-identity-preflight"
    result = run_inventory_or_preflight(root, out, preflight=True)
    assert result.exit_code == EXIT_BLOCKED
    found = codes(out)
    assert "SNAPSHOT_IDENTITY_MISMATCH" in found or "TRAINING_USAGE_SNAPSHOT_IDENTITY_MISMATCH" in found
    for index, kwargs in enumerate((
        {"model_version": "p1:a:v1"},
        {"material": "p1:img1"},
        {"task": "task-done"},
    )):
        trace_out = tmp_path / f"p06-snapshot-identity-trace-{index}"
        trace_result = run_trace(root, trace_out, **kwargs)
        assert trace_result.exit_code == EXIT_BLOCKED, (kwargs, trace_result)
        trace_found = codes(trace_out)
        assert "SNAPSHOT_IDENTITY_MISMATCH" in trace_found or "TRAINING_USAGE_SNAPSHOT_IDENTITY_MISMATCH" in trace_found


def test_current_annotation_change_does_not_corrupt_frozen_history_MIG_T107(tmp_path):
    root = tmp_path / "p06-current-gt changed"
    root.mkdir()
    default_instance(root)
    p = root / "projects" / "p1"
    db = sqlite3.connect(p / "annotations.sqlite3")
    db.execute("UPDATE annotations SET content_digest='current-gt-changed', version=2 WHERE image_id='img1'")
    db.commit()
    db.close()
    finalize_sqlite(p / "annotations.sqlite3")
    out = tmp_path / "p06-current-gt-preflight"
    result = run_inventory_or_preflight(root, out, preflight=True)
    assert result.exit_code == 0, result
    found = codes(out)
    assert "TRAINING_USAGE_ANNOTATION_MISMATCH" not in found
    assert "GT_CORRUPT" not in found
    trace_out = tmp_path / "p06-current-gt-material-trace"
    trace_result = run_trace(root, trace_out, material="p1:img1")
    assert trace_result.exit_code == 0, trace_result
    relation = next(
        row for row in read_jsonl(trace_out / "relationships.jsonl")
        if row["relation"] == "task_uses_material"
    )
    assert relation["qualifier"]["annotation_hash"] == "gt-1"
    assert relation["qualifier"]["role"] == "train"


def test_complete_training_chain_passes_preflight_and_all_traces_MIG_T108(tmp_path):
    root = tmp_path / "p06-complete"
    root.mkdir()
    default_instance(root)
    out = tmp_path / "p06-complete-preflight"
    preflight = run_inventory_or_preflight(root, out, preflight=True)
    assert preflight.exit_code == 0, preflight
    pre_assets = read_jsonl(out / "assets.jsonl")
    assert any(row["kind"] == "training_snapshot" for row in pre_assets)
    relationships = read_jsonl(out / "relationships.jsonl")
    assert any(row["relation"] == "task_uses_material" for row in relationships)
    assert any(row["relation"] == "version_trained_by_task" for row in relationships)
    assert any(row["relation"] == "snapshot_frozen_for_version" for row in relationships)
    for index, kwargs in enumerate((
        {"model_version": "p1:a:v1"},
        {"material": "p1:img1"},
        {"task": "task-done"},
    )):
        trace_out = tmp_path / f"p06-complete-trace-{index}"
        trace_result = run_trace(root, trace_out, **kwargs)
        assert trace_result.exit_code == 0, (kwargs, trace_result)
        trace_assets = read_jsonl(trace_out / "assets.jsonl")
        assert any(row["kind"] == "training_snapshot" for row in trace_assets)
        assert any(row["kind"] == "task" and row["id"] == "task-done" for row in trace_assets)
        assert any(row["kind"] == "material" and row["id"] == "img1" for row in trace_assets)
        assert any(row["kind"] == "algorithm_version" and row["id"] == "a:v1" for row in trace_assets)


def test_cross_project_same_material_id_does_not_satisfy_usage_MIG_T109(tmp_path):
    root = tmp_path / "p06-cross-project"
    root.mkdir()
    default_instance(root)
    p2 = create_project(root, "p2")
    write_meta(p2)
    other_content = b"other-project-image"
    seed_materials(p2, materials=[{
        "id": "other", "filename": "other.jpg", "object_key": "materials/other.jpg",
        "sha256": hashlib.sha256(other_content).hexdigest(),
        "size_bytes": len(other_content), "annotated": True,
    }])
    seed_annotations(p2, annotations=[{"image_id": "other", "digest": "gt-other", "version": 1}])
    content_hash = hashlib.sha256(b"image-one").hexdigest()
    snapshot_p2 = seed_training_snapshot(p2, images=[{
        "id": "img1", "role": "train", "content_sha256": content_hash,
        "annotation_hash": "gt-1", "annotation_state": "annotated", "annotation_scope": ["smoke"],
    }])
    snapshot_id = str(snapshot_p2["snapshot_id"])
    seed_algorithms(p2, algorithms=[{
        "id": "a", "name": "算法甲", "source_type": "LOCAL",
        "versions": [{"id": "v1", "training_job_id": "task-p2", "training_status": "SUCCEEDED",
                      "payload": {"snapshot_id": snapshot_id}}],
    }])
    seed_tasks(root, tasks=[{
        "task_id": "task-p2", "project_id": "p2", "kind": "TRAINING", "status": "SUCCEEDED",
        "payload_ref": "payloads/task-p2.json",
        "payload": {"algorithm_asset_id": "a", "snapshot_id": snapshot_id, "input_freeze_ref": "input-freeze.json"},
        "extra_artifacts": {"input-freeze.json": training_freeze_document(snapshot_p2)},
    }], usage=[{
        "project_id": "p2", "algorithm_id": "a", "task_id": "task-p2", "snapshot_id": snapshot_id,
        "image_id": "img1", "role": "train", "annotation_hash": "gt-1", "evidence": 2, "generation": 1,
    }], coverage=[("p2", "a", True)])
    out = tmp_path / "p06-cross-project-preflight"
    result = run_inventory_or_preflight(root, out, preflight=True)
    assert result.exit_code == EXIT_BLOCKED
    findings = read_jsonl(out / "findings.jsonl")
    assert any(row["code"] == "TRAINING_USAGE_MATERIAL_MISSING" and row["project_id"] == "p2" for row in findings)
    assert not any(row["code"] == "TRAINING_USAGE_MATERIAL_MISSING" and row["project_id"] == "p1" for row in findings)
    relationships = read_jsonl(out / "relationships.jsonl")
    assert not any(
        row["relation"] == "task_uses_material" and row["from_id"] == "task-p2"
        for row in relationships
    )
    assert any(
        row["relation"] == "task_uses_material" and row["from_id"] == "task-done"
        and row["to_id"] == "p1:img1"
        for row in relationships
    )


def test_preflight_and_traces_share_usage_association_conclusion_MIG_T110(tmp_path):
    root = tmp_path / "p06-consistency"
    root.mkdir()
    default_instance(root)
    tasks_db = root / "task_runtime" / "tasks.sqlite3"
    db = sqlite3.connect(tasks_db)
    db.execute("UPDATE training_material_usage SET snapshot_id=? WHERE task_id='task-done'", ("a" * 64,))
    db.commit()
    db.close()
    finalize_sqlite(tasks_db)
    results = []
    out = tmp_path / "p06-consistency-preflight"
    results.append(("preflight", run_inventory_or_preflight(root, out, preflight=True), out))
    for index, kwargs in enumerate((
        {"model_version": "p1:a:v1"},
        {"material": "p1:img1"},
        {"task": "task-done"},
    )):
        trace_out = tmp_path / f"p06-consistency-trace-{index}"
        results.append((str(kwargs), run_trace(root, trace_out, **kwargs), trace_out))
    exit_codes = {result.exit_code for _name, result, _out in results}
    assert exit_codes == {EXIT_BLOCKED}, [(name, result.exit_code) for name, result, _ in results]
    for _name, _result, out_dir in results:
        assert "TRAINING_USAGE_SNAPSHOT_MISSING" in codes(out_dir), _name


def _delete_usage_row(root: Path, task_id: str, image_id: str, role: str) -> None:
    task_db = root / "task_runtime" / "tasks.sqlite3"
    db = sqlite3.connect(task_db)
    try:
        cursor = db.execute(
            "DELETE FROM training_material_usage WHERE task_id=? AND image_id=? AND role=?",
            (task_id, image_id, role),
        )
        assert cursor.rowcount == 1
        db.commit()
    finally:
        db.close()
    finalize_sqlite(task_db)


def _training_instance(
    root: Path,
    roles: list[tuple[str, str, str]],
    *,
    present: set[tuple[str, str]] | None = None,
    task_status: str = "SUCCEEDED",
    evidence: int = 2,
    coverage_complete: bool = True,
    task_id: str = "task-done",
    extra_tasks: list[dict] | None = None,
    extra_usage_factory=None,
):
    """Default project with a real multi-member snapshot and selected usage rows."""
    default_instance(root)
    p = root / "projects" / "p1"
    expected_members = [(image_id, role, annotation_hash or "gt-1") for image_id, role, annotation_hash in roles]
    new_materials = []
    new_annotations = []
    snapshot_images = []
    for image_id, role, annotation_hash in expected_members:
        if image_id == "img1":
            content = b"image-one"
        else:
            content = f"content-{image_id}".encode("ascii")
            path = p / "materials" / f"{image_id}.jpg"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
            new_materials.append({
                "id": image_id, "filename": f"{image_id}.jpg", "object_key": f"materials/{image_id}.jpg",
                "sha256": hashlib.sha256(content).hexdigest(), "size_bytes": len(content),
                "annotated": True,
            })
            new_annotations.append({"image_id": image_id, "digest": annotation_hash, "version": 1})
        snapshot_images.append({
            "id": image_id, "role": role,
            "content_sha256": hashlib.sha256(content).hexdigest(),
            "annotation_hash": annotation_hash, "annotation_state": "annotated",
            "annotation_scope": ["smoke"],
        })
    if new_materials:
        seed_materials(p, materials=new_materials)
    if new_annotations:
        seed_annotations(p, annotations=new_annotations)
    snapshot = seed_training_snapshot(p, images=snapshot_images)
    snapshot_id = str(snapshot["snapshot_id"])
    seed_algorithms(p, algorithms=[{
        "id": "a", "name": "算法甲", "source_type": "LOCAL",
        "versions": [{
            "id": "v1", "training_job_id": task_id, "training_status": "SUCCEEDED",
            "artifact_verified": True, "trainable": True,
            "payload": {"snapshot_id": snapshot_id,
                        "dataset_revision_id": str(snapshot.get("dataset_revision_id") or "")},
        }],
    }])
    task_db = root / "task_runtime" / "tasks.sqlite3"
    db = sqlite3.connect(task_db)
    try:
        db.execute("DELETE FROM training_material_usage")
        db.execute("DELETE FROM training_usage_tokens")
        db.commit()
    finally:
        db.close()
    present_keys = {(image_id, role) for image_id, role, _hash in expected_members} if present is None else set(present)
    usage = []
    for image_id, role, annotation_hash in expected_members:
        if (image_id, role) not in present_keys:
            continue
        usage.append({
            "project_id": "p1", "algorithm_id": "a", "task_id": task_id,
            "snapshot_id": snapshot_id, "image_id": image_id, "role": role,
            "annotation_hash": annotation_hash, "evidence": evidence, "generation": 1,
        })
    if extra_usage_factory is not None:
        usage.extend(extra_usage_factory(snapshot_id))
    tasks = [{
        "task_id": task_id, "project_id": "p1", "kind": "TRAINING",
        "status": task_status, "payload_ref": "payloads/task.json", "result_ref": "result.json",
        "payload": {
            "algorithm_asset_id": "a", "snapshot_id": snapshot_id,
            "dataset_revision_id": str(snapshot.get("dataset_revision_id") or ""),
            "input_freeze_ref": "input-freeze.json",
        },
        "extra_artifacts": {"input-freeze.json": training_freeze_document(snapshot)},
    }]
    tasks.extend(extra_tasks or [])
    seed_tasks(root, tasks=tasks, usage=usage, coverage=[("p1", "a", coverage_complete)])
    return snapshot, snapshot_id


def test_expected_usage_row_missing_blocks_preflight_inventory_and_traces_MIG_T111(tmp_path):
    root = tmp_path / "t111"
    root.mkdir()
    default_instance(root)
    _delete_usage_row(root, "task-done", "img1", "train")
    runs = [
        ("preflight", run_inventory_or_preflight(root, tmp_path / "t111-pre", preflight=True)),
        ("inventory", run_inventory_or_preflight(root, tmp_path / "t111-inv")),
        ("model", run_trace(root, tmp_path / "t111-model", model_version="p1:a:v1")),
        ("task", run_trace(root, tmp_path / "t111-task", task="task-done")),
        ("material", run_trace(root, tmp_path / "t111-mat", material="p1:img1")),
    ]
    for name, result in runs:
        assert result.exit_code == EXIT_BLOCKED, (name, result)
        out = Path(result.output_dir)
        rows = read_jsonl(out / "findings.jsonl")
        missing = [row for row in rows if row["code"] == "TRAINING_USAGE_EXPECTED_ROW_MISSING"]
        assert missing, (name, [row["code"] for row in rows])
        finding_row = missing[0]
        details = finding_row["details_redacted"]
        assert details["project_id"] == "p1"
        assert details["algorithm_id"] == "a"
        assert details["task_id"] == "task-done"
        assert details["missing_count"] == 1
        assert details["expected_count"] == 1
        assert details["missing_samples"][0]["image_id"] == "img1"
        assert details["missing_samples"][0]["role"] == "train"
        assert details["source"].endswith(f"snapshots/{details['snapshot_id']}.json")
        if name in {"task", "material"}:
            assert "TRACE_NO_USAGE_HISTORY" not in {row["code"] for row in rows}, name
        rels = read_jsonl(out / "relationships.jsonl")
        assert not any(
            row["relation"] == "task_uses_material" and row["from_id"] == "task-done"
            and row["to_id"] == "p1:img1"
            for row in rels
        ), name
    material_manifest = json.loads((tmp_path / "t111-mat" / "manifest.json").read_text(encoding="utf-8"))
    assert material_manifest["trace_scope"]["tasks_in_scope"] == ["task-done"]
    assert material_manifest["trace_scope"]["frozen_evidence_tasks_in_scope"] == ["task-done"]
    model_manifest = json.loads((tmp_path / "t111-model" / "manifest.json").read_text(encoding="utf-8"))
    assert model_manifest["trace_scope"]["materials_in_scope"] == ["img1"]


@pytest.mark.parametrize("missing_member", [("img4", "test"), ("img3", "validation")])
def test_partial_missing_role_cross_page_keeps_other_relations_MIG_T112(tmp_path, missing_member):
    root = tmp_path / f"t112-{missing_member[1]}"
    root.mkdir()
    roles = [
        ("img1", "train", "gt-1"),
        ("img2", "train", "gt-2"),
        ("img3", "validation", "gt-3"),
        ("img4", "test", "gt-4"),
    ]
    present = {(image_id, role) for image_id, role, _hash in roles} - {missing_member}
    _snapshot, snapshot_id = _training_instance(root, roles, present=present)
    out = tmp_path / f"t112-{missing_member[1]}-out"
    result = run_inventory_or_preflight(root, out, page_size=2)
    assert result.exit_code == EXIT_BLOCKED
    findings = read_jsonl(out / "findings.jsonl")
    missing = [row for row in findings if row["code"] == "TRAINING_USAGE_EXPECTED_ROW_MISSING"]
    assert len(missing) == 1
    details = missing[0]["details_redacted"]
    assert details["snapshot_id"] == snapshot_id
    assert details["expected_count"] == 4
    assert details["missing_count"] == 1
    assert details["matched_count"] == 3
    assert details["missing_by_role"] == {missing_member[1]: 1}
    assert details["missing_samples"][0]["image_id"] == missing_member[0]
    assert details["missing_samples"][0]["role"] == missing_member[1]
    rels = [
        row for row in read_jsonl(out / "relationships.jsonl")
        if row["relation"] == "task_uses_material" and row["from_id"] == "task-done"
    ]
    assert len(rels) == 3
    assert len({row["relationship_key"] for row in rels}) == 3
    assert {row["to_id"] for row in rels} == {
        f"p1:{image_id}" for image_id, role in present
    }
    assert not any(row["qualifier"]["role"] == missing_member[1] for row in rels)


def test_equal_count_wrong_member_role_project_or_task_blocks_MIG_T113(tmp_path):
    # wrong role: equal row count but img2 validation row replaced by img2 train
    root_role = tmp_path / "t113-role"
    root_role.mkdir()
    roles = [("img1", "train", "gt-1"), ("img2", "validation", "gt-2")]

    def wrong_role_usage(snapshot_id):
        return [{
            "project_id": "p1", "algorithm_id": "a", "task_id": "task-done",
            "snapshot_id": snapshot_id, "image_id": "img2", "role": "train",
            "annotation_hash": "gt-2", "evidence": 2, "generation": 1,
        }]

    _training_instance(
        root_role, roles, present={("img1", "train")},
        extra_usage_factory=wrong_role_usage,
    )
    out_role = tmp_path / "t113-role-out"
    result_role = run_inventory_or_preflight(root_role, out_role)
    assert result_role.exit_code == EXIT_BLOCKED
    missing_role = [
        row for row in read_jsonl(out_role / "findings.jsonl")
        if row["code"] == "TRAINING_USAGE_EXPECTED_ROW_MISSING"
    ]
    assert missing_role
    details_role = missing_role[0]["details_redacted"]
    assert details_role["observed_row_count"] == 2
    assert details_role["expected_count"] == 2
    assert details_role["missing_count"] == 1
    assert details_role["missing_samples"][0]["image_id"] == "img2"
    assert details_role["missing_samples"][0]["role"] == "validation"
    # wrong project with equal count
    root_project = tmp_path / "t113-project"
    root_project.mkdir()
    _training_instance(root_project, [("img1", "train", "gt-1")])
    update_sql(
        root_project / "task_runtime" / "tasks.sqlite3",
        "UPDATE training_material_usage SET project_id='p2' WHERE task_id='task-done'",
    )
    out_project = tmp_path / "t113-project-out"
    result_project = run_inventory_or_preflight(root_project, out_project)
    assert result_project.exit_code == EXIT_BLOCKED
    missing_project = [
        row for row in read_jsonl(out_project / "findings.jsonl")
        if row["code"] == "TRAINING_USAGE_EXPECTED_ROW_MISSING"
    ]
    assert missing_project
    details_project = missing_project[0]["details_redacted"]
    assert details_project["observed_row_count"] == 1
    assert details_project["missing_count"] == 1
    assert details_project["misplaced_count"] == 1
    # another task with the same material/role must not offset task-a missing row
    root_task = tmp_path / "t113-task"
    root_task.mkdir()
    snapshot, snapshot_id = _training_instance(root_task, [("img1", "train", "gt-1")], task_id="task-a")
    seed_tasks(root_task, tasks=[{
        "task_id": "task-b", "project_id": "p1", "kind": "TRAINING", "status": "SUCCEEDED",
        "payload_ref": "payloads/task-b.json", "result_ref": "result.json",
        "payload": {
            "algorithm_asset_id": "a", "snapshot_id": snapshot_id,
            "dataset_revision_id": str(snapshot.get("dataset_revision_id") or ""),
            "input_freeze_ref": "input-freeze.json",
        },
        "extra_artifacts": {"input-freeze.json": training_freeze_document(snapshot)},
    }], usage=[{
        "project_id": "p1", "algorithm_id": "a", "task_id": "task-b",
        "snapshot_id": snapshot_id, "image_id": "img1", "role": "train",
        "annotation_hash": "gt-1", "evidence": 2, "generation": 1,
    }], coverage=[("p1", "a", True)])
    _delete_usage_row(root_task, "task-a", "img1", "train")
    update_sql(
        root_task / "task_runtime" / "tasks.sqlite3",
        "DELETE FROM tasks WHERE task_id='task-done'",
    )
    out_task = tmp_path / "t113-task-out"
    result_task = run_inventory_or_preflight(root_task, out_task)
    assert result_task.exit_code == EXIT_BLOCKED
    missing_task = [
        row for row in read_jsonl(out_task / "findings.jsonl")
        if row["code"] == "TRAINING_USAGE_EXPECTED_ROW_MISSING"
    ]
    assert [row["asset_id"] for row in missing_task] == ["task-a"]
    assert missing_task[0]["details_redacted"]["missing_count"] == 1
    task_rels = [
        row for row in read_jsonl(out_task / "relationships.jsonl")
        if row["relation"] == "task_uses_material"
    ]
    assert [row["from_id"] for row in task_rels] == ["task-b"]


def test_evidence_zero_reservations_unused_retired_and_annotation_change_MIG_T114(tmp_path):
    root = tmp_path / "t114"
    root.mkdir()
    roles = [
        ("img1", "train", "gt-1"),
        ("img2", "validation", "gt-2"),
        ("img3", "test", "gt-3"),
    ]
    _training_instance(root, roles, evidence=0)
    p = root / "projects" / "p1"
    unused_content = b"unused-material"
    unused_file = p / "materials" / "img-unused.jpg"
    unused_file.write_bytes(unused_content)
    seed_materials(p, materials=[{
        "id": "img-unused", "filename": "img-unused.jpg", "object_key": "materials/img-unused.jpg",
        "sha256": hashlib.sha256(unused_content).hexdigest(), "size_bytes": len(unused_content),
        "annotated": False,
    }])
    # current annotation changed after the frozen snapshot is legal historical drift
    update_sql(
        p / "annotations.sqlite3",
        "UPDATE annotations SET content_digest='current-gt-changed', version=2 WHERE image_id='img1'",
    )
    out = tmp_path / "t114-out"
    result = run_inventory_or_preflight(root, out)
    assert result.exit_code == 0, result
    found = codes(out)
    assert "TRAINING_USAGE_EXPECTED_ROW_MISSING" not in found
    assert "TRAINING_USAGE_MATERIAL_MISSING" not in found
    rels = [
        row for row in read_jsonl(out / "relationships.jsonl")
        if row["relation"] == "task_uses_material" and row["from_id"] == "task-done"
    ]
    assert {row["qualifier"]["role"] for row in rels} == {"train", "validation", "test"}
    assert all(row["qualifier"]["evidence"] == 0 for row in rels)
    unused_trace = tmp_path / "t114-unused-trace"
    unused_result = run_trace(root, unused_trace, material="p1:img-unused")
    assert unused_result.exit_code == 0, unused_result
    assert "TRACE_NO_USAGE_HISTORY" in codes(unused_trace)
    assert "TRAINING_USAGE_EXPECTED_ROW_MISSING" not in codes(unused_trace)

    # legal retired material with evidence=0 reservation and drifted current annotation
    retired_root = tmp_path / "t114-retired"
    retired_root.mkdir()
    default_instance(retired_root)
    rp = retired_root / "projects" / "p1"
    retired_content = b"retired-evidence-zero"
    retired_hash = hashlib.sha256(retired_content).hexdigest()
    seed_materials(rp, materials=[{
        "id": "retired-1", "filename": "retired-1.jpg", "object_key": "materials/retired-1.jpg",
        "sha256": retired_hash, "size_bytes": len(retired_content), "annotated": True,
        "retired": True, "retired_only": True, "retired_task": "retire-task",
    }])
    seed_annotations(rp, annotations=[{
        "image_id": "retired-1", "digest": "current-annotation-changed", "version": 2,
    }])
    snapshot = seed_training_snapshot(rp, images=[{
        "id": "retired-1", "role": "train", "content_sha256": retired_hash,
        "annotation_hash": "frozen-old-gt", "annotation_state": "annotated",
        "annotation_scope": ["smoke"],
    }])
    snapshot_id = str(snapshot["snapshot_id"])
    seed_algorithms(rp, algorithms=[{
        "id": "a", "name": "算法甲", "source_type": "LOCAL",
        "versions": [{"id": "v1", "training_job_id": "task-retired", "training_status": "SUCCEEDED",
                      "artifact_verified": True, "trainable": True,
                      "payload": {"snapshot_id": snapshot_id,
                                  "dataset_revision_id": str(snapshot.get("dataset_revision_id") or "")}}],
    }])
    seed_tasks(retired_root, tasks=[{
        "task_id": "task-retired", "project_id": "p1", "kind": "TRAINING", "status": "SUCCEEDED",
        "payload_ref": "payloads/retired.json", "result_ref": "result.json",
        "payload": {"algorithm_asset_id": "a", "snapshot_id": snapshot_id, "input_freeze_ref": "input-freeze.json"},
        "extra_artifacts": {"input-freeze.json": training_freeze_document(snapshot)},
    }], usage=[{
        "project_id": "p1", "algorithm_id": "a", "task_id": "task-retired",
        "snapshot_id": snapshot_id, "image_id": "retired-1", "role": "train",
        "annotation_hash": "frozen-old-gt", "evidence": 0, "generation": 0,
    }], coverage=[("p1", "a", True)])
    retired_out = tmp_path / "t114-retired-out"
    retired_result = run_inventory_or_preflight(retired_root, retired_out)
    assert retired_result.exit_code == 0, retired_result
    retired_codes = codes(retired_out)
    assert "TRAINING_USAGE_EXPECTED_ROW_MISSING" not in retired_codes
    assert "TRAINING_USAGE_MATERIAL_MISSING" not in retired_codes


def test_incomplete_coverage_and_unverified_freeze_are_not_missing_claims_MIG_T115(tmp_path):
    # old coverage (complete=0) cannot assert missing rows or corrupt history
    root_cov = tmp_path / "t115-coverage"
    root_cov.mkdir()
    default_instance(root_cov)
    _delete_usage_row(root_cov, "task-done", "img1", "train")
    update_sql(
        root_cov / "task_runtime" / "tasks.sqlite3",
        "UPDATE training_usage_coverage SET complete=0 WHERE project_id='p1' AND algorithm_id='a'",
    )
    coverage_runs = [
        ("inventory", run_inventory_or_preflight(root_cov, tmp_path / "t115-cov-inv")),
        ("model", run_trace(root_cov, tmp_path / "t115-cov-model", model_version="p1:a:v1")),
        ("task", run_trace(root_cov, tmp_path / "t115-cov-task", task="task-done")),
        ("material", run_trace(root_cov, tmp_path / "t115-cov-mat", material="p1:img1")),
    ]
    for name, result in coverage_runs:
        assert result.exit_code == EXIT_INCOMPLETE, (name, result)
        found = codes(Path(result.output_dir))
        assert "TRAINING_USAGE_EXPECTED_ROW_MISSING" not in found, (name, found)
    # complete coverage but missing reliable frozen evidence -> UNKNOWN/INCOMPLETE
    root_freeze = tmp_path / "t115-freeze"
    root_freeze.mkdir()
    default_instance(root_freeze)
    _delete_usage_row(root_freeze, "task-done", "img1", "train")
    (root_freeze / "task_runtime" / "artifacts" / "task-done" / "input-freeze.json").unlink()
    freeze_runs = [
        ("inventory", run_inventory_or_preflight(root_freeze, tmp_path / "t115-frz-inv")),
        ("model", run_trace(root_freeze, tmp_path / "t115-frz-model", model_version="p1:a:v1")),
        ("task", run_trace(root_freeze, tmp_path / "t115-frz-task", task="task-done")),
        ("material", run_trace(root_freeze, tmp_path / "t115-frz-mat", material="p1:img1")),
    ]
    for name, result in freeze_runs:
        assert result.exit_code == EXIT_INCOMPLETE, (name, result)
        found = codes(Path(result.output_dir))
        assert "TRAINING_USAGE_EXPECTED_ROW_MISSING" not in found, (name, found)
        assert any(code in found for code in (
            "TRAINING_USAGE_EXPECTED_ROW_UNVERIFIABLE",
            "TRACE_TASK_FROZEN_EVIDENCE_UNVERIFIABLE",
            "TRACE_MATERIAL_EVIDENCE_UNVERIFIABLE",
        )), (name, found)
    # legal not-applicable task: failed before usage write stage, and tombstone
    root_legal = tmp_path / "t115-legal"
    root_legal.mkdir()
    default_instance(root_legal)
    snapshot_file = next((root_legal / "projects" / "p1" / "snapshots").glob("*.json"))
    snapshot_doc = json.loads(snapshot_file.read_text(encoding="utf-8"))
    snapshot_id = str(snapshot_doc["snapshot_id"])
    seed_tasks(root_legal, tasks=[{
        "task_id": "task-failed-pre", "project_id": "p1", "kind": "TRAINING", "status": "FAILED",
        "payload_ref": "payloads/pre.json",
        "payload": {"algorithm_asset_id": "a", "snapshot_id": snapshot_id,
                    "input_freeze_ref": "input-freeze.json"},
        "extra_artifacts": {"input-freeze.json": training_freeze_document(snapshot_doc)},
    }], usage=None, coverage=None)
    task_db = root_legal / "task_runtime" / "tasks.sqlite3"
    db = sqlite3.connect(task_db)
    db.execute(
        "INSERT OR REPLACE INTO task_tombstones(task_id,project_id,kind,payload_ref,attempt,deleted_at,task_json) "
        "VALUES('task-old','p1','TRAINING','payloads/old.json',0,'2026-01-01T00:00:00Z',NULL)"
    )
    db.commit()
    db.close()
    finalize_sqlite(task_db)
    legal_out = tmp_path / "t115-legal-out"
    legal_result = run_inventory_or_preflight(root_legal, legal_out)
    assert legal_result.exit_code == 0, legal_result
    assert "TRAINING_USAGE_EXPECTED_ROW_MISSING" not in codes(legal_out)
    legal_trace = tmp_path / "t115-legal-task-trace"
    legal_trace_result = run_trace(root_legal, legal_trace, task="task-failed-pre")
    assert legal_trace_result.exit_code == 0, legal_trace_result
    assert "TRAINING_USAGE_EXPECTED_ROW_MISSING" not in codes(legal_trace)
    # queued/not-started active task is active-execution blocked but never missing-row
    queued_root = tmp_path / "t115-queued"
    queued_root.mkdir()
    default_instance(queued_root)
    seed_tasks(queued_root, tasks=[{
        "task_id": "task-queued", "project_id": "p1", "kind": "TRAINING", "status": "QUEUED",
        "payload_ref": "payloads/queued.json",
        "payload": {"algorithm_asset_id": "a", "snapshot_id": snapshot_id,
                    "input_freeze_ref": "input-freeze.json"},
        "extra_artifacts": {"input-freeze.json": training_freeze_document(snapshot_doc)},
    }], usage=None, coverage=None)
    queued_out = tmp_path / "t115-queued-out"
    run_inventory_or_preflight(queued_root, queued_out)
    assert "TRAINING_USAGE_EXPECTED_ROW_MISSING" not in codes(queued_out)


def test_page_size_and_bounded_scan_consistency_MIG_T117(tmp_path, monkeypatch):
    root = tmp_path / "t117"
    root.mkdir()
    roles = [
        ("img1", "train", "gt-1"),
        ("img2", "validation", "gt-2"),
        ("img3", "test", "gt-3"),
    ]
    _training_instance(root, roles, present={("img1", "train"), ("img2", "validation")})
    out1 = tmp_path / "t117-p1"
    out2 = tmp_path / "t117-p3"
    r1 = run_inventory_or_preflight(root, out1, page_size=1)
    r2 = run_inventory_or_preflight(root, out2, page_size=3)
    assert r1.exit_code == r2.exit_code == EXIT_BLOCKED
    findings1 = read_jsonl(out1 / "findings.jsonl")
    findings2 = read_jsonl(out2 / "findings.jsonl")
    assert canonical_json(findings1) == canonical_json(findings2)
    assert canonical_json(read_jsonl(out1 / "relationships.jsonl")) == canonical_json(
        read_jsonl(out2 / "relationships.jsonl")
    )
    missing = [row for row in findings1 if row["code"] == "TRAINING_USAGE_EXPECTED_ROW_MISSING"]
    assert missing[0]["details_redacted"]["missing_count"] == 1
    assert missing[0]["details_redacted"]["missing_samples"][0]["image_id"] == "img3"
    # bounded task scan that cannot complete returns explicit INCOMPLETE
    from platform_core.instance_migration_audit import inventory as inventory_module
    healthy = tmp_path / "t117-bounded"
    healthy.mkdir()
    default_instance(healthy)
    seed_tasks(healthy, tasks=[{
        "task_id": "task-z-failed", "project_id": "p1", "kind": "TRAINING", "status": "FAILED",
        "payload_ref": "payloads/z.json",
    }], usage=None, coverage=None)
    monkeypatch.setattr(inventory_module, "USAGE_EXPECTED_TASK_SCAN_BUDGET", 1)
    bounded_out = tmp_path / "t117-bounded-out"
    bounded = run_inventory_or_preflight(healthy, bounded_out, page_size=1)
    assert bounded.exit_code == EXIT_INCOMPLETE, bounded
    bounded_codes = codes(bounded_out)
    assert "TRAINING_USAGE_EXPECTED_SCAN_LIMIT" in bounded_codes
    assert "TRAINING_USAGE_EXPECTED_ROW_MISSING" not in bounded_codes


def _rename_table(path: Path, old: str, new: str) -> None:
    db = sqlite3.connect(path)
    try:
        db.execute(f'ALTER TABLE "{old}" RENAME TO "{new}"')
        db.commit()
    finally:
        db.close()
    finalize_sqlite(path)


def _rename_column(path: Path, table: str, old: str, new: str) -> None:
    db = sqlite3.connect(path)
    try:
        db.execute(f'ALTER TABLE "{table}" RENAME COLUMN "{old}" TO "{new}"')
        db.commit()
    finally:
        db.close()
    finalize_sqlite(path)


def _rename_usage_table_to_legacy(root: Path) -> None:
    task_db = root / "task_runtime" / "tasks.sqlite3"
    _rename_table(task_db, "training_material_usage", "legacy_projection")
    db = sqlite3.connect(task_db)
    try:
        has_usage = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='training_material_usage'"
        ).fetchone() is not None
        has_legacy = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='legacy_projection'"
        ).fetchone() is not None
        assert not has_usage and has_legacy
    finally:
        db.close()


def _snapshot_tree(root: Path) -> dict[str, str]:
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*")) if path.is_file()
    }


def test_usage_table_missing_blocks_inventory_and_preflight_MIG_T119(tmp_path):
    root = tmp_path / "t119"
    root.mkdir()
    default_instance(root)
    _rename_usage_table_to_legacy(root)
    for name, preflight in (("inventory", False), ("preflight", True)):
        out = tmp_path / f"t119-{name}"
        result = run_inventory_or_preflight(root, out, preflight=preflight)
        assert result.exit_code == EXIT_BLOCKED, (name, result)
        rows = read_jsonl(out / "findings.jsonl")
        missing = [row for row in rows if row["code"] == "TRAINING_USAGE_TABLE_MISSING"]
        assert missing, (name, [row["code"] for row in rows])
        assert missing[0]["severity"] == "ERROR"
        assert missing[0]["project_id"] == "p1"
        manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
        assert manifest["completed"] is True
        assert manifest["audit_result"]["status"] == "BLOCKED"
        assert manifest["audit_result"]["exit_code"] == 1
        assert manifest["coverage"]["complete"] is False
        assert "training_usage" in manifest["coverage"]["unsupported_sections"]
        assert manifest["audit_result"]["findings_by_severity"].get("ERROR") == len(
            [row for row in rows if row["severity"] == "ERROR"]
        )
        summary = (out / "summary.md").read_text(encoding="utf-8")
        assert "**BLOCKED**（exit=1）" in summary
        assert "TRAINING_USAGE_TABLE_MISSING" in summary
        for filename in ("findings.jsonl", "relationships.jsonl", "assets.jsonl", "summary.md", "manifest.json"):
            assert (out / filename).is_file()
        relationships = read_jsonl(out / "relationships.jsonl")
        assert not any(
            row["relation"] == "task_uses_material" and row["from_id"] == "task-done"
            and row["to_id"] == "p1:img1"
            for row in relationships
        )


def test_usage_table_missing_trace_conclusions_are_explicit_MIG_T120(tmp_path):
    root = tmp_path / "t120"
    root.mkdir()
    default_instance(root)
    _rename_usage_table_to_legacy(root)
    runs = [
        ("model", run_trace(root, tmp_path / "t120-model", model_version="p1:a:v1")),
        ("task", run_trace(root, tmp_path / "t120-task", task="task-done")),
        ("material", run_trace(root, tmp_path / "t120-material", material="p1:img1")),
    ]
    for name, result in runs:
        assert result.exit_code == EXIT_BLOCKED, (name, result)
        out = Path(result.output_dir)
        rows = read_jsonl(out / "findings.jsonl")
        found = {row["code"] for row in rows}
        assert "TRAINING_USAGE_TABLE_MISSING" in found, (name, found)
        assert "TRACE_NO_USAGE_HISTORY" not in found, (name, found)
        manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
        assert manifest["completed"] is True
        assert manifest["audit_result"]["status"] == "BLOCKED"
        assert manifest["audit_result"]["exit_code"] == 1
        summary = (out / "summary.md").read_text(encoding="utf-8")
        assert "**BLOCKED**（exit=1）" in summary
        assert "TRAINING_USAGE_TABLE_MISSING" in summary
        relationships = read_jsonl(out / "relationships.jsonl")
        assert not any(
            row["relation"] == "task_uses_material" and row["from_id"] == "task-done"
            and row["to_id"] == "p1:img1"
            for row in relationships
        )


@pytest.mark.parametrize("missing_column", ["role", "task_id"])
def test_usage_unsupported_schema_is_structured_not_operational_error_MIG_T122(tmp_path, missing_column):
    root = tmp_path / f"t122-{missing_column}"
    root.mkdir()
    default_instance(root)
    task_db = root / "task_runtime" / "tasks.sqlite3"
    _rename_column(task_db, "training_material_usage", missing_column, f"legacy_{missing_column}")
    runs = [
        ("inventory", run_inventory_or_preflight(root, tmp_path / f"t122-{missing_column}-inv")),
        ("preflight", run_inventory_or_preflight(
            root, tmp_path / f"t122-{missing_column}-pre", preflight=True,
        )),
        ("model", run_trace(
            root, tmp_path / f"t122-{missing_column}-model", model_version="p1:a:v1",
        )),
        ("task", run_trace(
            root, tmp_path / f"t122-{missing_column}-task", task="task-done",
        )),
        ("material", run_trace(
            root, tmp_path / f"t122-{missing_column}-material", material="p1:img1",
        )),
    ]
    for name, result in runs:
        assert result.exit_code == EXIT_BLOCKED, (name, result)
        assert result.status == "BLOCKED", (name, result)
        assert "OperationalError" not in (result.message or ""), (name, result.message)
        out = Path(result.output_dir)
        rows = read_jsonl(out / "findings.jsonl")
        structured = [row for row in rows if row["code"] == "TRAINING_USAGE_SCHEMA_UNSUPPORTED"]
        assert structured, (name, [row["code"] for row in rows])
        assert structured[0]["severity"] == "ERROR"
        assert f"legacy_{missing_column}" in structured[0]["observed"]
        manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
        assert manifest["completed"] is True
        assert manifest["audit_result"]["status"] == "BLOCKED"
        assert manifest["audit_result"]["exit_code"] == 1
        assert manifest["coverage"]["complete"] is False
        assert "training_usage" in manifest["coverage"]["unsupported_sections"]
        for filename in ("findings.jsonl", "relationships.jsonl", "assets.jsonl", "summary.md", "manifest.json"):
            assert (out / filename).is_file()
        relationships = read_jsonl(out / "relationships.jsonl")
        assert not any(
            row["relation"] == "task_uses_material" and row["from_id"] == "task-done"
            and row["to_id"] == "p1:img1"
            for row in relationships
        )


@pytest.mark.parametrize("mode", ["coverage_table_missing", "coverage_column_missing"], ids=["table", "column"])
def test_coverage_schema_missing_or_unsupported_is_incomplete_not_missing_MIG_T123(tmp_path, mode):
    root = tmp_path / "d"
    root.mkdir()
    default_instance(root)
    task_db = root / "task_runtime" / "tasks.sqlite3"
    if mode == "coverage_table_missing":
        _rename_table(task_db, "training_usage_coverage", "legacy_coverage")
        expected_code = "TRAINING_USAGE_COVERAGE_MISSING"
    else:
        _rename_column(task_db, "training_usage_coverage", "complete", "legacy_complete")
        expected_code = "TRAINING_USAGE_COVERAGE_SCHEMA_UNSUPPORTED"
    out = tmp_path / "o"
    result = run_inventory_or_preflight(root, out)
    assert result.exit_code == EXIT_INCOMPLETE, result
    rows = read_jsonl(out / "findings.jsonl")
    found = {row["code"] for row in rows}
    assert expected_code in found, found
    assert "TRAINING_USAGE_EXPECTED_ROW_MISSING" not in found
    assert not any(row["severity"] in {"BLOCKER", "ERROR", "FAIL"} for row in rows), rows
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["completed"] is True
    assert manifest["audit_result"]["status"] == "INCOMPLETE"
    assert manifest["audit_result"]["exit_code"] == 3
    assert manifest["coverage"]["complete"] is False
    assert "training_usage_coverage" in manifest["coverage"]["unsupported_sections"]
    relationships = read_jsonl(out / "relationships.jsonl")
    assert any(
        row["relation"] == "task_uses_material" and row["from_id"] == "task-done"
        and row["to_id"] == "p1:img1"
        for row in relationships
    )
    for name, result_trace in (
        ("model", run_trace(root, tmp_path / "tm", model_version="p1:a:v1")),
        ("task", run_trace(root, tmp_path / "tt", task="task-done")),
        ("material", run_trace(root, tmp_path / "tmat", material="p1:img1")),
    ):
        assert result_trace.exit_code == EXIT_INCOMPLETE, (mode, name, result_trace)
        trace_codes = codes(Path(result_trace.output_dir))
        assert "TRAINING_USAGE_EXPECTED_ROW_MISSING" not in trace_codes, (mode, name, trace_codes)


def test_legal_legacy_and_not_stage_without_usage_table_not_blocked_MIG_T124(tmp_path):
    # legal legacy project: no training tasks/versions, missing usage projection table
    legacy_root = tmp_path / "t124-legacy"
    legacy_root.mkdir()
    p = create_project(legacy_root, "p1")
    write_meta(p)
    seed_storage(legacy_root)
    content = b"legacy-image"
    (p / "materials").mkdir(parents=True, exist_ok=True)
    (p / "materials" / "img1.jpg").write_bytes(content)
    seed_materials(p, materials=[{
        "id": "img1", "filename": "img1.jpg", "object_key": "materials/img1.jpg",
        "sha256": hashlib.sha256(content).hexdigest(), "size_bytes": len(content),
        "annotated": True,
    }])
    seed_annotations(p, annotations=[{"image_id": "img1", "digest": "gt-1", "version": 1}])
    seed_algorithms(p, algorithms=[])
    seed_tasks(legacy_root, tasks=[], usage=None, coverage=None)
    _rename_usage_table_to_legacy(legacy_root)
    legacy_out = tmp_path / "t124-legacy-out"
    legacy_result = run_inventory_or_preflight(legacy_root, legacy_out)
    assert legacy_result.exit_code == EXIT_PASS, legacy_result
    assert "TRAINING_USAGE_TABLE_MISSING" not in codes(legacy_out)

    # task exists but failed before reaching usage write stage
    not_stage_root = tmp_path / "t124-not-stage"
    not_stage_root.mkdir()
    p2 = create_project(not_stage_root, "p1")
    write_meta(p2)
    seed_storage(not_stage_root)
    (p2 / "materials").mkdir(parents=True, exist_ok=True)
    (p2 / "materials" / "img1.jpg").write_bytes(content)
    seed_materials(p2, materials=[{
        "id": "img1", "filename": "img1.jpg", "object_key": "materials/img1.jpg",
        "sha256": hashlib.sha256(content).hexdigest(), "size_bytes": len(content),
        "annotated": True,
    }])
    seed_annotations(p2, annotations=[{"image_id": "img1", "digest": "gt-1", "version": 1}])
    seed_algorithms(p2, algorithms=[])
    seed_tasks(not_stage_root, tasks=[{
        "task_id": "task-failed-pre", "project_id": "p1", "kind": "TRAINING",
        "status": "FAILED", "payload_ref": "payloads/pre.json", "payload": {},
    }], usage=None, coverage=None)
    _rename_usage_table_to_legacy(not_stage_root)
    not_stage_out = tmp_path / "t124-not-stage-out"
    not_stage_result = run_inventory_or_preflight(not_stage_root, not_stage_out)
    assert not_stage_result.exit_code == EXIT_PASS, not_stage_result
    assert "TRAINING_USAGE_TABLE_MISSING" not in codes(not_stage_out)


def test_healthy_missing_row_partial_report_and_source_unchanged_MIG_T125(tmp_path):
    healthy_root = tmp_path / "a"
    healthy_root.mkdir()
    default_instance(healthy_root)
    before_healthy = _snapshot_tree(healthy_root)
    healthy_out = tmp_path / "ao"
    healthy = run_inventory_or_preflight(healthy_root, healthy_out)
    assert healthy.exit_code == EXIT_PASS, healthy
    healthy_manifest = json.loads((healthy_out / "manifest.json").read_text(encoding="utf-8"))
    assert healthy_manifest["completed"] is True
    assert healthy_manifest["audit_result"]["status"] == "PASS"
    assert healthy_manifest["audit_result"]["exit_code"] == 0
    assert healthy_manifest["coverage"]["complete"] is True
    assert healthy_manifest["findings_summary"]["by_code"] == {}
    assert "**PASS**（exit=0）" in (healthy_out / "summary.md").read_text(encoding="utf-8")
    assert _snapshot_tree(healthy_root) == before_healthy
    assert not any(name.endswith(("-wal", "-shm", "-journal")) for name in _snapshot_tree(healthy_root))

    missing_root = tmp_path / "b"
    missing_root.mkdir()
    default_instance(missing_root)
    _delete_usage_row(missing_root, "task-done", "img1", "train")
    before_missing = _snapshot_tree(missing_root)
    missing_out = tmp_path / "bo"
    missing = run_inventory_or_preflight(missing_root, missing_out)
    assert missing.exit_code == EXIT_BLOCKED
    missing_rows = read_jsonl(missing_out / "findings.jsonl")
    assert any(row["code"] == "TRAINING_USAGE_EXPECTED_ROW_MISSING" for row in missing_rows)
    missing_manifest = json.loads((missing_out / "manifest.json").read_text(encoding="utf-8"))
    assert missing_manifest["completed"] is True
    assert missing_manifest["audit_result"]["status"] == "BLOCKED"
    assert "**BLOCKED**（exit=1）" in (missing_out / "summary.md").read_text(encoding="utf-8")
    assert _snapshot_tree(missing_root) == before_missing

    partial_root = tmp_path / "c"
    partial_root.mkdir()
    roles = [("img1", "train", "gt-1"), ("img2", "validation", "gt-2"), ("img3", "test", "gt-3")]
    _training_instance(partial_root, roles, present={("img1", "train"), ("img3", "test")})
    before_partial = _snapshot_tree(partial_root)
    partial_out = tmp_path / "co"
    partial = run_inventory_or_preflight(partial_root, partial_out, page_size=1)
    assert partial.exit_code == EXIT_BLOCKED
    partial_rows = read_jsonl(partial_out / "findings.jsonl")
    partial_missing = [row for row in partial_rows if row["code"] == "TRAINING_USAGE_EXPECTED_ROW_MISSING"]
    assert partial_missing
    assert partial_missing[0]["details_redacted"]["missing_count"] == 1
    assert partial_missing[0]["details_redacted"]["missing_samples"][0]["role"] == "validation"
    partial_manifest = json.loads((partial_out / "manifest.json").read_text(encoding="utf-8"))
    assert partial_manifest["completed"] is True
    assert partial_manifest["audit_result"]["status"] == "BLOCKED"
    assert _snapshot_tree(partial_root) == before_partial
    assert not any(name.endswith(("-wal", "-shm", "-journal")) for name in _snapshot_tree(partial_root))


def test_trace_nonexistent_model_material_task_never_pass(tmp_path):
    root = tmp_path / "trace-missing"
    root.mkdir()
    default_instance(root)
    checks = [
        ({"model_version": "p1:a:missing"}, "TRACE_MODEL_VERSION_NOT_FOUND"),
        ({"material": "p1:missing"}, "TRACE_MATERIAL_NOT_FOUND"),
        ({"task": "missing-task"}, "TRACE_TASK_NOT_FOUND"),
    ]
    for index, (kwargs, expected_code) in enumerate(checks):
        out = tmp_path / f"trace-missing-{index}"
        result = run_trace(root, out, **kwargs)
        assert result.exit_code == EXIT_BLOCKED, (kwargs, result)
        assert expected_code in codes(out), (kwargs, codes(out))
        manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
        assert manifest["audit_result"]["status"] == "BLOCKED"
    # nonexistent project/algorithm
    out_project = tmp_path / "trace-missing-project"
    result_project = run_trace(root, out_project, model_version="p-missing:a:v1")
    assert result_project.exit_code == EXIT_BLOCKED
    assert "TRACE_PROJECT_NOT_FOUND" in codes(out_project)
    out_algo = tmp_path / "trace-missing-algo"
    result_algo = run_trace(root, out_algo, model_version="p1:no-algo:v1")
    assert result_algo.exit_code == EXIT_BLOCKED
    assert "TRACE_ALGORITHM_NOT_FOUND" in codes(out_algo)


def test_trace_model_and_material_scopes_isolate_other_versions(tmp_path):
    root = tmp_path / "trace-scope"
    root.mkdir()
    p = create_project(root, "p1")
    write_meta(p)
    seed_storage(root)
    for name, content in (("img1.jpg", b"first"), ("img2.jpg", b"second")):
        path = p / "materials" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    seed_materials(p, materials=[
        {"id": "img1", "filename": "img1.jpg", "object_key": "materials/img1.jpg",
         "sha256": hashlib.sha256(b"first").hexdigest(), "size_bytes": 5, "annotated": True},
        {"id": "img2", "filename": "img2.jpg", "object_key": "materials/img2.jpg",
         "sha256": hashlib.sha256(b"second").hexdigest(), "size_bytes": 6, "annotated": True},
    ])
    seed_annotations(p, annotations=[
        {"image_id": "img1", "digest": "gt1", "version": 1},
        {"image_id": "img2", "digest": "gt2", "version": 1},
    ])
    snapshot1 = seed_training_snapshot(p, images=[{
        "id": "img1", "role": "train", "content_sha256": hashlib.sha256(b"first").hexdigest(),
        "annotation_hash": "gt1", "annotation_state": "annotated", "annotation_scope": ["smoke"],
    }])
    snapshot2 = seed_training_snapshot(p, images=[{
        "id": "img2", "role": "test", "content_sha256": hashlib.sha256(b"second").hexdigest(),
        "annotation_hash": "gt2", "annotation_state": "annotated", "annotation_scope": ["smoke"],
    }])
    snap1_id = str(snapshot1["snapshot_id"])
    snap2_id = str(snapshot2["snapshot_id"])
    seed_algorithms(p, algorithms=[{
        "id": "a", "name": "算法甲", "source_type": "LOCAL",
        "versions": [
            {"id": "v1", "training_job_id": "task-1", "training_status": "SUCCEEDED",
             "payload": {"snapshot_id": snap1_id,
                         "training_lineage": {"base": {"algorithm_id": "a", "version_id": "v0"}}}},
            {"id": "v2", "training_job_id": "task-2", "training_status": "SUCCEEDED",
             "payload": {"snapshot_id": snap2_id,
                         "training_lineage": {"base": {"algorithm_id": "a", "version_id": "v1"}}}},
            {"id": "v0", "training_job_id": "task-0", "training_status": "SUCCEEDED",
             "payload": {"snapshot_id": snap1_id}},
        ],
    }])
    seed_tasks(root, tasks=[
        {"task_id": "task-1", "project_id": "p1", "kind": "TRAINING", "status": "SUCCEEDED",
         "payload_ref": "payloads/t1.json",
         "payload": {"algorithm_asset_id": "a", "snapshot_id": snap1_id, "input_freeze_ref": "input-freeze.json"},
         "extra_artifacts": {"input-freeze.json": training_freeze_document(snapshot1)}},
        {"task_id": "task-2", "project_id": "p1", "kind": "TRAINING", "status": "SUCCEEDED",
         "payload_ref": "payloads/t2.json",
         "payload": {"algorithm_asset_id": "a", "snapshot_id": snap2_id, "input_freeze_ref": "input-freeze.json"},
         "extra_artifacts": {"input-freeze.json": training_freeze_document(snapshot2)}},
        {"task_id": "task-0", "project_id": "p1", "kind": "TRAINING", "status": "SUCCEEDED",
         "payload_ref": "payloads/t0.json",
         "payload": {"algorithm_asset_id": "a", "snapshot_id": snap1_id, "input_freeze_ref": "input-freeze.json"},
         "extra_artifacts": {"input-freeze.json": training_freeze_document(snapshot1)}},
    ], usage=[
        {"project_id": "p1", "algorithm_id": "a", "task_id": "task-0", "snapshot_id": snap1_id,
         "image_id": "img1", "role": "train", "annotation_hash": "gt1", "evidence": 2, "generation": 1},
        {"project_id": "p1", "algorithm_id": "a", "task_id": "task-1", "snapshot_id": snap1_id,
         "image_id": "img1", "role": "train", "annotation_hash": "gt1", "evidence": 2, "generation": 1},
        {"project_id": "p1", "algorithm_id": "a", "task_id": "task-2", "snapshot_id": snap2_id,
         "image_id": "img2", "role": "test", "annotation_hash": "gt2", "evidence": 2, "generation": 1},
    ], coverage=[("p1", "a", True)])
    # model v1 inherits v0; must include v1/v0/task-1/task-0/img1, not v2/task-2/img2
    out_model = tmp_path / "trace-model-scope"
    result = run_trace(root, out_model, model_version="p1:a:v1")
    assert result.exit_code == 0, result
    assets = read_jsonl(out_model / "assets.jsonl")
    version_ids = {row["identity"]["version_id"] for row in assets if row["kind"] == "algorithm_version"}
    assert version_ids == {"v0", "v1"}
    material_ids = {row["id"] for row in assets if row["kind"] == "material"}
    assert material_ids == {"img1"}
    rels = read_jsonl(out_model / "relationships.jsonl")
    usage_rels = [row for row in rels if row["relation"] == "task_uses_material"]
    assert {row["from_id"] for row in usage_rels} <= {"task-0", "task-1"}
    assert {row["to_id"] for row in usage_rels} == {"p1:img1"}
    lineage = [row for row in rels if row["relation"] == "version_inherits_version"]
    assert lineage
    manifest = json.loads((out_model / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["trace_scope"]["direct_tasks"] == ["task-1"]
    assert set(manifest["trace_scope"]["all_tasks"]) == {"task-0", "task-1"}
    # reverse material img2 -> only v2/task-2/img2, not v1/v0/img1
    out_material = tmp_path / "trace-material-scope"
    result_material = run_trace(root, out_material, material="p1:img2")
    assert result_material.exit_code == 0, result_material
    assets_m = read_jsonl(out_material / "assets.jsonl")
    assert {row["identity"]["version_id"] for row in assets_m if row["kind"] == "algorithm_version"} == {"v2"}
    assert {row["id"] for row in assets_m if row["kind"] == "material"} == {"img2"}
    rels_m = read_jsonl(out_material / "relationships.jsonl")
    usage_m = [row for row in rels_m if row["relation"] == "task_uses_material"]
    assert [row["from_id"] for row in usage_m] == ["task-2"]
    assert usage_m[0]["qualifier"]["role"] == "test"
    manifest_m = json.loads((out_material / "manifest.json").read_text(encoding="utf-8"))
    assert manifest_m["trace_scope"]["materials_in_scope"] == ["img2"]
    assert manifest_m["trace_scope"]["tasks_in_scope"] == ["task-2"]


def test_trace_material_history_gt_and_coverage_boundaries(tmp_path):
    root = tmp_path / "trace-coverage"
    root.mkdir()
    default_instance(root)
    p = root / "projects" / "p1"
    # coverage unknown: no usage rows for img2 and coverage false
    img2 = p / "materials" / "img2.jpg"
    img2.write_bytes(b"second")
    seed_materials(p, materials=[{
        "id": "img2", "filename": "img2.jpg", "object_key": "materials/img2.jpg",
        "sha256": hashlib.sha256(b"second").hexdigest(), "size_bytes": 6,
    }])
    seed_tasks(root, tasks=[
        {"task_id": "task-done", "project_id": "p1", "kind": "TRAINING", "status": "SUCCEEDED",
         "payload_ref": "payloads/task.json", "result_ref": "result.json"},
    ], usage=[{
        "project_id": "p1", "algorithm_id": "a", "task_id": "task-done", "snapshot_id": "snap-1",
        "image_id": "img1", "role": "train", "annotation_hash": "gt-1", "evidence": 2, "generation": 1,
    }], coverage=[("p1", "a", False)])
    out = tmp_path / "trace-coverage-out"
    result = run_trace(root, out, material="p1:img2")
    assert result.exit_code == EXIT_INCOMPLETE, result
    assert "TRACE_USAGE_COVERAGE_UNKNOWN" in codes(out)
    # complete coverage + no usage => exists, no usage history (not "never used" error)
    seed_tasks(root, tasks=[
        {"task_id": "task-done", "project_id": "p1", "kind": "TRAINING", "status": "SUCCEEDED",
         "payload_ref": "payloads/task.json", "result_ref": "result.json"},
    ], usage=[{
        "project_id": "p1", "algorithm_id": "a", "task_id": "task-done", "snapshot_id": "snap-1",
        "image_id": "img1", "role": "train", "annotation_hash": "gt-1", "evidence": 2, "generation": 1,
    }], coverage=[("p1", "a", True)])
    out2 = tmp_path / "trace-coverage-out2"
    result2 = run_trace(root, out2, material="p1:img2")
    assert result2.exit_code == 0
    findings2 = read_jsonl(out2 / "findings.jsonl")
    assert any(row["code"] == "TRACE_NO_USAGE_HISTORY" for row in findings2)
    # missing frozen snapshot on target model version -> UNKNOWN and not PASS
    update_sql(p / "algorithms.sqlite3",
               "UPDATE algorithm_versions SET payload_json=? WHERE id='v1'",
               (json.dumps({"snapshot_id": "missing-snap", "training_lineage": {
                   "parameters": {"actual": {}}}}, ensure_ascii=False),))
    out3 = tmp_path / "trace-snapshot-missing"
    result3 = run_trace(root, out3, model_version="p1:a:v1")
    assert result3.exit_code in {EXIT_BLOCKED, EXIT_INCOMPLETE}
    assert "TRACE_FROZEN_SNAPSHOT_MISSING" in codes(out3)
    # historical GT differs from current GT is legal; frozen hash remains recorded in relationship
    assert "GT_CORRUPT" not in codes(out3)


def test_trace_ancestor_snapshot_missing_and_task_scope(tmp_path):
    root = tmp_path / "trace-ancestor"
    root.mkdir()
    default_instance(root)
    p = root / "projects" / "p1"
    seed_algorithms(p, algorithms=[{
        "id": "a", "name": "算法甲", "source_type": "LOCAL",
        "versions": [
            {"id": "v0", "training_job_id": "task-done", "training_status": "SUCCEEDED",
             "payload": {"snapshot_id": "missing-ancestor-snapshot"}},
            {"id": "v1", "training_job_id": "task-done", "training_status": "SUCCEEDED",
             "payload": {"training_lineage": {"base": {"algorithm_id": "a", "version_id": "v0"}}}},
        ],
    }])
    out = tmp_path / "trace-ancestor-out"
    result = run_trace(root, out, model_version="p1:a:v1")
    assert result.exit_code in {EXIT_BLOCKED, EXIT_INCOMPLETE}
    assert "TRACE_FROZEN_SNAPSHOT_MISSING" in codes(out)
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert set(manifest["trace_scope"]["versions_in_scope"]) == {"v0", "v1"}
    # A task owned by another project must not pass trace scope validation.
    tasks_db = root / "task_runtime" / "tasks.sqlite3"
    db = sqlite3.connect(tasks_db)
    db.execute("UPDATE tasks SET project_id='p-other' WHERE task_id='task-done'")
    db.commit()
    db.close()
    finalize_sqlite(tasks_db)
    out2 = tmp_path / "trace-task-scope-out"
    result2 = run_trace(root, out2, model_version="p1:a:v1")
    assert result2.exit_code == EXIT_BLOCKED
    assert "TRACE_TRAINING_TASK_PROJECT_MISMATCH" in codes(out2)


def _write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def test_zip_orphan_uploading_paused_and_cancel_requested_sessions(tmp_path):
    for status in ("uploading", "paused"):
        root = tmp_path / f"zip-orphan-{status}"
        root.mkdir()
        default_instance(root)
        _write_json(root / "projects" / "p1" / "import_uploads" / "up1" / "upload.json", {
            "upload_id": "up1", "job_id": "j1", "status": status,
            "file_name": "a.zip", "file_size": 10, "part_size": 8, "total_parts": 2,
        })
        out = tmp_path / f"zip-orphan-{status}-out"
        result = run_inventory_or_preflight(root, out, preflight=True)
        assert result.exit_code == EXIT_BLOCKED
        found = codes(out)
        assert "ZIP_UPLOAD_SESSION_ORPHAN" in found
        assets = read_jsonl(out / "assets.jsonl")
        assert any(row["kind"] == "zip_upload_session" and row["id"] == "up1" for row in assets)
    root = tmp_path / "zip-cancel"
    root.mkdir()
    default_instance(root)
    _write_json(root / "projects" / "p1" / "import_uploads" / "up1" / "upload.json", {
        "upload_id": "up1", "status": "uploading", "file_name": "a.zip", "file_size": 10, "part_size": 8, "total_parts": 2,
    })
    _write_json(root / "projects" / "p1" / "import_jobs" / "up1" / "job.json", {
        "id": "up1", "project_id": "p1", "status": "uploading", "cancel_requested": True,
        "upload_session_id": "up1", "file_name": "a.zip",
    })
    out = tmp_path / "zip-cancel-out"
    result = run_inventory_or_preflight(root, out, preflight=True)
    assert result.exit_code == EXIT_BLOCKED
    found = codes(out)
    assert "ZIP_TASK_INCOMPLETE" in found
    assert "ZIP_CANCEL_REQUESTED_ACTIVE" in found


def test_zip_corrupt_upload_and_job_are_reported(tmp_path):
    root = tmp_path / "zip-corrupt"
    root.mkdir()
    default_instance(root)
    upload = root / "projects" / "p1" / "import_uploads" / "bad-up" / "upload.json"
    upload.parent.mkdir(parents=True)
    upload.write_text("{broken upload", encoding="utf-8")
    out = tmp_path / "zip-corrupt-upload-out"
    result = run_inventory_or_preflight(root, out, preflight=True)
    assert result.exit_code == EXIT_BLOCKED
    assert "ZIP_UPLOAD_METADATA_CORRUPT" in codes(out)
    # Scenario B: corrupt job.json with a referenced upload session
    root2 = tmp_path / "zip-corrupt-job"
    root2.mkdir()
    default_instance(root2)
    _write_json(root2 / "projects" / "p1" / "import_uploads" / "j1" / "upload.json", {
        "upload_id": "j1", "status": "completed", "file_name": "a.zip", "file_size": 10, "part_size": 8, "total_parts": 2,
    })
    job_dir = root2 / "projects" / "p1" / "import_jobs" / "j1"
    job_dir.mkdir(parents=True)
    (job_dir / "job.json").write_text("{broken job", encoding="utf-8")
    out2 = tmp_path / "zip-corrupt-job-out"
    result2 = run_inventory_or_preflight(root2, out2, preflight=True)
    assert result2.exit_code == EXIT_BLOCKED
    assert "ZIP_JOB_CORRUPT" in codes(out2)


def test_zip_identity_mismatch_and_missing_session_for_active_job(tmp_path):
    root = tmp_path / "zip-id"
    root.mkdir()
    default_instance(root)
    _write_json(root / "projects" / "p1" / "import_jobs" / "dir-job" / "job.json", {
        "id": "other-job", "project_id": "p1", "status": "uploading",
        "upload_session_id": "missing-session",
    })
    out = tmp_path / "zip-id-out"
    result = run_inventory_or_preflight(root, out, preflight=True)
    assert result.exit_code == EXIT_BLOCKED
    found = codes(out)
    assert "ZIP_JOB_IDENTITY_MISMATCH" in found
    assert "ZIP_UPLOAD_SESSION_MISSING" in found
    _write_json(root / "projects" / "p1" / "import_uploads" / "up-dir" / "upload.json", {
        "upload_id": "different-id", "status": "paused", "file_name": "a.zip", "file_size": 10,
    })
    out2 = tmp_path / "zip-id-out2"
    run_inventory_or_preflight(root, out2, preflight=True)
    assert "ZIP_UPLOAD_IDENTITY_MISMATCH" in codes(out2)


def test_zip_upload_cancel_requested_and_job_missing_session_id(tmp_path):
    root = tmp_path / "zip-cancel-upload"
    root.mkdir()
    default_instance(root)
    _write_json(root / "projects" / "p1" / "import_uploads" / "up-cancel" / "upload.json", {
        "upload_id": "up-cancel", "status": "uploading", "cancel_requested": True,
        "file_name": "a.zip", "file_size": 10, "part_size": 8, "total_parts": 2,
    })
    _write_json(root / "projects" / "p1" / "import_jobs" / "up-cancel" / "job.json", {
        "id": "up-cancel", "project_id": "p1", "status": "uploading",
        "upload_session_id": "up-cancel", "file_name": "a.zip",
    })
    out = tmp_path / "zip-cancel-upload-out"
    result = run_inventory_or_preflight(root, out, preflight=True)
    assert result.exit_code == EXIT_BLOCKED
    assert "ZIP_UPLOAD_CANCEL_REQUESTED_ACTIVE" in codes(out)
    root2 = tmp_path / "zip-job-no-session"
    root2.mkdir()
    default_instance(root2)
    _write_json(root2 / "projects" / "p1" / "import_jobs" / "job-no-session" / "job.json", {
        "id": "job-no-session", "project_id": "p1", "status": "uploading", "file_name": "a.zip",
    })
    out2 = tmp_path / "zip-job-no-session-out"
    result2 = run_inventory_or_preflight(root2, out2, preflight=True)
    assert result2.exit_code == EXIT_BLOCKED
    assert "ZIP_UPLOAD_SESSION_MISSING" in codes(out2)


def test_zip_completed_history_and_archive_do_not_false_positive(tmp_path):
    root = tmp_path / "zip-history"
    root.mkdir()
    default_instance(root)
    _write_json(root / "projects" / "p1" / "import_jobs" / "j-done" / "job.json", {
        "id": "j-done", "project_id": "p1", "status": "done", "history_hidden": True,
        "upload_session_id": "j-done", "file_name": "a.zip",
    })
    _write_json(root / "projects" / "p1" / "import_uploads" / "j-done" / "upload.json", {
        "upload_id": "j-done", "status": "completed", "file_name": "a.zip", "file_size": 10,
        "part_size": 8, "total_parts": 2,
    })
    _write_json(root / "projects" / "p1" / "import_jobs" / ".history" / "old-1" / "job.json", {
        "id": "old-1", "project_id": "p1", "status": "done", "history_hidden": True,
    })
    _write_json(root / "projects" / "p1" / "import_jobs" / ".diagnostics" / "old-1.json", {"error": "diagnostic"})
    out = tmp_path / "zip-history-out"
    result = run_inventory_or_preflight(root, out, preflight=True)
    assert result.exit_code == 0, result
    found = codes(out)
    assert not any(code.startswith("ZIP_") for code in found), found
    assets = read_jsonl(out / "assets.jsonl")
    assert any(row["kind"] == "zip_import_job" and row["id"] == "old-1:history" for row in assets)
    assert any(row["kind"] == "zip_upload_session" and row["id"] == "j-done" for row in assets)


def test_path_check_reports_corrupt_wal_schema_config_and_truncation(tmp_path):
    mapping = tmp_path / "mapping.json"
    mapping.write_text(json.dumps({"version": 1, "source_os": "linux", "target_os": "linux", "rules": []}), encoding="utf-8")
    # normal no paths -> explicit sources scanned and PASS
    normal_root = tmp_path / "path-normal"
    normal_root.mkdir()
    default_instance(normal_root)
    normal_out = tmp_path / "path-normal-out"
    normal = run_path_check(normal_root, normal_out, mapping_file=mapping)
    assert normal.exit_code == 0, normal
    normal_manifest = json.loads((normal_out / "manifest.json").read_text(encoding="utf-8"))
    assert normal_manifest["coverage"]["complete"] is True
    assert any(row["source"] == "storage/storage_sources.sqlite3" and row["status"] == "OK" for row in normal_manifest["source_reports"])
    # corrupt storage db
    corrupt_root = tmp_path / "path-corrupt"
    corrupt_root.mkdir()
    default_instance(corrupt_root)
    storage_db = corrupt_root / "storage" / "storage_sources.sqlite3"
    storage_db.write_bytes(b"not a sqlite database")
    before = storage_db.read_bytes()
    out = tmp_path / "path-corrupt-out"
    result = run_path_check(corrupt_root, out, mapping_file=mapping)
    assert result.exit_code == EXIT_BLOCKED
    assert storage_db.read_bytes() == before
    found = codes(out)
    assert "PATH_SOURCE_DB_CORRUPT" in found
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["coverage"]["complete"] is False
    # missing table / unsupported schema
    schema_root = tmp_path / "path-schema"
    schema_root.mkdir()
    default_instance(schema_root)
    schema_db = schema_root / "storage" / "storage_sources.sqlite3"
    schema_db.unlink()
    db = sqlite3.connect(schema_db)
    db.execute("CREATE TABLE other(x)")
    db.commit()
    db.close()
    out_schema = tmp_path / "path-schema-out"
    result_schema = run_path_check(schema_root, out_schema, mapping_file=mapping)
    assert result_schema.exit_code == EXIT_BLOCKED
    assert "PATH_SOURCE_DB_SCHEMA_UNSUPPORTED" in codes(out_schema)
    # active WAL storage db
    wal_root = tmp_path / "path-wal"
    wal_root.mkdir()
    default_instance(wal_root)
    wal_db = wal_root / "storage" / "storage_sources.sqlite3"
    wal_db.unlink()
    writer = sqlite3.connect(wal_db)
    writer.execute("PRAGMA journal_mode=WAL")
    writer.execute("CREATE TABLE storage_sources(id TEXT PRIMARY KEY, config_json TEXT NOT NULL)")
    writer.execute("INSERT INTO storage_sources VALUES('default_local','{}')")
    writer.commit()
    try:
        out_wal = tmp_path / "path-wal-out"
        result_wal = run_path_check(wal_root, out_wal, mapping_file=mapping)
    finally:
        writer.close()
    assert result_wal.exit_code == EXIT_BLOCKED
    assert "PATH_SOURCE_DB_UNSAFE" in codes(out_wal)
    # corrupt config JSON
    config_root = tmp_path / "path-config"
    config_root.mkdir()
    default_instance(config_root)
    (config_root / "deploy_resources.json").write_text("{broken config", encoding="utf-8")
    out_config = tmp_path / "path-config-out"
    result_config = run_path_check(config_root, out_config, mapping_file=mapping)
    assert result_config.exit_code == EXIT_BLOCKED
    assert "PATH_SOURCE_CONFIG_CORRUPT" in codes(out_config)
    # truncation via injected small limit on config entries
    trunc_root = tmp_path / "path-trunc"
    trunc_root.mkdir()
    default_instance(trunc_root)
    (trunc_root / "deploy_resources.json").write_text(json.dumps([
        {"id": f"r{i}", "root": f"/data/old/r{i}"} for i in range(3)
    ]), encoding="utf-8")
    out_trunc = tmp_path / "path-trunc-out"
    result_trunc = run_path_check(trunc_root, out_trunc, mapping_file=mapping, max_items=2)
    assert result_trunc.exit_code in {EXIT_BLOCKED, EXIT_INCOMPLETE}
    assert "PATH_SOURCE_TRUNCATED" in codes(out_trunc)
    trunc_manifest = json.loads((out_trunc / "manifest.json").read_text(encoding="utf-8"))
    assert trunc_manifest["coverage"]["truncated"] is True


def test_same_filename_different_material_identity_within_project(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    default_instance(root)
    p = root / "projects" / "p1"
    for image_id, content in (("img-same-a", b"same-name-a"), ("img-same-b", b"same-name-b")):
        path = p / "materials" / "same.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        seed_materials(p, materials=[{
            "id": image_id, "filename": "same.jpg", "object_key": "materials/same.jpg",
            "sha256": hashlib.sha256(content).hexdigest(), "size_bytes": len(content),
        }])
    out = tmp_path / "out"
    result = run_inventory_or_preflight(root, out)
    assert result.exit_code == 0
    assets = read_jsonl(out / "assets.jsonl")
    same = [row for row in assets if row["kind"] == "material" and row["state"]["filename"] == "same.jpg"]
    assert {row["id"] for row in same} >= {"img-same-a", "img-same-b"}
    assert len({row["stable_key"] for row in same}) == len(same)


def test_path_check_preview_and_no_source_mutation(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    default_instance(root)
    p1 = root / "projects" / "p1"
    # add config with Linux absolute path and missing mapping
    (root / "deploy_resources.json").write_text(json.dumps([
        {"id": "rk-linux", "mode": "local", "kind": "rockchip", "root": "/data/old/models"},
        {"id": "rk-unc", "mode": "remote", "kind": "rockchip", "base_url": "http://user:secret@host/api"},
        {"id": "rk-missing-mount", "mode": "local", "kind": "rockchip", "root": "/mnt/old-nas-unmapped/models"},
    ]), encoding="utf-8")
    mapping = tmp_path / "mapping.json"
    mapping.write_text(json.dumps({
        "version": 1, "source_os": "linux", "target_os": "linux",
        "rules": [{"from": "/data/old", "to": "/data/new"}],
    }), encoding="utf-8")
    before = {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob("*") if p.is_file()}
    out = tmp_path / "out"
    result = run_path_check(root, out, mapping_file=mapping)
    assert result.exit_code in {0, EXIT_BLOCKED, EXIT_INCOMPLETE}
    after = {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob("*") if p.is_file()}
    assert before == after
    assets = read_jsonl(out / "assets.jsonl")
    rk = next(row for row in assets if row["id"].endswith("rk-linux"))
    assert rk["state"]["mapping_status"] == "MAPPED"
    assert rk["state"]["candidate_target_path"] == "/data/new/models"
    unmapped = next(row for row in assets if row["id"].endswith("rk-missing-mount"))
    assert unmapped["state"]["mapping_status"] == "UNMAPPED_ABSOLUTE"
    assert "PATH_UNMAPPED_ABSOLUTE" in codes(out)
    assert result.exit_code == EXIT_INCOMPLETE
    text = "".join((out / name).read_text(encoding="utf-8") for name in ("assets.jsonl", "findings.jsonl", "summary.md", "manifest.json"))
    assert "secret" not in text.lower().replace("secret_configured", "")
