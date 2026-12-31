import os
from pathlib import Path
import shutil
import subprocess
import venv

import pytest

from platform_core import cambricon_runtime
from platform_core.cambricon_artifact import MAGICMIND_OUTPUT_NAME


@pytest.fixture(scope="module")
def stub_sdk_python(tmp_path_factory):
    environment_dir = tmp_path_factory.mktemp("magicmind-sdk-stub")
    venv.EnvBuilder(with_pip=False).create(environment_dir)
    python = environment_dir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    site_packages = Path(subprocess.check_output(
        [str(python), "-I", "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"],
        text=True, timeout=15,
    ).strip())
    sdk = site_packages / "magicmind" / "python"
    runtime = sdk / "runtime"
    runtime.mkdir(parents=True)
    (runtime / "__init__.py").write_text(
        """import json
from pathlib import Path
from types import SimpleNamespace

ModelKind = SimpleNamespace(kOnnx='onnx')
DataType = SimpleNamespace(FLOAT32='float32', FLOAT16='float16')
model_bytes = b'MagicMind isolated entry stub'

def status(ok):
    return SimpleNamespace(ok=lambda: ok)

class BuilderConfig:
    def parse_from_string(self, config):
        payload = json.loads(config)
        return status(payload['precision_config']['precision_mode'] == 'force_float16'
                      and list(payload['archs'][0]) == ['mtp_372'])

class Network:
    get_input_count = get_output_count = lambda self: 1

    def get_input(self, index):
        return SimpleNamespace(set_data_type=lambda dtype: status(dtype == DataType.FLOAT16))

    get_output = get_input

class Builder:
    def build_model(self, name, network, config):
        return Model()

class Model:
    def __init__(self):
        self.types = [DataType.FLOAT16]

    def serialize_to_file(self, path):
        return status(Path(path).write_bytes(model_bytes) == len(model_bytes))

    def deserialize_from_file(self, path):
        data = Path(path).read_bytes()
        if data.startswith(b'legacy-fp32'):
            self.types = [DataType.FLOAT32]
            return status(len(data) > 0)
        return status(data == model_bytes)

    def get_input_dimensions(self):
        return [SimpleNamespace(GetDims=lambda: [1, 3, 640, 640])]

    def get_output_dimensions(self):
        return [SimpleNamespace(GetDims=lambda: [1, 5, 8400])]

    get_input_names = lambda self: ['images']
    get_output_names = lambda self: ['output0']
    get_input_data_types = lambda self: self.types
    get_output_data_types = lambda self: self.types
""", encoding="utf-8",
    )
    (runtime / "parser.py").write_text(
        """from pathlib import Path
from . import ModelKind, status

class Parser:
    def __init__(self, kind):
        assert kind == ModelKind.kOnnx

    def parse(self, network, source):
        return status(Path(source).read_bytes() == b'isolated ONNX stub')
""", encoding="utf-8",
    )
    (sdk / "cc").mkdir()
    (sdk / "cc" / "_pywrap_runtime.py").touch()
    distribution = site_packages / "magicmind-1.14.2.dist-info"
    distribution.mkdir()
    (distribution / "METADATA").write_text("Name: magicmind\nVersion: 1.14.2\n", encoding="utf-8")
    return python


@pytest.mark.parametrize("container_mode", [False, True], ids=["native", "container"])
def test_magicmind_sdk_entry_runs_as_isolated_script(tmp_path, stub_sdk_python, container_mode):
    # Match the installed entry: only the script is copied, with no platform
    # package at its destination. -I also excludes the working directory.
    entry = tmp_path / "entry.py"
    shutil.copyfile(cambricon_runtime.__file__, entry)
    source = tmp_path / "source.onnx"
    source.write_bytes(b"isolated ONNX stub")
    model = tmp_path / MAGICMIND_OUTPUT_NAME
    environment = os.environ.copy()
    environment[cambricon_runtime.CONTAINER_MODE_ENV] = "1" if container_mode else "0"

    receipts = []
    for action, paths in (("probe", ()), ("build", (source, model)), ("inspect", (model,))):
        completed = subprocess.run(
            [str(stub_sdk_python), "-I", str(entry), action, *map(str, paths)],
            cwd=tmp_path, env=environment, capture_output=True, text=True, timeout=15,
        )
        assert completed.returncode == 0, completed.stderr
        receipt = cambricon_runtime.read_receipt(completed.stdout)
        assert receipt["action"] == action
        assert receipt.get("container_mode", False) is container_mode
        receipts.append(receipt)

    assert len({receipt["fingerprint"] for receipt in receipts}) == 1
    assert model.name == "mlu370-s4-fp16.magicmind"
    assert model.read_bytes() == b"MagicMind isolated entry stub"
    inspection = receipts[-1]
    assert inspection["deserialized"] is True
    assert inspection["interface_contract"] == cambricon_runtime.HALF_INTERFACE_CONTRACT
    assert inspection["input_dtypes"] == inspection["output_dtypes"] == ["float16"]
    assert inspection["input_dtype"] == inspection["output_dtype"] == "float16"
    assert inspection["input_shape"] == [1, 3, 640, 640]
    assert inspection["output_shape"] == [1, 5, 8400]
    assert inspection["input_names"] == ["images"]
    assert inspection["output_names"] == ["output0"]
    assert all(receipt["profile"] == cambricon_runtime.PROFILE for receipt in receipts)
    assert all(receipt["compile_contract"] == cambricon_runtime.COMPILE_CONTRACT for receipt in receipts)

    # Historical FP32 models remain inspectable under the legacy contract, but
    # cannot satisfy the new HALF/HALF build inspection contract.
    legacy = tmp_path / "legacy-fp32.magicmind"
    legacy.write_bytes(b"legacy-fp32-model")
    completed = subprocess.run(
        [str(stub_sdk_python), "-I", str(entry), "inspect", str(legacy)],
        cwd=tmp_path, env=environment, capture_output=True, text=True, timeout=15,
    )
    assert completed.returncode == 0, completed.stderr
    legacy_receipt = cambricon_runtime.read_receipt(completed.stdout)
    assert legacy_receipt["interface_contract"] == cambricon_runtime.LEGACY_FP32_INTERFACE_CONTRACT
    assert legacy_receipt["input_dtypes"] == legacy_receipt["output_dtypes"] == ["float32"]
