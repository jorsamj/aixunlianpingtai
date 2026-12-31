"""Server-side Detect conversion contract shared by export, compile and evidence.

The contract is derived from the authoritative source trace, frozen labels and
the actual ONNX graph. Runtime names are preserved; shape alone never proves
class order, task type or output semantics.
"""
from __future__ import annotations

import ast
import hashlib
import json
import re

SUPPORTED_EXTENTS = (640, 800)
SUPPORTED_YOLO11_SCALES = ("n", "s", "m", "l", "x")


class DetectContractError(ValueError):
    def __init__(self, message, *, code="DETECT_CONTRACT_REJECTED"):
        super().__init__(message)
        self.code = code


def canonical_json(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False)


def digest(value) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def labels_digest(codes) -> str:
    return hashlib.sha256(json.dumps(list(codes), ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def schema_digest(schema) -> str:
    normalized = sorted(
        [dict(row, class_id=int(row.get("class_id"))) for row in schema],
        key=lambda row: int(row.get("class_id")),
    )
    return hashlib.sha256(canonical_json(normalized).encode("utf-8")).hexdigest()


def metadata_props(model) -> dict:
    return {str(item.key): str(item.value) for item in model.metadata_props}


def parse_names(value):
    if value is None:
        return []
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return []
        try:
            value = json.loads(text)
        except json.JSONDecodeError:
            try:
                value = ast.literal_eval(text)
            except (ValueError, SyntaxError) as error:
                raise DetectContractError("ONNX 类别名称无法解析", code="DETECT_LABEL_BINDING_INVALID") from error
    if isinstance(value, dict):
        items = []
        for key, item in value.items():
            try:
                order = int(key)
            except (TypeError, ValueError) as error:
                raise DetectContractError("ONNX 类别名称索引无效", code="DETECT_LABEL_BINDING_INVALID") from error
            items.append((order, item))
        value = [item for _, item in sorted(items)]
    if not isinstance(value, (list, tuple)):
        raise DetectContractError("ONNX 类别名称必须是列表", code="DETECT_LABEL_BINDING_INVALID")
    names = list(value)
    if (not names or any(not isinstance(name, str) or not name.strip() for name in names)
            or len(set(names)) != len(names)):
        raise DetectContractError("ONNX 类别名称为空、重复或无效", code="DETECT_LABEL_BINDING_INVALID")
    return names


def identify_family(model):
    props = metadata_props(model)
    description = str(props.get("description") or "").lower()
    task = str(props.get("task") or "detect").strip().lower()
    if "yolo26" in description:
        return {"family": "yolo26", "scale": _scale(description, "yolo26"),
                "task": task, "supported": False, "reason_code": "YOLO26_COMBINATION_NOT_VERIFIED",
                "reason": "YOLO26 已识别，但当前 MagicMind/MLU370-S4 组合尚缺真实验证证据，未开放"}
    match = re.search(r"yolo11[-\s]?([nsmxl])\b", description)
    scale = match.group(1) if match else str(props.get("scale") or "").strip().lower()
    if "yolo11" in description and scale in SUPPORTED_YOLO11_SCALES:
        return {"family": "yolo11", "scale": scale, "task": task, "supported": True,
                "reason_code": "", "reason": ""}
    return {"family": "unknown", "scale": scale, "task": task, "supported": False,
            "reason_code": "DETECT_FAMILY_UNVERIFIED",
            "reason": "仅支持经来源元数据核验的 YOLO11 Detect n/s/m/l/x 静态模型"}


def _scale(description, family):
    match = re.search(fr"{family}[-\s]?([nsmxl])\b", description)
    return match.group(1) if match else ""


def validate_label_contract(source_trace, observed=None, *, required=True):
    source_trace = source_trace if isinstance(source_trace, dict) else {}
    binding = source_trace.get("label_binding") or {}
    codes = source_trace.get("label_codes") or []
    if not isinstance(codes, list) or not codes or any(
            not isinstance(code, str) or not code.strip() for code in codes) or len(set(codes)) != len(codes):
        if required:
            raise DetectContractError("源模型缺少与文件绑定的有序类别标签", code="DETECT_LABEL_BINDING_INVALID")
        return list(codes) if isinstance(codes, list) else []
    if (binding.get("status") != "verified"
            or binding.get("class_count") != len(codes)
            or binding.get("class_ids") != list(range(len(codes)))
            or not binding.get("source_sha256")
            or binding.get("source_sha256") != source_trace.get("sha256")):
        raise DetectContractError("类别标签与源模型文件未绑定或类别顺序不一致",
                                  code="DETECT_LABEL_BINDING_INVALID")
    if str(binding.get("mapping_sha256") or "") != labels_digest(codes):
        raise DetectContractError("类别标签摘要与冻结标签不一致", code="DETECT_LABEL_BINDING_INVALID")
    schema = source_trace.get("label_schema")
    if schema:
        if not isinstance(schema, list) or str(binding.get("schema_sha256") or "") != schema_digest(schema):
            raise DetectContractError("类别标签结构摘要与冻结标签不一致", code="DETECT_LABEL_BINDING_INVALID")
    if observed is not None:
        if isinstance(observed, dict):
            observed = parse_names(observed)
        elif isinstance(observed, (list, tuple)):
            observed = list(observed)
        else:
            observed = None
        if observed != list(codes):
            raise DetectContractError("ONNX/导出模型类别顺序与源标签合同不一致",
                                      code="DETECT_LABEL_BINDING_MISMATCH")
    return list(codes)


def build_detect_contract(model, *, source_trace=None, labels=None, observed_labels=None,
                          input_shape=None, imported=False, runtime_derivative=False,
                          require_labels=True):
    import onnx

    source_trace = source_trace if isinstance(source_trace, dict) else {}
    standard_imports = [item.version for item in model.opset_import if item.domain == ""]
    if (model.ir_version > 7 or standard_imports != [12]
            or (not runtime_derivative and len(model.opset_import) != 1)):
        raise DetectContractError("MLU370-S4 要求 ONNX opset 12、IR 7 或更低",
                                  code="DETECT_ONNX_PROFILE_REJECTED")
    nodes = list(model.graph.node)
    if (model.functions or model.graph.sparse_initializer or any(
            node.domain != "" or any(
                attr.type in {onnx.AttributeProto.GRAPH, onnx.AttributeProto.GRAPHS,
                              onnx.AttributeProto.SPARSE_TENSOR, onnx.AttributeProto.SPARSE_TENSORS}
                for attr in node.attribute)
            for node in nodes)):
        raise DetectContractError("仅支持标准 ONNX 静态检测图", code="DETECT_ONNX_PROFILE_REJECTED")
    if any(node.op_type in {"NonMaxSuppression", "NMSBoxes"} or "nms" in node.op_type.lower()
           for node in nodes):
        raise DetectContractError("要求普通 Detect 原始输出，不能内嵌 NMS",
                                  code="DETECT_END2END_REJECTED")
    props = metadata_props(model)
    if str(props.get("end2end") or "").lower() in {"true", "1", "yes"}:
        raise DetectContractError("未经核验的端到端/内置 NMS 输出不可转换",
                                  code="DETECT_END2END_REJECTED")
    tensors = list(model.graph.initializer)
    for node in nodes:
        for attr in node.attribute:
            if attr.type == onnx.AttributeProto.TENSOR:
                tensors.append(attr.t)
            elif attr.type == onnx.AttributeProto.TENSORS:
                tensors.extend(attr.tensors)
    if any(tensor.data_location == onnx.TensorProto.EXTERNAL or tensor.external_data for tensor in tensors):
        raise DetectContractError("只接受权重内嵌的 ONNX 文件", code="DETECT_ONNX_PROFILE_REJECTED")

    family = identify_family(model)
    if imported:
        if family["task"] != "detect":
            raise DetectContractError("MLU370-S4 仅开放 Detect 任务，其他任务（segment/pose/classify/obb）未开放",
                                      code="DETECT_TASK_REJECTED")
        if not family["supported"]:
            raise DetectContractError(family["reason"], code=family["reason_code"])
        metadata_observed = parse_names(props.get("names"))
    else:
        metadata_observed = parse_names(props.get("names")) if props.get("names") else None

    if labels is not None:
        codes = validate_label_contract(source_trace, observed_labels or metadata_observed, required=require_labels)
        if list(labels) != codes:
            raise DetectContractError("请求标签与源模型标签合同不一致",
                                      code="DETECT_LABEL_BINDING_MISMATCH")
    else:
        if source_trace.get("label_codes"):
            codes = validate_label_contract(source_trace, observed_labels or metadata_observed,
                                            required=require_labels)
        else:
            codes = list(metadata_observed or [])
            if require_labels and not codes:
                raise DetectContractError("缺少权威有序类别标签", code="DETECT_LABEL_BINDING_INVALID")
    class_count = len(codes)
    if class_count < 1 or class_count > 1000:
        raise DetectContractError("类别数量与检测合同不一致", code="DETECT_OUTPUT_LAYOUT_AMBIGUOUS")

    initializer_names = {tensor.name for tensor in model.graph.initializer}
    graph_inputs = [item for item in model.graph.input if item.name not in initializer_names]
    graph_outputs = list(model.graph.output)
    if len(graph_inputs) != 1 or len(graph_outputs) != 1:
        raise DetectContractError("仅支持单输入单输出 Detect 模型", code="DETECT_OUTPUT_LAYOUT_AMBIGUOUS")

    def static_shape(value_info, *, rank):
        tensor = value_info.type.tensor_type
        dims = []
        for dim in tensor.shape.dim:
            if dim.HasField("dim_value") and int(dim.dim_value) > 0:
                dims.append(int(dim.dim_value))
            else:
                raise DetectContractError("不支持动态轴或缺失静态 Shape",
                                          code="DETECT_DYNAMIC_INPUT_REJECTED")
        if len(dims) != rank:
            raise DetectContractError("输入或输出 Rank 与 Detect 合同不一致",
                                      code="DETECT_OUTPUT_LAYOUT_AMBIGUOUS")
        return dims, tensor.elem_type

    input_dims, input_type = static_shape(graph_inputs[0], rank=4)
    output_dims, output_type = static_shape(graph_outputs[0], rank=3)
    if (input_type != onnx.TensorProto.FLOAT or output_type != onnx.TensorProto.FLOAT):
        raise DetectContractError("只支持 FP32 输入输出 Detect 合同", code="DETECT_ONNX_PROFILE_REJECTED")
    if input_dims[0] != 1 or input_dims[1] != 3 or input_dims[2] not in SUPPORTED_EXTENTS or input_dims[3] not in SUPPORTED_EXTENTS:
        raise DetectContractError("Detect 仅支持 [1,3,640/800,640/800] 静态输入",
                                  code="DETECT_INPUT_SHAPE_UNSUPPORTED")
    if input_shape is not None and list(input_dims) != [int(value) for value in input_shape]:
        raise DetectContractError("ONNX 真实输入 Shape 与请求参数不一致",
                                  code="DETECT_INPUT_SHAPE_MISMATCH")
    feature = 4 + class_count
    if output_dims[1] == feature and output_dims[2] != feature:
        layout, class_axis = "BCN", 1
    elif output_dims[2] == feature and output_dims[1] != feature:
        layout, class_axis = "BNC", 2
    elif output_dims[1] == feature and output_dims[2] == feature:
        raise DetectContractError("输出布局存在歧义，不能确认类别轴",
                                  code="DETECT_OUTPUT_LAYOUT_AMBIGUOUS")
    else:
        raise DetectContractError(
            f"输出 Shape {output_dims} 与类别数 {class_count} 的 Detect 布局不一致",
            code="DETECT_OUTPUT_CLASS_COUNT_MISMATCH",
        )
    from .cambricon_runtime import (
        HALF_INTERFACE_CONTRACT, MODEL_INPUT_DTYPE, MODEL_OUTPUT_DTYPE,
    )
    contract = {
        "schema": "cambricon-detect-contract-v1",
        "task": "detect",
        "family": family["family"] or "unverified",
        "scale": family["scale"] or "",
        "implementation": "ultralytics_detect",
        "source_identity": {
            key: source_trace.get(key) for key in
            ("source_id", "algorithm_id", "version_id", "sha256")
            if source_trace.get(key) not in (None, "")
        },
        "input": {"name": graph_inputs[0].name, "shape": input_dims, "dtype": "float32", "layout": "NCHW"},
        "output": {"name": graph_outputs[0].name, "shape": output_dims, "dtype": "float32",
                   "layout": layout, "class_axis": class_axis, "raw_detect": True,
                   "nms": "external"},
        "labels": codes,
        "class_count": class_count,
        "metadata": {key: props[key] for key in ("task", "description", "names") if key in props},
        "allowed_combinations": {
            "board": "mlu370", "arch": "mtp_372", "sdk_version": "1.14.2",
            "compatible_boards": ["mlu370-s4", "mlu370-s8", "mlu370-x4", "mlu370-x8"],
            "precision": "fp16", "input_extents": list(SUPPORTED_EXTENTS),
            "source_io_dtypes": ["float32"],
            "compiled_model_interface": {
                "contract": HALF_INTERFACE_CONTRACT,
                "input_dtypes": [MODEL_INPUT_DTYPE],
                "output_dtypes": [MODEL_OUTPUT_DTYPE],
            },
        },
    }
    contract["contract_sha256"] = digest(contract)
    return contract


def contract_digest(contract) -> str:
    clean = {key: value for key, value in dict(contract or {}).items() if key != "contract_sha256"}
    return digest(clean)
