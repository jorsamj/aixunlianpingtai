"""Software-only comparison of two model detection sets.

This is a conversion-quality building block, not a hardware verdict. It matches
same-class boxes by IoU, reports false positives/negatives and class mismatches,
and returns a machine-readable report. Hardware accuracy remains
``HARDWARE_PENDING`` until a real device run supplies both sides.
"""
from __future__ import annotations

from typing import Any, Mapping, Sequence

from .letterbox_geometry import boxes_from_letterbox, letterbox_transform


def _box(row: Mapping[str, Any]) -> tuple[float, float, float, float]:
    values = tuple(row.get(key) for key in ("x1", "y1", "x2", "y2"))
    if any(isinstance(value, bool) or not isinstance(value, (int, float)) for value in values):
        raise ValueError("detection box must contain numeric x1/y1/x2/y2")
    x1, y1, x2, y2 = (float(value) for value in values)
    if x2 < x1 or y2 < y1:
        raise ValueError("detection box coordinates are inverted")
    return x1, y1, x2, y2


def _iou(left: tuple[float, float, float, float], right: tuple[float, float, float, float]) -> float:
    x1, y1 = max(left[0], right[0]), max(left[1], right[1])
    x2, y2 = min(left[2], right[2]), min(left[3], right[3])
    intersection = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    if intersection <= 0:
        return 0.0
    left_area = (left[2] - left[0]) * (left[3] - left[1])
    right_area = (right[2] - right[0]) * (right[3] - right[1])
    union = left_area + right_area - intersection
    return intersection / union if union > 0 else 0.0


def compare_detections(
    reference: Sequence[Mapping[str, Any]],
    candidate: Sequence[Mapping[str, Any]],
    *,
    iou_threshold: float = 0.5,
    label_key: str = "label",
    confidence_key: str = "confidence",
) -> dict[str, Any]:
    """Match same-class detections and return a deterministic quality report."""
    if isinstance(iou_threshold, bool) or not isinstance(iou_threshold, (int, float)):
        raise ValueError("iou_threshold must be a number")
    if not 0 < float(iou_threshold) <= 1:
        raise ValueError("iou_threshold must be in (0, 1]")
    threshold = float(iou_threshold)
    reference_rows = list(reference)
    candidate_rows = list(candidate)
    reference_boxes = [_box(row) for row in reference_rows]
    candidate_boxes = [_box(row) for row in candidate_rows]
    used: set[int] = set()
    matched = 0
    class_mismatches = 0
    confidence_deltas: list[float] = []
    per_class: dict[str, dict[str, int]] = {}

    def bucket(label: str) -> dict[str, int]:
        return per_class.setdefault(label, {
            "reference": 0, "candidate": 0, "matched": 0,
            "false_positive": 0, "false_negative": 0, "class_mismatch": 0,
        })

    for row in reference_rows:
        bucket(str(row.get(label_key) or ""))["reference"] += 1
    for row in candidate_rows:
        bucket(str(row.get(label_key) or ""))["candidate"] += 1

    for index, row in enumerate(reference_rows):
        label = str(row.get(label_key) or "")
        best_index, best_iou = None, 0.0
        for candidate_index, other in enumerate(candidate_rows):
            if candidate_index in used or str(other.get(label_key) or "") != label:
                continue
            overlap = _iou(reference_boxes[index], candidate_boxes[candidate_index])
            if overlap > best_iou:
                best_index, best_iou = candidate_index, overlap
        if best_index is not None and best_iou >= threshold:
            used.add(best_index)
            matched += 1
            bucket(label)["matched"] += 1
            left = row.get(confidence_key)
            right = candidate_rows[best_index].get(confidence_key)
            if isinstance(left, (int, float)) and not isinstance(left, bool) and isinstance(right, (int, float)) and not isinstance(right, bool):
                confidence_deltas.append(float(right) - float(left))
            continue
        bucket(label)["false_negative"] += 1
        # A same-location box of another class is a class mismatch, not a clean miss.
        if any(
            candidate_index not in used
            and str(candidate_rows[candidate_index].get(label_key) or "") != label
            and _iou(reference_boxes[index], candidate_boxes[candidate_index]) >= threshold
            for candidate_index in range(len(candidate_rows))
        ):
            class_mismatches += 1
            bucket(label)["class_mismatch"] += 1

    for index, row in enumerate(candidate_rows):
        if index not in used:
            bucket(str(row.get(label_key) or ""))["false_positive"] += 1

    false_positive = sum(item["false_positive"] for item in per_class.values())
    false_negative = sum(item["false_negative"] for item in per_class.values())
    precision = matched / (matched + false_positive) if matched + false_positive else 0.0
    recall = matched / (matched + false_negative) if matched + false_negative else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "report_kind": "DETECTION_COMPARISON_SOFTWARE",
        "iou_threshold": threshold,
        "label_key": label_key,
        "reference_count": len(reference_rows),
        "candidate_count": len(candidate_rows),
        "matched": matched,
        "false_positive": false_positive,
        "false_negative": false_negative,
        "class_mismatch": class_mismatches,
        "precision": round(precision, 6),
        "recall": round(recall, 6),
        "f1": round(f1, 6),
        "mean_confidence_delta": round(sum(confidence_deltas) / len(confidence_deltas), 6) if confidence_deltas else None,
        "per_class": dict(sorted(per_class.items())),
        "hardware_status": "HARDWARE_PENDING",
    }


def compare_letterboxed_detections(
    reference: Sequence[Mapping[str, Any]],
    candidate: Sequence[Mapping[str, Any]],
    *,
    source_width: int,
    source_height: int,
    input_width: int,
    input_height: int,
    iou_threshold: float = 0.5,
    label_key: str = "label",
    confidence_key: str = "confidence",
) -> dict[str, Any]:
    """Map candidate boxes back from the model input space, then compare."""
    transform = letterbox_transform(source_width, source_height, input_width, input_height)
    restored = boxes_from_letterbox(candidate, transform)
    report = compare_detections(
        reference,
        restored,
        iou_threshold=iou_threshold,
        label_key=label_key,
        confidence_key=confidence_key,
    )
    report["coordinate_space"] = "ORIGINAL_IMAGE"
    report["letterbox"] = {
        "source": [transform.source_width, transform.source_height],
        "input": [transform.target_width, transform.target_height],
        "scale": transform.scale,
        "resized": [transform.resized_width, transform.resized_height],
        "padding": [transform.pad_x, transform.pad_y],
    }
    return report
