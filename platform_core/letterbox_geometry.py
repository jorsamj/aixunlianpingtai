"""Deterministic letterbox geometry for conversion-quality comparisons.

Keeps the resize/pad transform explicit so a converted model's boxes can be
mapped back to the original image before IoU comparison. No model or hardware
runtime is involved.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Sequence


@dataclass(frozen=True)
class LetterboxTransform:
    source_width: int
    source_height: int
    target_width: int
    target_height: int
    scale: float
    resized_width: int
    resized_height: int
    pad_x: int
    pad_y: int


def _positive_int(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{label} must be a positive integer")
    return value


def letterbox_transform(
    source_width: int,
    source_height: int,
    target_width: int,
    target_height: int,
) -> LetterboxTransform:
    width = _positive_int(source_width, "source_width")
    height = _positive_int(source_height, "source_height")
    target_w = _positive_int(target_width, "target_width")
    target_h = _positive_int(target_height, "target_height")
    scale = min(target_w / width, target_h / height)
    resized_w = max(1, min(target_w, int(round(width * scale))))
    resized_h = max(1, min(target_h, int(round(height * scale))))
    return LetterboxTransform(
        source_width=width,
        source_height=height,
        target_width=target_w,
        target_height=target_h,
        scale=scale,
        resized_width=resized_w,
        resized_height=resized_h,
        pad_x=(target_w - resized_w) // 2,
        pad_y=(target_h - resized_h) // 2,
    )


def _box(row: Mapping[str, Any]) -> tuple[float, float, float, float]:
    values = tuple(row.get(key) for key in ("x1", "y1", "x2", "y2"))
    if any(isinstance(value, bool) or not isinstance(value, (int, float)) for value in values):
        raise ValueError("box must contain numeric x1/y1/x2/y2")
    x1, y1, x2, y2 = (float(value) for value in values)
    if x2 < x1 or y2 < y1:
        raise ValueError("box coordinates are inverted")
    return x1, y1, x2, y2


def boxes_to_letterbox(
    boxes: Sequence[Mapping[str, Any]], transform: LetterboxTransform,
) -> list[dict[str, Any]]:
    """Map original-image boxes into the letterboxed input space."""
    result = []
    for row in boxes:
        x1, y1, x2, y2 = _box(row)
        result.append({
            **dict(row),
            "x1": round(x1 * transform.scale + transform.pad_x, 6),
            "y1": round(y1 * transform.scale + transform.pad_y, 6),
            "x2": round(x2 * transform.scale + transform.pad_x, 6),
            "y2": round(y2 * transform.scale + transform.pad_y, 6),
        })
    return result


def boxes_from_letterbox(
    boxes: Sequence[Mapping[str, Any]],
    transform: LetterboxTransform,
    *,
    clamp: bool = True,
) -> list[dict[str, Any]]:
    """Map letterboxed boxes back to the original image, optionally clamping."""
    result = []
    for row in boxes:
        x1, y1, x2, y2 = _box(row)
        values = [
            (x1 - transform.pad_x) / transform.scale,
            (y1 - transform.pad_y) / transform.scale,
            (x2 - transform.pad_x) / transform.scale,
            (y2 - transform.pad_y) / transform.scale,
        ]
        if clamp:
            x1, x2 = (
                min(max(value, 0.0), float(transform.source_width))
                for value in (values[0], values[2])
            )
            y1, y2 = (
                min(max(value, 0.0), float(transform.source_height))
                for value in (values[1], values[3])
            )
            values = [x1, y1, x2, y2]
        result.append({
            **dict(row),
            "x1": round(values[0], 6),
            "y1": round(values[1], 6),
            "x2": round(values[2], 6),
            "y2": round(values[3], 6),
        })
    return result
