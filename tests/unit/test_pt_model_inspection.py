import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from platform_core import pt_model_inspection
from platform_core.pt_model_inspection import PTInspectionError, inspect_pt_checkpoint


def _checkpoint(tmp_path: Path) -> Path:
    path = tmp_path / "model.pt"
    path.write_bytes(b"checkpoint")
    return path


def test_inspect_pt_returns_ordered_unique_labels(tmp_path, monkeypatch):
    path = _checkpoint(tmp_path)
    payload = {"class_count": 2, "names": [
        {"class_id": 0, "code": "fire"}, {"class_id": 1, "code": "smoke"},
    ], "task": "detect", "yolo_version": "11"}
    monkeypatch.setattr(pt_model_inspection.subprocess, "run", lambda *a, **k: SimpleNamespace(
        returncode=0, stdout=json.dumps(payload), stderr="",
    ))
    result = inspect_pt_checkpoint(path)
    assert result["labels"] == [{"class_id": 0, "code": "fire"}, {"class_id": 1, "code": "smoke"}]
    assert result["class_count"] == 2


def test_inspect_pt_rejects_non_contiguous_or_duplicate_classes(tmp_path, monkeypatch):
    path = _checkpoint(tmp_path)
    for names in (
        [{"class_id": 0, "code": "a"}, {"class_id": 2, "code": "b"}],
        [{"class_id": 0, "code": "a"}, {"class_id": 1, "code": "a"}],
    ):
        monkeypatch.setattr(pt_model_inspection.subprocess, "run", lambda *a, **k: SimpleNamespace(
            returncode=0, stdout=json.dumps({"names": names}), stderr="",
        ))
        with pytest.raises(PTInspectionError):
            inspect_pt_checkpoint(path)
