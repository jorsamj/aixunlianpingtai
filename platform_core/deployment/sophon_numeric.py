"""Candidate-only TOP MLIR comparison for verified Ultralytics Detect exports."""

import csv
import hashlib
import io
import re
import tempfile
import zipfile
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
FROZEN_SOURCE_PROTOCOL = "sophon-fp16-source-frozen-input-v1"
SYNTHETIC_SAMPLE_IDS = ("rgb-gradient", "seeded-noise", "dark", "bright", "channel-contrast")
REAL_IMAGE_POLICY = "sophon-fp16-diagnostic-images-v1"
NUMERIC_DIFFERENCE_SCHEMA = "sophon-numeric-difference-v1"
NUMERIC_CHECK_STATUSES = ("passed", "failed", "not_run")
THRESHOLDS = (0.01, 0.05, 0.1, 0.2, 0.25, 0.3, 0.5, 0.7)
# IEEE-754 binary16 representation facts for the BM1688 FP16 target:
# - 2**-24 is the spacing (1 ULP) throughout the positive subnormal range;
# - 2**-14 is the smallest positive normal value (start of normal precision).
# A category-probability tensor is in the near-zero/subnormal range only when
# both sides stay strictly below 2**-14. In that range the relative L2 / euclidean
# metric used by the official SDK becomes ill-conditioned (tiny absolute errors
# dominate tiny norms), so absolute error is checked against explicit subnormal
# ULP budgets instead: max absolute error <= 4 ULP, mean absolute error <= 2 ULP.
# These limits do not alter the official 0.99,0.99 comparison or the detector
# thresholds/NMS checks. compare_tensors() reports normalized_mae against
# max(mean(|reference|), 1e-6); that floor is diagnostic only and is NOT used as
# the near-zero gate because it changes scale when reference probabilities are
# smaller than 1e-6. The absolute subnormal budgets above are the actual gate.
FP16_MIN_SUBNORMAL = 2.0 ** -24
FP16_MIN_NORMAL = 2.0 ** -14
NEAR_ZERO = FP16_MIN_NORMAL
NEAR_ZERO_ERROR = 4 * FP16_MIN_SUBNORMAL
NEAR_ZERO_MEAN_ERROR = 2 * FP16_MIN_SUBNORMAL

OUTPUT_MAPPING_SCHEMA = "sophon-output-mapping-v1"
SDK_OUTPUT_ALIAS_SUFFIXES = ("", "_f32", "_Concat", "_Concat_f32")
OUTPUT_REPRESENTATION_ROLES = frozenset({"final", "quantized", "dequantized"})


class SophonOutputError(ValueError):
    """Base class for structured Sophon final-output failures."""

    category = "output"

    def __init__(self, message, *, stage="", expected="", expected_shape=None,
                 expected_dtype=None, candidates=None, cause="", file_state=""):
        super().__init__(message)
        self.stage = stage
        self.expected = expected
        self.expected_shape = expected_shape
        self.expected_dtype = expected_dtype
        self.candidates = list(candidates or [])
        self.cause = cause
        self.file_state = file_state

    def as_evidence(self):
        return {
            "category": self.category, "stage": self.stage,
            "expected": self.expected, "expected_shape": self.expected_shape,
            "expected_dtype": self.expected_dtype, "candidates": self.candidates,
            "cause": self.cause, "file_state": self.file_state,
        }


class FinalOutputBindingError(SophonOutputError):
    category = "output_binding"


class FinalOutputStructureError(SophonOutputError):
    category = "output_structure"


class NumericEvidenceError(ValueError):
    category = "numeric_evidence"

    def __init__(self, message, *, stage="", cause=""):
        super().__init__(message)
        self.stage = stage
        self.cause = cause

    def as_evidence(self):
        return {"category": self.category, "stage": self.stage, "cause": self.cause}


class NumericToleranceError(ValueError):
    category = "numeric_tolerance"

    def __init__(self, message, *, stage="", failed_outputs=(), tolerance="", report="",
                 metric="", sample_id="", output_name="", details=None,
                 input_record=None, output_record=None):
        super().__init__(message)
        self.stage = stage
        self.failed_outputs = list(failed_outputs)
        self.tolerance = tolerance
        self.report = report
        self.metric = metric
        self.sample_id = sample_id
        self.output_name = output_name
        self.details = dict(details or {})
        self.input_record = dict(input_record) if isinstance(input_record, dict) else None
        self.output_record = dict(output_record) if isinstance(output_record, dict) else None

    def as_evidence(self):
        return {"category": self.category, "stage": self.stage,
                "failed_outputs": self.failed_outputs, "tolerance": self.tolerance,
                "report": self.report, "metric": self.metric,
                "sample_id": self.sample_id, "output_name": self.output_name,
                "details": self.details,
                "input": self.input_record, "output": self.output_record}


def _near_zero_metrics(scores_a, scores_b, *, fp16: bool):
    """Return bounded low-probability diagnostics and absolute error budgets."""
    import numpy as np

    reference_max = float(np.max(scores_a))
    converted_max = float(np.max(scores_b))
    low_range = max(reference_max, converted_max) < NEAR_ZERO
    if fp16:
        # Four half-precision roundoffs at input extent, and four at unit
        # probability scale. The detection gates below still reject any
        # threshold crossing, class change, or unmatched box.
        unit_roundoff = float(np.finfo(np.float16).eps) / 2
        coordinate_budget = 4 * unit_roundoff
        score_budget = NEAR_ZERO_ERROR if low_range else 4 * unit_roundoff
    else:
        coordinate_budget = 0.0
        score_budget = NEAR_ZERO_ERROR if low_range else 2 ** -12
    return {
        "reference_max_probability": reference_max,
        "converted_max_probability": converted_max,
        "near_zero_range": bool(low_range),
        "near_zero_range_limit": float(NEAR_ZERO),
        "max_abs_error_budget": float(score_budget),
        "mean_abs_error_budget": (
            float(NEAR_ZERO_MEAN_ERROR) if low_range else None
        ),
        "_coordinate_roundoff_budget": coordinate_budget,
    }


def _numeric_difference(*, metric, message, stage, sample_id, output_name,
                        actual, reference_threshold, details):
    return {
        "schema": NUMERIC_DIFFERENCE_SCHEMA,
        "category": "numeric_tolerance",
        "status": "failed",
        "metric": metric,
        "message": message,
        "stage": stage,
        "sample_id": sample_id,
        "output_name": output_name,
        "actual": float(actual),
        "reference_threshold": float(reference_threshold),
        "details": dict(details),
    }


def compare_detector_outputs(reference, converted, *, class_count, input_extent, fp16=False,
                             stage="", sample_id="", output_name=""):
    """Compare detector outputs while recording numeric tolerance differences.

    Continuous numeric tolerance checks never abort the remaining executable
    checks: coordinates, detector thresholds, NMS and score budgets all record
    their own passed/failed status. Detection-semantic changes (candidate
    add/loss, class change, NMS mismatch) still block through the existing
    ``NumericToleranceError`` contract. Invalid inputs still raise ``ValueError``.
    """
    import numpy as np

    if (not isinstance(class_count, int) or isinstance(class_count, bool)
            or not 1 <= class_count <= 1000):
        raise ValueError("类别数量与检测协议不一致")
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
    near = _near_zero_metrics(scores_a, scores_b, fp16=fp16)
    coordinate_budget = float(32 * np.finfo(np.float32).eps * input_extent)
    score_budget = near["max_abs_error_budget"]
    mean_score_budget = near["mean_abs_error_budget"]
    if fp16:
        coordinate_budget = float(near["_coordinate_roundoff_budget"] * input_extent)
    # Only values that pass the complete near-zero range AND absolute error
    # checks are reported as near_zero. Over-budget numeric differences are
    # recorded as failed warnings instead of aborting remaining checks or
    # silently switching to the looser normal error budget.
    scores.update({key: value for key, value in near.items() if not key.startswith("_")})
    scores["near_zero"] = False
    context = {"stage": stage, "sample_id": sample_id, "output_name": output_name,
               "failed_outputs": [output_name] if output_name else []}
    differences = []
    checks = {}
    coordinate_failed = bool(coordinates["max_abs_error"] > coordinate_budget)
    coordinates["budget"] = float(coordinate_budget)
    coordinates["within_budget"] = not coordinate_failed
    coordinate_details = {
        "max_abs_error": float(coordinates["max_abs_error"]),
        "budget": float(coordinate_budget),
        "input_extent": int(input_extent),
        "p99_abs_error": float(coordinates.get("p99_abs_error", 0.0)),
        "mean_abs_error": float(coordinates.get("mean_abs_error", 0.0)),
        "euclidean_similarity": float(coordinates.get("euclidean_similarity", 0.0)),
        "thresholds_checked": False,
        "nms_checked": False,
    }
    if coordinate_failed:
        message = (
            "TOP 坐标绝对误差超过输入像素尺度预算："
            f"max_abs_error={coordinates['max_abs_error']:.12g}, "
            f"budget={coordinate_budget:.12g}, input_extent={input_extent}"
        )
        differences.append(_numeric_difference(
            metric="coordinate_max_abs_error", message=message, stage=stage,
            sample_id=sample_id, output_name=output_name,
            actual=coordinates["max_abs_error"], reference_threshold=coordinate_budget,
            details=coordinate_details,
        ))
        coordinates["within_tolerance"] = False
    active_a, active_b = scores_a.max(axis=1), scores_b.max(axis=1)
    comparisons = []
    for threshold in THRESHOLDS:
        mask_a, mask_b = active_a >= threshold, active_b >= threshold
        added = int(np.count_nonzero(mask_b & ~mask_a))
        lost = int(np.count_nonzero(mask_a & ~mask_b))
        class_changes = int(np.count_nonzero(
            mask_a & mask_b & (scores_a.argmax(axis=1) != scores_b.argmax(axis=1))))
        if added or lost:
            raise NumericToleranceError(
                f"检测阈值 {threshold} 出现候选框数量变化：added={added}, lost={lost}",
                metric="threshold_candidates", details={
                    "threshold": threshold, "added": added, "lost": lost,
                    "thresholds_checked": True, "nms_checked": False,
                }, **context)
        if class_changes:
            raise NumericToleranceError(
                f"检测阈值 {threshold} 出现类别变化：class_changes={class_changes}",
                metric="threshold_classes", details={
                    "threshold": threshold, "class_changes": class_changes,
                    "thresholds_checked": True, "nms_checked": False,
                }, **context)
        result = compare_yolo_detections(reference, converted, class_count=class_count, confidence=threshold)
        if not result["comparable"] or not result["within_tolerance"]:
            raise NumericToleranceError(
                f"检测阈值 {threshold} 的 NMS 结果不一致",
                metric="threshold_nms", details={
                    "threshold": threshold, "thresholds_checked": True, "nms_checked": True,
                }, **context)
        comparisons.append({**result, "added_candidates": added, "lost_candidates": lost,
                            "class_changes": class_changes})
    checks["thresholds"] = {"status": "passed", "checked": len(comparisons)}
    checks["nms"] = {"status": "passed", "checked": len(comparisons)}
    coordinate_details["thresholds_checked"] = True
    coordinate_details["nms_checked"] = True
    if coordinate_failed:
        differences[0]["details"]["thresholds_checked"] = True
        differences[0]["details"]["nms_checked"] = True
    checks["coordinates"] = {
        "status": "failed" if coordinate_failed else "passed",
        "metric": "coordinate_max_abs_error",
        "actual": float(coordinates["max_abs_error"]),
        "reference_threshold": float(coordinate_budget),
        "input_extent": int(input_extent),
        "unit": "px",
    }
    score_failed = False
    if near["near_zero_range"]:
        if scores["max_abs_error"] > score_budget:
            score_failed = True
            details = {
                "max_abs_error": float(scores["max_abs_error"]),
                "budget": float(score_budget),
                "reference_max": float(near["reference_max_probability"]),
                "converted_max": float(near["converted_max_probability"]),
                "thresholds_checked": True, "nms_checked": True,
            }
            message = (
                "低值类别概率最大绝对误差超过 FP16 次正规误差预算："
                f"max_abs_error={scores['max_abs_error']:.12g}, "
                f"budget={score_budget:.12g}, "
                f"reference_max={near['reference_max_probability']:.12g}, "
                f"converted_max={near['converted_max_probability']:.12g}"
            )
            differences.append(_numeric_difference(
                metric="low_score_max_abs_error", message=message, stage=stage,
                sample_id=sample_id, output_name=output_name,
                actual=scores["max_abs_error"], reference_threshold=score_budget,
                details=details,
            ))
        if scores["mean_abs_error"] > mean_score_budget:
            score_failed = True
            details = {
                "mean_abs_error": float(scores["mean_abs_error"]),
                "budget": float(mean_score_budget),
                "max_abs_error": float(scores["max_abs_error"]),
                "reference_max": float(near["reference_max_probability"]),
                "converted_max": float(near["converted_max_probability"]),
                "thresholds_checked": True, "nms_checked": True,
            }
            message = (
                "低值类别概率平均绝对误差超过 FP16 次正规误差预算："
                f"mean_abs_error={scores['mean_abs_error']:.12g}, "
                f"budget={mean_score_budget:.12g}, "
                f"max_abs_error={scores['max_abs_error']:.12g}, "
                f"reference_max={near['reference_max_probability']:.12g}, "
                f"converted_max={near['converted_max_probability']:.12g}"
            )
            differences.append(_numeric_difference(
                metric="low_score_mean_abs_error", message=message, stage=stage,
                sample_id=sample_id, output_name=output_name,
                actual=scores["mean_abs_error"], reference_threshold=mean_score_budget,
                details=details,
            ))
        scores["near_zero"] = not score_failed
    elif scores["max_abs_error"] > score_budget:
        score_failed = True
        details = {
            "max_abs_error": float(scores["max_abs_error"]),
            "budget": float(score_budget),
            "reference_max": float(near["reference_max_probability"]),
            "converted_max": float(near["converted_max_probability"]),
            "thresholds_checked": True, "nms_checked": True,
        }
        message = (
            "TOP 类别概率绝对误差超过对应预算："
            f"max_abs_error={scores['max_abs_error']:.12g}, "
            f"budget={score_budget:.12g}, "
            f"reference_max={near['reference_max_probability']:.12g}, "
            f"converted_max={near['converted_max_probability']:.12g}"
        )
        differences.append(_numeric_difference(
            metric="score_max_abs_error", message=message, stage=stage,
            sample_id=sample_id, output_name=output_name,
            actual=scores["max_abs_error"], reference_threshold=score_budget,
            details=details,
        ))
        scores["within_tolerance"] = False
    scores["within_budget"] = not score_failed
    scores["near_zero_qualified"] = bool(scores["near_zero"])
    checks["scores"] = {
        "status": "failed" if score_failed else "passed",
        "metric": "score_max_abs_error" if not near["near_zero_range"] else "low_score_budget",
        "actual": float(scores["max_abs_error"]),
        "reference_threshold": float(score_budget),
        "mean_actual": float(scores["mean_abs_error"]),
        "mean_reference_threshold": (float(mean_score_budget) if mean_score_budget is not None else None),
    }
    status_map = {name: item["status"] for name, item in checks.items()}
    for difference in differences:
        difference["checks"] = dict(status_map)
    not_executed = [name for name, status in status_map.items() if status == "not_run"]
    return {
        "status": "failed" if differences else "passed",
        "within_tolerance": not differences,
        "coordinates": coordinates,
        "scores": scores,
        "thresholds": comparisons,
        "checks": checks,
        "differences": differences,
        "not_executed": not_executed,
        "coordinate_budget": coordinate_budget,
        "score_budget": score_budget,
    }


def comparison_differences(samples):
    """Collect structured numeric differences from TOP verification samples."""
    differences = []
    for sample in samples or []:
        if not isinstance(sample, dict):
            continue
        for verification in ("source_vs_top", "source_vs_sdk_reference", "sdk_reference_vs_top"):
            metrics = sample.get(verification)
            if not isinstance(metrics, dict):
                continue
            for difference in metrics.get("differences") or []:
                if not isinstance(difference, dict):
                    continue
                differences.append({
                    **difference,
                    "verification": verification,
                    "sample_id": difference.get("sample_id") or sample.get("id") or "",
                })
    return differences


def _metadata_entry(metadata, name):
    item = (metadata or {}).get(name)
    if not isinstance(item, dict):
        return {"name": name, "shape": None, "dtype": None}
    shape = item.get("shape")
    if shape is not None:
        try:
            shape = [int(value) for value in shape]
        except (TypeError, ValueError):
            shape = None
    dtype = item.get("dtype")
    return {"name": name, "shape": shape, "dtype": str(dtype) if dtype is not None else None}


def _contract_facts(contracts, name):
    item = (contracts or {}).get(name)
    if not isinstance(item, dict):
        return None, None
    shape = item.get("shape")
    try:
        shape = [int(value) for value in shape] if shape is not None else None
    except (TypeError, ValueError):
        shape = None
    dtype = item.get("dtype")
    return shape, (str(dtype) if dtype is not None else None)


def _candidate_text(candidates, limit=12):
    rows = []
    for item in candidates[:limit]:
        shape = item.get("shape")
        shape_text = "x".join(str(value) for value in shape) if shape is not None else "未知"
        rows.append(f"{item.get('name')}(shape={shape_text}, dtype={item.get('dtype') or '未知'})")
    if len(candidates) > limit:
        rows.append(f"...等 {len(candidates)} 项")
    return ", ".join(rows) if rows else "无"


def _output_noun(required):
    return "单输出" if len(required) == 1 else "多输出"


def _candidates_for(name, actual):
    aliases = {name + suffix for suffix in SDK_OUTPUT_ALIAS_SUFFIXES}
    return [item for item in actual if item in aliases]


def _normalize_compiler_mapping(compiler_mapping, required, actual, metadata, stage):
    if (not isinstance(compiler_mapping, dict)
            or compiler_mapping.get("schema") != OUTPUT_MAPPING_SCHEMA
            or not isinstance(compiler_mapping.get("source"), str)
            or not compiler_mapping["source"].strip()):
        raise NumericEvidenceError(
            "可信编译器输出映射证据格式无效或缺少统一 schema/source",
            stage=stage, cause="invalid_compiler_mapping_evidence")
    outputs = compiler_mapping.get("outputs")
    if not isinstance(outputs, dict) or set(outputs) != set(required):
        raise FinalOutputBindingError(
            f"最终输出归属失败[{stage}]：可信编译器映射输出集合与源 ONNX 合同不一致",
            stage=stage, expected=", ".join(required), cause="compiler_mapping_output_set_mismatch")
    actual_set = set(actual)
    physical_owner, name_owner, normalized = {}, {}, {}
    for name in required:
        entry = outputs.get(name)
        if not isinstance(entry, dict):
            raise NumericEvidenceError(f"可信编译器映射条目无效：{name}", stage=stage,
                                       cause="invalid_compiler_mapping_entry")
        physical_id = entry.get("physical_id")
        if not isinstance(physical_id, str) or not physical_id.strip():
            raise NumericEvidenceError(f"可信编译器映射缺少物理输出标识：{name}", stage=stage,
                                       cause="missing_physical_output_id")
        if physical_id in physical_owner:
            raise FinalOutputBindingError(
                f"最终输出归属失败[{stage}]：同一物理输出标识 {physical_id} 被复用于 {physical_owner[physical_id]} 与 {name}",
                stage=stage, expected=name, cause="physical_output_reused")
        physical_owner[physical_id] = name
        final = entry.get("final")
        if not isinstance(final, str) or final not in actual_set:
            raise FinalOutputBindingError(
                f"最终输出归属失败[{stage}]：映射指定最终输出 {final!r} 不存在于实际候选 {_candidate_text([_metadata_entry(metadata, item) for item in actual])}",
                stage=stage, expected=name,
                candidates=[_metadata_entry(metadata, item) for item in actual],
                cause="compiler_mapping_final_missing")
        raw_representations = entry.get("representations")
        if raw_representations is None:
            raw_representations = [{"name": final, "role": "final"}]
        if not isinstance(raw_representations, list) or not raw_representations:
            raise NumericEvidenceError(f"可信编译器映射缺少表示证据：{name}", stage=stage,
                                       cause="missing_representation_evidence")
        representations, seen = [], set()
        for raw in raw_representations:
            if not isinstance(raw, dict):
                raise NumericEvidenceError(f"可信编译器映射表示证据无效：{name}", stage=stage,
                                           cause="invalid_representation_evidence")
            member, role = raw.get("name"), raw.get("role")
            if not isinstance(member, str) or member not in actual_set:
                raise FinalOutputBindingError(
                    f"最终输出归属失败[{stage}]：映射成员 {member!r} 不存在于实际候选 {_candidate_text([_metadata_entry(metadata, item) for item in actual])}",
                    stage=stage, expected=name,
                    candidates=[_metadata_entry(metadata, item) for item in actual],
                    cause="compiler_mapping_member_missing")
            if role not in OUTPUT_REPRESENTATION_ROLES:
                raise NumericEvidenceError(
                    f"可信编译器映射成员角色无效：{name} -> {member} role={role!r}",
                    stage=stage, cause="invalid_representation_role")
            if member in seen:
                raise FinalOutputBindingError(
                    f"最终输出归属失败[{stage}]：映射成员重复：{member}", stage=stage,
                    expected=name, candidates=[_metadata_entry(metadata, member)],
                    cause="duplicate_mapping_member")
            if member in name_owner:
                raise FinalOutputBindingError(
                    f"最终输出归属失败[{stage}]：成员 {member} 同时映射到 {name_owner[member]} 与 {name}，拒绝一张量复用为两个不同输出",
                    stage=stage, expected=name, candidates=[_metadata_entry(metadata, member)],
                    cause="shared_mapping_member")
            info = _metadata_entry(metadata, member)
            if raw.get("shape") is not None and info["shape"] is not None:
                try:
                    declared_shape = [int(value) for value in raw["shape"]]
                except (TypeError, ValueError) as error:
                    raise NumericEvidenceError(
                        f"可信编译器映射成员 shape 无效：{name} -> {member}", stage=stage,
                        cause="invalid_mapping_shape") from error
                if declared_shape != info["shape"]:
                    raise NumericEvidenceError(
                        f"可信编译器映射成员 shape 与归档不一致：{name} -> {member}",
                        stage=stage, cause="mapping_member_shape_mismatch")
            if raw.get("dtype") is not None and info["dtype"] is not None and str(raw["dtype"]) != info["dtype"]:
                raise NumericEvidenceError(
                    f"可信编译器映射成员 dtype 与归档不一致：{name} -> {member}",
                    stage=stage, cause="mapping_member_dtype_mismatch")
            seen.add(member)
            name_owner[member] = name
            representations.append({"name": member, "role": role,
                                    "shape": info["shape"], "dtype": info["dtype"]})
        finals = [item for item in representations if item["name"] == final]
        if len(finals) != 1:
            raise FinalOutputBindingError(
                f"最终输出归属失败[{stage}]：映射最终表示缺失或重复：{name} -> {final}",
                stage=stage, expected=name, candidates=[_metadata_entry(metadata, final)],
                cause="compiler_mapping_final_representation_missing")
        normalized[name] = {"physical_id": physical_id, "final": final,
                            "final_role": finals[0]["role"], "representations": representations,
                            "source": compiler_mapping["source"].strip()}
    return normalized


def resolve_final_output_mapping(required, actual, *, contracts=None, metadata=None,
                                 allow_additional=False, compiler_mapping=None,
                                 semantic_confirmed=False, stage=""):
    """Resolve source ONNX outputs to one archive with an explicit mapping contract.

    Trusted compiler mappings win; exact names and a single SDK alias are used only
    when no mapping is supplied. Multiple alias candidates are never merged by shape
    or value equality. Only a single-output contract with independent structural,
    layout, type and semantic confirmation can select one conforming candidate.
    """
    required = list(required) if isinstance(required, (list, tuple)) else []
    actual = list(actual) if isinstance(actual, (list, tuple)) else []
    label = stage or "未提供阶段"
    if (not required or not actual
            or any(not isinstance(name, str) or not name.strip() for name in required + actual)
            or len(set(required)) != len(required) or len(set(actual)) != len(actual)):
        raise FinalOutputBindingError(
            "最终输出归属失败：期望或实际输出名称为空、重复或无效", stage=label,
            candidates=[_metadata_entry(metadata, item) for item in actual[:12]],
            cause="invalid_output_name_inventory")
    meta = {item: _metadata_entry(metadata, item) for item in actual}
    contracts = contracts or {}
    if compiler_mapping is not None:
        mapped = _normalize_compiler_mapping(compiler_mapping, required, actual, metadata, label)
        outputs, bindings, consumed = {}, {}, set()
        for name in required:
            entry = mapped[name]
            final = entry["final"]
            exp_shape, exp_dtype = _contract_facts(contracts, name)
            if name in actual and final != name:
                raise FinalOutputBindingError(
                    f"最终输出归属失败[{label}]：可信编译器映射将 {name} 指向 {final}，与精确名称 {name} 冲突",
                    stage=label, expected=name, expected_shape=exp_shape, expected_dtype=exp_dtype,
                    candidates=[meta[final], meta[name]],
                    cause="compiler_mapping_exact_name_conflict")
            consumed.update(item["name"] for item in entry["representations"])
            outputs[name] = final
            bindings[name] = {
                "actual": final, "selection": "compiler_mapping",
                "physical_id": entry["physical_id"], "mapping_source": entry["source"],
                "representations": entry["representations"],
                "candidates": [meta[item] for item in _candidates_for(name, actual)],
                "expected": {"shape": exp_shape, "dtype": exp_dtype},
                "rejected_candidates": [],
            }
        extras = [item for item in actual if item not in consumed]
        if extras and not allow_additional:
            raise FinalOutputBindingError(
                f"最终输出归属失败[{label}]：输出集合与源 ONNX 合同不一致，存在未绑定成员：{_candidate_text([meta[item] for item in extras])}",
                stage=label, expected=", ".join(required),
                candidates=[meta[item] for item in extras], cause="unexpected_outputs")
        return {"schema": OUTPUT_MAPPING_SCHEMA, "stage": label,
                "mapping_source": "compiler_mapping", "outputs": outputs,
                "bindings": bindings, "extra_outputs": [meta[item] for item in extras]}

    candidates_by_required, owner = {}, {}
    for name in required:
        matches = _candidates_for(name, actual)
        candidates_by_required[name] = matches
        for candidate in matches:
            if candidate in owner and owner[candidate] != name:
                raise FinalOutputBindingError(
                    f"最终输出归属失败[{label}]：实际成员 {candidate} 同时匹配 {owner[candidate]} 与 {name}，拒绝一张量复用为两个不同输出",
                    stage=label, expected=name, candidates=[meta[candidate]],
                    cause="shared_alias_candidate")
            owner[candidate] = name
    outputs, bindings, used, consumed = {}, {}, {}, set()
    for name in required:
        matches = candidates_by_required[name]
        exp_shape, exp_dtype = _contract_facts(contracts, name)
        rejected = []
        if name in actual:
            chosen, basis = name, "exact_name"
        elif len(matches) == 1:
            chosen, basis = matches[0], "sdk_alias"
        elif not matches:
            all_candidates = [meta[item] for item in actual]
            raise FinalOutputBindingError(
                f"最终输出归属失败[{label}]：{_output_noun(required)}合同期望最终输出 {name} 缺失；实际候选：{_candidate_text(all_candidates)}",
                stage=label, expected=name, expected_shape=exp_shape,
                expected_dtype=exp_dtype, candidates=all_candidates,
                cause="missing_expected_output")
        else:
            competing = [meta[item] for item in matches]
            if len(required) == 1 and semantic_confirmed and exp_shape is not None and exp_dtype is not None:
                conforming = [item for item in matches
                              if meta[item]["shape"] == exp_shape and meta[item]["dtype"] == exp_dtype]
                if len(conforming) == 1:
                    chosen = conforming[0]
                    basis = "single_output_structure_type_semantics_confirmed"
                    rejected = [{"reason": "contract_shape_or_dtype_mismatch", **meta[item]}
                                for item in matches if item != chosen]
                    consumed.update(item for item in matches if item != chosen)
                else:
                    raise FinalOutputBindingError(
                        f"最终输出归属失败[{label}]：{_output_noun(required)}合同期望最终输出 {name}，SDK 别名候选竞争：{_candidate_text(competing)}；独立确认后符合结构/类型/语义的候选数为 {len(conforming)}，且无同物理输出编译器映射证据",
                        stage=label, expected=name, expected_shape=exp_shape,
                        expected_dtype=exp_dtype, candidates=competing,
                        cause="competing_sdk_alias_candidates")
            else:
                raise FinalOutputBindingError(
                    f"最终输出归属失败[{label}]：{_output_noun(required)}合同期望最终输出 {name}，SDK 别名候选竞争：{_candidate_text(competing)}；缺少可信编译器映射证明别名指向同一物理输出",
                    stage=label, expected=name, expected_shape=exp_shape,
                    expected_dtype=exp_dtype, candidates=competing,
                    cause="competing_sdk_alias_candidates")
        if chosen in used:
            raise FinalOutputBindingError(
                f"最终输出归属失败[{label}]：成员 {chosen} 被复用于 {used[chosen]} 与 {name}，拒绝一张量复用为两个不同输出",
                stage=label, expected=name, candidates=[meta[chosen]],
                cause="shared_bound_output")
        used[chosen] = name
        consumed.add(chosen)
        outputs[name] = chosen
        bindings[name] = {
            "actual": chosen, "selection": basis,
            "expected": {"shape": exp_shape, "dtype": exp_dtype},
            "candidates": [meta[item] for item in matches],
            "rejected_candidates": rejected,
            "representations": [{"name": chosen, "role": "final",
                                 "shape": meta[chosen]["shape"], "dtype": meta[chosen]["dtype"]}],
        }
    extras = [item for item in actual if item not in consumed]
    if extras and not allow_additional:
        raise FinalOutputBindingError(
            f"最终输出归属失败[{label}]：输出集合与源 ONNX 合同不一致，存在未绑定成员：{_candidate_text([meta[item] for item in extras])}",
            stage=label, expected=", ".join(required),
            candidates=[meta[item] for item in extras], cause="unexpected_outputs")
    return {"schema": OUTPUT_MAPPING_SCHEMA, "stage": label,
            "mapping_source": "platform_contract", "outputs": outputs,
            "bindings": bindings, "extra_outputs": [meta[item] for item in extras]}


OUTPUT_BINDING_STATUS_SCHEMA = "sophon-output-binding-status-v1"


def unconfirmed_output_binding(error, *, stage, evidence_identity=None,
                               mapping_evidence="no_trusted_compiler_mapping_artifact",
                               not_executed=None, selection_basis=""):
    """Structured fact for an alias competition that trusted evidence cannot resolve.

    No candidate is selected: shape/dtype/value closeness and naming order are
    never a mapping.  Dependent comparisons must stay explicitly not executed.
    """
    if not isinstance(error, FinalOutputBindingError):
        raise ValueError("仅 FinalOutputBindingError 可以生成输出归属未确认记录")
    candidates = list(error.candidates or [])
    return {
        "schema": OUTPUT_BINDING_STATUS_SCHEMA,
        "status": "UNCONFIRMED",
        "category": "output_binding",
        "stage": error.stage or stage,
        "cause": error.cause,
        "expected": error.expected,
        "expected_shape": error.expected_shape,
        "expected_dtype": error.expected_dtype,
        "candidates": candidates,
        "candidate_names": [item.get("name") for item in candidates if isinstance(item, dict)],
        "file_state": error.file_state or "present",
        "mapping_source": "none",
        "mapping_evidence": mapping_evidence,
        "selection": None,
        "selection_basis": selection_basis,
        "evidence_identity": dict(evidence_identity or {}),
        "not_executed": list(not_executed or []),
    }


def bind_final_outputs(required, actual, *, allow_additional=False, metadata=None,
                       contracts=None, compiler_mapping=None, semantic_confirmed=False, stage=""):
    """Resolve only exact ONNX output names, audited SDK aliases or an explicit
    trusted compiler output mapping/independent single-output confirmation."""
    return resolve_final_output_mapping(
        required, actual, contracts=contracts, metadata=metadata,
        allow_additional=allow_additional, compiler_mapping=compiler_mapping,
        semantic_confirmed=semantic_confirmed, stage=stage)["outputs"]


def source_output_contract(onnx_path):
    """Read the frozen ONNX final-output contract without assuming a new layout."""
    import onnx
    from onnx import helper
    import numpy as np

    graph = onnx.load(str(onnx_path), load_external_data=False).graph
    if not graph.output:
        raise ValueError("该 ONNX 未声明最终输出合同")
    names = [item.name for item in graph.output]
    if any(not isinstance(name, str) or not name.strip() for name in names) or len(set(names)) != len(names):
        raise ValueError("该 ONNX 最终输出名称重复或无效")
    contract = {}
    for item in graph.output:
        tensor = item.type.tensor_type
        if not tensor.HasField("shape"):
            raise ValueError(f"该 ONNX 输出缺少形状合同：{item.name}")
        dims = []
        for dim in tensor.shape.dim:
            if dim.HasField("dim_value") and int(dim.dim_value) > 0:
                dims.append(int(dim.dim_value))
            else:
                raise ValueError(f"该 ONNX 输出含动态维度且无同输入运行时证据：{item.name}")
        try:
            dtype = np.dtype(helper.tensor_dtype_to_np_dtype(tensor.elem_type))
        except Exception as error:
            raise ValueError(f"该 ONNX 输出 dtype 不支持：{item.name}") from error
        contract[item.name] = {"shape": tuple(dims), "dtype": dtype.str}
    return contract


def _archive_metadata(path):
    import numpy as np

    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise FinalOutputStructureError(
            f"最终输出归档结构失败：文件缺失、不是普通文件或为符号链接：{path.name}",
            stage="归档结构", cause="archive_missing_or_symlink",
            file_state="missing_or_symlink")
    if path.stat().st_size <= 0:
        raise FinalOutputStructureError(
            f"最终输出归档结构失败：文件为空：{path.name}", stage="归档结构",
            cause="archive_empty", file_state="empty")
    try:
        with zipfile.ZipFile(path) as archive:
            infos = [info for info in archive.infolist() if info.filename.endswith(".npy")]
            raw_names = [info.filename[:-4] for info in infos]
            if any(not name for name in raw_names):
                raise FinalOutputStructureError(
                    f"最终输出归档结构失败：成员名称无效：{path.name}", stage="归档结构",
                    cause="invalid_member_name", file_state="invalid")
            if len(set(raw_names)) != len(raw_names):
                duplicate = sorted({name for name in raw_names if raw_names.count(name) > 1})
                raise FinalOutputStructureError(
                    f"最终输出归档结构失败：NPZ 成员名称重复：{', '.join(duplicate)}",
                    stage="归档结构", expected=", ".join(duplicate),
                    cause="duplicate_npz_members", file_state="duplicate_members")
            metadata = {}
            for info, name in zip(infos, raw_names):
                shape, dtype = None, None
                try:
                    with archive.open(info) as stream:
                        version = np.lib.format.read_magic(stream)
                        if version == (1, 0):
                            shape, _, dtype = np.lib.format.read_array_header_1_0(stream)
                        elif version == (2, 0):
                            shape, _, dtype = np.lib.format.read_array_header_2_0(stream)
                        else:
                            with np.load(io.BytesIO(archive.read(info)), allow_pickle=False) as array:
                                shape, dtype = array.shape, array.dtype
                    metadata[name] = {"shape": [int(value) for value in shape], "dtype": dtype.str}
                except Exception as error:
                    raise FinalOutputStructureError(
                        f"最终输出归档结构失败：无法读取成员头 {name}：{error}",
                        stage="归档结构", expected=name, cause="invalid_npy_member",
                        file_state="unreadable_member") from error
            return metadata
    except FinalOutputStructureError:
        raise
    except (OSError, zipfile.BadZipFile, ValueError) as error:
        raise FinalOutputStructureError(
            f"最终输出归档结构失败：无法读取 NPZ 归档 {path.name}：{error}",
            stage="归档结构", cause="invalid_npz_archive", file_state="unreadable") from error


def _read_and_validate_member(archive, name, metadata, *, stage, expected_shape=None,
                              expected_dtype=None):
    """Read one member completely; header-only success is never array integrity."""
    import numpy as np

    if name not in list(archive.files):
        raise FinalOutputStructureError(
            f"最终输出归档结构失败：成员缺失：{name}", stage=stage, expected=name,
            candidates=[metadata[name]] if name in metadata else [],
            cause="member_missing", file_state="missing_member")
    try:
        value = archive[name]
    except Exception as error:  # noqa: BLE001 - any read/decompress/parse failure is corrupt
        raise FinalOutputStructureError(
            f"最终输出归档结构失败：成员损坏、截断或不可读：{name}：{error}",
            stage=stage, expected=name,
            candidates=[metadata[name]] if name in metadata else [],
            cause="archive_member_unreadable_or_truncated", file_state="member_unreadable") from error
    if not isinstance(value, np.ndarray) or not value.size:
        raise FinalOutputStructureError(
            f"最终输出归档结构失败：成员为空数组：{name}", stage=stage, expected=name,
            candidates=[metadata[name]] if name in metadata else [],
            cause="archive_member_empty", file_state="empty")
    try:
        finite = bool(np.isfinite(value).all())
    except (TypeError, ValueError) as error:
        raise FinalOutputStructureError(
            f"最终输出归档结构失败：成员值类型无法核验有限性：{name}",
            stage=stage, expected=name,
            candidates=[metadata[name]] if name in metadata else [],
            cause="archive_member_non_numeric", file_state="member_invalid") from error
    if not finite:
        raise FinalOutputStructureError(
            f"最终输出归档结构失败：成员包含非有限值：{name}", stage=stage, expected=name,
            candidates=[metadata[name]] if name in metadata else [],
            cause="archive_member_non_finite", file_state="member_invalid")
    if expected_shape is not None or expected_dtype is not None:
        shape_ok = expected_shape is None or tuple(value.shape) == tuple(expected_shape)
        dtype_ok = expected_dtype is None or value.dtype == np.dtype(expected_dtype)
        if not shape_ok or not dtype_ok:
            raise FinalOutputStructureError(
                f"最终输出结构校验失败[{stage}]：{name} 期望 shape={expected_shape}, "
                f"dtype={expected_dtype}；实际 shape={tuple(value.shape)}, dtype={value.dtype}",
                stage=stage, expected=name,
                expected_shape=list(expected_shape) if expected_shape is not None else None,
                expected_dtype=str(expected_dtype) if expected_dtype is not None else None,
                candidates=[metadata[name]] if name in metadata else [],
                cause="contract_shape_dtype_or_finite_mismatch", file_state="member_invalid")
    return value


def validate_archive_member_integrity(path, names, *, expected_shape=None, expected_dtype=None,
                                      stage="归档完整性", require_all=False):
    """Read-only full array integrity check for explicit members of one NPZ archive."""
    import numpy as np

    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise FinalOutputStructureError(
            f"最终输出归档结构失败：文件缺失、不是普通文件或为符号链接：{path.name}",
            stage=stage, cause="archive_missing_or_symlink", file_state="missing_or_symlink")
    target_names = [str(name) for name in (names or ()) if isinstance(name, str) and name]
    if not target_names:
        raise FinalOutputStructureError(
            "最终输出归档完整性核验缺少候选成员身份", stage=stage,
            cause="missing_integrity_target", file_state="invalid")
    metadata = _archive_metadata(path)
    try:
        with np.load(path, allow_pickle=False) as archive:
            files = list(archive.files)
            if files != list(metadata):
                raise FinalOutputStructureError(
                    f"最终输出归档结构失败：成员列表在读取期间变化：{path.name}",
                    stage=stage, cause="archive_members_changed", file_state="changed")
            validate_names = files if require_all else target_names
            for name in validate_names:
                _read_and_validate_member(
                    archive, name, metadata, stage=stage,
                    expected_shape=expected_shape if not require_all else None,
                    expected_dtype=expected_dtype if not require_all else None)
    except FinalOutputStructureError:
        raise
    except Exception as error:  # noqa: BLE001 - unreadable archive or member is corrupt
        raise FinalOutputStructureError(
            f"最终输出归档结构失败：读取实际数组失败：{error}",
            stage=stage, cause="archive_read_failed", file_state="unreadable") from error
    return metadata


def _validate_competing_candidates(path, metadata, contract, binding_error, stage):
    import numpy as np

    candidate_names = []
    for item in binding_error.candidates or []:
        if isinstance(item, dict) and isinstance(item.get("name"), str) and item["name"]:
            if item["name"] not in candidate_names:
                candidate_names.append(item["name"])
    if not candidate_names:
        raise FinalOutputStructureError(
            "最终输出归档结构失败：竞争别名候选缺少可核验成员身份", stage=stage,
            cause="missing_integrity_target", file_state="invalid")
    expected = None
    expected_name = str(binding_error.expected or "")
    if expected_name and expected_name in contract:
        expected = contract[expected_name]
    elif len(contract) == 1:
        expected = next(iter(contract.values()))
    expected_shape = list(expected["shape"]) if isinstance(expected, dict) else None
    expected_dtype = str(expected["dtype"]) if isinstance(expected, dict) else None
    try:
        with np.load(path, allow_pickle=False) as archive:
            if list(archive.files) != list(metadata):
                raise FinalOutputStructureError(
                    f"最终输出归档结构失败：成员列表在读取期间变化：{path.name}",
                    stage=stage, cause="archive_members_changed", file_state="changed")
            for name in candidate_names:
                _read_and_validate_member(
                    archive, name, metadata, stage=stage,
                    expected_shape=expected_shape, expected_dtype=expected_dtype)
    except FinalOutputStructureError:
        raise
    except Exception as error:  # noqa: BLE001 - unreadable archive is corrupt
        raise FinalOutputStructureError(
            f"最终输出归档结构失败：读取竞争别名候选数组失败：{error}",
            stage=stage, cause="archive_read_failed", file_state="unreadable") from error


def validate_final_output_archive(path, contract, *, allow_additional=False,
                                  compiler_mapping=None, semantic_confirmed=False,
                                  return_evidence=False, stage=""):
    """Strictly bind and validate one actual archive against the source ONNX outputs."""
    import numpy as np

    path = Path(path)
    stage_label = stage or "归档校验"
    metadata = _archive_metadata(path)
    try:
        mapping = resolve_final_output_mapping(
            list(contract), list(metadata), contracts=contract, metadata=metadata,
            allow_additional=allow_additional, compiler_mapping=compiler_mapping,
            semantic_confirmed=semantic_confirmed, stage=stage_label)
    except FinalOutputBindingError as binding_error:
        if binding_error.cause == "competing_sdk_alias_candidates":
            # Complete-but-unconfirmed is only allowed after every competing
            # candidate array is actually readable and structurally valid.
            # This check never chooses among aliases.
            _validate_competing_candidates(path, metadata, contract, binding_error, stage_label)
        raise
    bound = mapping["outputs"]
    try:
        with np.load(path, allow_pickle=False) as archive:
            if list(archive.files) != list(metadata):
                raise FinalOutputStructureError(
                    f"最终输出归档结构失败：成员列表在读取期间变化：{path.name}",
                    stage=stage_label, cause="archive_members_changed",
                    file_state="changed")
            for source_name, actual_name in bound.items():
                expected = contract[source_name]
                _read_and_validate_member(
                    archive, actual_name, metadata, stage=stage_label,
                    expected_shape=expected["shape"], expected_dtype=expected["dtype"])
    except FinalOutputStructureError:
        raise
    except Exception as error:  # noqa: BLE001 - any unreadable archive/member is corrupt
        raise FinalOutputStructureError(
            f"最终输出归档结构失败：读取实际数组失败：{error}",
            stage=stage_label, cause="archive_read_failed") from error
    return mapping if return_evidence else bound


def _write_npz_view(path, arrays):
    import numpy as np

    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_STORED) as archive:
        for name, value in arrays.items():
            buffer = io.BytesIO()
            np.lib.format.write_array(buffer, np.asanyarray(value), allow_pickle=False)
            archive.writestr(f"{name}.npy", buffer.getvalue())


def _comparison_archive_view(source, required, bound, destination, stage):
    """Build a lossless canonical-key view when the two archives use different final names.

    Original archives are never modified: the source output names are used only
    as comparison keys in a temporary view, while all original extra tensors are
    preserved unchanged for explicit ``compare_all`` diagnostics.
    """
    import numpy as np

    arrays = {}
    bound_names = set(bound.values())
    with np.load(source, allow_pickle=False) as archive:
        files = list(archive.files)
        for source_name in required:
            actual = bound[source_name]
            if actual not in files:
                raise FinalOutputStructureError(
                    f"阶段数值比较视图缺少已绑定最终输出：{source_name} -> {actual}",
                    stage=stage, expected=source_name, cause="comparison_view_member_missing")
            arrays[source_name] = np.array(archive[actual], copy=True)
        for key in files:
            if key in bound_names:
                continue
            if key in arrays:
                raise NumericEvidenceError(
                    f"阶段数值比较无法无损保留最终键名不同的归档：成员 {key} 与源输出名冲突",
                    stage=stage, cause="comparison_view_key_collision")
            arrays[key] = np.array(archive[key], copy=True)
    _write_npz_view(destination, arrays)
    return destination


def compare_sophon_outputs(onnx, left_output, right_output, *, command, required_outputs,
                            tolerance, stage, report_path=None, allow_additional_left=False,
                            allow_additional_right=False, semantic_confirmed=False,
                            compiler_mapping=None, compiler_mapping_left=None,
                            compiler_mapping_right=None, return_mapping=False, differences=None):
    """Compare every declared final output using an actual, complete npz_tool report.

    Left and right archives are bound independently to the same source ONNX
    output contract; a source output may resolve to different real member names
    on each side (for example an exact name on one side and a unique SDK alias on
    the other).  When the real names differ, a temporary canonical-name view is
    compared and the original archive digests, real key names, mapping facts and
    selection bases stay in the returned evidence.  Extra tensors remain present
    so explicit ``compare_all`` intermediate diagnostics keep their meaning.

    When ``differences`` is supplied, official report failures are recorded as
    structured numeric differences and returned after identity checks instead
    of raising; structural, mapping and report-evidence failures still raise.
    """
    import numpy as np

    contract = source_output_contract(onnx)
    if list(required_outputs) != list(contract):
        raise FinalOutputBindingError("比较请求的输出列表与冻结的 ONNX 合同不一致",
                                      stage=stage, cause="required_outputs_contract_mismatch")
    left_path, right_path = Path(left_output), Path(right_output)
    if left_path.is_symlink() or right_path.is_symlink():
        raise FinalOutputStructureError("阶段数值比较输入不允许符号链接",
                                        stage=stage, cause="comparison_input_symlink")
    left_record, right_record = file_record(left_path), file_record(right_path)
    left_compiler_mapping = compiler_mapping_left if compiler_mapping_left is not None else compiler_mapping
    right_compiler_mapping = compiler_mapping_right if compiler_mapping_right is not None else compiler_mapping
    left_mapping = validate_final_output_archive(
        left_path, contract, allow_additional=allow_additional_left,
        compiler_mapping=left_compiler_mapping, semantic_confirmed=semantic_confirmed,
        return_evidence=True, stage=f"{stage}（左侧）")
    right_mapping = validate_final_output_archive(
        right_path, contract, allow_additional=allow_additional_right,
        compiler_mapping=right_compiler_mapping, semantic_confirmed=semantic_confirmed,
        return_evidence=True, stage=f"{stage}（右侧参考）")
    bound_left, bound_right = left_mapping["outputs"], right_mapping["outputs"]
    normalized = any(bound_left[name] != bound_right[name] for name in contract)
    with np.load(left_path, allow_pickle=False) as left, np.load(right_path, allow_pickle=False) as right:
        left_files, right_files = list(left.files), list(right.files)
    view_directory = tempfile.TemporaryDirectory(prefix="sophon-output-view-") if normalized else None
    try:
        if normalized:
            directory = Path(view_directory.name)
            left_compare = _comparison_archive_view(
                left_path, list(contract), bound_left, directory / "left.npz",
                f"{stage}（左侧比较视图）")
            right_compare = _comparison_archive_view(
                right_path, list(contract), bound_right, directory / "right.npz",
                f"{stage}（右侧比较视图）")
            with np.load(left_compare, allow_pickle=False) as left, \
                    np.load(right_compare, allow_pickle=False) as right:
                expected_keys = set(left.files) & set(right.files)
            if not set(contract) <= expected_keys:
                raise FinalOutputStructureError(
                    "阶段数值比较视图缺少最终输出交集", stage=stage,
                    expected=", ".join(contract), cause="empty_or_missing_final_intersection")
        else:
            left_compare, right_compare = left_path, right_path
            expected_keys = set(left_files) & set(right_files)
            if not set(bound_left.values()) <= expected_keys:
                raise FinalOutputStructureError(
                    "阶段数值比较的空交集或遗漏最终输出", stage=stage,
                    expected=", ".join(bound_left.values()), cause="empty_or_missing_final_intersection")
        pairing = []
        for source_name in contract:
            left_name, right_name = bound_left[source_name], bound_right[source_name]
            pairing.append({
                "source_output": source_name,
                "left_output": left_name,
                "right_output": right_name,
                "report_output": source_name if normalized else left_name,
                "left_selection": left_mapping["bindings"][source_name]["selection"],
                "right_selection": right_mapping["bindings"][source_name]["selection"],
                "left_archive": left_record,
                "right_archive": right_record,
            })
        pairing_by_report = {item["report_output"]: item for item in pairing}
        report = Path(report_path) if report_path is not None else right_path.with_suffix(".csv")
        report.unlink(missing_ok=True)
        command_error = None
        try:
            command("npz_tool", "compare", str(left_compare), str(right_compare), "--tolerance",
                    tolerance, "--forall", "--save", str(report), stage=stage)
        except Exception as error:
            command_error = error
        if not report.is_file() or report.is_symlink():
            raise NumericEvidenceError(
                f"官方数值比较未产生完整可读报告：{stage}", stage=stage,
                cause="comparison_report_missing") from command_error
        try:
            rows = read_official_comparison_rows(report, expected_keys)
            failed = {name for name, row in rows.items() if row.get("pass") == "False"}
        except Exception as error:
            raise NumericEvidenceError(
                f"官方数值比较报告不完整或格式无效：{error}", stage=stage,
                cause="comparison_report_invalid") from (command_error or error)
        if failed and differences is None:
            raise NumericToleranceError(
                f"阶段数值比较存在未通过输出：{', '.join(sorted(failed))}",
                stage=stage, failed_outputs=sorted(failed), tolerance=tolerance, report=str(report))
        if command_error is not None and not failed:
            raise NumericEvidenceError(
                f"官方数值比较命令失败但报告声称全部通过，证据不一致：{command_error}",
                stage=stage, cause="comparison_command_report_mismatch") from command_error
        if (file_record(left_path) != left_record or file_record(right_path) != right_record
                or report.is_symlink()):
            raise NumericEvidenceError("阶段数值比较期间输入或报告身份发生变化",
                                       stage=stage, cause="comparison_identity_changed")
        record = file_record(report)
        if failed and differences is not None:
            for output_name in sorted(failed):
                row = rows.get(output_name) or {}
                missing = [key for key in ("sim_cos", "sim_euc", "sqnr") if key not in row]
                if missing:
                    raise NumericEvidenceError(
                        f"官方数值比较报告缺少输出指标列：{output_name}",
                        stage=stage, cause="comparison_report_metric_missing")
                paired = pairing_by_report.get(output_name) or {
                    "source_output": output_name, "left_output": output_name,
                    "right_output": output_name,
                    "left_selection": "", "right_selection": "",
                    "left_archive": left_record, "right_archive": right_record,
                }
                differences.append({
                    "schema": NUMERIC_DIFFERENCE_SCHEMA,
                    "category": "numeric_tolerance",
                    "status": "failed",
                    "metric": "official_output_comparison",
                    "message": (
                        f"阶段数值比较存在未通过输出：{output_name}；"
                        f"pass={row.get('pass')}，sim_cos={row.get('sim_cos')}，"
                        f"sim_euc={row.get('sim_euc')}，sqnr={row.get('sqnr')}；"
                        f"官方容差={tolerance}"
                    ),
                    "stage": stage,
                    "sample_id": "",
                    "output_name": output_name,
                    "actual": row.get("sim_cos"),
                    "reference_threshold": tolerance,
                    "details": {
                        "failed_outputs": [output_name],
                        "tolerance": tolerance,
                        "official_row": dict(row),
                        "report": record,
                        "source_output_name": paired["source_output"],
                        "left_output_name": paired["left_output"],
                        "right_output_name": paired["right_output"],
                        "left_selection": paired["left_selection"],
                        "right_selection": paired["right_selection"],
                        "thresholds_checked": True,
                        "nms_checked": False,
                    },
                    "checks": {"official_comparison": "failed"},
                })
        if return_mapping:
            return record, {
                "schema": OUTPUT_MAPPING_SCHEMA, "stage": stage,
                "left": {**left_mapping, "archive": left_record},
                "right": {**right_mapping, "archive": right_record},
                "pairing": pairing,
                "report": record,
                "normalized_view": normalized,
            }
        return record
    finally:
        if view_directory is not None:
            view_directory.cleanup()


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


def require_frozen_source_sample_set(evidence):
    """Validate the single frozen-input independent source comparison sample."""
    input_record = evidence.get("input")
    if (not isinstance(input_record, dict)
            or input_record.get("name") != "sophon_synthetic_input_v1.npz"
            or not re.fullmatch(r"[0-9a-f]{64}", str(input_record.get("sha256", "")))
            or type(input_record.get("size_bytes")) is not int or input_record["size_bytes"] <= 0):
        raise ValueError("Sophon 独立源对照缺少有效冻结输入身份")
    samples = evidence.get("samples")
    if (not isinstance(samples, list) or len(samples) != 1 or not isinstance(samples[0], dict)
            or samples[0].get("id") != "rgb-gradient"):
        raise ValueError("Sophon 独立源对照冻结输入样本集合无效")
    row = samples[0]
    if row.get("input") != input_record:
        raise ValueError("Sophon 独立源对照样本输入与冻结输入身份不一致")
    output = row.get("output")
    if (not isinstance(output, dict) or not isinstance(output.get("name"), str)
            or not output["name"] or not re.fullmatch(r"[0-9a-f]{64}", str(output.get("sha256", "")))
            or type(output.get("size_bytes")) is not int or output["size_bytes"] <= 0):
        raise ValueError("Sophon 独立源对照样本缺少可核验最终输出身份")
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


def read_official_comparison_rows(path, expected_keys):
    rows_by_name = {}
    with path.open(encoding="utf-8", newline="") as stream:
        rows = csv.reader(stream, skipinitialspace=True)
        if next(rows, None) != ["name", "op", "quant", "pass", "sim_cos", "sim_euc", "sqnr"]:
            raise ValueError("官方数值重放报表格式未知")
        for row in rows:
            if len(row) != 7 or not row[0] or row[0] in rows_by_name or row[3] not in {"True", "False"}:
                raise ValueError("官方数值重放报表含无效或重复记录")
            rows_by_name[row[0]] = {
                "name": row[0], "op": row[1], "quant": row[2], "pass": row[3],
                "sim_cos": row[4], "sim_euc": row[5], "sqnr": row[6],
            }
    if not rows_by_name or set(rows_by_name) != set(expected_keys):
        raise ValueError("官方数值重放张量集合不完整")
    return rows_by_name


def read_official_comparison(path, expected_keys):
    rows = read_official_comparison_rows(path, expected_keys)
    return {name for name, row in rows.items() if row.get("pass") == "False"}


def detector_contract(onnx_path, *, labels, preprocessing, shape):
    import onnx
    import onnxruntime as ort

    if not labels or not is_canonical_rgb_preprocessing(preprocessing):
        raise ValueError("缺少已验证类别或 RGB 预处理合同")
    graph = onnx.load(str(onnx_path), load_external_data=False).graph
    if len(graph.output) != 1 or any(t.external_data for t in graph.initializer):
        raise ValueError("需要单输出、内嵌参数的 ONNX")
    output = graph.output[0].name

    def unique_node_for(tensor_name):
        matches = [node for node in graph.node if tensor_name in node.output]
        if len(matches) != 1:
            raise ValueError(f"ONNX 图节点输出身份无法唯一绑定：{tensor_name}")
        return matches[0]

    concat = unique_node_for(output)
    if (concat.domain or concat.op_type != "Concat" or len(concat.input) != 2
            or [(attr.name, attr.i) for attr in concat.attribute] != [("axis", 1)]):
        raise ValueError("ONNX 图未证实通道轴拼接的原始检测输出")
    score_name = concat.input[1]
    if not score_name:
        raise ValueError("ONNX 图类别概率输入名称为空")
    sigmoid = unique_node_for(score_name)
    if (sigmoid.domain or sigmoid.op_type != "Sigmoid" or len(sigmoid.input) != 1
            or len(sigmoid.output) != 1 or sigmoid.output[0] != score_name):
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
    if any(len(entries) != 1 for entries in counts):
        raise ValueError("原始官方失败未提供唯一完整的 compared/passed/failed 计数")
    if len(failures) != 1:
        raise ValueError(f"原始官方失败张量不唯一：failed_tensors={len(failures)}")
    if not re.search(r"(?m)^npz compare FAILED\.\s*$", output):
        raise ValueError("原始官方失败未包含 npz compare FAILED 终态回执")
    if require_tolerance and "0.99,0.99" not in output:
        raise ValueError("原始官方失败未声明官方容差 0.99,0.99")
    compared, passed, failed = (int(entries[0]) for entries in counts)
    if failed != 1 or passed < 1 or compared != passed + failed:
        raise ValueError(
            f"原始官方失败张量计数不一致：compared={compared}, passed={passed}, failed={failed}"
        )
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

    def compare(expected, actual, *, stage, sample_id, chosen_output, input_record, output_record):
        try:
            result = compare_detector_outputs(
                expected, actual, class_count=class_count, input_extent=max(shape[-2:]),
                stage=stage, sample_id=sample_id, output_name=chosen_output,
            )
        except NumericToleranceError as error:
            error.stage = stage
            error.sample_id = sample_id
            error.output_name = chosen_output
            error.failed_outputs = [chosen_output]
            error.input_record = dict(input_record)
            error.output_record = dict(output_record)
            raise
        for difference in result.get("differences") or []:
            difference["stage"] = stage
            difference["sample_id"] = sample_id
            difference["output_name"] = chosen_output
            difference["input"] = dict(input_record)
            difference["output"] = dict(output_record)
        return result

    canonical = session.run([output_name], {input_name: baseline})[0]
    with np.load(reference, allow_pickle=False) as sdk, np.load(top_output, allow_pickle=False) as mlir:
        sdk_key, mlir_key = output_key(sdk), output_key(mlir)
        sdk_final = sdk[sdk_key]
        top_final = mlir[mlir_key]
        baseline_record = file_record(baseline_input)
        sdk_reference_record = file_record(reference)
        top_output_record = file_record(top_output)
        sdk_metrics = compare(canonical, sdk_final, stage="TOP_SDK_ONNX_REFERENCE",
                              sample_id="rgb-gradient", chosen_output=sdk_key,
                              input_record=baseline_record, output_record=sdk_reference_record)
        baseline_metrics = compare(canonical, top_final, stage="TOP_MLIR_REFERENCE",
                                   sample_id="rgb-gradient", chosen_output=mlir_key,
                                   input_record=baseline_record, output_record=top_output_record)
        official_pair_stats = compare(sdk_final, top_final, stage="TOP_OFFICIAL_PAIR",
                                      sample_id="rgb-gradient", chosen_output=mlir_key,
                                      input_record=baseline_record, output_record=top_output_record)
        expected_failed_tensor = contract["score_tensor"] + "_Sigmoid"
        if failed_tensor != expected_failed_tensor:
            raise ValueError(
                "官方失败张量身份与已验证 Sigmoid 节点输出不一致："
                f"failed_tensor={failed_tensor}, expected={expected_failed_tensor}"
            )
        for side, archive, final in (
            ("SDK ONNX 参考", sdk, sdk_final), ("TOP MLIR", mlir, top_final),
        ):
            if failed_tensor not in archive.files:
                raise ValueError(f"{side} 归档缺少官方失败张量：{failed_tensor}")
            observed = archive[failed_tensor]
            expected_slice = final[:, 4:]
            if observed.shape != expected_slice.shape:
                raise ValueError(
                    f"{side} 失败张量形状与最终输出类别概率切片不一致："
                    f"failed_shape={tuple(observed.shape)}, "
                    f"final_scores_shape={tuple(expected_slice.shape)}"
                )
            if observed.dtype != final.dtype or observed.dtype != expected_slice.dtype:
                raise ValueError(
                    f"{side} 失败张量 dtype 与最终输出不一致："
                    f"failed_dtype={observed.dtype}, final_dtype={final.dtype}"
                )
            if not np.array_equal(observed, expected_slice):
                raise ValueError(
                    f"{side} 失败张量内容与最终输出类别概率切片不一致：{failed_tensor}"
                )
        score_metrics = official_pair_stats["scores"]
        if not score_metrics.get("near_zero_range"):
            raise ValueError(
                "失败张量未被证实为低值类别概率范围："
                f"reference_max={score_metrics.get('reference_max_probability')}, "
                f"converted_max={score_metrics.get('converted_max_probability')}, "
                f"near_zero_limit={NEAR_ZERO}, "
                f"max_abs_error={score_metrics.get('max_abs_error')}, "
                f"max_abs_error_budget={score_metrics.get('max_abs_error_budget')}, "
                f"mean_abs_error={score_metrics.get('mean_abs_error')}, "
                f"mean_abs_error_budget={score_metrics.get('mean_abs_error_budget')}"
            )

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
            chosen_output = output_key(actual)
            metrics = compare(
                expected, actual[chosen_output], stage="TOP_MLIR_SUPPLEMENTAL_SAMPLE",
                sample_id=sample_id, chosen_output=chosen_output,
                input_record=file_record(input_file), output_record=file_record(output_file),
            )
        samples.append({"id": sample_id, "input": file_record(input_file), "top_output": file_record(output_file),
                        "source_vs_top": metrics})
    return samples
