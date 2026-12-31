import json
import sys
from pathlib import Path

import pytest

import deployment_worker as worker
from platform_core.conversion import validate_target, derive_version_conversion_defaults


@pytest.mark.parametrize("params", [{}, {"chip":"bm1690"}, {"chip":"bm1684x","precision":"fp32"},
    {"chip":"bm1688","batch":2}, {"chip":"bm1688","dynamic":True}, {"chip":"bm1688","num_core":2}])
def test_sophon_rejects_unsupported_or_implicit_target(params):
    with pytest.raises(ValueError):
        validate_target("sophon", params)


@pytest.mark.parametrize("chip", ["bm1684x", "BM1688"])
def test_sophon_normalizes_explicit_fp16_static_batch_one(chip):
    values = validate_target("sophon", {"chip":chip})
    assert values["chip"] == chip.lower()
    assert values["precision"] == "fp16" and values["batch"] == 1
    assert values["preprocessing"]["owner"] == "caller"


def test_sophon_pt_export_class_order_is_checked_before_compiler():
    trace = {"label_binding": {"status": "verified"}, "label_codes": ["smoke", "fire"]}
    assert worker.verify_sophon_pt_class_identity(trace, {"0": "smoke", "1": "fire"}, is_pt=True) == "matched"
    assert worker.verify_sophon_pt_class_identity(trace, None, is_pt=True) == "unavailable"
    with pytest.raises(worker.ConversionError) as raised:
        worker.verify_sophon_pt_class_identity(trace, {"0": "fire", "1": "smoke"}, is_pt=True)
    assert raised.value.code == "MODEL_CLASS_IDENTITY_MISMATCH"


def test_training_rectangle_remains_default_rectangle():
    values=derive_version_conversion_defaults({"training_lineage":{"parameters":{"actual":{"imgsz":[384,640]}}}})
    assert (values["input_height"], values["input_width"]) == (384,640)


def test_pt_export_uses_explicit_rectangle_without_interpolating_source(tmp_path, monkeypatch):
    source=tmp_path/"best'quoted.pt"; source.write_bytes(b"isolated-source")
    out=tmp_path/"out";out.mkdir()
    commands=[]
    def run(argv,*args,**kwargs):
        commands.append(argv)
        source.with_suffix(".onnx").write_bytes(b"isolated-export")
        return ""
    monkeypatch.setattr(worker,"run_cmd",run)
    worker.export_pt_to_onnx(source,out,{}, {"input_height":384,"input_width":640,"input_size":800},tmp_path/"log")
    script=commands[0][2]
    assert "imgsz=[384, 640]" in script
    assert str(source) not in script
    assert str(source) in commands[0][3:]


def test_pt_export_does_not_silently_reuse_old_onnx(tmp_path, monkeypatch):
    source = tmp_path / "model.pt"
    source.write_bytes(b"source")
    source.with_suffix(".onnx").write_bytes(b"stale")
    output = tmp_path / "out"
    output.mkdir()
    monkeypatch.setattr(worker, "run_cmd", lambda *args, **kwargs: "no new artifact")
    with pytest.raises(RuntimeError, match="拒绝复用旧产物"):
        worker.export_pt_to_onnx(source, output, {}, {}, tmp_path / "log")


def test_pt_export_uses_reported_artifact_instead_of_stale_name(tmp_path, monkeypatch):
    source = tmp_path / "model.pt"
    source.write_bytes(b"source")
    source.with_suffix(".onnx").write_bytes(b"stale")
    fresh = tmp_path / "model_alternative.onnx"
    output = tmp_path / "out"
    output.mkdir()
    def reported_export(*args, **kwargs):
        fresh.write_bytes(b"new-export")
        return f"__CONVERSION_ONNX_PATH__={fresh}\n"
    monkeypatch.setattr(worker, "run_cmd", reported_export)
    result = worker.export_pt_to_onnx(source, output, {}, {}, tmp_path / "log")
    assert result.read_bytes() == b"new-export"


def _onnx_identity(path, shape):
    import onnx
    from onnx import helper, TensorProto
    model=helper.make_model(helper.make_graph([helper.make_node("Identity",["images"],["output"])],"shape-test",
        [helper.make_tensor_value_info("images",TensorProto.FLOAT,shape)],
        [helper.make_tensor_value_info("output",TensorProto.FLOAT,shape)]),opset_imports=[helper.make_opsetid("",12)])
    model.ir_version=9
    onnx.save(model,str(path))


def test_sophon_rejects_onnx_shape_that_differs_from_compilation(tmp_path):
    path=tmp_path/"model.onnx";_onnx_identity(path,[1,3,640,640])
    with pytest.raises(worker.ConversionError,match="shape|尺寸"):
        worker.validate_onnx_runtime(path,{"kind":"sophon","chip":"bm1688","input_height":384,"input_width":640},tmp_path/"log")


def test_sophon_records_actual_onnx_rectangle(tmp_path):
    path=tmp_path/"model.onnx";_onnx_identity(path,[1,3,384,640])
    facts=worker.validate_onnx_runtime(path,{"kind":"sophon","chip":"bm1684x","input_height":384,"input_width":640},tmp_path/"log")
    assert facts["input_shapes"] == [[1,3,384,640]]



def test_sophon_preflight_missing_tools_is_classified_before_export(monkeypatch):
    monkeypatch.setattr(worker,"find_tpu_tools",lambda resource:(None,None,None))
    with pytest.raises(worker.ConversionError) as error:
        worker.preflight_vendor_tool("sophon", {"python_path":"/nonexistent/python"}, {"chip":"bm1684x"})
    assert error.value.code in {"TPU_MLIR_NOT_FOUND","TPU_MLIR_UNAVAILABLE"}


@pytest.mark.parametrize("chip", ["bm1684x", "bm1688"])
def test_sophon_build_checks_nonempty_artifact_and_does_not_fuse_preprocessing(tmp_path,monkeypatch,chip):
    source=tmp_path/"input.onnx";source.write_bytes(b"isolated-onnx")
    monkeypatch.setattr(worker,"find_tpu_tools",lambda resource:("transform.py","deploy.py",None))
    monkeypatch.setattr(worker,"require_sophon_toolchain",lambda *args,**kwargs:{"tools":{"model_transform":"transform.py","model_deploy":"deploy.py","model_tool":"model_tool"},"python_path":"python","version":"fixture"})
    commands=[]
    def run(argv,*args,**kwargs):
        commands.append(argv)
        if "--mlir" in argv and "--model_def" in argv:
            Path(argv[argv.index("--mlir")+1]).write_bytes(b"isolated-mlir")
        if "--model" in argv:
            Path(argv[argv.index("--model")+1]).write_bytes(b"")
        return ""
    monkeypatch.setattr(worker,"run_cmd",run)
    with pytest.raises((worker.ConversionError,ValueError), match="为空|empty"):
        worker.build_sophon(source,tmp_path,{}, {"chip":chip,"precision":"fp16","input_height":384,"input_width":640},None,tmp_path/"log")
    assert not any("--fuse_preprocess" in cmd for cmd in commands)
    assert not any("--mean" in cmd for cmd in commands)



def _tool_fixture(root, *, chips="bm1684x,bm1688,cv186x", broken=False):
    import sys
    tools={}
    for name in ("model_transform", "model_deploy", "model_tool", "run_calibration"):
        path=root/(name+".py")
        script="import sys,json; from pathlib import Path\na=sys.argv[1:]\n"
        if name == "model_deploy":
            script += f"if '--help' in a: print('--chip {{{chips}}} --quantize {{F16,INT8}}'); sys.exit({1 if broken else 0})\n"
            script += "if '--version' in a: print('TPU-MLIR 1.18.0-fixture'); sys.exit(0)\n"
            script += "Path(a[a.index('--model')+1]).write_bytes(b'isolated-bmodel-protocol-fixture')\n"
        elif name == "model_transform":
            script += "if '--help' in a: print('--model_def --input_shapes --mlir'); sys.exit(0)\n"
            script += "Path(a[a.index('--mlir')+1]).write_text('isolated-MLIR-protocol-fixture')\n"
        elif name == "model_tool":
            script += "if '--help' in a: print('Usage: model_tool --info model_file'); sys.exit(1)\n"
            script += "if '--version' in a: print('version 1.30.2'); sys.exit(0)\n"
            script += "print('chip: '+('BM1688' if 'bm1688' in a[-1] else 'BM1684X'))\n"
        else:
            script += "print('--dataset --input_num')\n"
        path.write_text(script,encoding="utf-8");tools[name+"_path"]=str(path)
    return {"python_path":sys.executable,**tools}


def _dated_sophon_probe_fixture(root, *, version="v1.30.2-20260831", reference_transform=True,
                                reference_deploy=True, skip_validation=True, runner=True,
                                runner_cli=True, npz=True, npz_fails=False, retention=False):
    """Small real subprocess fixture for probe-to-worker dated TPU-MLIR coverage."""
    import sys

    root.mkdir(parents=True, exist_ok=True)
    tools = {}
    transform_help = "--model_def --input_shapes --mlir"
    if reference_transform:
        transform_help += " --test_input --test_result"
    transform = root / "model_transform.py"
    transform.write_text("import sys\n"
        f"if '--help' in sys.argv[1:]: print({transform_help!r}); sys.exit(0)\n", encoding="utf-8")
    tools["model_transform_path"] = str(transform)
    deploy_help = "--chip {bm1684x,bm1688} --quantize {F16,F32,INT8}"
    if reference_deploy:
        deploy_help += " --test_input --test_reference"
    if skip_validation:
        deploy_help += " --skip_validation"
    if retention:
        deploy_help += " --gen_test_input"
    deploy = root / "model_deploy.py"
    deploy.write_text("import sys\n"
        f"if '--help' in sys.argv[1:]: print({deploy_help!r}); sys.exit(0)\n"
        f"if '--version' in sys.argv[1:]: print({('TPU-MLIR ' + version)!r}); sys.exit(0)\n",
        encoding="utf-8")
    tools["model_deploy_path"] = str(deploy)
    model_tool = root / "model_tool.py"
    model_tool.write_text("import sys\n"
        "if '--version' in sys.argv[1:]: print('version 1.30.2'); sys.exit(0)\n", encoding="utf-8")
    tools["model_tool_path"] = str(model_tool)
    if runner:
        runner_path = root / "model_runner.py"
        runner_help = "--input --model --output" if runner_cli else "--input --model"
        runner_path.write_text("import sys\n"
            f"if '--help' in sys.argv[1:]: print({runner_help!r}); sys.exit(0)\n", encoding="utf-8")
        tools["model_runner_path"] = str(runner_path)
    if npz:
        npz_tool = root / "npz_tool.py"
        if npz_fails:
            npz_tool.write_text("import sys\nsys.exit(1)\n", encoding="utf-8")
        else:
            npz_tool.write_text(
                "import csv, sys, numpy as np\n"
                "args=sys.argv[1:]; a=np.load(args[1]); b=np.load(args[2])\n"
                "keys=[k for k in a.files if k in b.files]\n"
                "def same(k): return a[k].shape==b[k].shape and bool(np.isfinite(a[k]).all()) and bool(np.isfinite(b[k]).all()) and bool(np.allclose(a[k],b[k]))\n"
                "ok=bool(keys) and a.files==b.files and all(same(k) for k in keys)\n"
                "if '--save' in args:\n"
                " with open(args[args.index('--save')+1],'w',newline='') as f:\n"
                "  w=csv.writer(f); w.writerow(['name','op','quant','pass','sim_cos','sim_euc','sqnr'])\n"
                "  for k in keys: w.writerow([k,'-','-',str(same(k)),1,1,133])\n"
                "raise SystemExit(0 if ok else 1)\n", encoding="utf-8")
        tools["npz_tool_path"] = str(npz_tool)
    return {"python_path": sys.executable, **tools}


@pytest.mark.parametrize("version, accepted", [
    ("1.30.2", True), ("v1.30.2", True), ("1.30.2-20260831", True), ("v1.30.2-20260831", True),
    ("v1.30.2-gecc9dd6-20260831", True), ("v1.30.2-gecc9dd6-20260831+custom", False),
    ("1.30.20", False), ("1.31.0", False), ("1.30.2.1", False), ("1.30.2-rc1", False),
    ("1.30.2-fixture", False),
    ("TPU-MLIR 1.30.2", False), ("1.30.2-20260831 extra", False), ("v1.30.2-2026083", False),
])
def test_sophon_1302_version_token_compatibility_is_exact(version, accepted):
    from platform_core.sophon_runtime import is_sophon_1302_compatible
    assert is_sophon_1302_compatible(version) is accepted


def test_sophon_dated_probe_preserves_full_version_and_enables_reference_split(tmp_path):
    from platform_core.sophon_runtime import probe_sophon_toolchain
    facts = probe_sophon_toolchain(_dated_sophon_probe_fixture(tmp_path))
    assert facts["available"], facts["error"]
    assert facts["version"] == "v1.30.2-20260831"
    assert facts["reference_supported"] is True
    assert facts["offline_reference_available"] is True
    assert facts["numeric_compare_verified"] is True
    assert facts["npz_tool_probe"] == "passed"
    assert facts["separate_bmodel_simulation"] is True
    assert facts["chip_capabilities"]["bm1684x"]["precisions"] == ["fp16", "fp32"]
    assert facts["chip_capabilities"]["bm1688"]["precisions"] == ["fp16", "fp32"]


@pytest.mark.parametrize("capability", [
    "reference_transform", "reference_deploy", "skip_validation", "runner", "runner_cli", "npz",
])
def test_sophon_dated_probe_requires_each_split_capability(tmp_path, capability):
    from platform_core.sophon_runtime import probe_sophon_toolchain
    facts = probe_sophon_toolchain(_dated_sophon_probe_fixture(tmp_path, **{capability: False}))
    if capability == "npz":
        assert facts["version"] == "v1.30.2-20260831"
        assert facts["reference_supported"] is True
        assert facts["offline_reference_available"] is False
        assert facts["numeric_compare_verified"] is False
        assert facts["npz_tool_probe"] != "passed"
        return
    assert facts["available"], facts["error"]
    assert facts["version"] == "v1.30.2-20260831"
    if capability in {"reference_transform", "reference_deploy"}:
        assert facts["reference_supported"] is False
        assert facts["offline_reference_available"] is False
        assert facts["numeric_compare_verified"] is False
    assert facts["separate_bmodel_simulation"] is (capability not in {"skip_validation", "runner"})
    if capability == "runner_cli":
        # Probe checks tool presence; build_sophon must still check the actual runner CLI.
        assert facts["separate_bmodel_simulation"] is True


def test_sophon_dated_probe_npz_failure_does_not_fall_through(tmp_path):
    from platform_core.sophon_runtime import probe_sophon_toolchain
    facts = probe_sophon_toolchain(_dated_sophon_probe_fixture(tmp_path, npz_fails=True))
    assert facts["version"] == "v1.30.2-20260831"
    assert facts["reference_supported"] is True
    assert facts["offline_reference_available"] is False
    assert facts["numeric_compare_verified"] is False
    assert facts["numeric_compare_status"] == "SUPPORTED_PROBE_FAILED"
    assert facts["npz_tool_probe"] == "unknown_cli"


def test_sophon_probe_executes_tools_and_limits_advertised_chips(tmp_path):
    from platform_core.sophon_runtime import probe_sophon_toolchain
    facts=probe_sophon_toolchain(_tool_fixture(tmp_path))
    assert facts["available"] and facts["version"] == "1.18.0-fixture"
    assert facts["supported_chips"] == ["bm1684x","bm1688"]
    assert facts["supported_precisions"] == ["fp16"]
    assert facts["calibration_available"]
    assert facts["offline_reference_available"] is False


def test_sophon_compiler_passes_official_reference_flags_when_sdk_supports_them(tmp_path, monkeypatch):
    import numpy as np

    source = tmp_path / "input.onnx"
    _onnx_identity(source, [1, 3, 32, 32])
    environment = {"tools": {"model_transform": "transform.py", "model_deploy": "deploy.py", "model_tool": "model_tool"},
                   "python_path": "python", "version": "fixture", "chip_option": "--chip",
                   "offline_reference_available": True, "offline_compare_all_available": True}

    def sample(_onnx, out, _height, _width):
        path = out / "input.npz"
        np.savez(path, images=np.ones((1, 3, 32, 32), dtype=np.float32))
        return path

    commands = []
    observed_timeouts = []

    def run(argv, *args, **kwargs):
        commands.append(argv)
        observed_timeouts.append(kwargs.get("timeout"))
        if "--test_result" in argv:
            np.savez(Path(argv[argv.index("--test_result") + 1]), output=np.ones((1, 3, 32, 32), dtype=np.float32))
        if "--mlir" in argv and "--model_def" in argv:
            Path(argv[argv.index("--mlir") + 1]).write_bytes(b"mlir")
        if "--model" in argv:
            Path(argv[argv.index("--model") + 1]).write_bytes(b"bmodel")
        if "--info" in argv:
            return "model chip: bm1688"
        return ""

    monkeypatch.setattr(worker, "_sophon_offline_reference_input", sample)
    monkeypatch.setattr(worker, "run_cmd", run)
    result = worker.build_sophon(source, tmp_path, {}, {"chip": "bm1688", "input_height": 32,
        "input_width": 32, "precision": "fp16", "timeout": 1}, None, tmp_path / "log",
        verified_toolchain=environment)
    assert result.is_file()
    # Legacy params.timeout=1 no longer sets any execution deadline for
    # compile, inspect or comparison stages.
    assert observed_timeouts and all(value is None for value in observed_timeouts)
    assert "--test_input" in commands[0] and "--test_result" in commands[0]
    assert "--test_input" in commands[1] and "--test_reference" in commands[1]
    assert "--compare_all" not in commands[1]  # SDK capability alone must not expand the publishing gate.
    receipt = json.loads((tmp_path / "sophon_validation.json").read_text(encoding="utf-8"))
    assert receipt["model_validation_status"] == "incomplete"
    assert receipt["compiler_numeric_status"] == "passed_synthetic_reference"
    assert receipt["offline_reference"]["comparison_scope"] == "outputs_only"
    assert receipt["offline_reference"]["compare_all"] is False
    assert len(receipt["offline_reference"]["input"]["sha256"]) == 64


def test_sophon_compiler_reference_failure_is_not_published(tmp_path, monkeypatch):
    import numpy as np

    source = tmp_path / "input.onnx"
    _onnx_identity(source, [1, 3, 32, 32])
    environment = {"tools": {"model_transform": "transform.py", "model_deploy": "deploy.py", "model_tool": "model_tool"},
                   "python_path": "python", "offline_reference_available": True}

    def sample(_onnx, out, _height, _width):
        path = out / "input.npz"
        np.savez(path, images=np.ones((1, 3, 32, 32), dtype=np.float32))
        return path

    def run(argv, *args, **kwargs):
        if "--model_def" in argv:
            Path(argv[argv.index("--mlir") + 1]).write_bytes(b"mlir")
            np.savez(Path(argv[argv.index("--test_result") + 1]),
                     output=np.ones((1, 3, 32, 32), dtype=np.float32))
        if "--model" in argv:
            raise RuntimeError("compiler comparison mismatch")
        return ""

    monkeypatch.setattr(worker, "_sophon_offline_reference_input", sample)
    monkeypatch.setattr(worker, "run_cmd", run)
    with pytest.raises(worker.ConversionError) as raised:
        worker.build_sophon(source, tmp_path, {}, {"chip": "bm1688", "input_height": 32,
            "input_width": 32, "precision": "fp16"}, None, tmp_path / "log", verified_toolchain=environment)
    assert raised.value.code == "SOPHON_OFFLINE_REFERENCE_FAILED"
    assert not list(tmp_path.glob("*.bmodel"))


def test_resume_sophon_bmodel_ignores_legacy_params_timeout(tmp_path, monkeypatch):
    import numpy as np
    from platform_core.conversion import file_record
    import platform_core.deployment.sophon_checkpoint as checkpoint
    import platform_core.deployment.sophon_numeric as numeric

    work = tmp_path / "work"
    work.mkdir()
    files = {}
    for name in ("model.bmodel", "tpu.npz", "top.npz", "input.npz"):
        path = work / name
        path.write_bytes(b"resume-fixture-" + name.encode())
        files[name] = path
    onnx_path = work / "model.onnx"
    _onnx_identity(onnx_path, [1, 3, 32, 32])
    files["model.onnx"] = onnx_path
    candidate = {
        "precision": "fp16",
        "artifact": file_record(files["model.bmodel"]),
        "tpu_reference": file_record(files["tpu.npz"]),
        "top_reference": file_record(files["top.npz"]),
        "input": file_record(files["input.npz"]),
        "onnx": file_record(files["model.onnx"]),
    }
    monkeypatch.setattr(checkpoint, "restore_bmodel_checkpoint",
                        lambda *a, **k: (candidate, None))
    monkeypatch.setattr(worker, "inspect_sophon_model",
                        lambda *a, **k: (candidate["artifact"], "BMODEL chip: bm1688"))
    monkeypatch.setattr(numeric, "compare_sophon_outputs",
                        lambda *a, **k: ({"report": True}, {"mapping": True}))
    monkeypatch.setattr(worker, "compare_sophon_simulation",
                        lambda *a, **k: ({"report": True}, {"mapping": True}))
    observed_timeouts = []

    def run_cmd(cmd, *a, **k):
        observed_timeouts.append(k.get("timeout"))
        if "--output" in cmd:
            target = Path(cmd[cmd.index("--output") + 1])
            np.savez(target, output=np.ones((1, 3, 32, 32), dtype=np.float32))
        return ""

    monkeypatch.setattr(worker, "run_cmd", run_cmd)
    result = worker.resume_sophon_bmodel(
        files["model.onnx"], work, {}, {"chip": "bm1688", "precision": "fp16", "timeout": 1},
        tmp_path / "log",
        toolchain={"tools": {"model_tool": "m", "model_runner": "r"},
                   "python_path": sys.executable},
        resume={"path": str(tmp_path / "candidate"), "bmodel": "digest",
                "job_id": "old", "attempt": 1},
        identity={}, job_id="new", attempt=2,
    )
    assert result.is_file()
    # Legacy params.timeout=1 does not set any deadline for inspection,
    # simulation or comparison in the resumed BModel path.
    assert observed_timeouts and all(value is None for value in observed_timeouts)


def test_sophon_comparison_diagnostic_opt_in_requires_sdk_support(tmp_path):
    source = tmp_path / "input.onnx"
    source.write_bytes(b"test")
    environment = {"tools": {"model_transform": "x", "model_deploy": "y", "model_tool": "z"},
                   "python_path": "python", "offline_reference_available": False,
                   "offline_compare_all_available": False}
    with pytest.raises(worker.ConversionError) as raised:
        worker.build_sophon(source, tmp_path, {}, {"chip": "bm1688", "precision": "fp16",
            "sophon_compare_all": True, "input_height": 32, "input_width": 32},
            None, tmp_path / "log", verified_toolchain=environment)
    assert raised.value.code == "SOPHON_COMPARE_ALL_UNAVAILABLE"


@pytest.mark.parametrize("message, code", [
    ("CompilerError: unsupported operator ConvTranspose", "SOPHON_DEPLOY_FAILED"),
    ("npz_tool.py compare: output not pass tolerance", "SOPHON_OFFLINE_REFERENCE_FAILED"),
    ("compiler comparison mismatch", "SOPHON_OFFLINE_REFERENCE_FAILED"),
])
def test_sophon_deploy_error_classification_does_not_blame_numeric_unconditionally(message, code):
    failure = worker.classify_sophon_deploy_failure(RuntimeError(message), reference_available=True)
    assert failure.code == code


def test_sophon_deploy_without_reference_does_not_claim_numeric_comparison():
    failure = worker.classify_sophon_deploy_failure(RuntimeError("unsupported op"), reference_available=False)
    assert failure.code == "SOPHON_DEPLOY_FAILED"


def test_sophon_deploy_timeout_is_distinct_from_numeric_failure():
    import subprocess
    failure = worker.classify_sophon_deploy_failure(
        subprocess.TimeoutExpired(["model_deploy.py"], 15), reference_available=True)
    assert failure.code == "SOPHON_DEPLOY_TIMEOUT"


def test_sophon_command_timeout_survives_worker_wrapper(tmp_path, monkeypatch):
    import subprocess
    from platform_core.deployment import sophon_process

    def time_out(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], kwargs["timeout"], output=b"Create Core")

    monkeypatch.setattr(worker.subprocess, "run", time_out)
    def stage_timeout(argv, *, timeout, on_line, **kwargs):
        on_line("Create Core")
        raise sophon_process.StageTimeout(argv, timeout, output=b"Create Core")

    monkeypatch.setattr(sophon_process, "run_stage", stage_timeout)
    log = tmp_path / "convert.log"
    with pytest.raises(worker.ConversionCommandTimeout) as raised:
        worker.run_cmd(["model_deploy.py"], tmp_path, log, timeout=15, stage="Sophon model_deploy")
    failure = worker.classify_sophon_deploy_failure(raised.value, reference_available=True)
    assert failure.code == "SOPHON_DEPLOY_TIMEOUT"
    assert "Create Core" in log.read_text(encoding="utf-8")


def test_sophon_probe_existing_but_broken_tools_are_unavailable(tmp_path):
    from platform_core.sophon_runtime import probe_sophon_toolchain
    facts=probe_sophon_toolchain(_tool_fixture(tmp_path,broken=True))
    assert not facts["available"] and facts["error_code"] == "TPU_MLIR_UNAVAILABLE"
    assert facts["supported_chips"] == []
    assert "model_deploy" in facts["error"]


def test_sophon_probe_requires_configured_python_even_if_tools_exist(tmp_path):
    from platform_core.sophon_runtime import probe_sophon_toolchain
    resource=_tool_fixture(tmp_path);resource.pop("python_path")
    facts=probe_sophon_toolchain(resource)
    assert not facts["available"] and "python_path" in facts["error"]


@pytest.mark.parametrize("chip", ["bm1684x","bm1688"])
def test_sophon_worker_isolated_tool_protocol_records_manifest_and_unverified_state(tmp_path,monkeypatch,chip):
    from platform_core.conversion import sha256_file
    from platform_core.deployment.conversion_tasks import conversion_outcome
    from platform_core.task_runtime import TaskStatus
    # These scripts implement the tool process protocol, not the TPU compiler.
    # The ONNX checker/runtime and subprocess/file identity checks are real.
    resource=_tool_fixture(tmp_path)
    source=tmp_path/"model.onnx";_onnx_identity(source,[1,3,384,640])
    trace={"version_id":"v1","sha256":sha256_file(source),"label_codes":["smoke","fire"]}
    job={"id":"isolated-"+chip,"target":"sophon","source_path":str(source),"source_trace":trace,
         "resource":resource,"params":{"chip":chip,"input_height":384,"input_width":640}}
    (tmp_path/"job.json").write_text(json.dumps(job))
    monkeypatch.setattr("sys.argv",["deployment_worker.py","--job-dir",str(tmp_path)])
    probes=[];require=worker.require_sophon_toolchain
    def record_probe(*args,**kwargs):
        probes.append(True);return require(*args,**kwargs)
    monkeypatch.setattr(worker,"require_sophon_toolchain",record_probe)
    worker.main()
    assert len(probes)==1
    finished=json.loads((tmp_path/"job.json").read_text(encoding="utf-8"))
    manifest=json.loads((tmp_path/"artifacts/manifest.json").read_text(encoding="utf-8"))
    assert finished["status"] == "done" and finished["validation_status"] == "converted_unverified"
    assert conversion_outcome(finished) is TaskStatus.BLOCKED_BY_HARDWARE
    assert manifest["target"]["chip"] == chip
    assert finished["execution_evidence"] == manifest["execution_evidence"]
    evidence = manifest["execution_evidence"]
    assert evidence["compiler_precision"] == "F16"
    assert evidence["compiler_numeric_status"] == "unavailable"  # Stub SDK did not advertise reference checks.
    assert evidence["deployment_contract_status"] == "incomplete"  # Historical fixture has no trusted binding evidence.
    assert manifest["inference_contract"]["caller_acknowledged"] is False
    assert manifest["inference_contract"]["output_decoder"] == "unverified_external"
    assert evidence["artifact_precision"] is None
    assert evidence["onnx_export"] == "reused_existing_onnx"
    assert manifest["source"] == trace
    assert manifest["onnx"]["input_shapes"] == [[1,3,384,640]]
    assert manifest["tool"]["version"] == "1.18.0-fixture"
    assert manifest["sophon_validation"]["structure"] == "passed" and not manifest["hardware_verified"]
    record=next(row for row in manifest["outputs"] if row["name"].endswith(".bmodel"))
    model=tmp_path/"artifacts"/record["name"]
    assert record["sha256"] == sha256_file(model) and record["size_bytes"] == model.stat().st_size > 0
    log=(tmp_path/"convert.log").read_text(encoding="utf-8")
    assert "--chip "+chip in log and "--input_shapes" in log
    assert "--mean" not in log and "--fuse_preprocess" not in log
    assert "--info " in log and record["name"] in log
    # The real producer path must seal identity only after inference_contract
    # exists; the persisted manifest has to match its own recorded digest.
    from datetime import datetime
    from platform_core.conversion import verify_source_manifest_digest
    integrity = verify_source_manifest_digest(manifest)
    assert integrity["valid"] is True, integrity["reason"]
    assert manifest["manifest_integrity"]["status"] == "digest_recorded"
    assert "inference_contract" in manifest and manifest["inference_contract"]["schema_version"] == 1
    assert finished["manifest_digest"] == manifest["manifest_digest"]
    assert finished["manifest_integrity"] == manifest["manifest_integrity"]
    assert evidence["manifest_digest"] == manifest["manifest_digest"]
    # A completion time is only trusted when it carries a real timezone.
    completed = datetime.fromisoformat(manifest["completed_at"])
    assert completed.tzinfo is not None
    assert finished["finished_at"] == finished["conversion_finished_at"] == manifest["completed_at"]
    assert datetime.fromisoformat(finished["finished_at"]).tzinfo is not None


def test_sophon_worker_failure_never_publishes_stale_bmodel(tmp_path,monkeypatch):
    resource=_tool_fixture(tmp_path)
    source=tmp_path/"model.onnx";_onnx_identity(source,[1,3,384,640])
    tools=tmp_path/"model_deploy.py"
    tools.write_text(tools.read_text(encoding="utf-8")+"\nraise RuntimeError('isolated compile failure')\n")
    job={"id":"failed-fixture","target":"sophon","source_path":str(source),"resource":resource,
         "params":{"chip":"bm1688","input_height":384,"input_width":640}}
    (tmp_path/"job.json").write_text(json.dumps(job))
    monkeypatch.setattr("sys.argv",["deployment_worker.py","--job-dir",str(tmp_path)])
    with pytest.raises(RuntimeError,match="命令执行失败"):
        worker.main()
    finished=json.loads((tmp_path/"job.json").read_text(encoding="utf-8"))
    assert finished["status"] == "failed"
    assert not list((tmp_path/"artifacts").glob("*.bmodel"))


@pytest.mark.parametrize("version_output", ["1.30.2", "version 1.30.2-20251020", "TPU-MLIR version 1.30.2"])
def test_sophon_model_tool_official_cli_uses_version_not_help(tmp_path, version_output):
    import subprocess
    from platform_core.sophon_runtime import probe_sophon_toolchain, tool_argv
    resource = _tool_fixture(tmp_path)
    path = Path(resource["model_tool_path"])
    calls = tmp_path / "model-tool-calls.jsonl"
    path.write_text("import sys,json\nfrom pathlib import Path\n"
        + f"with Path({str(calls)!r}).open('a',encoding='utf-8') as f: f.write(json.dumps(sys.argv[1:])+'\\n')\n"
        + f"if sys.argv[1:] == ['--version']: print({version_output!r}); sys.exit(0)\n"
        + "print('Usage: model_tool --info model_file'); sys.exit(1)\n", encoding="utf-8")
    actual_help = subprocess.run(tool_argv(resource["python_path"], "model_tool", str(path), "--help"), capture_output=True)
    assert actual_help.returncode != 0 and b"Usage:" in actual_help.stdout
    calls.unlink()
    facts = probe_sophon_toolchain(resource)
    assert facts["available"], facts["error"]
    assert facts["supported_chips"] == ["bm1684x", "bm1688"] and facts["supported_precisions"] == ["fp16"]
    assert [json.loads(line) for line in calls.read_text(encoding="utf-8").splitlines()] == [["--version"]]


@pytest.mark.parametrize("output,exit_code", [("", 0), ("version unknown", 0),
    ("Usage: model_tool --info model_file 1.30.2", 0), ("not a tool", 0),
    ("error loading shared library 1.30.2", 0), ("version 1.30.2", 1), ("version 1.30.2", 139)])
def test_sophon_model_tool_rejects_invalid_version_or_nonzero_exit(tmp_path, output, exit_code):
    from platform_core.sophon_runtime import probe_sophon_toolchain
    resource = _tool_fixture(tmp_path)
    Path(resource["model_tool_path"]).write_text(f"import sys\nprint({output!r})\nsys.exit({exit_code})\n", encoding="utf-8")
    facts = probe_sophon_toolchain(resource)
    assert not facts["available"] and facts["error_code"] == "TPU_MLIR_UNAVAILABLE"
    assert "model_tool" in facts["error"] and "--version" in facts["error"]
    assert facts["supported_chips"] == [] and facts["supported_precisions"] == []


@pytest.mark.parametrize("failure", ["timeout", "oserror", "signal"])
def test_sophon_model_tool_probe_process_errors_remain_unavailable(tmp_path, monkeypatch, failure):
    import subprocess
    import platform_core.sophon_runtime as runtime
    resource = _tool_fixture(tmp_path)
    real_run = subprocess.run
    def run(argv, **kwargs):
        if str(resource["model_tool_path"]) in argv:
            if failure == "timeout": raise subprocess.TimeoutExpired(argv, kwargs["timeout"])
            if failure == "oserror": raise OSError("model_tool executable format error")
            return subprocess.CompletedProcess(argv, -11, stdout="version 1.30.2", stderr="segmentation fault")
        return real_run(argv, **kwargs)
    monkeypatch.setattr(runtime.subprocess, "run", run)
    facts = runtime.probe_sophon_toolchain(resource, timeout=1)
    assert not facts["available"] and facts["error_code"] == "TPU_MLIR_UNAVAILABLE"
    assert facts["supported_chips"] == []


def test_sophon_model_tool_missing_is_not_found(tmp_path, monkeypatch):
    from platform_core.sophon_runtime import probe_sophon_toolchain
    resource = _tool_fixture(tmp_path)
    Path(resource["model_tool_path"]).unlink()
    monkeypatch.setenv("PATH", "")
    facts = probe_sophon_toolchain(resource)
    assert not facts["available"] and facts["error_code"] == "TPU_MLIR_NOT_FOUND"
    assert "model_tool" in facts["error"]


@pytest.mark.parametrize("inspection,exit_code", [("chip: BM1684X", 0), ("invalid BMODEL", 1)])
def test_sophon_model_tool_version_success_does_not_replace_artifact_info_check(tmp_path, inspection, exit_code):
    resource = _tool_fixture(tmp_path)
    Path(resource["model_tool_path"]).write_text("import sys\n"
        + "if sys.argv[1:] == ['--version']: print('version 1.30.2'); sys.exit(0)\n"
        + f"print({inspection!r}); sys.exit({exit_code})\n", encoding="utf-8")
    source = tmp_path / "model.onnx"
    source.write_bytes(b"isolated-onnx-already-checked-by-caller")
    with pytest.raises((worker.ConversionError, RuntimeError), match="芯片|命令执行失败"):
        worker.build_sophon(source, tmp_path, resource, {"chip":"bm1688","precision":"fp16"}, None, tmp_path / "log")
    assert not (tmp_path / "sophon_validation.json").exists()


@pytest.mark.parametrize("banner", ["v1.30.2-20260831", "TPU-MLIR v1.30.2-20260831"])
def test_sophon_probe_preserves_full_v_prefixed_version(tmp_path, banner):
    from platform_core.sophon_runtime import probe_sophon_toolchain
    resource = _tool_fixture(tmp_path)
    path = Path(resource["model_deploy_path"])
    path.write_text(path.read_text(encoding="utf-8").replace("TPU-MLIR 1.18.0-fixture", banner), encoding="utf-8")
    facts = probe_sophon_toolchain(resource)
    assert facts["available"], facts["error"]
    assert facts["version"] == "v1.30.2-20260831"


@pytest.mark.parametrize("kind,precision,half", [("onnx","fp16",True),("onnx","fp32",False),("sophon","fp16",False)])
def test_onnx_export_precision_is_explicit_and_separate_from_compiler(tmp_path,monkeypatch,kind,precision,half):
    source=tmp_path/"model.pt";source.write_bytes(b"isolated")
    output=tmp_path/"out";output.mkdir()
    commands=[]
    monkeypatch.setattr(worker,"find_ultra_python",lambda resource:"python")
    def run(argv,*args,**kwargs):
        commands.append(argv);source.with_suffix(".onnx").write_bytes(b"exported")
    monkeypatch.setattr(worker,"run_cmd",run)
    worker.export_pt_to_onnx(source,output,{}, {"kind":kind,"precision":precision,"input_height":384,"input_width":640}, tmp_path/"log")
    script=commands[0][2]
    assert f"half={half}" in script
    assert "imgsz=[384, 640]" in script


@pytest.mark.parametrize("precision,mode", [("fp32","force_fp32"),("fp16","allow_fp32_to_fp16")])
def test_ascend_command_uses_validated_precision_mode(tmp_path,monkeypatch,precision,mode):
    source=tmp_path/"input.onnx";source.write_bytes(b"isolated")
    monkeypatch.setattr(worker,"which",lambda candidates:"atc")
    commands=[]
    def run(argv,*args,**kwargs):
        commands.append(argv)
        prefix=next(arg.split("=",1)[1] for arg in argv if arg.startswith("--output="))
        Path(prefix+".om").write_bytes(b"compiled-protocol")
    monkeypatch.setattr(worker,"run_cmd",run)
    worker.build_ascend(source,tmp_path,{}, {"precision":precision,"soc_version":"Ascend310P3","input_height":384,"input_width":640},tmp_path/"log")
    assert "--precision_mode="+mode in commands[0]
    assert "--input_shape=images:1,3,384,640" in commands[0]


def test_onnx_fp16_request_cannot_succeed_with_only_fp32_tensors(tmp_path):
    source=tmp_path/"model.onnx";_onnx_identity(source,[1,3,384,640])
    with pytest.raises(worker.ConversionError,match="ONNX.*precision"):
        worker.validate_onnx_runtime(source,{"input_height":384,"input_width":640},tmp_path/"log",expected_precision="fp16")


@pytest.mark.parametrize("kind", ["rockchip","ascend","tensorrt"])
def test_vendor_worker_rejects_static_onnx_shape_mismatch_before_compile(tmp_path,kind):
    source=tmp_path/"model.onnx";_onnx_identity(source,[1,3,384,640])
    with pytest.raises(worker.ConversionError,match="input shape"):
        worker.validate_onnx_runtime(source,{"kind":kind,"input_height":800,"input_width":800},tmp_path/"log")

def test_sophon_supported_numeric_reference_probe_failure_fails_closed(tmp_path):
    import deployment_worker as worker
    source = tmp_path / "input.onnx"
    source.write_bytes(b"model")
    environment = {
        "tools": {"model_transform": "transform.py", "model_deploy": "deploy.py", "model_tool": "model_tool"},
        "python_path": "python", "reference_supported": True,
        "offline_reference_available": False, "numeric_compare_verified": False,
        "numeric_compare_status": "SUPPORTED_PROBE_FAILED",
    }
    with pytest.raises(worker.ConversionError) as raised:
        worker.build_sophon(
            source, tmp_path, {},
            {"chip": "bm1688", "input_height": 32, "input_width": 32, "precision": "fp16"},
            None, tmp_path / "log", verified_toolchain=environment,
        )
    assert raised.value.code == "SOPHON_NUMERIC_PROBE_FAILED"
