from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from instance_migration_fixture import (  # noqa: E402
    default_instance, finalize_sqlite, seed_storage,
)
from platform_core.instance_migration_audit import (  # noqa: E402
    EXIT_BLOCKED, EXIT_INCOMPLETE, run_compare, run_inventory_or_preflight,
)
from platform_core.instance_migration_audit.contracts import canonical_json, sha256_text  # noqa: E402
from platform_core.instance_migration_audit.manifest import validate_manifest  # noqa: E402


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def refresh_manifest_file(out: Path, name: str, transform) -> None:
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    path = out / name
    content = transform(path.read_text(encoding="utf-8"))
    path.write_text(content, encoding="utf-8")
    data = path.read_bytes()
    manifest["files"][name]["bytes"] = len(data)
    manifest["files"][name]["sha256"] = hashlib.sha256(data).hexdigest()
    if name.endswith(".jsonl"):
        manifest["files"][name]["records"] = len(content.splitlines()) if content else 0
    for key, fname in (("assets", "assets.jsonl"), ("relationships", "relationships.jsonl"), ("findings", "findings.jsonl"), ("diff", "diff.jsonl")):
        if fname in manifest["files"]:
            manifest["counts"][key] = manifest["files"][fname].get("records", 0) or 0
    manifest.pop("manifest_id", None)
    manifest["manifest_id"] = sha256_text(canonical_json(manifest))
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")


def refresh_manifest_only(out: Path, mutate) -> None:
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    mutate(manifest)
    manifest.pop("manifest_id", None)
    manifest["manifest_id"] = sha256_text(canonical_json(manifest))
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")


def make_inventory(tmp_path: Path, name: str = "data") -> tuple[Path, Path]:
    root = tmp_path / name
    root.mkdir()
    default_instance(root)
    out = tmp_path / (name + "-out")
    result = run_inventory_or_preflight(root, out)
    assert result.exit_code == 0, result
    return root, out


def _inventory_missing_usage(tmp_path: Path, name: str) -> Path:
    root = tmp_path / name
    root.mkdir()
    default_instance(root)
    task_db = root / "task_runtime" / "tasks.sqlite3"
    db = sqlite3.connect(task_db)
    try:
        cursor = db.execute(
            "DELETE FROM training_material_usage WHERE task_id='task-done' AND image_id='img1' AND role='train'"
        )
        assert cursor.rowcount == 1
        db.commit()
    finally:
        db.close()
    finalize_sqlite(task_db)
    out = tmp_path / f"{name}-out"
    result = run_inventory_or_preflight(root, out)
    assert result.exit_code == EXIT_BLOCKED, result
    findings = read_jsonl(out / "findings.jsonl")
    assert any(row["code"] == "TRAINING_USAGE_EXPECTED_ROW_MISSING" for row in findings)
    return out


def _inventory_healthy(tmp_path: Path, name: str) -> Path:
    root = tmp_path / name
    root.mkdir()
    default_instance(root)
    out = tmp_path / f"{name}-out"
    result = run_inventory_or_preflight(root, out)
    assert result.exit_code == 0, result
    return out


def _inventory_missing_usage_table(tmp_path: Path, name: str) -> Path:
    root = tmp_path / name
    root.mkdir()
    default_instance(root)
    task_db = root / "task_runtime" / "tasks.sqlite3"
    db = sqlite3.connect(task_db)
    try:
        db.execute('ALTER TABLE "training_material_usage" RENAME TO "legacy_projection"')
        db.commit()
    finally:
        db.close()
    finalize_sqlite(task_db)
    out = tmp_path / f"{name}-out"
    result = run_inventory_or_preflight(root, out)
    assert result.exit_code == EXIT_BLOCKED, result
    findings = read_jsonl(out / "findings.jsonl")
    assert any(row["code"] == "TRAINING_USAGE_TABLE_MISSING" for row in findings)
    return out


def test_compare_identical_usage_table_missing_manifests_remain_blocked_MIG_T121(tmp_path):
    missing_a = _inventory_missing_usage_table(tmp_path, "t121-missing-a")
    missing_b = _inventory_missing_usage_table(tmp_path, "t121-missing-b")
    compare_out = tmp_path / "t121-compare"
    result = run_compare(missing_a, missing_b, compare_out)
    assert result.exit_code == EXIT_BLOCKED, result
    manifest = json.loads((compare_out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["diff_count"] == 0
    assert manifest["migration_assessment"] == "BLOCKED"
    assert manifest["audit_result"]["status"] == "BLOCKED"
    assert manifest["audit_result"]["exit_code"] == 1
    assert manifest["source_audit"]["health"] == "BLOCKED"
    assert manifest["target_audit"]["health"] == "BLOCKED"
    compare_codes = {row["code"] for row in read_jsonl(compare_out / "findings.jsonl")}
    assert {"SOURCE_AUDIT_BLOCKED", "TARGET_AUDIT_BLOCKED"} <= compare_codes
    summary = (compare_out / "summary.md").read_text(encoding="utf-8")
    assert "**BLOCKED**（exit=1）" in summary
    assert "迁移验收结论：**BLOCKED**" in summary


def test_compare_blocks_identical_missing_inventory_and_healthy_missing_MIG_T116(tmp_path):
    healthy_a = _inventory_healthy(tmp_path, "t116-healthy-a")
    healthy_b = _inventory_healthy(tmp_path, "t116-healthy-b")
    healthy_compare = tmp_path / "t116-healthy-compare"
    result = run_compare(healthy_a, healthy_b, healthy_compare)
    assert result.exit_code == 0, result
    manifest = json.loads((healthy_compare / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["diff_count"] == 0
    assert manifest["migration_assessment"] == "PASS_WITHIN_DECLARED_SCOPE"
    # two identical missing-row manifests: diff_count=0 but input audits block
    missing_a = _inventory_missing_usage(tmp_path, "t116-missing-a")
    missing_b = _inventory_missing_usage(tmp_path, "t116-missing-b")
    same_compare = tmp_path / "t116-same-missing"
    result_same = run_compare(missing_a, missing_b, same_compare)
    assert result_same.exit_code == EXIT_BLOCKED, result_same
    manifest_same = json.loads((same_compare / "manifest.json").read_text(encoding="utf-8"))
    assert manifest_same["diff_count"] == 0
    assert manifest_same["migration_assessment"] == "BLOCKED"
    assert manifest_same["audit_result"]["status"] == "BLOCKED"
    assert manifest_same["source_audit"]["health"] == "BLOCKED"
    assert manifest_same["target_audit"]["health"] == "BLOCKED"
    same_codes = {row["code"] for row in read_jsonl(same_compare / "findings.jsonl")}
    assert {"SOURCE_AUDIT_BLOCKED", "TARGET_AUDIT_BLOCKED"} <= same_codes
    # healthy source vs missing target remains blocked
    mixed_compare = tmp_path / "t116-healthy-missing"
    result_mixed = run_compare(healthy_a, missing_a, mixed_compare)
    assert result_mixed.exit_code == EXIT_BLOCKED, result_mixed
    manifest_mixed = json.loads((mixed_compare / "manifest.json").read_text(encoding="utf-8"))
    assert manifest_mixed["migration_assessment"] == "BLOCKED"
    assert manifest_mixed["source_audit"]["health"] == "PASS"
    assert manifest_mixed["target_audit"]["health"] == "BLOCKED"
    mixed_codes = {row["code"] for row in read_jsonl(mixed_compare / "findings.jsonl")}
    assert "TARGET_AUDIT_BLOCKED" in mixed_codes


def test_identical_manifests_pass_within_scope(tmp_path):
    root, out = make_inventory(tmp_path)
    second = tmp_path / "second-out"
    result = run_inventory_or_preflight(root, second, page_size=3)
    assert result.exit_code == 0
    cmp_out = tmp_path / "cmp"
    result = run_compare(out, second, cmp_out)
    assert result.exit_code == 0, result
    manifest = validate_manifest(cmp_out, require_inventory=False)
    assert manifest["diff_count"] == 0
    diff = read_jsonl(cmp_out / "diff.jsonl")
    assert diff == []
    # evidence dimensions remain independent; restore never claimed
    assert manifest["runtime_restore_verified"] == "NOT_VERIFIED"
    assert "不代表真实文件字节已验证" in (cmp_out / "summary.md").read_text(encoding="utf-8")


def test_compare_detects_missing_and_extra_assets(tmp_path):
    source_root, source_out = make_inventory(tmp_path, "source")
    target_root = tmp_path / "target"
    shutil.copytree(source_root, target_root)
    db = sqlite3.connect(target_root / "projects" / "p1" / "algorithms.sqlite3")
    db.execute("DELETE FROM algorithm_versions WHERE id='v1'")
    db.commit()
    db.close()
    finalize_sqlite(target_root / "projects" / "p1" / "algorithms.sqlite3")
    target_out = tmp_path / "target-out"
    run_inventory_or_preflight(target_root, target_out)
    cmp_missing = tmp_path / "cmp-missing"
    result = run_compare(source_out, target_out, cmp_missing)
    assert result.exit_code == EXIT_BLOCKED
    diffs = read_jsonl(cmp_missing / "diff.jsonl")
    assert any(row["difference_type"] == "ASSET_MISSING" and row["asset_kind"] == "algorithm_version" for row in diffs)
    # extra asset on target
    target_root2 = tmp_path / "target2"
    shutil.copytree(source_root, target_root2)
    p = target_root2 / "projects" / "p1"
    extra_file = p / "materials" / "img-extra.jpg"
    extra_file.write_bytes(b"extra")
    db = sqlite3.connect(p / "materials.sqlite3")
    db.execute(
        "INSERT INTO materials(id,filename,storage_source_id,storage_type,object_key,content_sha256,size_bytes,processing_status,annotated,payload_json,created_at,updated_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        ("img-extra", "img-extra.jpg", "default_local", "local", "materials/img-extra.jpg",
         hashlib.sha256(b"extra").hexdigest(), len(b"extra"), "ready", 0, "{}", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z"),
    )
    db.commit()
    db.close()
    finalize_sqlite(p / "materials.sqlite3")
    target_out2 = tmp_path / "target-out2"
    run_inventory_or_preflight(target_root2, target_out2)
    cmp_extra = tmp_path / "cmp-extra"
    result2 = run_compare(source_out, target_out2, cmp_extra)
    assert result2.exit_code == EXIT_BLOCKED
    diffs2 = read_jsonl(cmp_extra / "diff.jsonl")
    assert any(row["difference_type"] == "EXTRA_ASSET" and row["asset_kind"] == "material" for row in diffs2)


def test_compare_role_change_and_gt_hash_change(tmp_path):
    source_root, source_out = make_inventory(tmp_path, "role-source")
    target_root = tmp_path / "role-target"
    shutil.copytree(source_root, target_root)
    db = sqlite3.connect(target_root / "task_runtime" / "tasks.sqlite3")
    db.execute("UPDATE training_material_usage SET role='test' WHERE task_id='task-done' AND image_id='img1'")
    db.commit()
    db.close()
    finalize_sqlite(target_root / "task_runtime" / "tasks.sqlite3")
    target_out = tmp_path / "role-target-out"
    run_inventory_or_preflight(target_root, target_out)
    cmp_out = tmp_path / "cmp-role"
    result = run_compare(source_out, target_out, cmp_out)
    assert result.exit_code == EXIT_BLOCKED
    diffs = read_jsonl(cmp_out / "diff.jsonl")
    assert any(row["difference_type"] == "SAMPLE_ROLE_CHANGED" for row in diffs)
    # historical GT hash relation change
    target_root2 = tmp_path / "gt-target"
    shutil.copytree(source_root, target_root2)
    db = sqlite3.connect(target_root2 / "task_runtime" / "tasks.sqlite3")
    db.execute("UPDATE training_material_usage SET annotation_hash='different-gt' WHERE task_id='task-done' AND image_id='img1'")
    db.commit()
    db.close()
    finalize_sqlite(target_root2 / "task_runtime" / "tasks.sqlite3")
    target_out2 = tmp_path / "gt-target-out"
    run_inventory_or_preflight(target_root2, target_out2)
    cmp_gt = tmp_path / "cmp-gt"
    result2 = run_compare(source_out, target_out2, cmp_gt)
    assert result2.exit_code == EXIT_BLOCKED
    diffs2 = read_jsonl(cmp_gt / "diff.jsonl")
    assert any(row["difference_type"] == "GT_RELATION_CHANGED" for row in diffs2)


def test_legal_path_change_is_not_identity_conflict(tmp_path):
    def build(root: Path, storage_name: str, out: Path):
        root.mkdir()
        default_instance(root)
        storage_db = root / "storage" / "storage_sources.sqlite3"
        db = sqlite3.connect(storage_db)
        db.execute("UPDATE storage_sources SET config_json=? WHERE id='default_local'", (json.dumps({"root": storage_name}),))
        db.commit()
        db.close()
        finalize_sqlite(storage_db)
        target_folder = root / storage_name / "materials"
        target_folder.mkdir(parents=True)
        shutil.copy2(root / "projects" / "p1" / "materials" / "img1.jpg", target_folder / "img1.jpg")
        result = run_inventory_or_preflight(root, out)
        assert result.exit_code == 0, result

    old_root = tmp_path / "old-root"
    new_root = tmp_path / "new-root"
    build(old_root, "storage_old", tmp_path / "old-out")
    build(new_root, "storage_new", tmp_path / "new-out")
    # Without an explicit mapping basis a path change must stay pending, not PASS.
    cmp_unproven = tmp_path / "cmp-path-unproven"
    result_unproven = run_compare(tmp_path / "old-out", tmp_path / "new-out", cmp_unproven)
    assert result_unproven.exit_code == EXIT_INCOMPLETE
    diffs_unproven = read_jsonl(cmp_unproven / "diff.jsonl")
    assert any(row["difference_type"] == "PATH_CHANGE_UNVERIFIED" for row in diffs_unproven)
    assert not any(row["difference_type"] == "LEGAL_PATH_CHANGE" for row in diffs_unproven)
    # With a valid mapping that maps old observed paths to the target paths,
    # the same change is acknowledged as legal path change.
    mapping = tmp_path / "compare-mapping.json"
    mapping.write_text(json.dumps({
        "version": 1, "source_os": "linux", "target_os": "linux",
        "rules": [
            {"from": "storage_old", "to": "storage_new"},
            {"from": "storage_old/materials", "to": "storage_new/materials"},
        ],
    }), encoding="utf-8")
    cmp_out = tmp_path / "cmp-path"
    result = run_compare(tmp_path / "old-out", tmp_path / "new-out", cmp_out, mapping_file=mapping)
    assert result.exit_code == 0, result
    diffs = read_jsonl(cmp_out / "diff.jsonl")
    assert any(row["difference_type"] == "LEGAL_PATH_CHANGE" for row in diffs)
    assert not any(row["severity"] in {"ERROR", "BLOCKER"} for row in diffs)


def test_reordered_jsonl_produces_same_comparison(tmp_path):
    root, out = make_inventory(tmp_path, "reorder")
    target = tmp_path / "reordered-out"
    shutil.copytree(out, target)
    for name in ("assets.jsonl", "relationships.jsonl"):
        refresh_manifest_file(target, name, lambda text: "\n".join(reversed([line for line in text.splitlines() if line])) + ("\n" if text else ""))
    cmp_out = tmp_path / "cmp-reordered"
    result = run_compare(out, target, cmp_out)
    assert result.exit_code == 0, result
    assert read_jsonl(cmp_out / "diff.jsonl") == []


def test_manifest_incompatible_format_and_truncated_inventory_fail(tmp_path):
    root, out = make_inventory(tmp_path, "format")
    target = tmp_path / "format-target"
    shutil.copytree(out, target)
    refresh_manifest_only(target, lambda m: m.__setitem__("format_version", "future-version"))
    cmp_out = tmp_path / "cmp-format"
    result = run_compare(out, target, cmp_out)
    assert result.exit_code == EXIT_INCOMPLETE
    # truncated coverage flag must not pass
    target2 = tmp_path / "truncated-target"
    shutil.copytree(out, target2)
    refresh_manifest_only(target2, lambda m: m["coverage"].update({"complete": False, "truncated": True}))
    cmp_out2 = tmp_path / "cmp-truncated"
    result2 = run_compare(out, target2, cmp_out2)
    assert result2.exit_code == EXIT_INCOMPLETE
    assert any(row["code"] in {"MANIFEST_TRUNCATED", "COVERAGE_INCOMPLETE"} for row in read_jsonl(cmp_out2 / "findings.jsonl"))


def test_manifest_tamper_truncate_duplicate_and_modified_relationships_rejected(tmp_path):
    root, out = make_inventory(tmp_path, "tamper")
    # truncate assets without updating manifest
    t1 = tmp_path / "tamper-truncate"
    shutil.copytree(out, t1)
    p = t1 / "assets.jsonl"
    p.write_text(p.read_text(encoding="utf-8")[: max(1, len(p.read_text(encoding="utf-8")) // 2)], encoding="utf-8")
    result = run_compare(out, t1, tmp_path / "cmp-truncate")
    assert result.exit_code == EXIT_INCOMPLETE
    # modify relationships content but keep manifest completed=true and stale hash
    t2 = tmp_path / "tamper-rel"
    shutil.copytree(out, t2)
    p2 = t2 / "relationships.jsonl"
    p2.write_text(p2.read_text(encoding="utf-8").replace("p1:img1", "p1:img1-x"), encoding="utf-8")
    result2 = run_compare(out, t2, tmp_path / "cmp-rel")
    assert result2.exit_code == EXIT_INCOMPLETE
    assert any("MANIFEST_FILE_SHA_MISMATCH" in row.get("observed", "") or row["code"] == "MANIFEST_INTEGRITY_FAILED" for row in read_jsonl(tmp_path / "cmp-rel" / "findings.jsonl"))
    # duplicate asset stable_key with updated hashes/counts
    t3 = tmp_path / "tamper-dup"
    shutil.copytree(out, t3)
    refresh_manifest_file(t3, "assets.jsonl", lambda text: text + text.splitlines()[0] + "\n")
    result3 = run_compare(out, t3, tmp_path / "cmp-dup")
    assert result3.exit_code == EXIT_INCOMPLETE
    findings3 = read_jsonl(tmp_path / "cmp-dup" / "findings.jsonl")
    assert any("MANIFEST_DUPLICATE_ASSET_KEY" in row.get("observed", "") for row in findings3)


def test_interrupted_manifest_is_not_compared_as_complete(tmp_path, monkeypatch):
    root = tmp_path / "interrupted-root"
    root.mkdir()
    default_instance(root)
    from platform_core.instance_migration_audit.inventory import Collector
    original = Collector._collect_task_database

    def interrupt(self):
        raise KeyboardInterrupt()

    monkeypatch.setattr(Collector, "_collect_task_database", interrupt)
    result = run_inventory_or_preflight(root, tmp_path / "interrupted-out")
    assert result.exit_code == EXIT_INCOMPLETE
    monkeypatch.undo()
    clean_root, clean_out = make_inventory(tmp_path, "clean")
    cmp_out = tmp_path / "cmp-interrupted"
    result2 = run_compare(clean_out, tmp_path / "interrupted-out", cmp_out)
    assert result2.exit_code == EXIT_INCOMPLETE
    assert any(row["code"] == "MANIFEST_INTEGRITY_FAILED" for row in read_jsonl(cmp_out / "findings.jsonl"))


def test_page_size_does_not_change_scope_or_compare_result(tmp_path):
    root = tmp_path / "paging-root"
    root.mkdir()
    default_instance(root)
    out1 = tmp_path / "paging-1"
    out2 = tmp_path / "paging-2"
    assert run_inventory_or_preflight(root, out1, page_size=1).exit_code == 0
    assert run_inventory_or_preflight(root, out2, page_size=100).exit_code == 0
    cmp_out = tmp_path / "paging-cmp"
    result = run_compare(out1, out2, cmp_out)
    assert result.exit_code == 0
    assert read_jsonl(cmp_out / "diff.jsonl") == []


def test_recorded_digest_only_and_business_relation_gap_remain_visible(tmp_path):
    root = tmp_path / "evidence-root"
    root.mkdir()
    default_instance(root)
    p1 = root / "projects" / "p1"
    db = sqlite3.connect(p1 / "algorithms.sqlite3")
    db.execute("UPDATE algorithm_versions SET training_job_id='ghost-task', payload_json=? WHERE id='v1'",
               (json.dumps({"training_status": "SUCCEEDED", "artifact_verified": True}),))
    db.commit()
    db.close()
    finalize_sqlite(p1 / "algorithms.sqlite3")
    out = tmp_path / "evidence-out"
    result = run_inventory_or_preflight(root, out)
    assert result.exit_code == EXIT_INCOMPLETE
    assets = read_jsonl(out / "assets.jsonl")
    material = next(row for row in assets if row["kind"] == "material")
    assert material["evidence"]["recorded_digest_consistent"] == "PASS"
    assert material["evidence"]["bytes_verified"] == "NOT_VERIFIED"
    assert "TRAINING_TASK_MISSING" in {row["code"] for row in read_jsonl(out / "findings.jsonl")}
    cmp_out = tmp_path / "evidence-cmp"
    result2 = run_compare(out, out, cmp_out)
    assert result2.exit_code == EXIT_INCOMPLETE


def test_candidate_review_state_and_draft_revision_changes_are_compared(tmp_path):
    from instance_migration_fixture import seed_candidate_store
    source_root = tmp_path / "cand-source"
    source_root.mkdir()
    default_instance(source_root)
    seed_candidate_store(source_root, "task-done", candidates=[
        {"image_id": "img1", "status": "success", "accepted": True, "review_state": "active", "draft_revision": 1,
         "draft": {"boxes": [{"label": "smoke"}]}},
    ], receipts=[{"operation_id": "op-1", "image_id": "img1", "status": "pending"}])
    source_out = tmp_path / "cand-source-out"
    assert run_inventory_or_preflight(source_root, source_out).exit_code in {0, 3}
    target_root = tmp_path / "cand-target"
    shutil.copytree(source_root, target_root)
    db = sqlite3.connect(target_root / "task_runtime" / "artifacts" / "task-done" / "candidates" / "items.sqlite3")
    db.execute("UPDATE candidates SET draft_revision=2, review_state='transferred' WHERE image_id='img1'")
    db.execute("UPDATE review_transfer_receipts SET status='sent' WHERE operation_id='op-1' AND image_id='img1'")
    db.commit()
    db.close()
    finalize_sqlite(target_root / "task_runtime" / "artifacts" / "task-done" / "candidates" / "items.sqlite3")
    target_out = tmp_path / "cand-target-out"
    run_inventory_or_preflight(target_root, target_out)
    cmp_out = tmp_path / "cand-cmp"
    result = run_compare(source_out, target_out, cmp_out)
    assert result.exit_code in {EXIT_BLOCKED, EXIT_INCOMPLETE}
    diffs = read_jsonl(cmp_out / "diff.jsonl")
    assert any(row["asset_kind"] == "annotation_candidate" and row["difference_type"] == "IDENTITY_MISMATCH" for row in diffs)
    assert any(row["asset_kind"] == "annotation_review_receipt" and row["difference_type"] == "IDENTITY_MISMATCH" for row in diffs)


def test_duplicate_relationship_key_is_rejected(tmp_path):
    root, out = make_inventory(tmp_path, "dup-rel")
    tampered = tmp_path / "dup-rel-target"
    shutil.copytree(out, tampered)
    refresh_manifest_file(tampered, "relationships.jsonl", lambda text: text + text.splitlines()[0] + "\n")
    cmp_out = tmp_path / "dup-rel-cmp"
    result = run_compare(out, tampered, cmp_out)
    assert result.exit_code == EXIT_INCOMPLETE
    findings = read_jsonl(cmp_out / "findings.jsonl")
    assert any("MANIFEST_DUPLICATE_RELATIONSHIP_KEY" in row.get("observed", "") for row in findings)


def test_compare_blocks_when_target_missing_material_or_both_missing(tmp_path):
    source_root = tmp_path / "p01-source"
    source_root.mkdir()
    default_instance(source_root)
    source_out = tmp_path / "p01-source-out"
    assert run_inventory_or_preflight(source_root, source_out).exit_code == 0
    target_root = tmp_path / "p01-target"
    shutil.copytree(source_root, target_root)
    (target_root / "projects" / "p1" / "materials" / "img1.jpg").unlink()
    target_out = tmp_path / "p01-target-out"
    target_result = run_inventory_or_preflight(target_root, target_out)
    assert target_result.exit_code == EXIT_BLOCKED
    cmp_out = tmp_path / "p01-cmp"
    result = run_compare(source_out, target_out, cmp_out)
    assert result.exit_code == EXIT_BLOCKED
    # mirror: source missing, target normal
    cmp_mirror = tmp_path / "p01-cmp-mirror"
    result_mirror = run_compare(target_out, source_out, cmp_mirror)
    assert result_mirror.exit_code == EXIT_BLOCKED
    # both sides missing same file: difference count zero but migration acceptance blocked
    target2_root = tmp_path / "p01-target2"
    shutil.copytree(source_root, target2_root)
    (target2_root / "projects" / "p1" / "materials" / "img1.jpg").unlink()
    target2_out = tmp_path / "p01-target2-out"
    run_inventory_or_preflight(target2_root, target2_out)
    cmp_both = tmp_path / "p01-cmp-both"
    result_both = run_compare(target_out, target2_out, cmp_both)
    manifest_both = validate_manifest(cmp_both, require_inventory=False)
    assert result_both.exit_code == EXIT_BLOCKED
    assert manifest_both["diff_count"] == 0
    findings = read_jsonl(cmp_both / "findings.jsonl")
    assert any(row["code"] in {"INPUT_AUDIT_BLOCKED", "SOURCE_AUDIT_BLOCKED", "TARGET_AUDIT_BLOCKED"} for row in findings)


def test_compare_blocks_content_digest_conflict_and_evidence_mismatch(tmp_path):
    source_root = tmp_path / "p01-content-source"
    source_root.mkdir()
    default_instance(source_root)
    target_root = tmp_path / "p01-content-target"
    shutil.copytree(source_root, target_root)
    # Database-recorded digest and size remain identical, but actual target bytes differ.
    (target_root / "projects" / "p1" / "materials" / "img1.jpg").write_bytes(b"evilbytes")
    source_out = tmp_path / "p01-content-source-out"
    target_out = tmp_path / "p01-content-target-out"
    assert run_inventory_or_preflight(
        source_root, source_out, content_check=True, content_max_files=20, content_max_bytes=1_000_000,
    ).exit_code == 0
    target_result = run_inventory_or_preflight(
        target_root, target_out, content_check=True, content_max_files=20, content_max_bytes=1_000_000,
    )
    assert target_result.exit_code == EXIT_BLOCKED
    cmp_out = tmp_path / "p01-content-cmp"
    result = run_compare(source_out, target_out, cmp_out)
    assert result.exit_code == EXIT_BLOCKED
    # Different content-check evidence level (source verified, target not executed) must not claim full bytes match.
    unverified_target_out = tmp_path / "p01-content-unverified-out"
    assert run_inventory_or_preflight(target_root, unverified_target_out).exit_code == 0
    cmp_evidence = tmp_path / "p01-content-evidence-cmp"
    result_evidence = run_compare(source_out, unverified_target_out, cmp_evidence)
    assert result_evidence.exit_code == EXIT_INCOMPLETE
    diffs = read_jsonl(cmp_evidence / "diff.jsonl")
    assert any(row["difference_type"] == "EVIDENCE_LEVEL_CHANGED" for row in diffs)


def _material_asset(out: Path) -> dict:
    return next(row for row in read_jsonl(out / "assets.jsonl") if row["kind"] == "material" and row["id"] == "img1")


def test_actual_digest_equal_with_empty_history_keeps_historical_identity_unproven_MIG_T94(tmp_path):
    source_root = tmp_path / "p05-eq-source"
    source_root.mkdir()
    default_instance(source_root)
    db_path = source_root / "projects" / "p1" / "materials.sqlite3"
    db = sqlite3.connect(db_path)
    db.execute("UPDATE materials SET content_sha256='' WHERE id='img1'")
    db.commit()
    db.close()
    finalize_sqlite(db_path)
    target_root = tmp_path / "p05-eq-target"
    shutil.copytree(source_root, target_root)
    source_out = tmp_path / "p05-eq-source-out"
    target_out = tmp_path / "p05-eq-target-out"
    assert run_inventory_or_preflight(
        source_root, source_out, content_check=True, content_max_files=10, content_max_bytes=10240,
    ).exit_code == 0
    assert run_inventory_or_preflight(
        target_root, target_out, content_check=True, content_max_files=10, content_max_bytes=10240,
    ).exit_code == 0
    expected = hashlib.sha256(b"image-one").hexdigest()
    source_asset = _material_asset(source_out)
    source_state = source_asset["state"]
    assert source_asset["observed_sha256"] == expected
    assert source_asset["observed_size_bytes"] == len(b"image-one")
    assert source_state["recorded_sha256"] == ""
    assert source_state["observed_sha256"] == expected
    assert source_state["observed_size_bytes"] == len(b"image-one")
    assert source_state["content_check_executed"] is True
    assert source_state["observed_digest_matches_recorded"] is None
    assert source_state["historical_identity_status"] == "NOT_PROVEN"
    assert _material_asset(source_out)["evidence"]["bytes_verified"] == "PASS"
    assert _material_asset(source_out)["evidence"]["recorded_digest_consistent"] == "NOT_APPLICABLE"
    cmp_out = tmp_path / "p05-eq-cmp"
    result = run_compare(source_out, target_out, cmp_out)
    assert result.exit_code == 0, result
    manifest = validate_manifest(cmp_out, require_inventory=False)
    assert manifest["content_comparison"]["status"] == "BOTH_SIDES_OBSERVED_COMPARED"
    assert manifest["content_comparison"]["actual_source_target_bytes_verified"] is True
    assert manifest["content_comparison"]["historical_identity_verified"] is False
    assert not any(row["difference_type"] == "CONTENT_DIGEST_CONFLICT" for row in read_jsonl(cmp_out / "diff.jsonl"))


def test_same_recorded_digest_different_actual_content_conflicts_MIG_T95(tmp_path):
    source_root = tmp_path / "p05-samehist-source"
    source_root.mkdir()
    default_instance(source_root)
    target_root = tmp_path / "p05-samehist-target"
    shutil.copytree(source_root, target_root)
    target_file = target_root / "projects" / "p1" / "materials" / "img1.jpg"
    target_file.write_bytes(b"image-two")
    source_out = tmp_path / "p05-samehist-source-out"
    target_out = tmp_path / "p05-samehist-target-out"
    assert run_inventory_or_preflight(
        source_root, source_out, content_check=True, content_max_files=10, content_max_bytes=10240,
    ).exit_code == 0
    target_result = run_inventory_or_preflight(
        target_root, target_out, content_check=True, content_max_files=10, content_max_bytes=10240,
    )
    assert target_result.exit_code == EXIT_BLOCKED
    target_material = _material_asset(target_out)
    assert target_material["state"]["observed_digest_matches_recorded"] is False
    assert target_material["state"]["historical_identity_status"] == "CONFLICT"
    assert target_material["evidence"]["recorded_digest_consistent"] == "FAIL"
    assert target_material["evidence"]["bytes_verified"] == "FAIL"
    cmp_out = tmp_path / "p05-samehist-cmp"
    result = run_compare(source_out, target_out, cmp_out)
    assert result.exit_code == EXIT_BLOCKED
    diffs = read_jsonl(cmp_out / "diff.jsonl")
    assert any(row["difference_type"] == "CONTENT_DIGEST_CONFLICT" for row in diffs)
    conflict = next(row for row in diffs if row["difference_type"] == "CONTENT_DIGEST_CONFLICT" and row.get("conflict") == "SOURCE_TARGET_OBSERVED_DIGEST")
    assert conflict["observed_sha256_source"] == hashlib.sha256(b"image-one").hexdigest()
    assert conflict["observed_sha256_target"] == hashlib.sha256(b"image-two").hexdigest()
    findings = read_jsonl(cmp_out / "findings.jsonl")
    assert any(row["code"] == "CONTENT_DIGEST_CONFLICT" for row in findings)


def test_only_one_side_has_actual_digest_is_incomplete_MIG_T96(tmp_path):
    source_root = tmp_path / "p05-one-source"
    source_root.mkdir()
    default_instance(source_root)
    target_root = tmp_path / "p05-one-target"
    shutil.copytree(source_root, target_root)
    source_out = tmp_path / "p05-one-source-out"
    target_out = tmp_path / "p05-one-target-out"
    assert run_inventory_or_preflight(
        source_root, source_out, content_check=True, content_max_files=10, content_max_bytes=10240,
    ).exit_code == 0
    assert run_inventory_or_preflight(target_root, target_out).exit_code == 0
    assert _material_asset(source_out)["state"]["observed_sha256"]
    assert _material_asset(target_out)["state"]["observed_sha256"] is None
    cmp_out = tmp_path / "p05-one-cmp"
    result = run_compare(source_out, target_out, cmp_out)
    assert result.exit_code == EXIT_INCOMPLETE
    diffs = read_jsonl(cmp_out / "diff.jsonl")
    assert any(row["difference_type"] == "CONTENT_EVIDENCE_INCOMPLETE" for row in diffs)
    assert any(row["difference_type"] == "EVIDENCE_LEVEL_CHANGED" for row in diffs)
    manifest = validate_manifest(cmp_out, require_inventory=False)
    assert manifest["content_comparison"]["status"] == "INCOMPLETE"
    assert manifest["content_comparison"]["actual_source_target_bytes_verified"] is False


def test_both_sides_without_content_check_are_metadata_only_MIG_T97(tmp_path):
    root, out = make_inventory(tmp_path, "p05-meta")
    second = tmp_path / "p05-meta-out2"
    assert run_inventory_or_preflight(root, second).exit_code == 0
    cmp_out = tmp_path / "p05-meta-cmp"
    result = run_compare(out, second, cmp_out)
    assert result.exit_code == 0
    material = _material_asset(out)
    assert material["evidence"]["bytes_verified"] == "NOT_VERIFIED"
    assert material["state"]["observed_sha256"] is None
    assert material["state"]["content_check_executed"] is False
    manifest = validate_manifest(cmp_out, require_inventory=False)
    assert manifest["content_comparison"]["status"] == "NOT_EXECUTED_METADATA_ONLY"
    assert manifest["content_comparison"]["actual_source_target_bytes_verified"] is False
    assert "实际内容对账" in (cmp_out / "summary.md").read_text(encoding="utf-8")


def test_content_check_budget_read_failure_and_unstable_are_incomplete_MIG_T98(tmp_path, monkeypatch):
    root = tmp_path / "p05-fail-root"
    root.mkdir()
    default_instance(root)
    budget_out = tmp_path / "p05-budget-out"
    budget_result = run_inventory_or_preflight(
        root, budget_out, content_check=True, content_max_files=1, content_max_bytes=1,
    )
    assert budget_result.exit_code == EXIT_INCOMPLETE
    assert "CONTENT_CHECK_BUDGET_EXCEEDED" in {row["code"] for row in read_jsonl(budget_out / "findings.jsonl")}
    material_budget = _material_asset(budget_out)
    assert material_budget["evidence"]["bytes_verified"] == "NOT_VERIFIED"
    assert material_budget["state"]["observed_sha256"] is None
    assert material_budget["state"]["content_check_executed"] is False
    assert material_budget["state"]["content_check_status"] in {"BUDGET_EXHAUSTED", "NOT_RUN"}

    from platform_core.instance_migration_audit import inventory as inventory_module

    def raise_read_error(*args, **kwargs):
        raise OSError("simulated read failure")

    monkeypatch.setattr(inventory_module, "inspect_file_content", raise_read_error)
    fail_out = tmp_path / "p05-read-fail-out"
    fail_result = run_inventory_or_preflight(
        root, fail_out, content_check=True, content_max_files=10, content_max_bytes=10240,
    )
    assert fail_result.exit_code == EXIT_INCOMPLETE
    assert "CONTENT_CHECK_READ_FAILED" in {row["code"] for row in read_jsonl(fail_out / "findings.jsonl")}
    material_fail = _material_asset(fail_out)
    assert material_fail["evidence"]["bytes_verified"] == "NOT_VERIFIED"
    assert material_fail["state"]["observed_sha256"] is None
    assert material_fail["state"]["content_check_status"] == "READ_FAILED"
    assert fail_out and (fail_out / "manifest.json").is_file()

    def changed_during_read(*args, **kwargs):
        return {"status": "CHANGED_DURING_READ", "sha256": None, "size": None, "error": "CHANGED"}

    monkeypatch.setattr(inventory_module, "inspect_file_content", changed_during_read)
    unstable_out = tmp_path / "p05-unstable-out"
    unstable_result = run_inventory_or_preflight(
        root, unstable_out, content_check=True, content_max_files=10, content_max_bytes=10240,
    )
    assert unstable_result.exit_code == EXIT_INCOMPLETE
    assert "CONTENT_CHECK_UNSTABLE" in {row["code"] for row in read_jsonl(unstable_out / "findings.jsonl")}
    material_unstable = _material_asset(unstable_out)
    assert material_unstable["state"]["observed_sha256"] is None
    assert material_unstable["state"]["content_check_status"] == "CHANGED_DURING_READ"


def test_model_file_empty_history_actual_digest_compare_MIG_T99(tmp_path):
    source_root = tmp_path / "p05-model-source"
    source_root.mkdir()
    default_instance(source_root)
    p = source_root / "projects" / "p1"
    model_file = p / "models" / "model.bin"
    model_file.parent.mkdir(parents=True)
    model_file.write_bytes(b"modelAAA")
    payload = json.dumps({"verified_models": [{"path": "projects/p1/models/model.bin"}], "artifact_verified": True})
    db = sqlite3.connect(p / "algorithms.sqlite3")
    db.execute("UPDATE algorithm_versions SET payload_json=? WHERE id='v1'", (payload,))
    db.commit()
    db.close()
    finalize_sqlite(p / "algorithms.sqlite3")
    target_root = tmp_path / "p05-model-target"
    shutil.copytree(source_root, target_root)
    (target_root / "projects" / "p1" / "models" / "model.bin").write_bytes(b"modelBBB")
    source_out = tmp_path / "p05-model-source-out"
    target_out = tmp_path / "p05-model-target-out"
    assert run_inventory_or_preflight(
        source_root, source_out, content_check=True, content_max_files=10, content_max_bytes=10240,
    ).exit_code == 0
    assert run_inventory_or_preflight(
        target_root, target_out, content_check=True, content_max_files=10, content_max_bytes=10240,
    ).exit_code == 0
    source_asset = next(row for row in read_jsonl(source_out / "assets.jsonl") if row["kind"] == "model_file")
    assert source_asset["observed_sha256"] == hashlib.sha256(b"modelAAA").hexdigest()
    assert source_asset["state"]["recorded_sha256"] == ""
    assert source_asset["state"]["observed_sha256"] == hashlib.sha256(b"modelAAA").hexdigest()
    assert source_asset["state"]["historical_identity_status"] == "NOT_PROVEN"
    cmp_out = tmp_path / "p05-model-cmp"
    result = run_compare(source_out, target_out, cmp_out)
    assert result.exit_code == EXIT_BLOCKED
    diffs = read_jsonl(cmp_out / "diff.jsonl")
    assert any(row["difference_type"] == "CONTENT_DIGEST_CONFLICT" and row["asset_kind"] == "model_file" for row in diffs)


def test_external_weight_and_conversion_artifact_actual_digest_compare_MIG_T100(tmp_path):
    source_root = tmp_path / "p05-weight-source"
    source_root.mkdir()
    default_instance(source_root)
    weight = source_root / "weight_store" / "w-1" / "weight.pt"
    weight.parent.mkdir(parents=True)
    weight.write_bytes(b"weight-aa")
    p = source_root / "projects" / "p1"
    payload = json.dumps({"external_weights": [{
        "weight_id": "w-1", "cache_scope": "scope-1", "content_key": "sha-1",
        "local_path": "weight_store/w-1/weight.pt",
        "local_sha256": "", "pretrained_ready": True,
    }], "pretrained_ready": True})
    db = sqlite3.connect(p / "algorithms.sqlite3")
    db.execute("UPDATE algorithm_versions SET payload_json=? WHERE id='v1'", (payload,))
    db.commit()
    db.close()
    finalize_sqlite(p / "algorithms.sqlite3")
    target_root = tmp_path / "p05-weight-target"
    shutil.copytree(source_root, target_root)
    (target_root / "weight_store" / "w-1" / "weight.pt").write_bytes(b"weight-bb")
    source_out = tmp_path / "p05-weight-source-out"
    target_out = tmp_path / "p05-weight-target-out"
    assert run_inventory_or_preflight(
        source_root, source_out, content_check=True, content_max_files=10, content_max_bytes=10240,
    ).exit_code == 0
    assert run_inventory_or_preflight(
        target_root, target_out, content_check=True, content_max_files=10, content_max_bytes=10240,
    ).exit_code == 0
    weight_asset = next(row for row in read_jsonl(source_out / "assets.jsonl") if row["kind"] == "external_weight")
    assert weight_asset["state"]["observed_sha256"] == hashlib.sha256(b"weight-aa").hexdigest()
    cmp_out = tmp_path / "p05-weight-cmp"
    result = run_compare(source_out, target_out, cmp_out)
    assert result.exit_code == EXIT_BLOCKED
    assert any(row["difference_type"] == "CONTENT_DIGEST_CONFLICT" and row["asset_kind"] == "external_weight" for row in read_jsonl(cmp_out / "diff.jsonl"))

    conv_source = tmp_path / "p05-conv-source"
    conv_source.mkdir()
    default_instance(conv_source)
    job_dir = conv_source / "projects" / "p1" / "deployment" / "jobs" / "job-content"
    (job_dir / "artifacts").mkdir(parents=True)
    (job_dir / "job.json").write_text(json.dumps({
        "id": "job-content", "project_id": "p1", "source_id": "version::a::v1",
        "source_trace": {"algorithm_id": "a", "version_id": "v1"},
        "target": "rknn", "resource_id": "res", "status": "done", "stage": "done",
    }), encoding="utf-8")
    (job_dir / "artifacts" / "manifest.json").write_text(json.dumps({"outputs": [{"path": "model.rknn", "sha256": ""}]}), encoding="utf-8")
    (job_dir / "artifacts" / "model.rknn").write_bytes(b"conv-aaa")
    conv_target = tmp_path / "p05-conv-target"
    shutil.copytree(conv_source, conv_target)
    (conv_target / "projects" / "p1" / "deployment" / "jobs" / "job-content" / "artifacts" / "model.rknn").write_bytes(b"conv-bbb")
    conv_source_out = tmp_path / "p05-conv-source-out"
    conv_target_out = tmp_path / "p05-conv-target-out"
    assert run_inventory_or_preflight(
        conv_source, conv_source_out, content_check=True, content_max_files=10, content_max_bytes=10240,
    ).exit_code == 0
    assert run_inventory_or_preflight(
        conv_target, conv_target_out, content_check=True, content_max_files=10, content_max_bytes=10240,
    ).exit_code == 0
    conv_asset = next(row for row in read_jsonl(conv_source_out / "assets.jsonl") if row["kind"] == "conversion_artifact_file")
    assert conv_asset["state"]["observed_sha256"] == hashlib.sha256(b"conv-aaa").hexdigest()
    conv_cmp = tmp_path / "p05-conv-cmp"
    conv_result = run_compare(conv_source_out, conv_target_out, conv_cmp)
    assert conv_result.exit_code == EXIT_BLOCKED
    assert any(row["difference_type"] == "CONTENT_DIGEST_CONFLICT" and row["asset_kind"] == "conversion_artifact_file" for row in read_jsonl(conv_cmp / "diff.jsonl"))


def test_legacy_manifest_without_observed_fields_not_treated_as_verified_MIG_T101(tmp_path):
    root, _out = make_inventory(tmp_path, "p05-legacy")
    legacy_new = tmp_path / "p05-legacy-new"
    assert run_inventory_or_preflight(
        root, legacy_new, content_check=True, content_max_files=10, content_max_bytes=10240,
    ).exit_code == 0
    legacy_target = tmp_path / "p05-legacy-target"
    shutil.copytree(legacy_new, legacy_target)
    for target in (legacy_new, legacy_target):
        def strip(text: str) -> str:
            rows = []
            for line in text.splitlines():
                if not line.strip():
                    continue
                record = json.loads(line)
                state = record.get("state") if isinstance(record.get("state"), dict) else {}
                for key in (
                    "observed_sha256", "observed_size_bytes", "content_check_executed",
                    "content_check_status", "observed_digest_matches_recorded",
                    "historical_identity_status", "physical_bytes_status", "recorded_sha256",
                ):
                    state.pop(key, None)
                record.pop("observed_sha256", None)
                record.pop("observed_size_bytes", None)
                rows.append(json.dumps(record, ensure_ascii=False, sort_keys=True))
            return "\n".join(rows) + ("\n" if rows else "")
        refresh_manifest_file(target, "assets.jsonl", strip)
    cmp_out = tmp_path / "p05-legacy-cmp"
    result = run_compare(legacy_new, legacy_target, cmp_out)
    assert result.exit_code == EXIT_INCOMPLETE
    diffs = read_jsonl(cmp_out / "diff.jsonl")
    assert any(row["difference_type"] == "CONTENT_EVIDENCE_LEGACY_UNVERIFIED" for row in diffs)
    findings = read_jsonl(cmp_out / "findings.jsonl")
    assert any(row["code"] == "CONTENT_EVIDENCE_LEGACY_UNVERIFIED" for row in findings)
    manifest = validate_manifest(cmp_out, require_inventory=False)
    assert manifest["content_comparison"]["status"] == "INCOMPLETE"
    # Old metadata-only manifests (no content-check claim and no new fields)
    # remain compatible within declared metadata scope.
    meta_root, meta_out = make_inventory(tmp_path, "p05-legacy-meta")
    meta_target = tmp_path / "p05-legacy-meta-target"
    shutil.copytree(meta_out, meta_target)
    for target in (meta_out, meta_target):
        def strip_meta(text: str) -> str:
            rows = []
            for line in text.splitlines():
                if not line.strip():
                    continue
                record = json.loads(line)
                state = record.get("state") if isinstance(record.get("state"), dict) else {}
                for key in (
                    "observed_sha256", "observed_size_bytes", "content_check_executed",
                    "content_check_status", "observed_digest_matches_recorded",
                    "historical_identity_status", "physical_bytes_status", "recorded_sha256",
                ):
                    state.pop(key, None)
                record.pop("observed_sha256", None)
                record.pop("observed_size_bytes", None)
                rows.append(json.dumps(record, ensure_ascii=False, sort_keys=True))
            return "\n".join(rows) + ("\n" if rows else "")
        refresh_manifest_file(target, "assets.jsonl", strip_meta)
    meta_cmp = tmp_path / "p05-legacy-meta-cmp"
    meta_result = run_compare(meta_out, meta_target, meta_cmp)
    assert meta_result.exit_code == 0, meta_result
    meta_manifest = validate_manifest(meta_cmp, require_inventory=False)
    assert meta_manifest["content_comparison"]["status"] == "NOT_EXECUTED_METADATA_ONLY"


def test_compare_verifies_actual_findings_summary_and_activity_risk(tmp_path):
    root, out = make_inventory(tmp_path, "audit-health")
    # Append an actual finding without updating findings_summary/audit_result;
    # the written hash/count metadata is refreshed so only content-vs-report
    # consistency catches the mismatch.
    tampered = tmp_path / "audit-health-tampered"
    shutil.copytree(out, tampered)
    def append_error(text: str) -> str:
        record = {
            "code": "INJECTED_ERROR", "severity": "ERROR", "project_id": "p1",
            "asset_kind": "material", "asset_id": "img1", "expected": "x", "observed": "y",
            "evidence_source": "test", "impact": "test",
        }
        return text + json.dumps(record, ensure_ascii=False) + "\n"
    refresh_manifest_file(tampered, "findings.jsonl", append_error)
    cmp_out = tmp_path / "cmp-audit-health"
    result = run_compare(out, tampered, cmp_out)
    assert result.exit_code != 0
    findings = read_jsonl(cmp_out / "findings.jsonl")
    assert any("MANIFEST_AUDIT_INCONSISTENT" in row["code"] or "AUDIT_RESULT" in row["code"] for row in findings)
    # A clean findings stream cannot pass if the manifest declares a migration
    # activity risk (e.g. active execution) not reflected by zero differences.
    risky = tmp_path / "audit-risk-target"
    shutil.copytree(out, risky)
    refresh_manifest_only(risky, lambda m: m.update({
        "activity_risks": ["ACTIVE_EXECUTION"],
        "activity_recommendation": "ACTIVE_EXECUTION",
    }))
    cmp_risk = tmp_path / "cmp-audit-risk"
    result_risk = run_compare(out, risky, cmp_risk)
    assert result_risk.exit_code == EXIT_BLOCKED
    risk_findings = read_jsonl(cmp_risk / "findings.jsonl")
    assert any(row["code"] == "TARGET_AUDIT_BLOCKED" for row in risk_findings)
    manifest = validate_manifest(cmp_risk, require_inventory=False)
    assert manifest["migration_assessment"] == "BLOCKED"


def test_compare_mapping_not_matching_target_remains_unverified(tmp_path):
    def build(root: Path, storage_name: str, out: Path):
        root.mkdir()
        default_instance(root)
        storage_db = root / "storage" / "storage_sources.sqlite3"
        db = sqlite3.connect(storage_db)
        db.execute("UPDATE storage_sources SET config_json=? WHERE id='default_local'", (json.dumps({"root": storage_name}),))
        db.commit()
        db.close()
        finalize_sqlite(storage_db)
        target_folder = root / storage_name / "materials"
        target_folder.mkdir(parents=True)
        shutil.copy2(root / "projects" / "p1" / "materials" / "img1.jpg", target_folder / "img1.jpg")
        assert run_inventory_or_preflight(root, out).exit_code == 0

    build(tmp_path / "map-old", "storage_old", tmp_path / "map-old-out")
    build(tmp_path / "map-new", "storage_new", tmp_path / "map-new-out")
    mapping = tmp_path / "wrong-mapping.json"
    mapping.write_text(json.dumps({
        "version": 1, "source_os": "linux", "target_os": "linux",
        "rules": [{"from": "storage_old", "to": "storage_other"}],
    }), encoding="utf-8")
    cmp_out = tmp_path / "cmp-wrong-map"
    result = run_compare(tmp_path / "map-old-out", tmp_path / "map-new-out", cmp_out, mapping_file=mapping)
    assert result.exit_code == EXIT_INCOMPLETE
    diffs = read_jsonl(cmp_out / "diff.jsonl")
    assert any(row["difference_type"] == "PATH_CHANGE_UNVERIFIED" for row in diffs)
    assert not any(row["difference_type"] == "LEGAL_PATH_CHANGE" for row in diffs)


def test_empty_recorded_digest_actual_content_change_blocks_MIG_T93(tmp_path):
    source_root = tmp_path / "p05-source"
    source_root.mkdir()
    default_instance(source_root)
    p = source_root / "projects" / "p1"
    db = sqlite3.connect(p / "materials.sqlite3")
    db.execute("UPDATE materials SET content_sha256='' WHERE id='img1'")
    db.commit()
    db.close()
    finalize_sqlite(p / "materials.sqlite3")

    target_root = tmp_path / "p05-target"
    shutil.copytree(source_root, target_root)
    target_file = target_root / "projects" / "p1" / "materials" / "img1.jpg"
    assert target_file.stat().st_size == (p / "materials" / "img1.jpg").stat().st_size
    target_file.write_bytes(b"image-two")

    source_out = tmp_path / "p05-source-out"
    target_out = tmp_path / "p05-target-out"
    assert run_inventory_or_preflight(
        source_root, source_out, content_check=True, content_max_files=10, content_max_bytes=10240,
    ).exit_code == 0
    assert run_inventory_or_preflight(
        target_root, target_out, content_check=True, content_max_files=10, content_max_bytes=10240,
    ).exit_code == 0
    cmp_out = tmp_path / "p05-cmp"
    result = run_compare(source_out, target_out, cmp_out)
    assert result.exit_code != 0
    diffs = read_jsonl(cmp_out / "diff.jsonl")
    assert any(row["difference_type"] == "CONTENT_DIGEST_CONFLICT" for row in diffs)


def test_project_registry_real_id_field_and_real_owner_schema_assets(tmp_path):
    root = tmp_path / "registry-root"
    root.mkdir()
    default_instance(root)
    out = tmp_path / "registry-out"
    result = run_inventory_or_preflight(root, out)
    assert result.exit_code == 0
    findings = read_jsonl(out / "findings.jsonl")
    assert not any(row["code"] in {"PROJECT_REGISTRY_INVALID_ENTRY", "PROJECT_META_UNREADABLE"} for row in findings)
    assets = read_jsonl(out / "assets.jsonl")
    project = next(row for row in assets if row["kind"] == "project")
    assert project["id"] == "p1"
    assert project["state"]["registry_present"] is True
    assert project["state"]["meta_present"] is True
