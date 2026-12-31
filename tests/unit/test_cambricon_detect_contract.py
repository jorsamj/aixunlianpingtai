import hashlib
import json

import numpy as np
import onnx
import pytest
from onnx import TensorProto, helper

from platform_core import cambricon_runtime as mm
from platform_core import detect_contract


def _labels(count):
    codes = [f"class{i}" for i in range(count)]
    schema = [{"class_id": i, "code": code} for i, code in enumerate(codes)]
    return codes, schema


def _trace(digest_hex, codes, schema, *, mismatch_order=False):
    mapping = hashlib.sha256(json.dumps(codes, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
    schema_hash = hashlib.sha256(json.dumps(
        sorted(schema, key=lambda row: row["class_id"]), ensure_ascii=False,
        sort_keys=True, separators=(",", ":"),
    ).encode()).hexdigest()
    binding_codes = list(reversed(codes)) if mismatch_order else list(codes)
    return {
        "sha256": digest_hex, "algorithm_id": "a", "version_id": "v",
        "label_codes": codes, "label_schema": schema,
        "label_binding": {
            "status": "verified", "source_sha256": digest_hex, "algorithm_id": "a",
            "version_id": "v", "class_ids": list(range(len(codes))),
            "class_count": len(codes), "mapping_sha256": mapping,
            "schema_sha256": schema_hash,
        },
        "label_codes_observed": binding_codes,
    }


def _detect_model(path, *, classes=1, shape=(640, 640), output_shape=None, description="YOLO11s Detect",
                  task="detect", names=None, input_name="images", output_name="output0",
                  end2end=False, nms=False, dynamic=False):
    if output_shape is None:
        output_shape = [1, 4 + classes, 8400 if shape == (640, 640) else 13125]
    if names is None:
        names = "{" + ", ".join(f"{i}: 'class{i}'" for i in range(classes)) + "}"
    nodes = []
    if nms:
        nodes.append(helper.make_node("NonMaxSuppression", ["a", "b", "c", "d"], ["nms"]))
    nodes.append(helper.make_node("ConstantOfShape", ["shape"], [output_name]))
    input_value = helper.make_tensor_value_info(input_name, TensorProto.FLOAT, [1, 3, shape[0], shape[1]])
    if dynamic:
        input_value = helper.make_tensor_value_info(input_name, TensorProto.FLOAT, ["batch", 3, shape[0], shape[1]])
    graph = helper.make_graph(
        nodes, "detect", [input_value],
        [helper.make_tensor_value_info(output_name, TensorProto.FLOAT, output_shape)],
        [helper.make_tensor("shape", TensorProto.INT64, [3], output_shape)],
    )
    model = helper.make_model(graph, ir_version=7, opset_imports=[helper.make_opsetid("", 12)])
    props = {"task": task, "description": description, "names": names}
    if end2end:
        props["end2end"] = "True"
    helper.set_model_props(model, props)
    onnx.save_model(model, str(path))
    return path


def _nonfinite_detect_model(path):
    output_shape = [1, 5, 8400]
    graph = helper.make_graph(
        [helper.make_node("ConstantOfShape", ["shape"], ["zeros"]),
         helper.make_node("Div", ["zeros", "zeros"], ["output0"])],
        "detect_non_finite",
        [helper.make_tensor_value_info("images", TensorProto.FLOAT, [1, 3, 640, 640])],
        [helper.make_tensor_value_info("output0", TensorProto.FLOAT, output_shape)],
        [helper.make_tensor("shape", TensorProto.INT64, [3], output_shape)],
    )
    model = helper.make_model(graph, ir_version=7, opset_imports=[helper.make_opsetid("", 12)])
    helper.set_model_props(model, {"task": "detect", "description": "YOLO11s Detect",
                                   "names": "{0: 'class0'}"})
    onnx.save_model(model, str(path))
    return path


def _ort_model(path, *, classes=3, extent=800, input_name="input", output_name="predictions"):
    output_shape = [1, 4 + classes, 13125 if extent == 800 else 8400]
    graph = helper.make_graph(
        [helper.make_node("ConstantOfShape", ["shape"], [output_name])],
        "detect", [helper.make_tensor_value_info(input_name, TensorProto.FLOAT, [1, 3, extent, extent])],
        [helper.make_tensor_value_info(output_name, TensorProto.FLOAT, output_shape)],
        [helper.make_tensor("shape", TensorProto.INT64, [3], output_shape)],
    )
    model = helper.make_model(graph, ir_version=7, opset_imports=[helper.make_opsetid("", 12)])
    names = "{" + ", ".join(f"{i}: 'class{i}'" for i in range(classes)) + "}"
    helper.set_model_props(model, {"task": "detect", "description": "YOLO11m Detect 800", "names": names})
    onnx.save_model(model, str(path))
    return path


@pytest.mark.parametrize("scale", ["n", "s", "m", "l", "x"])
def test_yolo11_all_scales_are_supported_by_contract(tmp_path, scale):
    path = _detect_model(tmp_path / f"yolo11{scale}.onnx", description=f"YOLO11{scale} Detect")
    model = onnx.load(str(path), load_external_data=False)
    contract = detect_contract.build_detect_contract(
        model, source_trace=_trace("a" * 64, *_labels(1)), labels=["class0"], imported=True,
    )
    assert contract["family"] == "yolo11" and contract["scale"] == scale
    assert contract["input"]["shape"] == [1, 3, 640, 640]
    assert contract["output"]["shape"] == [1, 5, 8400]
    assert contract["allowed_combinations"]["board"] == "mlu370"
    assert contract["allowed_combinations"]["arch"] == "mtp_372"
    assert contract["allowed_combinations"]["compatible_boards"] == [
        "mlu370-s4", "mlu370-s8", "mlu370-x4", "mlu370-x8",
    ]
    assert contract["input"]["dtype"] == contract["output"]["dtype"] == "float32"
    assert contract["allowed_combinations"]["compiled_model_interface"] == {
        "contract": mm.HALF_INTERFACE_CONTRACT,
        "input_dtypes": ["float16"], "output_dtypes": ["float16"],
    }


def test_multi_class_800_and_custom_tensor_names_are_bound_to_labels(tmp_path):
    codes, schema = _labels(3)
    trace = _trace("a" * 64, codes, schema)
    path = _ort_model(tmp_path / "multi.onnx", classes=3, extent=800)
    model = onnx.load(str(path), load_external_data=False)
    contract = detect_contract.build_detect_contract(
        model, source_trace=trace, input_shape=[1, 3, 800, 800], imported=True,
    )
    assert contract["input"] == {"name": "input", "shape": [1, 3, 800, 800],
                                 "dtype": "float32", "layout": "NCHW"}
    assert contract["output"]["name"] == "predictions"
    assert contract["output"]["shape"] == [1, 7, 13125]
    assert contract["output"]["layout"] == "BCN" and contract["class_count"] == 3
    assert contract["labels"] == codes

    work = tmp_path / "work"; work.mkdir()
    facts = mm.prepare_compiler_input(
        path, work / "magicmind-input.onnx", source_trace=trace,
        verify_onnx_origin=True, params={"input_size": 800},
    )
    assert facts["input_shape"] == [1, 3, 800, 800]
    assert facts["output_shape"] == [1, 7, 13125]
    assert facts["input_name"] == "input" and facts["output_name"] == "predictions"
    assert facts["labels"] == codes and facts["class_count"] == 3
    assert facts["selected_input"] == "optimized_basic_derivative"
    assert facts["detect_contract_sha256"] == facts["detect_contract"]["contract_sha256"]


@pytest.mark.parametrize("variant,needle", [
    ("yolo26", "YOLO26"),
    ("pose", "Detect"),
    ("segment", "Detect"),
    ("end2end", "NMS"),
    ("nms", "NMS"),
    ("dynamic", "动态"),
    ("ambiguous", "歧义"),
    ("wrong_class_count", "类别数"),
])
def test_invalid_detect_combinations_are_rejected_with_reason(tmp_path, variant, needle):
    codes, schema = _labels(1)
    trace = _trace("a" * 64, codes, schema)
    kwargs = {}
    if variant == "yolo26":
        kwargs["description"] = "YOLO26s Detect"
    elif variant in {"pose", "segment"}:
        kwargs["task"] = variant
    elif variant == "end2end":
        kwargs["end2end"] = True
    elif variant == "nms":
        kwargs["nms"] = True
    elif variant == "dynamic":
        kwargs["dynamic"] = True
    elif variant == "ambiguous":
        kwargs["output_shape"] = [1, 5, 5]
    else:
        kwargs["output_shape"] = [1, 7, 8400]
    path = _detect_model(tmp_path / f"{variant}.onnx", **kwargs)
    model = onnx.load(str(path), load_external_data=False)
    with pytest.raises(ValueError, match=needle):
        detect_contract.build_detect_contract(model, source_trace=trace, imported=True)


def test_wrong_label_binding_and_order_are_rejected(tmp_path):
    codes, schema = _labels(2)
    path = _detect_model(tmp_path / "multi.onnx", classes=2)
    model = onnx.load(str(path), load_external_data=False)
    bad_order_path = _detect_model(tmp_path / "bad-order.onnx", classes=2,
                                   names="{0: 'class1', 1: 'class0'}")
    bad_order_model = onnx.load(str(bad_order_path), load_external_data=False)
    bad_order = _trace("a" * 64, codes, schema)
    with pytest.raises(ValueError, match="类别"):
        detect_contract.build_detect_contract(bad_order_model, source_trace=bad_order, imported=True)
    bad_hash = _trace("a" * 64, codes, schema)
    bad_hash["label_binding"]["mapping_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="摘要"):
        detect_contract.build_detect_contract(model, source_trace=bad_hash, imported=True)
    bad_source = _trace("a" * 64, codes, schema)
    bad_source["label_binding"]["source_sha256"] = "b" * 64
    with pytest.raises(ValueError, match="类别|绑定"):
        detect_contract.build_detect_contract(model, source_trace=bad_source, imported=True)


def test_onnx_optimization_numeric_difference_falls_back_to_original_with_warning(tmp_path, monkeypatch):
    codes, schema = _labels(1)
    trace = _trace("a" * 64, codes, schema)
    path = _detect_model(tmp_path / "detect.onnx", classes=1)
    work = tmp_path / "work"; work.mkdir()
    destination = work / "magicmind-input.onnx"
    original_bytes = path.read_bytes()
    # Force the equivalence comparison to report a pure numeric difference
    # while the optimization artifact itself remains structurally valid.
    real_allclose = np.allclose
    monkeypatch.setattr(np, "allclose", lambda *args, **kwargs: False)
    facts = mm.prepare_compiler_input(
        path, destination, source_trace=trace, verify_onnx_origin=True,
        params={"input_size": 640},
    )
    monkeypatch.setattr(np, "allclose", real_allclose)
    assert facts["optimization_status"] == "failed_fallback_original"
    assert facts["selected_input"] == "original_onnx_fallback"
    assert facts["fallback_reason"]
    assert facts["numeric_differences"]
    assert facts["sample_count"] == 3 and facts["planned_sample_count"] == 3
    assert facts["comparisons_executed"] == 3
    assert facts["comparison_status"] == "completed_with_differences"
    first = facts["numeric_differences"][0]
    assert first["status"] == "failed"
    assert first["metric"] == "onnx_optimization_max_abs_error"
    assert first["actual"] >= 0
    assert first["reference_threshold"] == 0.001
    assert first["details"]["comparisons_executed"] == 3
    assert first["details"]["comparison_status"] == "completed_with_differences"
    assert destination.read_bytes() == original_bytes


def test_original_non_finite_output_blocks_compilation_without_fallback(tmp_path):
    codes, schema = _labels(1)
    trace = _trace("a" * 64, codes, schema)
    path = _nonfinite_detect_model(tmp_path / "nan.onnx")
    destination = tmp_path / "work" / "magicmind-input.onnx"
    destination.parent.mkdir()
    with pytest.raises(ValueError, match="原始 ONNX.*非有限|NaN/Inf"):
        mm.prepare_compiler_input(
            path, destination, source_trace=trace, verify_onnx_origin=True,
            params={"input_size": 640},
        )
    assert not destination.exists()


def test_only_optimized_non_finite_falls_back_to_verified_original(tmp_path, monkeypatch):
    import onnxruntime as ort
    codes, schema = _labels(1)
    trace = _trace("a" * 64, codes, schema)
    path = _detect_model(tmp_path / "detect.onnx", classes=1)
    destination = tmp_path / "work" / "magicmind-input.onnx"
    destination.parent.mkdir()
    original_bytes = path.read_bytes()
    real_session = ort.InferenceSession

    class NonFiniteOptimizedSession:
        def __init__(self, model, sess_options=None, providers=None):
            self._inner = real_session(model, sess_options=sess_options, providers=providers)
            self._path = str(model)
            self._optimized = bool(getattr(sess_options, "optimized_model_filepath", ""))

        def get_inputs(self):
            return self._inner.get_inputs()

        def get_outputs(self):
            return self._inner.get_outputs()

        def run(self, output_names, feeds):
            result = self._inner.run(output_names, feeds)
            if self._path == str(destination):
                return [np.full_like(result[0], np.nan)]
            return result

    monkeypatch.setattr(ort, "InferenceSession", NonFiniteOptimizedSession)
    facts = mm.prepare_compiler_input(
        path, destination, source_trace=trace, verify_onnx_origin=True,
        params={"input_size": 640},
    )
    assert facts["selected_input"] == "original_onnx_fallback"
    assert facts["optimization_status"] == "failed_fallback_original"
    assert facts["sample_count"] == 3 and facts["comparisons_executed"] == 3
    assert facts["comparison_status"] == "completed_with_differences"
    first = facts["numeric_differences"][0]
    assert first["metric"] == "onnx_optimization_non_finite"
    assert first["details"]["comparisons_executed"] == 3
    assert destination.read_bytes() == original_bytes


def test_optimization_structure_failure_skips_comparison_and_reports_not_executed(tmp_path, monkeypatch):
    codes, schema = _labels(1)
    trace = _trace("a" * 64, codes, schema)
    path = _detect_model(tmp_path / "detect.onnx", classes=1)
    destination = tmp_path / "work" / "magicmind-input.onnx"
    destination.parent.mkdir()
    original_bytes = path.read_bytes()
    real_build = detect_contract.build_detect_contract
    calls = {"derivative": 0}

    def reject_derivative_structure(model, **kwargs):
        if kwargs.get("runtime_derivative") is True:
            calls["derivative"] += 1
            if calls["derivative"] == 1:
                raise ValueError("结构合同损坏")
        return real_build(model, **kwargs)

    monkeypatch.setattr(detect_contract, "build_detect_contract", reject_derivative_structure)
    facts = mm.prepare_compiler_input(
        path, destination, source_trace=trace, verify_onnx_origin=True,
        params={"input_size": 640},
    )
    assert facts["selected_input"] == "original_onnx_fallback"
    assert facts["optimization_status"] == "failed_fallback_original"
    assert facts["sample_count"] == 0 and facts["planned_sample_count"] == 3
    assert facts["comparisons_executed"] == 0
    assert facts["comparison_status"] == "not_executed"
    assert "未执行" in facts["fallback_reason"]
    first = facts["numeric_differences"][0]
    assert first["metric"] == "onnx_optimization_contract_rejected"
    assert first["details"]["comparisons_executed"] == 0
    assert first["details"]["planned_sample_count"] == 3
    assert first["details"]["comparison_status"] == "not_executed"
    assert "未执行" in first["message"]
    assert destination.read_bytes() == original_bytes


def test_compile_model_binds_contract_and_rejects_inspect_contract_mismatch(tmp_path, monkeypatch):
    codes, schema = _labels(2)
    trace = _trace("a" * 64, codes, schema)
    source = _detect_model(tmp_path / "detect.onnx", classes=2)
    work1 = tmp_path / "work1"; work1.mkdir()
    monkeypatch.setattr(mm, "_execution_mode", lambda: "native_python")
    monkeypatch.setattr(mm, "configured_python", lambda: "/usr/bin/python")
    monkeypatch.setattr(mm, "read_receipt", lambda stdout: json.loads(stdout))
    inspect_facts = {"action": "inspect", "fingerprint": "a" * 64, "deserialized": True,
                     "interface_contract": mm.HALF_INTERFACE_CONTRACT,
                     "input_dtypes": ["float16"], "output_dtypes": ["float16"],
                     "input_dtype": "float16", "output_dtype": "float16",
                     "input_shape": [1, 3, 640, 640], "output_shape": [1, 6, 8400],
                     "input_names": ["images"], "output_names": ["output0"]}
    build_facts = {"action": "build", "fingerprint": "a" * 64}

    def fake_run(command, *args, **kwargs):
        action = command[3]
        if action == "build":
            (work1 / "mlu370-s4-fp16.magicmind").write_bytes(b"mm-model")
            return json.dumps(build_facts)
        return json.dumps(inspect_facts)

    resource = {"cambricon_probe": {"fingerprint": "a" * 64, "mode": "native_python"}}
    output, derivative, facts = mm.compile_model(
        source, work1, resource, trace, fake_run, verify_onnx_origin=True,
        params={"input_size": 640},
    )
    assert output.read_bytes() == b"mm-model"
    assert facts["detect_contract"]["class_count"] == 2
    assert facts["contract_sha256"] == facts["detect_contract"]["contract_sha256"]
    assert facts["onnx_equivalence"]["labels"] == codes
    assert facts["hardware_verified"] is False
    assert facts["interface_contract"] == mm.HALF_INTERFACE_CONTRACT
    assert facts["input_dtypes"] == facts["output_dtypes"] == ["float16"]

    # Inspect receipt shape/name mismatch is rejected, even when deserialization succeeded.
    work2 = tmp_path / "work2"; work2.mkdir()
    mismatch = {**inspect_facts, "input_shape": [1, 3, 800, 800]}
    def fake_run2(command, *args, **kwargs):
        if command[3] == "build":
            (work2 / "mlu370-s4-fp16.magicmind").write_bytes(b"mm-model")
            return json.dumps(build_facts)
        return json.dumps(mismatch)
    with pytest.raises(ValueError, match="反序列化回执"):
        mm.compile_model(source, work2, resource, trace, fake_run2,
                         verify_onnx_origin=True, params={"input_size": 640})

    # Historical FP32 model inspect receipts cannot satisfy a new HALF/HALF build.
    work3 = tmp_path / "work3"; work3.mkdir()
    legacy_types = {**inspect_facts, "interface_contract": mm.LEGACY_FP32_INTERFACE_CONTRACT,
                    "input_dtypes": ["float32"], "output_dtypes": ["float32"]}
    def fake_run3(command, *args, **kwargs):
        if command[3] == "build":
            (work3 / "mlu370-s4-fp16.magicmind").write_bytes(b"mm-model")
            return json.dumps(build_facts)
        return json.dumps(legacy_types)
    with pytest.raises(ValueError, match="反序列化回执"):
        mm.compile_model(source, work3, resource, trace, fake_run3,
                         verify_onnx_origin=True, params={"input_size": 640})
