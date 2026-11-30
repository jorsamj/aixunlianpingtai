"""Isolated inspection of an imported PT checkpoint.

The web process never loads an untrusted checkpoint. This helper runs the
Ultralytics loader in a short-lived subprocess with a bounded timeout and returns
only class names/order and framework evidence.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

INSPECT_SCRIPT = r"""
import json, sys
from ultralytics import YOLO
model = YOLO(sys.argv[1])
names = getattr(model, "names", None) or {}
rows = []
for key, value in sorted(names.items(), key=lambda item: int(item[0])):
    rows.append({"class_id": int(key), "code": str(value)})
print(json.dumps({
    "class_count": len(rows),
    "names": rows,
    "task": str(getattr(model, "task", "") or ""),
    "yolo_version": str(getattr(getattr(model, "model", None), "yaml", {}).get("yaml_file", "") or ""),
}))
"""


class PTInspectionError(RuntimeError):
    pass


def inspect_pt_checkpoint(path: str | Path, *, timeout: int = 90) -> dict[str, Any]:
    target = Path(path)
    if not target.is_file() or target.suffix.lower() != ".pt":
        raise PTInspectionError("PT checkpoint is missing or not .pt")
    try:
        result = subprocess.run(
            [sys.executable, "-c", INSPECT_SCRIPT, str(target)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise PTInspectionError(f"PT inspection failed: {error}") from error
    if result.returncode != 0:
        raise PTInspectionError((result.stderr or result.stdout or "PT inspection failed")[-1000:])
    try:
        payload = json.loads((result.stdout or "").strip().splitlines()[-1])
    except (ValueError, IndexError) as error:
        raise PTInspectionError("PT inspection returned invalid JSON") from error
    names = [
        {"class_id": int(row["class_id"]), "code": str(row["code"])}
        for row in payload.get("names") or []
        if isinstance(row, dict) and str(row.get("code") or "").strip()
    ]
    if not names or [row["class_id"] for row in names] != list(range(len(names))):
        raise PTInspectionError("PT class ids are missing or non-contiguous")
    codes = [row["code"] for row in names]
    if len(set(codes)) != len(codes):
        raise PTInspectionError("PT class codes are not unique")
    return {
        "class_count": len(names),
        "labels": names,
        "task": str(payload.get("task") or ""),
        "yolo_version": str(payload.get("yolo_version") or ""),
    }
