from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from instance_migration_fixture import default_instance, finalize_sqlite  # noqa: E402
from platform_core.instance_migration_audit.manifest import (  # noqa: E402
    ManifestValidationError, validate_manifest,
)
from tools import instance_migration_audit as cli  # noqa: E402


def test_cli_help_works_without_data_dir(capsys):
    with pytest.raises(SystemExit) as error:
        cli.main(["--help"])
    assert error.value.code == 0
    text = capsys.readouterr().out
    assert "inventory" in text and "preflight" in text and "compare" in text
    assert "apply" not in text and "delete" not in text and "restore" not in text and "migrate" not in text


def test_cli_all_commands_on_isolated_fixture(tmp_path, capsys):
    root = tmp_path / "data"
    root.mkdir()
    default_instance(root)
    inv = tmp_path / "inv"
    assert cli.main(["inventory", "--data-dir", str(root), "--output", str(inv), "--deep-check"]) == 0
    manifest = validate_manifest(inv)
    assert manifest["command"] == "inventory"
    assert manifest["deep_check_requested"] is True
    pre = tmp_path / "pre"
    assert cli.main(["preflight", "--data-dir", str(root), "--output", str(pre)]) == 0
    validate_manifest(pre)
    trace = tmp_path / "trace"
    assert cli.main(["trace", "--data-dir", str(root), "--output", str(trace), "--model-version", "p1:a:v1"]) == 0
    validate_manifest(trace)
    mapping = tmp_path / "mapping.json"
    mapping.write_text(json.dumps({
        "version": 1, "source_os": "linux", "target_os": "linux",
        "rules": [{"from": "/data/old", "to": "/data/new"}],
    }), encoding="utf-8")
    path_out = tmp_path / "path"
    assert cli.main(["path-check", "--data-dir", str(root), "--output", str(path_out), "--mapping", str(mapping)]) == 0
    validate_manifest(path_out, require_inventory=False)
    cmp_out = tmp_path / "cmp"
    assert cli.main(["compare", "--source", str(inv), "--target", str(pre), "--output", str(cmp_out)]) == 0
    validate_manifest(cmp_out, require_inventory=False)
    output = capsys.readouterr().out
    assert "status=PASS" in output


def test_cli_content_check_requires_explicit_budget_and_truncation_is_incomplete(tmp_path, capsys):
    root = tmp_path / "data"
    root.mkdir()
    default_instance(root)
    no_budget = tmp_path / "no-budget"
    assert cli.main(["inventory", "--data-dir", str(root), "--output", str(no_budget), "--content-check"]) == 2
    assert not no_budget.exists()
    assert "预算" in capsys.readouterr().err
    max_out = tmp_path / "max-items"
    assert cli.main(["inventory", "--data-dir", str(root), "--output", str(max_out), "--max-items", "1"]) == 3
    manifest = json.loads((max_out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["coverage"]["truncated"] is True
    assert manifest["completed"] is True
    findings = [json.loads(line) for line in (max_out / "findings.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    assert any(row["code"] == "INVENTORY_TRUNCATED" for row in findings)


def test_cli_invalid_page_size_and_missing_selector(tmp_path, capsys):
    root = tmp_path / "data"
    root.mkdir()
    default_instance(root)
    assert cli.main(["inventory", "--data-dir", str(root), "--output", str(tmp_path / "bad"), "--page-size", "0"]) == 2
    assert not (tmp_path / "bad").exists()
    with pytest.raises(SystemExit) as error:
        cli.main(["trace", "--data-dir", str(root), "--output", str(tmp_path / "bad-trace")])
    assert error.value.code == 2
    capsys.readouterr()


def test_cli_interrupt_returns_incomplete_with_manifest(tmp_path, monkeypatch, capsys):
    root = tmp_path / "data"
    root.mkdir()
    default_instance(root)
    from platform_core.instance_migration_audit.inventory import Collector

    def interrupted(self):
        raise KeyboardInterrupt()

    monkeypatch.setattr(Collector, "_collect_task_database", interrupted)
    out = tmp_path / "interrupted"
    assert cli.main(["inventory", "--data-dir", str(root), "--output", str(out)]) == 3
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["completed"] is False
    assert manifest["status"] == "INCOMPLETE"
    with pytest.raises(ManifestValidationError):
        validate_manifest(out)


def test_cli_missing_expected_usage_reports_and_input_isolation_MIG_T118(tmp_path, capsys):
    root = tmp_path / "t118-data"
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

    def snapshot_tree() -> dict[str, str]:
        return {
            str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(root.rglob("*")) if path.is_file()
        }

    before = snapshot_tree()
    pre_out = tmp_path / "t118-pre"
    inv_out = tmp_path / "t118-inv"
    inv_out2 = tmp_path / "t118-inv2"
    model_out = tmp_path / "t118-model"
    material_out = tmp_path / "t118-material"
    task_out = tmp_path / "t118-task"
    cmp_out = tmp_path / "t118-compare"
    assert cli.main(["preflight", "--data-dir", str(root), "--output", str(pre_out)]) == 1
    assert cli.main(["inventory", "--data-dir", str(root), "--output", str(inv_out)]) == 1
    assert cli.main(["inventory", "--data-dir", str(root), "--output", str(inv_out2)]) == 1
    assert cli.main([
        "trace", "--data-dir", str(root), "--output", str(model_out),
        "--model-version", "p1:a:v1",
    ]) == 1
    assert cli.main([
        "trace", "--data-dir", str(root), "--output", str(task_out),
        "--task", "task-done",
    ]) == 1
    assert cli.main([
        "trace", "--data-dir", str(root), "--output", str(material_out),
        "--material", "p1:img1",
    ]) == 1
    assert cli.main([
        "compare", "--source", str(inv_out), "--target", str(inv_out2),
        "--output", str(cmp_out),
    ]) == 1
    capsys.readouterr()
    for out in (pre_out, inv_out, inv_out2, model_out, task_out, material_out):
        findings = [
            json.loads(line) for line in (out / "findings.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        assert any(row["code"] == "TRAINING_USAGE_EXPECTED_ROW_MISSING" for row in findings), out
        manifest = validate_manifest(out)
        assert manifest["audit_result"]["status"] == "BLOCKED"
        assert manifest["audit_result"]["exit_code"] == 1
        summary = (out / "summary.md").read_text(encoding="utf-8")
        assert "**BLOCKED**（exit=1）" in summary
        assert "TRAINING_USAGE_EXPECTED_ROW_MISSING" in summary
        relationships = [
            json.loads(line) for line in (out / "relationships.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        assert not any(
            row["relation"] == "task_uses_material" and row["from_id"] == "task-done"
            and row["to_id"] == "p1:img1"
            for row in relationships
        ), out
    compare_manifest = validate_manifest(cmp_out, require_inventory=False)
    assert compare_manifest["diff_count"] == 0
    assert compare_manifest["migration_assessment"] == "BLOCKED"
    assert compare_manifest["audit_result"]["status"] == "BLOCKED"
    assert compare_manifest["audit_result"]["exit_code"] == 1
    assert compare_manifest["source_audit"]["health"] == "BLOCKED"
    assert compare_manifest["target_audit"]["health"] == "BLOCKED"
    compare_summary = (cmp_out / "summary.md").read_text(encoding="utf-8")
    assert "**BLOCKED**（exit=1）" in compare_summary
    assert "迁移验收结论：**BLOCKED**" in compare_summary
    after = snapshot_tree()
    assert after == before
    assert not any(name.endswith(("-wal", "-shm", "-journal")) for name in after)
