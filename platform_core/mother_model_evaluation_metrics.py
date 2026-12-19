"""Verified detection metrics for the isolated mother-model evaluation.

Pure Python (no Torch, no HTTP). The protocol is explicit because the number it
produces is only meaningful together with it:

* one-to-one matching, same category only, greedy by descending confidence with a
  deterministic tie-break (never double-counting one ground-truth box);
* the working point (TP/FP/FN, precision, recall, F1) uses the caller's display
  confidence and an explicit IoU threshold;
* AP always consumes the *full* low-confidence prediction set sorted by
  confidence, then the 0.50..0.95 step 0.05 IoU protocol for mAP50-95;
* categories without a single ground-truth box have no computable AP or recall
  and are reported as ``None`` with a reason instead of an invented 100%.
"""
from __future__ import annotations

import math
from typing import Any, Iterable, Mapping, Sequence

POLICY_VERSION = "mother_eval_metrics_v1"
METRIC_IOU = 0.5
METRIC_IOU_RANGE = tuple(round(0.5 + 0.05 * index, 2) for index in range(10))
#: AP is computed from the low-confidence protocol, never from display-only boxes.
AP_CONFIDENCE = 0.001
MAX_DETECTIONS = 300


class MetricError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(str(message))
        self.code = str(code)


def _finite(value: float) -> bool:
    return isinstance(value, (int, float)) and math.isfinite(float(value))


def iou_xyxy(first: Sequence[float], second: Sequence[float]) -> float:
    """Intersection over union for two original-pixel xyxy boxes."""
    if len(first) != 4 or len(second) != 4:
        return 0.0
    try:
        ax1, ay1, ax2, ay2 = (float(value) for value in first)
        bx1, by1, bx2, by2 = (float(value) for value in second)
    except (TypeError, ValueError):
        return 0.0
    if not all(_finite(value) for value in (ax1, ay1, ax2, ay2, bx1, by1, bx2, by2)):
        return 0.0
    width = min(ax2, bx2) - max(ax1, bx1)
    height = min(ay2, by2) - max(ay1, by1)
    if width <= 0 or height <= 0:
        return 0.0
    intersection = width * height
    union = ((ax2 - ax1) * (ay2 - ay1) + (bx2 - bx1) * (by2 - by1) - intersection)
    return intersection / union if union > 0 else 0.0


def _sorted_predictions(rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Descending confidence; ties broken by geometry so the result is stable."""
    cleaned: list[dict[str, Any]] = []
    for index, row in enumerate(rows or ()):
        box = list(row.get("xyxy") or ())
        if len(box) != 4:
            continue
        confidence = float(row.get("confidence") or 0.0)
        if not _finite(confidence):
            continue
        cleaned.append({
            "category": str(row.get("category") or row.get("class_name") or ""),
            "source_class_id": row.get("source_class_id", row.get("class_id")),
            "confidence": confidence,
            "xyxy": [float(value) for value in box],
            "order": index,
        })
    cleaned.sort(key=lambda row: (-row["confidence"], row["xyxy"], row["order"]))
    return cleaned


def match_sample(
    ground_truth: Sequence[Mapping[str, Any]],
    predictions: Sequence[Mapping[str, Any]],
    *,
    iou_threshold: float = METRIC_IOU,
) -> dict[str, Any]:
    """One-to-one greedy matching for a single image."""
    truths = [{"category": str(row.get("category") or ""),
               "xyxy": [float(value) for value in row.get("xyxy") or ()],
               "matched": False}
              for row in ground_truth or () if len(row.get("xyxy") or ()) == 4]
    matches: list[dict[str, Any]] = []
    for prediction in _sorted_predictions(predictions):
        best_index, best_iou = -1, 0.0
        for index, truth in enumerate(truths):
            if truth["matched"] or truth["category"] != prediction["category"]:
                continue
            overlap = iou_xyxy(prediction["xyxy"], truth["xyxy"])
            if overlap >= iou_threshold and overlap > best_iou:
                best_index, best_iou = index, overlap
        if best_index >= 0:
            truths[best_index]["matched"] = True
            matches.append({"prediction": prediction, "ground_truth_index": best_index,
                            "iou": round(best_iou, 6), "status": "tp"})
        else:
            matches.append({"prediction": prediction, "ground_truth_index": None,
                            "iou": 0.0, "status": "fp"})
    return {
        "matches": matches,
        "tp": sum(1 for row in matches if row["status"] == "tp"),
        "fp": sum(1 for row in matches if row["status"] == "fp"),
        "fn": sum(1 for truth in truths if not truth["matched"]),
        "gt_count": len(truths),
        "prediction_count": len(matches),
    }


def _precision_recall(tp_flags: Sequence[int], gt_count: int) -> tuple[list[float], list[float]]:
    precisions: list[float] = []
    recalls: list[float] = []
    tp = 0
    for index, flag in enumerate(tp_flags, start=1):
        tp += int(flag)
        precisions.append(tp / index)
        recalls.append(tp / gt_count if gt_count else 0.0)
    return precisions, recalls


def average_precision(tp_flags: Sequence[int], gt_count: int) -> float | None:
    """101-point interpolated AP; ``None`` when the category has no GT box."""
    if not gt_count:
        return None
    if not tp_flags:
        return 0.0
    precisions, recalls = _precision_recall(tp_flags, gt_count)
    # Envelope so the interpolation uses the best precision at or beyond a recall.
    for index in range(len(precisions) - 2, -1, -1):
        precisions[index] = max(precisions[index], precisions[index + 1])
    total = 0.0
    for step in range(101):
        target = step / 100.0
        best = 0.0
        for recall, precision in zip(recalls, precisions):
            if recall >= target:
                best = precision
                break
        total += best
    return round(total / 101.0, 6)


def evaluate_categories(
    samples: Sequence[Mapping[str, Any]],
    *,
    categories: Sequence[str],
    confidence: float = 0.25,
    match_iou: float = METRIC_IOU,
    ap_confidence: float = AP_CONFIDENCE,
) -> dict[str, Any]:
    """Per-category working point plus AP over the full low-confidence set.

    ``samples`` entries carry ``category``-tagged ground truth and predictions, so
    the caller decides which samples are eligible (unannotated samples must never
    be passed here).
    """
    names = [str(name) for name in categories]
    per_category: dict[str, Any] = {}
    for name in names:
        gt_boxes = sum(1 for sample in samples
                       for truth in (sample.get("ground_truth") or ())
                       if str(truth.get("category") or "") == name)
        # Working point: one-to-one matching per sample at the display confidence.
        tp = fp = fn = 0
        for sample in samples:
            truths = [truth for truth in (sample.get("ground_truth") or ())
                      if str(truth.get("category") or "") == name]
            predictions = [row for row in (sample.get("predictions") or ())
                           if str(row.get("category") or "") == name
                           and float(row.get("confidence") or 0.0) >= confidence]
            outcome = match_sample(truths, predictions, iou_threshold=match_iou)
            tp += outcome["tp"]
            fp += outcome["fp"]
            fn += outcome["fn"]
        # AP: the full low-confidence set, per IoU threshold, one-to-one matching.
        ap_by_iou: dict[float, float | None] = {}
        for threshold in METRIC_IOU_RANGE:
            flags: list[int] = []
            for sample in samples:
                truths = [truth for truth in (sample.get("ground_truth") or ())
                          if str(truth.get("category") or "") == name]
                predictions = [row for row in (sample.get("predictions") or ())
                               if str(row.get("category") or "") == name
                               and float(row.get("confidence") or 0.0) >= ap_confidence]
                if not predictions:
                    continue
                outcome = match_sample(truths, predictions, iou_threshold=threshold)
                flags.extend(1 if row["status"] == "tp" else 0 for row in
                             sorted(outcome["matches"], key=lambda item: -item["prediction"]["confidence"]))
            ap_by_iou[threshold] = average_precision(flags, gt_boxes)
        precision = tp / (tp + fp) if tp + fp else None
        recall = tp / gt_boxes if gt_boxes else None
        f1 = (2 * precision * recall / (precision + recall)
              if precision is not None and recall is not None and precision + recall else None)
        per_category[name] = {
            "gt_count": gt_boxes,
            "prediction_count": tp + fp,
            "tp": tp, "fp": fp, "fn": fn,
            "precision": None if precision is None else round(precision, 6),
            "recall": None if recall is None else round(recall, 6),
            "f1": None if f1 is None else round(f1, 6),
            "ap50": ap_by_iou.get(0.5),
            "ap50_95": (None if any(ap_by_iou.get(threshold) is None
                                    for threshold in METRIC_IOU_RANGE)
                        else round(sum(ap_by_iou[threshold] or 0.0
                                       for threshold in METRIC_IOU_RANGE)
                                   / len(METRIC_IOU_RANGE), 6)),
            "uncomputable": ("NO_GROUND_TRUTH" if not gt_boxes else ""),
        }
    evaluable = [row for row in per_category.values() if row["gt_count"] > 0]
    map50 = (round(sum(row["ap50"] or 0.0 for row in evaluable) / len(evaluable), 6)
             if evaluable else None)
    map50_95 = (round(sum(row["ap50_95"] or 0.0 for row in evaluable) / len(evaluable), 6)
                if evaluable and all(row["ap50_95"] is not None for row in evaluable) else None)
    totals = {
        "ground_truth_count": sum(row["gt_count"] for row in per_category.values()),
        "prediction_count": sum(row["prediction_count"] for row in per_category.values()),
        "tp": sum(row["tp"] for row in per_category.values()),
        "fp": sum(row["fp"] for row in per_category.values()),
        "fn": sum(row["fn"] for row in per_category.values()),
    }
    return {
        "policy_version": POLICY_VERSION,
        "categories": names,
        "per_category": per_category,
        "totals": totals,
        "map50": map50,
        "map50_95": map50_95,
        "protocol": {
            "match_iou": match_iou,
            "ap_iou_range": list(METRIC_IOU_RANGE),
            "working_confidence": confidence,
            "ap_confidence": ap_confidence,
            "max_detections": MAX_DETECTIONS,
            "matching": "one_to_one_greedy_class_aware",
        },
        "notes": [
            "AP 使用低置信度全集并按置信度排序计算，不使用显示阈值过滤后的少量框。",
            "没有 GT 正样本的类别不计算 AP/Recall，显示为未计算。",
            "本结果只说明母模型在本次素材上的表现，不构成正式版本独立性结论。",
        ],
    }


__all__ = [
    "AP_CONFIDENCE",
    "METRIC_IOU",
    "METRIC_IOU_RANGE",
    "MetricError",
    "POLICY_VERSION",
    "average_precision",
    "evaluate_categories",
    "iou_xyxy",
    "match_sample",
]
