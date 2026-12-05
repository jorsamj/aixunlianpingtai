#!/usr/bin/env python3
"""Read-only UAT environment inventory for the dual-GPU preparation.

Never installs, starts, stops or writes to a service/database. Basic mode reads
only local filesystem metadata; full mode additionally imports optional runtime
packages and queries `nvidia-smi` read-only. Hardware remains HARDWARE_PENDING
unless an operator supplies the independent board/UAT evidence.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

REPO_ROOT = Path(__file__).resolve().parents[1]


def _version() -> str:
    try:
        return (REPO_ROOT / "VERSION.txt").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _runtime() -> dict:
    result = {}
    for name in ("torch", "ultralytics", "cv2", "psycopg"):
        try:
            module = __import__(name)
            result[name] = str(getattr(module, "__version__", "unknown"))
        except Exception as error:  # noqa: BLE001 - optional runtime boundary
            result[name] = f"UNAVAILABLE:{type(error).__name__}"
    try:
        import torch
        result["cuda_available"] = bool(torch.cuda.is_available())
        result["cuda_device_count"] = int(torch.cuda.device_count())
    except Exception:
        result["cuda_available"] = None
        result["cuda_device_count"] = None
    return result


def _gpu_inventory() -> dict:
    try:
        completed = subprocess.run(
            ["nvidia-smi", "--query-gpu=index,name,memory.total,driver_version",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5, check=False,
        )
    except (OSError, subprocess.SubprocessError) as error:
        return {"status": "UNAVAILABLE", "reason": type(error).__name__}
    if completed.returncode != 0:
        return {"status": "UNAVAILABLE", "reason": f"exit={completed.returncode}"}
    rows = []
    for line in completed.stdout.splitlines():
        parts = [part.strip() for part in line.split(",")]
        if len(parts) == 4:
            rows.append({
                "index": parts[0], "name": parts[1],
                "memory_total_mb": parts[2], "driver": parts[3],
            })
    return {"status": "AVAILABLE", "devices": rows, "count": len(rows)}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--basic-only", action="store_true")
    parser.add_argument("--expect-gpus", type=int, default=None)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    data_dir = args.data_dir
    try:
        disk = shutil.disk_usage(data_dir if data_dir.exists() else data_dir.parent)
        disk_state = {"total": disk.total, "used": disk.used, "free": disk.free}
    except OSError:
        disk_state = {"status": "UNAVAILABLE"}
    report = {
        "report_kind": "UAT_ENVIRONMENT_INVENTORY",
        "version": _version(),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "data_dir": str(data_dir),
        "data_dir_exists": data_dir.is_dir(),
        "disk": disk_state,
        "supervisor_required": os.environ.get("MC_SUPERVISOR_REQUIRED", ""),
        "writes_performed": False,
        "hardware_status": "HARDWARE_PENDING",
    }
    if not args.basic_only:
        report["runtime"] = _runtime()
        report["gpu"] = _gpu_inventory()
    expected = args.expect_gpus
    if expected is not None:
        observed = int((report.get("gpu") or {}).get("count") or 0)
        report["expected_gpus"] = expected
        report["observed_gpus"] = observed
        report["uat_ready"] = (not args.basic_only) and observed >= expected
    text = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True)
    if args.output:
        args.output.write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    if expected is not None and not report.get("uat_ready"):
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
