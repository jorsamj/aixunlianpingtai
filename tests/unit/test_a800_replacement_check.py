import json
import sqlite3
from pathlib import Path

from tools.a800_replacement_check import main


def test_a800_check_reports_integrity_and_never_writes(tmp_path, capsys):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "VERSION").write_text("42.24.615", encoding="utf-8")
    data = tmp_path / "data"
    (data / "tasks.sqlite3").parent.mkdir(parents=True)
    sqlite3.connect(data / "tasks.sqlite3").close()
    backup = data / "migration_center" / "backups" / "t1" / "p1"
    backup.mkdir(parents=True)
    (backup / "materials.sqlite3").write_bytes(b"backup")
    checkpoint = data / "migration_center" / "t1.json"
    checkpoint.write_text(json.dumps({"task_id": "t1", "completed": {"p1": {}}, "failed": {}}), encoding="utf-8")
    (data / "projects" / "p1").mkdir(parents=True)
    output = tmp_path / "report.json"
    code = main([
        "--repo", str(repo), "--data-dir", str(data), "--output", str(output),
    ])
    assert code == 0
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["version"] == "42.24.615"
    assert report["writes_performed"] is False
    assert report["migration_backup_bytes"] == 6
    assert report["migration_checkpoint_count"] == 1
    assert report["migration_latest_checkpoint"]["completed"] == 1
    assert report["hardware_status"] == "HARDWARE_PENDING"
    assert report["migration_dsn_configured"] is False
    assert report["migration_dsn_scheme"] == ""
    assert report["ready_for_replacement_preflight"] is True


def test_a800_check_fails_on_corrupt_database(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "VERSION").write_text("42.24.615", encoding="utf-8")
    data = tmp_path / "data"
    data.mkdir()
    (data / "tasks.sqlite3").write_bytes(b"not a sqlite database")
    assert main(["--repo", str(repo), "--data-dir", str(data)]) == 2


def test_a800_check_rejects_corrupt_current_task_database_with_healthy_legacy_database(tmp_path, monkeypatch):
    from tools import a800_replacement_check as tool

    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "VERSION.txt").write_text(tool.EXPECTED_VERSION, encoding="utf-8")
    data = tmp_path / "data"
    (data / "projects" / "p1").mkdir(parents=True)
    canonical = data / "task_runtime" / "tasks.sqlite3"
    canonical.parent.mkdir()
    canonical.write_bytes(b"invalid current task database")
    sqlite3.connect(data / "tasks.sqlite3").close()
    monkeypatch.delenv("MC_MIGRATION_POSTGRES_DSN", raising=False)
    monkeypatch.setattr(tool, "environment_inventory", lambda *_args: {"ready": False})

    report = tool.inventory(data, repo)

    assert report["ready_for_replacement_preflight"] is False
    assert any(Path(entry["path"]) == canonical and not entry["ok"] for entry in report["control_databases"])
    assert canonical.read_bytes() == b"invalid current task database"


def test_a800_check_reports_dsn_scheme_without_credentials(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "VERSION").write_text("42.24.615", encoding="utf-8")
    data = tmp_path / "data"
    data.mkdir()
    (data / "projects" / "p1").mkdir(parents=True)
    monkeypatch.setenv("MC_MIGRATION_POSTGRES_DSN", "postgresql://user:secret@db.example/app")
    output = tmp_path / "report.json"
    assert main(["--repo", str(repo), "--data-dir", str(data), "--output", str(output)]) == 0
    text = output.read_text(encoding="utf-8")
    assert "postgresql" in text
    assert "secret" not in text


def test_a800_check_blocks_on_failed_migration_or_invalid_dsn(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "VERSION").write_text("42.24.615", encoding="utf-8")
    data = tmp_path / "data"
    data.mkdir()
    checkpoint = data / "migration_center" / "t1.json"
    checkpoint.parent.mkdir(parents=True)
    checkpoint.write_text(json.dumps({"task_id": "t1", "completed": {}, "failed": {"p1": "boom"}}), encoding="utf-8")
    assert main(["--repo", str(repo), "--data-dir", str(data)]) == 2
    checkpoint.write_text(json.dumps({"task_id": "t1", "completed": {"p1": {}}, "failed": {}}), encoding="utf-8")
    monkeypatch.setenv("MC_MIGRATION_POSTGRES_DSN", "mysql://user:secret@db/app")
    assert main(["--repo", str(repo), "--data-dir", str(data)]) == 2


def test_a800_check_blocks_a_mismatched_version(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "VERSION").write_text("42.24.591", encoding="utf-8")
    data = tmp_path / "data"
    data.mkdir()
    output = tmp_path / "report.json"
    assert main(["--repo", str(repo), "--data-dir", str(data), "--output", str(output)]) == 2
    assert '"version_matches": false' in output.read_text(encoding="utf-8")


def test_a800_check_reads_version_txt(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "VERSION.txt").write_text("42.24.615", encoding="utf-8")
    data = tmp_path / "data"
    data.mkdir()
    (data / "projects" / "p1").mkdir(parents=True)
    output = tmp_path / "report.json"
    assert main(["--repo", str(repo), "--data-dir", str(data), "--output", str(output)]) == 0
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["version"] == "42.24.615"
    assert report["version_matches"] is True


def test_a800_check_reads_the_real_repository_version(tmp_path):
    from tools.a800_replacement_check import EXPECTED_VERSION
    repo = Path(__file__).resolve().parents[2]
    data = tmp_path / "data"
    data.mkdir()
    output = tmp_path / "report.json"
    assert main(["--repo", str(repo), "--data-dir", str(data), "--output", str(output)]) == 2
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["version"] == EXPECTED_VERSION
    assert report["version_matches"] is True


def test_a800_sequence_blocks_the_migration_step_without_a_postgres_dsn(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "VERSION.txt").write_text("42.24.615", encoding="utf-8")
    data = tmp_path / "data"
    (data / "projects" / "p1").mkdir(parents=True)
    monkeypatch.setenv("MC_MIGRATION_POSTGRES_DSN", "mysql://user:secret@db/app")
    output = tmp_path / "report.json"
    main(["--repo", str(repo), "--data-dir", str(data), "--output", str(output)])
    report = json.loads(output.read_text(encoding="utf-8"))
    steps = {row["step"]: row for row in report["replacement_sequence"]}
    assert steps["history-migration"]["ready"] is False
    assert "PostgreSQL DSN" in steps["history-migration"]["blocked_reason"]
    assert "--run-history-migration" in steps["history-migration"]["command"]
    assert steps["code-switch-and-health"]["ready"] is False
    assert report["replacement_sequence_ready"] is False


def test_a800_sequence_marks_a_failed_checkpoint_as_a_drain_blocker(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "VERSION.txt").write_text("42.24.615", encoding="utf-8")
    data = tmp_path / "data"
    (data / "projects" / "p1").mkdir(parents=True)
    checkpoint = data / "migration_center" / "t1.json"
    checkpoint.parent.mkdir(parents=True)
    checkpoint.write_text(
        json.dumps({"task_id": "t1", "completed": {}, "failed": {"p1": "boom"}}),
        encoding="utf-8",
    )
    output = tmp_path / "report.json"
    main(["--repo", str(repo), "--data-dir", str(data), "--output", str(output)])
    report = json.loads(output.read_text(encoding="utf-8"))
    steps = {row["step"]: row for row in report["replacement_sequence"]}
    assert steps["drain-and-verify-idle"]["ready"] is False
    assert "failed projects" in steps["drain-and-verify-idle"]["blocked_reason"]
    assert steps["rollback"]["ready"] is True

def test_gpu_inventory_parses_nvidia_smi(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from tools import a800_replacement_check as tool

    monkeypatch.setattr(tool.shutil, "which", lambda _name: "/usr/bin/nvidia-smi")
    monkeypatch.setattr(
        tool.subprocess, "run",
        lambda *_args, **_kwargs: SimpleNamespace(
            returncode=0, stdout="NVIDIA A800, 535.104, 81920 MiB\n", stderr="",
        ),
    )
    result = tool.gpu_inventory()
    assert result["available"] is True
    assert result["device_count"] == 1
    assert result["devices"][0]["name"] == "NVIDIA A800"


def test_gpu_inventory_reports_a_missing_tool(monkeypatch):
    from tools import a800_replacement_check as tool

    monkeypatch.setattr(tool.shutil, "which", lambda _name: None)
    result = tool.gpu_inventory()
    assert result["available"] is False
    assert "nvidia-smi" in result["error"]


def test_require_runtime_blocks_readiness_without_a_real_runtime(tmp_path, monkeypatch):
    from tools import a800_replacement_check as tool

    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "VERSION.txt").write_text("42.24.615", encoding="utf-8")
    data = tmp_path / "data"
    (data / "projects" / "p1").mkdir(parents=True)
    monkeypatch.setattr(
        tool, "environment_inventory",
        lambda *_args, **_kwargs: {"ready": False, "gpu": {"available": False}},
    )
    output = tmp_path / "report.json"
    code = tool.main([
        "--repo", str(repo), "--data-dir", str(data),
        "--output", str(output), "--require-runtime",
    ])
    assert code == 2
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["runtime_required"] is True
    assert report["environment_ready"] is False
    assert report["ready_for_replacement_preflight"] is False
