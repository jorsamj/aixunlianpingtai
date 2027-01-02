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


def write_isolated_onnx(path, *, output_shape=mm.OUTPUT_SHAPE, task="detect", names="{0: 'car'}",
                        input_shape=mm.INPUT_SHAPE, input_name="images", output_name="output0"):
    import onnx
    from onnx import TensorProto, helper

    graph = helper.make_graph(
        [helper.make_node("ConstantOfShape", ["shape"], [output_name])],
        "isolated_fp32_contract",
        [helper.make_tensor_value_info(input_name, TensorProto.FLOAT, input_shape)],
        [helper.make_tensor_value_info(output_name, TensorProto.FLOAT, output_shape)],
        [helper.make_tensor("shape", TensorProto.INT64, [3], output_shape)],
    )
    model = helper.make_model(graph, ir_version=7, opset_imports=[helper.make_opsetid("", 12)])
    helper.set_model_props(model, {"task": task, "description": "YOLO11s test graph", "names": names})
    onnx.save_model(model, path)


def _legacy_cambricon_api_fixture(tmp_path, monkeypatch, chips):
    model, jobs, _, repository = _patch_creation(monkeypatch, tmp_path, FakeTransport(result={}))
    source = tmp_path / "legacy-source.onnx"
    write_isolated_onnx(source)
    monkeypatch.setattr(api, "_resolve_deploy_source",
                        lambda *args: {**_source(source), "kind": "algorithm_version"})
    catalog_owner = ModelArtifactRepository(tmp_path)
    catalog = catalog_owner.conversion_catalog()
    catalog["vendors"].append({"id": "cam", "name": "寒武纪", "template_id": "cambricon"})
    catalog["chips"].extend(chips)
    catalog_owner.save_conversion_catalog(catalog, expected_revision=catalog["revision"])
    monkeypatch.setattr(mm, "probe_toolchain", probe_fixture)
    resource = api._detect_local_deploy_resource({"id": "magicmind", "name": "MagicMind",
                                                 "mode": "local", "kind": "cambricon"})
    monkeypatch.setattr(api, "_deploy_resource_by_id", lambda _: dict(resource))
    monkeypatch.setattr(api, "_read_deploy_resource_snapshot", lambda: [dict(resource)])
    return jobs, repository


def test_legacy_cambricon_chip_only_requests_match_exact_dictionary_before_family_fallback(tmp_path, monkeypatch):
    jobs, repository = _legacy_cambricon_api_fixture(tmp_path, monkeypatch, [
        {"id": "new", "vendor_id": "cam", "name": "MLU370", "code": "mlu370",
         "sdk_code": "mlu370", "enabled": True},
        {"id": "s4", "vendor_id": "cam", "name": "MLU370-S4", "code": "MLU370-S4",
         "sdk_code": "mtp_372", "enabled": True},
    ])

    def preview(params):
        return api.v39_resolve_conversion("p1", api.DeployJobReq(
            source_id="version::algorithm-a::version-1", target="cambricon",
            resource_id="magicmind", params=params,
        ))

    for requested, expected_id in (
        ("mlu370", "new"), ("MLU370", "new"),
        ("mlu370-s4", "s4"), ("MLU370_S4", "s4"),
    ):
        result = preview({"chip": requested})
        assert result["ready"] is True, result
        assert result["params"]["local_vendor_id"] == "cam"
        assert result["params"]["local_chip_id"] == expected_id
        assert result["params"]["chip"] == result["params"]["sdk_chip_code"] == "mlu370"
        assert result["params"]["mlu_arch"] == "mtp_372"

    # Explicit dictionary IDs continue to resolve exactly by ID.
    explicit_old = preview({"local_vendor_id": "cam", "local_chip_id": "s4"})
    assert explicit_old["ready"] is True
    assert explicit_old["params"]["local_chip_id"] == "s4"
    assert explicit_old["params"]["chip"] == "mlu370"
    explicit_new = preview({"local_vendor_id": "cam", "local_chip_id": "new"})
    assert explicit_new["ready"] is True
    assert explicit_new["params"]["local_chip_id"] == "new"

    for rejected in ("mtp_372", "mlu590", "unknown"):
        assert preview({"chip": rejected})["ready"] is False

    created = []
    for request_id, requested in (("conv_exact_new_1", "mlu370"),
                                  ("conv_exact_s4_1", "MLU370-S4")):
        response = api.v39_create_deploy_job("p1", api.DeployJobReq(
            source_id="version::algorithm-a::version-1", target="cambricon",
            resource_id="magicmind", params={"chip": requested}, request_id=request_id,
        ))
        created.append(response["job"])
        assert response["ok"] and response["job"]["request_id"] == request_id
    assert [job["params"]["local_chip_id"] for job in created] == ["new", "s4"]
    for job in created:
        assert job["params"]["chip"] == job["params"]["sdk_chip_code"] == "mlu370"
        assert job["params"]["mlu_arch"] == "mtp_372"
    assert len(repository.created) == 2 and len(jobs) == 2


def test_legacy_cambricon_chip_only_aliases_fall_back_to_single_old_s4_entry(tmp_path, monkeypatch):
    jobs, repository = _legacy_cambricon_api_fixture(tmp_path, monkeypatch, [
        {"id": "s4", "vendor_id": "cam", "name": "MLU370-S4", "code": "MLU370-S4",
         "sdk_code": "mtp_372", "enabled": True},
    ])
    for requested in ("mlu370", "mlu370-s8", "mlu370-x4", "mlu370-x8"):
        result = api.v39_resolve_conversion("p1", api.DeployJobReq(
            source_id="version::algorithm-a::version-1", target="cambricon",
            resource_id="magicmind", params={"chip": requested},
        ))
        assert result["ready"] is True, (requested, result)
        assert result["params"]["local_chip_id"] == "s4"
        assert result["params"]["chip"] == result["params"]["sdk_chip_code"] == "mlu370"
        assert result["params"]["mlu_arch"] == "mtp_372"
    response = api.v39_create_deploy_job("p1", api.DeployJobReq(
        source_id="version::algorithm-a::version-1", target="cambricon",
        resource_id="magicmind", params={"chip": "mlu370-x8"}, request_id="conv_fallback_x8_1",
    ))
    assert response["ok"]
    assert response["job"]["params"]["local_chip_id"] == "s4"
    assert response["job"]["params"]["chip"] == response["job"]["params"]["sdk_chip_code"] == "mlu370"
    assert response["job"]["params"]["mlu_arch"] == "mtp_372"
    assert len(repository.created) == 1 and len(jobs) == 1


def test_legacy_cambricon_chip_only_ambiguity_rejects_without_guessing(tmp_path, monkeypatch):
    _jobs, repository = _legacy_cambricon_api_fixture(tmp_path, monkeypatch, [
        {"id": "exact-a", "vendor_id": "cam", "name": "MLU370-S4", "code": "mlu370-s4",
         "sdk_code": "mtp_372", "enabled": True},
        {"id": "exact-b", "vendor_id": "cam", "name": "MLU370-X4", "code": "mlu370-x4",
         "sdk_code": "MLU370_S4", "enabled": True},
        {"id": "new", "vendor_id": "cam", "name": "MLU370", "code": "mlu370",
         "sdk_code": "mlu370", "enabled": True},
    ])
    for requested in ("mlu370_s4", "mlu370-x8"):
        result = api.v39_resolve_conversion("p1", api.DeployJobReq(
            source_id="version::algorithm-a::version-1", target="cambricon",
            resource_id="magicmind", params={"chip": requested},
        ))
        assert result["ready"] is False, (requested, result)
        assert result["status"] == "not_convertible"
        message = " ".join(result["errors"])
        assert "local_vendor_id" in message and "local_chip_id" in message
        with pytest.raises(api.HTTPException) as rejected:
            api.v39_create_deploy_job("p1", api.DeployJobReq(
                source_id="version::algorithm-a::version-1", target="cambricon",
                resource_id="magicmind", params={"chip": requested},
                request_id=f"conv_ambiguous_{requested.replace('-', '_').replace('_', '')}",
            ))
        assert rejected.value.status_code == 400
        assert "local_vendor_id" in rejected.value.detail and "local_chip_id" in rejected.value.detail
    assert not repository.created


def test_legacy_cambricon_chip_only_matching_excludes_disabled_and_other_vendors(tmp_path, monkeypatch):
    _jobs, repository = _legacy_cambricon_api_fixture(tmp_path, monkeypatch, [
        {"id": "active-new", "vendor_id": "cam", "name": "MLU370", "code": "mlu370",
         "sdk_code": "mlu370", "enabled": True},
        {"id": "disabled-s4", "vendor_id": "cam", "name": "MLU370-S4", "code": "mlu370-s4",
         "sdk_code": "mtp_372", "enabled": False},
        {"id": "rk-mlu", "vendor_id": "rk", "name": "MLU370-S4", "code": "mlu370-s4",
         "sdk_code": "mlu370-s4", "enabled": True},
    ])
    for requested in ("mlu370-s4", "mlu370-x8"):
        result = api.v39_resolve_conversion("p1", api.DeployJobReq(
            source_id="version::algorithm-a::version-1", target="cambricon",
            resource_id="magicmind", params={"chip": requested},
        ))
        assert result["ready"] is True, (requested, result)
        assert result["params"]["local_vendor_id"] == "cam"
        assert result["params"]["local_chip_id"] == "active-new"
        assert result["params"]["chip"] == "mlu370"
    unknown = api.v39_resolve_conversion("p1", api.DeployJobReq(
        source_id="version::algorithm-a::version-1", target="cambricon",
        resource_id="magicmind", params={"chip": "mlu590"},
    ))
    assert unknown["ready"] is False
    assert not repository.created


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
    assert preview["params"]["chip"] == mm.TARGET_CHIP and preview["params"]["sdk_chip_code"] == mm.TARGET_CHIP
    assert preview["params"]["mlu_arch"] == mm.ARCH
    assert preview["params"]["local_chip_id"] == "s4"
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

    selected_resource = dict(resource, cambricon_probe={
        **resource["cambricon_probe"], "profile": "magicmind-mlu370-s4-fp16-v1",
    })
    stale = api.v39_resolve_conversion("p1", api.DeployJobReq(**request))
    assert stale["ready"] is False and stale["status"] == "pending_detection"
    assert "重新检测" in " ".join(stale["errors"])
    with pytest.raises(api.HTTPException) as stale_create:
        api.v39_create_deploy_job("p1", api.DeployJobReq(**request))
    assert stale_create.value.status_code == 400
    assert not jobs and not repository.created

    selected_resource = resource
    for name, kwargs, message in (
        ("multi-class-mismatch.onnx", {"output_shape": [1, 6, 8400], "task": "detect"}, "类别"),
        ("wrong-task.onnx", {"output_shape": mm.OUTPUT_SHAPE, "task": "segment"}, "Detect"),
        ("pose-task.onnx", {"output_shape": mm.OUTPUT_SHAPE, "task": "pose"}, "Detect"),
        ("yolo26.onnx", {"output_shape": mm.OUTPUT_SHAPE, "task": "detect"}, "YOLO26"),
    ):
        selected = tmp_path / name
        write_isolated_onnx(selected, **kwargs)
        if name == "yolo26.onnx":
            import onnx
            from onnx import helper
            model = onnx.load(str(selected))
            helper.set_model_props(model, {"task": "detect", "description": "YOLO26s test graph",
                                           "names": "{0: 'car'}"})
            onnx.save_model(model, str(selected))
        preview = api.v39_resolve_conversion("p1", api.DeployJobReq(**request))
        assert preview["ready"] is False and message in " ".join(preview["errors"])
        with pytest.raises(api.HTTPException) as invalid_source:
            api.v39_create_deploy_job("p1", api.DeployJobReq(**request))
        assert invalid_source.value.status_code == 400 and message in invalid_source.value.detail
        assert not jobs and not repository.created

    # A multi-class 640 model with matching authoritative names is admitted;
    # tensor names may follow the real exported graph.
    multi = tmp_path / "multi-class-valid.onnx"
    write_isolated_onnx(multi, output_shape=[1, 7, 8400], task="detect",
                        names="{0: 'car', 1: 'truck', 2: 'bus'}",
                        input_name="input", output_name="predictions")
    monkeypatch.setattr(api, "_resolve_deploy_source",
                        lambda *args: {**_source(multi), "kind": "algorithm_version"})
    preview = api.v39_resolve_conversion("p1", api.DeployJobReq(**request))
    assert preview["ready"] is True
    # Static 800 extent is supported with matching ONNX shape.
    wide = tmp_path / "yolo11m-800.onnx"
    write_isolated_onnx(wide, output_shape=[1, 5, 13125], task="detect",
                        input_shape=[1, 3, 800, 800])
    import onnx
    model = onnx.load(str(wide))
    from onnx import helper
    helper.set_model_props(model, {"task": "detect", "description": "YOLO11m Detect 800",
                                   "names": "{0: 'car'}"})
    onnx.save_model(model, str(wide))
    monkeypatch.setattr(api, "_resolve_deploy_source",
                        lambda *args: {**_source(wide), "kind": "algorithm_version"})
    request800 = {**request, "params": {**request["params"], "input_size": 800}}
    preview800 = api.v39_resolve_conversion("p1", api.DeployJobReq(**request800))
    assert preview800["ready"] is True, preview800

    selected = tmp_path / "single-class.onnx"
    write_isolated_onnx(selected)
    assert api.v39_resolve_conversion("p1", api.DeployJobReq(**request))["ready"] is True
    selected = model
    response = api.v39_create_deploy_job("p1", api.DeployJobReq(**request))
    assert response["ok"] and len(repository.created) == 1
    assert repository.created[0].resource_key == "conversion:magicmind-local"
    assert response["job"]["params"]["chip"] == mm.TARGET_CHIP
    assert response["job"]["params"]["sdk_chip_code"] == mm.TARGET_CHIP
    assert response["job"]["params"]["mlu_arch"] == mm.ARCH
    assert response["job"]["params"]["local_chip_id"] == "s4"
    assert response["job"]["params"]["profile_id"] == mm.PROFILE


def test_cambricon_preview_create_size_inheritance_manual_override_and_identity(tmp_path, monkeypatch):
    jobs, repository = _legacy_cambricon_api_fixture(tmp_path, monkeypatch, [
        {"id": "s4", "vendor_id": "cam", "name": "MLU370-S4", "code": "MLU370-S4",
         "sdk_code": "mlu370-s4", "enabled": True},
    ])
    pt = tmp_path / "inherit.pt"
    pt.write_bytes(b"isolated-pt-weight")

    def source_for(imgsz):
        return {**_source(pt), "kind": "algorithm_version", "_resolved_version": {
            "id": "version-1", "version_name": "v1",
            "training_lineage": {"parameters": {"actual": {"imgsz": imgsz, "precision": "fp16"}}},
            "model_input_contract": {},
        }}

    base = {"source_id": "version::algorithm-a::version-1", "target": "cambricon",
            "resource_id": "magicmind", "params": {"local_vendor_id": "cam", "local_chip_id": "s4"}}
    monkeypatch.setattr(api, "_resolve_deploy_source", lambda *args: source_for(800))
    from platform_core.conversion_management_service import ConversionManagementService
    monkeypatch.setattr(ConversionManagementService, "_local_archive_identity",
                        classmethod(lambda cls, version: ("", 0, "", "")))
    monkeypatch.setattr(ConversionManagementService, "_conversion_source_qualified",
                        classmethod(lambda cls, version: True))
    monkeypatch.setattr(ConversionManagementService, "_legacy_local_qualification",
                        classmethod(lambda cls, version: {"blocked_code": "", "blocked_message": "", "blocked_action": ""}))
    preview = api.v39_resolve_conversion("p1", api.DeployJobReq(**base))
    assert preview["ready"] is True, preview
    assert preview["params"]["input_size"] == preview["params"]["input_height"] == preview["params"]["input_width"] == 800
    omitted = api.v39_create_deploy_job("p1", api.DeployJobReq(**base, request_id="conv_size_inherit_800"))
    assert omitted["job"]["params"]["input_size"] == omitted["job"]["params"]["input_height"] == 800
    assert omitted["job"]["request_identity"]
    manual = api.v39_create_deploy_job("p1", api.DeployJobReq(
        **{**base, "params": {**base["params"], "input_size": 640}}, request_id="conv_size_manual_640"))
    assert manual["job"]["params"]["input_size"] == manual["job"]["params"]["input_height"] == 640
    assert manual["job"]["request_identity"] != omitted["job"]["request_identity"]

    # Unsupported source extent is not falsely described as inherited 640.
    monkeypatch.setattr(api, "_resolve_deploy_source", lambda *args: source_for(960))
    fallback = api.v39_resolve_conversion("p1", api.DeployJobReq(**base))
    assert fallback["ready"] is True, fallback
    assert fallback["params"]["input_size"] == 640
    assert "不适用于 MLU370" in fallback["parameter_sources"]["input_shape"]


def test_cambricon_fixed_onnx_shape_rejects_other_size(tmp_path, monkeypatch):
    jobs, repository = _legacy_cambricon_api_fixture(tmp_path, monkeypatch, [
        {"id": "s4", "vendor_id": "cam", "name": "MLU370-S4", "code": "MLU370-S4",
         "sdk_code": "mlu370-s4", "enabled": True},
    ])
    base = {"source_id": "version::algorithm-a::version-1", "target": "cambricon",
            "resource_id": "magicmind", "params": {"local_vendor_id": "cam", "local_chip_id": "s4"}}
    fixed640 = api.v39_resolve_conversion("p1", api.DeployJobReq(**base))
    assert fixed640["ready"] is True
    rejected = api.v39_resolve_conversion("p1", api.DeployJobReq(
        **{**base, "params": {**base["params"], "input_size": 800}}))
    assert rejected["ready"] is False
    wide = tmp_path / "fixed-800.onnx"
    write_isolated_onnx(wide, input_shape=[1, 3, 800, 800], output_shape=[1, 5, 13125])
    monkeypatch.setattr(api, "_resolve_deploy_source",
                        lambda *args: {**_source(wide), "kind": "algorithm_version"})
    fixed800 = api.v39_resolve_conversion("p1", api.DeployJobReq(
        **{**base, "params": {**base["params"], "input_size": 800}}))
    assert fixed800["ready"] is True, fixed800
    omitted = api.v39_resolve_conversion("p1", api.DeployJobReq(**base))
    assert omitted["ready"] is True and omitted["params"]["input_size"] == 800
    rejected640 = api.v39_resolve_conversion("p1", api.DeployJobReq(
        **{**base, "params": {**base["params"], "input_size": 640}}))
    assert rejected640["ready"] is False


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
                (cwd / "mlu370-s4-fp16.magicmind").write_bytes(b"isolated MagicMind SDK stub")
        else:
            assert action == "inspect"
            facts.update(deserialized=True, input_shape=mm.INPUT_SHAPE, output_shape=mm.OUTPUT_SHAPE,
                         interface_contract=mm.HALF_INTERFACE_CONTRACT,
                         input_dtypes=["float16"], output_dtypes=["float16"])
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
        assert not (tmp_path / "artifacts" / "mlu370-s4-fp16.magicmind").exists()
        assert not (tmp_path / "artifacts" / "manifest.json").exists()
        return
    worker.main()
    job = json.loads(job_file.read_text(encoding="utf-8"))
    assert commands == ["build", "inspect"]
    assert job["params"]["chip"] == mm.TARGET_CHIP
    assert job["params"]["sdk_chip_code"] == mm.TARGET_CHIP
    assert job["params"]["mlu_arch"] == mm.ARCH
    assert job["params"]["profile_id"] == mm.PROFILE
    assert job["params"]["compile_contract"] == mm.COMPILE_CONTRACT
    magicmind_evidence = job["execution_evidence"]["magicmind"]
    assert magicmind_evidence["deserialized"] is True
    assert magicmind_evidence["interface_contract"] == mm.HALF_INTERFACE_CONTRACT
    assert magicmind_evidence["input_dtypes"] == magicmind_evidence["output_dtypes"] == ["float16"]
    assert job["runtime_verified"] is False
    assert conversion_outcome(job).value == "BLOCKED_BY_HARDWARE"
    artifact = tmp_path / "artifacts" / "mlu370-s4-fp16.magicmind"
    assert artifact.is_file()
    quality = delivery_artifact_quality_preflight(
        data_dir=tmp_path, artifact={"target": "cambricon", "source_path": str(artifact),
                                    "sha256": hashlib.sha256(artifact.read_bytes()).hexdigest()})
    assert quality["formal_activation_eligible"] is quality["attachment_delivery_allowed"] is False
    assert "CAMBRICON_FORMAL_DELIVERY_UNAVAILABLE" in quality["reasons"]
