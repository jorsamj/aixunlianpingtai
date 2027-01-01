"""Sophon P0-S1/S2/S3: strict source-output contract and non-vacuous comparisons."""
from __future__ import annotations

import io
import sys
import zipfile

import numpy as np
import pytest

import deployment_worker as worker
from platform_core.deployment import sophon_numeric
from platform_core.sophon_runtime import _probe_npz_compare, sophon_subprocess_env


@pytest.mark.parametrize("required,actual", [
    (["output", "output_f32"], ["output_f32"]),
    (["output", "output"], ["output"]),
    (["output"], ["output", "output"]),
    (["a", "b"], ["a"]),
    (["", "output"], ["output"]),
    (["output"], [""]),
    (["x", "x_f32"], ["x_f32", "x_Concat"]),
    (["x", "x_f32"], ["x_f32", "x"]),
    (["a", "b"], ["a", "other"]),
])
def test_final_output_binding_rejects_alias_collisions_duplicates_and_extras(required, actual):
    with pytest.raises(ValueError):
        sophon_numeric.bind_final_outputs(required, actual)


def test_final_output_binding_accepts_legal_single_and_multi_output_aliases():
    assert sophon_numeric.bind_final_outputs(["output"], ["output"]) == {"output": "output"}
    assert sophon_numeric.bind_final_outputs(["detection", "aux"], ["detection_Concat_f32", "aux_f32"]) == {
        "detection": "detection_Concat_f32", "aux": "aux_f32"}


def test_npz_duplicate_member_names_are_rejected_not_hidden_by_set(tmp_path):
    raw = io.BytesIO()
    np.save(raw, np.ones((1, 2), dtype=np.float32))
    path = tmp_path / "duplicate.npz"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("output.npy", raw.getvalue())
        archive.writestr("output.npy", raw.getvalue())
    with np.load(path, allow_pickle=False) as duplicate:
        assert duplicate.files == ["output", "output"]
    with pytest.raises(ValueError, match="重复"):
        sophon_numeric.bind_final_outputs(["output"], duplicate.files)
    contract = {"output": {"shape": (1, 2), "dtype": "<f4"}}
    with pytest.raises(ValueError):
        sophon_numeric.validate_final_output_archive(path, contract)


def _onnx_output(path, *, shape=(1, 5, 2), dtype="float32"):
    import onnx
    from onnx import TensorProto, helper
    proto = {"float32": TensorProto.FLOAT, "int64": TensorProto.INT64}[dtype]
    graph = helper.make_graph(
        [helper.make_node("Identity", ["images"], ["output"])], "output-contract",
        [helper.make_tensor_value_info("images", TensorProto.FLOAT, [1, 3, 32, 32])],
        [helper.make_tensor_value_info("output", proto, list(shape))],
    )
    onnx.save(helper.make_model(graph, opset_imports=[helper.make_opsetid("", 12)], ir_version=7), str(path))


@pytest.mark.parametrize("variant", ["shape", "dtype", "nan", "empty", "extra_output", "alias_conflict"])
def test_simulation_comparison_validates_both_archives_against_source_onnx_contract(tmp_path, variant):
    import onnx
    source = tmp_path / "model.onnx"
    _onnx_output(source)
    expected = np.arange(10, dtype=np.float32).reshape(1, 5, 2)
    actual = expected.copy()
    ref = expected.copy()
    tpu_name = "output"
    sim_name = "output"
    if variant == "shape":
        actual = np.ones((1, 1), dtype=np.float32)
        ref = actual.copy()
    elif variant == "dtype":
        actual = actual.astype(np.float16)
        ref = actual.copy()
    elif variant == "nan":
        actual[0, 0, 0] = np.nan
        ref[0, 0, 0] = np.nan
    elif variant == "empty":
        actual = np.ones((1, 0, 2), dtype=np.float32)
        ref = actual.copy()
    elif variant == "extra_output":
        ref = expected
        sim_name = "output"
    elif variant == "alias_conflict":
        tpu_name = "output_f32"
        sim_name = "output"
    sim = tmp_path / "sim.npz"
    tpu = tmp_path / "tpu.npz"
    np.savez(sim, **{sim_name: actual})
    if variant == "extra_output":
        np.savez(tpu, output=ref, extra=ref)
    elif variant == "alias_conflict":
        np.savez(tpu, **{tpu_name: ref, "output_Concat": ref})
    else:
        np.savez(tpu, **{tpu_name: ref})
    calls = []

    def command(role, *args, stage):
        calls.append((role, args, stage))
        if role == "npz_tool":
            report = args[args.index("--save") + 1]
            from pathlib import Path
            Path(report).write_text("name, op, quant, pass, sim_cos, sim_euc, sqnr\n"
                                    "output, -, -, True, 1, 1, 133\n", encoding="utf-8")
        return ""

    with pytest.raises((ValueError, RuntimeError)):
        worker.compare_sophon_simulation(sim, tpu, command=command, required_outputs=["output"], onnx=source)
    assert calls == [], "invalid contract must be blocked before invoking a vacuous npz_tool pass"


def test_simulation_comparison_accepts_exact_contract_and_requires_full_report(tmp_path):
    from platform_core.conversion import file_record

    source = tmp_path / "model.onnx"
    _onnx_output(source)
    expected = np.arange(10, dtype=np.float32).reshape(1, 5, 2)
    sim, tpu = tmp_path / "sim.npz", tmp_path / "tpu.npz"
    np.savez(sim, output=expected)
    np.savez(tpu, output_f32=expected)
    seen = []

    def command(role, *args, stage):
        from pathlib import Path
        report = Path(args[args.index("--save") + 1])
        report.write_text("name, op, quant, pass, sim_cos, sim_euc, sqnr\n"
                          "output, -, -, True, 1, 1, 133\n", encoding="utf-8")
        seen.append(args)
        return ""

    # Different final member names (exact name on one side, unique SDK alias
    # on the other) are paired by source ONNX output.  Original archives,
    # digests, real member names and mapping selection bases stay in evidence.
    record, mapping = worker.compare_sophon_simulation(
        sim, tpu, command=command, required_outputs=["output"], onnx=source, return_mapping=True)
    assert record["sha256"] and len(seen) == 1
    assert mapping["left"]["outputs"] == {"output": "output"}
    assert mapping["right"]["outputs"] == {"output": "output_f32"}
    assert mapping["left"]["archive"] == file_record(sim)
    assert mapping["right"]["archive"] == file_record(tpu)
    assert mapping["pairing"][0]["left_output"] == "output"
    assert mapping["pairing"][0]["right_output"] == "output_f32"
    assert mapping["pairing"][0]["left_selection"] == "exact_name"
    assert mapping["pairing"][0]["right_selection"] == "sdk_alias"
    assert mapping["normalized_view"] is True
    np.savez(tpu, output=expected)
    # Raw names now align; a report naming the actual output must cover all final outputs.
    def full_command(role, *args, stage):
        from pathlib import Path
        report = Path(args[args.index("--save") + 1])
        report.write_text("name, op, quant, pass, sim_cos, sim_euc, sqnr\n"
                          "output, -, -, True, 1, 1, 133\n", encoding="utf-8")
        return ""
    record = worker.compare_sophon_simulation(sim, tpu, command=full_command, required_outputs=["output"], onnx=source)
    assert record["sha256"]

    def empty_report(role, *args, stage):
        from pathlib import Path
        Path(args[args.index("--save") + 1]).write_text(
            "name, op, quant, pass, sim_cos, sim_euc, sqnr\n", encoding="utf-8")
        return ""
    with pytest.raises(ValueError):
        worker.compare_sophon_simulation(sim, tpu, command=empty_report, required_outputs=["output"], onnx=source)


def test_compare_sophon_outputs_accepts_legal_multi_output_aliases_and_rejects_missing_output(tmp_path):
    import onnx
    from onnx import TensorProto, helper

    source = tmp_path / "multi.onnx"
    graph = helper.make_graph(
        [helper.make_node("Identity", ["images"], ["head"]),
         helper.make_node("Identity", ["images"], ["tail"])],
        "multi-output-contract",
        [helper.make_tensor_value_info("images", TensorProto.FLOAT, [1, 3, 4, 4])],
        [helper.make_tensor_value_info("head", TensorProto.FLOAT, [1, 3, 4, 4]),
         helper.make_tensor_value_info("tail", TensorProto.FLOAT, [1, 3, 4, 4])],
    )
    onnx.save(helper.make_model(
        graph, opset_imports=[helper.make_opsetid("", 12)], ir_version=7), str(source))
    value = np.arange(48, dtype=np.float32).reshape(1, 3, 4, 4)
    left, right = tmp_path / "left.npz", tmp_path / "right.npz"
    np.savez(left, head_f32=value, tail_Concat=value)
    np.savez(right, head_f32=value, tail_Concat=value)
    calls = []

    def command(role, *args, stage):
        assert role == "npz_tool"
        report = tmp_path / "right.csv"
        report.write_text(
            "name, op, quant, pass, sim_cos, sim_euc, sqnr\n"
            "head_f32, -, -, True, 1, 1, 133\n"
            "tail_Concat, -, -, True, 1, 1, 133\n", encoding="utf-8")
        calls.append(args)

    record = sophon_numeric.compare_sophon_outputs(
        source, left, right, command=command, required_outputs=["head", "tail"],
        tolerance="0.99,0.90", stage="multi-output-fixture")
    assert record["sha256"] and len(calls) == 1
    np.savez(right, head_f32=value)
    with pytest.raises(ValueError, match="最终输出"):
        sophon_numeric.compare_sophon_outputs(
            source, left, right, command=command, required_outputs=["head", "tail"],
            tolerance="0.99,0.90", stage="multi-output-fixture")
    assert len(calls) == 1, "缺失最终输出必须在调用 SDK 比较之前拒绝"


def _fake_tool(path, behaviour):
    path.write_text(
        "import csv, sys, numpy as np\n"
        "args=sys.argv[1:]; a=np.load(args[1]); b=np.load(args[2])\n"
        "keys=[k for k in a.files if k in b.files]\n"
        f"behaviour={behaviour!r}\n"
        "def same(k): return a[k].shape==b[k].shape and bool(np.isfinite(a[k]).all()) and bool(np.isfinite(b[k]).all()) and bool(np.allclose(a[k],b[k]))\n"
        "good=behaviour=='good'\n"
        "ok=(bool(keys) and a.files==b.files and all(same(k) for k in keys)) if good else True\n"
        "if '--save' in args:\n"
        " with open(args[args.index('--save')+1],'w',newline='') as f:\n"
        "  w=csv.writer(f); w.writerow(['name','op','quant','pass','sim_cos','sim_euc','sqnr'])\n"
        "  if good:\n"
        "   for k in keys: w.writerow([k,'-','-',str(same(k)),1,1,133])\n"
        "raise SystemExit(0 if ok else 1)\n", encoding="utf-8")


@pytest.mark.parametrize("behaviour,expected", [("good", True), ("always-zero", False), ("pass-but-empty-report", False), ("exit-success-different-report", False)])
def test_npz_tool_capability_probe_rejects_always_success_zero_compare_and_invalid_reports(tmp_path, behaviour, expected):
    tool = tmp_path / "npz_tool.py"
    if behaviour == "pass-but-empty-report":
        tool.write_text("import sys\nraise SystemExit(0)\n", encoding="utf-8")
    else:
        _fake_tool(tool, behaviour)
    env = sophon_subprocess_env({"python_path": sys.executable})
    ok, detail = _probe_npz_compare(sys.executable, str(tool), env, 10)
    assert ok is expected, detail
    if behaviour == "official-intersection":
        source = tmp_path / "intersection.onnx"
        _onnx_output(source)
        value = np.ones((1, 5, 2), dtype=np.float32)
        left, right = tmp_path / "left-extra.npz", tmp_path / "right-extra.npz"
        np.savez(left, unmatched=value)
        np.savez(right, output=value)
        with pytest.raises(ValueError, match="最终输出"):
            sophon_numeric.compare_sophon_outputs(
                source, left, right, command=lambda *a, **k: pytest.fail("空交集不得交给 SDK 冒充比较"),
                required_outputs=["output"], tolerance="0.99,0.90", stage="platform-contract")


@pytest.mark.parametrize("behaviour,expected", [
    ("official-intersection", True),
    ("crash-negative", False),
    ("rc0-with-false-report", False),
    ("rc1-with-all-pass-report", False),
])
def test_npz_tool_probe_requires_consistent_real_value_disagreement_evidence(tmp_path, behaviour, expected):
    tool = tmp_path / "probe_tool.py"
    tool.write_text(
        "import csv, sys, numpy as np\n"
        "args=sys.argv[1:]; a=np.load(args[1]); b=np.load(args[2])\n"
        "keys=[k for k in a.files if k in b.files]\n"
        "def same(k):\n"
        "    x,y=a[k],b[k]\n"
        "    return x.shape==y.shape and bool(np.isfinite(x).all()) and bool(np.isfinite(y).all()) and bool(np.allclose(x,y))\n"
        f"behaviour={behaviour!r}\n"
        "ok=all(same(k) for k in keys)\n"
        "if behaviour=='crash-negative' and not ok:\n"
        "    print('Traceback ... RuntimeError: crash', file=sys.stderr)\n"
        "    raise SystemExit(137)\n"
        "if '--save' in args:\n"
        "    with open(args[args.index('--save')+1],'w',newline='') as f:\n"
        "        w=csv.writer(f); w.writerow(['name','op','quant','pass','sim_cos','sim_euc','sqnr'])\n"
        "        for k in keys:\n"
        "            passed=(True if behaviour=='rc1-with-all-pass-report' else same(k))\n"
        "            w.writerow([k,'-','-',str(passed),1,1,133])\n"
        "if behaviour=='rc0-with-false-report': raise SystemExit(0)\n"
        "raise SystemExit(0 if ok else 1)\n", encoding="utf-8")
    env = sophon_subprocess_env({"python_path": sys.executable})
    ok, detail = _probe_npz_compare(sys.executable, str(tool), env, 10)
    assert ok is expected, detail


@pytest.mark.parametrize("requested,candidate_precision,supplemental", [
    ("fp32", "fp32", {"fixture": True}),
    ("fp16", "fp32", {"fixture": True}),
    ("fp32", "fp16", {"fixture": True}),
    ("fp16", "fp32", None),
])
def test_resume_rejects_wrong_precision_and_fp32_supplemental_promotion(monkeypatch, tmp_path, requested, candidate_precision, supplemental):
    import platform_core.deployment.sophon_checkpoint as checkpoint
    candidate = {"precision": candidate_precision}
    monkeypatch.setattr(checkpoint, "restore_bmodel_checkpoint", lambda *a, **k: (candidate, supplemental))
    monkeypatch.setattr(worker, "run_cmd", lambda *a, **k: pytest.fail("invalid precision must not run simulator or npz_tool"))
    with pytest.raises(worker.ConversionError) as error:
        worker.resume_sophon_bmodel(
            tmp_path / "model.onnx", tmp_path / "work", {}, {"precision": requested}, tmp_path / "log",
            toolchain={"tools": {}, "python_path": "python"}, resume={"path": str(tmp_path / "candidate"), "bmodel": "b", "job_id": "old", "attempt": 1},
            identity={}, job_id="new", attempt=1,
        )
    assert error.value.code == "SOPHON_BMODEL_CHECKPOINT_REJECTED"
    assert "FP16" in str(error.value) or "精度" in str(error.value)
