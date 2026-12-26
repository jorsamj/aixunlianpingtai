"""RKNN-Toolkit2 runtime probing shared by Agent capability and conversion paths."""
from __future__ import annotations

import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Product-requestable Rockchip NPU chips. RKNN-Toolkit2 platform codes are the
# canonical identity: RK3566 builds as the RK3568 platform and RK3588S as RK3588.
RKNN_CHIP_PLATFORM_ALIASES = {"rk3566": "rk3568", "rk3588s": "rk3588"}
RKNN_PLATFORM_CHIPS = ("rk3568", "rk3576", "rk3588")
RKNN_SUPPORTED_CHIPS = ("rk3566", "rk3568", "rk3576", "rk3588", "rk3588s")
REMOTE_RKNN_CHIPS = RKNN_PLATFORM_CHIPS
RKNN_ONNX_DEPENDENCY_CODE = "RKNN_ONNX_DEPENDENCY_INCOMPATIBLE"


def rknn_platform_code(chip: str | None) -> str:
    """Canonical RKNN target_platform for a product chip, or "" when unsupported."""
    value = str(chip or "").strip().lower()
    if value in RKNN_CHIP_PLATFORM_ALIASES:
        return RKNN_CHIP_PLATFORM_ALIASES[value]
    return value if value in RKNN_PLATFORM_CHIPS else ""


def rknn_precision_values(raw: Any) -> list[str]:
    if not isinstance(raw, (list, tuple, set)):
        return []
    return sorted({value.strip().lower() for value in raw
                   if isinstance(value, str) and value.strip().lower() in {"fp16", "int8"}})


def rknn_supported_chips(raw: Any) -> tuple[list[str], bool]:
    """Return unique reported chips in order, plus a malformed-report flag."""
    if not isinstance(raw, (list, tuple)):
        return [], True
    values = [value.strip().lower() for value in raw if isinstance(value, str)]
    return list(dict.fromkeys(value for value in values if value in RKNN_SUPPORTED_CHIPS)), len(values) != len(raw)


def rknn_precision_matrix_field(evidence: dict) -> str:
    return next((name for name in ("chip_capabilities", "precision_capabilities") if name in evidence), "")


def rknn_chip_precisions(evidence: dict, *, agent_report: bool = False) -> dict[str, list[str]]:
    """Use only observed combinations, keeping the existing legacy Agent fallback."""
    chips, malformed = rknn_supported_chips(evidence.get("supported_chips"))
    tool = set(rknn_precision_values(evidence.get("supported_precisions")))
    field = rknn_precision_matrix_field(evidence)
    if not field:
        has_legacy_evidence = not malformed and (len(chips) == 1 or (agent_report and len(tool) == 1))
        return {chip: sorted(tool) if has_legacy_evidence else [] for chip in chips}
    matrix = evidence[field]
    reported: dict[str, set[str]] = {}
    if isinstance(matrix, dict):
        for name, entry in matrix.items():
            if not isinstance(name, str):
                continue
            key = name.strip().lower()
            raw = entry.get("precisions") if isinstance(entry, dict) else entry
            values = set(rknn_precision_values(raw))
            if key in reported and reported[key] != values:
                values = set()
            reported[key] = values
    restrict_to_tool = not agent_report or "supported_precisions" in evidence
    return {chip: sorted(reported.get(chip, set()) & tool if restrict_to_tool else reported.get(chip, set()))
            for chip in chips}


def rknn_onnx_dependency_error(onnx_version: str, mapping_available: bool) -> str:
    """Validate the legacy ONNX API used by RKNN-Toolkit2 2.3.2.

    The check must run in the RKNN Python interpreter, not the platform venv.
    """
    if mapping_available:
        return ""
    version = str(onnx_version or "未知").strip()
    return (
        f"RKNN-Toolkit2 与当前 ONNX {version} 不兼容（缺少 onnx.mapping）。"
        "请在该 RKNN 转换节点的 Python 环境中安装兼容版本 onnx==1.18.0，"
        "核验 onnx.mapping 存在后重试。无需重新训练或导出模型。"
    )



def probe_rknn_toolkit(
    python_path: str | Path | None = None,
    *,
    timeout: float = 20.0,
    target_chips: list[str] | None = None,
) -> dict[str, Any]:
    candidates=list(dict.fromkeys(
        rknn_platform_code(chip) or str(chip).strip().lower()
        for chip in (target_chips if target_chips is not None else REMOTE_RKNN_CHIPS)
    ))
    if any(not re.fullmatch(r"rk\d{4}",chip) for chip in candidates):
        raise ValueError("RKNN目标编码非法")
    candidate = Path(str(python_path or sys.executable).strip()).expanduser()
    try:
        executable = candidate.resolve()
    except (OSError, RuntimeError):
        executable = candidate
    result = {
        "available": False,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "python_executable": str(executable),
        "version": "",
        "onnx_version": "",
        "onnx_mapping_available": False,
        "supported_chips": [],
        "error": "",
        "error_code": "",
    }
    if not executable.is_file():
        result["error"] = "RKNN Python executable does not exist"
        return result

    script = """
import importlib.metadata as metadata
import json
import onnx
from rknn.api import RKNN

chips = []
for chip in __TARGET_CHIPS__:
    runtime = RKNN(verbose=False)
    try:
        code = runtime.config(target_platform=chip)
        if code in (None, 0):
            chips.append(chip)
    except Exception:
        pass
    finally:
        try:
            runtime.release()
        except Exception:
            pass

print(json.dumps({
    "version": metadata.version("rknn-toolkit2"),
    "onnx_version": str(getattr(onnx, "__version__", "")),
    "onnx_mapping_available": hasattr(onnx, "mapping"),
    "supported_chips": chips,
}, ensure_ascii=False))
""".strip().replace("__TARGET_CHIPS__",repr(candidates))

    try:
        completed = subprocess.run(
            [str(executable), "-c", script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=max(1.0, float(timeout)),
            shell=False,
        )
    except (OSError, subprocess.SubprocessError) as error:
        result["error"] = f"{type(error).__name__}: {error}"
        return result
    if completed.returncode != 0:
        result["error"] = (
            completed.stderr
            or completed.stdout
            or "RKNN-Toolkit2 probe failed"
        )[-2000:]
        return result
    try:
        payload = json.loads((completed.stdout or "").strip().splitlines()[-1])
    except (IndexError, json.JSONDecodeError) as error:
        result["error"] = f"invalid RKNN probe output: {error}"
        return result

    version = str(payload.get("version") or "").strip()
    onnx_version = str(payload.get("onnx_version") or "").strip()
    mapping_available = payload.get("onnx_mapping_available") is True
    result["version"] = version
    result["onnx_version"] = onnx_version
    result["onnx_mapping_available"] = mapping_available
    incompatible = rknn_onnx_dependency_error(onnx_version, mapping_available)
    if incompatible:
        result["error_code"] = RKNN_ONNX_DEPENDENCY_CODE
        result["error"] = incompatible
        return result
    reported = {
        str(value or "").strip().lower()
        for value in (payload.get("supported_chips") or [])
    }
    chips = [chip for chip in candidates if chip in reported]
    if not chips:
        result["version"] = version
        result["error"] = (
            "RKNN-Toolkit2 imported but no requested target platform "
            f"({', '.join(candidates)}) passed target_platform config probing"
        )
        return result
    result.update(
        available=True,
        version=version,
        supported_chips=chips,
        error="",
    )
    return result


__all__ = [
    "REMOTE_RKNN_CHIPS",
    "RKNN_CHIP_PLATFORM_ALIASES",
    "RKNN_ONNX_DEPENDENCY_CODE",
    "RKNN_PLATFORM_CHIPS",
    "RKNN_SUPPORTED_CHIPS",
    "probe_rknn_toolkit",
    "rknn_onnx_dependency_error",
    "rknn_platform_code",
]
