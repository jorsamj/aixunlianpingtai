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


BOARD = "mlu370-s4"
ARCH = "mtp_372"
VERSION = "1.14.2"
PROFILE = "magicmind-mlu370-s4-fp16-v1"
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
    values = dict(params)
    for name, permitted in {
        "chip": BOARD, "precision": "fp16", "batch": 1, "opset": 12, "dynamic": False,
        "simplify": False, "nms": False, "end2end": False, "calibration": False,
        "profile_id": PROFILE, "mlu_arch": ARCH, "cluster_num": 1,
    }.items():
        if name in values and (type(values[name]) is not type(permitted) or values[name] != permitted):
            raise ValueError(f"MLU370-S4 固定转换配置不支持修改 {name}")
        values[name] = permitted
    for name in ("input_size", "input_height", "input_width"):
        if name in values and values[name] != 640:
            raise ValueError("MLU370-S4 首版仅支持 640 × 640 固定输入")
    csc = values.pop("csc", None)
    if ((csc and (not isinstance(csc, dict) or csc.get("preset") != "none" or csc.get("require_embedded")))
            or values.get("calibration_snapshot")):
        raise ValueError("MLU370-S4 FP16 首版不支持自定义色彩转换或量化校准")
    values.update(kind="cambricon", input_size=640, input_height=640, input_width=640)
    return values


def require_source(source):
    if (source.get("kind") != "algorithm_version" or not source.get("algorithm_id")
            or not source.get("version_id") or Path(str(source.get("path") or "")).suffix.lower() not in {".pt", ".onnx"}):
        raise ValueError("请选择正式算法版本的 YOLO11s 单类检测 PT 或可核验 ONNX")


def require_label_identity(source_trace, observed):
    binding = source_trace.get("label_binding") or {}
    codes = source_trace.get("label_codes") or []
    if isinstance(observed, dict):
        observed = [observed.get(0, observed.get("0"))] if len(observed) == 1 else []
    if (binding.get("status") != "verified" or binding.get("class_ids") != [0]
            or not binding.get("source_sha256") or binding["source_sha256"] != source_trace.get("sha256")
            or len(codes) != 1 or observed != codes):
        raise ValueError("MLU370-S4 须使用与源文件绑定且类别顺序一致的单类版本")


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
        "supported_chips": [BOARD] if available else [],
        "supported_precisions": ["fp16"] if available else [],
        "chip_capabilities": {BOARD: {"precisions": ["fp16"]}} if available else {},
        "version": probe.get("version", ""), "cambricon_probe": probe,
        "last_checked_at": now_iso(), "message": (
            "MagicMind 离线编译环境已核验，MLU370-S4 实机待验证" if available else probe["error"]),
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
    chip = matrix.get(BOARD) if isinstance(matrix, dict) else None
    if not (resource.get("mode") == "local" and isinstance(probe, dict) and probe.get("available") is True
            and probe.get("profile") == PROFILE and probe.get("version") == VERSION
            and re.fullmatch(r"[0-9a-f]{64}", str(probe.get("fingerprint") or "")) is not None
            and isinstance(resource.get("supported_chips"), list) and BOARD in resource["supported_chips"]
            and isinstance(resource.get("supported_precisions"), list) and "fp16" in resource["supported_precisions"]
            and isinstance(chip, dict) and chip.get("precisions") == ["fp16"]):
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
        raise ValueError("MagicMind 缺少与 MLU370-S4 编译策略匹配的检测证据")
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


def validate_onnx_profile(model, *, imported=False, runtime_derivative=False):
    import onnx

    standard_imports = [item.version for item in model.opset_import if item.domain == ""]
    if (model.ir_version > 7 or standard_imports != [12]
            or (not runtime_derivative and len(model.opset_import) != 1)):
        raise ValueError("MLU370-S4 试点要求 ONNX opset 12、IR 7 或更低")
    nodes = model.graph.node
    if model.functions or model.graph.sparse_initializer or any(
        node.domain != "" or any(
            attr.type in {onnx.AttributeProto.GRAPH, onnx.AttributeProto.GRAPHS,
                          onnx.AttributeProto.SPARSE_TENSOR, onnx.AttributeProto.SPARSE_TENSORS}
            for attr in node.attribute)
        for node in nodes
    ):
        raise ValueError("首版仅支持标准 ONNX 静态检测图")
    if any(node.op_type == "NonMaxSuppression" for node in nodes):
        raise ValueError("MLU370-S4 首版要求普通 Detect 原始输出，不能内嵌 NMS")
    tensors = list(model.graph.initializer)
    for node in nodes:
        for attr in node.attribute:
            if attr.type == onnx.AttributeProto.TENSOR:
                tensors.append(attr.t)
            elif attr.type == onnx.AttributeProto.TENSORS:
                tensors.extend(attr.tensors)
    if any(tensor.data_location == onnx.TensorProto.EXTERNAL or tensor.external_data for tensor in tensors):
        raise ValueError("寒武纪首版只接受权重内嵌的 ONNX 文件")

    def contract(values):
        return [(value.name, value.type.tensor_type.elem_type,
                 [dim.dim_value for dim in value.type.tensor_type.shape.dim]) for value in values]

    initializer_names = {tensor.name for tensor in model.graph.initializer}
    inputs = [item for item in model.graph.input if item.name not in initializer_names]
    fp32 = onnx.TensorProto.FLOAT
    if (contract(inputs) != [("images", fp32, INPUT_SHAPE)]
            or contract(model.graph.output) != [("output0", fp32, OUTPUT_SHAPE)]):
        raise ValueError("MLU370-S4 首版要求 FP32 images [1,3,640,640] → output0 [1,5,8400]")
    if imported:
        from ast import literal_eval

        props = {item.key: item.value for item in model.metadata_props}
        if props.get("task") != "detect" or "yolo11s" not in props.get("description", "").lower():
            raise ValueError("ONNX 缺少可核对的 YOLO11s 普通 Detect 来源")
        try:
            names = literal_eval(props.get("names", "[]"))
        except (ValueError, SyntaxError) as error:
            raise ValueError("ONNX 缺少有效的单类名称") from error
        if isinstance(names, dict):
            names = [names.get(0, names.get("0"))] if len(names) == 1 else []
        if not isinstance(names, list) or len(names) != 1 or not isinstance(names[0], str) or not names[0].strip():
            raise ValueError("ONNX 缺少有效的单类名称")
        return names
    return None


def prepare_compiler_input(source, destination, *, source_trace, verify_onnx_origin=False):
    """Check the first profile and prove the BASIC derivative preserves its output."""
    import numpy as np
    import onnx
    import onnxruntime as ort

    def inspect(path, *, imported=False, runtime_derivative=False):
        model = onnx.load(str(path), load_external_data=False)
        names = validate_onnx_profile(model, imported=imported, runtime_derivative=runtime_derivative)
        if runtime_derivative and len(model.opset_import) != 1:
            # ORT can declare unused domains even though every node is standard.
            del model.opset_import[:]
            model.opset_import.add(domain="", version=12)
            onnx.save_model(model, str(path))
        onnx.checker.check_model(model)
        return model, names

    def options(level, output=None):
        value = ort.SessionOptions()
        value.intra_op_num_threads = value.inter_op_num_threads = 1
        value.graph_optimization_level = level
        if output is not None:
            value.optimized_model_filepath = str(output)
        return value

    original, names = inspect(source, imported=verify_onnx_origin)
    if verify_onnx_origin:
        require_label_identity(source_trace, names)
    providers = ["CPUExecutionProvider"]
    disabled = ort.GraphOptimizationLevel.ORT_DISABLE_ALL
    reference = ort.InferenceSession(str(source), sess_options=options(disabled), providers=providers)
    expected_input = [("images", "tensor(float)", INPUT_SHAPE)]
    expected_output = [("output0", "tensor(float)", OUTPUT_SHAPE)]
    contract = lambda items: [(item.name, item.type, list(item.shape)) for item in items]
    if contract(reference.get_inputs()) != expected_input or contract(reference.get_outputs()) != expected_output:
        raise ValueError("MLU370-S4 首版要求 FP32 images [1,3,640,640] → output0 [1,5,8400]")
    ort.InferenceSession(str(source), sess_options=options(ort.GraphOptimizationLevel.ORT_ENABLE_BASIC, destination),
                         providers=providers)
    derivative, _ = inspect(destination, runtime_derivative=True)
    if (original.ir_version != derivative.ir_version
            or {item.key: item.value for item in original.metadata_props}
            != {item.key: item.value for item in derivative.metadata_props}):
        raise ValueError("ONNX 优化改变了 IR 或原始模型元数据")
    optimized = ort.InferenceSession(str(destination), sess_options=options(disabled), providers=providers)
    if contract(optimized.get_inputs()) != expected_input or contract(optimized.get_outputs()) != expected_output:
        raise ValueError("ONNX 优化改变了输入输出合同")
    random = np.random.default_rng(42)
    errors = []
    for _ in range(3):
        feeds = {"images": random.random(INPUT_SHAPE, dtype=np.float32)}
        before, = reference.run(None, feeds)
        after, = optimized.run(None, feeds)
        if not np.isfinite(before).all() or not np.isfinite(after).all() or not np.allclose(
            before, after, rtol=1e-4, atol=1e-3,
        ):
            raise ValueError("ONNX BASIC 优化前后 CPU 输出不一致")
        errors.append(float(np.max(np.abs(before - after))))
    return {"policy": "ort-basic-v1", "runtime_version": ort.__version__, "sample_count": len(errors),
            "max_abs_error": max(errors), "input_shape": INPUT_SHAPE, "output_shape": OUTPUT_SHAPE}


def _prepare_worker_handoff_root(work: Path) -> Path:
    """Create/verify the Worker-owned handoff root for the runner's output.

    The per-request directories remain runner-owned (mapped UID/GID 0770).
    This shared root is Worker-owned so it inherits the caller/receiver group
    from the set-group work root; mode 2770 lets the dedicated runner create
    only its request directory inside without widening the task work directory.
    """
    root = Path(work) / ".magicmind-runner"
    if root.is_symlink() or (root.exists() and not root.is_dir()):
        raise ValueError("MagicMind 输出交接根目录不可用")
    if not root.exists():
        root.mkdir(mode=0o2770)
    if os.name == "posix":
        try:
            if root.stat().st_uid == os.geteuid():
                os.chmod(root, 0o2770)
        except OSError as error:
            raise ValueError(f"MagicMind 输出交接根目录权限无法准备：{error}") from error
    return root


def compile_model(onnx_path, work, resource, source_trace, run, *, verify_onnx_origin=False,
                  job_identity=None):
    from .conversion import sha256_file

    derivative = work / "magicmind-input.onnx"
    output = work / "mlu370-s4-fp16.mm_model"
    if derivative.exists() or derivative.is_symlink() or output.exists() or output.is_symlink():
        raise ValueError("已有 MagicMind 中间文件或产物，请新建转换任务")
    equivalence = prepare_compiler_input(onnx_path, derivative, source_trace=source_trace,
                                          verify_onnx_origin=verify_onnx_origin)
    probe = resource.get("cambricon_probe") or {}
    fingerprint = probe.get("fingerprint")
    mode = _execution_mode()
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
        identity = job_identity if isinstance(job_identity, dict) else {}
        if (not identity.get("project_id") or not identity.get("job_id")
                or not identity.get("task_id") or int(identity.get("attempt") or 0) < 1):
            raise _container_error("MagicMind 受控容器编译缺少任务或尝试身份",
                                   reason_code="MAGICMIND_ACTION_REJECTED")
        _prepare_worker_handoff_root(Path(work))
        client = ContainerRunnerClient(profile)
        built = client.call(action="build", input_path=derivative, output_path=output,
                            job_identity=identity, timeout_seconds=600)
        if built.get("action") != "build" or built.get("fingerprint") != fingerprint:
            raise _container_error("MagicMind 编译回执与检测环境不一致",
                                   reason_code="MAGICMIND_IDENTITY_CHANGED")
        if output.is_symlink() or not output.is_file() or output.stat().st_size <= 0:
            raise _container_error("MagicMind 未生成有效的 MM 模型文件",
                                   reason_code="MAGICMIND_OUTPUT_REJECTED")
        output_sha256 = sha256_file(output)
        if built.get("artifact_sha256") != output_sha256:
            raise _container_error("MagicMind 受控容器产物摘要与编译回执不一致",
                                   reason_code="MAGICMIND_IDENTITY_CHANGED")
        inspected = client.call(action="inspect", input_path=output, job_identity=identity,
                                timeout_seconds=30)
        if (inspected.get("action") != "inspect" or inspected.get("fingerprint") != fingerprint
                or inspected.get("deserialized") is not True
                or inspected.get("input_shape") != INPUT_SHAPE or inspected.get("output_shape") != OUTPUT_SHAPE
                or output.is_symlink() or sha256_file(output) != output_sha256):
            raise _container_error("MagicMind 独立反序列化回执与编译合同不一致",
                                   reason_code="MAGICMIND_IDENTITY_CHANGED")
        return output, derivative, {
            **inspected, "artifact_sha256": output_sha256,
            "onnx_equivalence": equivalence, "hardware_verified": False,
            "execution_mode": "container", "execution_identity_digest": fingerprint,
            "image_digest": profile["image_digest"], "profile_id": profile["id"],
            "python_version": profile["python_version"],
            "runner_protocol": inspected.get("runner_protocol", ""),
        }
    python = configured_python()
    built = read_receipt(run(sdk_command(python, "build", derivative, output), "MagicMind 编译", 600))
    if built.get("action") != "build" or built.get("fingerprint") != fingerprint:
        raise ValueError("MagicMind 编译回执与检测环境不一致")
    if output.is_symlink() or not output.is_file() or output.stat().st_size <= 0:
        raise ValueError("MagicMind 未生成有效的 MM 模型文件")
    output_sha256 = sha256_file(output)
    inspected = read_receipt(run(sdk_command(python, "inspect", output), "MagicMind 产物检查", 30))
    if (inspected.get("action") != "inspect" or inspected.get("fingerprint") != fingerprint
            or inspected.get("deserialized") is not True
            or inspected.get("input_shape") != INPUT_SHAPE or inspected.get("output_shape") != OUTPUT_SHAPE
            or output.is_symlink() or sha256_file(output) != output_sha256):
        raise ValueError("MagicMind 独立反序列化回执与编译合同不一致")
    return output, derivative, {**inspected, "artifact_sha256": output_sha256,
                                 "onnx_equivalence": equivalence, "hardware_verified": False,
                                 "execution_mode": "native_python"}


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
        raise RuntimeError("MagicMind 拒绝 MLU370-S4 固定编译策略")
    container_mode = os.environ.get(CONTAINER_MODE_ENV) == "1"
    if container_mode:
        identity = []
        for filename in (sys.executable, mm.__file__, _pywrap_runtime.__file__):
            path = Path(filename)
            stat = path.stat()
            identity.append([path.name, stat.st_size])
        fingerprint = hashlib.sha256(json.dumps(
            [version, PROFILE, sys.version, identity], sort_keys=True
        ).encode()).hexdigest()
    else:
        identity = []
        for filename in (sys.executable, mm.__file__, _pywrap_runtime.__file__):
            path = Path(filename).resolve()
            stat = path.stat()
            identity.append([str(path), stat.st_size, stat.st_mtime_ns])
        fingerprint = hashlib.sha256(json.dumps([version, PROFILE, platform.node(), identity]).encode()).hexdigest()
    facts = {"profile": PROFILE, "version": version, "fingerprint": fingerprint, "action": action}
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
        if not network.get_input(0).set_data_type(mm.DataType.FLOAT32).ok():
            raise RuntimeError("无法设置 FP32 输入")
        if not network.get_output(0).set_data_type(mm.DataType.FLOAT32).ok():
            raise RuntimeError("无法设置 FP32 输出")
        builder = mm.Builder()
        model = builder.build_model("mlu370_s4_det640", network, config)
        if model is None or not model.serialize_to_file(output).ok():
            raise RuntimeError("MagicMind 模型构建或序列化失败")
    elif action == "inspect":
        output, = paths
        model = mm.Model()
        if not model.deserialize_from_file(output).ok():
            raise RuntimeError("MagicMind 产物独立反序列化失败")
        input_dims = [list(dims.GetDims()) for dims in model.get_input_dimensions()]
        output_dims = [list(dims.GetDims()) for dims in model.get_output_dimensions()]
        if (list(model.get_input_names()) != ["images"] or list(model.get_output_names()) != ["output0"]
                or input_dims != [INPUT_SHAPE] or output_dims != [OUTPUT_SHAPE]
                or list(model.get_input_data_types()) != [mm.DataType.FLOAT32]
                or list(model.get_output_data_types()) != [mm.DataType.FLOAT32]):
            raise RuntimeError("MagicMind 产物的输入输出合同与预期不符")
        facts.update(deserialized=True, input_shape=input_dims[0], output_shape=output_dims[0])
    elif action != "probe" or paths:
        raise ValueError("未知的 MagicMind 执行动作")
    print(SDK_RECEIPT + json.dumps(facts))


if __name__ == "__main__":
    _sdk_main()
