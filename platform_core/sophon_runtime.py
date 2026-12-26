"""Read-only TPU-MLIR capability checks shared by existing conversion owners.

A runnable compiler environment is not evidence of successful compilation or board validation.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import hashlib
from pathlib import Path
from typing import Any, Mapping

from .conversion import ConversionError


SOPHON_ENVIRONMENT_CODES = frozenset({"TPU_MLIR_NOT_FOUND", "TPU_MLIR_UNAVAILABLE"})
SOPHON_SOLUTION = "请在官方TPU-MLIR容器或独立Linux环境配置python_path/tool_root并重新检测；不要混装到训练Python。"


# Official v1.30.2 regression/chip.py; compatibility evidence, not business chips.
SOPHON_1302_FLOAT_RULES = {
    "bm1684": ["fp32"], "bm1684x": ["fp16", "fp32"], "bm1688": ["fp16", "fp32"],
    "cv186x": ["fp16", "fp32"], "bm1690": ["fp16", "fp32"], "bm1690e": ["fp16", "fp32"],
}


def is_sophon_1302_compatible(version):
    """Match only an already-extracted TPU-MLIR 1.30.2 version token."""
    return isinstance(version, str) and re.fullmatch(r"v?1\.30\.2(?:-[0-9]{8})?", version) is not None


# Audited official v1.30.2 source bytes (raw.githubusercontent.com/sophgo/tpu-mlir/v1.30.2).
# --gen_test_input suppresses cleanup marks for TPU/BMODEL NPZ outputs. With explicit
# --test_input it does not synthesize input; the original deterministic input remains.
# Other SDK builds are not assumed compatible and retain the fail-closed base path.
SOPHON_RETENTION_1302 = {
    "protocol": "sophon-gen-test-input-keep-artifacts-v1",
    "model_deploy_sha256": "e9e617c901814ea4082335e8dec3962e7741719d526dcf66873cc9185558539e",
    "auto_remove_sha256": "1be3ea9e45a88bdb5b16b1705aed6036bac838e89e1d12d6b46fb6bc86481246",
    "mlir_shell_sha256": "8fd2cac71918cf237e6baac530511c47170fc1245c1268b6695af0c182b9890c",
}


def _source_sha256(path):
    try:
        if not path.is_file() or path.is_symlink():
            return ""
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return ""


def sophon_retention_proof(tool):
    """Return a source-bound proof only for the audited official v1.30.2 files."""
    script = Path(str(tool or ""))
    siblings = script.parent.parent / "utils"
    actual = {
        "model_deploy_sha256": _source_sha256(script),
        "auto_remove_sha256": _source_sha256(siblings / "auto_remove.py"),
        "mlir_shell_sha256": _source_sha256(siblings / "mlir_shell.py"),
    }
    expected = {key: SOPHON_RETENTION_1302[key] for key in actual}
    if any(not value for value in actual.values()) or actual != expected:
        return None
    return {**SOPHON_RETENTION_1302, **actual}


def sophon_artifact_retention_verified(environment):
    """Accept retention only with exact proof from this audited SDK source set."""
    proof = environment.get("artifact_retention") or {}
    return (is_sophon_1302_compatible(environment.get("version"))
            and proof.get("supported") is True
            and all(proof.get(key) == value for key, value in SOPHON_RETENTION_1302.items()))


def sophon_chip_capabilities(probe):
    declared = set(probe.get("declared_chips") or probe.get("supported_chips") or [])
    precisions = set(probe.get("declared_precisions") or probe.get("supported_precisions") or [])
    version = str(probe.get("version") or "")
    rules = SOPHON_1302_FLOAT_RULES if is_sophon_1302_compatible(version) else {
        "bm1684x":["fp16"], "bm1688":["fp16"]}
    return {chip:{"precisions":[p for p in allowed if p in precisions],
                  "chip_option":probe.get("chip_option") or "--chip",
                  "evidence":"tpu-mlir-v1.30.2-regression/chip.py" if rules is SOPHON_1302_FLOAT_RULES else "existing-verified-fp16-contract"}
            for chip,allowed in rules.items() if chip in declared and any(p in precisions for p in allowed)}


def _find(paths):
    for raw in paths:
        if not raw:
            continue
        path = Path(str(raw)).expanduser()
        if path.is_file():
            return str(path.resolve())
        found = shutil.which(str(raw))
        if found:
            return found
    return ""


def find_sophon_tools(resource: Mapping[str, Any]) -> dict[str, str]:
    root = Path(str(resource.get("tool_root") or "."))
    tools = {}
    for role, name in (("model_transform", "model_transform.py"), ("model_deploy", "model_deploy.py"),
                       ("run_calibration", "run_calibration.py"), ("model_tool", "model_tool"),
                       ("npz_tool", "npz_tool.py"), ("model_runner", "model_runner.py")):
        tools[role] = _find([resource.get(role + "_path"), root/name, root/"python"/"tools"/name,
                             root/"bin"/name, root/"tools"/name, name])
    return tools


def tool_argv(python_path: str, role: str, path: str, *args: str) -> list[str]:
    return ([python_path, path] if role != "model_tool" or path.endswith(".py") else [path]) + list(args)


def _env_script_values(script: str, base: Mapping[str, str]) -> dict[str, str]:
    """Read an explicitly configured SDK env script without touching os.environ."""
    bash = shutil.which("bash")
    if not bash:
        raise RuntimeError("SDK env_script 需要 bash，但当前系统未找到 bash")
    process = subprocess.run(
        [bash, "-c", 'set -a; . "$1" >/dev/null 2>&1; env -0', "sophon-sdk-env", script],
        env=dict(base), capture_output=True, text=False, timeout=15,
    )
    if process.returncode != 0:
        raise RuntimeError("SDK env_script 执行失败，无法确认子进程环境")
    values = {}
    for item in (process.stdout or b"").split(b"\0"):
        if b"=" not in item:
            continue
        key, value = item.split(b"=", 1)
        values[key.decode("utf-8", "replace")] = value.decode("utf-8", "replace")
    return values


def sophon_subprocess_env(
    resource: Mapping[str, Any], *, python_path: str = "",
    base_env: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Build the isolated environment used by every TPU-MLIR subprocess.

    The SDK bin owning the configured interpreter is first on PATH so a
    ``#!/usr/bin/env python3`` helper (including npz_tool.py) resolves back into
    the SDK, not the platform Python. Inherited Python-home variables are
    removed before an explicitly configured SDK env script is sourced; values
    intentionally set by that SDK script are preserved.
    """
    py = str(python_path or _find([resource.get("python_path")]) or "").strip()
    if not py:
        raise RuntimeError("SDK python_path 未配置")
    base = dict(os.environ if base_env is None else base_env)
    for key in ("PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV", "CONDA_PREFIX", "CONDA_DEFAULT_ENV"):
        base.pop(key, None)
    env = base
    script = str(resource.get("env_script") or "").strip()
    if script:
        if not Path(script).is_file():
            raise RuntimeError(f"SDK env_script 不存在：{script}")
        env = _env_script_values(script, base)
    configured = str(resource.get("python_path") or "").strip()
    configured_path = Path(configured).expanduser() if configured else None
    # Keep the configured symlink/bin identity for PATH; resolve the executable
    # only for execution. A symlink into another environment is still isolated
    # by the SDK bin/LD_LIBRARY_PATH contract.
    python_bin = str(
        configured_path.parent if configured_path is not None and configured_path.is_file()
        else Path(py).expanduser().parent
    )
    env["PATH"] = python_bin + (os.pathsep + env["PATH"] if env.get("PATH") else "")
    env["PYTHONNOUSERSITE"] = "1"
    root = Path(str(resource.get("tool_root") or "")).expanduser() if resource.get("tool_root") else None
    library_dirs = [python_bin]
    if root is not None:
        library_dirs.extend([str(root / "lib"), str(root / "lib64"), str(root / "python" / "lib")])
    current_ld = str(env.get("LD_LIBRARY_PATH") or "")
    entries = [item for item in current_ld.split(os.pathsep) if item]
    for directory in library_dirs:
        if directory and directory not in entries:
            entries.insert(0, directory)
    if entries:
        env["LD_LIBRARY_PATH"] = os.pathsep.join(entries)
    return env


def _probe_npz_compare(python_path: str, npz_tool: str, env: Mapping[str, str], timeout: float):
    """Exercise a real minimal NPZ comparison; --help is not a valid gate."""
    import csv
    import tempfile

    import numpy as np
    from .deployment.sophon_numeric import read_official_comparison

    with tempfile.TemporaryDirectory(prefix="sophon-npz-probe-") as directory:
        root = Path(directory)
        report = root / "report.csv"

        def probe(left_values, right_values, expected_keys):
            left, right = root / "left.npz", root / "right.npz"
            for path in (left, right, report):
                path.unlink(missing_ok=True)
            np.savez(left, **left_values)
            np.savez(right, **right_values)
            command = [python_path, npz_tool, "compare", str(left), str(right),
                       "--tolerance", "0.99,0.90", "--forall", "--save", str(report)]
            try:
                completed = subprocess.run(
                    command, capture_output=True, text=True, encoding="utf-8",
                    errors="replace", timeout=timeout, env=dict(env),
                )
            except (OSError, subprocess.SubprocessError) as error:
                return None, str(error), None
            output = (completed.stdout or "") + (completed.stderr or "")
            failed = None
            try:
                failed = read_official_comparison(report, set(expected_keys))
            except (OSError, ValueError, UnicodeError, csv.Error):
                pass
            return completed.returncode, output, failed

        one = {"output": np.ones((1, 2), dtype=np.float32)}
        # Positive: a real compare must emit a complete, parseable pass report.
        rc, output, failed = probe(one, {"output": np.ones((1, 2), dtype=np.float32)}, {"output"})
        if rc is None or (rc != 0 and "ModuleNotFoundError" not in output and "ImportError" not in output):
            return None, ("npz_tool 未给出成功的最小相等对照；" + output)[-1500:]
        if "ModuleNotFoundError" in output or "ImportError" in output:
            return False, output[-1500:]
        if rc != 0 or failed != set():
            return False, ("npz_tool 正向最小比较未给出完整通过报告；" + output)[-1500:]
        # The official v1.30.2 comparator compares only same-name tensors and
        # does not fail on an empty intersection. Missing/extra outputs,
        # nonfinite values and duplicate bindings are therefore platform gates,
        # not SDK capability probes. The SDK probe must still prove that its
        # exit state and complete CSV agree on a concrete finite value mismatch.
        negatives = [
            ("明显不同", {"output": np.zeros((1, 2), dtype=np.float32)}, one, {"output"}),
        ]
        for name, left_values, right_values, expected_keys in negatives:
            rc, output, failed = probe(left_values, right_values, expected_keys)
            if rc is None:
                return False, ("npz_tool 负向探测未能执行；" + output)[-1500:]
            if "ModuleNotFoundError" in output or "ImportError" in output:
                return False, output[-1500:]
            if failed is None:
                return False, (f"npz_tool 负向样本“{name}”没有完整有效的官方报告（exit={rc}）；" + output)[-1500:]
            if rc == 0 or failed != set(expected_keys):
                # Missing report rows, an all-pass report with a nonzero exit,
                # or a failed report with zero exit are contradictions. Crashes
                # without a complete report never reach this branch as pass.
                return False, (f"npz_tool 无法识别负向样本“{name}”（exit={rc}）；" + output)[-1500:]
        return True, ""


def probe_sophon_toolchain(resource: Mapping[str, Any], *, timeout: float = 10) -> dict[str, Any]:
    tools = find_sophon_tools(resource)
    python_path = _find([resource.get("python_path")])
    result = dict(available=False, python_path=python_path, tools=tools, version="",
                  supported_chips=[], supported_precisions=[], error_code="TPU_MLIR_NOT_FOUND",
                  error="", solution=SOPHON_SOLUTION, execution_environment="configured-python",
                  calibration_available=False, numeric_compare_verified=False,
                  reference_supported=False, numeric_compare_status="UNSUPPORTED")
    missing = [key for key in ("model_transform", "model_deploy", "model_tool") if not tools[key]]
    if not python_path:
        missing.append("python_path（必须显式配置独立解释器）")
    if missing:
        result["error"] = "TPU-MLIR缺失：" + "、".join(missing)
        return result
    try:
        sdk_env = sophon_subprocess_env(resource, python_path=python_path)
        path_python = shutil.which("python3", path=sdk_env.get("PATH", "")) or shutil.which("python", path=sdk_env.get("PATH", "")) or ""
        result.update(python_bin=str(sdk_env.get("PATH", "").split(os.pathsep)[0] if sdk_env.get("PATH") else Path(python_path).parent), env_script=str(resource.get("env_script") or ""),
                      subprocess_path_python=path_python, npz_tool_probe="not_checked")
        dependency_probe = subprocess.run(
            [python_path, "-c", "import tqdm, numpy; print(tqdm.__version__, numpy.__version__)"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout, env=sdk_env,
        )
        if dependency_probe.returncode != 0:
            raise RuntimeError(
                "SDK 子进程依赖预检失败（实际解释器 "
                f"{python_path}）：{((dependency_probe.stdout or '') + (dependency_probe.stderr or ''))[-1200:]}"
            )
        result["dependency_probe"] = ((dependency_probe.stdout or "").strip()[-200:] or "ok")
        help_texts = {}
        for role in ("model_transform", "model_deploy"):
            cp = subprocess.run(tool_argv(python_path, role, tools[role], "--help"),
                                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                                env=sdk_env)
            output = (cp.stdout or "") + (cp.stderr or "")
            if cp.returncode != 0 or not output.strip():
                raise RuntimeError(f"{role}自检失败(exit={cp.returncode})：{output[-1000:]}")
            help_texts[role] = output
        # model_tool does not support --help: official builds print Usage and
        # exit nonzero. --version is its supported read-only executable probe.
        cp = subprocess.run(tool_argv(python_path, "model_tool", tools["model_tool"], "--version"),
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                            env=sdk_env)
        output = (cp.stdout or "") + (cp.stderr or "")
        model_tool_version = re.search(
            r"^\s*(?:(?:TPU-MLIR|model_tool)\s+)?(?:version\s*[:=]?\s*)?v?\d+\.\d+\.\d+(?:[-+._][A-Za-z0-9]+)*(?:\s|$)",
            output, re.I | re.M)
        if cp.returncode != 0 or not model_tool_version:
            raise RuntimeError(f"model_tool --version自检失败(exit={cp.returncode})：{output[-1000:]}")
        cp = subprocess.run(tool_argv(python_path, "model_deploy", tools["model_deploy"], "--version"),
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                            env=sdk_env)
        output = (cp.stdout or "") + (cp.stderr or "")
        version = re.search(r"(?<![\w.])v?\d+\.\d+(?:\.\d+)?(?:[.a-zA-Z0-9_-]*)", output)
        if cp.returncode != 0 or not version:
            raise RuntimeError("model_deploy --version未返回有效TPU-MLIR版本")
        # Only actual argparse chip choices may advertise product capabilities.
        choice = re.search(r"--(?:chip|processor)\s+\{([^}]+)\}", help_texts["model_deploy"], re.I)
        reported = {x.strip().lower() for x in choice.group(1).split(",")} if choice else set()
        quant = re.search(r"--quantize\s+\{([^}]+)\}",help_texts["model_deploy"],re.I)
        choices={p.strip().upper() for p in quant.group(1).split(",")} if quant else set()
        declared_precisions=[p for sdk,p in (("F16","fp16"),("F32","fp32"),("INT8","int8")) if sdk in choices]
        reference_flags = ("--test_input", "--test_result")
        deploy_flags = ("--test_input", "--test_reference")
        result.update(version=version.group(0),declared_chips=sorted(reported),
                      declared_precisions=declared_precisions,
                      offline_reference_available=(all(flag in help_texts["model_transform"] for flag in reference_flags)
                          and all(flag in help_texts["model_deploy"] for flag in deploy_flags)),
                      offline_compare_all_available="--compare_all" in help_texts["model_deploy"],
                      chip_option="--processor" if choice and choice.group(0).lower().startswith("--processor") else "--chip")
        # In the audited SDK, this flag suppresses only BModel simulation.
        # TPU IR validation still runs when --test_input is supplied.
        result["separate_bmodel_simulation"] = (
            is_sophon_1302_compatible(result["version"]) and bool(tools.get("model_runner"))
            and re.search(r"(?<![\w-])--skip_validation(?![\w-])", help_texts["model_deploy"]) is not None
        )
        retention = (sophon_retention_proof(tools.get("model_deploy"))
                     if result["separate_bmodel_simulation"]
                     and re.search(r"(?<![\w-])--gen_test_input(?![\w-])", help_texts["model_deploy"]) is not None
                     else None)
        result["artifact_retention"] = ({"supported": True, **retention} if retention else {
            "supported": False,
            "reason": "未确认当前安装的 model_deploy/auto_remove/mlir_shell 是已审计v1.30.2源码摘要；不启用生成输入保留路径",
        })
        capabilities=sophon_chip_capabilities(result)
        chips=sorted(capabilities)
        if not chips:
            raise RuntimeError("工具未报告具有芯片/精度兼容证据的编译目标")
        if tools.get("run_calibration"):
            cp = subprocess.run(tool_argv(python_path, "run_calibration", tools["run_calibration"], "--help"),
                                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                                env=sdk_env)
            result["calibration_available"] = cp.returncode == 0
        if tools.get("npz_tool"):
            npz_ok, npz_detail = _probe_npz_compare(
                python_path, tools["npz_tool"], sdk_env, timeout,
            )
            if npz_ok is False:
                raise RuntimeError("npz_tool 依赖/数值对照不可运行：" + npz_detail)
            result["npz_tool_probe"] = "passed" if npz_ok is True else "unknown_cli"
            if npz_detail:
                result["npz_tool_detail"] = npz_detail[-1000:]
        # Tool discovery, compiler executability and numeric comparison are
        # separate states. Keep the SDK's declared reference support distinct
        # from a failed probe so build_sophon can fail closed instead of silently
        # skipping the original numeric gate.
        reference_supported = bool(result.get("offline_reference_available"))
        numeric_verified = reference_supported and result.get("npz_tool_probe") == "passed"
        result["reference_supported"] = reference_supported
        result["numeric_compare_verified"] = numeric_verified
        if numeric_verified:
            result["numeric_compare_status"] = "VERIFIED"
        elif reference_supported:
            result["numeric_compare_status"] = "SUPPORTED_PROBE_FAILED"
            result["offline_reference_available"] = False
            result["numeric_compare_reason"] = (
                "SDK 声明支持数值对照，但 npz_tool 未发现或最小数值对照未取得成功证据；禁止静默跳过该质量门槛"
            )
        else:
            result["numeric_compare_status"] = "UNSUPPORTED"
            result["numeric_compare_reason"] = "SDK 未声明同时支持 model_transform/model_deploy 参考数值对照参数"
        result.update(available=True, version=version.group(0), supported_chips=chips,
                      supported_precisions=sorted({p for c in capabilities.values() for p in c["precisions"]}),
                      chip_capabilities=capabilities, error_code="", error="", solution="")
    except (OSError, subprocess.SubprocessError, RuntimeError) as error:
        result.update(error_code="TPU_MLIR_UNAVAILABLE", error=str(error)[-1500:])
    return result


def require_sophon_toolchain(resource: Mapping[str, Any], *, chip: str = "", precision: str = "") -> dict[str, Any]:
    result = probe_sophon_toolchain(resource)
    if not result["available"] or (chip and chip not in result["supported_chips"]) or (precision and precision not in result.get("chip_capabilities",{}).get(chip,{}).get("precisions",[])):
        raise ConversionError(result.get("error_code") or "TPU_MLIR_UNAVAILABLE",
                              result.get("error") or f"TPU-MLIR未确认芯片{chip}", solution=SOPHON_SOLUTION)
    return result
