import json

from tools.uat_environment_probe import _gpu_inventory, main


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


def test_uat_probe_parses_nvidia_smi_inventory(monkeypatch):
    class Completed:
        returncode = 0
        stdout = "0, NVIDIA GeForce RTX 4070, 12282, 550.54\n1, NVIDIA GeForce RTX 4070, 12282, 550.54\n"

    monkeypatch.setattr("tools.uat_environment_probe.subprocess.run", lambda *args, **kwargs: Completed())
    result = _gpu_inventory()
    assert result["status"] == "AVAILABLE"
    assert result["count"] == 2
    assert result["devices"][0]["name"] == "NVIDIA GeForce RTX 4070"


def test_uat_probe_requires_expected_gpu_count(tmp_path, monkeypatch):
    import tools.uat_environment_probe as probe
    monkeypatch.setattr(probe, "_runtime", lambda: {})
    monkeypatch.setattr(probe, "_gpu_inventory", lambda: {"status": "AVAILABLE", "count": 2, "devices": []})
    output = tmp_path / "uat.json"
    assert probe.main(["--data-dir", str(tmp_path), "--expect-gpus", "2", "--output", str(output)]) == 0
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["observed_gpus"] == 2 and report["uat_ready"] is True
    monkeypatch.setattr(probe, "_gpu_inventory", lambda: {"status": "AVAILABLE", "count": 1, "devices": []})
    assert probe.main(["--data-dir", str(tmp_path), "--expect-gpus", "2", "--output", str(output)]) == 2
