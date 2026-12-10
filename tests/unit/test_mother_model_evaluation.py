"""The isolated mother-model evaluation contract is frozen and refused on doubt."""
from __future__ import annotations

import hashlib

import pytest

from platform_core.mother_model_evaluation import (
    MotherModelEvaluationError,
    batch_status,
    category_map,
    freeze_run_plan,
    normalize_image_size,
    normalize_run_params,
    normalize_runs,
    normalize_samples,
    plan_digest,
    verify_run_plan,
)


def _sample(index: int = 0) -> dict:
    return {
        "sample_id": f"mmes_{index:04d}",
        "filename": f"frame-{index}.jpg",
        "sha256": hashlib.sha256(f"bytes-{index}".encode()).hexdigest(),
        "size_bytes": 100 + index,
        "width": 640,
        "height": 480,
        "storage_ref": f"mother-eval-samples/ds_1/mmes_{index:04d}.jpg",
        "dataset_id": "ds_1",
    }


def _model(asset_id: str = "pt_a", names=("person", "fire"), sha: str = "") -> dict:
    return {
        "asset_id": asset_id,
        "label": asset_id,
        "sha256": sha or hashlib.sha256(asset_id.encode()).hexdigest(),
        "size_bytes": 1234,
        "framework": "ultralytics",
        "task": "detect",
        "architecture": "yolo11n",
        "names": [{"class_id": index, "name": name} for index, name in enumerate(names)],
    }


def _run(asset_id: str = "pt_a", imgsz: int = 640) -> dict:
    return normalize_runs(
        [{"asset_id": asset_id, "imgsz": imgsz}],
        eligible_models={asset_id: _model(asset_id)},
        categories=["person", "fire"],
    )[0]


def test_only_supported_inference_sizes_are_accepted():
    assert normalize_image_size("640") == 640
    for value in (0, 641, 1024, "abc", None):
        with pytest.raises(MotherModelEvaluationError) as caught:
            normalize_image_size(value)
        assert caught.value.code == "MOTHER_EVAL_IMG_SIZE_INVALID"
    params = normalize_run_params({"imgsz": 800})
    assert params["imgsz"] == 800 and params["device"] == "cpu"
    assert params["confidence"] == 0.25 and params["iou"] == 0.7


def test_source_classes_map_by_name_never_by_numeric_class_id():
    mapping = category_map(
        [{"class_id": 0, "name": "Fire"}, {"class_id": 1, "name": "person"}],
        ["fire", "person", "smoke"],
    )
    assert mapping["mapping"] == [
        {"category": "fire", "source_class_id": 0, "source_name": "Fire",
         "match": "exact_name"},
        {"category": "person", "source_class_id": 1, "source_name": "person",
         "match": "exact_name"},
    ]
    assert mapping["unsupported_categories"] == ["smoke"]


def test_the_same_model_and_size_cannot_be_submitted_twice():
    with pytest.raises(MotherModelEvaluationError) as caught:
        normalize_runs(
            [{"asset_id": "pt_a", "imgsz": 640}, {"asset_id": "pt_a", "imgsz": 640}],
            eligible_models={"pt_a": _model()},
            categories=["person"],
        )
    assert caught.value.code == "MOTHER_EVAL_RUN_DUPLICATE"
    # The same model at a different size is a legitimate comparison.
    runs = normalize_runs(
        [{"asset_id": "pt_a", "imgsz": 640}, {"asset_id": "pt_a", "imgsz": 800}],
        eligible_models={"pt_a": _model()}, categories=["person"],
    )
    assert [row["params"]["imgsz"] for row in runs] == [640, 800]


def test_an_ineligible_model_cannot_be_evaluated():
    with pytest.raises(MotherModelEvaluationError) as caught:
        normalize_runs([{"asset_id": "pt_private", "imgsz": 640}],
                       eligible_models={}, categories=[])
    assert caught.value.code == "MOTHER_EVAL_MODEL_NOT_ELIGIBLE"
    assert caught.value.status_code == 403


def test_a_frozen_plan_digest_detects_any_change():
    plan = freeze_run_plan(batch_id="b1", project_id="p1", run=_run(),
                           samples=[_sample(0)], categories=["person", "fire"],
                           mode="review", operator="alice")
    assert verify_run_plan(plan)["plan_digest"] == plan["plan_digest"]
    tampered = dict(plan)
    tampered["samples"] = list(plan["samples"])[:-1] or [
        {**plan["samples"][0], "sha256": "0" * 64}]
    with pytest.raises(MotherModelEvaluationError) as caught:
        verify_run_plan(tampered)
    assert caught.value.code == "MOTHER_EVAL_PLAN_DIGEST_MISMATCH"
    relabelled = {**plan, "samples": [{**plan["samples"][0], "width": 1}]}
    with pytest.raises(MotherModelEvaluationError) as caught:
        verify_run_plan(relabelled)
    assert caught.value.code == "MOTHER_EVAL_PLAN_DIGEST_MISMATCH"


def test_a_plan_without_a_model_digest_is_refused():
    run = _run()
    run["sha256"] = ""
    with pytest.raises(MotherModelEvaluationError) as caught:
        freeze_run_plan(batch_id="b1", project_id="p1", run=run,
                        samples=[_sample(0)], categories=["person"], mode="review")
    assert caught.value.code == "MOTHER_EVAL_MODEL_IDENTITY_INVALID"


def test_samples_are_frozen_in_order_and_must_be_real():
    frozen = normalize_samples([_sample(1), _sample(0)])
    assert [row["sample_id"] for row in frozen] == ["mmes_0001", "mmes_0000"]
    with pytest.raises(MotherModelEvaluationError):
        normalize_samples([{**_sample(0), "sha256": "short"}])
    with pytest.raises(MotherModelEvaluationError):
        normalize_samples([])
    with pytest.raises(MotherModelEvaluationError):
        normalize_samples([_sample(0), _sample(0)])


def test_batch_status_reflects_the_real_runs():
    assert batch_status([]) == "pending"
    assert batch_status([{"status": "running"}]) == "running"
    assert batch_status([{"status": "succeeded"}, {"status": "succeeded"}]) == "succeeded"
    assert batch_status([{"status": "succeeded"}, {"status": "failed"}]) == "partial"
    assert batch_status([{"status": "failed"}]) == "failed"


def test_digest_is_stable_and_ignores_only_itself():
    plan = freeze_run_plan(batch_id="b1", project_id="p1", run=_run(),
                           samples=[_sample(0)], categories=["person"], mode="review")
    recomputed = plan_digest({key: value for key, value in plan.items()
                              if key != "plan_digest"})
    assert recomputed == plan["plan_digest"]
