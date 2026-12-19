from __future__ import annotations
from platform_core.conversion_management_service import ConversionManagementService
import platform_core.conversion_management_service as conversion_management_owner

import hashlib
import json
import pytest

import app as app_module
from platform_core.task_runtime import TaskKind, TaskStatus


class ReadyBoardNodes:
    def __init__(self, _repository):
        pass

    def list_public(self):
        return [{
            "node_id": "rk3568-board",
            "display_name": "RK3568 Board",
            "connection_mode": "agent",
            "online": True,
            "effective_capabilities": ["deployment-test.rknn"],
            "build_id": "board-build",
            "runtime": {
                "rknn_board": {
                    "available": True,
                    "chip": "rk3568",
                    "rknn_lite_version": "2.3.2",
                }
            },
        }]


class NoBoardNodes:
    def __init__(self, _repository):
        pass

    def list_public(self):
        return []


class FakeBoardTransport:
    def __init__(self):
        self.calls = []

    def stage_rknn_board_validation(self, **kwargs):
        self.calls.append(dict(kwargs))
        model = kwargs["model_path"]
        digest = hashlib.sha256(model.read_bytes()).hexdigest()
        return {
            "version": 1,
            "task_kind": "DEPLOYMENT_TEST",
            "transport": "object-storage-v1",
            "deployment": {
                "framework": "rknn",
                "runtime_format": "rknn",
                "confidence": 0,
                "input": {
                    "storage_source_id": "s3-main",
                    "object_key": "board/input.jpg",
                    "file_name": "input.jpg",
                    "size_bytes": 12,
                    "sha256": "a" * 64,
                },
                "model": {
                    "type": "object",
                    "storage_source_id": "s3-main",
                    "object_key": "board/model.rknn",
                    "file_name": model.name,
                    "size_bytes": model.stat().st_size,
                    "sha256": digest,
                },
                "board": {
                    "schema_version": 1,
                    "chip": kwargs["chip"],
                    "input_size": kwargs["input_size"],
                    "conversion_job_id": kwargs["conversion_job_id"],
                    "model_sha256": digest,
                    "model_size_bytes": model.stat().st_size,
                },
                "output": {
                    "storage_source_id": "s3-main",
                    "object_key": "board/result.jpg",
                    "file_name": "result.jpg",
                },
            },
        }


def seed_rknn_job(project_id: str, job_id: str = "convert-rknn") -> tuple[str, str]:
    job_dir = app_module._deploy_job_dir(project_id, job_id)
    artifacts = job_dir / "artifacts"
    artifacts.mkdir(parents=True, exist_ok=True)
    model = artifacts / "model_rk3568.rknn"
    model.write_bytes(b"rknn-board-model")
    digest = hashlib.sha256(model.read_bytes()).hexdigest()
    (artifacts / "manifest.json").write_text(json.dumps({
        "schema_version": 1,
        "target": {"kind": "rockchip", "chip": "rk3568", "precision": "fp16"},
        "status": "converted_unverified",
        "runtime_verified": False,
        "hardware_verified": False,
        "parameters": {"input_size": 640},
        "output": {
            "file_name": model.name,
            "size_bytes": model.stat().st_size,
            "sha256": digest,
        },
    }), encoding="utf-8")
    (job_dir / "job.json").write_text(json.dumps({
        "id": job_id,
        "project_id": project_id,
        "target": "rockchip",
        "status": "done",
        "params": {"input_size": 640, "chip": "rk3568", "precision": "fp16"},
        "runtime_verified": False,
        "hardware_verified": False,
        "validation_status": "converted_unverified",
        "outputs": [{
            "name": model.name,
            "path": str(model),
            "rel": f"artifacts/{model.name}",
        }],
    }), encoding="utf-8")
    return job_id, digest


def test_rknn_hardware_test_creates_agent_only_deployment_task(
    client, seeded_project, monkeypatch
):
    project_id, _image = seeded_project
    job_id, _digest = seed_rknn_job(project_id)
    transport = FakeBoardTransport()
    monkeypatch.setattr(app_module, "ServiceNodeRepository", ReadyBoardNodes)
    monkeypatch.setattr(conversion_management_owner, 'ServiceNodeRepository', app_module.ServiceNodeRepository)
    monkeypatch.setattr(app_module, "_remote_execution_transport_service", lambda: transport)

    preflight = client.get(
        f"/api/v39/projects/{project_id}/deploy/jobs/{job_id}/hardware-tests/preflight"
    )
    assert preflight.status_code == 200, preflight.text
    readiness = preflight.json()
    assert readiness["ready"] is True
    assert readiness["already_verified"] is False
    assert readiness["chip"] == "rk3568"
    assert readiness["model"]["sha256"] == _digest
    assert readiness["board_nodes"][0]["node_id"] == "rk3568-board"
    assert readiness["board_nodes"][0]["rknn_lite_version"] == "2.3.2"

    response = client.post(
        f"/api/v39/projects/{project_id}/deploy/jobs/{job_id}/hardware-tests",
        files={"file": ("verify.jpg", b"real-board-verification-image", "image/jpeg")},
    )
    assert response.status_code == 202, response.text
    body = response.json()
    task = app_module.shared_task_repository().get(body["id"])
    assert task is not None
    assert task.kind is TaskKind.DEPLOYMENT_TEST
    assert task.required_capabilities == ("agent.remote",)
    request = app_module.shared_task_artifacts().read_json(task.task_id, "request.json")
    assert request["execution_mode"] == "agent"
    assert request["runtime_format"] == "rknn"
    assert request["source_conversion_job_id"] == job_id
    assert request["remote_execution"]["deployment"]["board"]["chip"] == "rk3568"
    assert transport.calls[0]["input_size"] == 640
    assert body["board_nodes"][0]["node_id"] == "rk3568-board"


@pytest.mark.parametrize("interruption", [None, "after_freeze", "after_task_commit"])
def test_rknn_hardware_request_replays_exact_identity_and_retries_only_before_claim(client, seeded_project, monkeypatch, interruption):
    import uuid
    from platform_core import version_retirement_store
    from platform_core.algorithm_repository import open_retirement_mutation_store
    from platform_core.algorithms import attach_version

    project_id, _ = seeded_project
    algorithm = client.post(f"/api/v12/projects/{project_id}/algorithms", json={
        "name": "board-request-" + uuid.uuid4().hex[:8], "algorithm_type": "yolo_ultralytics",
    }).json()["algorithm"]
    attach_version(app_module.algorithms_file(project_id), algorithm["id"], {"id": "v1", "version_name": "V1"})
    job, model_sha = seed_rknn_job(project_id)
    file = app_module._deploy_job_dir(project_id, job) / "job.json"
    row = json.loads(file.read_text(encoding="utf-8"))
    row["source_id"] = f"version::{algorithm['id']}::v1"
    file.write_text(json.dumps(row), encoding="utf-8")
    transport = FakeBoardTransport()
    retirement, scope = open_retirement_mutation_store(app_module.algorithms_file(project_id))
    stage = transport.stage_rknn_board_validation

    def protected_stage(**kwargs):
        row, = retirement.reservation_list(**scope, algorithm_id=algorithm["id"], unresolved_only=True)
        assert row["state"] == "ACTIVE"
        assert app_module.shared_task_repository().get(kwargs["task_id"]) is None
        return stage(**kwargs)

    monkeypatch.setattr(transport, "stage_rknn_board_validation", protected_stage)
    monkeypatch.setattr(conversion_management_owner, "ServiceNodeRepository", ReadyBoardNodes)
    monkeypatch.setattr(app_module, "_remote_execution_transport_service", lambda: transport)
    upload = b"board-request-image"
    identity = {"request_id": uuid.uuid4().hex, "model_sha256": model_sha,
                "input_sha256": hashlib.sha256(upload).hexdigest()}
    base = f"/api/v39/projects/{project_id}/deploy/jobs/{job}/hardware-tests"
    lookup = base + "/by-request/" + identity["request_id"]
    assert client.get(lookup).status_code == 404
    files = {"file": ("verify.jpg", upload, "image/jpeg")}
    stamp = "2026-12-02T00:00:00+00:00"
    monkeypatch.setattr(version_retirement_store, "utc_now", lambda: stamp)
    if interruption:
        tasks = app_module.shared_task_repository()
        create = tasks.create

        def interrupt(record):
            if interruption == "after_task_commit":
                create(record)
            raise RuntimeError("isolated board admission interruption")

        with monkeypatch.context() as scoped:
            scoped.setattr(tasks, "create", interrupt)
            with pytest.raises(RuntimeError, match="isolated board admission interruption"):
                client.post(base, data=identity, files=files)
        active, = retirement.reservation_list(**scope, algorithm_id=algorithm["id"], unresolved_only=True)
        assert active["state"] == "ACTIVE"
        assert len(transport.calls) == 1
        if interruption == "after_task_commit":
            stamp = "2026-12-02T02:00:00+00:00"
    first = client.post(base, data=identity, files=files)
    assert first.status_code == 202, first.text
    task_id = first.json()["task_id"]
    assert client.get(lookup).json()["input_sha256"] == identity["input_sha256"]
    assert client.post(base, data=identity, files=files).json()["task_id"] == task_id
    assert len(transport.calls) == 1
    rows = retirement.reservation_list(**scope, algorithm_id=algorithm["id"])
    assert len(rows) == 1 and rows[0]["state"] == "RELEASED"
    assert rows[0]["evidence_json"]["task"]["natural_key"] == task_id
    assert client.post(base, data={**identity, "model_sha256": "d" * 64}, files=files).status_code == 409
    repository = app_module.shared_task_repository()
    assert repository.request_cancel(task_id).status is TaskStatus.CANCELLED
    assert client.post(f"/api/v61/projects/{project_id}/deployment-tests/{task_id}/retry").status_code == 409
    retried = client.post(lookup + "/retry")
    assert retried.status_code == 202, retried.text
    assert retried.json()["task_id"] == task_id
    assert len(transport.calls) == 1


def test_rknn_hardware_test_fails_before_task_creation_without_matching_board(
    client, seeded_project, monkeypatch
):
    project_id, _image = seeded_project
    job_id, _digest = seed_rknn_job(project_id, "convert-no-board")
    monkeypatch.setattr(app_module, "ServiceNodeRepository", NoBoardNodes)
    monkeypatch.setattr(conversion_management_owner, 'ServiceNodeRepository', app_module.ServiceNodeRepository)

    preflight = client.get(
        f"/api/v39/projects/{project_id}/deploy/jobs/{job_id}/hardware-tests/preflight"
    )
    assert preflight.status_code == 200, preflight.text
    readiness = preflight.json()
    assert readiness["ready"] is False
    assert readiness["already_verified"] is False
    assert readiness["board_nodes"] == []
    assert "RK3568" in readiness["reason"]
    assert "deployment-test.rknn" in readiness["solution"]

    before = app_module.shared_task_repository().list(
        project_id=project_id,
        kinds=(TaskKind.DEPLOYMENT_TEST,),
        limit=200,
    )

    response = client.post(
        f"/api/v39/projects/{project_id}/deploy/jobs/{job_id}/hardware-tests",
        files={"file": ("verify.jpg", b"image", "image/jpeg")},
    )
    assert response.status_code == 409
    body = response.json()
    assert body["code"] == "RKNN_BOARD_NODE_UNAVAILABLE"

    after = app_module.shared_task_repository().list(
        project_id=project_id,
        kinds=(TaskKind.DEPLOYMENT_TEST,),
        limit=200,
    )
    assert len(after.items) == len(before.items)


def test_rknn_hardware_preflight_reports_already_verified_without_allowing_new_task(
    client, seeded_project, monkeypatch
):
    project_id, _image = seeded_project
    job_id, _digest = seed_rknn_job(project_id, "convert-already-verified")
    job_dir = app_module._deploy_job_dir(project_id, job_id)
    manifest_path = job_dir / "artifacts" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["hardware_verified"] = True
    manifest["status"] = "hardware_verified"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    monkeypatch.setattr(app_module, "ServiceNodeRepository", ReadyBoardNodes)
    monkeypatch.setattr(conversion_management_owner, 'ServiceNodeRepository', app_module.ServiceNodeRepository)

    preflight = client.get(
        f"/api/v39/projects/{project_id}/deploy/jobs/{job_id}/hardware-tests/preflight"
    )
    assert preflight.status_code == 200
    body = preflight.json()
    assert body["ready"] is False
    assert body["already_verified"] is True
    assert "已完成板端 Runtime 验证" in body["reason"]

    response = client.post(
        f"/api/v39/projects/{project_id}/deploy/jobs/{job_id}/hardware-tests",
        files={"file": ("verify.jpg", b"image", "image/jpeg")},
    )
    assert response.status_code == 409
    assert "已完成板端 Runtime 验证" in response.text


def test_rknn_hardware_acceptance_report_requires_complete_durable_evidence(
    client, seeded_project
):
    project_id, _image = seeded_project
    job_id, digest = seed_rknn_job(project_id, "convert-report")
    job_dir = app_module._deploy_job_dir(project_id, job_id)
    manifest_path = job_dir / "artifacts" / "manifest.json"
    job_path = job_dir / "job.json"
    verification = {
        "task_id": "board-task-report",
        "execution_generation": 4,
        "verified_at": "2026-09-19T01:02:03+00:00",
        "node_id": "rk3568-board-report",
        "chip": "rk3568",
        "engine": "rknn-lite2",
        "rknn_lite_version": "2.3.2",
        "model_sha256": digest,
        "model_size_bytes": (job_dir / "artifacts" / "model_rk3568.rknn").stat().st_size,
        "input": {
            "file_name": "verify.jpg",
            "size_bytes": 1234,
            "sha256": "b" * 64,
        },
        "inference_ms": 11.25,
        "output_count": 3,
        "output_shapes": [[1, 84, 8400]],
    }
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest.update({
        "status": "hardware_verified",
        "runtime_verified": True,
        "hardware_verified": True,
        "validation_status": "hardware_verified",
        "hardware_verification": verification,
    })
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    job = json.loads(job_path.read_text(encoding="utf-8"))
    job.update({
        "runtime_verified": True,
        "hardware_verified": True,
        "validation_status": "hardware_verified",
        "hardware_verification": verification,
    })
    job_path.write_text(json.dumps(job), encoding="utf-8")

    response = client.get(
        f"/api/v39/projects/{project_id}/deploy/jobs/{job_id}/hardware-tests/report"
    )
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["status"] == "passed"
    assert report["accuracy_verified"] is False
    assert report["model"]["sha256"] == digest
    assert report["board"] == {
        "node_id": "rk3568-board-report",
        "rknn_lite_version": "2.3.2",
    }
    assert report["verification"]["task_id"] == "board-task-report"
    assert report["verification"]["input"]["sha256"] == "b" * 64
    assert report["verification"]["inference_ms"] == 11.25
    assert "不代表算法准确率" in report["statement"]

    download = client.get(
        f"/api/v39/projects/{project_id}/deploy/jobs/{job_id}/hardware-tests/report?download=true"
    )
    assert download.status_code == 200
    assert "attachment;" in download.headers["content-disposition"]
    assert "rknn-hardware-acceptance-convert-report.json" in download.headers["content-disposition"]


def test_rknn_hardware_acceptance_report_refuses_unverified_job(client, seeded_project):
    project_id, _image = seeded_project
    job_id, _digest = seed_rknn_job(project_id, "convert-report-unverified")
    response = client.get(
        f"/api/v39/projects/{project_id}/deploy/jobs/{job_id}/hardware-tests/report"
    )
    assert response.status_code == 409
    assert "尚未完成真实板端 Runtime 验证" in response.text


def test_version_deployment_projection_preserves_rknn_hardware_truth(monkeypatch):
    monkeypatch.setattr(app_module, "get_project", lambda _project_id: {"id": "project-projection"})
    monkeypatch.setattr(app_module, "list_algorithms_internal", lambda _project_id, **_kwargs: [{
        "id": "algorithm-projection",
        "name": "RKNN Projection",
        "versions": [{
            "id": "version-projection",
            "version_name": "20260924090000",
            "stored_path": "/models/best.pt",
        }],
    }])
    monkeypatch.setattr(ConversionManagementService, "_conversion_history_page", staticmethod(lambda _project_id, **_query: {"items": [{
        "id": "job-projection",
        "source_id": "version::algorithm-projection::version-projection",
        "source_name": "best.pt",
        "target": "rockchip",
        "status": "done",
        "stage": "hardware_verified",
        "progress": 100,
        "params": {"chip": "rk3568", "precision": "fp16"},
        "resource": {"name": "RKNN Agent"},
        "validation_status": "hardware_verified",
        "conversion_status": "hardware_verified",
        "runtime_verified": True,
        "hardware_verified": True,
        "hardware_verification": {
            "task_id": "board-task",
            "node_id": "rk3568-board",
            "chip": "rk3568",
            "rknn_lite_version": "2.3.2",
            "inference_ms": 10.5,
            "output_count": 3,
        },
        "task_id": "convert-task",
        "task_status": "SUCCEEDED",
        "worker_id": "agent:rknn",
        "outputs": [],
    }]}))

    body = app_module.v423_version_deployments(
        "project-projection",
        "algorithm-projection",
        "version-projection",
    )
    row = body["items"][0]
    assert row["hardware_verified"] is True
    assert row["runtime_verified"] is True
    assert row["validation_status"] == "hardware_verified"
    assert row["hardware_verification"]["node_id"] == "rk3568-board"
    assert row["task_status"] == "SUCCEEDED"
    assert row["worker_id"] == "agent:rknn"
    assert row["package_url"].endswith("/deploy/jobs/job-projection/package")
