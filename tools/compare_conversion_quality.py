#!/usr/bin/env python3
"""Compare reference and converted-model detections in original coordinates.

Operator-invoked, software-only. Candidate boxes are expected in the model input
space; they are mapped back through letterbox before comparison. The report is
always SOFTWARE_CHECKED with HARDWARE_PENDING, never a board-accuracy verdict.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from platform_core.model_conversion_quality import build_detection_quality_report


def _size(value: str) -> tuple[int, int]:
    try:
        width, height = (int(part) for part in value.lower().split("x", 1))
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError("size must be WIDTHxHEIGHT") from None
    if width <= 0 or height <= 0:
        raise argparse.ArgumentTypeError("size must be positive")
    return width, height


def _rows(path: Path) -> list[dict]:
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if isinstance(value, dict):
        value = value.get("detections")
    if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
        raise ValueError(f"{path} must contain a detection array")
    return value


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--source", type=_size, required=True, help="original WxH")
    parser.add_argument("--input", type=_size, required=True, help="model input WxH")
    parser.add_argument("--color-order", choices=["RGB", "BGR"], default="RGB")
    parser.add_argument("--input-layout", choices=["NCHW", "NHWC"], default="NCHW")
    parser.add_argument("--output-layout", choices=["xyxy", "xywh", "cxcywh"], default="xyxy")
    parser.add_argument("--candidate-layout", choices=["contract", "xyxy", "xywh", "cxcywh"], default="contract")
    parser.add_argument("--iou", type=float, default=0.5)
    parser.add_argument("--confidence", type=float, default=None)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        report = build_detection_quality_report(
            _rows(args.reference),
            _rows(args.candidate),
            source_width=args.source[0],
            source_height=args.source[1],
            input_width=args.input[0],
            input_height=args.input[1],
            preprocess_contract={
                "color_order": args.color_order,
                "input_layout": args.input_layout,
                "output_layout": args.output_layout,
            },
            candidate_layout=args.candidate_layout,
            iou_threshold=args.iou,
            confidence_threshold=args.confidence,
        )
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"CONVERSION_QUALITY_INPUT_INVALID: {error}", file=sys.stderr)
        return 2
    text = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True)
    if args.output:
        args.output.write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
