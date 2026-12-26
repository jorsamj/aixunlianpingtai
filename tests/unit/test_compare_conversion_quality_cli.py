import json

from tools.compare_conversion_quality import main


def _write(path, rows):
    path.write_text(json.dumps(rows), encoding="utf-8")


def test_cli_writes_software_report(tmp_path, capsys):
    reference = tmp_path / "reference.json"
    candidate = tmp_path / "candidate.json"
    output = tmp_path / "report.json"
    _write(reference, [{"label": "fire", "x1": 10, "y1": 5, "x2": 90, "y2": 45, "confidence": 0.9}])
    _write(candidate, [{"label": "fire", "x1": 6.4, "y1": 19.2, "x2": 57.6, "y2": 44.8, "confidence": 0.8}])
    code = main([
        "--reference", str(reference),
        "--candidate", str(candidate),
        "--source", "100x50",
        "--input", "64x64",
        "--output", str(output),
    ])
    assert code == 0
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["matched"] == 1
    assert report["acceptance"] == "SOFTWARE_CHECKED"
    assert report["hardware_status"] == "HARDWARE_PENDING"
    assert report["letterbox"]["padding"] == [0, 16]
    assert capsys.readouterr().out == ""


def test_cli_rejects_invalid_inputs(tmp_path, capsys):
    reference = tmp_path / "reference.json"
    candidate = tmp_path / "candidate.json"
    _write(reference, {"not": "a list"})
    _write(candidate, [])
    code = main([
        "--reference", str(reference),
        "--candidate", str(candidate),
        "--source", "100x50",
        "--input", "64x64",
    ])
    assert code == 2
    assert "CONVERSION_QUALITY_INPUT_INVALID" in capsys.readouterr().err
