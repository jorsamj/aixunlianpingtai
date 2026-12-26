"""Candidate-only TOP MLIR comparison for verified Ultralytics Detect exports."""

import csv
import hashlib
import re
from pathlib import Path

from platform_core.conversion import file_record
from platform_core.deployment.numeric_consistency import (
    compare_tensors,
    compare_yolo_detections,
    is_canonical_rgb_preprocessing,
    make_input_with_geometry,
)


POLICY = "sophon-top-detect-v1"
FP16_POLICY = "sophon-fp16-detect-synthetic-v1"
SYNTHETIC_SAMPLE_IDS = ("rgb-gradient", "seeded-noise", "dark", "bright", "channel-contrast")
REAL_IMAGE_POLICY = "sophon-fp16-diagnostic-images-v1"
THRESHOLDS = (0.01, 0.05, 0.1, 0.2, 0.25, 0.3, 0.5, 0.7)
# Below one quarter of the minimum normal FP16 value. The near-zero error
# budget is four FP16 subnormal steps. These are TOP diagnostic bounds only.
NEAR_ZERO = 2 ** -16
NEAR_ZERO_ERROR = 2 ** -22


def compare_detector_outputs(reference, converted, *, class_count, input_extent, fp16=False):
    import numpy as np

    if (reference.dtype != np.float32 or converted.dtype != np.float32
            or reference.shape != converted.shape or reference.ndim != 3
            or reference.shape[:2] != (1, 4 + class_count) or not reference.size
            or not np.isfinite(reference).all() or not np.isfinite(converted).all()):
        raise ValueError("检测输出 shape、dtype 或有限性与合同不一致")
    boxes_a, scores_a = reference[:, :4], reference[:, 4:]
    boxes_b, scores_b = converted[:, :4], converted[:, 4:]
    if any(np.any((scores < 0) | (scores > 1)) for scores in (scores_a, scores_b)):
        raise ValueError("类别概率超出 [0,1]")

    def metrics(a, b):
        delta = np.abs(a.astype(np.float64) - b)
        norm_sum = np.linalg.norm(a.astype(np.float64)) + np.linalg.norm(b.astype(np.float64))
        return {
            **compare_tensors(a, b),
            "p99_abs_error": float(np.percentile(delta, 99)),
            "euclidean_similarity": float(1 - np.linalg.norm(delta) / norm_sum) if norm_sum else 1.0,
        }

    coordinates, scores = metrics(boxes_a, boxes_b), metrics(scores_a, scores_b)
    scores["near_zero"] = max(float(scores_a.max()), float(scores_b.max())) <= NEAR_ZERO
    coordinate_budget = float(32 * np.finfo(np.float32).eps * input_extent)
    score_budget = NEAR_ZERO_ERROR if scores["near_zero"] else 2 ** -12
    if fp16:
        # Four half-precision roundoffs at input extent, and four at unit
        # probability scale. The detection gates below still reject any
        # threshold crossing, class change, or unmatched box.
        unit_roundoff = float(np.finfo(np.float16).eps) / 2
        coordinate_budget = 4 * unit_roundoff * input_extent
        score_budget = NEAR_ZERO_ERROR if scores["near_zero"] else 4 * unit_roundoff
    if coordinates["max_abs_error"] > coordinate_budget:
        raise ValueError("TOP 坐标绝对误差超过输入像素尺度预算")
    active_a, active_b = scores_a.max(axis=1), scores_b.max(axis=1)
    comparisons = []
    for threshold in THRESHOLDS:
        mask_a, mask_b = active_a >= threshold, active_b >= threshold
        added = int(np.count_nonzero(mask_b & ~mask_a))
        lost = int(np.count_nonzero(mask_a & ~mask_b))
        class_changes = int(np.count_nonzero(
            mask_a & mask_b & (scores_a.argmax(axis=1) != scores_b.argmax(axis=1))))
        if added or lost or class_changes:
            raise ValueError(f"检测阈值 {threshold} 出现候选穿越或类别变化")
        result = compare_yolo_detections(reference, converted, class_count=class_count, confidence=threshold)
        if not result["comparable"] or not result["within_tolerance"]:
            raise ValueError(f"检测阈值 {threshold} 的 NMS 结果不一致")
        comparisons.append({**result, "added_candidates": added, "lost_candidates": lost,
                            "class_changes": class_changes})
    if scores["max_abs_error"] > score_budget:
        raise ValueError("TOP 类别概率绝对误差超过对应预算")
    return {"coordinates": coordinates, "scores": scores, "thresholds": comparisons,
            "coordinate_budget": coordinate_budget, "score_budget": score_budget}


def bind_final_outputs(required, actual, *, allow_additional=False):
    """Resolve only ONNX output names and the audited SDK's output suffixes."""
    required = list(required)
    actual = list(actual)
    if (not required or not actual or any(not isinstance(name, str) or not name.strip() for name in required + actual)
            or len(set(required)) != len(required) or len(set(actual)) != len(actual)):
        raise ValueError("BMODEL 最终输出名称集合为空、重复或无效")
    names = set(actual)
    bound = {}
    for name in required:
        aliases = {name, name + "_f32", name + "_Concat", name + "_Concat_f32"}
        matches = [candidate for candidate in actual if candidate in aliases]
        if len(matches) != 1:
            raise ValueError(f"BMODEL 最终输出缺失、歧义或别名冲突：{name}")
        bound[name] = matches[0]
    if (len(bound) != len(required) or len(set(bound.values())) != len(required)
            or (not allow_additional and set(bound.values()) != names)):
        raise ValueError("BMODEL 最终输出集合与源 ONNX 合同不一致")
    return bound


def source_output_contract(onnx_path):
    """Read the frozen ONNX final-output contract without assuming a new layout."""
    import onnx
    from onnx import helper
    import numpy as np

    graph = onnx.load(str(onnx_path), load_external_data=False).graph
    if not graph.output:
        raise ValueError("源 ONNX 未声明最终输出合同")
    names = [item.name for item in graph.output]
    if any(not isinstance(name, str) or not name.strip() for name in names) or len(set(names)) != len(names):
        raise ValueError("源 ONNX 最终输出名称重复或无效")
    contract = {}
    for item in graph.output:
        tensor = item.type.tensor_type
        if not tensor.HasField("shape"):
            raise ValueError(f"源 ONNX 输出缺少形状合同：{item.name}")
        dims = []
        for dim in tensor.shape.dim:
            if dim.HasField("dim_value") and int(dim.dim_value) > 0:
                dims.append(int(dim.dim_value))
            else:
                raise ValueError(f"源 ONNX 输出含动态维度且无同输入运行时证据：{item.name}")
        try:
            dtype = np.dtype(helper.tensor_dtype_to_np_dtype(tensor.elem_type))
        except Exception as error:
            raise ValueError(f"源 ONNX 输出 dtype 不支持：{item.name}") from error
        contract[item.name] = {"shape": tuple(dims), "dtype": dtype.str}
    return contract


def validate_final_output_archive(path, contract, *, allow_additional=False):
    """Strictly bind and validate one actual archive against the source ONNX outputs."""
    import numpy as np

    with np.load(path, allow_pickle=False) as archive:
        files = list(archive.files)
        bound = bind_final_outputs(list(contract), files, allow_additional=allow_additional)
        for source_name, actual_name in bound.items():
            value = archive[actual_name]
            expected = contract[source_name]
            if (value.shape != tuple(expected["shape"]) or value.dtype != np.dtype(expected["dtype"])
                    or not value.size or not np.isfinite(value).all()):
                raise ValueError(f"最终输出与源 ONNX 合同不一致：{source_name}")
        return bound


def compare_sophon_outputs(onnx, left_output, right_output, *, command, required_outputs,
                            tolerance, stage, report_path=None, allow_additional_left=False,
                            allow_additional_right=False):
    """Compare every declared final output using an actual, complete npz_tool report."""
    import numpy as np

    contract = source_output_contract(onnx)
    if list(required_outputs) != list(contract):
        raise ValueError("比较请求的输出列表与冻结源 ONNX 合同不一致")
    left_path, right_path = Path(left_output), Path(right_output)
    if left_path.is_symlink() or right_path.is_symlink():
        raise ValueError("阶段数值比较输入不允许符号链接")
    left_record, right_record = file_record(left_path), file_record(right_path)
    bound_left = validate_final_output_archive(
        left_path, contract, allow_additional=allow_additional_left)
    bound_right = validate_final_output_archive(
        right_path, contract, allow_additional=allow_additional_right)
    if bound_left != bound_right:
        raise ValueError("阶段输出与参考的实际最终输出名称映射不一致")
    with np.load(left_path, allow_pickle=False) as left, np.load(right_path, allow_pickle=False) as right:
        left_files, right_files = list(left.files), list(right.files)
    common = set(left_files) & set(right_files)
    if not set(bound_left.values()) <= common:
        raise ValueError("阶段数值比较的空交集或遗漏最终输出")
    report = Path(report_path) if report_path is not None else right_path.with_suffix(".csv")
    report.unlink(missing_ok=True)
    command("npz_tool", "compare", str(left_path), str(right_path), "--tolerance", tolerance,
            "--forall", "--save", str(report), stage=stage)
    failed = read_official_comparison(report, common)
    if failed:
        raise ValueError(f"阶段数值比较存在未通过输出：{', '.join(sorted(failed))}")
    if (file_record(left_path) != left_record or file_record(right_path) != right_record
            or report.is_symlink()):
        raise ValueError("阶段数值比较期间输入或报告身份发生变化")
    return file_record(report)


def require_synthetic_sample_set(evidence):
    samples = evidence.get("samples")
    if (not isinstance(samples, list) or any(not isinstance(row, dict) for row in samples)
            or tuple(row.get("id") for row in samples) != SYNTHETIC_SAMPLE_IDS):
        raise ValueError("Sophon 合成样本缺失、重复或顺序与协议不一致")
    names = set()
    for row in samples:
        record = row.get("input") or {}
        expected_name = ("sophon_synthetic_input_v1.npz" if row["id"] == "rgb-gradient"
                         else f"sophon_top_{row['id']}_input.npz")
        if record.get("name") != expected_name or record.get("sha256") in names or not re.fullmatch(
                r"[0-9a-f]{64}", str(record.get("sha256", ""))):
            raise ValueError("Sophon 合成输入文件身份无效或重复")
        names.add(record["sha256"])
    return samples


def verify_candidate_images(onnx, model, supplemental, directory, records, *, simulate):
    """Compare identical diagnostic image tensors without creating eval/GT records."""
    import numpy as np

    if not 3 <= len(records) <= 6 or len({row["sha256"] for row in records}) != len(records):
        raise ValueError("需要 3 至 6 张不同的独立诊断图片")
    expected = supplemental["contract"]
    session, contract = detector_contract(onnx, labels=expected["labels"], preprocessing=expected["input"],
                                         shape=expected["input_shape"])
    onnx_record, model_record = file_record(onnx), file_record(model)
    if contract != expected or onnx_record != supplemental["identity"]["onnx"]:
        raise ValueError("诊断图片验证与已冻结 ONNX 合同不一致")
    height, width = contract["input_shape"][-2:]
    input_name, output_name = contract["input_name"], contract["output_name"]
    coverage = set()
    tensor_hashes = set()
    rows = []
    for index, record in enumerate(records, 1):
        if not re.fullmatch(r"image_\d{2}\.(?:jpg|jpeg|png|webp|bmp)", record["name"]):
            raise ValueError("诊断图片文件名未按正式请求冻结")
        image = directory / record["name"]
        if image.is_symlink() or file_record(image) != record:
            raise ValueError("诊断图片摘要或文件身份不符")
        prepared = make_input_with_geometry(image, height, width)
        tensor = prepared["tensor"]
        tensor_sha = hashlib.sha256(tensor.tobytes(order="C")).hexdigest()
        if tensor_sha in tensor_hashes:
            raise ValueError(f"诊断图片第 {index} 张预处理后与前面样本重复（tensor_sha256={tensor_sha}），不能重复计入独立样本；请更换实际不同内容的图片。")
        tensor_hashes.add(tensor_sha)
        reference = session.run([output_name], {input_name: tensor})[0]
        tensor_file = model.parent / f"sophon_diagnostic_{index:02d}.npz"
        tensor_file.unlink(missing_ok=True)
        np.savez(tensor_file, **{input_name: tensor})
        tensor_identity = file_record(tensor_file)
        result_path = simulate(f"diagnostic-{index:02d}", tensor_file)
        with np.load(result_path, allow_pickle=False) as result:
            key = bind_final_outputs([output_name], result.files)[output_name]
            metrics = compare_detector_outputs(reference, result[key], class_count=len(contract["labels"]),
                                               input_extent=max(height, width), fp16=True)
        if file_record(image) != record or file_record(tensor_file) != tensor_identity:
            raise ValueError("诊断图片或输入张量在执行时发生变化")
        scores = reference[:, 4:].max(axis=1)
        detected = bool(np.any(scores >= 0.25))
        near_threshold = bool(np.any(np.abs(scores - 0.25) <= 0.02))
        coverage.add("detection" if detected else "no_detection")
        if near_threshold:
            coverage.add("near_threshold")
        rows.append({"image": record, "tensor": tensor_identity, "tensor_sha256": tensor_sha,
                     "geometry": prepared["geometry"], "output": file_record(result_path),
                     "diagnostic_detection": detected, "near_threshold": near_threshold, "metrics": metrics})
    if coverage != {"detection", "no_detection", "near_threshold"}:
        raise ValueError("诊断图片须覆盖检出、未检出和 0.25 阈值附近的源 ONNX 预测")
    if file_record(onnx) != onnx_record or file_record(model) != model_record:
        raise ValueError("诊断比较期间模型产物发生变化")
    return {"policy": REAL_IMAGE_POLICY, "scope": "REAL_IMAGE_DIAGNOSTIC_ONLY", "status": "PASSED",
            "onnx": onnx_record, "artifact": model_record, "contract": contract, "samples": rows}


def read_official_comparison(path, expected_keys):
    failed = set()
    names = set()
    with path.open(encoding="utf-8", newline="") as stream:
        rows = csv.reader(stream, skipinitialspace=True)
        if next(rows, None) != ["name", "op", "quant", "pass", "sim_cos", "sim_euc", "sqnr"]:
            raise ValueError("官方数值重放报表格式未知")
        for row in rows:
            if len(row) != 7 or not row[0] or row[0] in names or row[3] not in {"True", "False"}:
                raise ValueError("官方数值重放报表含无效或重复记录")
            names.add(row[0])
            if row[3] == "False":
                failed.add(row[0])
    if not names or names != expected_keys:
        raise ValueError("官方数值重放张量集合不完整")
    return failed


def detector_contract(onnx_path, *, labels, preprocessing, shape):
    import onnx
    import onnxruntime as ort

    if not labels or not is_canonical_rgb_preprocessing(preprocessing):
        raise ValueError("缺少已验证类别或 RGB 预处理合同")
    graph = onnx.load(str(onnx_path), load_external_data=False).graph
    if len(graph.output) != 1 or any(t.external_data for t in graph.initializer):
        raise ValueError("需要单输出、内嵌参数的 ONNX")
    nodes = {name: node for node in graph.node for name in node.output}
    output = graph.output[0].name
    concat = nodes.get(output)
    if (concat is None or concat.domain or concat.op_type != "Concat" or len(concat.input) != 2
            or [(attr.name, attr.i) for attr in concat.attribute] != [("axis", 1)]):
        raise ValueError("ONNX 图未证实通道轴拼接的原始检测输出")
    score_name = concat.input[1]
    sigmoid = nodes.get(score_name)
    if sigmoid is None or sigmoid.domain or sigmoid.op_type != "Sigmoid":
        raise ValueError("ONNX 图未证实 sigmoid 直接提供类别概率")
    session = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
    inputs, outputs = session.get_inputs(), session.get_outputs()
    if (len(inputs) != 1 or inputs[0].shape != shape or inputs[0].type != "tensor(float)"
            or len(outputs) != 1 or outputs[0].type != "tensor(float)" or outputs[0].name != output):
        raise ValueError("ONNX Runtime I/O 与已验证导出合同不一致")
    return session, {
        "layout": "NCHW_TO_BCN_XYWH_SIGMOID", "objectness": False, "embedded_nms": False,
        "input_shape": shape, "input_name": inputs[0].name, "dtype": "float32", "input": preprocessing,
        "output_name": output, "score_tensor": score_name, "labels": labels,
    }


def mlir_records(mlir):
    weights = re.findall(r'\bmodule\.weight_file\s*=\s*"([^"]+)"', mlir.read_text(encoding="utf-8"))
    if len(weights) != 1 or not re.fullmatch(r"[A-Za-z0-9_.-]+\.npz", weights[0]):
        raise ValueError("无法确认 TOP MLIR 的本地权重文件")
    weight_file = mlir.with_name(weights[0])
    if weight_file.is_symlink():
        raise ValueError("TOP MLIR 权重指向符号链接")
    return {"mlir": file_record(mlir), "weights": file_record(weight_file)}


def original_failed_tensor(output, *, require_tolerance=True):
    counts = [re.findall(fr"(?m)^(\d+) {label}\s*$", output) for label in ("compared", "passed", "failed")]
    failures = re.findall(r"(?m)^\[([^\]\r\n]+)\]\s+(?:NOT_SIMILAR|NOT_SIMLIAR)\s+\[FAILED\]\s*$", output)
    if (any(len(entries) != 1 for entries in counts) or len(failures) != 1
            or not re.search(r"(?m)^npz compare FAILED\.\s*$", output)
            or (require_tolerance and "0.99,0.99" not in output)):
        raise ValueError("原始官方失败未提供唯一完整的比较回执")
    compared, passed, failed = (int(entries[0]) for entries in counts)
    if failed != 1 or passed < 1 or compared != passed + failed:
        raise ValueError("原始官方失败张量计数不一致")
    return failures[0].strip(), compared


def verify_top_samples(session, contract, *, baseline_input, sdk_input, reference, top_output, failed_tensor, run_top):
    import numpy as np

    output_name = contract["output_name"]
    input_name = contract["input_name"]
    class_count = len(contract["labels"])
    shape = tuple(contract["input_shape"])
    output_alias = output_name + "_Concat"
    with np.load(baseline_input, allow_pickle=False) as supplied, np.load(sdk_input, allow_pickle=False) as effective:
        baseline = supplied[input_name]
        if (supplied.files != [input_name] or effective.files != [input_name]
                or baseline.shape != shape or baseline.dtype != np.float32
                or effective[input_name].dtype != baseline.dtype
                or not np.array_equal(baseline, effective[input_name])):
            raise ValueError("SDK 执行输入与原始合成输入不一致")

    def output_key(archive):
        keys = set(archive.files) & {output_name, output_alias}
        if len(keys) != 1:
            raise ValueError("SDK 的最终检测输出身份无法唯一确认")
        return keys.pop()

    def compare(expected, actual):
        return compare_detector_outputs(expected, actual, class_count=class_count, input_extent=max(shape[-2:]))

    canonical = session.run([output_name], {input_name: baseline})[0]
    with np.load(reference, allow_pickle=False) as sdk, np.load(top_output, allow_pickle=False) as mlir:
        sdk_final = sdk[output_key(sdk)]
        top_final = mlir[output_key(mlir)]
        sdk_metrics = compare(canonical, sdk_final)
        baseline_metrics = compare(canonical, top_final)
        official_pair_stats = compare(sdk_final, top_final)
        if failed_tensor != contract["score_tensor"] + "_Sigmoid" or not all(
            archive[failed_tensor].dtype == final.dtype
            and np.array_equal(archive[failed_tensor], final[:, 4:])
            for archive, final in ((sdk, sdk_final), (mlir, top_final))
        ) or not official_pair_stats["scores"]["near_zero"]:
            raise ValueError("失败张量未被证实为最终输出中的低值类别概率")

    samples = [{"id": "rgb-gradient", "input": file_record(baseline_input), "top_output": file_record(top_output),
                "source_vs_top": baseline_metrics, "source_vs_sdk_reference": sdk_metrics,
                "sdk_reference_vs_top": official_pair_stats}]
    inputs = (
        ("seeded-noise", lambda: np.random.Generator(np.random.PCG64(1688)).random(shape, dtype=np.float32)),
        ("dark", lambda: np.zeros(shape, dtype=np.float32)),
        ("bright", lambda: np.ones(shape, dtype=np.float32)),
        ("channel-contrast", lambda: np.broadcast_to(np.array([0.05, 0.45, 0.95], dtype=np.float32)
                                                     .reshape(1, 3, 1, 1), shape).copy()),
    )
    for sample_id, generate in inputs:
        value = generate()
        input_file, output_file = run_top(sample_id, {input_name: value})
        expected = session.run([output_name], {input_name: value})[0]
        with np.load(output_file, allow_pickle=False) as actual:
            if len(actual.files) != 1:
                raise ValueError("附加样本没有唯一的 TOP 模型输出")
            metrics = compare(expected, actual[output_key(actual)])
        samples.append({"id": sample_id, "input": file_record(input_file), "top_output": file_record(output_file),
                        "source_vs_top": metrics})
    return samples
