"""Canonical training devices probed in the selected trainer interpreter."""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
import re
import subprocess
import sys
from typing import Any

from .performance_diagnostics import measure as performance_measure


def normalize_training_device(value: Any = "auto") -> str:
    device = str("auto" if value is None else value).strip().lower()
    if device in {"auto", "cpu"}:
        return device
    if re.fullmatch(r"[0-9]+", device):
        return f"cuda:{int(device)}"
    if re.fullmatch(r"cuda:[0-9]+", device):
        return f"cuda:{int(device[5:])}"
    raise ValueError("device must be auto, cpu, or cuda:N (legacy numeric GPU indices are accepted)")


def resolve_direct_training_assignment(
    value: Any,
    *,
    cuda_available: bool,
    cuda_devices: int,
) -> tuple[str, str]:
    """Resolve a direct/legacy training request into the explicit worker device contract."""
    requested = normalize_training_device(value)
    count = max(0, int(cuda_devices or 0))
    if requested == "auto":
        assigned = "cuda:0" if bool(cuda_available) and count > 0 else "cpu"
    else:
        assigned = requested
    if assigned.startswith("cuda:"):
        index = int(assigned[5:])
        if not bool(cuda_available) or index >= count:
            raise ValueError(f"requested CUDA device is unavailable: {assigned}")
    return requested, assigned


def training_python(data_dir: str | Path) -> str:
    path = Path(data_dir) / "ultralytics_env.json"
    try:
        configured = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return sys.executable
    if not isinstance(configured, dict):
        raise ValueError("ultralytics_env.json must contain an object")
    # Preserve a configured executable even when missing: probing must expose
    # its failure rather than silently changing the training environment.
    return str(configured.get("python_path") or sys.executable)


_PROBE = r'''
import json, os, platform, sys
report = {"python_executable": sys.executable, "torch_version": None,
          "cuda_version": None, "cuda_available": False, "device_count": 0,
          "gpus": [], "cpu_name": platform.processor() or "CPU", "error": None,
          "work_dir": os.getcwd(),
          "conda_env": os.environ.get("CONDA_PREFIX") or os.environ.get("VIRTUAL_ENV") or None,
          "ultralytics_version": None, "weights_dir": None, "datasets_dir": None, "runs_dir": None}
# Environment directories are reported even when torch is missing; an Ultralytics
# import failure must not turn the whole device probe into an error.
try:
    import ultralytics
    report["ultralytics_version"] = str(getattr(ultralytics, "__version__", "") or "") or None
    settings = getattr(ultralytics, "SETTINGS", None)
    if hasattr(settings, "get"):
        for key in ("weights_dir", "datasets_dir", "runs_dir"):
            value = settings.get(key)
            report[key] = str(value) if value else None
except Exception:
    pass
try:
    import torch
    report["torch_version"] = str(torch.__version__)
    report["cuda_version"] = getattr(torch.version, "cuda", None)
    report["cuda_available"] = bool(torch.cuda.is_available())
    report["device_count"] = int(torch.cuda.device_count())
    for index in range(report["device_count"]):
        gpu = {"id": "cuda:" + str(index), "index": index, "name": None, "uuid": None}
        try:
            props = torch.cuda.get_device_properties(index)
            gpu["name"] = str(props.name)
            uuid = getattr(props, "uuid", None)
            gpu["uuid"] = str(uuid) if uuid is not None else None
        except Exception as error:
            gpu["error"] = str(error)
        report["gpus"].append(gpu)
    if len(sys.argv) > 1:
        device = sys.argv[1]
        if device.startswith("cuda:"):
            index = int(device[5:])
            if not report["cuda_available"] or index >= report["device_count"]:
                raise RuntimeError("requested CUDA index is unavailable")
            torch.empty(1, device=device)
            torch.cuda.synchronize(index)
        else:
            torch.empty(1, device="cpu")
        report["validated_device"] = device
except Exception as error:
    report["error"] = type(error).__name__ + ": " + str(error)
print("TRAINING_DEVICES_JSON=" + json.dumps(report, ensure_ascii=True))
'''


def probe_training_devices(python_executable: str, *, validate_device: str | None = None,
                           timeout: float = 30) -> dict[str, Any]:
    argv = [str(python_executable), "-c", _PROBE]
    if validate_device is not None:
        validate_device = normalize_training_device(validate_device)
        if validate_device == "auto":
            raise ValueError("GPU_ASSIGNMENT_REQUIRED: auto must be assigned by the scheduler")
        argv.append(validate_device)
    report: dict[str, Any] = {
        "python_executable": str(python_executable), "torch_version": None,
        "cuda_version": None, "cuda_available": False, "device_count": 0,
        "gpus": [], "cpu_name": "CPU", "error": None,
        "work_dir": None, "conda_env": None, "ultralytics_version": None,
        "weights_dir": None, "datasets_dir": None, "runs_dir": None,
    }
    try:
        with performance_measure("training.devices.probe.subprocess"):
            completed = subprocess.run(
                argv, capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=timeout, env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
            )
        with performance_measure("training.devices.probe.parse"):
            lines = [line for line in completed.stdout.splitlines() if line.startswith("TRAINING_DEVICES_JSON=")]
            if not lines:
                raise RuntimeError((completed.stderr or completed.stdout or "probe produced no report")[-2000:])
            report.update(json.loads(lines[-1].split("=", 1)[1]))
            if completed.returncode:
                report["error"] = report.get("error") or f"probe exited {completed.returncode}"
    except (OSError, subprocess.SubprocessError, ValueError, RuntimeError) as error:
        report["error"] = str(error)
    report["requested_python_executable"] = str(python_executable)
    report["validation_mode"] = "torch_subprocess"
    return report


def _probe_cuda_with_nvidia_smi(
    python_executable: str,
    assigned_device: str,
    *,
    timeout: float = 5,
) -> dict[str, Any] | None:
    """Cheap scheduler-side CUDA admission check.

    The actual training process still performs the authoritative Torch tensor
    allocation, CUDA synchronization and UUID identity check. Using nvidia-smi
    here avoids paying for a second Python+Torch+CUDA cold start before the
    trainer process is launched. If nvidia-smi is unavailable or malformed we
    fall back to the original Torch subprocess probe.
    """
    device = normalize_training_device(assigned_device)
    if not device.startswith("cuda:"):
        return None
    try:
        completed = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=index,uuid,name",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=max(1.0, min(float(timeout), 5.0)),
            env=os.environ.copy(),
        )
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    if completed.returncode:
        return None
    gpus: list[dict[str, Any]] = []
    for line in completed.stdout.splitlines():
        parts = [part.strip() for part in line.split(",", 2)]
        if len(parts) != 3 or not parts[0].isdigit():
            continue
        index = int(parts[0])
        gpus.append({
            "id": f"cuda:{index}",
            "index": index,
            "uuid": parts[1] or None,
            "name": parts[2] or None,
        })
    index = int(device[5:])
    selected = next((gpu for gpu in gpus if gpu["index"] == index), None)
    if selected is None:
        return None
    return {
        "python_executable": str(python_executable),
        "requested_python_executable": str(python_executable),
        "torch_version": None,
        "cuda_version": None,
        "cuda_available": True,
        "device_count": len(gpus),
        "gpus": gpus,
        "cpu_name": "CPU",
        "error": None,
        "validated_device": device,
        "validation_mode": "nvidia_smi_admission_then_trainer_torch_validation",
    }


def discover_training_devices(python_executable: str) -> dict[str, Any]:
    report = probe_training_devices(python_executable)
    with performance_measure("training.devices.result_transform"):
        gpus = [
            {**gpu, "available": bool(report["cuda_available"] and not report["error"] and not gpu.get("error")),
             "type": "cuda", "label": f"{gpu['id']} · {gpu.get('name') or 'GPU'}"}
            for gpu in report["gpus"]
        ]
        usable = [gpu for gpu in gpus if gpu["available"]]
        cpu = {"id": "cpu", "type": "cpu", "name": report["cpu_name"], "label": "CPU",
               "available": bool(report["torch_version"] and not report["error"])}
        auto = {"id": "auto", "label": "自动（优先 GPU）", "type": "auto",
                "meaning": "由调度器分配可用 GPU；无可用 CUDA 环境时选择 CPU，设备繁忙时排队等待。"}
        return {"ok": not bool(report["error"]), **report,
                # The probe only runs on explicit demand; the timestamp says when this
                # observation was made instead of implying continuous monitoring.
                "probed_at": datetime.now(timezone.utc).isoformat(),
                "devices": [*gpus, cpu],
                "options": [*gpus, cpu, auto], "auto": auto,
                # Recommended mode must preserve scheduler ownership. Returning a
                # concrete cuda:0 here would pin the browser before the allocator
                # can select the least-contended GPU/node.
                "recommended": "auto"}


def validate_training_device(python_executable: str, assigned_device: str) -> dict[str, Any]:
    device = normalize_training_device(assigned_device)
    report = _probe_cuda_with_nvidia_smi(python_executable, device) if device.startswith("cuda:") else None
    if report is None:
        report = probe_training_devices(python_executable, validate_device=device)
    if report.get("error") or report.get("validated_device") != device:
        index = int(device[5:]) if device.startswith("cuda:") else None
        gpu = next((gpu for gpu in report["gpus"] if gpu["index"] == index), {})
        raise EnvironmentError(
            f"TRAINING_DEVICE_UNAVAILABLE: device={device}; executable={python_executable}; "
            f"Torch={report['torch_version']}; CUDA={report['cuda_version']}; "
            f"cuda_available={report['cuda_available']}; count={report['device_count']}; "
            f"index={index}; name={gpu.get('name') or 'unavailable'}; "
            f"{report.get('error') or 'device validation was not completed'}"
        )
    return report
