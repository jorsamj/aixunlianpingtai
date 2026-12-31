"""P0-SOPHON-NUMERIC targeted regressions for low-value category probabilities."""
from __future__ import annotations

import numpy as np
import pytest

from platform_core.deployment import sophon_numeric


def _production_like_outputs(n: int = 64, *, coordinate_error: float = 0.0001):
    reference = np.zeros((1, 8, n), dtype=np.float32)
    reference[:, :4, :] = np.array([320.0, 240.0, 120.0, 80.0], dtype=np.float32).reshape(1, 4, 1)
    reference[:, 4:, :] = np.float32(1e-7)
    reference[0, 4, 0] = np.float32(1.958012580871582e-05)
    converted = reference.copy()
    converted[0, 0, 0] = np.float32(320.0 + coordinate_error)
    converted[0, 4, 0] = np.float32(1.9577646526158787e-05)
    max_error = 1.2712932750957862e-07
    converted[0, 5, 1] = np.float32(float(reference[0, 5, 1]) + max_error)
    d0 = abs(float(converted[0, 4, 0]) - float(reference[0, 4, 0]))
    mean_error = 1.8688007124190492e-9
    count = 4 * n
    remaining = (mean_error * count - d0 - max_error) / (count - 2)
    scores = converted[:, 4:, :].copy()
    mask = np.ones((1, 4, n), dtype=bool)
    mask[0, 0, 0] = False
    mask[0, 1, 1] = False
    scores[mask] = np.float32(float(reference[0, 5, 1]) + remaining)
    converted[:, 4:, :] = scores
    return reference, converted


def _high_probability_outputs(n: int = 64):
    reference = np.zeros((1, 8, n), dtype=np.float32)
    reference[:, :4, :] = np.array([320.0, 240.0, 120.0, 80.0], dtype=np.float32).reshape(1, 4, 1)
    reference[0, 4, 0] = np.float32(0.8)
    converted = reference.copy()
    converted[0, 4, 0] = np.float32(0.80001)
    return reference, converted


def test_production_low_probability_features_pass_and_keep_budgets_explicit():
    reference, converted = _production_like_outputs(8400, coordinate_error=0.00079345703125)
    result = sophon_numeric.compare_detector_outputs(
        reference, converted, class_count=4, input_extent=640,
    )
    assert result["coordinates"]["within_tolerance"] is True
    assert result["coordinates"]["max_abs_error"] == pytest.approx(0.00079345703125)
    scores = result["scores"]
    assert scores["within_tolerance"] is True
    assert scores["near_zero"] is True and scores["near_zero_qualified"] is True
    assert scores["near_zero_range"] is True
    assert scores["near_zero_range_limit"] == 2 ** -14
    assert scores["max_abs_error_budget"] == 2 ** -22
    assert scores["mean_abs_error_budget"] == 2 ** -23
    assert scores["reference_max_probability"] == pytest.approx(1.958012580871582e-05)
    assert scores["converted_max_probability"] == pytest.approx(1.9577646526158787e-05)
    assert scores["max_abs_error"] == pytest.approx(1.2712932750957862e-07)
    assert scores["mean_abs_error"] == pytest.approx(1.8688007124190492e-09)
    assert scores["normalized_mae"] == pytest.approx(0.0018688007124190492)
    assert scores["normalized_mae_limit"] == 0.005
    assert result["score_budget"] == 2 ** -22
    assert all(
        row["added_candidates"] == row["lost_candidates"] == row["class_changes"] == 0
        for row in result["thresholds"]
    )


def test_near_zero_boundary_uses_fp16_subnormal_range_and_both_error_budgets():
    # Exactly at FP16 min normal is outside the subnormal range; tiny errors pass
    # the ordinary absolute budget and near_zero is not claimed.
    reference = np.zeros((1, 5, 2), dtype=np.float32)
    reference[0, 4, 0] = np.float32(2 ** -14)
    converted = reference.copy()
    result = sophon_numeric.compare_detector_outputs(
        reference, converted, class_count=1, input_extent=640,
    )
    assert result["scores"]["near_zero"] is False
    assert result["scores"]["near_zero_range"] is False
    assert result["score_budget"] == 2 ** -12

    # Strictly inside the subnormal range but max absolute error > 4 ULP.
    reference = np.zeros((1, 5, 2), dtype=np.float32)
    converted = reference.copy()
    converted[0, 4, 0] = np.float32(2.5e-7)
    result = sophon_numeric.compare_detector_outputs(
        reference, converted, class_count=1, input_extent=640,
    )
    assert result["status"] == "failed"
    assert result["within_tolerance"] is False
    assert result["scores"]["near_zero"] is False
    assert result["scores"]["near_zero_qualified"] is False
    assert result["checks"]["thresholds"]["status"] == "passed"
    assert result["checks"]["nms"]["status"] == "passed"
    max_warning = next(item for item in result["differences"]
                       if item["metric"] == "low_score_max_abs_error")
    assert max_warning["status"] == "failed"
    assert max_warning["message"].startswith("低值类别概率最大绝对误差超过 FP16 次正规误差预算")
    assert max_warning["reference_threshold"] == 2 ** -22
    assert max_warning["details"]["thresholds_checked"] is True
    assert max_warning["details"]["nms_checked"] is True

    # Max error <= 4 ULP but uniform mean error > 2 ULP is also recorded, not passed.
    reference = np.zeros((1, 5, 2), dtype=np.float32)
    converted = reference.copy()
    converted[0, 4:, :] = np.float32(1.3e-7)
    result = sophon_numeric.compare_detector_outputs(
        reference, converted, class_count=1, input_extent=640,
    )
    assert result["status"] == "failed"
    assert [item["metric"] for item in result["differences"]] == ["low_score_mean_abs_error"]
    mean_warning = result["differences"][0]
    assert mean_warning["message"].startswith("低值类别概率平均绝对误差超过 FP16 次正规误差预算")
    assert mean_warning["reference_threshold"] == 2 ** -23
    assert mean_warning["details"]["thresholds_checked"] is True
    assert mean_warning["details"]["nms_checked"] is True


@pytest.mark.parametrize("variant", [
    "low_to_high", "class_change", "candidate_added", "candidate_lost", "confidence_nms",
])
def test_detector_comparison_blocks_production_numeric_anomalies(variant):
    reference, converted = _production_like_outputs()
    if variant == "low_to_high":
        converted = converted.copy()
        converted[0, 5, 0] = np.float32(0.8)
    elif variant == "class_change":
        reference, converted = _high_probability_outputs()
        reference[0, 4, 0] = np.float32(0.8)
        reference[0, 5, 0] = np.float32(0.2)
        converted[0, 4, 0] = np.float32(0.2)
        converted[0, 5, 0] = np.float32(0.8)
    elif variant == "candidate_added":
        reference, converted = _high_probability_outputs()
        reference[:, 4:, :] = 0
        converted[:, 4:, :] = 0
        reference[0, 4, 0] = np.float32(0.29999)
        converted[0, 4, 0] = np.float32(0.30001)
    elif variant == "candidate_lost":
        reference, converted = _high_probability_outputs()
        reference[:, 4:, :] = 0
        converted[:, 4:, :] = 0
        reference[0, 4, 0] = np.float32(0.30001)
        converted[0, 4, 0] = np.float32(0.29999)
    else:
        reference, converted = _high_probability_outputs()
        reference[:, 4:, :] = 0
        converted[:, 4:, :] = 0
        reference[0, 4, 0] = np.float32(0.8)
        converted[0, 4, 0] = np.float32(0.8)
        reference[0, 4, 1] = np.float32(0.24999)
        converted[0, 4, 1] = np.float32(0.25001)
    with pytest.raises(ValueError):
        sophon_numeric.compare_detector_outputs(
            reference, converted, class_count=4, input_extent=640,
        )


def test_obvious_high_confidence_drift_is_recorded_as_failed_difference():
    reference, converted = _high_probability_outputs()
    converted[0, 4, 0] = np.float32(0.8 + 5e-4)
    result = sophon_numeric.compare_detector_outputs(
        reference, converted, class_count=4, input_extent=640,
    )
    assert result["status"] == "failed"
    assert result["within_tolerance"] is False
    assert result["checks"]["scores"]["status"] == "failed"
    assert result["checks"]["thresholds"]["status"] == "passed"
    assert result["checks"]["nms"]["status"] == "passed"
    difference = result["differences"][0]
    assert difference["metric"] == "score_max_abs_error"
    assert difference["status"] == "failed"
    assert difference["actual"] == pytest.approx(5e-4, rel=1e-4)
    assert difference["reference_threshold"] == 2 ** -12
    assert difference["details"]["thresholds_checked"] is True
    assert difference["details"]["nms_checked"] is True


@pytest.mark.parametrize("variant", ["nan", "inf", "dtype", "shape", "illegal_prob", "class_count"])
def test_detector_comparison_blocks_invalid_production_inputs(variant):
    reference, converted = _production_like_outputs()
    class_count = 4
    if variant == "nan":
        converted[0, 4, 0] = np.nan
    elif variant == "inf":
        converted[0, 0, 0] = np.inf
    elif variant == "dtype":
        converted = converted.astype(np.float64)
    elif variant == "shape":
        converted = converted[:, :, :-1]
    elif variant == "illegal_prob":
        converted[0, 4, 0] = np.float32(1.2)
    else:
        class_count = 3
    with pytest.raises(ValueError):
        sophon_numeric.compare_detector_outputs(
            reference, converted, class_count=class_count, input_extent=640,
        )


class _FakeSession:
    def __init__(self, canonical):
        self.canonical = canonical

    def run(self, outputs, feeds):
        assert outputs == ["output"]
        return [self.canonical.copy()]


def _write_archive(path, final, *, failed_name="score_Sigmoid", failed_value=None,
                   include_failed=True, extra_final=False):
    values = {"output_Concat": final}
    if extra_final:
        values["output"] = final
    if include_failed:
        values[failed_name] = final[:, 4:] if failed_value is None else failed_value
    np.savez(path, **values)


def _verify_top_fixture(tmp_path, *, variant="passed"):
    if variant == "high_range":
        reference, converted = _high_probability_outputs()
    else:
        reference, converted = _production_like_outputs()
    contract = {
        "output_name": "output", "input_name": "images",
        "score_tensor": "score", "labels": ["a", "b", "c", "d"],
        "input_shape": [1, 3, 64, 64],
    }
    baseline_array = np.zeros((1, 3, 64, 64), dtype=np.float32)
    baseline = tmp_path / "baseline_input.npz"
    sdk_input = tmp_path / "sdk_input.npz"
    np.savez(baseline, images=baseline_array)
    np.savez(sdk_input, images=baseline_array)
    reference_path = tmp_path / "sdk_reference.npz"
    top_path = tmp_path / "top_output.npz"
    failed_tensor = "score_Sigmoid"
    ref_kwargs = {}
    top_kwargs = {}
    if variant == "missing_failed":
        ref_kwargs["include_failed"] = False
    elif variant == "failed_shape":
        ref_kwargs["failed_value"] = reference[:, 4:, :-1]
    elif variant == "failed_dtype":
        ref_kwargs["failed_value"] = reference[:, 4:].astype(np.float64)
    elif variant == "failed_content":
        ref_kwargs["failed_value"] = reference[:, 4:] + np.float32(1e-8)
    elif variant == "failed_identity":
        failed_tensor = "score_Other"
    elif variant == "final_identity":
        ref_kwargs["extra_final"] = True
    _write_archive(reference_path, reference, **ref_kwargs)
    _write_archive(top_path, converted, **top_kwargs)
    top_final = converted.copy()

    def run_top(sample_id, values):
        input_file = tmp_path / f"top_{sample_id}_input.npz"
        output_file = tmp_path / f"top_{sample_id}_output.npz"
        np.savez(input_file, **values)
        sample_output = top_final.copy()
        if variant == "bright_warning" and sample_id == "bright":
            sample_output[0, 0, 0] = np.float32(float(sample_output[0, 0, 0]) + 0.00048828125)
        np.savez(output_file, output_Concat=sample_output)
        return input_file, output_file

    session = _FakeSession(reference)
    return session, contract, baseline, sdk_input, reference_path, top_path, failed_tensor, run_top


@pytest.mark.parametrize("variant", [
    "passed", "bright_warning", "high_range", "missing_failed", "failed_shape",
    "failed_dtype", "failed_content", "failed_identity", "final_identity",
])
def test_verify_top_samples_production_low_probability_and_split_failure_reasons(tmp_path, variant):
    (session, contract, baseline, sdk_input, reference,
     top_output, failed_tensor, run_top) = _verify_top_fixture(tmp_path, variant=variant)
    if variant in {"passed", "bright_warning"}:
        samples = sophon_numeric.verify_top_samples(
            session, contract, baseline_input=baseline, sdk_input=sdk_input,
            reference=reference, top_output=top_output, failed_tensor=failed_tensor,
            run_top=run_top,
        )
        assert [row["id"] for row in samples] == list(sophon_numeric.SYNTHETIC_SAMPLE_IDS)
        assert samples[0]["sdk_reference_vs_top"]["scores"]["near_zero"] is True
        assert samples[0]["sdk_reference_vs_top"]["scores"]["max_abs_error_budget"] == 2 ** -22
        differences = sophon_numeric.comparison_differences(samples)
        if variant == "passed":
            assert differences == []
            assert all(
                metrics["source_vs_top"]["status"] == "passed"
                for metrics in (row for row in samples)
            )
            return
        bright = next(row for row in samples if row["id"] == "bright")
        metrics = bright["source_vs_top"]
        assert metrics["status"] == "failed"
        assert metrics["checks"]["coordinates"]["status"] == "failed"
        assert metrics["checks"]["thresholds"]["status"] == "passed"
        assert metrics["checks"]["nms"]["status"] == "passed"
        assert metrics["differences"][0]["sample_id"] == "bright"
        assert metrics["differences"][0]["metric"] == "coordinate_max_abs_error"
        assert metrics["differences"][0]["actual"] == pytest.approx(0.000579833984375, rel=1e-6)
        assert metrics["differences"][0]["reference_threshold"] == pytest.approx(
            32 * np.finfo(np.float32).eps * 64)
        assert metrics["differences"][0]["details"]["thresholds_checked"] is True
        assert metrics["differences"][0]["details"]["nms_checked"] is True
        assert metrics["differences"][0]["input"]["name"] == "top_bright_input.npz"
        assert metrics["differences"][0]["output"]["name"] == "top_bright_output.npz"
        assert any(item["sample_id"] == "bright" for item in differences)
        assert all(row["source_vs_top"]["status"] == "passed"
                   for row in samples if row["id"] != "bright")
        return
    expected = {
        "high_range": "低值类别概率范围",
        "missing_failed": "缺少官方失败张量",
        "failed_shape": "形状与最终输出类别概率切片不一致",
        "failed_dtype": "dtype 与最终输出不一致",
        "failed_content": "内容与最终输出类别概率切片不一致",
        "failed_identity": "身份与已验证 Sigmoid 节点输出不一致",
        "final_identity": "最终检测输出身份无法唯一确认",
    }[variant]
    with pytest.raises(ValueError, match=expected):
        sophon_numeric.verify_top_samples(
            session, contract, baseline_input=baseline, sdk_input=sdk_input,
            reference=reference, top_output=top_output, failed_tensor=failed_tensor,
            run_top=run_top,
        )


def test_detector_contract_binds_exact_sigmoid_node_and_rejects_ambiguous_output(tmp_path):
    import onnx
    from onnx import TensorProto, helper
    from platform_core.conversion import validate_target

    preprocessing = validate_target("sophon", {"chip": "bm1688"})["preprocessing"]

    def write_source(name, mode):
        score_name = "/model.23/Sigmoid_output_0"
        if mode == "valid":
            sigmoid = helper.make_node("Sigmoid", ["logits"], [score_name], name="sigmoid")
        elif mode == "multi_output":
            sigmoid = helper.make_node("Sigmoid", ["logits"], [score_name, "extra"], name="sigmoid")
        else:
            sigmoid = helper.make_node("Sigmoid", ["logits"], ["raw"], name="sigmoid")
        nodes = [sigmoid]
        if mode == "wrapped":
            nodes.append(helper.make_node("Identity", ["raw"], [score_name]))
        nodes.append(helper.make_node("Concat", ["boxes", score_name], ["output"], axis=1))
        graph = helper.make_graph(
            nodes, "detect",
            [helper.make_tensor_value_info("images", TensorProto.FLOAT, [1, 3, 32, 32])],
            [helper.make_tensor_value_info("output", TensorProto.FLOAT, [1, 5, 2])],
            [
                helper.make_tensor("boxes", TensorProto.FLOAT, [1, 4, 2], [16, 20, 17, 22, 4, 5, 6, 7]),
                helper.make_tensor("logits", TensorProto.FLOAT, [1, 1, 2], [-18, -12.25]),
            ],
        )
        path = tmp_path / name
        onnx.save(helper.make_model(
            graph, opset_imports=[helper.make_opsetid("", 12)], ir_version=7,
        ), path)
        return path

    source = write_source("valid.onnx", "valid")
    _, contract = sophon_numeric.detector_contract(
        source, labels=["example"], shape=[1, 3, 32, 32],
        preprocessing=preprocessing,
    )
    assert contract["score_tensor"] == "/model.23/Sigmoid_output_0"
    assert contract["score_tensor"] + "_Sigmoid" == "/model.23/Sigmoid_output_0_Sigmoid"
    for mode in ("multi_output", "wrapped"):
        with pytest.raises(ValueError, match="sigmoid"):
            sophon_numeric.detector_contract(
                write_source(f"{mode}.onnx", mode), labels=["example"], shape=[1, 3, 32, 32],
                preprocessing=preprocessing,
            )


def test_multi_tensor_failure_and_multiple_original_failures_are_rejected(tmp_path):
    report = tmp_path / "compare.csv"
    report.write_text(
        "name, op, quant, pass, sim_cos, sim_euc, sqnr\n"
        "score, -, -, False, 0.99, 0.89, 19\n"
        "aux, -, -, False, 0.98, 0.88, 18\n",
        encoding="utf-8",
    )
    assert sophon_numeric.read_official_comparison(report, {"score", "aux"}) == {"score", "aux"}
    output = (
        "[score] NOT_SIMLIAR [FAILED]\n"
        "[aux] NOT_SIMLIAR [FAILED]\n"
        "3 compared\n1 passed\n2 failed\nnpz compare FAILED.\n"
        "0.99,0.99"
    )
    with pytest.raises(ValueError, match="失败张量不唯一"):
        sophon_numeric.original_failed_tensor(output)


@pytest.mark.parametrize("variant", ["identity", "shape"])
def test_offical_failed_tensor_requires_exact_identity_and_count_lines(variant):
    if variant == "identity":
        output = "[score_Sigmoid] NOT_SIMLIAR [FAILED]\n1 compared\n0 passed\n1 failed\nnpz compare FAILED.\n0.99,0.99"
        with pytest.raises(ValueError, match="passed"):
            sophon_numeric.original_failed_tensor(output)
        output = "[score_Sigmoid] NOT_SIMLIAR [FAILED]\n2 compared\n2 passed\n0 failed\nnpz compare FAILED.\n0.99,0.99"
        with pytest.raises(ValueError, match="计数不一致"):
            sophon_numeric.original_failed_tensor(output)
    else:
        output = "[score_Sigmoid] NOT_SIMLIAR [FAILED]\n2 compared\n1 passed\n1 failed\nnpz compare FAILED.\n"
        with pytest.raises(ValueError, match="0.99,0.99"):
            sophon_numeric.original_failed_tensor(output)
