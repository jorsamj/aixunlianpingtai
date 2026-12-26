from datetime import datetime, timezone
import hashlib
import json
import sys

import pytest

import app as api
from platform_core import cambricon_runtime as mm
from platform_core.conversion_environment_discovery import _from_resource
from platform_core.deployment.conversion_tasks import conversion_outcome
from platform_core.model_artifacts import ModelArtifactRepository, delivery_artifact_quality_preflight
from tests.api.test_conversion_portable_contract import FakeTransport, _patch_creation, _source


def probe_fixture():
    return {"available": True, "version": mm.VERSION, "profile": mm.PROFILE, "fingerprint": "a" * 64}


def write_isolated_onnx(path, *, output_shape=mm.OUTPUT_SHAPE, task="detect"):
    import onnx
    from onnx import TensorProto, helper

    graph = helper.make_graph(
        [helper.make_node("ConstantOfShape", ["shape"], ["output0"])],
        "isolated_fp32_contract",
        [helper.make_tensor_value_info("images", TensorProto.FLOAT, mm.INPUT_SHAPE)],
        [helper.make_tensor_value_info("output0", TensorProto.FLOAT, output_shape)],
        [helper.make_tensor("shape", TensorProto.INT64, [3], output_shape)],
    )
    model = helper.make_model(graph, ir_version=7, opset_imports=[helper.make_opsetid("", 12)])
    helper.set_model_props(model, {"task": task, "description": "YOLO11s test graph", "names": "{0: 'car'}"})
    onnx.save_model(model, path)


def test_mlu370_uses_the_same_evidence_for_detection_preview_and_durable_admission(tmp_path, monkeypatch):
    model, jobs, _, repository = _patch_creation(monkeypatch, tmp_path, FakeTransport(result={}))
    selected = model
    monkeypatch.setattr(api, "_resolve_deploy_source", lambda *args: {**_source(selected), "kind": "algorithm_version"})
    catalog_owner = ModelArtifactRepository(tmp_path)
    catalog = catalog_owner.conversion_catalog()
    catalog["vendors"].append({"id": "cam", "name": "寒武纪", "template_id": "cambricon"})
    catalog["chips"].append({"id": "s4", "vendor_id": "cam", "name": "MLU370-S4",
                             "code": "MLU370-S4", "sdk_code": "mtp_372", "constraint_id": ""})
    catalog_owner.save_conversion_catalog(catalog, expected_revision=catalog["revision"])
    monkeypatch.setattr(mm, "probe_toolchain", probe_fixture)
    resource = api._detect_local_deploy_resource({"id": "magicmind", "name": "MagicMind",
                                                 "mode": "local", "kind": "cambricon"})
    assert _from_resource(resource, datetime.now(timezone.utc))["selectable"]
    selected_resource = resource
    monkeypatch.setattr(api, "_deploy_resource_by_id", lambda _: dict(selected_resource))
    monkeypatch.setattr(api, "_read_deploy_resource_snapshot", lambda: [dict(selected_resource)])
    request = {"source_id": "version::algorithm-a::version-1", "resource_id": "magicmind", "target": "cambricon",
               "params": {"local_vendor_id": "cam", "local_chip_id": "s4"}}
    preview = api.v39_resolve_conversion("p1", api.DeployJobReq(**request))
    assert preview["ready"] and preview["allowed_precisions"] == ["fp16"]
    assert preview["params"]["chip"] == mm.BOARD and preview["params"]["mlu_arch"] == mm.ARCH
    assert preview["params"]["input_width"] == 640 and preview["params"]["batch"] == 1
    bad = api.DeployJobReq(**{**request, "params": {**request["params"], "input_size": 1280}})
    with pytest.raises(api.HTTPException) as invalid:
        api.v39_create_deploy_job("p1", bad)
    assert invalid.value.status_code == 400
    assert not jobs and not repository.created

    selected_resource = dict(resource, cambricon_probe={})
    assert not api.v39_resolve_conversion("p1", api.DeployJobReq(**request))["ready"]
    with pytest.raises(api.HTTPException):
        api.v39_create_deploy_job("p1", api.DeployJobReq(**request))
    assert not jobs and not repository.created

    selected_resource = resource
    for name, shape, task, message in (
        ("multi-class.onnx", [1, 6, 8400], "detect", "FP32"),
        ("wrong-task.onnx", mm.OUTPUT_SHAPE, "segment", "Detect"),
    ):
        selected = tmp_path / name
        write_isolated_onnx(selected, output_shape=shape, task=task)
        preview = api.v39_resolve_conversion("p1", api.DeployJobReq(**request))
        assert preview["ready"] is False and message in " ".join(preview["errors"])
        with pytest.raises(api.HTTPException) as invalid_source:
            api.v39_create_deploy_job("p1", api.DeployJobReq(**request))
        assert invalid_source.value.status_code == 400 and message in invalid_source.value.detail
        assert not jobs and not repository.created

    selected = tmp_path / "single-class.onnx"
    write_isolated_onnx(selected)
    assert api.v39_resolve_conversion("p1", api.DeployJobReq(**request))["ready"] is True
    selected = model
    response = api.v39_create_deploy_job("p1", api.DeployJobReq(**request))
    assert response["ok"] and len(repository.created) == 1
    assert repository.created[0].resource_key == "conversion:magicmind-local"
    assert response["job"]["params"]["profile_id"] == mm.PROFILE


@pytest.mark.parametrize("sdk_result", ["valid", "no_output", "different_environment"])
def test_magicmind_worker_records_reloaded_model_and_keeps_board_gate(tmp_path, monkeypatch, sdk_result):
    import deployment_worker as worker

    source = tmp_path / "source.onnx"
    write_isolated_onnx(source)
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    labels = ["car"]
    schema = [{"class_id": 0, "code": "car"}]
    def hash_json(value):
        return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                         separators=(",", ":")).encode()).hexdigest()
    trace = {"sha256": digest, "algorithm_id": "a", "version_id": "v", "label_codes": labels,
             "label_schema": schema, "label_binding": {
                 "status": "verified", "source_sha256": digest, "algorithm_id": "a", "version_id": "v",
                 "class_ids": [0], "class_count": 1, "mapping_sha256": hash_json(labels),
                 "schema_sha256": hash_json(schema),
             }}
    job_file = tmp_path / "job.json"
    job_file.write_text(json.dumps({"id": "isolated", "target": "cambricon", "source_path": str(source),
                                    "source_meta": {"algorithm_id": "a", "version_id": "v"}, "source_trace": trace,
                                    "params": {"chip": mm.BOARD}, "resource": {"mode": "local",
                                        "cambricon_probe": probe_fixture(), "supported_chips": [mm.BOARD],
                                        "supported_precisions": ["fp16"],
                                        "chip_capabilities": {mm.BOARD: {"precisions": ["fp16"]}}}}),
                        encoding="utf-8")
    monkeypatch.setattr(mm, "probe_toolchain", probe_fixture)
    monkeypatch.setattr(mm, "configured_python", lambda: sys.executable)
    commands = []

    def sdk_fixture(command, cwd, log_file, **kwargs):
        action = command[3]
        commands.append(action)
        facts = {**probe_fixture(), "action": action}
        if action == "build":
            assert command[-2].endswith("magicmind-input.onnx")
            if sdk_result != "no_output":
                (cwd / "mlu370-s4-fp16.mm_model").write_bytes(b"isolated MagicMind SDK stub")
        else:
            assert action == "inspect"
            facts.update(deserialized=True, input_shape=mm.INPUT_SHAPE, output_shape=mm.OUTPUT_SHAPE)
            if sdk_result == "different_environment":
                facts["fingerprint"] = "b" * 64
        return mm.SDK_RECEIPT + json.dumps(facts)

    monkeypatch.setattr(worker, "run_cmd", sdk_fixture)
    monkeypatch.setattr(sys, "argv", ["deployment_worker.py", "--job-dir", str(tmp_path)])
    if sdk_result != "valid":
        with pytest.raises(worker.ConversionError, match="MagicMind"):
            worker.main()
        failure = json.loads(job_file.read_text(encoding="utf-8"))
        assert failure["status"] == "failed" and failure["error_code"] == "MAGICMIND_CONTRACT_REJECTED"
        assert not (tmp_path / "artifacts" / "mlu370-s4-fp16.mm_model").exists()
        assert not (tmp_path / "artifacts" / "manifest.json").exists()
        return
    worker.main()
    job = json.loads(job_file.read_text(encoding="utf-8"))
    assert commands == ["build", "inspect"]
    assert job["execution_evidence"]["magicmind"]["deserialized"] is True
    assert job["runtime_verified"] is False
    assert conversion_outcome(job).value == "BLOCKED_BY_HARDWARE"
    artifact = tmp_path / "artifacts" / "mlu370-s4-fp16.mm_model"
    assert artifact.is_file()
    quality = delivery_artifact_quality_preflight(
        data_dir=tmp_path, artifact={"target": "cambricon", "source_path": str(artifact),
                                    "sha256": hashlib.sha256(artifact.read_bytes()).hexdigest()})
    assert quality["formal_activation_eligible"] is quality["attachment_delivery_allowed"] is False
    assert "CAMBRICON_FORMAL_DELIVERY_UNAVAILABLE" in quality["reasons"]
