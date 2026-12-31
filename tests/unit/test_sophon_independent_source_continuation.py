"""TOP-pass independent source ONNX comparison, TPU-missing continuation and risk flow."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pytest

import deployment_worker as worker
from platform_core.conversion import file_record
from platform_core.errors import PlatformError
from platform_core.sophon_runtime import SOPHON_RETENTION_1302


def _write_detector_onnx(path: Path, *, metadata_names=None):
    import onnx
    from onnx import TensorProto, helper

    boxes = np.array([[[16, 20], [17, 22], [4, 5], [6, 7]]], dtype=np.float32)
    logits = np.array([[[-18.0, -12.25]]], dtype=np.float32)
    graph = helper.make_graph(
        [helper.make_node("Sigmoid", ["logits"], ["score"]),
         helper.make_node("Concat", ["boxes", "score"], ["output"], axis=1)],
        "independent-source-detect",
        [helper.make_tensor_value_info("images", TensorProto.FLOAT, [1, 3, 32, 32])],
        [helper.make_tensor_value_info("output", TensorProto.FLOAT, [1, 5, 2])],
        [helper.make_tensor("boxes", TensorProto.FLOAT, [1, 4, 2], boxes.flatten().tolist()),
         helper.make_tensor("logits", TensorProto.FLOAT, [1, 1, 2], logits.flatten().tolist())],
    )
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 12)], ir_version=7)
    if metadata_names is not None:
        model.metadata_props.add(key="names", value=json.dumps(metadata_names))
    onnx.save(model, str(path))
    scores = 1 / (1 + np.exp(-logits))
    return np.concatenate([boxes, scores], axis=1).astype(np.float32)


def _flow_fixture(tmp_path: Path, *, delta: float = 0.25, tpu_mode: str = "aliases",
                  action_log: list | None = None):
    out = tmp_path / "task"
    out.mkdir(parents=True)
    onnx = out / "fixture.onnx"
    expected = _write_detector_onnx(onnx, metadata_names=["car"])
    observed = expected.copy()
    if delta:
        observed[0, 0, 0] = np.float32(float(observed[0, 0, 0]) + delta)
    simulated = observed if delta else expected
    actions = action_log if action_log is not None else []
    compares = []
    log = out / "convert.log"

    def arg(argv, flag):
        return Path(argv[argv.index(flag) + 1])

    def run(argv, *a, **kw):
        if "--model_def" in argv:
            actions.append("transform")
            arg(argv, "--mlir").write_text('module.weight_file = "fixture_top_weights.npz"',
                                           encoding="utf-8")
            np.savez(out / "fixture_top_weights.npz", weights=np.ones(1, dtype=np.float32))
            np.savez(arg(argv, "--test_result"), output=expected)
            return ""
        if "--quantize" in argv:
            actions.append("deploy")
            arg(argv, "--model").write_bytes(b"legal-bmodel-fixture")
            tpu = out / "fixture_bm1688_f16_tpu_outputs.npz"
            if tpu_mode in {"aliases", "tamper_bmodel"}:
                np.savez(tpu, output_Concat=expected, output_Concat_f32=expected + 0.25)
            elif tpu_mode == "corrupt":
                tpu.write_bytes(b"corrupt-not-an-npz")
            elif tpu_mode == "missing":
                tpu.unlink(missing_ok=True)
            elif tpu_mode == "directory":
                tpu.mkdir()
            elif tpu_mode == "tamper_input":
                np.savez(tpu, output_Concat=expected)
                (out / "sophon_synthetic_input_v1.npz").write_bytes(b"changed-input")
            else:
                np.savez(tpu, output_Concat=expected)
            return ""
        if "--info" in argv:
            return "bm1688"
        if "--help" in argv:
            return "--input --model --output"
        if "--save" in argv:
            compares.append(list(argv))
            raise AssertionError("TPU-mapping-dependent comparison must not execute")
        if "--output" in argv and str(arg(argv, "--model")).endswith(".bmodel"):
            actions.append("simulate")
            np.savez(arg(argv, "--output"), output_Concat=simulated)
            if tpu_mode == "tamper_bmodel":
                arg(argv, "--model").write_bytes(b"changed-bmodel")
            return ""
        return ""

    env = {"version": "v1.30.2-20260831",
           "tools": {"model_transform": "transform", "model_deploy": "deploy",
                     "model_tool": "model_tool", "model_runner": "runner", "npz_tool": "npz_tool"},
           "python_path": "python", "reference_supported": True,
           "offline_reference_available": True, "numeric_compare_verified": True,
           "separate_bmodel_simulation": True,
           "artifact_retention": {"supported": True, **SOPHON_RETENTION_1302}}
    params = {"chip": "bm1688", "input_height": 32, "input_width": 32, "precision": "fp16"}
    source_sha = hashlib.sha256(onnx.read_bytes()).hexdigest()
    return {
        "out": out, "onnx": onnx, "log": log, "env": env, "params": params,
        "run": run, "actions": actions, "compares": compares, "expected": expected,
        "observed": observed, "source_sha": source_sha,
        "source_identity": {"job_id": "job-flow", "project_id": "p1",
                            "algorithm_id": "algo", "version_id": "version",
                            "source_sha256": source_sha},
        "checkpoint_identity": {"project_id": "p1", "source_sha256": source_sha},
    }


def _build(fixture, *, labels=("car",), source_identity=None, checkpoint_identity=None,
           label_evidence_missing=()):
    return worker.build_sophon(
        fixture["onnx"], fixture["out"], {}, fixture["params"], None, fixture["log"],
        verified_toolchain=fixture["env"], verified_detect_labels=labels,
        source_identity=source_identity or fixture["source_identity"],
        checkpoint_identity=checkpoint_identity or fixture["checkpoint_identity"],
        attempt=1, label_evidence_missing=label_evidence_missing,
    )


def test_top_pass_without_supplemental_runs_independent_source_comparison(tmp_path, monkeypatch):
    fixture = _flow_fixture(tmp_path, delta=0.25, tpu_mode="aliases")
    monkeypatch.setattr(worker, "run_cmd", fixture["run"])
    with pytest.raises(worker.ConversionError) as raised:
        _build(fixture)
    assert raised.value.code == "SOPHON_OUTPUT_BINDING_FAILED"
    assert "独立源 ONNX 对照已执行并记录数值差异" in str(raised.value)
    assert fixture["actions"] == ["transform", "deploy", "simulate"]
    assert fixture["compares"] == []
    assert not (fixture["out"] / "sophon_top_supplemental.json").exists()
    evidence = json.loads(
        (fixture["out"] / "sophon_fp16_source_comparison.json").read_text(encoding="utf-8"))
    assert evidence["protocol"] == "sophon-fp16-source-frozen-input-v1"
    assert evidence["policy"] == "sophon-fp16-detect-synthetic-v1"
    assert evidence["scope"] == "SYNTHETIC_ONLY"
    assert len(evidence["samples"]) == 1
    sample = evidence["samples"][0]
    assert sample["id"] == "rgb-gradient"
    assert sample["input"] == evidence["input"]
    assert sample["output"]["name"] == "sophon_bmodel_simulated.npz"
    assert sample["output_binding"] == {"output": "output_Concat"}
    assert sample["metrics"]["differences"]
    candidate = json.loads((fixture["out"] / "sophon_candidate.json").read_text(encoding="utf-8"))
    assert candidate["compiler_numeric_status"] == "DIAGNOSTIC_NUMERIC_DIFFERENCES_UNCONFIRMED"
    assert candidate["supplemental"] is None
    assert candidate["official_transform_status"] == "PASSED"
    assert candidate["fp16_source_comparison"]["name"] == "sophon_fp16_source_comparison.json"
    assert candidate["fp16_source_comparison"]["sha256"]
    diagnostic = raised.value.evidence["sophon_failure_diagnostic"]
    assert diagnostic["independent_source_comparison"]["status"] == "EXECUTED"
    assert diagnostic["independent_source_comparison"]["differences_recorded"] is True
    assert "sophon_top_supplemental.json" not in {
        item["check"] for item in diagnostic["not_executed"]}
    warning = json.loads(
        (fixture["out"] / "sophon_quality_warning.json").read_text(encoding="utf-8"))
    assert warning["status"] == "failed"
    assert all(item["stage"] == "FP16_SOURCE_ONNX_COMPARISON"
               for item in warning["differences"])
    assert not (fixture["out"] / "sophon_validation.json").exists()
    from platform_core.deployment.sophon_remote_diagnostic import validate_remote_failure_diagnostic
    validated = validate_remote_failure_diagnostic(
        {"id": "job-flow", "attempt": 1, "status": "failed",
         "sophon_failure_diagnostic": diagnostic,
         "sophon_quality_warning": raised.value.evidence["sophon_quality_warning"]},
        expected_job_id="job-flow")
    assert validated is not None
    assert validated["diagnostic"] == diagnostic
    assert validated["quality_warning"] is not None


def test_top_pass_independent_comparison_without_differences_still_blocks_unconfirmed(tmp_path, monkeypatch):
    fixture = _flow_fixture(tmp_path, delta=0.0, tpu_mode="aliases")
    monkeypatch.setattr(worker, "run_cmd", fixture["run"])
    with pytest.raises(worker.ConversionError) as raised:
        _build(fixture)
    assert raised.value.code == "SOPHON_OUTPUT_BINDING_FAILED"
    assert "未记录数值差异" in str(raised.value)
    assert fixture["actions"] == ["transform", "deploy", "simulate"]
    diagnostic = raised.value.evidence["sophon_failure_diagnostic"]
    assert diagnostic["independent_source_comparison"]["status"] == "EXECUTED"
    assert diagnostic["independent_source_comparison"]["differences_recorded"] is False
    candidate = json.loads((fixture["out"] / "sophon_candidate.json").read_text(encoding="utf-8"))
    assert candidate["compiler_numeric_status"] == "DIAGNOSTIC_OUTPUT_BINDING_UNCONFIRMED"
    assert candidate.get("terminal_status") is None
    assert not (fixture["out"] / "sophon_validation.json").exists()


@pytest.mark.parametrize("tpu_mode,code", [
    ("corrupt", "SOPHON_OUTPUT_STRUCTURE_FAILED"),
    ("directory", "SOPHON_OUTPUT_STRUCTURE_FAILED"),
    ("missing", "SOPHON_TPU_REFERENCE_MISSING"),
])
def test_corrupt_path_or_missing_tpu_reference_blocks_without_trusted_labels(
        tmp_path, monkeypatch, tpu_mode, code):
    fixture = _flow_fixture(tmp_path, delta=0.25, tpu_mode=tpu_mode)
    monkeypatch.setattr(worker, "run_cmd", fixture["run"])
    with pytest.raises(worker.ConversionError) as raised:
        _build(fixture, labels=())
    assert raised.value.code == code
    assert fixture["actions"] == ["transform", "deploy"]
    assert fixture["compares"] == []
    assert not (fixture["out"] / "sophon_validation.json").exists()


@pytest.mark.parametrize("tpu_mode,code,actions", [
    ("tamper_input", "SOPHON_NUMERIC_EVIDENCE_FAILED", ["transform", "deploy"]),
    ("tamper_bmodel", "SOPHON_NUMERIC_EVIDENCE_FAILED", ["transform", "deploy", "simulate"]),
])
def test_changed_input_or_bmodel_identity_blocks_before_independent_verdict(
        tmp_path, monkeypatch, tpu_mode, code, actions):
    fixture = _flow_fixture(tmp_path, delta=0.25, tpu_mode=tpu_mode)
    monkeypatch.setattr(worker, "run_cmd", fixture["run"])
    with pytest.raises(worker.ConversionError) as raised:
        _build(fixture)
    assert raised.value.code == code
    assert fixture["actions"] == actions
    assert not (fixture["out"] / "sophon_validation.json").exists()


def test_rgb_gradient_reuse_checks_output_identity_and_resimulates_only_in_conversion(
        tmp_path, monkeypatch):
    fixture = _flow_fixture(tmp_path, delta=0.25, tpu_mode="aliases")
    original_record = worker.file_record
    target = fixture["out"] / "sophon_bmodel_simulated.npz"
    target_calls = []

    def patched(path, *args, **kwargs):
        record = original_record(path, *args, **kwargs)
        if Path(path) == target:
            target_calls.append(record["sha256"])
            if len(target_calls) == 2:
                return {**record, "sha256": "0" * 64}
        return record

    monkeypatch.setattr(worker, "file_record", patched)
    monkeypatch.setattr(worker, "run_cmd", fixture["run"])
    with pytest.raises(worker.ConversionError) as raised:
        _build(fixture)
    assert raised.value.code == "SOPHON_OUTPUT_BINDING_FAILED"
    assert fixture["actions"] == ["transform", "deploy", "simulate", "simulate"]
    evidence = json.loads(
        (fixture["out"] / "sophon_fp16_source_comparison.json").read_text(encoding="utf-8"))
    assert evidence["samples"][0]["output"]["name"] == "sophon_fp16_rgb-gradient.npz"
    assert len(target_calls) >= 2


def test_missing_tpu_reference_continues_independent_verification_with_verified_labels(tmp_path, monkeypatch):
    fixture = _flow_fixture(tmp_path, delta=0.0, tpu_mode="missing")
    monkeypatch.setattr(worker, "run_cmd", fixture["run"])
    model = _build(fixture)
    assert model.is_file()
    assert fixture["actions"] == ["transform", "deploy", "simulate"]
    assert fixture["compares"] == []
    assert not (fixture["out"] / "sophon_top_supplemental.json").exists()
    evidence = json.loads(
        (fixture["out"] / "sophon_fp16_source_comparison.json").read_text(encoding="utf-8"))
    assert evidence["protocol"] == "sophon-fp16-source-frozen-input-v1"
    assert evidence["samples"][0]["metrics"]["status"] == "passed"
    receipt = json.loads((fixture["out"] / "sophon_validation.json").read_text(encoding="utf-8"))
    assert receipt["compiler_numeric_status"] == "passed_independent_source_comparison"
    assert receipt["hardware_verified"] is False
    assert receipt["split_simulation"]["tpu_reference"] is None
    assert receipt["split_simulation"]["simulation_output"]["sha256"]
    assert {item["check"] for item in receipt["split_simulation"]["not_executed"]} >= {
        "tpu_ir_reference", "compare_sophon_outputs", "compare_sophon_simulation_vs_tpu_npz"}
    assert not (fixture["out"] / "sophon_candidate.json").exists()


def test_missing_tpu_reference_with_independent_numeric_differences_records_candidate_only(tmp_path, monkeypatch):
    fixture = _flow_fixture(tmp_path, delta=0.25, tpu_mode="missing")
    monkeypatch.setattr(worker, "run_cmd", fixture["run"])
    model = _build(fixture)
    assert model.is_file()
    assert fixture["actions"] == ["transform", "deploy", "simulate"]
    candidate = json.loads((fixture["out"] / "sophon_candidate.json").read_text(encoding="utf-8"))
    assert candidate["schema"] == "sophon-candidate-result-v1"
    assert candidate["terminal_status"] == "candidate_ready"
    assert candidate["official_transform_status"] == "PASSED"
    assert candidate["supplemental"] is None
    assert candidate["tpu_reference"] is None
    assert any("tpu_ir_reference" in item or "compare_sophon_outputs" in item
               for item in candidate["unfinished_verifications"])
    assert not (fixture["out"] / "sophon_validation.json").exists()


def test_direct_onnx_label_evidence_requires_authoritative_binding_metadata_and_layout(tmp_path):
    onnx = tmp_path / "direct.onnx"
    _write_detector_onnx(onnx, metadata_names=["car"])
    source_sha = hashlib.sha256(onnx.read_bytes()).hexdigest()
    labels = ["car"]
    schema = [{"class_id": 0, "code": "car"}]
    binding = {
        "status": "verified", "source_sha256": source_sha, "class_ids": [0],
        "class_count": 1, "algorithm_id": "algo", "version_id": "version",
        "mapping_sha256": hashlib.sha256(json.dumps(
            labels, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest(),
        "schema_sha256": hashlib.sha256(json.dumps(
            schema, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
    }
    trace = {"algorithm_id": "algo", "version_id": "version", "sha256": source_sha,
             "label_codes": labels, "label_schema": schema, "label_binding": binding,
             "output_contract": {"layout": "yolo"}}
    recheck = {"status": "matched", "recorded_sha256": source_sha, "computed_sha256": source_sha}
    meta = {"algorithm_id": "algo", "version_id": "version"}
    resolved, missing = worker.verify_sophon_direct_onnx_label_evidence(
        trace, source=onnx, computed_source_sha=source_sha,
        source_sha_recheck=recheck, onnx=onnx, source_meta=meta)
    assert resolved == ["car"] and missing == []

    for mutation, expected_missing in (
        ("binding", "binding"),
        ("metadata", "names"),
        ("layout", "output_contract"),
        ("sha", "SHA256"),
    ):
        changed_trace = json.loads(json.dumps(trace))
        changed_recheck = dict(recheck)
        changed_onnx = onnx
        if mutation == "binding":
            changed_trace["label_binding"]["status"] = "unverified"
        elif mutation == "metadata":
            changed_onnx = tmp_path / "direct-no-metadata.onnx"
            _write_detector_onnx(changed_onnx, metadata_names=None)
            # Keep the SHA consistent so only metadata evidence is missing.
            changed_sha = hashlib.sha256(changed_onnx.read_bytes()).hexdigest()
            changed_trace["sha256"] = changed_sha
            changed_trace["label_binding"]["source_sha256"] = changed_sha
            changed_recheck["recorded_sha256"] = changed_sha
            changed_recheck["computed_sha256"] = changed_sha
        elif mutation == "layout":
            changed_trace["output_contract"] = {}
        elif mutation == "sha":
            changed_recheck["status"] = "unavailable"
        labels_out, missing_out = worker.verify_sophon_direct_onnx_label_evidence(
            changed_trace, source=onnx, computed_source_sha=source_sha,
            source_sha_recheck=changed_recheck, onnx=changed_onnx, source_meta=meta)
        assert labels_out == []
        assert any(expected_missing in item for item in missing_out), (mutation, missing_out)


def test_compare_all_preserves_intermediate_tensors_when_final_keys_differ(tmp_path):
    from platform_core.conversion import file_record
    from platform_core.deployment import sophon_numeric as numeric

    source = tmp_path / "multi.onnx"
    results = _write_detector_onnx(source)
    # Rename source output contract to check source-output pairing.
    contract = numeric.source_output_contract(source)
    assert list(contract) == ["output"]
    left, right = tmp_path / "left.npz", tmp_path / "right.npz"
    np.savez(left, output_Concat=results, output_Concat_f32=results + 0.25,
             hidden_a=np.ones((1, 2), dtype=np.float32))
    np.savez(right, output=results, hidden_a=np.ones((1, 2), dtype=np.float32))
    calls = []

    def command(role, *args, stage):
        assert role == "npz_tool"
        save = Path(args[args.index("--save") + 1])
        left_view = np.load(args[1])
        right_view = np.load(args[2])
        common = sorted(set(left_view.files) & set(right_view.files))
        assert "hidden_a" in common and "output" in common
        save.write_text("name, op, quant, pass, sim_cos, sim_euc, sqnr\n" + "".join(
            f"{key}, -, -, True, 1, 1, 133\n" for key in common), encoding="utf-8")
        calls.append(args)

    mapping_left = {
        "schema": numeric.OUTPUT_MAPPING_SCHEMA, "source": "compiler-left",
        "outputs": {"output": {"physical_id": "p0", "final": "output_Concat_f32",
                               "representations": [
                                   {"name": "output_Concat", "role": "quantized"},
                                   {"name": "output_Concat_f32", "role": "dequantized"}]}},
    }
    record, mapping = numeric.compare_sophon_outputs(
        source, left, right, command=command, required_outputs=["output"],
        tolerance="0.99,0.90", stage="compare-all-fixture",
        allow_additional_left=True, allow_additional_right=True,
        compiler_mapping_left=mapping_left, return_mapping=True)
    assert record["sha256"] and len(calls) == 1
    assert mapping["normalized_view"] is True
    assert mapping["left"]["archive"] == file_record(left)
    assert mapping["right"]["archive"] == file_record(right)
    assert mapping["left"]["outputs"] == {"output": "output_Concat_f32"}
    assert mapping["right"]["outputs"] == {"output": "output"}
    assert mapping["left"]["bindings"]["output"]["selection"] == "compiler_mapping"
    assert mapping["right"]["bindings"]["output"]["selection"] == "exact_name"
    assert mapping["pairing"][0]["left_output"] == "output_Concat_f32"
    assert mapping["pairing"][0]["right_output"] == "output"
    assert mapping["pairing"][0]["report_output"] == "output"


def test_compare_all_difference_evidence_keeps_original_names_and_archives(tmp_path):
    from platform_core.conversion import file_record
    from platform_core.deployment import sophon_numeric as numeric

    source = tmp_path / "multi.onnx"
    results = _write_detector_onnx(source)
    left, right = tmp_path / "left.npz", tmp_path / "right.npz"
    np.savez(left, output_Concat_f32=results + 0.25)
    np.savez(right, output=results)
    differences = []

    def command(role, *args, stage):
        save = Path(args[args.index("--save") + 1])
        save.write_text("name, op, quant, pass, sim_cos, sim_euc, sqnr\n"
                        "output, -, -, False, 0.98, 0.90, 18\n", encoding="utf-8")

    record, mapping = numeric.compare_sophon_outputs(
        source, left, right, command=command, required_outputs=["output"],
        tolerance="0.99,0.90", stage="compare-all-failure", return_mapping=True,
        differences=differences)
    assert record["sha256"]
    assert len(differences) == 1
    difference = differences[0]
    assert difference["output_name"] == "output"
    assert difference["details"]["left_output_name"] == "output_Concat_f32"
    assert difference["details"]["right_output_name"] == "output"
    assert difference["details"]["source_output_name"] == "output"
    assert difference["details"]["left_selection"] == "sdk_alias"
    assert mapping["left"]["archive"] == file_record(left)
    assert mapping["right"]["archive"] == file_record(right)


def _full_risk_fixture(tmp_path, monkeypatch):
    project = tmp_path / "projects" / "p1"
    job_id = "flow-risk-job"
    job_dir = project / "deployment" / "jobs" / job_id
    work = job_dir / "work"
    source_dir = job_dir / "source"
    work.mkdir(parents=True)
    source_dir.mkdir(parents=True)
    source = source_dir / "model.onnx"
    expected = _write_detector_onnx(source, metadata_names=["car"])
    source_sha = hashlib.sha256(source.read_bytes()).hexdigest()
    onnx = work / "model.onnx"
    onnx.write_bytes(source.read_bytes())
    labels = ["car"]
    schema = [{"class_id": 0, "code": "car"}]
    binding = {
        "status": "verified", "source_sha256": source_sha, "class_ids": [0],
        "class_count": 1, "algorithm_id": "algo", "version_id": "version",
        "mapping_sha256": hashlib.sha256(json.dumps(
            labels, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest(),
        "schema_sha256": hashlib.sha256(json.dumps(
            schema, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
    }
    source_trace = {
        "algorithm_id": "algo", "version_id": "version", "sha256": source_sha,
        "label_codes": labels, "label_schema": schema, "label_binding": binding,
        "output_contract": {"layout": "yolo"},
    }
    observed = expected.copy()
    observed[0, 0, 0] = np.float32(float(observed[0, 0, 0]) + 0.25)
    actions = []
    compares = []
    log = work / "convert.log"

    def arg(argv, flag):
        return Path(argv[argv.index(flag) + 1])

    def run(argv, *a, **kw):
        if "--model_def" in argv:
            actions.append("transform")
            arg(argv, "--mlir").write_text('module.weight_file = "model_top_weights.npz"',
                                           encoding="utf-8")
            np.savez(work / "model_top_weights.npz", weights=np.ones(1, dtype=np.float32))
            np.savez(arg(argv, "--test_result"), output=expected)
            return ""
        if "--quantize" in argv:
            actions.append("deploy")
            arg(argv, "--model").write_bytes(b"risk-flow-bmodel")
            np.savez(work / "model_bm1688_f16_tpu_outputs.npz",
                     output_Concat=expected, output_Concat_f32=expected + 0.25)
            return ""
        if "--info" in argv:
            return "bm1688"
        if "--help" in argv:
            return "--input --model --output"
        if "--save" in argv:
            compares.append(list(argv))
            raise AssertionError("TPU-dependent comparison must not execute")
        if "--output" in argv and str(arg(argv, "--model")).endswith(".bmodel"):
            actions.append("simulate")
            np.savez(arg(argv, "--output"), output_Concat=observed)
            return ""
        return ""

    env = {"version": "v1.30.2-20260831",
           "tools": {"model_transform": "transform", "model_deploy": "deploy",
                     "model_tool": "model_tool", "model_runner": "runner", "npz_tool": "npz_tool"},
           "python_path": "python", "reference_supported": True,
           "offline_reference_available": True, "numeric_compare_verified": True,
           "separate_bmodel_simulation": True,
           "artifact_retention": {"supported": True, **SOPHON_RETENTION_1302}}
    params = {"chip": "bm1688", "input_height": 32, "input_width": 32, "precision": "fp16"}
    checkpoint_identity = {"project_id": "p1", "source_sha256": source_sha}
    source_identity = {"job_id": job_id, "project_id": "p1", "algorithm_id": "algo",
                       "version_id": "version", "source_sha256": source_sha}
    monkeypatch.setattr(worker, "run_cmd", run)
    with pytest.raises(worker.ConversionError) as raised:
        worker.build_sophon(
            onnx, work, {}, params, None, log, verified_toolchain=env,
            verified_detect_labels=labels, source_identity=source_identity,
            checkpoint_identity=checkpoint_identity, attempt=1)
    assert raised.value.code == "SOPHON_OUTPUT_BINDING_FAILED"
    assert actions == ["transform", "deploy", "simulate"]
    assert compares == []
    diagnostic = raised.value.evidence["sophon_failure_diagnostic"]
    warning = raised.value.evidence["sophon_quality_warning"]
    assert diagnostic["independent_source_comparison"]["status"] == "EXECUTED"
    assert not (work / "sophon_top_supplemental.json").exists()
    (work / "sophon_onnx_checkpoint.json").write_text(json.dumps({
        "schema": 1, "job_id": job_id, "attempt": 1,
        "onnx": file_record(onnx),
        "identity": {"project_id": "p1", "source_id": "version::algo::version",
                     "source_sha256": source_sha},
    }, ensure_ascii=False), encoding="utf-8")
    (project / "algorithms.json").write_text(json.dumps([{
        "id": "algo", "name": "Algo", "versions": [{
            "id": "version", "version_name": "v1", "label_codes": ["car"],
            "status": "done", "training_status": "SUCCEEDED",
        }],
    }], ensure_ascii=False), encoding="utf-8")
    job = {
        "id": job_id, "project_id": "p1", "target": "sophon", "status": "failed",
        "error_code": "SOPHON_OUTPUT_BINDING_FAILED", "error": "binding failed",
        "source_id": "version::algo::version", "source_path": str(source),
        "source_trace": source_trace, "params": params, "requested_params": dict(params),
        "sophon_failure_diagnostic": diagnostic, "sophon_quality_warning": warning,
        "finished_at": "2026-12-31T10:00:00Z",
    }
    (job_dir / "job.json").write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
    return {"root": tmp_path, "job_dir": job_dir, "job": job, "source_sha": source_sha,
            "actions": actions}


class _FakePublish:
    def __init__(self):
        self.calls = []

    def send_risk_confirmed_artifact(self, **kwargs):
        self.calls.append(dict(kwargs))
        return {"ok": True, "status": "SYNCED", "artifact_id": kwargs["artifact_id"],
                "external_weight_id": "weight-flow", "external_algo_version_id": "ev-flow"}


def test_top_pass_alias_competition_end_to_end_risk_confirmation_archives_and_sends_one_weight(
        tmp_path, monkeypatch):
    from platform_core.deployment import sophon_risk_continuation as risk

    fixture = _full_risk_fixture(tmp_path, monkeypatch)
    publish = _FakePublish()
    projection = risk.confirm(
        fixture["job_dir"], fixture["job"], project_id="p1", expected_attempt=1,
        actor_id="owner", data_dir=fixture["root"],
        publish_service_factory=lambda: publish,
        business_file_url=lambda pid, kind, identifier: f"/api/projects/{pid}/files/{kind}/{identifier}",
    )
    assert projection["schema"] == "sophon-risk-continuation-v1"
    assert projection["status"] == "send_sent"
    assert projection["archive"]["status"] == "archived"
    assert projection["registration"]["status"] == "registered"
    assert projection["download"]["status"] == "available"
    assert projection["send"]["status"] == "sent"
    artifact_id = projection["registration"]["artifact_id"]
    assert projection["download"]["url"].endswith(f"artifacts/{artifact_id}/model_bm1688_fp16.bmodel")
    assert len(publish.calls) == 1
    assert publish.calls[0]["artifact_id"] == artifact_id
    assert len(list((fixture["root"] / "projects" / "p1" / "deployment" / "jobs").iterdir())) == 1
    assert fixture["actions"] == ["transform", "deploy", "simulate"]
    archive = fixture["job_dir"] / "artifacts"
    for name in ("model_bm1688_fp16.bmodel", "model.onnx", "manifest.json",
                 "sophon_fp16_source_comparison.json", "sophon_quality_warning.json",
                 "sophon_candidate.json"):
        assert (archive / name).is_file(), name
    assert not (archive / "sophon_top_supplemental.json").exists()
    manifest = json.loads((archive / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["execution_evidence"]["tpu_ir_mapping"] == "UNCONFIRMED"
    assert manifest["risk_confirmation"]["risk"]["tpu_ir_mapping"] == "UNCONFIRMED"
    repeated = risk.confirm(
        fixture["job_dir"], fixture["job"], project_id="p1", expected_attempt=1,
        actor_id="owner", data_dir=fixture["root"],
        publish_service_factory=lambda: publish,
        business_file_url=lambda pid, kind, identifier: f"/api/projects/{pid}/files/{kind}/{identifier}",
    )
    assert repeated["confirmation"]["confirmation_id"] == projection["confirmation"]["confirmation_id"]
    assert repeated["registration"]["artifact_id"] == artifact_id
    assert len(publish.calls) == 1


def test_no_supplemental_risk_candidate_rejects_wrong_attempt(tmp_path, monkeypatch):
    from platform_core.deployment import sophon_risk_continuation as risk

    fixture = _full_risk_fixture(tmp_path, monkeypatch)
    with pytest.raises(PlatformError) as rejected:
        risk.confirm(
            fixture["job_dir"], fixture["job"], project_id="p1", expected_attempt=2,
            actor_id="owner", data_dir=fixture["root"],
            publish_service_factory=_FakePublish,
        )
    assert rejected.value.code == "SOPHON_RISK_CONFIRMATION_INELIGIBLE"
    assert not (fixture["job_dir"] / "artifacts" / "manifest.json").exists()
    assert not (fixture["job_dir"] / "sophon_risk_confirmation.json").exists()


def test_risk_confirmation_rejects_no_supplemental_candidate_without_frozen_input_identity(
        tmp_path, monkeypatch):
    from platform_core.deployment import sophon_risk_continuation as risk

    fixture = _full_risk_fixture(tmp_path, monkeypatch)
    work = fixture["job_dir"] / "work"
    fp16_path = work / "sophon_fp16_source_comparison.json"
    fp16 = json.loads(fp16_path.read_text(encoding="utf-8"))
    fp16.pop("input")
    fp16_path.write_text(json.dumps(fp16, ensure_ascii=False), encoding="utf-8")
    candidate_path = work / "sophon_candidate.json"
    candidate = json.loads(candidate_path.read_text(encoding="utf-8"))
    candidate["fp16_source_comparison"] = file_record(fp16_path)
    candidate_path.write_text(json.dumps(candidate, ensure_ascii=False), encoding="utf-8")
    job = json.loads((fixture["job_dir"] / "job.json").read_text(encoding="utf-8"))
    diagnostic = job["sophon_failure_diagnostic"]
    diagnostic["independent_source_comparison"]["evidence"] = file_record(fp16_path)
    job["sophon_failure_diagnostic"] = diagnostic
    (fixture["job_dir"] / "job.json").write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(PlatformError) as rejected:
        risk.confirm(
            fixture["job_dir"], job, project_id="p1", expected_attempt=1,
            actor_id="owner", data_dir=fixture["root"],
            publish_service_factory=_FakePublish,
        )
    assert rejected.value.code == "SOPHON_RISK_CONFIRMATION_INELIGIBLE"
    assert not (fixture["job_dir"] / "artifacts" / "manifest.json").exists()
