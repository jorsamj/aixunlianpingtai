import json

from tools.uat_environment_probe import main


def test_uat_probe_basic_is_read_only(tmp_path, capsys):
    output = tmp_path / "uat.json"
    code = main([
        "--data-dir", str(tmp_path / "data"),
        "--basic-only",
        "--output", str(output),
    ])
    assert code == 0
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["report_kind"] == "UAT_ENVIRONMENT_INVENTORY"
    assert report["writes_performed"] is False
    assert report["hardware_status"] == "HARDWARE_PENDING"
    assert report["data_dir_exists"] is False
    assert capsys.readouterr().out == ""
