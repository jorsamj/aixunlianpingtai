from __future__ import annotations

import hashlib
import json
import os
import socket
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from instance_migration_fixture import (  # noqa: E402
    create_project, default_instance, finalize_sqlite, seed_materials,
    seed_storage, write_meta,
)
from platform_core.instance_migration_audit import (  # noqa: E402
    EXIT_BLOCKED, EXIT_INCOMPLETE, EXIT_TOOL_ERROR,
    run_inventory_or_preflight,
)
from platform_core.instance_migration_audit.io import (  # noqa: E402
    AuditError, PathSafetyError, redact_value, require_root, safe_join,
)
from platform_core.instance_migration_audit.manifest import (  # noqa: E402
    ManifestValidationError, validate_manifest,
)
from platform_core.instance_migration_audit.path_checks import (  # noqa: E402
    classify_path, load_mapping_file, preview_path, validate_mapping_rules,
)
from tools import instance_migration_audit as cli  # noqa: E402


def snapshot_tree(root: Path) -> dict[str, tuple[int, str]]:
    result = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            data = path.read_bytes()
            result[str(path.relative_to(root))] = (len(data), hashlib.sha256(data).hexdigest())
    return result


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_requires_explicit_data_dir_and_does_not_use_default(monkeypatch, tmp_path):
    monkeypatch.setenv("MC_TRAIN_DATA_DIR", str(tmp_path / "real-looking"))
    with pytest.raises(AuditError) as error:
        require_root(None)
    assert error.value.code == "DATA_DIR_UNSPECIFIED"
    assert error.value.exit_code == EXIT_TOOL_ERROR
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["inventory", "--output", str(tmp_path / "out")])
    assert exit_info.value.code == 2
    assert not (tmp_path / "out").exists()
    assert not (tmp_path / "real-looking").exists()


def test_missing_root_is_reported_without_creation(tmp_path, capsys):
    missing = tmp_path / "missing-root"
    out = tmp_path / "out"
    code = cli.main(["inventory", "--data-dir", str(missing), "--output", str(out)])
    assert code == EXIT_INCOMPLETE
    assert not missing.exists()
    assert not out.exists()
    assert "不存在" in capsys.readouterr().err


def test_empty_directory_is_not_initialized_or_passed(tmp_path):
    root = tmp_path / "empty"
    root.mkdir()
    before = sorted(root.iterdir())
    result = run_inventory_or_preflight(root, tmp_path / "out")
    assert result.exit_code == EXIT_INCOMPLETE
    assert sorted(root.iterdir()) == before
    findings = read_jsonl(tmp_path / "out" / "findings.jsonl")
    assert any(row["code"] == "EMPTY_INSTANCE" for row in findings)
    manifest = validate_manifest(tmp_path / "out")
    assert manifest["coverage"]["complete"] is False


def test_normal_minimal_inventory_and_readonly_preservation(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    default_instance(root)
    before = snapshot_tree(root)
    out = tmp_path / "out"
    result = run_inventory_or_preflight(root, out)
    assert result.exit_code == 0, result
    assert result.counts["assets"] > 0
    assert snapshot_tree(root) == before
    assert not any(p.name.endswith(("-wal", "-shm", "-journal")) for p in root.rglob("*"))
    manifest = validate_manifest(out)
    assert manifest["completed"] is True
    assert manifest["status"] == "COMPLETE"
    assert manifest["coverage"]["complete"] is True
    assert manifest["runtime_restore_verified"] == "NOT_VERIFIED"
    assert manifest["hardware_verification"] == "HARDWARE_PENDING"
    assets = read_jsonl(out / "assets.jsonl")
    material = next(row for row in assets if row["kind"] == "material")
    assert material["evidence"]["bytes_verified"] == "NOT_VERIFIED"
    assert material["evidence"]["recorded_digest_consistent"] == "PASS"
    relationships = read_jsonl(out / "relationships.jsonl")
    assert any(row["relation"] == "task_uses_material" and row["qualifier"]["role"] == "train" for row in relationships)


def test_missing_database_is_reported_not_created(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    project = create_project(root, "p1")
    write_meta(project)
    seed_storage(root)
    before = sorted(p.name for p in project.iterdir())
    result = run_inventory_or_preflight(root, tmp_path / "out")
    assert result.exit_code == EXIT_BLOCKED
    assert sorted(p.name for p in project.iterdir()) == before
    assert not (project / "materials.sqlite3").exists()
    findings = read_jsonl(tmp_path / "out" / "findings.jsonl")
    assert any(row["code"] == "DB_MISSING" for row in findings)


def test_corrupt_database_is_blocked_and_not_repaired(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    project = create_project(root, "p1")
    write_meta(project)
    seed_storage(root)
    corrupt = project / "materials.sqlite3"
    corrupt.write_bytes(b"this is not sqlite")
    before = hashlib.sha256(corrupt.read_bytes()).hexdigest()
    result = run_inventory_or_preflight(root, tmp_path / "out")
    assert result.exit_code == EXIT_BLOCKED
    assert hashlib.sha256(corrupt.read_bytes()).hexdigest() == before
    findings = read_jsonl(tmp_path / "out" / "findings.jsonl")
    assert any(row["code"] == "DB_CORRUPT" for row in findings)


def test_unsupported_schema_is_not_upgraded(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    project = create_project(root, "p1")
    write_meta(project)
    seed_storage(root)
    seed_materials(project, materials=[])
    db = sqlite3.connect(project / "materials.sqlite3")
    db.execute("PRAGMA user_version=999")
    db.commit()
    db.close()
    result = run_inventory_or_preflight(root, tmp_path / "out")
    assert result.exit_code == EXIT_BLOCKED
    check = sqlite3.connect(project / "materials.sqlite3")
    assert check.execute("PRAGMA user_version").fetchone()[0] == 999
    check.close()
    findings = read_jsonl(tmp_path / "out" / "findings.jsonl")
    assert any(row["code"] == "DB_SCHEMA_UNSUPPORTED" for row in findings)


def test_wal_or_sidecar_is_refused_before_open_without_source_writes(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    project = create_project(root, "p1")
    write_meta(project)
    seed_storage(root)
    path = project / "materials.sqlite3"
    writer = sqlite3.connect(path)
    writer.execute("PRAGMA journal_mode=WAL")
    writer.execute("CREATE TABLE materials(id TEXT PRIMARY KEY)")
    writer.execute("INSERT INTO materials VALUES('x')")
    writer.commit()
    # keep writer open so WAL/SHM sidecars exist and are active
    before_files = sorted(p.name for p in project.iterdir())
    before_db = hashlib.sha256(path.read_bytes()).hexdigest()
    try:
        result = run_inventory_or_preflight(root, tmp_path / "out")
        after_run_db = hashlib.sha256(path.read_bytes()).hexdigest()
        after_run_files = sorted(p.name for p in project.iterdir())
    finally:
        writer.close()
    assert result.exit_code == EXIT_BLOCKED
    assert before_db == after_run_db
    assert after_run_files == before_files
    findings = read_jsonl(tmp_path / "out" / "findings.jsonl")
    assert any(row["code"] in {"WAL_OR_SIDECAR_UNVERIFIED", "DB_SCHEMA_UNSUPPORTED"} for row in findings)


def test_frozen_copy_declaration_allows_static_wal_header_without_sidecars(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    project = create_project(root, "p1")
    write_meta(project)
    seed_storage(root)
    path = project / "materials.sqlite3"
    seed_materials(project, materials=[])
    db = sqlite3.connect(path)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("CREATE TABLE t(x)")
    db.commit()
    db.close()
    # remove any sidecars; WAL header remains, ordinary audit refuses, a
    # declared isolated frozen copy is allowed.
    for suffix in ("-wal", "-shm", "-journal"):
        sidecar = Path(str(path) + suffix)
        if sidecar.exists():
            sidecar.unlink()
    default_result = run_inventory_or_preflight(root, tmp_path / "out-default")
    assert default_result.exit_code == EXIT_BLOCKED
    frozen_result = run_inventory_or_preflight(root, tmp_path / "out-frozen", frozen_copy=True)
    assert frozen_result.exit_code in {EXIT_BLOCKED, EXIT_INCOMPLETE}
    manifest = validate_manifest(tmp_path / "out-frozen")
    assert manifest["frozen_copy_declared"] is True
    frozen_findings = read_jsonl(tmp_path / "out-frozen" / "findings.jsonl")
    assert not any(row["code"] == "WAL_OR_SIDECAR_UNVERIFIED" for row in frozen_findings)


def test_journal_sidecar_is_refused_before_open(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    project = create_project(root, "p1")
    write_meta(project)
    seed_storage(root)
    path = project / "materials.sqlite3"
    seed_materials(project, materials=[])
    journal = Path(str(path) + "-journal")
    journal.write_bytes(b"journal-pending")
    before = sorted(p.name for p in project.iterdir())
    result = run_inventory_or_preflight(root, tmp_path / "out")
    assert result.exit_code == EXIT_BLOCKED
    assert sorted(p.name for p in project.iterdir()) == before
    findings = read_jsonl(tmp_path / "out" / "findings.jsonl")
    assert any(row["code"] == "WAL_OR_SIDECAR_UNVERIFIED" for row in findings)


def test_source_change_during_check_is_detected(tmp_path, monkeypatch):
    root = tmp_path / "data"
    root.mkdir()
    default_instance(root)
    db_path = root / "projects" / "p1" / "materials.sqlite3"
    from platform_core.instance_migration_audit.inventory import Collector

    original = Collector._collect_task_database

    def mutating(self):
        original(self)
        info = os.stat(db_path)
        os.utime(db_path, ns=(info.st_atime_ns, info.st_mtime_ns + 2_000_000_000))

    monkeypatch.setattr(Collector, "_collect_task_database", mutating)
    result = run_inventory_or_preflight(root, tmp_path / "out")
    assert result.exit_code == EXIT_BLOCKED
    findings = read_jsonl(tmp_path / "out" / "findings.jsonl")
    assert any(row["code"] == "SOURCE_CHANGED_DURING_READ" for row in findings)
    manifest = validate_manifest(tmp_path / "out")
    assert manifest["consistency"]["state"] == "CHANGED_DURING_READ"


def test_path_classification_mapping_conflicts_and_escape(tmp_path):
    assert classify_path("/data/old/root/a.jpg")["kind"] == "posix_absolute"
    assert classify_path(r"D:\data\old\a.jpg")["kind"] == "windows_absolute"
    assert classify_path(r"\\nas\share\a.jpg")["kind"] == "unc"
    assert classify_path("https://example.invalid/a.jpg")["kind"] == "url"
    assert classify_path("materials/a.jpg")["kind"] == "relative"
    assert classify_path("../outside.jpg")["kind"] == "unsafe_relative"
    with pytest.raises(PathSafetyError):
        safe_join(tmp_path, "../outside")
    with pytest.raises(PathSafetyError):
        safe_join(tmp_path, "/etc/passwd")
    mapping = {
        "version": 1, "source_os": "linux", "target_os": "linux",
        "rules": [
            {"from": "/data/old", "to": "/data/new"},
            {"from": "/data/old/sub", "to": "/data/alt"},
            {"from": "/mnt/nas", "to": "/data/new"},
        ],
    }
    mapping_path = tmp_path / "mapping.json"
    mapping_path.write_text(json.dumps(mapping), encoding="utf-8")
    loaded = load_mapping_file(mapping_path)
    findings = validate_mapping_rules(loaded)
    assert any(row["code"] == "PATH_MAPPING_TARGET_CONFLICT" for row in findings)
    assert any(row["code"] == "PATH_MAPPING_PREFIX_OVERLAP" for row in findings)
    preview, issues = preview_path("/data/old/sub/a.jpg", loaded)
    assert preview["status"] == "MAPPED"
    assert preview["target"] == "/data/alt/a.jpg"
    preview_plain, _ = preview_path("/data/old/other/a.jpg", loaded)
    assert preview_plain["target"] == "/data/new/other/a.jpg"
    preview_win, _ = preview_path(r"D:\models\a.pt", {"version": 1, "source_os": "windows", "target_os": "windows", "rules": []})
    assert preview_win["status"] == "UNMAPPED_ABSOLUTE"


def test_mapping_findings_and_path_check_report(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    default_instance(root)
    mapping = tmp_path / "mapping.json"
    mapping.write_text(json.dumps({
        "version": 1, "source_os": "linux", "target_os": "linux",
        "rules": [
            {"from": "/data/old", "to": "/data/new"},
            {"from": "/mnt/nas", "to": "/data/new"},
        ],
    }), encoding="utf-8")
    result = run_inventory_or_preflight(root, tmp_path / "out", mapping_file=mapping, preflight=True)
    assert result.exit_code == EXIT_BLOCKED
    findings = read_jsonl(tmp_path / "out" / "findings.jsonl")
    assert any(row["code"] == "PATH_MAPPING_TARGET_CONFLICT" for row in findings)


def test_output_inside_source_and_existing_output_rejected(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    default_instance(root)
    before = snapshot_tree(root)
    out_inside = root / "report"
    code = cli.main(["inventory", "--data-dir", str(root), "--output", str(out_inside)])
    assert code == EXIT_TOOL_ERROR
    assert not out_inside.exists()
    assert snapshot_tree(root) == before
    out = tmp_path / "existing-out"
    out.mkdir()
    (out / "old.txt").write_text("keep", encoding="utf-8")
    code = cli.main(["inventory", "--data-dir", str(root), "--output", str(out)])
    assert code == EXIT_TOOL_ERROR
    assert (out / "old.txt").read_text(encoding="utf-8") == "keep"
    assert not (out / "manifest.json").exists()


def test_content_check_budget_exceeded_and_success(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    default_instance(root)
    result = run_inventory_or_preflight(
        root, tmp_path / "out-budget",
        content_check=True, content_max_files=1, content_max_bytes=1,
    )
    assert result.exit_code == EXIT_INCOMPLETE
    findings = read_jsonl(tmp_path / "out-budget" / "findings.jsonl")
    assert any(row["code"] == "CONTENT_CHECK_BUDGET_EXCEEDED" for row in findings)
    assets = read_jsonl(tmp_path / "out-budget" / "assets.jsonl")
    material = next(row for row in assets if row["kind"] == "material")
    assert material["evidence"]["bytes_verified"] == "NOT_VERIFIED"
    result_ok = run_inventory_or_preflight(
        root, tmp_path / "out-ok",
        content_check=True, content_max_files=10, content_max_bytes=100000,
    )
    assert result_ok.exit_code == 0
    assets_ok = read_jsonl(tmp_path / "out-ok" / "assets.jsonl")
    material_ok = next(row for row in assets_ok if row["kind"] == "material")
    assert material_ok["evidence"]["bytes_verified"] == "PASS"


def test_redaction_removes_secret_values_and_keeps_authorization_flag(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    default_instance(root)
    secret = "SUPER-SECRET-VALUE-123"
    (root / "deploy_resources.json").write_text(json.dumps([{
        "id": "res-1", "mode": "remote", "api_key": secret,
        "base_url": f"https://user:{secret}@example.invalid/api?token={secret}",
    }]), encoding="utf-8")
    result = run_inventory_or_preflight(root, tmp_path / "out")
    for name in ("assets.jsonl", "relationships.jsonl", "findings.jsonl", "summary.md", "manifest.json"):
        text = (tmp_path / "out" / name).read_text(encoding="utf-8")
        assert secret not in text
    findings = read_jsonl(tmp_path / "out" / "findings.jsonl")
    assert all(isinstance(row.get("requires_authorization"), bool) for row in findings)


def test_offline_run_does_not_use_network_or_subprocess(tmp_path, monkeypatch):
    root = tmp_path / "data"
    root.mkdir()
    default_instance(root)

    def blocked(*args, **kwargs):
        raise AssertionError("offline audit must not use network/process")

    monkeypatch.setattr(socket, "socket", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(subprocess, "Popen", blocked)
    result = run_inventory_or_preflight(root, tmp_path / "out")
    assert result.exit_code == 0


def test_interrupted_inventory_marks_manifest_incomplete(tmp_path, monkeypatch):
    root = tmp_path / "data"
    root.mkdir()
    default_instance(root)
    from platform_core.instance_migration_audit.inventory import Collector

    def interrupted(self, *args, **kwargs):
        raise KeyboardInterrupt()

    monkeypatch.setattr(Collector, "_collect_algorithms", interrupted)
    result = run_inventory_or_preflight(root, tmp_path / "out")
    assert result.exit_code == EXIT_INCOMPLETE
    manifest = json.loads((tmp_path / "out" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["completed"] is False
    assert manifest["status"] == "INCOMPLETE"
    with pytest.raises(ManifestValidationError):
        validate_manifest(tmp_path / "out")


def test_bounded_directory_listing_n_minus_one_n_n_plus_one(tmp_path):
    from platform_core.instance_migration_audit.io import list_dir_bounded
    root = tmp_path / "dir-root"
    root.mkdir()
    sub = root / "entries"
    sub.mkdir()
    for count in (2, 3, 4):
        for item in list(sub.iterdir()):
            item.unlink()
        for index in range(count):
            (sub / f"{index:02d}.txt").write_text("x", encoding="utf-8")
        listing = list_dir_bounded(sub, root, limit=3)
        assert listing.error == ""
        assert listing.links_skipped == 0
        if count <= 3:
            assert listing.truncated is False
            assert len(listing.items) == count
        else:
            assert listing.truncated is True
            assert len(listing.items) == 3


def test_directory_errors_and_links_are_not_silent_empty(tmp_path, monkeypatch):
    from platform_core.instance_migration_audit import io as audit_io
    root = tmp_path / "dir-root"
    root.mkdir()
    sub = root / "entries"
    sub.mkdir()
    (sub / "a.txt").write_text("a", encoding="utf-8")
    original_is_link = audit_io.is_link_like

    def fake_link(path):
        if Path(path).name == "a.txt":
            return True
        return original_is_link(path)

    monkeypatch.setattr(audit_io, "is_link_like", fake_link)
    listing = audit_io.list_dir_bounded(sub, root, limit=10)
    assert listing.links_skipped == 1
    assert listing.items == []
    # permission/read failure must be explicit error, not normal empty list
    def denied(path):
        raise PermissionError("denied")

    monkeypatch.setattr(audit_io.os, "scandir", denied)
    failed = audit_io.list_dir_bounded(sub, root, limit=10)
    assert failed.error == "PERMISSION_DENIED"
    assert failed.exists is True


def test_inventory_directory_truncation_and_link_enters_coverage_and_findings(tmp_path, monkeypatch):
    root = tmp_path / "trunc-root"
    root.mkdir()
    default_instance(root)
    from platform_core.instance_migration_audit import inventory as inventory_module
    original = inventory_module.list_dir_bounded

    def capped(directory, root_arg, *, limit=2000):
        if Path(directory).name == "projects":
            return original(directory, root_arg, limit=0)
        return original(directory, root_arg, limit=limit)

    monkeypatch.setattr(inventory_module, "list_dir_bounded", capped)
    out = tmp_path / "trunc-out"
    result = run_inventory_or_preflight(root, out)
    assert result.exit_code == EXIT_INCOMPLETE
    found = read_jsonl(out / "findings.jsonl")
    assert any(row["code"] == "DIRECTORY_TRUNCATED" for row in found)
    assert any(row["code"] == "INVENTORY_TRUNCATED" for row in found)
    manifest = validate_manifest(out)
    assert manifest["coverage"]["truncated"] is True
    assert "projects" in manifest["coverage"]["truncated_sections"]


def test_inventory_directory_unreadable_and_link_rejected_enter_coverage(tmp_path, monkeypatch):
    from platform_core.instance_migration_audit import inventory as inventory_module
    from platform_core.instance_migration_audit.io import DirListing
    root = tmp_path / "dir-error-root"
    root.mkdir()
    default_instance(root)
    original = inventory_module.list_dir_bounded

    for kind, error, links in (
        ("unreadable", "PERMISSION_DENIED", 0),
        ("link", "LINK_REJECTED", 1),
    ):
        def capped(directory, root_arg, *, limit=2000, _kind=kind, _error=error, _links=links):
            if Path(directory).name == "projects":
                return DirListing(items=[], error=_error, links_skipped=_links, exists=True)
            return original(directory, root_arg, limit=limit)

        monkeypatch.setattr(inventory_module, "list_dir_bounded", capped)
        out = tmp_path / f"dir-error-out-{kind}"
        result = run_inventory_or_preflight(root, out)
        assert result.exit_code in {EXIT_BLOCKED, EXIT_INCOMPLETE}
        found = read_jsonl(out / "findings.jsonl")
        code = "DIRECTORY_UNREADABLE" if kind == "unreadable" else "DIRECTORY_LINK_REJECTED"
        assert any(row["code"] == code for row in found), (kind, found)
        manifest = validate_manifest(out)
        assert manifest["coverage"]["complete"] is False
        assert "projects" in manifest["coverage"]["unsupported_sections"]
        monkeypatch.undo()


def test_path_check_directory_truncation_and_unreadable_are_not_silent(tmp_path, monkeypatch):
    from platform_core.instance_migration_audit import path_audit as path_audit_module
    from platform_core.instance_migration_audit.io import DirListing
    run_path_check = path_audit_module.run_path_check

    def codes(out_dir: Path) -> set[str]:
        return {row["code"] for row in read_jsonl(out_dir / "findings.jsonl")}

    mapping = tmp_path / "dir-mapping.json"
    mapping.write_text(json.dumps({"version": 1, "source_os": "linux", "target_os": "linux", "rules": []}), encoding="utf-8")
    root = tmp_path / "path-dir-error"
    root.mkdir()
    default_instance(root)
    original = path_audit_module.list_dir_bounded

    def truncated_projects(directory, root_arg, *, limit=2000):
        if Path(directory).name == "projects":
            return DirListing(items=[], truncated=True, error="", links_skipped=0, exists=True)
        return original(directory, root_arg, limit=limit)

    monkeypatch.setattr(path_audit_module, "list_dir_bounded", truncated_projects)
    out_trunc = tmp_path / "path-dir-trunc-out"
    result_trunc = run_path_check(root, out_trunc, mapping_file=mapping)
    assert result_trunc.exit_code == EXIT_INCOMPLETE
    assert "PATH_SOURCE_TRUNCATED" in codes(out_trunc)
    trunc_manifest = json.loads((out_trunc / "manifest.json").read_text(encoding="utf-8"))
    assert trunc_manifest["coverage"]["truncated"] is True
    assert trunc_manifest["coverage"]["complete"] is False

    def unreadable_projects(directory, root_arg, *, limit=2000):
        if Path(directory).name == "projects":
            return DirListing(items=[], error="PERMISSION_DENIED", links_skipped=0, exists=True)
        return original(directory, root_arg, limit=limit)

    monkeypatch.setattr(path_audit_module, "list_dir_bounded", unreadable_projects)
    out_err = tmp_path / "path-dir-error-out"
    result_err = run_path_check(root, out_err, mapping_file=mapping)
    assert result_err.exit_code in {EXIT_BLOCKED, EXIT_INCOMPLETE}
    assert "PATH_SOURCE_DIRECTORY_UNREADABLE" in codes(out_err)
    err_manifest = json.loads((out_err / "manifest.json").read_text(encoding="utf-8"))
    assert err_manifest["coverage"]["complete"] is False


def test_streaming_sorter_multipass_merge_and_bounded_collector_state(tmp_path):
    from platform_core.instance_migration_audit.manifest import StreamingSorter
    work = tmp_path / "sorter"
    sorter = StreamingSorter(work, "demo", chunk_records=1, max_open=2)
    try:
        for index in (3, 1, 5, 2, 4):
            sorter.add({"stable_key": f"k{index}", "v": index})
        rows = list(sorter.sorted_records())
        assert [row["stable_key"] for row in rows] == ["k1", "k2", "k3", "k4", "k5"]
        assert [row["v"] for row in rows] == [1, 2, 3, 4, 5]
    finally:
        sorter.cleanup()
    root = tmp_path / "bounded-root"
    root.mkdir()
    default_instance(root)
    from platform_core.instance_migration_audit.inventory import Collector, Filters
    from platform_core.instance_migration_audit.manifest import ManifestOutput
    output = ManifestOutput(tmp_path / "bounded-out", source_root=root, command="inventory")
    collector = Collector(root, output, command="inventory", filters=Filters(), page_size=1)
    # Verify no unbounded full-record caches are retained on the collector.
    for removed in (
        "task_rows", "version_keys", "version_refs", "snapshot_ids_by_project",
        "known_task_ids", "formal_commit_rows", "artifact_ids",
        "candidate_task_ids", "external_weight_keys", "_path_findings_seen",
        "version_ids_by_project", "version_exists_by_project",
    ):
        assert not hasattr(collector, removed), removed
    result = collector.collect()
    assert result.exit_code == 0
    assert len(collector._version_exists_cache) <= 512
    assert len(collector._artifact_exists_cache) <= 512
    assert len(collector._path_findings_recent) <= 256


def test_manifest_id_must_exist_nonempty_and_canonical_sha256(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    default_instance(root)
    out = tmp_path / "out"
    assert run_inventory_or_preflight(root, out).exit_code == 0
    original = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert isinstance(original.get("manifest_id"), str) and len(original["manifest_id"]) == 64
    for bad in ("", None, "   ", "0" * 63, "G" * 64, " " + "0" * 64, "0" * 65):
        tampered = json.loads(json.dumps(original))
        tampered["manifest_id"] = bad
        (out / "manifest.json").write_text(json.dumps(tampered), encoding="utf-8")
        with pytest.raises(ManifestValidationError):
            validate_manifest(out)
    missing = json.loads(json.dumps(original))
    missing.pop("manifest_id", None)
    (out / "manifest.json").write_text(json.dumps(missing), encoding="utf-8")
    with pytest.raises(ManifestValidationError):
        validate_manifest(out)


def test_manifest_rejects_bad_paths_and_tampered_files(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    default_instance(root)
    out = tmp_path / "out"
    result = run_inventory_or_preflight(root, out)
    assert result.exit_code == 0
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    # illegal relative file name
    tampered = json.loads(json.dumps(manifest))
    tampered["files"]["../evil.jsonl"] = {"name": "../evil.jsonl", "records": 0, "bytes": 0, "sha256": "", "completed": True}
    (out / "manifest.json").write_text(json.dumps(tampered), encoding="utf-8")
    with pytest.raises(ManifestValidationError) as error:
        validate_manifest(out)
    assert any("MANIFEST_FILE_NAME_INVALID" in issue for issue in error.value.issues)
    # restore manifest and truncate assets
    (out / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    data = (out / "assets.jsonl").read_text(encoding="utf-8")
    (out / "assets.jsonl").write_text(data[: max(1, len(data) // 2)], encoding="utf-8")
    with pytest.raises(ManifestValidationError):
        validate_manifest(out)
