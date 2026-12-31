"""Continuation contract when TPU IR alias candidates lack trusted mapping evidence."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

import deployment_worker as worker
from platform_core.sophon_runtime import SOPHON_RETENTION_1302


def _fixture(tmp_path, *, tpu_mode="equal", with_supplemental=False):
    out = tmp_path / "task"
    out.mkdir(parents=True)
    onnx = out / "fixture.onnx"
    import onnx as onnx_model
    from onnx import TensorProto, helper

    graph = helper.make_graph(
        [helper.make_node("Identity", ["images"], ["output"])], "binding-continuation",
        [helper.make_tensor_value_info("images", TensorProto.FLOAT, [1, 3, 32, 32])],
        [helper.make_tensor_value_info("output", TensorProto.FLOAT, [1, 3, 32, 32])],
    )
    onnx_model.save(helper.make_model(
        graph, opset_imports=[helper.make_opsetid("", 12)], ir_version=7), str(onnx))
    expected = (np.arange(3 * 32 * 32, dtype=np.float32).reshape(1, 3, 32, 32) % 16) / 15
    actions = []
    compares = []
    fp16_calls = []
    observed_timeouts = []
    log = out / "convert.log"

    def arg(argv, flag):
        return Path(argv[argv.index(flag) + 1])

    def run(argv, *a, **kw):
        observed_timeouts.append(kw.get("timeout"))
        if "--model_def" in argv:
            actions.append("transform")
            arg(argv, "--mlir").write_text('module.weight_file = "fixture_top_weights.npz"',
                                           encoding="utf-8")
            np.savez(out / "fixture_top_weights.npz", weights=np.ones(1, dtype=np.float32))
            np.savez(arg(argv, "--test_result"), output=expected)
            if with_supplemental:
                raise worker.ConversionCommandFailed("transform compare failed", 1,
                                                     "npz compare failed (fixture)")
            return ""
        if "--quantize" in argv:
            actions.append("deploy")
            arg(argv, "--model").write_bytes(b"legal-bmodel-fixture")
            tpu = out / "fixture_bm1688_f16_tpu_outputs.npz"
            if tpu_mode == "missing":
                np.savez(tpu, unmatched=expected)
            elif tpu_mode == "different":
                np.savez(tpu, output_Concat=expected, output_Concat_f32=expected + 0.25)
            else:
                np.savez(tpu, output_Concat=expected, output_Concat_f32=expected)
            return ""
        if "--info" in argv:
            return "bm1688"
        if "--help" in argv:
            return "--input --model --output"
        if "--save" in argv:
            compares.append(list(argv))
            raise AssertionError("comparison dependent on unconfirmed TPU mapping must not execute")
        if "--output" in argv and str(arg(argv, "--model")).endswith(".bmodel"):
            actions.append("simulate")
            np.savez(arg(argv, "--output"), output=expected)
            return ""
        return ""

    monkeypatch_holder = {}
    env = {"version": "v1.30.2-20260831",
           "tools": {"model_transform": "transform", "model_deploy": "deploy",
                     "model_tool": "model_tool", "model_runner": "runner", "npz_tool": "npz_tool"},
           "python_path": "python", "reference_supported": True,
           "offline_reference_available": True, "numeric_compare_verified": True,
           "separate_bmodel_simulation": True,
           "artifact_retention": {"supported": True, **SOPHON_RETENTION_1302}}
    params = {"chip": "bm1688", "input_height": 32, "input_width": 32, "precision": "fp16",
              "timeout": 1}
    return {
        "out": out, "onnx": onnx, "log": log, "env": env, "params": params,
        "run": run, "actions": actions, "compares": compares, "fp16_calls": fp16_calls,
        "observed_timeouts": observed_timeouts,
        "expected": expected, "monkey": monkeypatch_holder,
    }


def test_alias_competition_without_trusted_mapping_continues_only_independent_checks(tmp_path, monkeypatch):
    for tpu_mode in ("equal", "different"):
        fixture = _fixture(tmp_path / tpu_mode, tpu_mode=tpu_mode)
        monkeypatch.setattr(worker, "run_cmd", fixture["run"])
        with pytest.raises(worker.ConversionError) as raised:
            worker.build_sophon(
                fixture["onnx"], fixture["out"], {}, fixture["params"], None, fixture["log"],
                verified_toolchain=fixture["env"], checkpoint_identity={"fixture": "binding"},
                attempt=3)
        assert raised.value.code == "SOPHON_OUTPUT_BINDING_FAILED"
        assert "不得按形状、类型、数值接近或命名顺序选键" in raised.value.solution
        # model_deploy definitely ran with the audited split flags; the independent
        # BModel simulator ran; the comparisons depending on the ambiguous TPU NPZ did not.
        assert fixture["actions"] == ["transform", "deploy", "simulate"]
        assert fixture["compares"] == []
        # Legacy params.timeout=1 does not cap transform/deploy/simulate/
        # structure-check stages; the first 20s value is only the explicit
        # model_runner --help capability probe, all conversion stages are None.
        assert fixture["observed_timeouts"][0] == 20
        assert all(value is None for value in fixture["observed_timeouts"][1:])
        assert not (fixture["out"] / "sophon_validation.json").exists()
        candidate = json.loads((fixture["out"] / "sophon_candidate.json").read_text(encoding="utf-8"))
        assert candidate["status"] == "CANDIDATE"
        assert candidate["compiler_numeric_status"] == "NOT_VERIFIED_AGAINST_SOURCE_ONNX"
        assert candidate["formal_activation_eligible"] is False
        assert candidate.get("terminal_status") is None
        assert candidate["tpu_ir_mapping"]["status"] == "UNCONFIRMED"
        assert candidate["tpu_ir_mapping"]["cause"] == "competing_sdk_alias_candidates"
        assert set(candidate["tpu_ir_mapping"]["candidate_names"]) == {
            "output_Concat", "output_Concat_f32"}
        assert candidate["tpu_ir_mapping"]["selection"] is None
        assert candidate["tpu_ir_mapping"]["mapping_source"] == "none"
        assert "tpu_ir" not in candidate["output_mappings"]
        assert {item["check"] for item in candidate["not_executed"]} >= {
            "compare_sophon_outputs", "compare_sophon_simulation_vs_tpu_npz"}
        assert candidate["not_executed"][-1]["executed"] is False
        diagnostic = raised.value.evidence["sophon_failure_diagnostic"]
        assert diagnostic["schema"] == "sophon-failure-diagnostic-v1"
        assert diagnostic["sdk"]["version"] == "v1.30.2-20260831"
        assert diagnostic["compile"]["model_deploy"]["exit_code"] == 0
        assert diagnostic["bmodel_structure"]["status"] == "passed"
        assert diagnostic["tpu_ir_mapping"]["status"] == "UNCONFIRMED"
        assert diagnostic["independent_source_comparison"]["status"] == "NOT_EXECUTED"
        assert {item["check"] for item in diagnostic["not_executed"]} == {
            "final_output_mapping", "compare_sophon_outputs", "compare_sophon_simulation_vs_tpu_npz"}
        log = fixture["log"].read_text(encoding="utf-8")
        assert '"skip_validation": true' in log and '"exit_code": 0' in log
        assert "TPU IR 输出归属未确认" in log
        assert "算能输出归属诊断：" in log
        assert "output_Concat_f32" in log and '"status":"UNCONFIRMED"' in log
        assert "model_runner" in log or "simulate" in str(fixture["actions"])


def test_missing_expected_output_remains_hard_error_without_simulator_continuation(tmp_path, monkeypatch):
    fixture = _fixture(tmp_path, tpu_mode="missing")
    monkeypatch.setattr(worker, "run_cmd", fixture["run"])
    with pytest.raises(worker.ConversionError) as raised:
        worker.build_sophon(
            fixture["onnx"], fixture["out"], {}, fixture["params"], None, fixture["log"],
            verified_toolchain=fixture["env"], checkpoint_identity={"fixture": "binding"}, attempt=3)
    assert raised.value.code == "SOPHON_OUTPUT_BINDING_FAILED"
    assert fixture["actions"] == ["transform", "deploy"]
    assert fixture["compares"] == []
    log = fixture["log"].read_text(encoding="utf-8")
    assert "missing_expected_output" in log or "缺失" in str(raised.value)


def test_unconfirmed_mapping_reuses_existing_fp16_source_comparison_when_conditions_hold(tmp_path, monkeypatch):
    fixture = _fixture(tmp_path, tpu_mode="equal", with_supplemental=True)
    monkeypatch.setattr(worker, "run_cmd", fixture["run"])
    supplemental = {"policy": "sophon-top-detect-v1-fixture", "numeric_differences": [],
                    "identity": {}, "contract": {}}
    monkeypatch.setattr(worker, "verify_sophon_top_failure", lambda *a, **k: supplemental)

    def fake_fp16(onnx, model, evidence, *, run_sample):
        reused = run_sample("rgb-gradient", fixture["out"] / "sophon_synthetic_input_v1.npz")
        assert Path(reused).name == "sophon_bmodel_simulated.npz"
        fixture["fp16_calls"].append(str(reused))
        return {"policy": "sophon-fp16-detect-synthetic-v1", "samples": [], "contract": {}}

    monkeypatch.setattr(worker, "verify_sophon_fp16_candidate", fake_fp16)
    with pytest.raises(worker.ConversionError) as raised:
        worker.build_sophon(
            fixture["onnx"], fixture["out"], {}, fixture["params"], None, fixture["log"],
            verified_toolchain=fixture["env"], verified_detect_labels=("car",),
            checkpoint_identity={"fixture": "binding"}, attempt=3)
    # Independent source comparison executed, but the TPU-IR-dependent checks stay
    # not executed and the terminal status is still the existing unfinished one
    # (not candidate_ready and not formal delivery).
    assert raised.value.code == "SOPHON_SUPPLEMENTAL_CANDIDATE"
    assert fixture["actions"] == ["transform", "deploy", "simulate"]
    assert len(fixture["fp16_calls"]) == 1
    assert fixture["compares"] == []
    candidate = json.loads((fixture["out"] / "sophon_candidate.json").read_text(encoding="utf-8"))
    assert candidate["compiler_numeric_status"] == "PASSED_SYNTHETIC_SOURCE_COMPARISON"
    assert candidate["fp16_source_comparison"] is not None
    assert candidate["tpu_ir_official_status"] == "NOT_EXECUTED"
    assert candidate["tpu_ir_mapping_unconfirmed"] is True
    assert candidate["formal_activation_eligible"] is False
    assert candidate.get("terminal_status") is None
    assert candidate["tpu_ir_mapping"]["selection"] is None
    assert {item["check"] for item in candidate["not_executed"]} >= {
        "compare_sophon_outputs", "compare_sophon_simulation_vs_tpu_npz"}


def _fp16_difference():
    return {
        "schema": "sophon-numeric-difference-v1", "category": "numeric_tolerance",
        "status": "failed", "metric": "coordinate_max_abs_error",
        "message": "FP16 源对照坐标绝对误差超出预算（fixture）",
        "stage": "FP16_SOURCE_ONNX_COMPARISON", "sample_id": "rgb-gradient",
        "output_name": "output_Concat", "actual": 0.5, "reference_threshold": 0.25,
        "details": {"max_abs_error": 0.5, "normalized_mae": 0.01,
                    "thresholds_checked": True, "nms_checked": True},
        "checks": {"coordinates": "failed", "thresholds": "passed", "nms": "passed"},
    }


def test_unconfirmed_mapping_with_independent_source_differences_stays_diagnostic_only(tmp_path, monkeypatch):
    from platform_core.deployment import sophon_candidate

    fixture = _fixture(tmp_path, tpu_mode="equal", with_supplemental=True)
    monkeypatch.setattr(worker, "run_cmd", fixture["run"])
    supplemental = {"policy": "sophon-top-detect-v1-fixture", "numeric_differences": [],
                    "identity": {}, "contract": {"input_shape": [1, 3, 32, 32]}}
    monkeypatch.setattr(worker, "verify_sophon_top_failure", lambda *a, **k: supplemental)

    def fake_fp16(onnx, model, evidence, *, run_sample):
        reused = run_sample("rgb-gradient", fixture["out"] / "sophon_synthetic_input_v1.npz")
        assert Path(reused).name == "sophon_bmodel_simulated.npz"
        fixture["fp16_calls"].append(str(reused))
        return {"policy": "sophon-fp16-detect-synthetic-v1", "scope": "SYNTHETIC_ONLY",
                "samples": [{"id": "rgb-gradient", "metrics": {
                    "differences": [_fp16_difference()]}}]}

    monkeypatch.setattr(worker, "verify_sophon_fp16_candidate", fake_fp16)
    source_identity = {"job_id": "job-candidate", "project_id": "p1",
                       "algorithm_id": "a1", "version_id": "v1", "source_sha256": "a" * 64}
    with pytest.raises(worker.ConversionError) as raised:
        worker.build_sophon(
            fixture["onnx"], fixture["out"], {}, fixture["params"], None, fixture["log"],
            verified_toolchain=fixture["env"], verified_detect_labels=("car",),
            source_identity=source_identity, checkpoint_identity={"fixture": "binding"}, attempt=3)
    assert raised.value.code == "SOPHON_OUTPUT_BINDING_FAILED"
    assert "禁止进入 candidate_ready 与候选下载" in str(raised.value)
    assert "项目负责人" in raised.value.solution
    diagnostic = raised.value.evidence["sophon_failure_diagnostic"]
    assert diagnostic["schema"] == "sophon-failure-diagnostic-v1"
    assert diagnostic["sdk"]["version"] == "v1.30.2-20260831"
    assert diagnostic["compile"]["status"] == "completed"
    assert diagnostic["compile"]["model_deploy"]["exit_code"] == 0
    assert diagnostic["compile"]["model_deploy"]["skip_validation"] is True
    assert diagnostic["bmodel_structure"]["status"] == "passed"
    assert diagnostic["tpu_ir_mapping"]["status"] == "UNCONFIRMED"
    assert diagnostic["tpu_ir_mapping"]["selection"] is None
    assert set(diagnostic["tpu_ir_mapping"]["candidate_names"]) == {
        "output_Concat", "output_Concat_f32"}
    assert all(row["shape"] == [1, 3, 32, 32] and row["dtype"] == "<f4"
               for row in diagnostic["tpu_ir_mapping"]["candidates"])
    assert diagnostic["independent_source_comparison"]["status"] == "EXECUTED"
    assert diagnostic["independent_source_comparison"]["differences_recorded"] is True
    assert diagnostic["independent_source_comparison"]["evidence"]["sha256"]
    assert raised.value.evidence["sophon_quality_warning"]["status"] == "failed"
    assert "算能输出归属诊断：" in fixture["log"].read_text(encoding="utf-8")
    from platform_core.deployment.sophon_remote_diagnostic import validate_remote_failure_diagnostic
    validated = validate_remote_failure_diagnostic(
        {"id": "job-candidate", "attempt": 3, "status": "failed",
         "sophon_failure_diagnostic": diagnostic,
         "sophon_quality_warning": raised.value.evidence["sophon_quality_warning"]},
        expected_job_id="job-candidate")
    assert validated is not None and validated["diagnostic"] == diagnostic
    assert validated["quality_warning"] is not None
    assert fixture["actions"] == ["transform", "deploy", "simulate"]
    assert len(fixture["fp16_calls"]) == 1
    assert fixture["compares"] == []
    # Diagnostic evidence is preserved, but it is NOT a candidate receipt and
    # has no candidate_ready terminal/download eligibility.
    assert not (fixture["out"] / "sophon_validation.json").exists()
    warning = json.loads((fixture["out"] / "sophon_quality_warning.json").read_text(encoding="utf-8"))
    assert warning["status"] == "failed" and warning["formal_activation_eligible"] is False
    assert all("FP16_SOURCE_ONNX_COMPARISON" in item.get("stage", "")
               for item in warning["differences"])
    candidate = json.loads((fixture["out"] / "sophon_candidate.json").read_text(encoding="utf-8"))
    assert candidate["schema_version"] == 1
    assert candidate["status"] == "CANDIDATE"
    assert candidate["compiler_numeric_status"] == "DIAGNOSTIC_NUMERIC_DIFFERENCES_UNCONFIRMED"
    assert candidate.get("terminal_status") is None
    assert candidate.get("schema") != sophon_candidate.CANDIDATE_RECEIPT_SCHEMA
    assert candidate["formal_activation_eligible"] is False
    assert candidate["hardware_verified"] is False
    assert candidate["fp16_source_comparison"] is not None
    assert candidate["tpu_ir_mapping"]["status"] == "UNCONFIRMED"
    assert candidate["tpu_ir_mapping"]["selection"] is None
    assert {item["check"] for item in candidate["not_executed"]} >= {
        "compare_sophon_outputs", "compare_sophon_simulation_vs_tpu_npz"}
    assert candidate["sophon_quality_warning"]["status"] == "failed"
    job = {"status": "failed", "target": "sophon",
           "error_code": "SOPHON_OUTPUT_BINDING_FAILED",
           "sophon_candidate": candidate}
    # Neither the public candidate projection nor download records accept it.
    assert sophon_candidate.public_candidate_projection(candidate) is None
    with pytest.raises(ValueError):
        sophon_candidate.candidate_download_records(fixture["out"], job)
    from platform_core.deployment.conversion_tasks import conversion_outcome
    from platform_core.task_runtime import TaskStatus
    assert conversion_outcome(job) is TaskStatus.FAILED

    # A failing/invalid independent source comparison stays a hard failure and
    # never creates a candidate_ready record.
    second = _fixture(tmp_path / "failed-independent", tpu_mode="equal", with_supplemental=True)
    monkeypatch.setattr(worker, "run_cmd", second["run"])
    monkeypatch.setattr(worker, "verify_sophon_top_failure", lambda *a, **k: supplemental)
    monkeypatch.setattr(worker, "verify_sophon_fp16_candidate",
                        lambda *a, **k: (_ for _ in ()).throw(ValueError("非有限值或身份变化")))
    with pytest.raises(worker.ConversionError) as failed:
        worker.build_sophon(
            second["onnx"], second["out"], {}, second["params"], None, second["log"],
            verified_toolchain=second["env"], verified_detect_labels=("car",),
            source_identity=source_identity, checkpoint_identity={"fixture": "binding"}, attempt=3)
    assert failed.value.code == "SOPHON_FP16_SOURCE_COMPARISON_FAILED"
    assert not (second["out"] / "sophon_candidate.json").exists()
    assert not (second["out"] / "sophon_validation.json").exists()
