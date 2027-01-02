import hashlib
from pathlib import Path

import pytest


def test_real_two_class_checkpoint_head_survives_mapping_order(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    pytest.importorskip("torch")
    ultralytics = pytest.importorskip("ultralytics")
    yaml = pytest.importorskip("yaml")
    from ultralytics import YOLO
    from ultralytics.models.yolo.detect import DetectionTrainer
    from PIL import Image

    source = YOLO("yolo11n.yaml")
    config = dict(source.model.yaml)
    config["nc"] = 2
    model_yaml = tmp_path / "two-class.yaml"
    model_yaml.write_text(yaml.safe_dump(config), encoding="utf-8")
    fresh = YOLO(str(model_yaml))
    fresh.model.names = {0: "Fire", 1: "Smoke"}
    checkpoint = tmp_path / "fire-smoke.pt"
    fresh.save(str(checkpoint))
    before_sha = hashlib.sha256(checkpoint.read_bytes()).hexdigest()
    before_head = {
        key: value.detach().clone()
        for key, value in fresh.model.model[-1].state_dict().items()
    }
    loaded = YOLO(str(checkpoint))
    assert loaded.model.yaml.get("nc") == 2
    assert [str(loaded.model.names[index]) for index in sorted(loaded.model.names)] == ["Fire", "Smoke"]
    for key, value in loaded.model.model[-1].state_dict().items():
        assert value.shape == before_head[key].shape
        assert value.float().allclose(before_head[key].float(), atol=1e-3, rtol=1e-3), key
    # Mapping reorders the task schema to the checkpoint order; the PT bytes and
    # SHA are not rewritten.
    assert [name.strip().lower() for name in loaded.model.names.values()] == ["fire", "smoke"]
    assert hashlib.sha256(checkpoint.read_bytes()).hexdigest() == before_sha

    dataset = tmp_path / "dataset"
    (dataset / "train" / "images").mkdir(parents=True)
    (dataset / "val" / "images").mkdir(parents=True)
    (dataset / "train" / "labels").mkdir()
    (dataset / "val" / "labels").mkdir()
    Image.new("RGB", (64, 64), "white").save(dataset / "train" / "images" / "a.jpg")
    Image.new("RGB", (64, 64), "white").save(dataset / "val" / "images" / "b.jpg")
    (dataset / "train" / "labels" / "a.txt").write_text("0 0.5 0.5 0.2 0.2\n", encoding="utf-8")
    (dataset / "val" / "labels" / "b.txt").write_text("1 0.5 0.5 0.2 0.2\n", encoding="utf-8")
    data_yaml = dataset / "data.yaml"
    data_yaml.write_text(yaml.safe_dump({
        "path": str(dataset), "train": "train/images", "val": "val/images",
        "names": {0: "fire", 1: "smoke"},
    }), encoding="utf-8")
    trainer = DetectionTrainer(overrides={
        "model": str(checkpoint), "data": str(data_yaml), "epochs": 1,
        "imgsz": 64, "device": "cpu", "workers": 0, "batch": 1,
        "plots": False, "val": False,
    })
    trainer.setup_model()
    assert trainer.model.yaml.get("nc") == 2
    assert [str(trainer.model.names[index]) for index in sorted(trainer.model.names)] == ["fire", "smoke"]
    for key, value in trainer.model.model[-1].state_dict().items():
        assert value.shape == before_head[key].shape
        assert value.float().allclose(before_head[key].float(), atol=1e-3, rtol=1e-3), key
    assert hashlib.sha256(checkpoint.read_bytes()).hexdigest() == before_sha
