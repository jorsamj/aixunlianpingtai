"""P0 Sophon: SDK cleanup must not remove TPU reference evidence needed by independent validation."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

import deployment_worker as worker
from platform_core.sophon_runtime import SOPHON_RETENTION_1302, sophon_artifact_retention_verified


@pytest.mark.parametrize("mode", ["retained", "unsupported-cleanup", "empty-after-cleanup", "stale-npz-cleanup", "simulation-timeout"])
def test_sophon_cleanup_lifecycle_keeps_original_input_and_only_uses_current_task_reference(tmp_path, monkeypatch, mode):
    out = tmp_path / "current-task"
    out.mkdir()
    onnx = out / "fixture.onnx"
    import onnx as onnx_model
    from onnx import TensorProto, helper
    graph = helper.make_graph(
        [helper.make_node("Identity", ["images"], ["output"])], "retention-fixture",
        [helper.make_tensor_value_info("images", TensorProto.FLOAT, [1, 3, 32, 32])],
        [helper.make_tensor_value_info("output", TensorProto.FLOAT, [1, 2, 4])],
    )
    onnx_model.save(helper.make_model(graph, opset_imports=[helper.make_opsetid("", 12)], ir_version=7), str(onnx))
    name = "fixture"
    args = ["--quantize", "F16", "--chip", "bm1688", "--model", str(out / f"{name}_bm1688_f16.bmodel")]
    output_name = "output"
    expected = np.arange(8, dtype=np.float32).reshape(1, 2, 4) / 10
    actions: list[str] = []
    log = out / "convert.log"

    def arg(argv, flag):
        return Path(argv[argv.index(flag) + 1])

    def run(argv, *a, **kw):
        if "--model_def" in argv:
            actions.append("transform")
            arg(argv, "--mlir").write_text('module.weight_file = "fixture_top_weights.npz"', encoding="utf-8")
            np.savez(out / "fixture_top_weights.npz", weights=np.ones(1, dtype=np.float32))
            np.savez(arg(argv, "--test_result"), **{output_name: expected})
            return ""
        if "--quantize" in argv:
            actions.append("deploy")
            assert "--test_input" in argv and "--test_reference" in argv
            assert "--skip_validation" in argv
            assert "--debug" not in argv
            if mode in {"retained", "simulation-timeout", "empty-after-cleanup"}:
                assert "--gen_test_input" in argv
            else:
                assert "--gen_test_input" not in argv
            arg(argv, "--model").write_bytes(b"legal-bmodel-fixture")
            tpu = out / "fixture_bm1688_f16_tpu_outputs.npz"
            if mode == "retained" or mode == "simulation-timeout":
                np.savez(tpu, **{output_name: expected})
            elif mode == "empty-after-cleanup":
                tpu.write_bytes(b"")
            # Unsupported/empty/stale modes model official auto_remove: the file is
            # not present after a successful exit, and any old task file cannot be used.
            assert not (out / "fixture_gen_in.npz").exists()
            return ""
        if "--info" in argv:
            return "bm1688"
        if "--help" in argv:
            return "--input --model --output"
        if "--save" in argv:
            arg(argv, "--save").write_text(
                "name, op, quant, pass, sim_cos, sim_euc, sqnr\n"
                "output, -, -, True, 1, 1, 133\n", encoding="utf-8")
            return ""
        if "--output" in argv and str(arg(argv, "--model")).endswith(".bmodel"):
            actions.append("simulate")
            assert (out / "sophon_cleanup_original_input.npz").is_file() or arg(argv, "--input").is_file()
            if mode == "simulation-timeout":
                raise worker.ConversionCommandTimeout("simulated timeout after valid evidence", scope_stopped=True)
            np.savez(arg(argv, "--output"), **{output_name: expected})
            return ""
        return ""

    monkeypatch.setattr(worker, "run_cmd", run)
    env = {"version": "v1.30.2-20260831", "tools": {"model_transform": "transform", "model_deploy": "deploy",
           "model_tool": "model_tool", "model_runner": "runner", "npz_tool": "npz_tool"}, "python_path": "python",
           "reference_supported": True, "offline_reference_available": True, "numeric_compare_verified": True,
           "separate_bmodel_simulation": True}
    if mode in {"retained", "simulation-timeout", "empty-after-cleanup"}:
        env["artifact_retention"] = {"supported": True, **SOPHON_RETENTION_1302}
    if mode == "stale-npz-cleanup":
        # An old file in the new task's own directory is deleted by the normal build
        # initialization and cannot satisfy the reference identity after cleanup.
        np.savez(out / "fixture_bm1688_f16_tpu_outputs.npz", **{output_name: np.full_like(expected, 9.0)})
    params = {"chip": "bm1688", "input_height": 32, "input_width": 32, "precision": "fp16"}

    def build():
        return worker.build_sophon(onnx, out, {}, params, None, log, verified_toolchain=env,
                                   checkpoint_identity={"fixture": "cleanup"}, attempt=2)

    if mode == "retained":
        model = build()
        assert model.is_file() and model.read_bytes() == b"legal-bmodel-fixture"
        receipt = json.loads((out / "sophon_validation.json").read_text(encoding="utf-8"))
        assert receipt["compiler_numeric_status"] == "passed_synthetic_reference"
        assert receipt["hardware_verified"] is False
        assert receipt["split_simulation"]["comparison_report"]["sha256"]
        assert actions == ["transform", "deploy", "simulate"]
        assert (out / "fixture_bm1688_f16_tpu_outputs.npz").is_file()
        assert not (out / "fixture_gen_in.npz").exists()
        return
    if mode in {"unsupported-cleanup", "empty-after-cleanup", "stale-npz-cleanup"}:
        with pytest.raises(worker.ConversionError) as raised:
            build()
        assert raised.value.code == "SOPHON_TPU_REFERENCE_MISSING"
        assert "验证未完成" in str(raised.value)
        assert actions == ["transform", "deploy"]
        assert (out / "fixture_bm1688_fp16.bmodel").is_file()
        assert not (out / "sophon_validation.json").exists()
        candidate = json.loads((out / "sophon_candidate.json").read_text(encoding="utf-8"))
        assert candidate["compiler_numeric_status"] == "TPU_REFERENCE_MISSING"
        assert candidate["status"] == "CANDIDATE" and candidate["hardware_verified"] is False
        assert candidate.get("tpu_reference") is None
        return
    with pytest.raises(worker.ConversionError) as raised:
        build()
    assert raised.value.code == "SOPHON_BMODEL_SIMULATION_TIMEOUT"
    candidate = json.loads((out / "sophon_candidate.json").read_text(encoding="utf-8"))
    assert candidate["compiler_numeric_status"] == "SIMULATION_TIMEOUT"
    assert candidate["tpu_reference"]["sha256"]
    assert candidate["artifact"]["sha256"]
    assert candidate["hardware_verified"] is False
    assert not (out / "sophon_validation.json").exists()


def test_sophon_retention_proof_requires_exact_version_hashes_and_support_flag():
    verified = {"version": "v1.30.2-20260831", "artifact_retention": {"supported": True, **SOPHON_RETENTION_1302}}
    assert sophon_artifact_retention_verified(verified) is True
    for mutation in ("version", "model_deploy_sha256", "auto_remove_sha256", "mlir_shell_sha256", "supported"):
        changed = {**verified, "artifact_retention": dict(verified["artifact_retention"])}
        if mutation == "version":
            changed["version"] = "v1.30.3"
        elif mutation == "supported":
            changed["artifact_retention"]["supported"] = False
        else:
            changed["artifact_retention"][mutation] = "0" * 64
        assert sophon_artifact_retention_verified(changed) is False
    assert sophon_artifact_retention_verified({"version": "v1.30.2"}) is False
