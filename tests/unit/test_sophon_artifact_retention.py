"""P0 Sophon: SDK cleanup must not remove TPU reference evidence needed by independent validation."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pytest

import deployment_worker as worker
from platform_core.sophon_runtime import SOPHON_RETENTION_1302, sophon_artifact_retention_verified


def test_sophon_wheel_retention_binds_wrapper_to_its_interpreter_package(tmp_path, monkeypatch):
    from platform_core import sophon_runtime as runtime

    launcher = tmp_path / "bin" / "model_deploy.py"
    launcher.parent.mkdir()
    launcher.write_text(
        "import sys\nfrom tpu_mlir.entry import model_deploy\n"
        "if __name__ == '__main__':\n"
        "    sys.argv[0] = sys.argv[0].removesuffix('.exe')\n"
        "    sys.exit(model_deploy())\n", encoding="utf-8")
    site_packages = tmp_path / "site-packages"
    package = site_packages / "tpu_mlir"
    tools = package / "python" / "tools"
    utils = package / "python" / "utils"
    tools.mkdir(parents=True)
    utils.mkdir()
    metadata = site_packages / "tpu_mlir-1.30.2.dist-info"
    metadata.mkdir()
    (metadata / "METADATA").write_text("Name: tpu_mlir\nVersion: 1.30.2\n", encoding="utf-8")
    (package / "__init__.py").write_text("raise AssertionError('probe imported SDK')", encoding="utf-8")
    entry = package / "entry.py"
    entry.write_text(
        'def model_deploy():\n'
        '    file_name = f"{os.getenv(\'TPUC_ROOT\')}/python/tools/model_deploy.py"\n'
        '    run_subprocess_py(file_name)\n',
        encoding="utf-8",
    )
    proof = {"protocol": runtime._WHEEL_RETENTION_1302["protocol"]}
    for source in (tools / "model_deploy.py", utils / "auto_remove.py", utils / "mlir_shell.py"):
        body = f"# exact approved fixture for {source.name}\n".encode()
        source.write_bytes(body)
        proof[f"{source.stem}_sha256"] = hashlib.sha256(body).hexdigest()
    monkeypatch.setattr(runtime, "_WHEEL_RETENTION_1302", proof)
    env = dict(runtime.sophon_subprocess_env({"python_path": sys.executable}), PYTHONPATH=str(site_packages))
    env.pop("TPUC_ROOT", None)

    def inspect(path=launcher, **extra):
        return runtime.sophon_retention_proof(str(path), python_path=sys.executable, env={**env, **extra}, timeout=10)

    assert inspect() == proof
    assert inspect(tools / "model_deploy.py") == proof
    assert inspect(TPUC_ROOT=str(tmp_path / "different-sdk")) is None
    launcher.write_text("from tpu_mlir.entry import model_deploy\n", encoding="utf-8")
    assert inspect() is None
    entry.write_text("def model_deploy(): pass\n", encoding="utf-8")
    assert inspect() is None
    (utils / "auto_remove.py").write_bytes(b"# changed")
    assert inspect(tools / "model_deploy.py") is None


@pytest.mark.parametrize("mode", [
    "retained", "unsupported-cleanup", "empty-after-cleanup", "stale-npz-cleanup", "simulation-timeout",
    "missing-after-verified-retention", "insufficient-workspace", "insufficient-after-top",
    "top-output-missing", "top-output-shape", "top-output-dtype", "top-output-nonfinite",
    "input-replaced", "tpu-output-missing", "fp16-top-tpu-different", "fp32-top-tpu-different",
    "bmodel-output-different", "stale-report",
])
def test_sophon_cleanup_lifecycle_keeps_original_input_and_only_uses_current_task_reference(tmp_path, monkeypatch, mode):
    out = tmp_path / "current-task"
    out.mkdir()
    onnx = out / "fixture.onnx"
    import onnx as onnx_model
    from onnx import TensorProto, helper
    graph = helper.make_graph(
        [helper.make_node("Identity", ["images"], ["output"])], "retention-fixture",
        [helper.make_tensor_value_info("images", TensorProto.FLOAT, [1, 3, 32, 32])],
        [helper.make_tensor_value_info("output", TensorProto.FLOAT, [1, 3, 32, 32])],
    )
    onnx_model.save(helper.make_model(graph, opset_imports=[helper.make_opsetid("", 12)], ir_version=7), str(onnx))
    name = "fixture"
    args = ["--quantize", "F16", "--chip", "bm1688", "--model", str(out / f"{name}_bm1688_f16.bmodel")]
    output_name = "output"
    expected = (np.arange(3 * 32 * 32, dtype=np.float32).reshape(1, 3, 32, 32) % 16) / 15
    actions: list[str] = []
    comparisons: list[list[str]] = []
    log = out / "convert.log"
    precision = "fp32" if mode.startswith("fp32-") else "fp16"
    retained_modes = {
        "retained", "simulation-timeout", "empty-after-cleanup", "top-output-missing",
        "top-output-shape", "top-output-dtype", "top-output-nonfinite", "input-replaced",
        "tpu-output-missing", "fp16-top-tpu-different", "fp32-top-tpu-different",
        "bmodel-output-different", "stale-report", "stale-npz-cleanup", "missing-after-verified-retention",
        "insufficient-workspace", "insufficient-after-top",
    }

    def arg(argv, flag):
        return Path(argv[argv.index(flag) + 1])

    def run(argv, *a, **kw):
        if "--model_def" in argv:
            actions.append("transform")
            arg(argv, "--mlir").write_text('module.weight_file = "fixture_top_weights.npz"', encoding="utf-8")
            np.savez(out / "fixture_top_weights.npz", weights=np.ones(1, dtype=np.float32))
            reference = {output_name: expected}
            if mode == "top-output-missing":
                reference = {"unmatched": expected}
            elif mode == "top-output-shape":
                reference = {output_name: expected.reshape(1, 96, 32)}
            elif mode == "top-output-dtype":
                reference = {output_name: expected.astype(np.float16)}
            elif mode == "top-output-nonfinite":
                changed = expected.copy()
                changed[0, 0, 0, 0] = np.nan
                reference = {output_name: changed}
            elif mode == "input-replaced":
                np.savez(arg(argv, "--test_input"), images=np.zeros((1, 3, 32, 32), dtype=np.float32))
            if mode == "stale-report":
                (out / "sophon_mlir_reference_v1.csv").write_text(
                    "name, op, quant, pass, sim_cos, sim_euc, sqnr\n"
                    "output, -, -, True, 1, 1, 133\n", encoding="utf-8")
            np.savez(arg(argv, "--test_result"), **reference)
            return ""
        if "--quantize" in argv:
            actions.append("deploy")
            assert "--test_input" in argv and "--test_reference" in argv
            assert "--skip_validation" in argv
            assert "--debug" not in argv
            if mode in retained_modes:
                assert "--gen_test_input" in argv
            else:
                assert "--gen_test_input" not in argv
            arg(argv, "--model").write_bytes(b"legal-bmodel-fixture")
            tpu = out / f"fixture_bm1688_{'f16' if precision == 'fp16' else 'f32'}_tpu_outputs.npz"
            if mode == "retained" or mode == "simulation-timeout":
                np.savez(tpu, **{output_name: expected})
            elif mode == "tpu-output-missing":
                np.savez(tpu, unmatched=expected)
            elif mode in {"fp16-top-tpu-different", "fp32-top-tpu-different"}:
                np.savez(tpu, **{output_name: expected + 0.25})
            elif mode == "empty-after-cleanup":
                tpu.write_bytes(b"")
            elif mode not in {"unsupported-cleanup", "stale-npz-cleanup", "missing-after-verified-retention"}:
                np.savez(tpu, **{output_name: expected})
            # Unsupported/empty/stale modes model official auto_remove: the file is
            # not present after a successful exit, and any old task file cannot be used.
            assert not (out / "fixture_gen_in.npz").exists()
            return ""
        if "--info" in argv:
            return "bm1688"
        if "--help" in argv:
            return "--input --model --output"
        if "--save" in argv:
            comparisons.append(list(argv))
            if mode == "stale-report":
                return ""
            compare_at = argv.index("compare")
            with np.load(argv[compare_at + 1]) as left, np.load(argv[compare_at + 2]) as right:
                common = sorted(set(left.files) & set(right.files))
                rows = ["name, op, quant, pass, sim_cos, sim_euc, sqnr"]
                for key in common:
                    a, b = left[key], right[key]
                    passed = bool(a.shape == b.shape and a.dtype == b.dtype
                                  and np.isfinite(a).all() and np.isfinite(b).all()
                                  and np.allclose(a, b))
                    rows.append(f"{key}, -, -, {passed}, 1, 1, 133")
                arg(argv, "--save").write_text("\n".join(rows) + "\n", encoding="utf-8")
            return ""
        if "--output" in argv and str(arg(argv, "--model")).endswith(".bmodel"):
            actions.append("simulate")
            assert (out / "sophon_cleanup_original_input.npz").is_file() or arg(argv, "--input").is_file()
            if mode == "simulation-timeout":
                raise worker.ConversionCommandTimeout("simulated timeout after valid evidence", scope_stopped=True)
            value = expected - 0.25 if mode == "bmodel-output-different" else expected
            np.savez(arg(argv, "--output"), **{output_name: value})
            return ""
        return ""

    monkeypatch.setattr(worker, "run_cmd", run)
    env = {"version": "v1.30.2-20260831", "tools": {"model_transform": "transform", "model_deploy": "deploy",
           "model_tool": "model_tool", "model_runner": "runner", "npz_tool": "npz_tool"}, "python_path": "python",
           "reference_supported": True, "offline_reference_available": True, "numeric_compare_verified": True,
           "separate_bmodel_simulation": True}
    if mode in retained_modes:
        env["artifact_retention"] = {"supported": True, **SOPHON_RETENTION_1302}
    if mode == "stale-npz-cleanup":
        # An old file in the new task's own directory is deleted by the normal build
        # initialization and cannot satisfy the reference identity after cleanup.
        np.savez(out / "fixture_bm1688_f16_tpu_outputs.npz", **{output_name: np.full_like(expected, 9.0)})
    params = {"chip": "bm1688", "input_height": 32, "input_width": 32, "precision": precision}
    if precision == "fp32":
        params["constraint_id"] = "tpu-mlir-1.30.2"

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
        assert receipt["split_simulation"]["tpu_ir_comparison_report"]["sha256"]
        assert actions == ["transform", "deploy", "simulate"]
        assert len(comparisons) == 2
        expected_tolerance = "0.99,0.90" if precision == "fp16" else "0.99,0.99"
        assert all(entry[entry.index("--tolerance") + 1] == expected_tolerance for entry in comparisons)
        assert (out / "fixture_bm1688_f16_tpu_outputs.npz").is_file()
        assert not (out / "fixture_gen_in.npz").exists()
        return
    if mode in {"insufficient-workspace", "insufficient-after-top"}:
        from types import SimpleNamespace
        free = iter([1024 * 1024 * 1024, 0] if mode == "insufficient-after-top" else [0])
        monkeypatch.setattr(worker.shutil, "disk_usage", lambda _: SimpleNamespace(free=next(free)))
        with pytest.raises(worker.ConversionError) as raised:
            build()
        assert raised.value.code == "SOPHON_WORKSPACE_SPACE_INSUFFICIENT"
        assert actions == (["transform"] if mode == "insufficient-after-top" else [])
        return
    if mode == "unsupported-cleanup":
        with pytest.raises(worker.ConversionError) as raised:
            build()
        assert raised.value.code == "SOPHON_TPU_REFERENCE_MISSING"
        assert "预检" in str(raised.value)
        assert actions == []
        assert not (out / "sophon_candidate.json").exists()
        return
    if mode == "empty-after-cleanup":
        with pytest.raises(worker.ConversionError) as raised:
            build()
        assert raised.value.code == "SOPHON_OUTPUT_STRUCTURE_FAILED"
        assert actions == ["transform", "deploy"]
        assert (out / "fixture_bm1688_fp16.bmodel").is_file()
        assert not (out / "sophon_validation.json").exists()
        candidate = json.loads((out / "sophon_candidate.json").read_text(encoding="utf-8"))
        assert candidate["compiler_numeric_status"] == "TPU_REFERENCE_INVALID"
        assert candidate["status"] == "CANDIDATE" and candidate["hardware_verified"] is False
        assert candidate.get("tpu_reference") is None
        return
    if mode in {"stale-npz-cleanup", "missing-after-verified-retention"}:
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
    if mode == "simulation-timeout":
        with pytest.raises(worker.ConversionError) as raised:
            build()
        assert raised.value.code == "SOPHON_BMODEL_SIMULATION_TIMEOUT"
        candidate = json.loads((out / "sophon_candidate.json").read_text(encoding="utf-8"))
        assert candidate["compiler_numeric_status"] == "SIMULATION_TIMEOUT"
        assert candidate["tpu_reference"]["sha256"]
        assert candidate["artifact"]["sha256"]
        assert candidate["hardware_verified"] is False
        assert not (out / "sophon_validation.json").exists()
        return

    if mode == "top-output-missing":
        with pytest.raises(worker.ConversionError) as raised:
            build()
        assert raised.value.code == "SOPHON_OUTPUT_BINDING_FAILED"
        assert "TOP 参考输出归档" in str(raised.value)
        assert actions == ["transform"]
    elif mode in {"top-output-shape", "top-output-dtype", "top-output-nonfinite"}:
        with pytest.raises(worker.ConversionError) as raised:
            build()
        assert raised.value.code == "SOPHON_OUTPUT_STRUCTURE_FAILED"
        assert actions == ["transform"]
    elif mode == "input-replaced":
        with pytest.raises(worker.ConversionError) as raised:
            build()
        assert raised.value.code == "SOPHON_NUMERIC_EVIDENCE_FAILED"
        assert actions == ["transform"]
    elif mode == "tpu-output-missing":
        with pytest.raises(worker.ConversionError) as raised:
            build()
        assert raised.value.code == "SOPHON_OUTPUT_BINDING_FAILED"
        assert "TPU IR" in str(raised.value)
        assert actions == ["transform", "deploy"]
    elif mode in {"fp16-top-tpu-different", "fp32-top-tpu-different"}:
        model = build()
        assert model.is_file()
        candidate = json.loads((out / "sophon_candidate.json").read_text(encoding="utf-8"))
        assert candidate["schema"] == "sophon-candidate-result-v1"
        assert candidate["compiler_numeric_status"] == "NUMERIC_DIFFERENCES_RECORDED"
        assert actions == ["transform", "deploy", "simulate"]
        assert not (out / "sophon_validation.json").exists()
        return
    elif mode == "stale-report":
        with pytest.raises(worker.ConversionError) as raised:
            build()
        assert raised.value.code == "SOPHON_NUMERIC_EVIDENCE_FAILED"
        assert actions == ["transform", "deploy"]
    elif mode == "bmodel-output-different":
        model = build()
        assert model.is_file()
        candidate = json.loads((out / "sophon_candidate.json").read_text(encoding="utf-8"))
        assert candidate["schema"] == "sophon-candidate-result-v1"
        assert candidate["compiler_numeric_status"] == "NUMERIC_DIFFERENCES_RECORDED"
        assert actions == ["transform", "deploy", "simulate"]
        assert not (out / "sophon_validation.json").exists()
        return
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


def test_tpu_reference_missing_is_not_promoted_to_a_resumable_bmodel_checkpoint():
    from platform_core.deployment.sophon_checkpoint import BMODEL_RESUMABLE

    assert BMODEL_RESUMABLE == frozenset({
        "SIMULATION_TIMEOUT", "PASSED_SYNTHETIC_SOURCE_COMPARISON",
        "AWAITING_REAL_IMAGE_VALIDATION",
    })
    assert "TPU_REFERENCE_MISSING" not in BMODEL_RESUMABLE
    assert "UNKNOWN" not in BMODEL_RESUMABLE
