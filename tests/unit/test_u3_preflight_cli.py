import json

from tools.u3_preflight import main


def test_u3_preflight_cli_is_read_only_and_blocks_empty_data(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("MC_TEST_POSTGRES_DSN", raising=False)
    output = tmp_path / "preflight.json"
    code = main([
        "--data-dir", str(tmp_path / "data"),
        "--output", str(output),
    ])
    assert code == 1
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["status"] == "BLOCKED"
    assert "PG_UNAVAILABLE" in report["blockers"]
    assert "NO_PROJECTS" in report["blockers"]
    assert report["writes_performed"] is False
    assert report["read_switch_enabled"] is False
    assert capsys.readouterr().out == ""
