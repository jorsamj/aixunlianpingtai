import json

from tools.migrate_legacy_data import main


def test_migration_cli_scan_and_missing_dsn(tmp_path, capsys, monkeypatch):
    code = main(["--data-dir", str(tmp_path), "--scan"])
    assert code == 0
    report = json.loads(capsys.readouterr().out)
    assert report["project_count"] == 0

    monkeypatch.delenv("MC_MIGRATION_POSTGRES_DSN", raising=False)
    code = main(["--data-dir", str(tmp_path), "--run", "--task-id", "t1"])
    assert code == 2
    assert "MC_MIGRATION_POSTGRES_DSN" in capsys.readouterr().err
