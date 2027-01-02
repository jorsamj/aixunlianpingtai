from __future__ import annotations
from platform_core.conversion_management_service import ConversionManagementService
import platform_core.conversion_management_service as conversion_management_owner

from pathlib import Path
from datetime import datetime, timezone
import json
import sys

import pytest
from fastapi import HTTPException

import app as app_module
from platform_core.errors import PlatformError
from platform_core.remote_execution_transport import RemoteExecutionTransportError
from platform_core.task_runtime import TaskKind


class FakeArtifacts:
    def __init__(self):
        self.rows = {}

    def atomic_write_json(self, task_id, ref, value):
        self.rows[(str(task_id), str(ref))] = dict(value)

    def read_json(self, task_id, ref, default=None):
        return self.rows.get((str(task_id), str(ref)), default)


class FakeRepository:
    def __init__(self):
        self.created = []
        self.material_admissions = []

    def create(self, task):
        self.created.append(task)
        return task

    def get(self, task_id):
        return next((task for task in self.created if task.task_id == task_id), None)


class FakeTransport:
    def __init__(self, result=None, error=None, calibration_result=None, calibration_error=None):
        self.result = result
        self.error = error
        self.calls = []
        self.calibration_result = calibration_result
        self.calibration_error = calibration_error
        self.calibration_calls = []

    def build_rknn_calibration_snapshot(self, **kwargs):
        self.calibration_calls.append(dict(kwargs))
        if self.calibration_error is not None:
            raise self.calibration_error
        return dict(self.calibration_result or {})

    def stage_model_conversion(self, **kwargs):
        self.calls.append(dict(kwargs))
        if self.error is not None:
            raise self.error
        return dict(self.result or {})


def _source(model: Path):
    return {
        "id": "version::algorithm-a::version-1",
        "path": str(model),
        "name": model.name,
        "algorithm_id": "algorithm-a",
        "version_id": "version-1",
        "config_path": "",
    }


def _resource():
    return {
        "id": "local-onnx",
        "name": "Local ONNX",
        "mode": "local",
        "status": "ready",
        "targets": ["onnx"],
        "kind": "onnx",
        "last_checked_at": datetime.now(timezone.utc).isoformat(),
    }


def _agent_resource():
    return {
        "id": "agent-onnx",
        "name": "Agent ONNX",
        "mode": "agent",
        "status": "ready",
        "targets": ["onnx"],
        "kind": "onnx",
        "last_checked_at": datetime.now(timezone.utc).isoformat(),
    }


def _agent_rknn_resource():
    chips = ["rk3568", "rk3576"]
    precisions = ["fp16", "int8"]
    matrix = {"rk3568": {"precisions": ["int8"]}, "rk3576": {"precisions": ["fp16"]}}
    return {
        "id": "agent-rknn",
        "name": "Agent RKNN",
        "mode": "agent",
        "status": "ready",
        "targets": ["rockchip"],
        "kind": "rockchip",
        "version": "2.3.2",
        "supported_chips": chips,
        "supported_precisions": precisions,
        "chip_capabilities": matrix,
        "agent_nodes": [{"node_id": "node-rknn", "sdk_version": "2.3.2",
                         "supported_chips": chips, "supported_precisions": precisions,
                         "chip_capabilities": matrix}],
        "last_checked_at": datetime.now(timezone.utc).isoformat(),
    }


@pytest.mark.parametrize('kind,target', [
    ('tensorrt','tensorrt'), ('onnx','onnx'), ('paddle','paddle_inference')
])
def test_all_configured_sdk_adapters_require_saved_evidence_at_admission(monkeypatch,kind,target):
    resource={'id':'unverified','kind':kind,'mode':'local','status':'ready','targets':[target]}
    monkeypatch.setattr(app_module,'_deploy_resource_by_id',lambda _id:resource)
    monkeypatch.setattr(app_module,'_resolve_deploy_source',lambda *_:{'kind':'imported','path':'/not-used'})
    with pytest.raises(HTTPException) as error:
        app_module._v39_create_deploy_job_under_version_fence('isolated',
            app_module.DeployJobReq(source_id='model',target=target,resource_id='unverified'))
    assert error.value.status_code==409
    assert 'not_checked' in str(error.value.detail)


def _contract():
    return {
        "version": 1,
        "task_kind": "MODEL_CONVERSION",
        "transport": "object-storage-v1",
        "conversion": {
            "schema_version": 1,
            "target": "onnx",
            "source": {
                "type": "object",
                "artifact_id": "artifact-source",
                "storage_source_id": "remote-models",
                "object_key": "model-assets/source.pt",
                "file_name": "source.pt",
                "size_bytes": 10,
                "sha256": "a" * 64,
                "content_type": "application/octet-stream",
            },
            "source_trace": {
                "source_id": "version::algorithm-a::version-1",
                "algorithm_id": "algorithm-a",
                "version_id": "version-1",
                "sha256": "a" * 64,
            },
            "params": {
                "input_size": 640,
                "batch": 1,
                "opset": 12,
                "dynamic": False,
                "simplify": False,
            },
            "output": {
                "storage_source_id": "remote-models",
                "object_key": "remote-execution/p1/task/conversion-output/model.onnx",
                "file_name": "model.onnx",
                "content_type": "application/octet-stream",
            },
        },
    }


def _rknn_contract():
    value = _contract()
    value["conversion"] = dict(value["conversion"])
    value["conversion"]["target"] = "rockchip"
    value["conversion"]["params"] = {
        "input_size": 640,
        "batch": 1,
        "opset": 12,
        "dynamic": False,
        "simplify": False,
        "chip": "rk3568",
        "precision": "fp16",
        "mean": "0,0,0",
        "rknn_std": "255,255,255",
    }
    value["conversion"]["output"] = {
        "storage_source_id": "remote-models",
        "object_key": "remote-execution/p1/task/conversion-output/model_rk3568.rknn",
        "file_name": "model_rk3568.rknn",
        "content_type": "application/octet-stream",
    }
    return value


def _rknn_int8_snapshot():
    return {
        "schema_version": 1,
        "snapshot_id": "c" * 64,
        "dataset_id": "default",
        "split": "train",
        "material_revision": 7,
        "requested_count": 100,
        "item_count": 2,
        "items": [
            {
                "image_id": "cal-1",
                "file_name": "a.jpg",
                "storage_source_id": "remote-models",
                "storage_type": "s3",
                "object_key": "datasets/calibration/a.jpg",
                "size_bytes": 11,
                "etag": "etag-a",
                "sha256": "1" * 64,
            },
            {
                "image_id": "cal-2",
                "file_name": "b.jpg",
                "storage_source_id": "remote-models",
                "storage_type": "s3",
                "object_key": "datasets/calibration/b.jpg",
                "size_bytes": 12,
                "etag": "etag-b",
                "sha256": "2" * 64,
            },
        ],
    }


def _rknn_int8_contract(snapshot=None):
    snapshot = dict(snapshot or _rknn_int8_snapshot())
    value = _rknn_contract()
    value["conversion"] = dict(value["conversion"])
    value["conversion"]["params"] = {
        **dict(value["conversion"]["params"]),
        "precision": "int8",
        "calibration_count": int(snapshot["item_count"]),
        "calibration_snapshot": str(snapshot["snapshot_id"]),
    }
    value["conversion"]["calibration"] = snapshot
    return value


def _patch_creation(monkeypatch, tmp_path, transport):
    from platform_core.algorithm_sql_store import AlgorithmSqlStore
    from platform_core.model_artifacts import ModelArtifactRepository
    monkeypatch.setattr(app_module,"DATA_DIR",tmp_path)
    ModelArtifactRepository(tmp_path).save_conversion_catalog({"vendors":[{"id":"rk","name":"瑞芯微","template_id":"rknn"}],
        "chips":[{"id":chip,"vendor_id":"rk","name":chip,"code":chip,"sdk_code":chip,"constraint_id":"rknn-verified"} for chip in ("rk3568","rk3576")]},expected_revision=0)
    model = tmp_path / "source.pt"
    model.write_bytes(b"model-data")
    catalog = AlgorithmSqlStore(tmp_path / "projects" / "p1" / "algorithms.json")
    catalog.ensure_ready()
    catalog.create_algorithm({"id": "algorithm-a", "name": "portable-contract", "algorithm_type": "yolo_ultralytics"})
    catalog.attach_version("algorithm-a", {"id": "version-1", "version_name": "v1", "stored_path": str(model)})
    jobs = {}
    artifacts = FakeArtifacts()
    repository = FakeRepository()

    monkeypatch.setattr(
        app_module,
        "_resolve_deploy_source",
        lambda _project_id, _source_id: _source(model),
    )
    monkeypatch.setattr(
        app_module,
        "list_algorithms_internal",
        lambda _project_id: [{
            "id": "algorithm-a",
            "name": "portable-contract",
            "current_version_id": "version-1",
            "versions": [{
                "id": "version-1",
                "version_name": "v1",
                "stored_path": str(model),
                "model_name": model.name,
                "artifact_verified": True,
                "training_status": "SUCCEEDED",
                "trainable": True,
                "framework": "ultralytics",
            }],
        }],
    )
    monkeypatch.setattr(app_module, "_deploy_resource_by_id", lambda _resource_id: _resource())
    monkeypatch.setattr(
        ConversionManagementService,
        "_deploy_job_dir",
        staticmethod(lambda _project_id, job_id: tmp_path / "deploy" / "jobs" / str(job_id)),
    )
    monkeypatch.setattr(
        ConversionManagementService,
        "_write_deploy_job",
        staticmethod(lambda _project_id, job: jobs.__setitem__(str(job["id"]), dict(job))),
    )
    monkeypatch.setattr(app_module, "get_active_ultralytics_env", lambda: {})
    monkeypatch.setattr(app_module, "get_active_paddle_env", lambda: {})
    monkeypatch.setattr(app_module, "shared_task_artifacts", lambda: artifacts)
    monkeypatch.setattr(app_module, "shared_task_repository", lambda: repository)
    monkeypatch.setattr(app_module, "_remote_execution_transport_service", lambda: transport)
    monkeypatch.setattr(
        app_module,
        "assert_material_input_admission",
        lambda project_id, image_ids, _materials, _repository, _artifacts,
        **kwargs: repository.material_admissions.append({
            "project_id": str(project_id),
            "image_ids": list(image_ids),
            "expected_inputs": list(kwargs.get("expected_inputs") or []),
        }),
    )
    monkeypatch.setattr(conversion_management_owner, 'assert_material_input_admission', app_module.assert_material_input_admission)
    return model, jobs, artifacts, repository


@pytest.mark.parametrize('with_csc',[False,True])
def test_local_onnx_creation_persists_portable_contract_without_changing_local_execution(
    tmp_path, monkeypatch, with_csc
):
    transport = FakeTransport(result=_contract())
    model, jobs, artifacts, repository = _patch_creation(monkeypatch, tmp_path, transport)

    csc={'preset':'bt601_full','input_format':'NV12','deployment_contract_acknowledged':True}
    response = app_module.v39_create_deploy_job(
        "p1",
        app_module.DeployJobReq(
            source_id="version::algorithm-a::version-1",
            target="onnx",
            resource_id="local-onnx",
            params={"input_size": 640, "opset": 12, **({"csc":csc} if with_csc else {})},
        ),
    )

    job = response["job"]
    assert job["remote_portability"] == {
        "status": "ready",
        "transport": "object-storage-v1",
        "task_kind": "MODEL_CONVERSION",
    }
    assert len(repository.created) == 1
    task = repository.created[0]
    assert task.kind is TaskKind.MODEL_CONVERSION
    request = artifacts.rows[(task.task_id, "request.json")]
    assert request['algorithm_id'] == 'algorithm-a'
    assert request['version_id'] == 'version-1'
    assert request['source_id'] == 'version::algorithm-a::version-1'
    assert request["execution_mode"] == "local"
    assert request["remote_execution"]["task_kind"] == "MODEL_CONVERSION"
    assert request["job_dir"]
    assert request["worker_path"].endswith("deployment_worker.py")
    assert request["python_path"]
    assert transport.calls[0]["source_path"] == model
    assert transport.calls[0]["algorithm_id"] == "algorithm-a"
    assert transport.calls[0]["version_id"] == "version-1"
    assert transport.calls[0]["target"] == "onnx"

    if with_csc:
        assert jobs[job['id']]['params']['csc']==csc
        assert jobs[job['id']]['params']['csc_contract']['applied'] is False
        assert jobs[job['id']]['params']['csc_contract']['preset']=='bt601_full'
        assert transport.calls[0]['params']['csc']==csc


def test_version_conversion_keeps_reservation_through_staging_and_durable_task(tmp_path, monkeypatch):
    from platform_core.algorithm_repository import open_retirement_mutation_store
    from platform_core.task_runtime import ArtifactStore, FencedTaskRepository

    transport = FakeTransport(result=_contract())
    _patch_creation(monkeypatch, tmp_path, transport)
    tasks = FencedTaskRepository(tmp_path / "tasks.sqlite3")
    artifacts = ArtifactStore(tmp_path / "task-artifacts")
    monkeypatch.setattr(app_module, "shared_task_repository", lambda: tasks)
    monkeypatch.setattr(app_module, "shared_task_artifacts", lambda: artifacts)
    store, scope = open_retirement_mutation_store(tmp_path / "projects" / "p1" / "algorithms.json")
    stage = transport.stage_model_conversion

    def protected_stage(**kwargs):
        row, = store.reservation_list(**scope, algorithm_id="algorithm-a", unresolved_only=True)
        assert row["state"] == "ACTIVE" and tasks.get(kwargs["task_id"]) is None
        return stage(**kwargs)

    monkeypatch.setattr(transport, "stage_model_conversion", protected_stage)
    monkeypatch.setattr(app_module, "deploy_root", lambda _project_id: tmp_path / "deploy")
    result = app_module.v39_create_deploy_job("p1", app_module.DeployJobReq(
        source_id="version::algorithm-a::version-1", target="onnx", resource_id="local-onnx",
        params={"input_size": 640, "opset": 12},
    ))
    task = tasks.get(result["job"]["task_id"])
    assert artifacts.read_json(task.task_id, task.payload_ref)["version_id"] == "version-1"
    row, = store.reservation_list(**scope, algorithm_id="algorithm-a")
    assert row["state"] == "RELEASED" and row["evidence_json"]["conversion"]["natural_key"] == task.task_id
    refs = app_module._algorithm_catalog_service()._algorithm_version_active_references(
        "p1", {"id": "algorithm-a"}, {"id": "version-1"},
    )
    assert any(ref["kind"] == "MODEL_CONVERSION" and ref["id"] == task.task_id for ref in refs)


@pytest.mark.parametrize("task_committed", [False, True])
def test_version_conversion_replay_safely_settles_lost_task_commit(tmp_path, monkeypatch, task_committed):
    from platform_core import version_retirement_store
    from platform_core.algorithm_repository import open_retirement_mutation_store
    from platform_core.task_runtime import ArtifactStore, FencedTaskRepository

    transport = FakeTransport(result=_contract())
    write = ConversionManagementService._write_deploy_job
    _patch_creation(monkeypatch, tmp_path, transport)
    monkeypatch.setattr(ConversionManagementService, "_write_deploy_job", write)
    monkeypatch.setattr(app_module, "get_project", lambda project_id: {"id": project_id})
    tasks = FencedTaskRepository(tmp_path / "tasks.sqlite3")
    artifacts = ArtifactStore(tmp_path / "task-artifacts")
    monkeypatch.setattr(app_module, "shared_task_repository", lambda: tasks)
    monkeypatch.setattr(app_module, "shared_task_artifacts", lambda: artifacts)
    stamp = "2026-12-02T00:00:00+00:00"
    monkeypatch.setattr(version_retirement_store, "utc_now", lambda: stamp)
    create = tasks.create

    def lose_response(task):
        if task_committed:
            create(task)
        raise RuntimeError("isolated conversion task committed")

    payload = app_module.DeployJobReq(source_id="version::algorithm-a::version-1", target="onnx",
                                     resource_id="local-onnx", params={"input_size": 640, "opset": 12},
                                     request_id="stable-conversion-admission")
    with monkeypatch.context() as scoped:
        scoped.setattr(tasks, "create", lose_response)
        with pytest.raises(RuntimeError, match="isolated conversion task committed"):
            app_module.v39_create_deploy_job("p1", payload)
    store, scope = open_retirement_mutation_store(tmp_path / "projects" / "p1" / "algorithms.json")
    pending, = store.reservation_list(**scope, algorithm_id="algorithm-a", unresolved_only=True)
    if task_committed:
        stamp = "2026-12-02T02:00:00+00:00"
    result = app_module.v39_create_deploy_job("p1", payload)
    assert result["idempotent"] is True and len(transport.calls) == 1
    row, = store.reservation_list(**scope, algorithm_id="algorithm-a")
    assert row["reservation_id"] == pending["reservation_id"] and row["state"] == "RELEASED"
    assert row["evidence_json"]["conversion"]["task_id"] == result["job"]["id"]


def test_local_onnx_creation_survives_portable_staging_unavailable(tmp_path, monkeypatch):
    transport = FakeTransport(
        error=RemoteExecutionTransportError(
            "REMOTE_CONVERSION_STORAGE_REQUIRED",
            "portable model conversion requires object storage",
            409,
        )
    )
    _model, _jobs, artifacts, repository = _patch_creation(monkeypatch, tmp_path, transport)

    response = app_module.v39_create_deploy_job(
        "p1",
        app_module.DeployJobReq(
            source_id="version::algorithm-a::version-1",
            target="onnx",
            resource_id="local-onnx",
            params={},
        ),
    )

    job = response["job"]
    assert job["remote_portability"]["status"] == "unavailable"
    assert job["remote_portability"]["code"] == "REMOTE_CONVERSION_STORAGE_REQUIRED"
    task = repository.created[0]
    request = artifacts.rows[(task.task_id, "request.json")]
    assert request["execution_mode"] == "local"
    assert "remote_execution" not in request


def test_vendor_conversion_does_not_pretend_portable_agent_support(tmp_path, monkeypatch):
    transport = FakeTransport(result=_contract())
    model, jobs, artifacts, repository = _patch_creation(monkeypatch, tmp_path, transport)
    monkeypatch.setattr(
        app_module,
        "_deploy_resource_by_id",
        lambda _resource_id: {
            "id": "local-trt",
            "name": "Local TensorRT",
            "mode": "local",
            "status": "ready",
            "targets": ["tensorrt"],
            "kind": "tensorrt",
                "last_checked_at": datetime.now(timezone.utc).isoformat(),
        },
    )

    response = app_module.v39_create_deploy_job(
        "p1",
        app_module.DeployJobReq(
            source_id="version::algorithm-a::version-1",
            target="tensorrt",
            resource_id="local-trt",
            params={
                "precision": "fp16",
                "target_environment": "gpu/cuda/tensorrt",
            },
        ),
    )

    assert response["job"].get("remote_portability") is None
    assert transport.calls == []
    request = artifacts.rows[(repository.created[0].task_id, "request.json")]
    assert request["execution_mode"] == "local"
    assert "remote_execution" not in request



def test_agent_resource_detection_requires_fresh_effective_conversion_capability(monkeypatch):
    class FakeNodes:
        def __init__(self, _repository):
            pass

        def list_public(self):
            return [
                {
                    "node_id": "offline",
                    "display_name": "offline",
                    "connection_mode": "agent",
                    "online": False,
                    "effective_capabilities": ["conversion"],
                    "build_id": "b1",
                },
                {
                    "node_id": "online-no-conversion",
                    "display_name": "other",
                    "connection_mode": "agent",
                    "online": True,
                    "effective_capabilities": ["training"],
                    "build_id": "b2",
                },
                {
                    "node_id": "conversion-node",
                    "display_name": "conversion",
                    "connection_mode": "agent",
                    "online": True,
                    "effective_capabilities": ["conversion"],
                    "last_heartbeat_at": datetime.now(timezone.utc).isoformat(),
                    "build_id": "b3",
                },
            ]

    monkeypatch.setattr(app_module, "ServiceNodeRepository", FakeNodes)
    monkeypatch.setattr(conversion_management_owner, 'ServiceNodeRepository', app_module.ServiceNodeRepository)
    monkeypatch.setattr(app_module, "shared_task_repository", lambda: object())

    checked = app_module._detect_agent_deploy_resource(_agent_resource())

    assert checked["status"] == "ready"
    assert checked["targets"] == ["onnx"]
    assert checked["agent_nodes"] == [{
        "node_id": "conversion-node",
        "display_name": "conversion",
        "build_id": "b3",
        "capability": "conversion",
        "supported_chips": [],
    }]


def test_agent_resource_detection_is_missing_without_eligible_conversion_node(monkeypatch):
    class FakeNodes:
        def __init__(self, _repository):
            pass

        def list_public(self):
            return [{
                "node_id": "training-only",
                "display_name": "training",
                "connection_mode": "agent",
                "online": True,
                "effective_capabilities": ["training"],
                "build_id": "b1",
            }]

    monkeypatch.setattr(app_module, "ServiceNodeRepository", FakeNodes)
    monkeypatch.setattr(conversion_management_owner, 'ServiceNodeRepository', app_module.ServiceNodeRepository)
    monkeypatch.setattr(app_module, "shared_task_repository", lambda: object())

    checked = app_module._detect_agent_deploy_resource(_agent_resource())

    assert checked["status"] == "missing"
    assert checked["targets"] == []
    assert checked["agent_nodes"] == []


def test_explicit_agent_onnx_creation_routes_only_to_agent_executor(
    tmp_path, monkeypatch
):
    transport = FakeTransport(result=_contract())
    _model, jobs, artifacts, repository = _patch_creation(monkeypatch, tmp_path, transport)
    monkeypatch.setattr(app_module, "_deploy_resource_by_id", lambda _resource_id: _agent_resource())
    monkeypatch.setattr(app_module, "_detect_agent_deploy_resource", lambda resource: dict(resource))

    response = app_module.v39_create_deploy_job(
        "p1",
        app_module.DeployJobReq(
            source_id="version::algorithm-a::version-1",
            target="onnx",
            resource_id="agent-onnx",
            params={"input_size": 640, "opset": 12},
        ),
    )

    job = response["job"]
    assert job["remote_portability"]["status"] == "ready"
    task = repository.created[0]
    assert task.kind is TaskKind.MODEL_CONVERSION
    assert task.required_capabilities == ("agent.remote",)
    request = artifacts.rows[(task.task_id, "request.json")]
    assert request["execution_mode"] == "agent"
    assert request["remote_execution"]["task_kind"] == "MODEL_CONVERSION"


def test_agent_onnx_creation_fails_closed_when_portable_staging_is_unavailable(
    tmp_path, monkeypatch
):
    transport = FakeTransport(
        error=RemoteExecutionTransportError(
            "REMOTE_CONVERSION_STORAGE_REQUIRED",
            "portable model conversion requires object storage",
            409,
        )
    )
    _model, _jobs, _artifacts, repository = _patch_creation(monkeypatch, tmp_path, transport)
    monkeypatch.setattr(app_module, "_deploy_resource_by_id", lambda _resource_id: _agent_resource())
    monkeypatch.setattr(app_module, "_detect_agent_deploy_resource", lambda resource: dict(resource))

    try:
        app_module.v39_create_deploy_job(
            "p1",
            app_module.DeployJobReq(
                source_id="version::algorithm-a::version-1",
                target="onnx",
                resource_id="agent-onnx",
                params={},
            ),
        )
    except PlatformError as error:
        assert error.code == "REMOTE_CONVERSION_STORAGE_REQUIRED"
        assert error.status_code == 409
    else:
        raise AssertionError("Agent conversion unexpectedly fell back to local execution")
    assert repository.created == []


def test_agent_rknn_resource_requires_effective_rknn_capability_and_probe(monkeypatch):
    class FakeNodes:
        def __init__(self, _repository):
            pass

        def list_public(self):
            return [
                {
                    "node_id": "generic-conversion",
                    "display_name": "generic",
                    "connection_mode": "agent",
                    "online": True,
                    "effective_capabilities": ["conversion"],
                    "runtime": {},
                    "build_id": "b1",
                },
                {
                    "node_id": "rknn-no-probe",
                    "display_name": "rknn-no-probe",
                    "connection_mode": "agent",
                    "online": True,
                    "effective_capabilities": ["conversion.rknn"],
                    "runtime": {"rknn_toolkit2": {"available": False}},
                    "build_id": "b2",
                },
                {
                    "node_id": "rknn-ready",
                    "display_name": "RKNN Ready",
                    "connection_mode": "agent",
                    "online": True,
                    "effective_capabilities": ["conversion.rknn"],
                    "runtime": {
                        "rknn_toolkit2": {
                            "available": True,
                            "version": "2.3.2",
                            "supported_chips": ["rk3568", "rk3578", "rk3576"],
                            "checked_at": datetime.now(timezone.utc).isoformat(),
                            "chip_capabilities": {"rk3568": {"precisions": ["fp16"]},
                                                  "rk3576": {"precisions": ["fp16"]}},
                        }
                    },
                    "build_id": "b3",
                },
            ]

    monkeypatch.setattr(app_module, "ServiceNodeRepository", FakeNodes)
    monkeypatch.setattr(conversion_management_owner, 'ServiceNodeRepository', app_module.ServiceNodeRepository)
    monkeypatch.setattr(app_module, "shared_task_repository", lambda: object())

    checked = app_module._detect_agent_deploy_resource(_agent_rknn_resource())

    assert checked["status"] == "ready"
    assert checked["targets"] == ["rockchip"]
    assert checked["supported_chips"] == ["rk3568", "rk3576"]
    assert [row["node_id"] for row in checked["agent_nodes"]] == ["rknn-ready"]
    assert checked["agent_nodes"][0]["capability"] == "conversion.rknn"


def test_agent_rknn_detection_and_resolve_keep_per_chip_precision_matrix(monkeypatch):
    now=datetime.now(timezone.utc).isoformat()
    class FakeNodes:
        def __init__(self,_repository):pass
        def list_public(self):
            return [{'node_id':'matrix-node','display_name':'矩阵节点','connection_mode':'agent','online':True,
                     'effective_capabilities':['conversion.rknn'],'build_id':'b1','last_heartbeat_at':now,
                     'runtime':{'rknn_toolkit2':{'available':True,'version':'2.3.2','checked_at':now,
                        'supported_chips':['rk3588','rk3576'],
                        'chip_capabilities':{'rk3588':{'precisions':['fp16']},'rk3576':{'precisions':['int8']}}}}}]
    monkeypatch.setattr(app_module,'ServiceNodeRepository',FakeNodes)
    monkeypatch.setattr(app_module,'shared_task_repository',lambda:object())
    checked=app_module._detect_agent_deploy_resource(_agent_rknn_resource())
    assert checked['status']=='ready'
    assert {chip:sorted(cap['precisions']) for chip,cap in checked['chip_capabilities'].items()}=={
        'rk3588':['fp16'],'rk3576':['int8']}
    assert checked['agent_nodes'][0]['chip_capabilities']==checked['chip_capabilities']
    from platform_core.compute_platform_catalog import resolve_chip_capability,resolve_conversion_contract
    data={'vendors':[{'id':'local-r','name':'瑞芯微','template_id':'rknn','enabled':True}],
          'chips':[{'id':'chip-3588','vendor_id':'local-r','name':'RK3588','code':'RK3588','sdk_code':'rk3588','enabled':True},
                   {'id':'chip-3576','vendor_id':'local-r','name':'RK3576','code':'RK3576','sdk_code':'rk3576','enabled':True}]}
    for vendor_id,chip_id,good,bad in [('local-r','chip-3588','fp16','int8'),('local-r','chip-3576','int8','fp16')]:
        cap=resolve_chip_capability(data,vendor_id=vendor_id,chip_id=chip_id,resource=checked)
        assert cap['ready'] and cap['allowed_precisions']==[good]
        good_contract=resolve_conversion_contract(data,vendor_id=vendor_id,chip_id=chip_id,resource=checked,version={},params={'precision':good})
        assert good_contract['ready'] and good_contract['params']['precision']==good
        bad_contract=resolve_conversion_contract(data,vendor_id=vendor_id,chip_id=chip_id,resource=checked,version={},params={'precision':bad})
        assert not bad_contract['ready'] and any('精度' in message for message in bad_contract['errors'])


def test_agent_rknn_tool_level_multi_precision_does_not_become_cartesian_and_requires_fresh_version(monkeypatch):
    now=datetime.now(timezone.utc).isoformat()
    runtime={'available':True,'version':'2.3.2','checked_at':now,'supported_chips':['rk3588','rk3576'],
             'supported_precisions':['fp16','int8']}
    class FakeNodes:
        def __init__(self,_repository):pass
        def list_public(self):
            return [{'node_id':'tool-scope','display_name':'工具汇总节点','connection_mode':'agent','online':True,
                     'effective_capabilities':['conversion.rknn'],'last_heartbeat_at':now,
                     'runtime':{'rknn_toolkit2':dict(runtime)}}]
    monkeypatch.setattr(app_module,'ServiceNodeRepository',FakeNodes)
    monkeypatch.setattr(app_module,'shared_task_repository',lambda:object())
    checked=app_module._detect_agent_deploy_resource(_agent_rknn_resource())
    assert checked['status']=='missing' and checked['supported_chips']==[] and '精度' in checked['message']
    runtime['supported_precisions']=['fp16'];runtime['supported_chips']=['rk3588'];runtime['version']=''
    missing_version=app_module._detect_agent_deploy_resource(_agent_rknn_resource())
    assert missing_version['status']=='missing' and '版本' in missing_version['message']
    runtime['version']='2.3.2';runtime['checked_at']='2000-01-01T00:00:00Z'
    expired=app_module._detect_agent_deploy_resource(_agent_rknn_resource())
    assert expired['status']=='missing' and '过期' in expired['message']


def test_agent_rknn_detection_tracks_current_and_ambiguous_sdk_versions(monkeypatch):
    now=datetime.now(timezone.utc).isoformat()
    def node(node_id,version):
        return {'node_id':node_id,'display_name':node_id,'connection_mode':'agent','online':True,
                'effective_capabilities':['conversion.rknn'],'last_heartbeat_at':now,
                'runtime':{'rknn_toolkit2':{'available':True,'version':version,'checked_at':now,
                    'supported_chips':['rk3588'],'supported_precisions':['fp16']}}}
    rows=[node('node-v1','2.3.2')]
    class FakeNodes:
        def __init__(self,_repository):pass
        def list_public(self):return [json.loads(json.dumps(row)) for row in rows]
    monkeypatch.setattr(app_module,'ServiceNodeRepository',FakeNodes)
    monkeypatch.setattr(app_module,'shared_task_repository',lambda:object())
    first=app_module._detect_agent_deploy_resource(_agent_rknn_resource())
    assert first['version']=='2.3.2' and first['agent_nodes'][0]['sdk_version']=='2.3.2'
    rows=[node('node-v1','2.3.3')]
    changed=app_module._detect_agent_deploy_resource({**first,'version':'2.3.2'})
    assert changed['version']=='2.3.3' and changed['agent_nodes'][0]['sdk_version']=='2.3.3'
    rows=[node('node-v1','2.3.3'),node('node-v2','2.3.4')]
    mixed=app_module._detect_agent_deploy_resource(changed)
    assert mixed['status']=='ready' and 'version' not in mixed
    from platform_core.compute_platform_catalog import resolve_chip_capability
    catalog={'vendors':[{'id':'r','template_id':'rknn','enabled':True}],
             'chips':[{'id':'rk3588','vendor_id':'r','sdk_code':'rk3588','enabled':True}]}
    resolved=resolve_chip_capability(catalog,vendor_id='r',chip_id='rk3588',resource=mixed)
    assert resolved['ready'] is True and resolved['allowed_precisions']==['fp16']
    assert resolved['sdk_version']==''
    assert resolve_chip_capability(catalog,vendor_id='r',chip_id='rk3588',
        resource={**mixed,'agent_nodes':[]})['status']=='pending_detection'
    assert {item['node_id']:item['sdk_version'] for item in mixed['agent_nodes']}=={'node-v1':'2.3.3','node-v2':'2.3.4'}
    rows=[]
    missing=app_module._detect_agent_deploy_resource(mixed)
    assert missing['status']=='missing' and 'version' not in missing and missing['chip_capabilities']=={}


def test_agent_rknn_detection_real_endpoint_survives_partial_matrix_and_keeps_healthy_node(tmp_path,monkeypatch,client):
    from platform_core.secrets import MemorySecretStore
    stamp=datetime.now(timezone.utc).isoformat()
    nodes=[
        {'node_id':'partial-matrix-node','display_name':'部分矩阵节点','connection_mode':'agent','online':True,
         'effective_capabilities':['conversion.rknn'],'last_heartbeat_at':stamp,
         'runtime':{'rknn_toolkit2':{'available':True,'version':'2.3.2','checked_at':stamp,
             'supported_chips':['rk3568','rk3576'],
             'chip_capabilities':{'rk3568':{'precisions':['fp16']},'rk3576':{'precisions':None}}}}},
        {'node_id':'healthy-node','display_name':'健康节点','connection_mode':'agent','online':True,
         'effective_capabilities':['conversion.rknn'],'last_heartbeat_at':stamp,
         'runtime':{'rknn_toolkit2':{'available':True,'version':'2.3.3','checked_at':stamp,
             'supported_chips':['rk3588'],'chip_capabilities':{'rk3588':{'precisions':['fp16']}}}}},
    ]
    class FakeNodes:
        def __init__(self,_repository):pass
        def list_public(self):return nodes
    resource={'id':'agent-partial','name':'部分矩阵Agent资源','kind':'rockchip','mode':'agent',
              'status':'unchecked','targets':[],'config_revision':'partial-1'}
    deploy_file=tmp_path/'deploy_resources.json'
    deploy_file.write_text(json.dumps([resource],ensure_ascii=False),encoding='utf-8')
    monkeypatch.setattr(app_module,'DEPLOY_RESOURCES_FILE',deploy_file)
    monkeypatch.setattr(app_module,'MODEL_SECRET_STORE',MemorySecretStore())
    monkeypatch.setattr(app_module,'ServiceNodeRepository',FakeNodes)
    monkeypatch.setattr(app_module,'shared_task_repository',lambda:object())
    response=client.post('/api/v39/deploy/resources/agent-partial/detect')
    assert response.status_code==200,response.text
    body=response.json()
    assert body['status']=='ready' and body['detection']['state']=='available',body
    assert {node['node_id'] for node in body['agent_nodes']}=={'partial-matrix-node','healthy-node'}
    partial=next(node for node in body['agent_nodes'] if node['node_id']=='partial-matrix-node')
    healthy=next(node for node in body['agent_nodes'] if node['node_id']=='healthy-node')
    assert partial['supported_chips']==['rk3568'] and set(partial['chip_capabilities'])=={'rk3568'}
    assert healthy['supported_chips']==['rk3588'] and set(healthy['chip_capabilities'])=={'rk3588'}
    assert set(body['supported_chips'])=={'rk3568','rk3588'} and 'rk3576' not in body['supported_chips']
    assert {chip:cap['precisions'] for chip,cap in body['chip_capabilities'].items()}=={
        'rk3568':['fp16'],'rk3588':['fp16']}


def test_rknn_probe_without_precision_evidence_stays_unselectable_until_explicit_matrix(monkeypatch):
    import types
    import platform_core.rknn_runtime as rknn_runtime
    from platform_core.conversion_environment_discovery import _agent_candidates
    monkeypatch.setattr(rknn_runtime.subprocess,'run',lambda *args,**kwargs:types.SimpleNamespace(
        returncode=0,stderr='',stdout='{"version":"2.3.2","onnx_version":"1.18.0","onnx_mapping_available":true,"supported_chips":["rk3568","rk3576"]}\n'))
    probe=rknn_runtime.probe_rknn_toolkit(sys.executable,target_chips=['rk3568','rk3576'])
    assert probe['available'] is True and probe['version']=='2.3.2' and probe['checked_at']
    assert probe['supported_chips']==['rk3568','rk3576']
    assert 'supported_precisions' not in probe and 'chip_capabilities' not in probe
    now=datetime.now(timezone.utc)
    def node_for(runtime_value):
        return {'node_id':'probe-source-node','display_name':'探针原始节点','connection_mode':'agent','online':True,
                'effective_capabilities':['conversion.rknn'],'last_heartbeat_at':probe['checked_at'],
                'runtime':{'rknn_toolkit2':runtime_value}}
    node=node_for(probe)
    items,failures=_agent_candidates([node],now)
    assert failures==[] and len(items)==1
    assert items[0]['state']=='not_checked' and items[0]['reason_code']=='precision_not_reported'
    assert items[0]['selectable'] is False and all(cap['precisions']==[] for cap in items[0]['chip_capabilities'])
    class FakeNodes:
        def __init__(self,_repository):pass
        def list_public(self):return [node]
    monkeypatch.setattr(app_module,'ServiceNodeRepository',FakeNodes)
    monkeypatch.setattr(app_module,'shared_task_repository',lambda:object())
    missing=app_module._detect_agent_deploy_resource(_agent_rknn_resource())
    assert missing['status']=='missing' and missing['supported_chips']==[] and missing['chip_capabilities']=={}
    assert missing['agent_nodes']==[] and '精度' in missing['message']
    explicit={**probe,'chip_capabilities':{'rk3568':{'precisions':['fp16']},'rk3576':{'precisions':['int8']}}}
    explicit_items,_=_agent_candidates([node_for(explicit)],now)
    caps={cap['chip']:cap['precisions'] for cap in explicit_items[0]['chip_capabilities']}
    assert explicit_items[0]['state']=='available' and explicit_items[0]['selectable'] is True
    assert caps=={'rk3568':['fp16'],'rk3576':['int8']}


def test_agent_onnx_detection_freshness_is_independent_from_rknn_probe_time(monkeypatch):
    now=datetime.now(timezone.utc).isoformat()
    stale='2000-01-01T00:00:00+00:00'
    def node(rknn_at,runtime_at):
        runtime={'rknn_toolkit2':{'available':True,'version':'2.3.2','checked_at':rknn_at,
            'supported_chips':['rk3588'],'supported_precisions':['fp16']}}
        if runtime_at is not None:runtime['checked_at']=runtime_at
        return {'node_id':'onnx-independent','display_name':'ONNX独立时效节点','connection_mode':'agent','online':True,
                'effective_capabilities':['conversion','conversion.rknn'],'last_heartbeat_at':now,'runtime':runtime}
    current=[node(stale,now)]
    class FakeNodes:
        def __init__(self,_repository):pass
        def list_public(self):return [json.loads(json.dumps(row)) for row in current]
    monkeypatch.setattr(app_module,'ServiceNodeRepository',FakeNodes)
    monkeypatch.setattr(app_module,'shared_task_repository',lambda:object())
    item={**_agent_rknn_resource(),'kind':'onnx'}
    fresh=app_module._detect_agent_deploy_resource(item)
    assert fresh['status']=='ready' and fresh['targets']==['onnx']
    current[:]=[node(now,stale)]
    expired=app_module._detect_agent_deploy_resource(item)
    assert expired['status']=='missing' and expired['targets']==[]
    assert '过期' in expired['message']
    current[:]=[node(stale,None)]
    fallback=app_module._detect_agent_deploy_resource(item)
    assert fallback['status']=='ready'


def test_explicit_agent_rknn_creation_persists_target_and_portable_contract(
    tmp_path, monkeypatch
):
    transport = FakeTransport(result=_rknn_contract())
    _model, _jobs, artifacts, repository = _patch_creation(
        monkeypatch, tmp_path, transport
    )
    monkeypatch.setattr(
        app_module,
        "_deploy_resource_by_id",
        lambda _resource_id: _agent_rknn_resource(),
    )
    monkeypatch.setattr(
        app_module,
        "_detect_agent_deploy_resource",
        lambda resource: dict(resource),
    )

    response = app_module.v39_create_deploy_job(
        "p1",
        app_module.DeployJobReq(
            source_id="version::algorithm-a::version-1",
            target="rockchip",
            resource_id="agent-rknn",
            params={
                "input_size": 640,
                "batch": 1,
                "chip": "rk3576",
                "precision": "fp16",
            },
        ),
    )

    assert response["job"]["remote_portability"]["status"] == "ready"
    assert transport.calls[0]["target"] == "rockchip"
    assert transport.calls[0]["params"]["chip"] == "rk3576"
    task = repository.created[0]
    assert task.kind is TaskKind.MODEL_CONVERSION
    assert task.required_capabilities == ("agent.remote",)
    request = artifacts.rows[(task.task_id, "request.json")]
    assert request["execution_mode"] == "agent"
    assert request["target"] == "rockchip"
    assert request["remote_execution"]["conversion"]["target"] == "rockchip"


def test_agent_rknn_int8_freezes_calibration_snapshot_before_task_staging(
    tmp_path, monkeypatch
):
    snapshot = _rknn_int8_snapshot()
    transport = FakeTransport(
        result=_rknn_int8_contract(snapshot),
        calibration_result=snapshot,
    )
    _model, jobs, artifacts, repository = _patch_creation(
        monkeypatch, tmp_path, transport
    )
    monkeypatch.setattr(
        app_module,
        "_deploy_resource_by_id",
        lambda _resource_id: _agent_rknn_resource(),
    )
    monkeypatch.setattr(
        app_module,
        "_detect_agent_deploy_resource",
        lambda resource: dict(resource),
    )
    monkeypatch.setattr(
        ConversionManagementService,
        "_deploy_prepare_calibration",
        staticmethod(lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("Agent INT8 must not build a central calibration_dir")
        )),
    )

    response = app_module.v39_create_deploy_job(
        "p1",
        app_module.DeployJobReq(
            source_id="version::algorithm-a::version-1",
            target="rockchip",
            resource_id="agent-rknn",
            params={
                "input_size": 640,
                "batch": 1,
                "chip": "rk3568",
                "precision": "int8",
            },
            dataset_id="default",
            calibration_split="train",
            calibration_count=100,
        ),
    )

    assert transport.calibration_calls == [{
        "project_id": "p1",
        "dataset_id": "default",
        "split": "train",
        "limit": 100,
    }]
    assert len(transport.calls) == 1
    assert transport.calls[0]["calibration_snapshot"] == snapshot
    assert repository.material_admissions == [{
        "project_id": "p1",
        "image_ids": ["cal-1", "cal-2"],
        "expected_inputs": snapshot["items"],
    }]
    assert transport.calls[0]["params"]["precision"] == "int8"
    assert transport.calls[0]["params"]["calibration_count"] == 2
    assert transport.calls[0]["params"]["calibration_snapshot"] == snapshot["snapshot_id"]
    job = response["job"]
    assert job["params"]["precision"] == "int8"
    assert job["params"]["calibration_count"] == 2
    assert job["params"]["calibration_snapshot"] == snapshot["snapshot_id"]
    assert job["calibration_dir"] == ""
    task = repository.created[0]
    assert task.kind is TaskKind.MODEL_CONVERSION
    assert task.required_capabilities == ("agent.remote",)
    request = artifacts.rows[(task.task_id, "request.json")]
    assert request["execution_mode"] == "agent"
    assert request["remote_execution"]["conversion"]["calibration"]["snapshot_id"] == snapshot["snapshot_id"]


def test_agent_rknn_int8_calibration_failure_leaves_no_task(
    tmp_path, monkeypatch
):
    transport = FakeTransport(
        result=_rknn_int8_contract(),
        calibration_error=RemoteExecutionTransportError(
            "REMOTE_CONVERSION_CALIBRATION_EMPTY",
            "no portable calibration images",
            409,
        ),
    )
    _model, _jobs, _artifacts, repository = _patch_creation(
        monkeypatch, tmp_path, transport
    )
    monkeypatch.setattr(
        app_module,
        "_deploy_resource_by_id",
        lambda _resource_id: _agent_rknn_resource(),
    )
    monkeypatch.setattr(
        app_module,
        "_detect_agent_deploy_resource",
        lambda resource: dict(resource),
    )

    with pytest.raises(PlatformError) as failure:
        app_module.v39_create_deploy_job(
            "p1",
            app_module.DeployJobReq(
                source_id="version::algorithm-a::version-1",
                target="rockchip",
                resource_id="agent-rknn",
                params={"chip": "rk3568", "precision": "int8"},
            ),
        )
    assert failure.value.code == "REMOTE_CONVERSION_CALIBRATION_EMPTY"
    assert repository.created == []
    assert transport.calls == []


def test_agent_rknn_unsupported_chip_is_rejected_before_job_staging(
    tmp_path, monkeypatch
):
    transport = FakeTransport(result=_rknn_contract())
    _model, _jobs, _artifacts, repository = _patch_creation(
        monkeypatch, tmp_path, transport
    )
    monkeypatch.setattr(
        app_module,
        "_deploy_resource_by_id",
        lambda _resource_id: _agent_rknn_resource(),
    )
    monkeypatch.setattr(
        app_module,
        "_detect_agent_deploy_resource",
        lambda resource: dict(resource),
    )

    with pytest.raises(app_module.HTTPException) as failure:
        app_module.v39_create_deploy_job(
            "p1",
            app_module.DeployJobReq(
                source_id="version::algorithm-a::version-1",
                target="rockchip",
                resource_id="agent-rknn",
                params={"chip": "rk3588", "precision": "fp16"},
            ),
        )
    assert failure.value.status_code == 400
    assert "rk3588" in str(failure.value.detail)
    assert repository.created == []
    assert transport.calls == []


def test_safe_launch_blocks_version_int8_before_resource_or_job_mutation(monkeypatch):
    monkeypatch.setattr(app_module, "_resolve_deploy_source", lambda *_: {
        "kind": "algorithm_version", "version_id": "v1",
    })
    accessed = []
    def lookup_resource(resource_id):
        accessed.append(resource_id)
        raise RuntimeError("resource lookup reached")
    monkeypatch.setattr(app_module, "_deploy_resource_by_id", lookup_resource)

    request = app_module.DeployJobReq(
        source_id="version::algo::v1", target="rockchip",
        resource_id="rknn", params={"precision": "int8", "chip": "rk3568"},
    )
    with pytest.raises(app_module.HTTPException) as blocked:
        app_module._v39_create_deploy_job_under_version_fence("project", request)
    assert blocked.value.status_code == 409
    assert "Snapshot" in str(blocked.value.detail)
    assert accessed == []

    safe_request = app_module.DeployJobReq(
        source_id="version::algo::v1", target="rockchip",
        resource_id="rknn", params={"precision": "fp16", "chip": "rk3568"},
    )
    with pytest.raises(RuntimeError, match="resource lookup reached"):
        app_module._v39_create_deploy_job_under_version_fence("project", safe_request)
    assert accessed == ["rknn"]


# RKNN resource truth: local conversion must not bypass the same checks as Agent.
def _local_rknn_resource(chips=None, status="ready"):
    return {
        "id": "a800-rknn",
        "name": "A800 RKNN",
        "mode": "local",
        "kind": "rockchip",
        "python_path": sys.executable,
        "status": status,
        "targets": ["rockchip"] if status == "ready" else [],
        "version": "2.3.2",
        "supported_chips": chips if chips is not None else ["rk3568", "rk3576"],
        "supported_precisions": ["fp16", "int8"],
        "chip_capabilities": {chip: {"precisions": ["fp16", "int8"]} for chip in (chips if chips is not None else ["rk3568", "rk3576"])},
        "last_checked_at": datetime.now(timezone.utc).isoformat(),
    }


def test_algorithm_version_omitted_precision_only_int8_rknn_is_blocked_before_calibration(
    tmp_path, monkeypatch
):
    transport = FakeTransport(result=_rknn_contract())
    model, jobs, artifacts, repository = _patch_creation(monkeypatch, tmp_path, transport)
    resource = _local_rknn_resource(chips=["rk3568"], status="ready")
    resource.update(
        supported_precisions=["int8"],
        chip_capabilities={"rk3568": {"precisions": ["int8"]}},
    )
    monkeypatch.setattr(app_module, "_deploy_resource_by_id", lambda _id: dict(resource))
    monkeypatch.setattr(
        app_module,
        "_resolve_deploy_source",
        lambda _project_id, _source_id: {**_source(model), "kind": "algorithm_version"},
    )
    monkeypatch.setattr(
        ConversionManagementService,
        "_deploy_prepare_calibration",
        staticmethod(lambda *_args, **_kwargs: pytest.fail(
            "blocked algorithm-version INT8 must not build live calibration images"
        )),
    )
    with pytest.raises(app_module.HTTPException) as failure:
        app_module.v39_create_deploy_job(
            "p1",
            app_module.DeployJobReq(
                source_id="version::algorithm-a::version-1",
                target="rockchip",
                resource_id="a800-rknn",
                params={"chip": "rk3568"},
            ),
        )
    assert failure.value.status_code == 409
    assert "Snapshot" in str(failure.value.detail)
    assert repository.created == [] and jobs == {}
    assert transport.calls == [] and transport.calibration_calls == []
    assert not (tmp_path / "deploy" / "jobs").exists()


def test_local_rknn_fp16_creation_uses_exact_resource_chip_and_python(tmp_path, monkeypatch):
    transport = FakeTransport(result=_rknn_contract())
    _model, jobs, _artifacts, repository = _patch_creation(monkeypatch, tmp_path, transport)
    resource = _local_rknn_resource()
    seen = []
    monkeypatch.setattr(app_module, "_deploy_resource_by_id", lambda _id: dict(resource))
    monkeypatch.setattr(app_module, "_detect_local_deploy_resource",
                        lambda row: (seen.append(row["python_path"]) or dict(row)))
    result = app_module.v39_create_deploy_job(
        "p1", app_module.DeployJobReq(
            source_id="version::algorithm-a::version-1", target="rockchip",
            resource_id="a800-rknn", params={"chip": "RK3568", "precision": "fp16"},
        )
    )
    assert result["ok"] is True
    job = result["job"]
    assert job["resource_id"] == "a800-rknn"
    assert job["resource"]["python_path"] == resource["python_path"]
    assert job["params"]["chip"] == "rk3568"
    assert seen == []  # job admission reuses the earlier explicit SDK evidence
    assert len(repository.created) == 1
    assert jobs[job["id"]]["resource_id"] == "a800-rknn"


@pytest.mark.parametrize("mode", ["local", "remote"])
@pytest.mark.parametrize("tool, matrix, ready", [
    (["int8"], {"rk3568": {"precisions": ["fp16"]}}, False),
    (["fp16"], {"rk3568": {"precisions": None}}, False),
    (["fp16"], None, False),
    (["fp16"], {"rk3568": ["fp16"], " RK3568 ": ["int8"]}, False),
    ([" FP16 "], {" RK3568 ": {"precisions": ["FP16"]}}, True),
])
def test_saved_rknn_evidence_agrees_across_discovery_preview_and_admission(
    tmp_path, monkeypatch, mode, tool, matrix, ready,
):
    import json
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from platform_core.conversion_environment_discovery_api import create_conversion_environment_discovery_router

    transport = FakeTransport(result=_rknn_contract())
    _, jobs, _, repository = _patch_creation(monkeypatch, tmp_path, transport)
    resource = _local_rknn_resource([" RK3568 "])
    resource.update(mode=mode, supported_precisions=tool, chip_capabilities=matrix)
    if mode == "remote":
        monkeypatch.setattr(app_module, "_remote_conversion_resource_online", lambda _: None)
    # The legacy matrix must not override an explicitly declared current matrix.
    resource["precision_capabilities"] = {"rk3568": ["fp16"]}
    monkeypatch.setattr(app_module, "_deploy_resource_by_id", lambda _: dict(resource))
    monkeypatch.setattr(app_module, "_authorize_business_file_project", lambda project_id: {"id": project_id})
    snapshot = tmp_path / "deploy_resources.json"
    snapshot.write_text(json.dumps([resource]), encoding="utf-8")
    monkeypatch.setattr(app_module, "DEPLOY_RESOURCES_FILE", snapshot)
    isolated = FastAPI()
    isolated.include_router(create_conversion_environment_discovery_router(lambda: snapshot, lambda: []))
    with TestClient(isolated) as client:
        response = client.post("/api/v66/projects/p1/conversion-environment/discover",
                               json={"mode": mode, "kind": "rockchip", "resource_id": resource["id"]})
    assert response.status_code == 200
    assert response.json()["failures"] == []
    candidate, = response.json()["items"]
    assert candidate["selectable"] is ready
    assert candidate["state"] == ("available" if ready else "not_checked")
    expected = ["fp16"] if ready else []
    assert [(cap["chip"], cap["precisions"]) for cap in candidate["chip_capabilities"]] == [("rk3568", expected)]

    public = app_module._deploy_resource_public(resource)
    assert public["supported_chips"] == ["rk3568"]
    assert public["chip_capabilities"] == {"rk3568": {"precisions": expected}}
    payload = app_module.DeployJobReq(source_id="version::algorithm-a::version-1", target="rockchip",
                                    resource_id=resource["id"], params={"chip": "rk3568", "precision": "fp16"})
    preview = app_module.v39_resolve_conversion("p1", payload)
    assert preview["ready"] is ready
    assert preview["allowed_precisions"] == expected
    if not ready:
        before = snapshot.read_bytes(), snapshot.stat().st_mtime_ns
        with pytest.raises(app_module.HTTPException) as failure:
            app_module.v39_create_deploy_job("p1", payload)
        assert failure.value.status_code == 400
        assert not repository.created and not jobs and not transport.calls
        assert (snapshot.read_bytes(), snapshot.stat().st_mtime_ns) == before
    elif mode == "local":
        assert app_module.v39_create_deploy_job("p1", payload)["ok"] is True
        assert len(repository.created) == 1


@pytest.mark.parametrize("chips, request_chip, state, sdk_version", [
    (["rk3568"], "rk3576", "ready", "2.3.2"),
    ([], "rk3568", "ready", "2.3.2"),
    (["rk3568", "rk3576"], "rk3568", "missing", "2.3.2"),
    (["rk3568", "rk3576"], "rk3588", "ready", "2.3.2"),
    (["rk3568"], "rk3568", "ready", ""),
])
def test_local_rknn_saved_evidence_rejects_unavailable_and_unsupported_before_job(
    tmp_path, monkeypatch, chips, request_chip, state, sdk_version,
):
    transport = FakeTransport(result=_rknn_contract())
    _model, _jobs, _artifacts, repository = _patch_creation(monkeypatch, tmp_path, transport)
    saved = _local_rknn_resource(chips, state)
    saved["version"] = sdk_version
    monkeypatch.setattr(app_module, "_deploy_resource_by_id", lambda _: dict(saved))
    monkeypatch.setattr(app_module, "_detect_local_deploy_resource",
                        lambda _: pytest.fail('formal admission must not rescan SDK'))
    with pytest.raises(app_module.HTTPException) as failure:
        app_module.v39_create_deploy_job(
            "p1", app_module.DeployJobReq(
                source_id="version::algorithm-a::version-1", target="rockchip",
                resource_id="a800-rknn", params={"chip": request_chip, "precision": "fp16"},
            )
        )
    assert failure.value.status_code == 400
    if not sdk_version:
        assert "SDK 版本证据" in failure.value.detail
    assert repository.created == []
    assert transport.calls == []


def test_rknn_auto_detect_keeps_custom_python_and_existing_resource_id(tmp_path, monkeypatch):
    original = _local_rknn_resource()
    rows = [dict(original)]
    monkeypatch.setattr(app_module, "_load_saved_deploy_resources",
                        lambda: [dict(row) for row in rows])
    monkeypatch.setattr(app_module, "_save_deploy_resources",
                        lambda value: rows.__setitem__(slice(None), [dict(row) for row in value]))
    monkeypatch.setattr(app_module, "_builtin_deploy_resources", lambda **_: [])
    monkeypatch.setattr(app_module, "_deploy_resource_runtime", lambda row: dict(row))
    seen = []
    def detect(row):
        seen.append(dict(row))
        if row["kind"] == "rockchip":
            return {**row, "status": "ready", "targets": ["rockchip"],
                    "supported_chips": ["rk3568", "rk3576"], "version": "2.3.2"}
        return {**row, "status": "missing", "targets": []}
    monkeypatch.setattr(app_module, "_detect_local_deploy_resource", detect)
    result = app_module.v39_detect_local_deploy_resources()
    assert result["ok"] is True
    assert rows[0]["id"] == original["id"]
    assert rows[0]["python_path"] == original["python_path"]
    assert rows[0]["supported_chips"] == ["rk3568", "rk3576"]
    assert [item["python_path"] for item in seen if item["kind"] == "rockchip"] == [
        original["python_path"]
    ]


def test_component_scan_publishes_done_only_after_rknn_capability(tmp_path, monkeypatch):
    scan_dir = tmp_path / "component-scans"
    scan_dir.mkdir()
    monkeypatch.setattr(app_module, "COMPONENT_SCAN_DIR", scan_dir)
    monkeypatch.setattr(app_module, "_load_saved_deploy_resources",
                        lambda: [_local_rknn_resource()])
    monkeypatch.setattr(app_module, "_detect_local_deploy_resource",
                        lambda row: dict(row))
    def core(scan_id):
        app_module._v40_scan_write(scan_id, {
            "id": scan_id, "status": "running", "progress": 98,
            "components": [], "capabilities": [], "summary": {},
        })
    monkeypatch.setattr(app_module, "_v41_old_component_scan", core)
    app_module._v40_run_component_scan("rknn-scan")
    current = app_module.read_json(scan_dir / "rknn-scan.json", {})
    latest = app_module.read_json(scan_dir / "latest.json", {})
    assert current["status"] == latest["status"] == "done"
    assert current["progress"] == latest["progress"] == 100
    assert any(item.get("key") == "rknn_toolkit2" and item["status"] == "ready"
               for item in latest["components"])
    assert any(item["name"] == "瑞芯微 RKNN" and item["status"] == "ready"
               for item in latest["capabilities"])


def test_conversion_source_resolver_rejects_empty_directory_and_unready_pt(tmp_path):
    service = object.__new__(ConversionManagementService)
    empty = service._resolve_version_source({})
    assert empty["blocked_code"] == "MODEL_PATH_EMPTY"

    directory = service._resolve_version_source({"stored_path": str(tmp_path)})
    assert directory["blocked_code"] == "MODEL_PATH_NOT_FILE"

    missing = service._resolve_version_source({"stored_path": str(tmp_path / "missing.pt")})
    assert missing["blocked_code"] == "MODEL_FILE_MISSING"

    checkpoint = tmp_path / "not-ready.pt"
    checkpoint.write_bytes(b"not-ready")
    not_ready = service._resolve_version_source({
        "pretrained_eligible": True, "pretrained_ready": False,
        "pretrained_security_status": "VERIFIED",
        "pretrained_model_path": str(checkpoint),
        "pretrained_sha256": "0" * 64, "pretrained_size_bytes": checkpoint.stat().st_size,
    })
    assert not_ready["blocked_code"] == "EXTERNAL_PT_NOT_READY"
    assert "下载" in not_ready["blocked_action"]


def test_conversion_source_requires_trusted_external_pt_security_status(tmp_path):
    checkpoint = tmp_path / "missing-security.pt"
    checkpoint.write_bytes(b"ready-but-no-security-verdict")
    digest = __import__("hashlib").sha256(checkpoint.read_bytes()).hexdigest()
    service = object.__new__(ConversionManagementService)
    version = {
        "id": "v1", "version_name": "v1", "model_origin": "external_import",
        "pretrained_eligible": True, "pretrained_ready": True,
        "pretrained_model_path": str(checkpoint),
        "pretrained_sha256": digest,
        "pretrained_size_bytes": checkpoint.stat().st_size,
    }
    blocked = service._resolve_version_source(version, verify_sha=True)
    assert blocked["blocked_code"] == "EXTERNAL_PT_SECURITY_UNVERIFIED"
    assert "安全验证" in blocked["blocked_message"]


def test_conversion_source_resolver_verifies_external_sha_and_actual_size(tmp_path):
    checkpoint = tmp_path / "history.pt"
    checkpoint.write_bytes(b"verified-history-pt")
    digest = __import__("hashlib").sha256(checkpoint.read_bytes()).hexdigest()
    service = object.__new__(ConversionManagementService)
    version = {
        "id": "v1", "version_name": "v1", "model_origin": "external_import",
        "pretrained_eligible": True, "pretrained_ready": True,
        "pretrained_security_status": "VERIFIED",
        "pretrained_model_path": str(checkpoint),
        "pretrained_sha256": digest,
        "pretrained_size_bytes": checkpoint.stat().st_size,
    }
    resolved = service._resolve_version_source(version, verify_sha=True)
    assert resolved["blocked_code"] == ""
    assert resolved["path"] == checkpoint.resolve()
    assert resolved["external"] is True

    changed = {**version, "pretrained_sha256": "f" * 64}
    mismatch = service._resolve_version_source(changed, verify_sha=True)
    assert mismatch["blocked_code"] == "EXTERNAL_PT_SHA256_CHANGED"


def test_orphan_conversion_directory_without_admission_is_rebuilt(tmp_path, monkeypatch):
    transport = FakeTransport(result=_contract())
    model, jobs, artifacts, repository = _patch_creation(monkeypatch, tmp_path, transport)
    request = app_module.DeployJobReq(
        source_id="version::algorithm-a::version-1", target="onnx",
        resource_id="local-onnx", params={"opset": 12},
        request_id="conversion-request-orphan",
    )
    job_dir = tmp_path / "deploy" / "jobs" / app_module._deploy_request_job_id("p1", request.request_id)
    (job_dir / "source").mkdir(parents=True)
    (job_dir / "source" / "partial.bin").write_bytes(b"partial")

    response = app_module.v39_create_deploy_job("p1", request)

    assert response["job"]["id"] == job_dir.name
    assert response["job"]["id"] in jobs
    assert not (job_dir / "source" / "partial.bin").exists()


def test_conversion_copy_failure_cleans_preparation_and_retry_succeeds(tmp_path, monkeypatch):
    transport = FakeTransport(result=_contract())
    model, jobs, artifacts, repository = _patch_creation(monkeypatch, tmp_path, transport)
    request = app_module.DeployJobReq(
        source_id="version::algorithm-a::version-1", target="onnx",
        resource_id="local-onnx", params={"opset": 12},
        request_id="conversion-request-copyfail",
    )
    job_dir = tmp_path / "deploy" / "jobs" / app_module._deploy_request_job_id("p1", request.request_id)
    original_copy = conversion_management_owner.shutil.copy2

    def fail_copy(*_args, **_kwargs):
        raise OSError(21, "Is a directory")

    monkeypatch.setattr(conversion_management_owner.shutil, "copy2", fail_copy)
    with pytest.raises(HTTPException) as raised:
        app_module.v39_create_deploy_job("p1", request)
    assert raised.value.status_code == 409
    assert "MODEL_COPY_FAILED" in str(raised.value.detail)
    assert not job_dir.exists()

    monkeypatch.setattr(conversion_management_owner.shutil, "copy2", original_copy)
    response = app_module.v39_create_deploy_job("p1", request)
    assert response["job"]["id"] in jobs
    assert artifacts.rows[(response["job"]["id"], "request.json")]["source_id"] == request.source_id
    assert response["job"]["source_path"].endswith("source.pt")


def test_orphan_with_active_admission_is_released_as_not_applied(tmp_path, monkeypatch):
    from platform_core.algorithm_repository import open_retirement_mutation_store

    transport = FakeTransport(result=_contract())
    model, jobs, artifacts, repository = _patch_creation(monkeypatch, tmp_path, transport)
    request = app_module.DeployJobReq(
        source_id="version::algorithm-a::version-1", target="onnx",
        resource_id="local-onnx", params={"opset": 12},
        request_id="conversion-request-admitted",
    )
    job_id = app_module._deploy_request_job_id("p1", request.request_id)
    service = app_module._conversion_management_service()
    source = _source(model)
    service._begin_conversion_admission(
        "p1", source, job_id, app_module._deploy_request_identity(request),
    )
    job_dir = tmp_path / "deploy" / "jobs" / job_id
    (job_dir / "source").mkdir(parents=True)

    response = app_module.v39_create_deploy_job("p1", request)

    assert response["job"]["id"] == job_id
    store, scope = open_retirement_mutation_store(tmp_path / "projects" / "p1" / "algorithms.json")
    assert store.reservation_list(**scope, algorithm_id="algorithm-a", unresolved_only=True) == []


def test_conversion_cleanup_stays_inside_the_request_id_lock(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event, get_ident

    transport = FakeTransport(result=_contract())
    model, jobs, artifacts, repository = _patch_creation(monkeypatch, tmp_path, transport)
    request = app_module.DeployJobReq(
        source_id="version::algorithm-a::version-1", target="onnx",
        resource_id="local-onnx", params={"opset": 12},
        request_id="conversion-request-lock-order",
    )
    job_id = app_module._deploy_request_job_id("p1", request.request_id)
    original_copy = conversion_management_owner.shutil.copy2
    original_rmtree = conversion_management_owner.shutil.rmtree
    copy_calls = {"count": 0}
    cleanup_started, allow_cleanup, second_entered = Event(), Event(), Event()
    entered = []

    def first_copy_fails(source, destination):
        copy_calls["count"] += 1
        if copy_calls["count"] == 1:
            raise OSError(21, "Is a directory")
        return original_copy(source, destination)

    def blocked_cleanup(target, *args, **kwargs):
        cleanup_started.set()
        assert allow_cleanup.wait(10)
        return original_rmtree(target, *args, **kwargs)

    original_create = ConversionManagementService._v39_create_deploy_job_with_version_fence

    def observe_entry(self, project_id, payload):
        entered.append(get_ident())
        if len(entered) > 1:
            second_entered.set()
        return original_create(self, project_id, payload)

    monkeypatch.setattr(conversion_management_owner.shutil, "copy2", first_copy_fails)
    monkeypatch.setattr(conversion_management_owner.shutil, "rmtree", blocked_cleanup)
    monkeypatch.setattr(
        ConversionManagementService, "_v39_create_deploy_job_with_version_fence", observe_entry,
    )

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(app_module.v39_create_deploy_job, "p1", request)
        assert cleanup_started.wait(10)
        second = pool.submit(app_module.v39_create_deploy_job, "p1", request)
        # The retry cannot enter the create owner while the first request is
        # still compensating under the same request-id lock.
        assert not second_entered.wait(0.2)
        allow_cleanup.set()
        with pytest.raises(HTTPException) as failed:
            first.result(timeout=20)
        second_result = second.result(timeout=20)

    assert failed.value.status_code == 409
    assert second_entered.is_set()
    assert second_result["job"]["id"] == job_id
    assert job_id in jobs
    assert artifacts.rows[(job_id, "request.json")]["source_id"] == request.source_id
    assert (tmp_path / "deploy" / "jobs" / job_id / "source" / model.name).is_file()


def test_project_model_orphan_with_durable_task_is_never_cleaned(tmp_path, monkeypatch):
    transport = FakeTransport(result=_contract())
    model, jobs, artifacts, repository = _patch_creation(monkeypatch, tmp_path, transport)
    request = app_module.DeployJobReq(
        source_id="model::source-model", target="onnx", resource_id="local-onnx",
        params={"opset": 12}, request_id="conversion-request-project-orphan",
    )
    job_id = app_module._deploy_request_job_id("p1", request.request_id)
    monkeypatch.setattr(
        app_module, "_resolve_deploy_source",
        lambda _project_id, _source_id: {
            "id": "model::source-model", "kind": "project_model",
            "name": model.name, "path": str(model), "config_path": "",
        },
    )
    task = app_module.TaskRecord.new(
        job_id, "p1", app_module.TaskKind.MODEL_CONVERSION,
        "request.json", "conversion:local",
    )
    repository.create(task)
    orphan = tmp_path / "deploy" / "jobs" / job_id / "source"
    orphan.mkdir(parents=True)
    (orphan / "owned.bin").write_bytes(b"owned")

    with pytest.raises(HTTPException) as blocked:
        app_module.v39_create_deploy_job("p1", request)

    assert blocked.value.status_code == 409
    assert repository.get(job_id) is task
    assert (orphan / "owned.bin").is_file()
    assert job_id not in jobs


def test_orphan_with_authorized_external_effect_is_not_marked_not_applied(tmp_path, monkeypatch):
    transport = FakeTransport(result=_contract())
    model, jobs, artifacts, repository = _patch_creation(monkeypatch, tmp_path, transport)
    request = app_module.DeployJobReq(
        source_id="version::algorithm-a::version-1", target="onnx",
        resource_id="local-onnx", params={"opset": 12},
        request_id="conversion-request-authorized-effect",
    )
    job_id = app_module._deploy_request_job_id("p1", request.request_id)
    service = app_module._conversion_management_service()
    admission = service._begin_conversion_admission(
        "p1", _source(model), job_id, app_module._deploy_request_identity(request),
    )
    retirement, scope, reservation, _digest = admission
    retirement.record_delivery_effect(
        **scope, reservation=reservation, effect_id="storage-upload",
        kind="storage_upload", natural_key=job_id, request_digest="",
    )
    orphan = tmp_path / "deploy" / "jobs" / job_id / "source"
    orphan.mkdir(parents=True)
    (orphan / "authorized.bin").write_bytes(b"authorized")

    with pytest.raises(HTTPException) as blocked:
        app_module.v39_create_deploy_job("p1", request)

    assert blocked.value.status_code == 409
    assert (orphan / "authorized.bin").is_file()
    assert job_id not in jobs
