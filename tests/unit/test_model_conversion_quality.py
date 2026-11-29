import pytest

from platform_core.model_conversion_quality import compare_detections, compare_letterboxed_detections
from platform_core.letterbox_geometry import boxes_to_letterbox, letterbox_transform


def _row(label, x1, y1, x2, y2, confidence=0.9):
    return {"label": label, "x1": x1, "y1": y1, "x2": x2, "y2": y2, "confidence": confidence}


def test_perfect_match_is_reported_without_hardware_claim():
    report = compare_detections(
        [_row("fire", 0, 0, 10, 10)],
        [_row("fire", 0, 0, 10, 10, confidence=0.8)],
    )
    assert report["matched"] == 1
    assert report["false_positive"] == report["false_negative"] == 0
    assert report["precision"] == report["recall"] == 1
    assert report["mean_confidence_delta"] == pytest.approx(-0.1)
    assert report["hardware_status"] == "HARDWARE_PENDING"


def test_false_positive_and_false_negative_are_counted_per_class():
    report = compare_detections(
        [_row("fire", 0, 0, 10, 10), _row("smoke", 20, 20, 30, 30)],
        [_row("fire", 0, 0, 10, 10), _row("person", 50, 50, 60, 60)],
    )
    assert report["matched"] == 1
    assert report["false_positive"] == 1
    assert report["false_negative"] == 1
    assert report["per_class"]["smoke"]["false_negative"] == 1
    assert report["per_class"]["person"]["false_positive"] == 1


def test_same_location_wrong_class_is_reported_as_class_mismatch():
    report = compare_detections(
        [_row("fire", 0, 0, 10, 10)],
        [_row("smoke", 0, 0, 10, 10)],
    )
    assert report["matched"] == 0
    assert report["class_mismatch"] == 1
    assert report["false_negative"] == 1
    assert report["false_positive"] == 1


def test_iou_threshold_controls_matching():
    assert compare_detections(
        [_row("fire", 0, 0, 10, 10)], [_row("fire", 0, 0, 10, 10)],
    )["matched"] == 1
    assert compare_detections(
        [_row("fire", 0, 0, 10, 10)], [_row("fire", 0, 0, 10, 10)],
        iou_threshold=1.0,
    )["matched"] == 1
    assert compare_detections(
        [_row("fire", 0, 0, 10, 10)], [_row("fire", 0, 0, 4, 10)],
    )["matched"] == 0


def test_invalid_boxes_and_threshold_fail_closed():
    with pytest.raises(ValueError):
        compare_detections([_row("fire", 10, 0, 0, 10)], [])
    with pytest.raises(ValueError):
        compare_detections([], [], iou_threshold=0)


def test_letterboxed_candidate_is_compared_in_original_coordinates():
    reference = [_row("fire", 10, 5, 90, 45)]
    transform = letterbox_transform(100, 50, 64, 64)
    candidate = boxes_to_letterbox(reference, transform)
    report = compare_letterboxed_detections(
        reference, candidate,
        source_width=100, source_height=50, input_width=64, input_height=64,
    )
    assert report["matched"] == 1
    assert report["coordinate_space"] == "ORIGINAL_IMAGE"
    assert report["letterbox"]["padding"] == [0, 16]
