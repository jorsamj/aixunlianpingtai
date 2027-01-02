"""Read-only TPU-MLIR capability checks shared by existing conversion owners.

A runnable compiler environment is not evidence of successful compilation or board validation.
"""
from __future__ import annotations

import ast
import hashlib
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Mapping

from .conversion import ConversionError


SOPHON_ENVIRONMENT_CODES = frozenset({"TPU_MLIR_NOT_FOUND", "TPU_MLIR_UNAVAILABLE"})
SOPHON_VALIDATION_EXECUTION_SCHEMA = "sophon-validation-execution-v1"
SOPHON_MISSING_TPU_REASONS = frozenset({
    "tpu_ir_reference_missing", "tpu_ir_reference_missing_or_cleaned",
})
DIRECT_ONNX_LABEL_EVIDENCE_SCHEMA = "sophon-direct-onnx-label-evidence-v1"
DIRECT_ONNX_CLASS_MAPPING_STATUS = "verified_direct_onnx_and_version"


def sophon_missing_tpu_reference_blocks_delivery(value: Any) -> bool:
    """Fail-closed admission check for receipts/manifests/jobs missing official TPU reference comparison."""
    if not isinstance(value, Mapping):
        return False
    if isinstance(value.get("sophon_validation"), Mapping):
        return sophon_missing_tpu_reference_blocks_delivery(value.get("sophon_validation"))
    if value.get("tpu_reference_missing") is True:
        return True
    if str(value.get("compiler_numeric_status") or "") == "passed_independent_source_comparison":
        # Legacy receiving status emitted only for missing-TPU independent-only runs.
        return True
    split_simulation = value.get("split_simulation")
    if isinstance(split_simulation, Mapping) and split_simulation.get("tpu_reference") is None:
        for item in split_simulation.get("not_executed") or []:
            if (isinstance(item, Mapping)
                    and str(item.get("reason") or "") in SOPHON_MISSING_TPU_REASONS):
                return True
    execution = value.get("validation_execution")
    if isinstance(execution, Mapping):
        official = execution.get("official")
        if isinstance(official, Mapping):
            for key in ("tpu_ir_comparison", "bmodel_vs_tpu_reference"):
                item = official.get(key)
                if (isinstance(item, Mapping)
                        and str(item.get("status") or "").upper() == "NOT_EXECUTED"
                        and str(item.get("reason") or "") in SOPHON_MISSING_TPU_REASONS):
                    return True
    job_evidence = value.get("execution_evidence")
    if isinstance(job_evidence, Mapping):
        if job_evidence.get("tpu_reference_missing") is True:
            return True
        if str(job_evidence.get("compiler_numeric_status") or "") == "passed_independent_source_comparison":
            return True
    if (str(value.get("numeric_compare_status") or "").upper() == "NOT_EXECUTED"
            and str(value.get("numeric_compare_reason") or "") in SOPHON_MISSING_TPU_REASONS
            and value.get("numeric_compare_verified") is not True):
        return True
    return False


def direct_onnx_label_evidence_verified(evidence: Any, *, labels, source_sha256: str,
                                        algorithm_id: str = "", version_id: str = "",
                                        layout: str = "") -> bool:
    """Validate direct-ONNX label evidence semantics without claiming PT verification."""
    if not isinstance(evidence, Mapping):
        return False
    checks = evidence.get("checks") if isinstance(evidence.get("checks"), Mapping) else {}
    ordered = evidence.get("label_codes")
    if (evidence.get("schema") != DIRECT_ONNX_LABEL_EVIDENCE_SCHEMA
            or evidence.get("source_kind") != "direct_onnx"
            or evidence.get("status") != "verified"
            or not isinstance(ordered, list) or list(ordered) != list(labels or [])):
        return False
    if str(evidence.get("source_sha256") or "").lower() != str(source_sha256 or "").lower():
        return False
    if algorithm_id and str(evidence.get("algorithm_id") or "") != str(algorithm_id):
        return False
    if version_id and str(evidence.get("version_id") or "") != str(version_id):
        return False
    source_check = checks.get("source_sha256") if isinstance(checks.get("source_sha256"), Mapping) else {}
    authority = checks.get("authority") if isinstance(checks.get("authority"), Mapping) else {}
    label_order = checks.get("label_order") if isinstance(checks.get("label_order"), Mapping) else {}
    binding = checks.get("label_binding") if isinstance(checks.get("label_binding"), Mapping) else {}
    metadata = checks.get("onnx_metadata_names") if isinstance(checks.get("onnx_metadata_names"), Mapping) else {}
    output_contract = checks.get("output_contract") if isinstance(checks.get("output_contract"), Mapping) else {}
    if source_check.get("matched") is not True or authority.get("verified") is not True:
        return False
    if label_order.get("verified") is not True or label_order.get("codes") != list(labels or []):
        return False
    if binding.get("verified") is not True:
        return False
    if metadata.get("status") != "matched" or metadata.get("names") != list(labels or []):
        return False
    if output_contract.get("status") != "verified":
        return False
    if layout and str(output_contract.get("layout") or "") != str(layout):
        return False
    return True
SOPHON_SOLUTION = "请在官方TPU-MLIR容器或独立Linux环境配置python_path/tool_root并重新检测；不要混装到训练Python。"


# Official v1.30.2 regression/chip.py; compatibility evidence, not business chips.
SOPHON_1302_FLOAT_RULES = {
    "bm1684": ["fp32"], "bm1684x": ["fp16", "fp32"], "bm1688": ["fp16", "fp32"],
    "cv186x": ["fp16", "fp32"], "bm1690": ["fp16", "fp32"], "bm1690e": ["fp16", "fp32"],
}


def is_sophon_1302_compatible(version):
    """Match only an already-extracted TPU-MLIR 1.30.2 version token."""
    return isinstance(version, str) and re.fullmatch(
        r"v?1\.30\.2(?:(?:-g[0-9a-f]{7,40})?-[0-9]{8})?", version,
    ) is not None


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

# Exact bytes after the v1.30.2 release_pip.sh import and branding rewrites.
_WHEEL_RETENTION_1302 = {
    "protocol": "sophon-gen-test-input-keep-wheel-artifacts-v1",
    "model_deploy_sha256": "02555a91d1617ff70a18cbe53b3e32acd19546812224090ada0c5de4052c7e9c",
    "auto_remove_sha256": "b7a175712f5c642290bbfb3a5000ea319e3c932b3ddc4f015ba6e73bec5c7c2f",
    "mlir_shell_sha256": "f9aeafba76e5392ffc21506343ae15e30cdba15456294b61907213ab76931ae7",
}

# PyPI tpu_mlir 1.30.2 Linux release wheel, checked against its RECORD.
_PUBLISHED_WHEEL_RETENTION_1302 = {
    "protocol": "sophon-gen-test-input-keep-published-wheel-v1",
    "model_deploy_sha256": "02555a91d1617ff70a18cbe53b3e32acd19546812224090ada0c5de4052c7e9c",
    "auto_remove_sha256": "b7a175712f5c642290bbfb3a5000ea319e3c932b3ddc4f015ba6e73bec5c7c2f",
    "mlir_shell_sha256": "f01c08e31b38be5a15312e741bd62eb4fa9f40f041e9b4d613afb9921b2874ae",
    "wheel_entry_sha256": "ddbf1bbb0056c61ac8225420894c01b2b2fea33d6ea017c484a9a77e742d9ded",
    "wheel_init_sha256": "d118c1c77c6a05f0b1522e82f65059fd0dcaa6c88c1db2634c04783f2995d780",
}

_WHEEL_LAUNCHERS = tuple(ast.dump(ast.parse(source)) for source in (
    """import sys
from tpu_mlir.entry import model_deploy
if __name__ == '__main__':
    sys.argv[0] = sys.argv[0].removesuffix('.exe')
    sys.exit(model_deploy())
""",
    """import re
import sys
from tpu_mlir.entry import model_deploy
if __name__ == '__main__':
    sys.argv[0] = re.sub(r'(-script\\.pyw|\\.exe)?$', '', sys.argv[0])
    sys.exit(model_deploy())
""",
))

_WHEEL_DEPLOY_ENTRY = '''
def model_deploy():
    file_name = f"{os.getenv('TPUC_ROOT')}/python/tools/model_deploy.py"
    run_subprocess_py(file_name)
'''

_FIND_WHEEL_PACKAGE = '''
import importlib.metadata
import importlib.util
from pathlib import Path
import os
import sys

sys.path[0] = sys.argv[1]
spec = importlib.util.find_spec("tpu_mlir")
package = Path(importlib.metadata.distribution("tpu_mlir").locate_file("tpu_mlir")).resolve()
if not spec or not spec.origin or Path(spec.origin).resolve() != package / "__init__.py":
    print("package_import_mismatch")
elif Path(os.environ.get("TPUC_ROOT", str(package))).resolve() != package:
    print("tpuc_root_mismatch")
else:
    print(package)
'''


def _source_sha256(path):
    try:
        if not path.is_file() or path.is_symlink():
            return ""
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return ""


def _wheel_deploy_source(launcher: Path, python_path: str, env: Mapping[str, str], timeout: float,
                         diagnostic: dict[str, Any]) -> Path | None:
    # The installed entry script imports tpu_mlir under the configured SDK
    # interpreter. Resolve the same import without executing package initialization.
    try:
        direct = launcher.parts[-4:] == ("tpu_mlir", "python", "tools", "model_deploy.py")
        diagnostic["entry_resolution"] = "launcher_unverified"
        if not direct and (launcher.stat().st_size > 16_384 or
                           ast.dump(ast.parse(launcher.read_text(encoding="utf-8-sig"))) not in _WHEEL_LAUNCHERS):
            return None
        diagnostic["entry_resolution"] = "package_or_interpreter_mismatch"
        result = subprocess.run(
            [python_path, "-c", _FIND_WHEEL_PACKAGE, str(launcher.parent)],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            env=dict(env), timeout=timeout,
        )
        if result.returncode or not result.stdout.strip():
            return None
        resolved = result.stdout.strip()
        if resolved in {"package_import_mismatch", "tpuc_root_mismatch"}:
            diagnostic["entry_resolution"] = resolved
            return None
        package = Path(resolved)
        if not package.is_absolute():
            return None
        implementation = package / "python" / "tools" / "model_deploy.py"
        if direct:
            if launcher != implementation:
                return None
            diagnostic["entry_resolution"] = "direct_wheel_script"
            return implementation
        diagnostic["entry_resolution"] = "package_entry_unverified"
        entry = package / "entry.py"
        if entry.is_symlink() or entry.stat().st_size > 256_000:
            return None
        syntax = ast.parse(entry.read_text(encoding="utf-8"))
        functions = [node for node in syntax.body if isinstance(node, ast.FunctionDef) and node.name == "model_deploy"]
        expected = ast.parse(_WHEEL_DEPLOY_ENTRY).body[0]
        if len(functions) == 1 and ast.dump(functions[0]) == ast.dump(expected):
            diagnostic["entry_resolution"] = "wheel_wrapper_verified"
            return implementation
    except (OSError, SyntaxError, UnicodeError, subprocess.SubprocessError):
        pass
    return None


def _retention_source_hashes(script: Path) -> dict[str, str]:
    utilities = script.parent.parent / "utils"
    return {
        "model_deploy_sha256": _source_sha256(script),
        "auto_remove_sha256": _source_sha256(utilities / "auto_remove.py"),
        "mlir_shell_sha256": _source_sha256(utilities / "mlir_shell.py"),
    }


def sophon_retention_proof(
    launcher: str, *, python_path: str, env: Mapping[str, str], timeout: float,
    diagnostic: dict[str, Any] | None = None,
) -> dict[str, str] | None:
    """Identify source installs and the official v1.30.2 wheel independently."""
    diagnostic = diagnostic if diagnostic is not None else {}
    script = Path(launcher)
    actual = _retention_source_hashes(script)
    if all(actual.get(key) == value for key, value in SOPHON_RETENTION_1302.items() if key != "protocol"):
        diagnostic["entry_resolution"] = "official_source_verified"
        return dict(SOPHON_RETENTION_1302)
    wheel_source = _wheel_deploy_source(script, python_path, env, timeout, diagnostic)
    if wheel_source is None:
        return None
    package = wheel_source.parents[2]
    actual = {**_retention_source_hashes(wheel_source),
              "wheel_entry_sha256": _source_sha256(package / "entry.py"),
              "wheel_init_sha256": _source_sha256(package / "__init__.py")}
    mismatches = {}
    for approved in (_WHEEL_RETENTION_1302, _PUBLISHED_WHEEL_RETENTION_1302):
        different = [key for key, value in approved.items() if key != "protocol" and actual.get(key) != value]
        if not different:
            return dict(approved)
        mismatches[approved["protocol"]] = different
    diagnostic["source_mismatches"] = mismatches
    return None


def sophon_artifact_retention_verified(environment):
    """Accept retention only with exact proof from this audited SDK source set."""
    proof = environment.get("artifact_retention") or {}
    return (is_sophon_1302_compatible(environment.get("version"))
            and proof.get("supported") is True
            and any(all(proof.get(key) == value for key, value in approved.items())
                    for approved in (SOPHON_RETENTION_1302, _WHEEL_RETENTION_1302, _PUBLISHED_WHEEL_RETENTION_1302)))


def sophon_chip_capabilities(probe):
    chips = probe.get("declared_chips") or probe.get("supported_chips") or []
    precision_values = probe.get("declared_precisions") or probe.get("supported_precisions") or []
    if not isinstance(chips, list) or not isinstance(precision_values, list):
        return {}
    declared = {chip.strip().lower() for chip in chips if isinstance(chip, str)}
    precisions = {value.strip().lower() for value in precision_values if isinstance(value, str)}
    version = str(probe.get("version") or "")
    rules = SOPHON_1302_FLOAT_RULES if is_sophon_1302_compatible(version) else {
        "bm1684x":["fp16"], "bm1688":["fp16"]}
    return {chip:{"precisions":[p for p in allowed if p in precisions],
                  "chip_option":probe.get("chip_option") or "--chip",
                  "evidence":"tpu-mlir-v1.30.2-regression/chip.py" if rules is SOPHON_1302_FLOAT_RULES else "existing-verified-fp16-contract"}
            for chip,allowed in rules.items() if chip in declared and any(p in precisions for p in allowed)}


def sophon_resource_capabilities(resource):
    """Validate persisted per-chip evidence against the SDK declaration and its observation."""
    observation = resource.get("detection") or {}
    if (resource.get("status") != "ready" or "sophon" not in (resource.get("targets") or [])
            or observation.get("state", "available") != "available" or resource.get("detection_error")):
        return {}
    probe = resource.get("sophon_probe")
    if not isinstance(probe, dict) or probe.get("available") is not True:
        return {}
    version = str(probe.get("version") or "").strip()
    if not version or version != str(resource.get("version") or "").strip():
        return {}
    matrix = sophon_probe_evidence(probe, require_matrix=True)
    summary = sophon_capability_fields(matrix)
    for field in ("supported_chips", "supported_precisions"):
        values = resource.get(field)
        if not isinstance(values, list) or any(not isinstance(value, str) for value in values) or sorted(values) != summary[field]:
            return {}
    if "chip_capabilities" in resource and resource["chip_capabilities"] != matrix:
        return {}
    return matrix


def sophon_probe_evidence(probe, *, require_matrix=False):
    if not isinstance(probe, dict) or probe.get("available") is not True or not str(probe.get("version") or "").strip():
        return {}
    audited = sophon_chip_capabilities(probe)
    evidence = probe.get("chip_capabilities")
    if evidence is None and (not require_matrix or len(audited) == 1):
        evidence = audited
    if not isinstance(evidence, dict) or not evidence:
        return {}
    matrix = {}
    for raw_code, item in evidence.items():
        code = raw_code.strip().lower() if isinstance(raw_code, str) else ""
        if code not in audited or code in matrix or not isinstance(item, dict):
            return {}
        precisions = item.get("precisions")
        if not isinstance(precisions, list) or not precisions or any(
            precision not in audited[code]["precisions"] for precision in precisions
        ):
            return {}
        matrix[code] = {**audited[code], "precisions": sorted(set(precisions))}
    return matrix


def sophon_capability_fields(matrix):
    return {
        "chip_capabilities": matrix,
        "supported_chips": sorted(matrix),
        "supported_precisions": sorted({p for cap in matrix.values() for p in cap["precisions"]}),
    }


def _find(paths, *, search_path=None, preserve_symlink=False):
    for raw in paths:
        if not raw:
            continue
        path = Path(str(raw)).expanduser()
        if path.is_file():
            return str(path.absolute() if preserve_symlink else path.resolve())
        found = shutil.which(str(raw), path=search_path)
        if found:
            return found
    return ""


def find_sophon_tools(resource: Mapping[str, Any], *, search_path: str | None = None) -> dict[str, str]:
    root = Path(str(resource.get("tool_root") or "."))
    tools = {}
    for role, name in (("model_transform", "model_transform.py"), ("model_deploy", "model_deploy.py"),
                       ("run_calibration", "run_calibration.py"), ("model_tool", "model_tool"),
                       ("npz_tool", "npz_tool.py"), ("model_runner", "model_runner.py")):
        tools[role] = _find([resource.get(role + "_path"), root/name, root/"python"/"tools"/name,
                             root/"bin"/name, root/"tools"/name, name], search_path=search_path)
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
    py = str(python_path or _find([resource.get("python_path")], preserve_symlink=True) or "").strip()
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
    # Preserve the configured interpreter invocation path so Python can locate
    # pyvenv.cfg and use this environment's site-packages.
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


def _probe_toolchain(
    resource: Mapping[str, Any], python_path: str, *, timeout: float,
    execution_env: dict[str, str] | None = None,
) -> dict[str, Any]:
    tools: dict[str, str] = {}
    result = dict(available=False, python_path=python_path, tools=tools, version="",
                  supported_chips=[], supported_precisions=[], error_code="TPU_MLIR_NOT_FOUND",
                  error="", solution=SOPHON_SOLUTION, execution_environment="configured-python",
                  calibration_available=False, numeric_compare_verified=False,
                  reference_supported=False, numeric_compare_status="UNSUPPORTED")
    if not python_path:
        result["error"] = "TPU-MLIR缺失：python_path（必须显式配置独立解释器）"
        return result
    try:
        sdk_env = execution_env if execution_env is not None else sophon_subprocess_env(resource, python_path=python_path)
        tools.update(find_sophon_tools(resource, search_path=sdk_env.get("PATH", "")))
        missing = [key for key in ("model_transform", "model_deploy", "model_tool") if not tools[key]]
        if missing:
            result["error"] = "TPU-MLIR缺失：" + "、".join(missing)
            return result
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
        version = re.search(r"(?<![\w.])v?\d+\.\d+(?:\.\d+)?[^\s]*", output)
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
        retention_diagnostic = {"entry_resolution": "retention_flags_unavailable"}
        retention = (sophon_retention_proof(
                         tools["model_deploy"], python_path=python_path, env=sdk_env, timeout=timeout,
                         diagnostic=retention_diagnostic,
                     )
                     if result["separate_bmodel_simulation"]
                     and re.search(r"(?<![\w-])--gen_test_input(?![\w-])", help_texts["model_deploy"]) is not None
                     else None)
        result["artifact_retention"] = ({"supported": True, **retention, **retention_diagnostic} if retention else {
            "supported": False,
            **retention_diagnostic,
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


def probe_sophon_toolchain(resource: Mapping[str, Any], *, timeout: float = 10) -> dict[str, Any]:
    python_path = _find([resource.get("python_path")], preserve_symlink=True)
    return _probe_toolchain(resource, python_path, timeout=timeout)


def require_sophon_toolchain(resource: Mapping[str, Any], *, chip: str = "", precision: str = "") -> dict[str, Any]:
    python_path = _find([resource.get("python_path")], preserve_symlink=True)
    try:
        sdk_env = sophon_subprocess_env(resource, python_path=python_path) if python_path else None
    except (RuntimeError, OSError, subprocess.SubprocessError) as error:
        raise ConversionError("TPU_MLIR_UNAVAILABLE", str(error), solution=SOPHON_SOLUTION) from error
    result = _probe_toolchain(resource, python_path, timeout=10, execution_env=sdk_env)
    if not result["available"] or (chip and chip not in result["supported_chips"]) or (precision and precision not in result.get("chip_capabilities",{}).get(chip,{}).get("precisions",[])):
        raise ConversionError(result.get("error_code") or "TPU_MLIR_UNAVAILABLE",
                              result.get("error") or f"TPU-MLIR未确认芯片{chip}", solution=SOPHON_SOLUTION)
    # Only the Worker consumes this result. Public probes never return env values.
    return {**result, "subprocess_env": sdk_env}
