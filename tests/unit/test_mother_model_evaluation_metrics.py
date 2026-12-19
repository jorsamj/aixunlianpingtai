"""The metric protocol must be one-to-one, class-aware and honest about gaps."""
from __future__ import annotations

import pytest

from platform_core.mother_model_evaluation_metrics import (
    average_precision,
    evaluate_categories,
    iou_xyxy,
    match_sample,
)


def _gt(category="person", box=(0, 0, 10, 10)):
    return {"category": category, "xyxy": list(box)}


def _pred(category="person", box=(0, 0, 10, 10), confidence=0.9):
    return {"category": category, "xyxy": list(box), "confidence": confidence,
            "class_name": category}


def test_iou_is_geometry_only():
    assert iou_xyxy([0, 0, 10, 10], [0, 0, 10, 10]) == 1.0
    assert iou_xyxy([0, 0, 10, 10], [10, 10, 20, 20]) == 0.0
    assert iou_xyxy([0, 0, 10, 10], [5, 0, 15, 10]) == pytest.approx(1 / 3, abs=1e-6)
    assert iou_xyxy([0, 0, 10, 10], ["x", 0, 1, 1]) == 0.0


def test_matching_is_one_to_one_and_class_aware():
    outcome = match_sample([_gt("person")], [_pred("person"), _pred("person", confidence=0.8)])
    # A duplicate prediction can never become a second true positive.
    assert (outcome["tp"], outcome["fp"], outcome["fn"]) == (1, 1, 0)
    # A different category does not match even with a perfect overlap.
    other = match_sample([_gt("person")], [_pred("fire")])
    assert (other["tp"], other["fp"], other["fn"]) == (0, 1, 1)
    # A predicted box far away is a miss plus a false positive.
    far = match_sample([_gt("person")], [_pred("person", box=(100, 100, 110, 110))])
    assert (far["tp"], far["fp"], far["fn"]) == (0, 1, 1)


def test_ap_needs_ground_truth_and_is_reported_as_uncomputable_otherwise():
    assert average_precision([], 0) is None
    assert average_precision([1, 1], 2) == 1.0
    assert average_precision([0, 1], 1) < 1.0
    report = evaluate_categories(
        [{"ground_truth": [], "predictions": [_pred("person")]}],
        categories=["person"],
    )
    row = report["per_category"]["person"]
    assert row["gt_count"] == 0
    assert row["ap50"] is None and row["ap50_95"] is None
    assert row["recall"] is None
    assert row["uncomputable"] == "NO_GROUND_TRUTH"
    assert report["map50"] is None


def test_the_working_point_uses_the_display_confidence():
    sample = {"ground_truth": [_gt("person")],
              "predictions": [_pred("person", confidence=0.3), _pred("person", box=(0, 0, 9, 9), confidence=0.2)]}
    high = evaluate_categories([sample], categories=["person"], confidence=0.5)
    assert high["per_category"]["person"]["prediction_count"] == 0
    assert high["per_category"]["person"]["fn"] == 1
    low = evaluate_categories([sample], categories=["person"], confidence=0.15)
    assert low["per_category"]["person"]["tp"] == 1
    assert low["per_category"]["person"]["fp"] == 1


def test_ap_uses_the_low_confidence_set_not_the_display_boxes():
    sample = {"ground_truth": [_gt("person", (0, 0, 10, 10))],
              "predictions": [_pred("person", (0, 0, 10, 10), 0.05),
                              _pred("person", (50, 50, 60, 60), 0.9)]}
    report = evaluate_categories([sample], categories=["person"], confidence=0.25)
    row = report["per_category"]["person"]
    # The display set only keeps the false positive, but AP still sees both boxes.
    assert row["prediction_count"] == 1 and row["fp"] == 1
    assert 0.0 <= row["ap50"] < 1.0
    assert report["protocol"]["ap_confidence"] == 0.001


def test_perfect_detection_scores_one_across_the_iou_range():
    sample = {"ground_truth": [_gt("person"), _gt("fire", (20, 20, 40, 40))],
              "predictions": [_pred("person"), _pred("fire", (20, 20, 40, 40))]}
    report = evaluate_categories([sample], categories=["person", "fire"])
    assert report["map50"] == 1.0
    assert report["map50_95"] == 1.0
    assert report["totals"] == {"ground_truth_count": 2, "prediction_count": 2,
                                "tp": 2, "fp": 0, "fn": 0}


def test_a_category_without_a_model_mapping_counts_as_missed_in_the_full_range():
    sample = {"ground_truth": [_gt("smoke", (5, 5, 25, 25))], "predictions": []}
    report = evaluate_categories([sample], categories=["smoke"])
    row = report["per_category"]["smoke"]
    assert row["fn"] == 1 and row["tp"] == 0
    assert row["ap50"] == 0.0


def test_deterministic_ordering_for_equal_scores():
    sample = {"ground_truth": [_gt("person", (0, 0, 10, 10))],
              "predictions": [_pred("person", (0, 0, 10, 10), 0.5),
                              _pred("person", (30, 30, 40, 40), 0.5)]}
    first = evaluate_categories([sample], categories=["person"])
    second = evaluate_categories([sample], categories=["person"])
    assert first == second
    assert first["per_category"]["person"]["tp"] == 1
    assert first["per_category"]["person"]["fp"] == 1
