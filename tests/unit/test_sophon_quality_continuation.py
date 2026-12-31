import io
import json
import sys
import zipfile
from pathlib import Path

import numpy as np
import onnx
from onnx import TensorProto, helper, save
import pytest

import deployment_worker as worker
from platform_core.conversion import ConversionError, file_record
from platform_core.deployment import sophon_numeric as numeric
from platform_core.deployment import sophon_quality as quality


def _detector_onnx(path: Path):
    nodes = [
        helper.make_node("Sigmoid", ["logits"], ["score"]),
        helper.make_node("Concat", ["boxes", "score"], ["output"], axis=1),
    ]
    graph = helper.make_graph(
        nodes, "detect",
        [helper.make_tensor_value_info("images", TensorProto.FLOAT, [1, 3, 640, 640])],
        [helper.make_tensor_value_info("output", TensorProto.FLOAT, [1, 5, 2])],
        [
            helper.make_tensor("boxes", TensorProto.FLOAT, [1, 4, 2],
                               [16, 20, 17, 22, 4, 5, 6, 7]),
            helper.make_tensor("logits", TensorProto.FLOAT, [1, 1, 2], [-18, -12.25]),
        ],
    )
    save(helper.make_model(graph, opset_imports=[helper.make_opsetid("", 12)], ir_version=7), path)


def test_detector_coordinate_tolerance_is_pure_quality_evidence():
    reference = np.array([[[16.0, 17.0], [20.0, 22.0], [4.0, 5.0], [6.0, 7.0],
                           [0.01, 0.02]]], dtype=np.float32)
    converted = reference.copy()
    converted[0, 0, 0] = np.float32(16.0 + 0.00381469726562)
    result = numeric.compare_detector_outputs(
        reference, converted, class_count=1, input_extent=640,
        stage="TOP_MLIR_SUPPLEMENTAL_SAMPLE", sample_id="bright",
        output_name="output_Concat",
    )
    assert result["status"] == "failed"
    assert result["within_tolerance"] is False
    assert result["checks"]["coordinates"]["status"] == "failed"
    assert result["checks"]["thresholds"]["status"] == "passed"
    assert result["checks"]["nms"]["status"] == "passed"
    assert result["not_executed"] == []
    exc = result["differences"][0]
    assert exc["metric"] == "coordinate_max_abs_error"
    assert exc["sample_id"] == "bright"
    assert exc["output_name"] == "output_Concat"
    assert exc["status"] == "failed"
    assert exc["actual"] == pytest.approx(0.00381469726562, rel=1e-9)
    assert exc["reference_threshold"] == pytest.approx(32 * np.finfo(np.float32).eps * 640)
    assert exc["reference_threshold"] == pytest.approx(0.00244140625)
    assert exc["details"]["budget"] == pytest.approx(0.00244140625)
    assert exc["details"]["max_abs_error"] == pytest.approx(0.00381469726562, rel=1e-9)
    assert exc["details"]["thresholds_checked"] is True
    assert exc["details"]["nms_checked"] is True
    assert exc["checks"]["coordinates"] == "failed"
    assert exc["checks"]["thresholds"] == "passed"
    assert exc["checks"]["nms"] == "passed"
    assert "TOP 坐标绝对误差超过输入像素尺度预算" in exc["message"]


def test_quality_exception_digest_and_continuation_bind_exact_evidence():
    checkpoint_identity = {"project_id": "p", "source_sha256": "a" * 64,
                           "parameters": {"chip": "bm1688", "precision": "fp16"},
                           "sdk_version": "1.30.2"}
    exception = quality.build_exception(
        category="numeric_tolerance", stage="TOP_MLIR_SUPPLEMENTAL_SAMPLE",
        sample_id="bright", output_name="output_Concat",
        metric="coordinate_max_abs_error",
        details={"max_abs_error": 0.00381469726562, "budget": 0.00244140625,
                 "input_extent": 640, "thresholds_checked": False, "nms_checked": False},
        original_error_code="SOPHON_TRANSFORM_NUMERIC_FAILED",
        original_message="TOP 坐标绝对误差超过输入像素尺度预算",
        original_job_id="a" * 12, attempt=2,
        checkpoint_identity=checkpoint_identity,
        identity={"onnx": {"name": "model.onnx", "sha256": "b" * 64, "size_bytes": 10}},
        sdk_version="1.30.2", contract={"input_shape": [1, 3, 640, 640]},
        failed_tensor="score_Sigmoid",
    )
    assert quality.validate_exception(exception) is exception
    continuation = quality.build_continuation(
        project_id="p", original_job_id="a" * 12, attempt=2,
        failure_digest=exception["failure_digest"],
        checkpoint_sha256="c" * 64, exception=exception,
    )
    assert quality.validate_continuation(continuation) is continuation
    assert quality.continuation_matches(continuation, exception, checkpoint_identity)
    assert not quality.continuation_matches(continuation, exception, {**checkpoint_identity, "source_sha256": "d" * 64})
    with pytest.raises(ValueError):
        quality.validate_exception({**exception, "details": {**exception["details"], "max_abs_error": 1.0}})
    with pytest.raises(ValueError):
        quality.validate_confirmation_payload(
            {"schema": quality.CONTINUATION_SCHEMA, "action": "continue_compile",
             "acknowledged": False, "original_job_id": "a" * 12, "attempt": 2,
             "failure_digest": exception["failure_digest"], "checkpoint_sha256": "c" * 64},
            original_job_id="a" * 12, attempt=2,
            failure_digest=exception["failure_digest"], checkpoint_sha256="c" * 64,
        )


def _write_zip_tensor(path: Path, key: str, value, *, date_time, compression):
    buffer = io.BytesIO()
    np.save(buffer, value, allow_pickle=False)
    with zipfile.ZipFile(path, "w", compression=compression) as archive:
        info = zipfile.ZipInfo(key + ".npy", date_time=date_time)
        info.compress_type = compression
        archive.writestr(info, buffer.getvalue())


def test_quality_continuation_matches_content_not_archive_metadata(tmp_path):
    checkpoint_identity = {
        "project_id": "p1", "source_id": "version::algo::v1", "resource_id": "sophon-local",
        "source_sha256": "a" * 64, "parameters": {"chip": "bm1688", "precision": "fp16"},
        "sdk_version": "1.30.2", "tools": {"model_transform": {"name": "model_transform.py", "sha256": "1" * 64}},
        "python": {"name": "python", "sha256": "2" * 64},
    }
    contract = {"input_shape": [1, 3, 640, 640], "output_name": "output_Concat", "labels": ["car"]}
    details = {"max_abs_error": 0.00381469726562, "budget": 0.00244140625,
               "input_extent": 640, "p99_abs_error": 0.001,
               "thresholds_checked": False, "nms_checked": False}
    directories = {}
    for name in ("original", "rerun", "changed", "raw_changed"):
        directory = tmp_path / name
        directory.mkdir()
        directories[name] = directory

    def write_evidence(directory: Path, *, date_time, compression, output_offset=0.0, report_suffix=""):
        specs = {
            "sophon_synthetic_input_v1.npz": ("original_input", {"images": np.zeros((1, 3, 4, 4), np.float32)}),
            "sophon_in_f32.npz": ("sdk_input", {"images": np.ones((1, 3, 4, 4), np.float32)}),
            "sophon_ref_outputs.npz": ("sdk_onnx_reference", {"output_Concat": np.ones((1, 5, 2), np.float32)}),
            "sophon_top_outputs.npz": ("top_output", {"output_Concat": np.ones((1, 5, 2), np.float32) * 2}),
            "weights.npz": ("weights", {"weight": np.arange(4, dtype=np.float32)}),
            "sophon_top_bright_input.npz": ("sample_input", {"images": np.ones((1, 3, 4, 4), np.float32)}),
            "sophon_top_bright_output.npz": ("sample_output", {"output_Concat": np.ones((1, 5, 2), np.float32) * 3 + output_offset}),
        }
        for filename, (_, tensors) in specs.items():
            _write_zip_tensor(directory / filename, next(iter(tensors)), next(iter(tensors.values())),
                              date_time=date_time, compression=compression)
        (directory / "model.mlir").write_text("module weights = \"weights.npz\"\n", encoding="utf-8")
        (directory / "sophon_top_official_replay.csv").write_text(
            "name, op, quant, pass, sim_cos, sim_euc, sqnr\n"
            "output_Concat, -, -, False, 0.99, 0.89, 19" + report_suffix + "\n", encoding="utf-8")
        return {
            "onnx": {"name": "source.onnx", "sha256": "b" * 64, "size_bytes": 100},
            "model_transform": {"name": "model_transform.py", "sha256": "1" * 64, "size_bytes": 10},
            "model_deploy": {"name": "model_deploy.py", "sha256": "3" * 64, "size_bytes": 11},
            "npz_tool": {"name": "npz_tool.py", "sha256": "4" * 64, "size_bytes": 12},
            "model_runner": {"name": "model_runner.py", "sha256": "5" * 64, "size_bytes": 13},
            **{slot: file_record(directory / filename) for filename, (slot, _) in specs.items()},
            "mlir": file_record(directory / "model.mlir"),
            "report": file_record(directory / "sophon_top_official_replay.csv"),
        }, file_record(directory / "sophon_top_bright_input.npz"), file_record(directory / "sophon_top_bright_output.npz")

    def build_case(directory, *, date_time, compression, output_offset=0.0, report_suffix="",
                   job_id="a" * 12, attempt=2, **overrides):
        identity, input_record, output_record = write_evidence(
            directory, date_time=date_time, compression=compression,
            output_offset=output_offset, report_suffix=report_suffix,
        )
        args = {
            "category": "numeric_tolerance", "stage": "TOP_MLIR_SUPPLEMENTAL_SAMPLE",
            "sample_id": "bright", "output_name": "output_Concat",
            "metric": "coordinate_max_abs_error", "details": dict(details),
            "original_error_code": "SOPHON_TRANSFORM_NUMERIC_FAILED",
            "original_message": "TOP 坐标绝对误差超过输入像素尺度预算",
            "original_job_id": job_id, "attempt": attempt,
            "checkpoint_identity": checkpoint_identity, "identity": identity,
            "input_record": input_record, "output_record": output_record,
            "sdk_version": "1.30.2", "contract": contract, "failed_tensor": "score_Sigmoid",
            "evidence_root": directory,
        }
        args.update(overrides)
        return quality.build_exception(**args)

    original = build_case(directories["original"], date_time=(2024, 1, 1, 0, 0, 0),
                          compression=zipfile.ZIP_STORED)
    continuation = quality.build_continuation(
        project_id="p1", original_job_id="a" * 12, attempt=2,
        failure_digest=original["failure_digest"], checkpoint_sha256="c" * 64,
        exception=original,
    )
    assert original["content_identity"]["verified"] is True
    assert original["content_identity"]["files"]["top_output"]["kind"] == "npz"

    # Different ZIP timestamp/compression -> raw archive bytes differ, tensors are
    # identical: original failure digest changes but continuation matches.
    rerun = build_case(directories["rerun"], date_time=(2025, 5, 6, 7, 8, 9),
                       compression=zipfile.ZIP_DEFLATED, job_id="d" * 12, attempt=3)
    assert rerun["failure_digest"] != original["failure_digest"]
    assert rerun["content_identity"] == original["content_identity"]
    assert quality.match_digest(rerun) == quality.match_digest(original)
    assert quality.continuation_matches(continuation, rerun, checkpoint_identity)
    assert quality.validate_exception(original)["failure_digest"] == original["failure_digest"]
    tampered_content = {**continuation, "original_content_identity": {
        **continuation["original_content_identity"], "verified": False,
    }}
    with pytest.raises(ValueError):
        quality.validate_continuation(tampered_content)

    # Same filenames and same error metrics, but actual tensor content changed:
    # must reject even though the failure label/details are identical.
    changed_content = build_case(directories["changed"], date_time=(2025, 5, 6, 7, 8, 9),
                                 compression=zipfile.ZIP_DEFLATED, output_offset=1.0,
                                 job_id="d" * 12, attempt=3)
    assert changed_content["details"] == details
    assert quality.match_digest(changed_content) == quality.match_digest(original)
    assert changed_content["content_identity"]["files"]["output"]["content_sha256"] != \
        original["content_identity"]["files"]["output"]["content_sha256"]
    assert not quality.continuation_matches(continuation, changed_content, checkpoint_identity)
    # Raw report/MLIR files use exact content, not a filename-only check.
    changed_report = build_case(directories["raw_changed"], date_time=(2025, 5, 6, 7, 8, 9),
                                compression=zipfile.ZIP_DEFLATED, report_suffix="\n",
                                job_id="d" * 12, attempt=3)
    assert not quality.continuation_matches(continuation, changed_report, checkpoint_identity)

    # Every semantic/binding change must also fail closed; no approximate matching.
    different_details = dict(details, max_abs_error=0.0039)
    changed_source = json.loads(json.dumps(original["identity"]))
    changed_source["onnx"]["sha256"] = "0" * 64
    changed_tool = json.loads(json.dumps(original["identity"]))
    changed_tool["model_runner"]["sha256"] = "0" * 64
    changed_checkpoint = {**checkpoint_identity, "source_sha256": "0" * 64}
    changed_contract = {**contract, "input_shape": [1, 3, 641, 641]}
    variants = [
        build_case(directories["original"], date_time=(2024, 1, 1, 0, 0, 0),
                   compression=zipfile.ZIP_STORED, details=different_details),
        build_case(directories["original"], date_time=(2024, 1, 1, 0, 0, 0),
                   compression=zipfile.ZIP_STORED, stage="TOP_MLIR_REFERENCE"),
        build_case(directories["original"], date_time=(2024, 1, 1, 0, 0, 0),
                   compression=zipfile.ZIP_STORED, sample_id="dark"),
        build_case(directories["original"], date_time=(2024, 1, 1, 0, 0, 0),
                   compression=zipfile.ZIP_STORED, output_name="output"),
        build_case(directories["original"], date_time=(2024, 1, 1, 0, 0, 0),
                   compression=zipfile.ZIP_STORED, metric="score_max_abs_error"),
        build_case(directories["original"], date_time=(2024, 1, 1, 0, 0, 0),
                   compression=zipfile.ZIP_STORED, failed_tensor="other_Sigmoid"),
        build_case(directories["original"], date_time=(2024, 1, 1, 0, 0, 0),
                   compression=zipfile.ZIP_STORED, sdk_version="1.30.3"),
        build_case(directories["original"], date_time=(2024, 1, 1, 0, 0, 0),
                   compression=zipfile.ZIP_STORED, identity=changed_source),
        build_case(directories["original"], date_time=(2024, 1, 1, 0, 0, 0),
                   compression=zipfile.ZIP_STORED, identity=changed_tool),
        build_case(directories["original"], date_time=(2024, 1, 1, 0, 0, 0),
                   compression=zipfile.ZIP_STORED, contract=changed_contract),
        build_case(directories["original"], date_time=(2024, 1, 1, 0, 0, 0),
                   compression=zipfile.ZIP_STORED, checkpoint_identity=changed_checkpoint),
    ]
    for variant in variants:
        assert not quality.continuation_matches(continuation, variant, checkpoint_identity)
    assert not quality.continuation_matches(
        continuation, rerun, {**checkpoint_identity, "source_sha256": "0" * 64})


def _build_fixture(tmp_path):
    source = tmp_path / "source.onnx"
    _detector_onnx(source)
    tools = {role: str(tmp_path / f"{role}.py") for role in
             ("model_transform", "model_deploy", "model_runner", "npz_tool", "model_tool")}
    for path in tools.values():
        Path(path).write_text(f"tool:{Path(path).name}", encoding="utf-8")
    checkpoint_identity = {
        "project_id": "p1", "source_id": "source", "resource_id": "sdk",
        "source_trace": {"sha256": "a" * 64}, "source_sha256": "a" * 64,
        "parameters": {"chip": "bm1688", "precision": "fp16", "input_height": 640, "input_width": 640},
        "sdk_version": "1.30.2", "tools": {role: file_record(Path(path)) for role, path in tools.items()},
        "python": {"name": "python", "sha256": "d" * 64, "size_bytes": 1},
    }
    environment = {
        "version": "1.30.2", "tools": tools, "python_path": sys.executable,
        "reference_supported": True, "offline_reference_available": True,
        "numeric_compare_verified": True, "separate_bmodel_simulation": False,
    }
    params = {"chip": "bm1688", "precision": "fp16", "input_height": 640, "input_width": 640}
    return source, tools, checkpoint_identity, environment, params


def test_build_sophon_requires_matching_confirmation_and_keeps_candidate_only(tmp_path, monkeypatch):
    source, tools, checkpoint_identity, environment, params = _build_fixture(tmp_path)
    seen = []
    actions = []

    def run(argv, *args, **kwargs):
        def arg(flag):
            return Path(argv[argv.index(flag) + 1])
        if "--model_def" in argv:
            actions.append("transform")
            mlir = arg("--mlir")
            mlir.write_text('module.weight_file = "weights.npz"', encoding="utf-8")
            np.savez(mlir.with_name("weights.npz"), weights=np.ones(1, dtype=np.float32))
            np.savez(arg("--test_result"), output=np.zeros((1, 5, 2), dtype=np.float32))
            raise worker.ConversionCommandFailed(
                "failed", 1,
                "[score_Sigmoid] NOT_SIMLIAR [FAILED]\n2 compared\n1 passed\n1 failed\n"
                "npz compare FAILED.\n--tolerance 0.99,0.99\n",
            )
        if "--quantize" in argv:
            actions.append("deploy")
            arg("--model").write_bytes(b"candidate-bmodel")
            return ""
        if "--info" in argv:
            actions.append("info")
            return "bm1688"
        return ""

    def fake_verify(error, *, onnx, onnx_identity, mlir, name, baseline, top_output, labels,
                    preprocessing, shape, environment, sdk_env, timeout, log_file):
        work = mlir.parent
        sdk_input = work / f"{name}_in_f32.npz"
        sdk_ref = work / f"{name}_ref_outputs.npz"
        report = work / "sophon_top_official_replay.csv"
        np.savez(sdk_input, images=np.ones((1, 3, 4, 4), dtype=np.float32))
        np.savez(sdk_ref, output_Concat=np.ones((1, 5, 2), dtype=np.float32))
        report.write_text("name, op, quant, pass, sim_cos, sim_euc, sqnr\n"
                          "output_Concat, -, -, False, 0.99, 0.89, 19\n", encoding="utf-8")
        sample_in = work / "sophon_top_bright_input.npz"
        sample_out = work / "sophon_top_bright_output.npz"
        np.savez(sample_in, images=np.ones((1, 3, 4, 4), dtype=np.float32))
        np.savez(sample_out, output_Concat=np.ones((1, 5, 2), dtype=np.float32))
        mlir_identity = numeric.mlir_records(mlir)
        bound = {"onnx": onnx, "original_input": baseline, "sdk_input": sdk_input,
                 "sdk_onnx_reference": sdk_ref, "top_output": top_output,
                 **{role: Path(environment["tools"][role]) for role in
                    ("model_runner", "npz_tool", "model_transform", "model_deploy")}}
        records = {key: file_record(path) for key, path in bound.items()}
        error = numeric.NumericToleranceError(
            "TOP 坐标绝对误差超过输入像素尺度预算：max_abs_error=0.00381469726562, "
            "budget=0.00244140625, input_extent=640",
            stage="TOP_MLIR_SUPPLEMENTAL_SAMPLE", sample_id="bright",
            output_name="output_Concat", metric="coordinate_max_abs_error",
            details={"max_abs_error": 0.00381469726562, "budget": 0.00244140625,
                     "input_extent": 640, "p99_abs_error": 0.001,
                     "thresholds_checked": False, "nms_checked": False},
        )
        error.input_record = file_record(sample_in)
        error.output_record = file_record(sample_out)
        error.top_verification_context = {
            "identity": {**records, **mlir_identity, "report": file_record(report)},
            "contract": {"input_name": "images", "output_name": "output", "labels": labels,
                         "input_shape": list(shape)},
            "failed_tensor": "score_Sigmoid", "sdk_version": environment["version"],
        }
        raise error

    monkeypatch.setattr(worker, "run_cmd", run)
    monkeypatch.setattr(worker, "verify_sophon_top_failure", fake_verify)
    work1 = tmp_path / "first"
    work1.mkdir()
    with pytest.raises(ConversionError) as first:
        worker.build_sophon(
            source, work1, {}, params, None, tmp_path / "convert.log",
            verified_toolchain=environment, verified_detect_labels=["car"],
            source_identity={"job_id": "old-job"}, checkpoint_identity=checkpoint_identity,
            attempt=2,
        )
    assert first.value.code == "SOPHON_TRANSFORM_NUMERIC_FAILED"
    assert actions == ["transform"]
    exception = first.value.evidence["quality_exception"]
    assert exception["sample_id"] == "bright"
    assert exception["metric"] == "coordinate_max_abs_error"
    assert exception["details"]["max_abs_error"] == pytest.approx(0.00381469726562)
    assert exception["details"]["thresholds_checked"] is False
    assert exception["original_job_id"] == "old-job"
    assert exception["attempt"] == 2
    assert exception["checkpoint_identity_sha256"] == quality.digest(checkpoint_identity)
    continuation = quality.build_continuation(
        project_id="p1", original_job_id="old-job", attempt=2,
        failure_digest=exception["failure_digest"],
        checkpoint_sha256="c" * 64, exception=exception,
    )

    actions.clear()
    work2 = tmp_path / "second"
    work2.mkdir()
    with pytest.raises(ConversionError) as resumed:
        worker.build_sophon(
            source, work2, {}, params, None, tmp_path / "convert2.log",
            verified_toolchain=environment, verified_detect_labels=["car"],
            source_identity={"job_id": "new-job"}, checkpoint_identity=checkpoint_identity,
            attempt=3, quality_continuation=continuation,
        )
    assert resumed.value.code == quality.CONTINUATION_ERROR_CODE
    assert actions == ["transform", "deploy", "info"]
    candidate = json.loads((work2 / "sophon_candidate.json").read_text(encoding="utf-8"))
    assert candidate["official_transform_status"] == "FAILED"
    assert candidate["compiler_numeric_status"] == "QUALITY_EXCEPTION_CONFIRMED_CONTINUE"
    assert candidate["quality_exception"]["failure_digest"] == exception["failure_digest"]
    assert candidate["hardware_verified"] is False
    accepted = json.loads((work2 / "sophon_quality_exception_accepted.json").read_text(encoding="utf-8"))
    assert accepted["decision_id"] == continuation["decision_id"]
    assert accepted["validation_passed"] is False
    assert accepted["formal_activation_eligible"] is False
    assert accepted["original_message"] == exception["original_message"]
    assert not (work2 / "sophon_validation.json").exists()
    assert first.value.evidence["quality_exception"]["failure_digest"] == exception["failure_digest"]

    # A different failure/new validation cannot reuse the old confirmation.
    actions.clear()
    work3 = tmp_path / "third"
    work3.mkdir()
    wrong_environment = {**environment}
    original_run = run

    def wrong_run(argv, *args, **kwargs):
        if "--info" in argv:
            actions.append("info")
            return "bm1684x"
        return original_run(argv, *args, **kwargs)

    monkeypatch.setattr(worker, "run_cmd", wrong_run)
    with pytest.raises(ConversionError) as blocked:
        worker.build_sophon(
            source, work3, {}, params, None, tmp_path / "convert3.log",
            verified_toolchain=wrong_environment, verified_detect_labels=["car"],
            source_identity={"job_id": "new-job-3"}, checkpoint_identity=checkpoint_identity,
            attempt=4, quality_continuation=continuation,
        )
    assert blocked.value.code == "SOPHON_MODEL_CHIP_MISMATCH"
    assert actions == ["transform", "deploy", "info"]

    # Invalid/tampered confirmation is rejected before any transform/deploy.
    actions.clear()
    tampered = {**continuation, "failure_digest": "f" * 64}
    with pytest.raises(ConversionError) as rejected:
        worker.build_sophon(
            source, tmp_path / "fourth", {}, params, None, tmp_path / "convert4.log",
            verified_toolchain=environment, verified_detect_labels=["car"],
            source_identity={"job_id": "new-job-4"}, checkpoint_identity=checkpoint_identity,
            attempt=5, quality_continuation=tampered,
        )
    assert rejected.value.code == "SOPHON_QUALITY_CONTINUATION_REJECTED"
    assert actions == []
