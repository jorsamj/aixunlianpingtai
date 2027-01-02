import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from platform_core.sophon_runtime import _probe_npz_compare, sophon_subprocess_env


@pytest.mark.skipif(os.name == "nt", reason="POSIX shebang/environment isolation test")
def test_sdk_bin_precedes_main_python_and_shebang_child_uses_sdk(tmp_path):
    sdk_bin = tmp_path / "sdk" / "bin"
    sdk_bin.mkdir(parents=True)
    marker = tmp_path / "sdk-python-used"
    fake_python = sdk_bin / "python3"
    fake_python.write_text(
        "#!/bin/sh\n"
        f"printf '%s' \"$0\" > {marker}\n"
        f"exec {sys.executable} \"$@\"\n",
        encoding="utf-8",
    )
    fake_python.chmod(fake_python.stat().st_mode | stat.S_IXUSR)
    tool = tmp_path / "sdk" / "tools" / "child.py"
    tool.parent.mkdir()
    tool.write_text("#!/usr/bin/env python3\nprint('sdk-child-ok')\n", encoding="utf-8")
    tool.chmod(tool.stat().st_mode | stat.S_IXUSR)
    main_bin = tmp_path / "main" / "bin"
    main_bin.mkdir(parents=True)
    main_python = main_bin / "python3"
    main_python.write_text("#!/bin/sh\nexit 91\n", encoding="utf-8")
    main_python.chmod(main_python.stat().st_mode | stat.S_IXUSR)
    resource = {"python_path": str(fake_python), "tool_root": str(tmp_path / "sdk")}
    env = sophon_subprocess_env(resource, base_env={"PATH": str(main_bin), "PYTHONHOME": "/bad", "PYTHONPATH": "/bad"})
    assert env["PATH"].split(os.pathsep)[0] == str(sdk_bin)
    assert "PYTHONHOME" not in env and "PYTHONPATH" not in env
    completed = subprocess.run([str(tool)], env=env, capture_output=True, text=True, timeout=10)
    assert completed.returncode == 0, completed.stderr
    assert "sdk-child-ok" in completed.stdout
    assert marker.read_text() == str(fake_python)


@pytest.mark.skipif(os.name == "nt", reason="POSIX bash env script test")
def test_sdk_env_script_is_sourced_without_mutating_platform_environment(tmp_path, monkeypatch):
    sdk_bin = tmp_path / "sdk" / "bin"
    sdk_bin.mkdir(parents=True)
    python = sdk_bin / "python3"
    python.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    python.chmod(python.stat().st_mode | stat.S_IXUSR)
    script = tmp_path / "sdk" / "set_env.sh"
    script.write_text("export SOPHON_LICENSE_FILE=/sdk/license\\nexport PATH=/sdk/extra:$PATH\\n", encoding="utf-8")
    monkeypatch.setenv("PYTHONHOME", "/platform/python-home")
    env = sophon_subprocess_env({"python_path": str(python), "env_script": str(script)})
    assert env["SOPHON_LICENSE_FILE"] == "/sdk/license"
    assert env["PATH"].split(os.pathsep)[0] == str(sdk_bin)
    assert os.environ["PYTHONHOME"] == "/platform/python-home"


def test_npz_tool_real_compare_and_missing_dependency_are_distinguished(tmp_path):
    env = sophon_subprocess_env({"python_path": sys.executable})
    good = tmp_path / "good_npz_tool.py"
    good.write_text(
        "#!/usr/bin/env python3\n"
        "import csv, numpy as np, sys\n"
        "args = sys.argv[1:]\n"
        "left = args[args.index('--npz1') + 1] if '--npz1' in args else args[1]\n"
        "right = args[args.index('--npz2') + 1] if '--npz2' in args else args[2]\n"
        "a, b = np.load(left), np.load(right)\n"
        "keys = [key for key in a.files if key in b.files]\n"
        "def passed(key):\n"
        "    x, y = a[key], b[key]\n"
        "    return x.shape == y.shape and bool(np.isfinite(x).all()) and bool(np.isfinite(y).all()) and bool(np.allclose(x, y))\n"
        "ok = bool(keys) and a.files == b.files and all(passed(key) for key in keys)\n"
        "if '--save' in args:\n"
        "    with open(args[args.index('--save') + 1], 'w', newline='') as stream:\n"
        "        writer = csv.writer(stream)\n"
        "        writer.writerow(['name', 'op', 'quant', 'pass', 'sim_cos', 'sim_euc', 'sqnr'])\n"
        "        for key in keys:\n"
        "            writer.writerow([key, '-', '-', str(passed(key)), 1, 1, 133])\n"
        "raise SystemExit(0 if ok else 1)\n",
        encoding="utf-8",
    )
    ok, detail = _probe_npz_compare(sys.executable, str(good), env, 10)
    assert ok is True, detail
    bad = tmp_path / "missing_npz_tool.py"
    bad.write_text("#!/usr/bin/env python3\nraise ModuleNotFoundError(\"No module named 'tqdm'\")\n", encoding="utf-8")
    ok, detail = _probe_npz_compare(sys.executable, str(bad), env, 10)
    assert ok is False
    assert "No module named 'tqdm'" in detail

def test_build_sophon_passes_isolated_env_to_every_tool(tmp_path, monkeypatch):
    import deployment_worker as worker
    source = tmp_path / "model.onnx"
    source.write_bytes(b"isolated-onnx")
    calls = []
    def run(argv, *args, **kwargs):
        calls.append(kwargs.get("env"))
        if "--mlir" in argv:
            Path(argv[argv.index("--mlir") + 1]).write_bytes(b"mlir")
        if "--model" in argv:
            Path(argv[argv.index("--model") + 1]).write_bytes(b"bmodel")
        if "--info" in argv:
            return "model chip: bm1688"
        return ""
    monkeypatch.setattr(worker, "run_cmd", run)
    environment = {
        "tools": {"model_transform": "transform.py", "model_deploy": "deploy.py", "model_tool": "model_tool"},
        "python_path": sys.executable, "version": "fixture", "chip_option": "--chip",
        "offline_reference_available": False,
    }
    worker.build_sophon(source, tmp_path, {}, {"chip": "bm1688", "precision": "fp16"},
                        None, tmp_path / "log", verified_toolchain=environment)
    assert len(calls) == 3
    expected_bin = str(Path(sys.executable).parent)
    assert all(env and env["PATH"].split(os.pathsep)[0] == expected_bin for env in calls)

def test_run_cmd_keeps_raw_log_and_prioritizes_real_error(tmp_path):
    import deployment_worker as worker
    log = tmp_path / "conversion.log"
    script = (
        "import sys\n"
        "print('\\r 10%|#         | 1/10\\r 90%|######### | 9/10\\r100%|##########| 10/10')\n"
        "print('\\b' * 40)\n"
        "print('Traceback (most recent call last):')\n"
        "print('ModuleNotFoundError: No module named \\'tqdm\\'')\n"
        "sys.exit(7)\n"
    )
    with pytest.raises(RuntimeError) as error:
        worker.run_cmd([sys.executable, "-c", script], tmp_path, log, timeout=10)
    message = str(error.value)
    assert "退出码 7" in message and "ModuleNotFoundError" in message
    assert "100%|" not in message
    raw = log.read_text(encoding="utf-8", errors="replace")
    assert "ModuleNotFoundError" in raw
    cleaned = worker.clean_conversion_log(raw)
    assert "ModuleNotFoundError" in cleaned and "100%|" not in cleaned
