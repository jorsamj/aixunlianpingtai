"""Sophon output-mapping contract fixtures (no real SDK or hardware)."""
from __future__ import annotations

import json

import numpy as np
import pytest

import deployment_worker as worker
from platform_core.conversion import file_record, sha256_file
from platform_core.deployment import sophon_numeric as numeric
from platform_core.deployment.sophon_checkpoint import (
    BMODEL_CHECKPOINT, restore_bmodel_checkpoint,
)


def _onnx(path, outputs):
    import onnx
    from onnx import TensorProto, helper

    nodes = [helper.make_node("Identity", ["images"], [name]) for name, *_ in outputs]
    graph = helper.make_graph(
        nodes, "output-mapping-fixture",
        [helper.make_tensor_value_info("images", TensorProto.FLOAT, [1, 3, 4, 4])],
        [helper.make_tensor_value_info(name, TensorProto.FLOAT, list(shape))
         for name, shape in outputs],
    )
    onnx.save(helper.make_model(
        graph, opset_imports=[helper.make_opsetid("", 12)], ir_version=7), str(path))
    return numeric.source_output_contract(path)


def _mapping(final="output0_Concat_f32"):
    return {
        "schema": numeric.OUTPUT_MAPPING_SCHEMA,
        "source": "tpu-mlir-1.30.2-fixture-compiler",
        "outputs": {
            "output0": {
                "physical_id": "tpu-physical-output-0",
                "final": final,
                "representations": [
                    {"name": "output0_Concat", "role": "quantized",
                     "shape": [1, 5, 2], "dtype": "<f4"},
                    {"name": final, "role": "dequantized",
                     "shape": [1, 5, 2], "dtype": "<f4"},
                ],
            },
        },
    }


def test_exact_name_wins_over_alias_and_unbound_alias_requires_explicit_allowance(tmp_path):
    source = tmp_path / "single.onnx"
    contract = _onnx(source, [("output0", [1, 5, 2])])
    value = np.arange(10, dtype=np.float32).reshape(1, 5, 2)
    exact = tmp_path / "exact.npz"
    np.savez(exact, output0=value)
    evidence = numeric.validate_final_output_archive(exact, contract, return_evidence=True)
    assert evidence["outputs"] == {"output0": "output0"}
    assert evidence["bindings"]["output0"]["selection"] == "exact_name"
    assert evidence["bindings"]["output0"]["representations"][0]["name"] == "output0"

    with_alias = tmp_path / "with-alias.npz"
    np.savez(with_alias, output0=value, output0_Concat=value)
    with pytest.raises(numeric.FinalOutputBindingError) as error:
        numeric.validate_final_output_archive(with_alias, contract)
    assert error.value.cause == "unexpected_outputs"
    allowed = numeric.validate_final_output_archive(with_alias, contract, allow_additional=True)
    assert allowed == {"output0": "output0"}


def test_independent_sdk_alias_binds_only_when_unique(tmp_path):
    source = tmp_path / "single.onnx"
    contract = _onnx(source, [("output0", [1, 5, 2])])
    value = np.ones((1, 5, 2), dtype=np.float32)
    alias = tmp_path / "alias.npz"
    np.savez(alias, output0_Concat=value)
    evidence = numeric.validate_final_output_archive(alias, contract, return_evidence=True)
    assert evidence["outputs"] == {"output0": "output0_Concat"}
    assert evidence["bindings"]["output0"]["selection"] == "sdk_alias"


def test_same_physical_tensor_multiple_names_rejects_value_equality_and_accepts_compiler_mapping(tmp_path):
    source = tmp_path / "single.onnx"
    contract = _onnx(source, [("output0", [1, 5, 2])])
    value = np.ones((1, 5, 2), dtype=np.float32)
    archive = tmp_path / "multi-alias.npz"
    np.savez(archive, output0_Concat=value, output0_Concat_f32=value)
    with pytest.raises(numeric.FinalOutputBindingError) as error:
        numeric.validate_final_output_archive(archive, contract, semantic_confirmed=True)
    assert error.value.cause == "competing_sdk_alias_candidates"
    assert {row["name"] for row in error.value.candidates} == {"output0_Concat", "output0_Concat_f32"}
    assert all(row["shape"] == [1, 5, 2] for row in error.value.candidates)
    evidence = numeric.validate_final_output_archive(
        archive, contract, semantic_confirmed=True, compiler_mapping=_mapping(), return_evidence=True)
    assert evidence["outputs"] == {"output0": "output0_Concat_f32"}
    binding = evidence["bindings"]["output0"]
    assert binding["selection"] == "compiler_mapping"
    assert binding["physical_id"] == "tpu-physical-output-0"
    assert {row["name"]: row["role"] for row in binding["representations"]} == {
        "output0_Concat": "quantized", "output0_Concat_f32": "dequantized",
    }


def test_equal_and_different_alias_values_are_never_guessed_and_unconfirmed_record_is_structured(tmp_path):
    source = tmp_path / "single.onnx"
    contract = _onnx(source, [("output0", [1, 5, 2])])
    base = np.arange(10, dtype=np.float32).reshape(1, 5, 2)
    for label, second in (("equal", base), ("different", base + 0.25)):
        archive = tmp_path / f"{label}.npz"
        np.savez(archive, output0_Concat_f32=base, output0_Concat=second)
        with pytest.raises(numeric.FinalOutputBindingError) as error:
            numeric.validate_final_output_archive(archive, contract, semantic_confirmed=True)
        assert error.value.cause == "competing_sdk_alias_candidates"
        record = numeric.unconfirmed_output_binding(
            error.value, stage="TPU IR 输出归档",
            evidence_identity={"onnx": {"sha256": "a" * 64}},
            not_executed=[{"stage": "Sophon TPU IR 官方数值比较",
                           "check": "compare_sophon_outputs", "executed": False}])
        assert record["schema"] == numeric.OUTPUT_BINDING_STATUS_SCHEMA
        assert record["status"] == "UNCONFIRMED"
        assert record["selection"] is None and record["mapping_source"] == "none"
        assert set(record["candidate_names"]) == {"output0_Concat", "output0_Concat_f32"}
        assert record["mapping_evidence"] == "no_trusted_compiler_mapping_artifact"
        assert record["not_executed"][0]["executed"] is False
        assert record["evidence_identity"]["onnx"]["sha256"] == "a" * 64
        # Trusted compiler mapping resolves both equal and different values by
        # physical identity, never by numerical closeness.
        evidence = numeric.validate_final_output_archive(
            archive, contract, semantic_confirmed=True, compiler_mapping=_mapping(),
            return_evidence=True)
        assert evidence["outputs"] == {"output0": "output0_Concat_f32"}
        assert evidence["bindings"]["output0"]["selection"] == "compiler_mapping"


def test_single_output_independent_confirmation_selects_only_contract_conforming_candidate(tmp_path):
    source = tmp_path / "single.onnx"
    contract = _onnx(source, [("output0", [1, 5, 2])])
    good = np.ones((1, 5, 2), dtype=np.float32)
    archive = tmp_path / "conforming.npz"
    np.savez(archive, output0_Concat=good, output0_f32=np.ones((1, 5, 2), dtype=np.float16))
    evidence = numeric.validate_final_output_archive(
        archive, contract, semantic_confirmed=True, return_evidence=True)
    assert evidence["outputs"] == {"output0": "output0_Concat"}
    binding = evidence["bindings"]["output0"]
    assert binding["selection"] == "single_output_structure_type_semantics_confirmed"
    assert binding["rejected_candidates"] == [{
        "reason": "contract_shape_or_dtype_mismatch", "name": "output0_f32",
        "shape": [1, 5, 2], "dtype": "<f2",
    }]


def test_missing_output_reports_expected_name_actual_candidates_and_shapes(tmp_path):
    source = tmp_path / "single.onnx"
    contract = _onnx(source, [("output0", [1, 5, 2])])
    archive = tmp_path / "missing.npz"
    np.savez(archive, other=np.zeros((1, 5, 2), dtype=np.float32))
    with pytest.raises(numeric.FinalOutputBindingError) as error:
        numeric.validate_final_output_archive(archive, contract)
    assert error.value.expected == "output0"
    assert error.value.cause == "missing_expected_output"
    assert error.value.candidates == [{"name": "other", "shape": [1, 5, 2], "dtype": "<f4"}]
    text = str(error.value)
    assert "最终输出归属失败" in text and "output0" in text and "other(shape=1x5x2" in text


def test_legal_multi_output_is_one_to_one_and_ambiguity_or_reuse_is_rejected(tmp_path):
    source = tmp_path / "multi.onnx"
    contract = _onnx(source, [("head", [1, 5, 2]), ("tail", [1, 5, 2])])
    value = np.arange(10, dtype=np.float32).reshape(1, 5, 2)
    legal = tmp_path / "legal.npz"
    np.savez(legal, head_f32=value, tail_Concat=value)
    assert numeric.validate_final_output_archive(legal, contract) == {
        "head": "head_f32", "tail": "tail_Concat"}

    ambiguous = tmp_path / "ambiguous.npz"
    np.savez(ambiguous, head_Concat=value, head_f32=value, tail_Concat=value)
    with pytest.raises(numeric.FinalOutputBindingError) as error:
        numeric.validate_final_output_archive(ambiguous, contract, semantic_confirmed=True)
    assert error.value.cause == "competing_sdk_alias_candidates"

    shared = tmp_path / "shared.npz"
    np.savez(shared, head_Concat=value, tail_Concat=value)
    mapping = {
        "schema": numeric.OUTPUT_MAPPING_SCHEMA, "source": "compiler-fixture",
        "outputs": {
            "head": {"physical_id": "same", "final": "head_Concat",
                     "representations": [{"name": "head_Concat", "role": "final"}]},
            "tail": {"physical_id": "same", "final": "tail_Concat",
                     "representations": [{"name": "tail_Concat", "role": "final"}]},
        },
    }
    with pytest.raises(numeric.FinalOutputBindingError) as error:
        numeric.validate_final_output_archive(shared, contract, compiler_mapping=mapping)
    assert error.value.cause == "physical_output_reused"

    alias_collision = tmp_path / "collision.npz"
    np.savez(alias_collision, x_f32=value)
    with pytest.raises(numeric.FinalOutputBindingError) as error:
        numeric.bind_final_outputs(["x", "x_f32"], ["x_f32"])
    assert error.value.cause == "shared_alias_candidate"


def test_numeric_tolerance_after_binding_is_distinct_from_binding_structure_and_evidence(tmp_path):
    source = tmp_path / "single.onnx"
    _onnx(source, [("output0", [1, 5, 2])])
    value = np.ones((1, 5, 2), dtype=np.float32)
    left, right = tmp_path / "left.npz", tmp_path / "right.npz"
    np.savez(left, output0=value)
    np.savez(right, output0=value)

    def failed_report(role, *args, stage):
        report = tmp_path / "right.csv"
        report.write_text(
            "name, op, quant, pass, sim_cos, sim_euc, sqnr\n"
            "output0, -, -, False, 0.98, 0.9, 18\n", encoding="utf-8")

    with pytest.raises(numeric.NumericToleranceError) as error:
        numeric.compare_sophon_outputs(
            source, left, right, command=failed_report, required_outputs=["output0"],
            tolerance="0.99,0.90", stage="numeric-fixture")
    assert error.value.failed_outputs == ["output0"]
    assert error.value.as_evidence()["category"] == "numeric_tolerance"

    with pytest.raises(numeric.NumericEvidenceError) as error:
        numeric.compare_sophon_outputs(
            source, left, right, command=lambda *args, **kwargs: None,
            required_outputs=["output0"], tolerance="0.99,0.90", stage="evidence-fixture")
    assert error.value.as_evidence()["category"] == "numeric_evidence"

    wrong = tmp_path / "wrong-shape.npz"
    np.savez(wrong, output0=np.ones((1, 5, 3), dtype=np.float32))
    with pytest.raises(numeric.FinalOutputStructureError) as error:
        numeric.validate_final_output_archive(wrong, numeric.source_output_contract(source))
    assert error.value.as_evidence()["category"] == "output_structure"
    assert error.value.candidates[0]["shape"] == [1, 5, 3]


def test_bmodel_checkpoint_identity_conflict_is_rejected(tmp_path):
    origin, work = tmp_path / "old", tmp_path / "new"
    origin.mkdir()
    work.mkdir()
    onnx = origin / "model.onnx"
    onnx.write_bytes(b"frozen-onnx")
    paths = {
        "artifact": origin / "model.bmodel", "mlir": origin / "model.mlir",
        "mlir_weights": origin / "weights.npz", "input": origin / "input.npz",
        "tpu_reference": origin / "tpu.npz", "top_reference": origin / "top.npz",
    }
    for path in paths.values():
        path.write_bytes(b"candidate-fixture")
    candidate = origin / BMODEL_CHECKPOINT
    data = {
        "source_identity": {"job_id": "old"}, "attempt": 2,
        "checkpoint_identity": {"fixture": 1}, "compiler_numeric_status": "SIMULATION_TIMEOUT",
        "tpu_ir_official_status": "PASSED", "official_transform_status": "PASSED",
        "onnx": file_record(onnx), **{key: file_record(path) for key, path in paths.items()},
    }
    candidate.write_text(json.dumps(data), encoding="utf-8")
    digest = sha256_file(candidate)
    tampered = {**data, "checkpoint_identity": {"fixture": 2}}
    candidate.write_text(json.dumps(tampered), encoding="utf-8")
    with pytest.raises(ValueError, match="身份|合同|不一"):
        restore_bmodel_checkpoint(
            candidate, work, digest=sha256_file(candidate), onnx=onnx, job_id="old",
            attempt=2, identity={"fixture": 1})
    candidate.write_text(json.dumps({**data, "tpu_ir_official_status": "FAILED"}), encoding="utf-8")
    with pytest.raises(ValueError):
        restore_bmodel_checkpoint(
            candidate, work, digest=sha256_file(candidate), onnx=onnx, job_id="old",
            attempt=2, identity={"fixture": 1})
    assert digest


def test_worker_error_classification_keeps_stage_candidates_shapes_and_retry_actions_distinct():
    binding = numeric.FinalOutputBindingError(
        "最终输出归属失败[TPU IR 输出归档]：单输出合同期望最终输出 output0，SDK 别名候选竞争：output0_Concat(shape=1x5x2, dtype=<f4), output0_f32(shape=1x5x2, dtype=<f4]",
        stage="TPU IR 输出归档", expected="output0", expected_shape=[1, 5, 2],
        expected_dtype="<f4", candidates=[
            {"name": "output0_Concat", "shape": [1, 5, 2], "dtype": "<f4"},
            {"name": "output0_f32", "shape": [1, 5, 2], "dtype": "<f4"},
        ], cause="competing_sdk_alias_candidates", file_state="present",
    )
    error = worker.sophon_numeric_failure(
        binding, stage="TPU IR", numeric_code="SOPHON_TPU_IR_NUMERIC_FAILED",
        numeric_message="算能 TPU IR 阶段最终输出数值比较未通过", solution="检查 TPU IR 归档",
    )
    assert error.code == "SOPHON_OUTPUT_BINDING_FAILED"
    text = str(error)
    assert "TPU IR" in text and "output0" in text and "output0_Concat" in text
    assert "shape=1x5x2" in text and "competing_sdk_alias_candidates" in text
    assert "候选文件状态=present" in text
    assert "ONNX 检查点" in error.solution and "残留 BMODEL" in error.solution

    structure = numeric.FinalOutputStructureError(
        "最终输出结构校验失败：shape 不符", stage="TPU IR 输出归档", expected="output0",
        expected_shape=[1, 5, 2], expected_dtype="<f4",
        candidates=[{"name": "output0", "shape": [1, 5, 3], "dtype": "<f4"}],
        cause="contract_shape_dtype_or_finite_mismatch", file_state="member_invalid",
    )
    assert worker.sophon_numeric_failure(
        structure, stage="TPU IR", numeric_code="SOPHON_TPU_IR_NUMERIC_FAILED",
        numeric_message="numeric", solution="solution").code == "SOPHON_OUTPUT_STRUCTURE_FAILED"
    assert worker.sophon_numeric_failure(
        numeric.NumericEvidenceError("报告缺失", stage="TPU IR", cause="comparison_report_missing"),
        stage="TPU IR", numeric_code="SOPHON_TPU_IR_NUMERIC_FAILED",
        numeric_message="numeric", solution="solution").code == "SOPHON_NUMERIC_EVIDENCE_FAILED"
    tolerance = numeric.NumericToleranceError(
        "阶段数值比较存在未通过输出：output0", stage="TPU IR 输出归档",
        failed_outputs=["output0"], tolerance="0.99,0.90", report="report.csv")
    numeric_error = worker.sophon_numeric_failure(
        tolerance, stage="TPU IR", numeric_code="SOPHON_TPU_IR_NUMERIC_FAILED",
        numeric_message="算能 TPU IR 阶段最终输出数值比较未通过", solution="检查报告")
    assert numeric_error.code == "SOPHON_TPU_IR_NUMERIC_FAILED"
    assert "未通过输出=output0" in str(numeric_error) and "容差=0.99,0.90" in str(numeric_error)
