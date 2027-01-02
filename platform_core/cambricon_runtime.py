"""MLU370-S4 offline profile and the fixed MagicMind SDK subprocess entry."""
from __future__ import annotations

import hashlib
from importlib import metadata
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import uuid

TARGET_CHIP = "mlu370"
MLU370_CHIP_ALIASES = frozenset({
    "mlu370", "mlu370-s4", "mlu370-s8", "mlu370-x4", "mlu370-x8",
})
BOARD = "mlu370-s4"  # Legacy profile board identity; historical resources keep this value.
ARCH = "mtp_372"
VERSION = "1.14.2"
HALF_INTERFACE_CONTRACT = "cambricon-mlu370-half-io-v1"
LEGACY_FP32_INTERFACE_CONTRACT = "cambricon-mlu370-fp32-io-v1"
MODEL_INPUT_DTYPE = "float16"
MODEL_OUTPUT_DTYPE = "float16"
PROFILE = "magicmind-mlu370-s4-fp16-half-io-v1"
COMPILE_CONTRACT = HALF_INTERFACE_CONTRACT


def normalize_mlu370_chip(value):
    """Map the supported MLU370 family codes to the canonical target chip.

    Unknown/other Cambricon families return an empty string so callers fail
    closed instead of silently treating them as MLU370.
    """
    text = re.sub(r"[\s_]+", "-", str(value or "").strip().lower())
    return TARGET_CHIP if text in MLU370_CHIP_ALIASES else ""


def require_mlu370_chip(value):
    chip = normalize_mlu370_chip(value)
    if not chip:
        raise ValueError(
            "MagicMind 仅支持 MLU370 系列（mlu370 / mlu370-s4 / mlu370-s8 / mlu370-x4 / mlu370-x8）"
            "并使用 mtp_372 离线编译架构"
        )
    return chip


def _magicmind_half_data_type(mm):
    """Resolve the MagicMind 1.14.2 FP16 enum exposed by the Python binding."""
    for name in ("FLOAT16", "HALF"):
        value = getattr(mm.DataType, name, None)
        if value is not None:
            return value
    raise RuntimeError("MagicMind 1.14.2 缺少 FP16/HALF DataType 枚举")


def _magicmind_dtype_name(value, half_type, float32_type):
    if value == half_type:
        return "float16"
    if float32_type is not None and value == float32_type:
        return "float32"
    return str(value).rsplit(".", 1)[-1].lower()
CONFIG_ENV = "MC_MAGICMIND_PYTHON"
CONTAINER_PROFILE_ENV = "MC_MAGICMIND_CONTAINER_PROFILE"
INPUT_SHAPE = [1, 3, 640, 640]
OUTPUT_SHAPE = [1, 5, 8400]
SDK_RECEIPT = "__MC_MAGICMIND__="
CONTAINER_MODE_ENV = "MC_MAGICMIND_CONTAINER_MODE"
BUILD_CONFIG = {
    "archs": [{ARCH: [1]}],
    "graph_shape_mutable": False,
    "precision_config": {"precision_mode": "force_float16"},
}


def validate_parameters(params):
    from .detect_contract import SUPPORTED_EXTENTS
    values = dict(params)
    chip = require_mlu370_chip(values.get("chip", TARGET_CHIP))
    if "sdk_chip_code" in values:
        require_mlu370_chip(values["sdk_chip_code"])
    values["chip"] = values["sdk_chip_code"] = chip
    for name, permitted in {
        "precision": "fp16", "batch": 1, "opset": 12, "dynamic": False,
        "simplify": False, "nms": False, "end2end": False, "calibration": False,
        "profile_id": PROFILE, "compile_contract": COMPILE_CONTRACT,
        "mlu_arch": ARCH, "cluster_num": 1,
    }.items():
        if name in values and (type(values[name]) is not type(permitted) or values[name] != permitted):
            raise ValueError(f"MLU370 固定转换配置不支持修改 {name}")
        values[name] = permitted
    raw_size = values.get("input_size")
    raw_height, raw_width = values.get("input_height"), values.get("input_width")
    if raw_size is not None and not (type(raw_size) is int and raw_size in SUPPORTED_EXTENTS):
        if not (isinstance(raw_size, (list, tuple)) and len(raw_size) == 2
                and all(type(value) is int and value in SUPPORTED_EXTENTS for value in raw_size)):
            raise ValueError("MLU370 仅支持 640 或 800 静态输入")
    if isinstance(raw_size, (list, tuple)):
        size_height, size_width = int(raw_size[0]), int(raw_size[1])
    elif type(raw_size) is int:
        size_height = size_width = raw_size
    else:
        size_height = size_width = 640
    if raw_height is not None:
        if type(raw_height) is not int or raw_height not in SUPPORTED_EXTENTS:
            raise ValueError("MLU370 仅支持 640 或 800 静态输入")
        size_height = raw_height
    if raw_width is not None:
        if type(raw_width) is not int or raw_width not in SUPPORTED_EXTENTS:
            raise ValueError("MLU370 仅支持 640 或 800 静态输入")
        size_width = raw_width
    if raw_size is None and raw_height is None and raw_width is None:
        size_height = size_width = 640
    csc = values.pop("csc", None)
    if ((csc and (not isinstance(csc, dict) or csc.get("preset") != "none" or csc.get("require_embedded")))
            or values.get("calibration_snapshot")):
        raise ValueError("MLU370 FP16 首版不支持自定义色彩转换或量化校准")
    values.update(kind="cambricon", input_size=(size_height if size_height == size_width else [size_height, size_width]),
                  input_height=size_height, input_width=size_width)
    return values


def require_source(source):
    if (source.get("kind") != "algorithm_version" or not source.get("algorithm_id")
            or not source.get("version_id") or Path(str(source.get("path") or "")).suffix.lower() not in {".pt", ".onnx"}):
        raise ValueError("请选择正式算法版本的 YOLO11 Detect PT 或可核验 ONNX")


def require_label_identity(source_trace, observed):
    from .detect_contract import validate_label_contract
    return validate_label_contract(source_trace, observed, required=True)


def compatibility_matrix():
    """Declared platform vs real SDK/board evidence for MLU370 series Detect."""
    rows = []
    for scale in ("n", "s", "m", "l", "x"):
        for extent in (640, 800):
            rows.append({
                "family": "yolo11", "scale": scale, "task": "detect", "classes": "1..1000",
                "input_shape": [1, 3, extent, extent], "precision": "fp16",
                "board": TARGET_CHIP, "arch": ARCH, "sdk_version": VERSION,
                "interface_contract": HALF_INTERFACE_CONTRACT,
                "input_dtypes": [MODEL_INPUT_DTYPE], "output_dtypes": [MODEL_OUTPUT_DTYPE],
                "platform_contract": "VERIFIED_LOCAL_CONTRACT",
                "real_sdk_compile": "SDK_REAL_NOT_VERIFIED",
                "independent_deserialization": "SDK_REAL_NOT_VERIFIED",
                "board_inference": "HARDWARE_PENDING",
                "supported": True,
            })
    for family, reason in (("yolo26", "YOLO26_COMBINATION_NOT_VERIFIED"),):
        rows.append({
            "family": family, "scale": "n/s/m/l/x", "task": "detect", "classes": "1..1000",
            "input_shape": [1, 3, 640, 640], "precision": "fp16", "board": TARGET_CHIP,
            "arch": ARCH, "sdk_version": VERSION, "supported": False,
            "platform_contract": reason, "real_sdk_compile": "SDK_REAL_NOT_VERIFIED",
            "independent_deserialization": "SDK_REAL_NOT_VERIFIED",
            "board_inference": "HARDWARE_PENDING",
        })
    for task in ("segment", "pose", "classify", "obb"):
        rows.append({
            "family": "yolo11", "scale": "n/s/m/l/x", "task": task, "classes": "n/a",
            "input_shape": None, "precision": "fp16", "board": BOARD, "arch": ARCH,
            "sdk_version": VERSION, "supported": False,
            "platform_contract": "DETECT_TASK_REJECTED",
            "real_sdk_compile": "SDK_REAL_NOT_VERIFIED",
            "independent_deserialization": "SDK_REAL_NOT_VERIFIED",
            "board_inference": "HARDWARE_PENDING",
        })
    rows.append({
        "family": "yolo11", "scale": "n/s/m/l/x", "task": "detect", "classes": "1..1000",
        "input_shape": [1, 3, 640, 640], "precision": "int8", "board": BOARD,
        "arch": ARCH, "sdk_version": VERSION, "supported": False,
        "platform_contract": "CAMBRICON_INT8_NOT_OPEN",
        "real_sdk_compile": "SDK_REAL_NOT_VERIFIED",
        "independent_deserialization": "SDK_REAL_NOT_VERIFIED",
        "board_inference": "HARDWARE_PENDING",
    })
    return {"schema": "cambricon-detect-compatibility-matrix-v1", "items": rows}


def offline_archive_ready(job):
    evidence = job.get("execution_evidence") or {}
    inspection = evidence.get("magicmind") or {}
    return (job.get("target") == "cambricon" and job.get("status") == "blocked_by_hardware"
            and inspection.get("deserialized") is True)


def _container_error(message, *, reason_code="MAGICMIND_CONTAINER_UNAVAILABLE", solution=""):
    from .cambricon_container import CambriconContainerError
    return CambriconContainerError(message, reason_code=reason_code, solution=solution)


def configured_python():
    raw = os.environ.get(CONFIG_ENV, "").strip()
    path = Path(raw)
    if not raw:
        raise _container_error(
            "请由管理员登记转换主机上的 MagicMind 1.14.2 Python 环境",
            reason_code="MAGICMIND_NOT_REGISTERED",
            solution="管理员可登记宿主解释器 MC_MAGICMIND_PYTHON 或固定镜像受控容器 profile。",
        )
    if not path.is_absolute() or not path.is_file():
        raise _container_error(
            "请由管理员登记转换主机上的 MagicMind 1.14.2 Python 环境",
            reason_code="MAGICMIND_ENTRY_UNAVAILABLE",
            solution="请管理员核对本机 MagicMind Python 路径或改用固定镜像受控容器入口。",
        )
    if sys.platform != "linux" or platform.machine().lower() != "x86_64":
        raise _container_error(
            "MLU370-S4 离线编译当前要求 Linux x86_64 转换主机",
            reason_code="MAGICMIND_ENTRY_UNAVAILABLE",
            solution="请在支持的 Linux x86_64 转换主机登记 MagicMind 1.14.2 环境。",
        )
    # Keep the configured venv path when its python executable is a symlink.
    return str(path)


def sdk_environment():
    return {key: os.environ[key] for key in ("PATH", "LD_LIBRARY_PATH", "LANG", "LC_ALL", "TMPDIR")
            if key in os.environ}


def sdk_command(python, action, *paths):
    return [python, "-I", str(Path(__file__).resolve()), action, *map(str, paths)]


def read_receipt(stdout):
    markers = [line[len(SDK_RECEIPT):] for line in stdout.splitlines() if line.startswith(SDK_RECEIPT)]
    if len(markers) != 1:
        raise _container_error("MagicMind 未返回唯一的核验回执",
                               reason_code="MAGICMIND_ENTRY_UNAVAILABLE")
    try:
        result = json.loads(markers[0])
    except json.JSONDecodeError as error:
        raise _container_error("MagicMind 核验回执无法解析",
                               reason_code="MAGICMIND_ENTRY_UNAVAILABLE") from error
    if not isinstance(result, dict):
        raise _container_error("MagicMind 工具链或编译配置与登记不符",
                               reason_code="MAGICMIND_VERSION_MISMATCH")
    if result.get("profile") != PROFILE or result.get("version") != VERSION:
        raise _container_error(
            "MagicMind 工具链或编译配置与登记不符",
            reason_code="MAGICMIND_VERSION_MISMATCH",
            solution=f"请管理员核对 MagicMind {VERSION} 与 MLU370-S4 FP16 profile。",
        )
    if not re.fullmatch(r"[0-9a-f]{64}", str(result.get("fingerprint") or "")):
        raise _container_error("MagicMind 工具链或编译配置与登记不符",
                               reason_code="MAGICMIND_ENTRY_UNAVAILABLE")
    return result


def _execution_mode():
    native = bool(os.environ.get(CONFIG_ENV, "").strip())
    container = bool(os.environ.get(CONTAINER_PROFILE_ENV, "").strip())
    if native and container:
        raise _container_error(
            "原生 Python 与受控容器入口同时配置，不能静默选择",
            reason_code="MAGICMIND_CONFIG_CONFLICT",
            solution="管理员只能保留 MC_MAGICMIND_PYTHON 或 MC_MAGICMIND_CONTAINER_PROFILE 其中一种入口。",
        )
    return "container" if container else "native_python"


def probe_toolchain():
    try:
        mode = _execution_mode()
        if mode == "container":
            from .cambricon_container import ContainerRunnerClient, load_profile

            profile = load_profile()
            facts = ContainerRunnerClient(profile).call(
                action="probe", job_identity={
                    "project_id": "resource-probe", "job_id": "resource-probe",
                    "task_id": "resource-probe", "attempt": 0,
                },
            )
            return {
                "available": True, "version": facts["version"], "profile": PROFILE,
                "compile_contract": COMPILE_CONTRACT,
                "fingerprint": facts["fingerprint"], "mode": "container",
                "profile_id": profile["id"], "image_digest": profile["image_digest"],
                "python_version": facts["python_version"],
                "execution_identity_digest": facts["execution_identity_digest"],
                "sdk_fingerprint": facts["sdk_fingerprint"],
                "runner_protocol": facts["runner_protocol"],
            }
        python = configured_python()
        completed = subprocess.run(sdk_command(python, "probe"), env=sdk_environment(),
                                   capture_output=True, text=True, encoding="utf-8", errors="replace",
                                   timeout=15, check=True)
        facts = read_receipt(completed.stdout)
        if facts.get("action") != "probe":
            raise _container_error("MagicMind 检测回执动作不符",
                                   reason_code="MAGICMIND_ENTRY_UNAVAILABLE")
        return {"available": True, "version": facts["version"], "profile": PROFILE,
                "compile_contract": COMPILE_CONTRACT,
                "fingerprint": facts["fingerprint"], "mode": "native_python"}
    except Exception as error:  # noqa: BLE001 - probe must return structured refusal
        from .cambricon_container import CambriconContainerError
        if isinstance(error, CambriconContainerError):
            defaults = {
                "MAGICMIND_RUNNER_UNAVAILABLE": "请管理员核对受控 runner 服务、Unix Socket 权限与网络隔离。",
                "MAGICMIND_CONTAINER_UNAVAILABLE": "请管理员核对受控容器入口、固定镜像摘要和 SDK 状态。",
                "MAGICMIND_IMAGE_IDENTITY_MISMATCH": "请管理员核对固定镜像摘要并重新检测资源。",
                "MAGICMIND_IDENTITY_CHANGED": "原检测证据已失效，请管理员核对镜像/SDK 后重新检测。",
                "MAGICMIND_VERSION_MISMATCH": "请管理员核对固定镜像内 MagicMind 1.14.2、Python 与 MLU370-S4 FP16 合同。",
                "MAGICMIND_PROFILE_INVALID": "请管理员核对受控容器 profile 的绝对路径、固定摘要、Python 和资源限制。",
            }
            solution = error.solution or defaults.get(error.reason_code, "")
            return {"available": False, "error": str(error),
                    "reason_code": error.reason_code, "solution": solution}
        if isinstance(error, ValueError):
            return {"available": False, "error": str(error),
                    "reason_code": "MAGICMIND_ENTRY_UNAVAILABLE", "solution": ""}
        return {
            "available": False,
            "error": "无法加载登记的 MagicMind 运行环境，请核对 SDK 及依赖",
            "reason_code": "MAGICMIND_ENTRY_UNAVAILABLE",
            "solution": "请管理员核对受控容器入口、镜像身份和运行权限后重新检测。",
        }


def probe_local_resource(resource, now_iso):
    probe = probe_toolchain()
    available = probe["available"]
    result = {
        **resource, "status": "ready" if available else "missing",
        "targets": ["cambricon"] if available else [],
        "supported_chips": [TARGET_CHIP] if available else [],
        "supported_precisions": ["fp16"] if available else [],
        "chip_capabilities": {TARGET_CHIP: {"precisions": ["fp16"]}} if available else {},
        "version": probe.get("version", ""), "cambricon_probe": probe,
        "compatibility_matrix": compatibility_matrix(),
        "last_checked_at": now_iso(), "message": (
            "MagicMind 离线编译环境已核验，MLU370 系列离线可用，具体型号板端待验证"
            if available else probe["error"]),
        "solution": "" if available else probe.get("solution", ""),
        "error_code": "" if available else probe.get("reason_code", ""),
    }
    if available and probe.get("mode") == "container":
        result["execution_identity"] = {
            "mode": "container", "profile_id": probe.get("profile_id"),
            "image_digest": probe.get("image_digest"),
            "execution_identity_digest": probe.get("execution_identity_digest"),
            "runner_protocol": probe.get("runner_protocol"),
            "hardware_verification": "HARDWARE_PENDING",
        }
    return result


def has_compatible_evidence(resource):
    probe = resource.get("cambricon_probe")
    matrix = resource.get("chip_capabilities")
    supported = resource.get("supported_chips")
    supported_family = [normalize_mlu370_chip(value) for value in supported] if isinstance(supported, list) else []
    matrix_family = [
        (normalize_mlu370_chip(key), entry)
        for key, entry in (matrix.items() if isinstance(matrix, dict) else ())
    ]
    chip = next(
        (entry for key, entry in matrix_family
         if key == TARGET_CHIP and isinstance(entry, dict) and entry.get("precisions") == ["fp16"]),
        None,
    )
    if not (resource.get("mode") == "local" and isinstance(probe, dict) and probe.get("available") is True
            and probe.get("profile") == PROFILE and probe.get("version") == VERSION
            and probe.get("compile_contract") in (None, "", COMPILE_CONTRACT)
            and re.fullmatch(r"[0-9a-f]{64}", str(probe.get("fingerprint") or "")) is not None
            and supported_family and all(value == TARGET_CHIP for value in supported_family)
            and matrix_family and all(key == TARGET_CHIP for key, _ in matrix_family)
            and isinstance(resource.get("supported_precisions"), list) and "fp16" in resource["supported_precisions"]
            and chip is not None):
        return False
    if probe.get("mode") == "container":
        if (not isinstance(probe.get("image_digest"), str)
                or not re.fullmatch(r"sha256:[0-9a-f]{64}", probe["image_digest"])
                or not probe.get("profile_id")
                or probe.get("execution_identity_digest") != probe.get("fingerprint")
                or not probe.get("runner_protocol")):
            return False
    return True


def verify_probe(resource):
    if not has_compatible_evidence(resource):
        raise ValueError("MagicMind 缺少与 MLU370 / mtp_372 编译策略匹配的检测证据")
    saved = resource["cambricon_probe"]
    live = probe_toolchain()
    if not live["available"]:
        error = _container_error(live["error"], reason_code=live.get("reason_code", "MAGICMIND_ENTRY_UNAVAILABLE"),
                                 solution=live.get("solution", ""))
        raise error
    if saved.get("mode") == "container":
        if (saved.get("profile_id") != live.get("profile_id")
                or saved.get("image_digest") != live.get("image_digest")
                or saved.get("fingerprint") != live.get("fingerprint")):
            raise _container_error(
                "MagicMind 受控容器镜像或运行身份已变化，请重新检测",
                reason_code="MAGICMIND_IDENTITY_CHANGED",
                solution="请管理员核对固定镜像摘要、SDK 和配置后重新执行资源检测。",
            )
    elif saved.get("fingerprint") != live["fingerprint"]:
        raise _container_error(
            "MagicMind 环境与保存的检测证据不一致，请重新检测",
            reason_code="MAGICMIND_IDENTITY_CHANGED",
            solution="请管理员核对 MagicMind 环境后重新执行资源检测。",
        )
    return live


def validate_onnx_profile(model, *, imported=False, runtime_derivative=False,
                          source_trace=None, labels=None, observed_labels=None, input_shape=None):
    from .detect_contract import build_detect_contract
    contract = build_detect_contract(
        model, source_trace=source_trace, labels=labels, observed_labels=observed_labels,
        input_shape=input_shape, imported=imported, runtime_derivative=runtime_derivative,
        require_labels=imported or labels is not None or source_trace is not None,
    )
    if imported:
        return list(contract["labels"])
    return None


def prepare_compiler_input(source, destination, *, source_trace, verify_onnx_origin=False, params=None):
    """Check the Detect contract and prove the BASIC derivative preserves its output."""
    import numpy as np
    import onnx
    import onnxruntime as ort
    from .detect_contract import build_detect_contract, contract_digest

    planned_samples = 3
    params = validate_parameters(params) if params is not None else None
    expected_shape = ([1, 3, params["input_height"], params["input_width"]]
                      if params is not None else None)
    source_trace = source_trace if isinstance(source_trace, dict) else {}
    has_labels = bool(source_trace.get("label_codes"))
    identity_checked = verify_onnx_origin or has_labels

    def inspect(path, *, imported=False, runtime_derivative=False, require_contract=False):
        model = onnx.load(str(path), load_external_data=False)
        contract = None
        if require_contract or imported:
            contract = build_detect_contract(
                model, source_trace=source_trace, labels=None,
                observed_labels=None, input_shape=expected_shape,
                imported=imported, runtime_derivative=runtime_derivative,
                require_labels=has_labels or imported,
            )
        else:
            validate_onnx_profile(model, imported=False, runtime_derivative=runtime_derivative)
        if runtime_derivative and len(model.opset_import) != 1:
            # ORT can declare unused domains even though every node is standard.
            del model.opset_import[:]
            model.opset_import.add(domain="", version=12)
            onnx.save_model(model, str(path))
        onnx.checker.check_model(model)
        return model, contract

    def options(level, output=None):
        value = ort.SessionOptions()
        value.intra_op_num_threads = value.inter_op_num_threads = 1
        value.graph_optimization_level = level
        if output is not None:
            value.optimized_model_filepath = str(output)
        return value

    original, contract = inspect(source, imported=verify_onnx_origin, require_contract=True)
    if identity_checked:
        require_label_identity(source_trace, contract["labels"])
    providers = ["CPUExecutionProvider"]
    disabled = ort.GraphOptimizationLevel.ORT_DISABLE_ALL
    reference = ort.InferenceSession(str(source), sess_options=options(disabled), providers=providers)
    input_name = contract["input"]["name"]
    output_name = contract["output"]["name"]
    expected_input = [(input_name, "tensor(float)", contract["input"]["shape"])]
    expected_output = [(output_name, "tensor(float)", contract["output"]["shape"])]
    shape_of = lambda items: [(item.name, item.type, list(item.shape)) for item in items]
    if shape_of(reference.get_inputs()) != expected_input or shape_of(reference.get_outputs()) != expected_output:
        raise ValueError("ONNX Runtime 实际输入输出与 Detect 合同不一致")
    random = np.random.default_rng(42)
    input_feed_shape = contract["input"]["shape"]
    sample_feeds = []
    reference_outputs = []
    for index in range(planned_samples):
        feeds = {input_name: random.random(input_feed_shape, dtype=np.float32)}
        before, = reference.run(None, feeds)
        if not np.isfinite(before).all():
            destination.unlink(missing_ok=True)
            raise ValueError(
                f"原始 ONNX 第 {index + 1} 个实际采样输出包含 NaN/Inf，禁止作为编译输入")
        sample_feeds.append(feeds)
        reference_outputs.append(before)

    def fallback_to_original(error):
        """Only a verified original ONNX with finite sampled outputs may be used."""
        if not identity_checked:
            destination.unlink(missing_ok=True)
            raise ValueError("优化件异常且原始 ONNX 缺少可核验的来源与标签绑定，禁止回退") from error
        try:
            fallback_contract = build_detect_contract(
                original, source_trace=source_trace, labels=None,
                observed_labels=None, input_shape=expected_shape,
                imported=verify_onnx_origin, runtime_derivative=True,
                require_labels=True,
            )
            require_label_identity(source_trace, fallback_contract["labels"])
            if not all(np.isfinite(row).all() for row in reference_outputs):
                raise ValueError("原始 ONNX 实际采样输出包含非有限数值")
            destination.unlink(missing_ok=True)
            onnx.save_model(original, str(destination))
            inspect(destination, runtime_derivative=True, require_contract=True)
            return fallback_contract
        except Exception as fallback_error:
            destination.unlink(missing_ok=True)
            raise ValueError(
                "优化件异常且原始 ONNX 结构合同、来源或实际采样输出未通过核验，禁止回退"
            ) from fallback_error

    ort.InferenceSession(str(source), sess_options=options(ort.GraphOptimizationLevel.ORT_ENABLE_BASIC, destination),
                         providers=providers)
    derivative_error = None
    optimized = None
    try:
        derivative, derivative_contract = inspect(destination, runtime_derivative=True, require_contract=True)
        if (original.ir_version != derivative.ir_version
                or {item.key: item.value for item in original.metadata_props}
                != {item.key: item.value for item in derivative.metadata_props}):
            raise ValueError("ONNX 优化改变了 IR 或原始模型元数据")
        if (derivative_contract.get("input") != contract.get("input")
                or derivative_contract.get("output") != contract.get("output")
                or derivative_contract.get("labels") != contract.get("labels")):
            raise ValueError("ONNX 优化改变了输入输出或标签合同")
        optimized = ort.InferenceSession(str(destination), sess_options=options(disabled), providers=providers)
        if shape_of(optimized.get_inputs()) != expected_input or shape_of(optimized.get_outputs()) != expected_output:
            raise ValueError("ONNX 优化改变了输入输出合同")
    except Exception as error:
        derivative_error = error
        optimized = None
        destination.unlink(missing_ok=True)

    errors = []
    differences = []
    executed_samples = 0
    selected_input = "optimized_basic_derivative"
    fallback_reason = ""
    comparison_status = "passed"
    if derivative_error is not None:
        contract = fallback_to_original(derivative_error)
        comparison_status = "not_executed"
        differences.append({
            "schema": "sophon-numeric-difference-v1",
            "category": "numeric_tolerance",
            "status": "failed",
            "metric": "onnx_optimization_contract_rejected",
            "message": f"ONNX BASIC 优化件未通过结构与合同核验，未执行样本数值对照，已阻止采用并回退原始 ONNX：{derivative_error}",
            "stage": "ONNX_BASIC_OPTIMIZATION",
            "sample_id": "",
            "output_name": output_name,
            "actual": None,
            "reference_threshold": None,
            "details": {
                "reason": str(derivative_error)[:300], "atol": 0.001, "rtol": 0.0001,
                "planned_sample_count": planned_samples, "comparisons_executed": 0,
                "comparison_status": "not_executed",
            },
            "checks": {"onnx_equivalence": "failed"},
        })
        selected_input = "original_onnx_fallback"
        fallback_reason = "ONNX BASIC 优化件未通过结构与合同核验，未执行样本对照，已回退已核验原始 ONNX"
    else:
        for index, feeds in enumerate(sample_feeds):
            after, = optimized.run(None, feeds)
            executed_samples += 1
            before = reference_outputs[index]
            if np.isfinite(after).all():
                delta = np.abs(before.astype(np.float64) - after.astype(np.float64))
                max_abs = float(delta.max()) if delta.size else 0.0
                mean_abs = float(delta.mean()) if delta.size else 0.0
                tolerated = bool(np.allclose(before, after, rtol=1e-4, atol=1e-3))
                if tolerated:
                    errors.append(max_abs)
                    continue
                differences.append({
                    "schema": "sophon-numeric-difference-v1",
                    "category": "numeric_tolerance",
                    "status": "failed",
                    "metric": "onnx_optimization_max_abs_error",
                    "message": (f"ONNX BASIC 优化前后输出存在纯数值差异：sample={index + 1}, "
                                f"max_abs_error={max_abs:.12g}, atol=0.001, rtol=0.0001"),
                    "stage": "ONNX_BASIC_OPTIMIZATION",
                    "sample_id": f"optimization-{index + 1}",
                    "output_name": output_name,
                    "actual": max_abs,
                    "reference_threshold": 0.001,
                    "details": {
                        "max_abs_error": max_abs, "mean_abs_error": mean_abs,
                        "atol": 0.001, "rtol": 0.0001,
                        "thresholds_checked": False, "nms_checked": False,
                    },
                    "checks": {"onnx_equivalence": "failed"},
                })
            else:
                differences.append({
                    "schema": "sophon-numeric-difference-v1",
                    "category": "numeric_tolerance",
                    "status": "failed",
                    "metric": "onnx_optimization_non_finite",
                    "message": f"ONNX BASIC 优化件第 {index + 1} 个采样输出包含非有限数值，已阻止采用并回退原始 ONNX",
                    "stage": "ONNX_BASIC_OPTIMIZATION",
                    "sample_id": f"optimization-{index + 1}",
                    "output_name": output_name,
                    "actual": None,
                    "reference_threshold": None,
                    "details": {"atol": 0.001, "rtol": 0.0001},
                    "checks": {"onnx_equivalence": "failed"},
                })
        if differences:
            contract = fallback_to_original(ValueError("ONNX BASIC 优化件输出异常"))
            selected_input = "original_onnx_fallback"
            comparison_status = "completed_with_differences"
            fallback_reason = "ONNX BASIC 优化件前后输出不一致，已阻止采用优化件并回退已核验原始 ONNX"
    for entry in differences:
        details = entry.setdefault("details", {})
        details["planned_sample_count"] = planned_samples
        details["comparisons_executed"] = executed_samples
        details["comparison_status"] = comparison_status
    return {
        "policy": "ort-basic-v1", "runtime_version": ort.__version__,
        "sample_count": executed_samples, "planned_sample_count": planned_samples,
        "comparisons_executed": executed_samples, "comparison_status": comparison_status,
        "max_abs_error": max(errors) if errors else None,
        "input_shape": contract["input"]["shape"], "output_shape": contract["output"]["shape"],
        "input_name": contract["input"]["name"], "output_name": contract["output"]["name"],
        "labels": list(contract["labels"]), "class_count": contract["class_count"],
        "layout": contract["output"]["layout"], "family": contract["family"],
        "scale": contract["scale"], "selected_input": selected_input,
        "fallback_reason": fallback_reason,
        "optimization_status": "failed_fallback_original" if differences else "passed",
        "numeric_differences": differences,
        "detect_contract": contract, "detect_contract_sha256": contract_digest(contract),
    }


def _prepare_worker_handoff_root(work: Path, profile=None) -> Path:
    """Create/verify the Worker-owned handoff root for the runner's output.

    The per-request directories remain runner-owned (mapped UID/GID 0770).
    This shared root is Worker-owned with the registered caller/receiver group
    (profile ``runner_socket_gid``) and mode 2770, so the dedicated runner can
    create only its request directory inside without widening the task work
    directory.  Ownership, group and mode are read back and fail closed.
    """
    root = Path(work) / ".magicmind-runner"
    if root.is_symlink() or (root.exists() and not root.is_dir()):
        raise ValueError("MagicMind 输出交接根目录不可用")
    if os.name != "posix":
        if not root.exists():
            root.mkdir(mode=0o2770)
        return root
    if profile is None:
        from .cambricon_container import load_profile

        profile = load_profile()
    from .cambricon_permissions import prepare_handoff_root

    return prepare_handoff_root(Path(work), profile)


def compile_model(onnx_path, work, resource, source_trace, run, *, verify_onnx_origin=False,
                  job_identity=None, params=None):
    # This file is also copied into the SDK image and run directly with -I.
    # Keep platform-package dependencies inside the platform-side functions.
    from .cambricon_artifact import MAGICMIND_OUTPUT_NAME
    from .conversion import sha256_file
    from .detect_contract import contract_digest

    derivative = work / "magicmind-input.onnx"
    output = work / MAGICMIND_OUTPUT_NAME
    if derivative.exists() or derivative.is_symlink() or output.exists() or output.is_symlink():
        raise ValueError("已有 MagicMind 中间文件或产物，请新建转换任务")
    equivalence = prepare_compiler_input(
        onnx_path, derivative, source_trace=source_trace,
        verify_onnx_origin=verify_onnx_origin, params=params,
    )
    contract = equivalence.get("detect_contract")
    if not isinstance(contract, dict):
        contract = {
            "schema": "cambricon-detect-contract-v1", "task": "detect",
            "family": "yolo11", "scale": "s", "source_identity": {},
            "input": {"name": "images", "shape": list(INPUT_SHAPE), "dtype": "float32", "layout": "NCHW"},
            "output": {"name": "output0", "shape": list(OUTPUT_SHAPE), "dtype": "float32",
                       "layout": "BCN", "class_axis": 1, "raw_detect": True, "nms": "external"},
            "labels": ["car"], "class_count": 1,
        }
        contract["contract_sha256"] = contract_digest(contract)
    if isinstance(equivalence.get("detect_contract"), dict) and (
            derivative.is_symlink() or not derivative.is_file() or sha256_file(derivative) == ""):
        raise ValueError("MagicMind 编译器输入 ONNX 缺失")
    probe = resource.get("cambricon_probe") or {}
    fingerprint = probe.get("fingerprint")
    mode = _execution_mode()

    def validate_inspect(inspected, *, output_sha256, error_factory):
        if (not isinstance(inspected, dict)
                or inspected.get("action") != "inspect"
                or inspected.get("fingerprint") != fingerprint
                or inspected.get("deserialized") is not True
                or inspected.get("interface_contract") != HALF_INTERFACE_CONTRACT
                or inspected.get("input_dtypes") != [MODEL_INPUT_DTYPE]
                or inspected.get("output_dtypes") != [MODEL_OUTPUT_DTYPE]
                or inspected.get("input_shape") != contract["input"]["shape"]
                or inspected.get("output_shape") != contract["output"]["shape"]
                or (inspected.get("input_names") is not None
                    and list(inspected.get("input_names") or []) != [contract["input"]["name"]])
                or (inspected.get("output_names") is not None
                    and list(inspected.get("output_names") or []) != [contract["output"]["name"]])
                or output.is_symlink() or sha256_file(output) != output_sha256):
            raise error_factory("MagicMind 独立反序列化回执与编译合同不一致",
                                reason_code="MAGICMIND_IDENTITY_CHANGED")
        return inspected

    if mode == "container":
        from .cambricon_container import ContainerRunnerClient, load_profile

        profile = load_profile()
        if (probe.get("mode") != "container" or probe.get("profile_id") != profile["id"]
                or probe.get("image_digest") != profile["image_digest"]
                or probe.get("fingerprint") != probe.get("execution_identity_digest")):
            raise _container_error(
                "MagicMind 检测证据与受控容器配置不一致，请重新检测",
                reason_code="MAGICMIND_IDENTITY_CHANGED",
            )
        identity = dict(job_identity) if isinstance(job_identity, dict) else {}
        if (not identity.get("project_id") or not identity.get("job_id")
                or not identity.get("task_id") or int(identity.get("attempt") or 0) < 1):
            raise _container_error("MagicMind 受控容器编译缺少任务或尝试身份",
                                   reason_code="MAGICMIND_ACTION_REJECTED")
        identity["contract_sha256"] = contract["contract_sha256"]
        from .cambricon_permissions import prepare_input_access, record_attempt_request

        prepare_input_access(profile, work_dir=Path(work), input_path=derivative)
        _prepare_worker_handoff_root(Path(work), profile)
        client = ContainerRunnerClient(profile)
        requests: list[str] = []
        try:
            built = client.call(action="build", input_path=derivative, output_path=output,
                                job_identity=identity, request_log=requests)
            if built.get("action") != "build" or built.get("fingerprint") != fingerprint:
                raise _container_error("MagicMind 编译回执与检测环境不一致",
                                       reason_code="MAGICMIND_IDENTITY_CHANGED")
            if output.is_symlink() or not output.is_file() or output.stat().st_size <= 0:
                raise _container_error("MagicMind 未生成有效的 .magicmind 模型文件",
                                       reason_code="MAGICMIND_OUTPUT_REJECTED")
            output_sha256 = sha256_file(output)
            if built.get("artifact_sha256") != output_sha256:
                raise _container_error("MagicMind 受控容器产物摘要与编译回执不一致",
                                       reason_code="MAGICMIND_IDENTITY_CHANGED")
            inspected = client.call(action="inspect", input_path=output, job_identity=identity,
                                    request_log=requests)
            validate_inspect(inspected, output_sha256=output_sha256,
                             error_factory=lambda message, reason_code: _container_error(
                                 message, reason_code=reason_code))
        finally:
            for request_id in requests:
                record_attempt_request(Path(work), int(identity["attempt"]), request_id)
        return output, derivative, {
            **inspected, "artifact_sha256": output_sha256,
            "artifact_size_bytes": output.stat().st_size,
            "artifact_file_name": output.name,
            "onnx_equivalence": equivalence, "hardware_verified": False,
            "detect_contract": contract,
            "contract_sha256": contract["contract_sha256"],
            "execution_mode": "container", "execution_identity_digest": fingerprint,
            "image_digest": profile["image_digest"], "profile_id": profile["id"],
            "python_version": profile["python_version"],
            "runner_protocol": inspected.get("runner_protocol", ""),
        }
    python = configured_python()
    built = read_receipt(run(sdk_command(python, "build", derivative, output), "MagicMind 编译", None))
    if built.get("action") != "build" or built.get("fingerprint") != fingerprint:
        raise ValueError("MagicMind 编译回执与检测环境不一致")
    if output.is_symlink() or not output.is_file() or output.stat().st_size <= 0:
        raise ValueError("MagicMind 未生成有效的 .magicmind 模型文件")
    output_sha256 = sha256_file(output)
    inspected = read_receipt(run(sdk_command(python, "inspect", output), "MagicMind 产物检查", None))
    def native_error(message, **kwargs):
        return ValueError(message)
    validate_inspect(inspected, output_sha256=output_sha256, error_factory=native_error)
    return output, derivative, {
        **inspected, "artifact_sha256": output_sha256,
        "artifact_size_bytes": output.stat().st_size,
        "artifact_file_name": output.name,
        "onnx_equivalence": equivalence, "hardware_verified": False,
        "detect_contract": contract, "contract_sha256": contract["contract_sha256"],
        "execution_mode": "native_python",
    }


def _sdk_main():
    import magicmind.python.runtime as mm
    from magicmind.python.cc import _pywrap_runtime
    from magicmind.python.runtime.parser import Parser

    action, *paths = sys.argv[1:]
    version = metadata.version("magicmind")
    if version != VERSION:
        raise ValueError(f"此转换策略需要 MagicMind {VERSION}")
    config = mm.BuilderConfig()
    if not config.parse_from_string(json.dumps(BUILD_CONFIG)).ok():
        raise RuntimeError("MagicMind 拒绝 MLU370 系列固定编译策略")
    half_type = _magicmind_half_data_type(mm)
    float32_type = getattr(mm.DataType, "FLOAT32", None)
    container_mode = os.environ.get(CONTAINER_MODE_ENV) == "1"
    if container_mode:
        identity = []
        for filename in (sys.executable, mm.__file__, _pywrap_runtime.__file__):
            path = Path(filename)
            stat = path.stat()
            identity.append([path.name, stat.st_size])
        fingerprint = hashlib.sha256(json.dumps(
            [version, PROFILE, COMPILE_CONTRACT, sys.version, identity], sort_keys=True
        ).encode()).hexdigest()
    else:
        identity = []
        for filename in (sys.executable, mm.__file__, _pywrap_runtime.__file__):
            path = Path(filename).resolve()
            stat = path.stat()
            identity.append([str(path), stat.st_size, stat.st_mtime_ns])
        fingerprint = hashlib.sha256(json.dumps(
            [version, PROFILE, COMPILE_CONTRACT, platform.node(), identity], sort_keys=True
        ).encode()).hexdigest()
    facts = {"profile": PROFILE, "compile_contract": COMPILE_CONTRACT,
             "version": version, "fingerprint": fingerprint, "action": action}
    if container_mode:
        facts.update(container_mode=True, python_version=platform.python_version())
    if action == "build":
        source, output = paths
        network = mm.Network()
        parser = Parser(mm.ModelKind.kOnnx)
        if not parser.parse(network, source).ok():
            raise RuntimeError("MagicMind 解析 ONNX 失败")
        if network.get_input_count() != 1 or network.get_output_count() != 1:
            raise RuntimeError("仅支持单输入单输出检测模型")
        if not network.get_input(0).set_data_type(half_type).ok():
            raise RuntimeError("无法设置 FP16/HALF 输入")
        if not network.get_output(0).set_data_type(half_type).ok():
            raise RuntimeError("无法设置 FP16/HALF 输出")
        builder = mm.Builder()
        model = builder.build_model("mlu370_det640", network, config)
        if model is None or not model.serialize_to_file(output).ok():
            raise RuntimeError("MagicMind 模型构建或序列化失败")
    elif action == "inspect":
        output, = paths
        model = mm.Model()
        if not model.deserialize_from_file(output).ok():
            raise RuntimeError("MagicMind 产物独立反序列化失败")
        input_dims = [list(dims.GetDims()) for dims in model.get_input_dimensions()]
        output_dims = [list(dims.GetDims()) for dims in model.get_output_dimensions()]
        input_names, output_names = list(model.get_input_names()), list(model.get_output_names())
        input_types = list(model.get_input_data_types())
        output_types = list(model.get_output_data_types())
        input_dtype_names = [_magicmind_dtype_name(value, half_type, float32_type) for value in input_types]
        output_dtype_names = [_magicmind_dtype_name(value, half_type, float32_type) for value in output_types]
        is_half = input_types == [half_type] and output_types == [half_type]
        is_legacy_fp32 = (float32_type is not None
                          and input_types == [float32_type] and output_types == [float32_type])
        if (len(input_names) != 1 or len(output_names) != 1
                or len(input_dims) != 1 or len(output_dims) != 1
                or any(type(value) is not int or value <= 0 for value in input_dims[0])
                or any(type(value) is not int or value <= 0 for value in output_dims[0])
                or not (is_half or is_legacy_fp32)):
            raise RuntimeError("MagicMind 产物的输入输出 dtype 合同不可确定")
        interface_contract = (HALF_INTERFACE_CONTRACT if is_half
                              else LEGACY_FP32_INTERFACE_CONTRACT)
        facts.update(deserialized=True, input_shape=input_dims[0], output_shape=output_dims[0],
                     input_names=input_names, output_names=output_names,
                     input_dtypes=input_dtype_names, output_dtypes=output_dtype_names,
                     input_dtype=input_dtype_names[0], output_dtype=output_dtype_names[0],
                     interface_contract=interface_contract)
    elif action != "probe" or paths:
        raise ValueError("未知的 MagicMind 执行动作")
    print(SDK_RECEIPT + json.dumps(facts))


if __name__ == "__main__":
    _sdk_main()
