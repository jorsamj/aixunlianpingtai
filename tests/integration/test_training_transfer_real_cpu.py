"""Real CPU training through the verified transfer adapter (no GPU, no download).

This is the end-to-end proof that the platform adapter is the trainer that
actually builds the model: Ultralytics ``YOLO.train(trainer=...)`` is driven with
a frozen plan, a real one-epoch run on a tiny local dataset happens, the verified
initialization receipt is produced, and the resulting checkpoint really carries
the target class identity.
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

import pytest

torch = pytest.importorskip("torch")
pytest.importorskip("ultralytics")

from ultralytics import YOLO  # noqa: E402
from ultralytics.nn.tasks import DetectionModel  # noqa: E402

from platform_core.model_evaluation_tasks import ModelEvaluationHandler  # noqa: E402
from platform_core.training_evaluation import evaluate_blind_detection  # noqa: E402
from platform_core.training_report_api import training_history  # noqa: E402
from platform_core.training_transfer_plan import resolve_transfer_plan  # noqa: E402
from platform_core.ultralytics_transfer import (  # noqa: E402
    ROW_FULL,
    trainer_class,
    transfer_context,
)

TARGET_CODES = ["person", "fire"]
SOURCE_CODES = ["person", "car", "truck"] + [f"c{index}" for index in range(3, 80)]


def _write_dataset(root: Path) -> Path:
    from PIL import Image

    for split_index, split in enumerate(("train", "val")):
        (root / "images" / split).mkdir(parents=True, exist_ok=True)
        (root / "labels" / split).mkdir(parents=True, exist_ok=True)
        for index in range(4):
            image = Image.new("RGB", (64, 64), (index * 40 % 255, 90 + split_index * 50, 160))
            image.save(root / "images" / split / f"{index}.jpg")
            label = 0 if index % 2 == 0 else 1
            (root / "labels" / split / f"{index}.txt").write_text(
                f"{label} 0.5 0.5 0.4 0.4\n", encoding="utf-8")
    data = root / "data.yaml"
    # Production writes the formal output names (output_name or code), and the
    # trainer verifies the dataset order against the frozen plan.
    data.write_text(
        "\n".join([
            f"path: {root.as_posix()}",
            "train: images/train",
            "val: images/val",
            "names:",
            "  0: 人员",
            "  1: 明火",
        ]) + "\n",
        encoding="utf-8",
    )
    return data


def _source_checkpoint(root: Path) -> tuple[Path, DetectionModel]:
    torch.manual_seed(3)
    model = DetectionModel("yolo11n.yaml", nc=len(SOURCE_CODES), ch=3, verbose=False)
    with torch.no_grad():
        for name, parameter in model.named_parameters():
            if "cv3" in name:
                parameter.normal_(0.0, 0.05)
    path = root / "mother.pt"
    torch.save({"model": model, "epoch": -1, "train_args": {}, "date": "2026-12-09"}, str(path))
    return path, model


def test_real_cpu_training_uses_the_verified_initialization(tmp_path):
    dataset = _write_dataset(tmp_path / "dataset")
    def split_shas(split):
        return {hashlib.sha256(path.read_bytes()).hexdigest()
                for path in (dataset.parent / "images" / split).glob("*.jpg")}

    train_shas, val_shas = split_shas("train"), split_shas("val")
    assert len(train_shas) == len(val_shas) == 4
    assert train_shas.isdisjoint(val_shas)
    source_path, source_model = _source_checkpoint(tmp_path)
    source_sha = hashlib.sha256(source_path.read_bytes()).hexdigest()
    plan = resolve_transfer_plan(
        source={
            "kind": "mother_model", "asset_id": "pt_test",
            "sha256": source_sha, "size_bytes": source_path.stat().st_size,
            "framework": "ultralytics", "task": "detect", "architecture": "DetectionModel",
            "nc": len(SOURCE_CODES),
            "names": [{"class_id": index, "name": name}
                      for index, name in enumerate(SOURCE_CODES)],
        },
        target={"nc": 2, "classes": [
            {"class_id": 0, "code": "person", "output_name": "人员"},
            {"class_id": 1, "code": "fire", "output_name": "明火"},
        ]},
    )
    assert plan["resolved_strategy"] == "mapped_transfer"
    receipts: list[dict] = []

    model = YOLO(str(source_path))
    with transfer_context(plan=plan, task_id="train_transfer_cpu", on_receipt=receipts.append):
        model.train(
            trainer=trainer_class(),
            data=str(dataset), epochs=1, imgsz=64, batch=2, workers=0,
            device="cpu", amp=False, plots=False, val=False, cache=False,
            project=str(tmp_path / "runs"), name="transfer", exist_ok=True,
            verbose=False, deterministic=True,
        )

    # The adapter ran exactly once and produced verified evidence.
    assert len(receipts) == 1
    receipt = receipts[0]
    assert receipt["status"] == "verified", receipt.get("verification")
    assert receipt["task_id"] == "train_transfer_cpu"
    assert receipt["plan_digest"] == plan["plan_digest"]
    assert receipt["source_nc"] == 80 and receipt["target_nc"] == 2
    assert receipt["verification"]["mapped_rows_verified"] is True
    assert receipt["verification"]["new_rows_untouched"] is True
    assert receipt["verification"]["target_nc_verified"] is True
    rows = {row["target_code"]: row for row in receipt["class_results"]}
    assert rows["person"]["source_class_id"] == 0
    assert rows["fire"]["status"] == "newly_initialized"
    # Training really happened and the checkpoint carries the target identity.
    run_dir = tmp_path / "runs" / "transfer"
    best = run_dir / "weights" / "best.pt"
    last = run_dir / "weights" / "last.pt"
    artifact_digests = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in (best, last)}
    trained = YOLO(str(best))
    assert int(trained.model.model[-1].nc) == 2
    assert [str(trained.model.names[index]) for index in range(2)] == ["人员", "明火"]
    # The initialization is not silently overwritten by a later default load.
    state = trained.model.state_dict()
    from platform_core.ultralytics_transfer import class_branches

    branch = class_branches(trained.model, nc=2)["model.23:cv3:0"]
    assert state[branch["weight"]].shape[0] == 2

    # Use the report reader's actual CSV projection, including zeroes.
    history = training_history({"run_dir": str(run_dir)})
    assert [row["epoch"] for row in history] == [1]
    for field in ("box_loss", "cls_loss", "map50", "map5095"):
        assert math.isfinite(history[0][field])
    assert training_history({"run_dir": str(tmp_path / "another-run")}) == []

    # Keep these held-out bytes outside both training directories. Exercise the
    # real inference and scorer independently of durable benchmark admission.
    from PIL import Image, ImageDraw

    images, truth = tmp_path / "held-out-images", tmp_path / "held-out-labels"
    images.mkdir()
    truth.mkdir()
    sample = images / "held-out.png"
    picture = Image.new("RGB", (96, 80), "#c4d6e5")
    ImageDraw.Draw(picture).rectangle((24, 20, 72, 60), fill="#3b5465")
    picture.save(sample)
    (truth / "held-out.txt").write_text("0 0.5 0.5 0.5 0.5\n", encoding="utf-8")
    sample_sha = hashlib.sha256(sample.read_bytes()).hexdigest()
    assert sample_sha not in train_shas | val_shas
    predict = ModelEvaluationHandler(tmp_path)._predict_for(str(best))
    evaluated = evaluate_blind_detection(images, truth, predict, names=TARGET_CODES)
    assert evaluated["status"] == "succeeded" and evaluated["image_count"] == 1
    person, fire = evaluated["per_class"]
    assert person["label"] == "person" and person["ground_truth_count"] == 1
    assert math.isfinite(person["map50"])
    assert fire["label"] == "fire" and fire["map50"] is None
    assert hashlib.sha256(sample.read_bytes()).hexdigest() == sample_sha
    assert {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in (best, last)} == artifact_digests
    (tmp_path / "cpu-evidence.json").write_text(json.dumps({
        "source_sha256": source_sha,
        "checkpoints_sha256": artifact_digests,
        "history": history,
        "held_out_image_sha256": sample_sha,
        "held_out_per_class": evaluated["per_class"],
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    # Persist the real receipt shape the task artifact owner will store.
    written = tmp_path / "model-initialization.json"
    written.write_text(json.dumps(receipt, ensure_ascii=False), encoding="utf-8")
    stored = json.loads(written.read_text(encoding="utf-8"))
    assert stored["schema_version"] == 1 and stored["receipt_digest"]
    assert rows["person"]["result"] in {ROW_FULL, "BIAS_ONLY"}
    assert source_model.model[-1].nc == 80
