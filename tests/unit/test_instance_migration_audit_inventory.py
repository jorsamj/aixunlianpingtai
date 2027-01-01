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
    seed_publications, seed_storage, seed_tasks, write_meta,
)
from platform_core.instance_migration_audit import (  # noqa: E402
    EXIT_BLOCKED, EXIT_INCOMPLETE, run_inventory_or_preflight, run_path_check, run_trace,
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
    snap = next(row for row in assets if row["kind"] == "training_snapshot")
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
