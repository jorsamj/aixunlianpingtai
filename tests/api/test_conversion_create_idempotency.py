"""P0: a lost conversion-create HTTP response must not create a second job."""
from platform_core.conversion_management_service import ConversionManagementService

import json
import shutil
import pytest
from fastapi import HTTPException

import app as api


def _request(**overrides):
    return api.DeployJobReq(
        source_id="version::a1::v1", target="onnx", resource_id="local-onnx",
        params={"opset": 12}, request_id="conversion-request-00001", **overrides,
    )


def test_conversion_create_replay_uses_durable_receipt(monkeypatch, tmp_path):
    monkeypatch.setattr(api, "DATA_DIR", tmp_path)
    submitted = []

    def create(project_id, payload):
        submitted.append(payload.request_id)
        job = {
            "id": api._deploy_request_job_id(project_id, payload.request_id),
            "project_id": project_id, "request_id": payload.request_id,
            "request_identity": api._deploy_request_identity(payload),
            "status": "queued", "source_id": payload.source_id,
        }
        api._write_deploy_job(project_id, job)
        return {"ok": True, "job": job}

    monkeypatch.setattr(ConversionManagementService, "_v39_create_deploy_job_with_version_fence", staticmethod(create))
    monkeypatch.setattr(api, "get_project", lambda _: {"id": "p1"})
    monkeypatch.setattr(ConversionManagementService, "_overlay_durable_deploy_job", staticmethod(lambda job: job))
    first = api.v39_create_deploy_job("p1", _request())
    repeated = api.v39_create_deploy_job("p1", _request())
    by_request = api.v39_conversion_job_by_request("p1", "conversion-request-00001")

    assert first["job"]["id"] == repeated["job"]["id"]
    assert repeated["idempotent"] is True
    assert submitted == ["conversion-request-00001"]
    assert by_request["found"] is True
    assert by_request["job"]["id"] == first["job"]["id"]


def test_conversion_replay_rejects_different_body(monkeypatch, tmp_path):
    monkeypatch.setattr(api, "DATA_DIR", tmp_path)
    monkeypatch.setattr(api, "get_project", lambda _: {"id": "p1"})
    request = _request()
    job_id = api._deploy_request_job_id("p1", request.request_id)
    api._write_deploy_job("p1", {
        "id": job_id, "project_id": "p1", "request_id": request.request_id,
        "request_identity": api._deploy_request_identity(request),
    })
    with pytest.raises(HTTPException) as raised:
        api.v39_create_deploy_job("p1", request.model_copy(update={"target": "rockchip"}))
    assert raised.value.status_code == 409


def test_conversion_partial_preparation_without_admission_is_cleaned(monkeypatch, tmp_path):
    monkeypatch.setattr(api, "DATA_DIR", tmp_path)
    monkeypatch.setattr(api, "get_project", lambda _: {"id": "p1"})
    request = _request()
    path = api._deploy_job_dir("p1", api._deploy_request_job_id("p1", request.request_id))
    (path / "source").mkdir(parents=True)
    with pytest.raises(HTTPException) as raised:
        api.v39_create_deploy_job("p1", request)
    assert raised.value.status_code == 404
    assert not path.exists()
    status = api.v39_conversion_job_by_request("p1", request.request_id)
    assert status == {"ok": True, "found": False, "pending": False}


def test_conversion_request_id_requires_safe_token():
    with pytest.raises(HTTPException) as raised:
        api._deploy_request_job_id("p1", "../escape")
    assert raised.value.status_code == 422


def test_legacy_conversion_request_id_is_optional():
    assert _request().request_id
    assert api.DeployJobReq(source_id="src", target="onnx", resource_id="local").request_id == ""


def _conversion_service(monkeypatch, tmp_path):
    monkeypatch.setattr(api, "DATA_DIR", tmp_path)
    monkeypatch.setattr(api, "get_project", lambda _: {"id": "p1"})
    return api._conversion_management_service()


def _close_error(caught):
    detail = caught.value.detail
    return detail.get("code") if isinstance(detail, dict) else detail


def test_conversion_request_registration_close_and_late_create_rejected(monkeypatch, tmp_path):
    service = _conversion_service(monkeypatch, tmp_path)
    actor = '["local","alice"]'
    other = '["local","bob"]'
    request = _request()
    registered = service.v39_register_conversion_request("p1", request, actor_id=actor)
    assert registered["state"] == "registered"
    assert registered["request_identity"]

    again = service.v39_register_conversion_request("p1", request, actor_id=actor)
    assert again["state"] == "existing"
    with pytest.raises(HTTPException) as raised:
        service.v39_register_conversion_request("p1", request, actor_id=other)
    assert raised.value.status_code == 409
    assert _close_error(raised) == "CONVERSION_REQUEST_NOT_OWNER"
    with pytest.raises(HTTPException) as raised:
        service.v39_register_conversion_request(
            "p1", request.model_copy(update={"params": {"opset": 13}}), actor_id=actor)
    assert _close_error(raised) == "CONVERSION_REQUEST_IDENTITY_CONFLICT"

    with pytest.raises(HTTPException) as raised:
        service.v39_close_conversion_request("p1", request.request_id, request, actor_id=other)
    assert _close_error(raised) == "CONVERSION_REQUEST_NOT_OWNER"

    closed = service.v39_close_conversion_request("p1", request.request_id, request, actor_id=actor)
    assert closed == {"ok": True, "state": "closed", "closed": True, "idempotent": False}
    repeated = service.v39_close_conversion_request("p1", request.request_id, request, actor_id=actor)
    assert repeated == {"ok": True, "state": "closed", "closed": True, "idempotent": True}
    status = service.v39_conversion_job_by_request("p1", request.request_id)
    assert status == {"ok": True, "found": False, "pending": False, "closed": True}

    submitted = []

    def create(project_id, payload):
        submitted.append(payload.request_id)
        return {"ok": True, "job": {"id": "unexpected"}}

    monkeypatch.setattr(ConversionManagementService, "_v39_create_deploy_job_with_version_fence",
                        staticmethod(create))
    with pytest.raises(HTTPException) as raised:
        service.v39_create_deploy_job("p1", request, actor_id=actor)
    assert raised.value.status_code == 409
    assert _close_error(raised) == "CONVERSION_REQUEST_CLOSED"
    with pytest.raises(HTTPException) as raised:
        service.v39_create_deploy_job("p1", request)
    assert _close_error(raised) == "CONVERSION_REQUEST_CLOSED"
    assert submitted == []


def test_conversion_close_returns_created_not_closed(monkeypatch, tmp_path):
    service = _conversion_service(monkeypatch, tmp_path)
    actor = '["local","alice"]'
    request = _request()

    def create(project_id, payload):
        job = {
            "id": service._deploy_request_job_id(project_id, payload.request_id),
            "project_id": project_id, "request_id": payload.request_id,
            "request_identity": service._deploy_request_identity(payload),
            "status": "queued", "source_id": payload.source_id,
        }
        service._write_deploy_job(project_id, job)
        return {"ok": True, "job": job}

    monkeypatch.setattr(ConversionManagementService, "_v39_create_deploy_job_with_version_fence",
                        staticmethod(create))
    monkeypatch.setattr(ConversionManagementService, "_overlay_durable_deploy_job", staticmethod(lambda job: job))
    created = service.v39_create_deploy_job("p1", request, actor_id=actor)
    assert created["ok"] is True
    response = service.v39_close_conversion_request("p1", request.request_id, request, actor_id=actor)
    assert response["state"] == "created" and response["closed"] is False
    assert response["job"]["id"] == created["job"]["id"]
    assert service.v39_conversion_job_by_request("p1", request.request_id)["found"] is True


def test_conversion_close_blocks_preparation_directory_without_deleting(monkeypatch, tmp_path):
    service = _conversion_service(monkeypatch, tmp_path)
    actor = '["local","alice"]'
    request = _request()
    service.v39_register_conversion_request("p1", request, actor_id=actor)
    directory = service._deploy_job_dir("p1", service._deploy_request_job_id("p1", request.request_id))
    (directory / "source").mkdir(parents=True)
    marker = directory / "source" / "part.bin"
    marker.write_bytes(b"evidence")
    with pytest.raises(HTTPException) as raised:
        service.v39_close_conversion_request("p1", request.request_id, request, actor_id=actor)
    assert raised.value.status_code == 409
    assert _close_error(raised) == "CONVERSION_REQUEST_NOT_CLOSABLE"
    assert marker.read_bytes() == b"evidence"
    assert service.v39_conversion_job_by_request("p1", request.request_id)["pending"] is True


def test_conversion_registration_cannot_claim_historical_job_or_evidence(monkeypatch, tmp_path):
    service = _conversion_service(monkeypatch, tmp_path)
    actor = '["local","alice"]'
    request = _request()
    job_id = service._deploy_request_job_id("p1", request.request_id)
    service._write_deploy_job("p1", {
        "id": job_id, "project_id": "p1", "request_id": request.request_id,
        "request_identity": service._deploy_request_identity(request), "status": "queued",
    })
    with pytest.raises(HTTPException) as raised:
        service.v39_register_conversion_request("p1", request, actor_id=actor)
    assert _close_error(raised) == "CONVERSION_REQUEST_HISTORICAL_UNBOUND"
    existing = service.v39_close_conversion_request("p1", request.request_id, request, actor_id=actor)
    assert existing["state"] == "created" and existing["closed"] is False
    assert not (service.dependencies.deploy_root("p1") / "request-closures" / f"{job_id}.json").exists()


def test_conversion_closure_corrupt_and_coexistence_block_all_exits(monkeypatch, tmp_path):
    service = _conversion_service(monkeypatch, tmp_path)
    actor = '["local","alice"]'
    request = _request()
    service.v39_register_conversion_request("p1", request, actor_id=actor)
    service.v39_close_conversion_request("p1", request.request_id, request, actor_id=actor)
    job_id = service._deploy_request_job_id("p1", request.request_id)
    service._write_deploy_job("p1", {
        "id": job_id, "project_id": "p1", "request_id": request.request_id,
        "request_identity": service._deploy_request_identity(request), "status": "queued",
    })
    for call in (
        lambda: service.v39_conversion_job_by_request("p1", request.request_id),
        lambda: service.v39_close_conversion_request("p1", request.request_id, request, actor_id=actor),
        lambda: service.v39_create_deploy_job("p1", request, actor_id=actor),
    ):
        with pytest.raises(HTTPException) as raised:
            call()
        assert raised.value.status_code == 409
        assert _close_error(raised) == "CONVERSION_REQUEST_EVIDENCE_CONFLICT"
    closure_path = service._conversion_record_path(service.dependencies.deploy_root("p1"), job_id, "request-closures")
    closure_path.write_text("{broken", encoding="utf-8")
    (service._deploy_job_dir("p1", job_id) / "job.json").unlink()
    for call in (
        lambda: service.v39_conversion_job_by_request("p1", request.request_id),
        lambda: service.v39_close_conversion_request("p1", request.request_id, request, actor_id=actor),
        lambda: service.v39_create_deploy_job("p1", request, actor_id=actor),
    ):
        with pytest.raises(HTTPException) as raised:
            call()
        assert raised.value.status_code == 409
        assert _close_error(raised) == "CONVERSION_REQUEST_CLOSURE_CORRUPT"


def test_conversion_close_write_failure_preserves_original_request(monkeypatch, tmp_path):
    service = _conversion_service(monkeypatch, tmp_path)
    actor = '["local","alice"]'
    request = _request()
    service.v39_register_conversion_request("p1", request, actor_id=actor)

    def fail_write(*args, **kwargs):
        raise HTTPException(status_code=500, detail={"code": "CONVERSION_REQUEST_RECORD_WRITE_FAILED"})

    monkeypatch.setattr(ConversionManagementService, "_write_conversion_record", staticmethod(fail_write))
    with pytest.raises(HTTPException) as raised:
        service.v39_close_conversion_request("p1", request.request_id, request, actor_id=actor)
    assert raised.value.status_code == 500
    status = service.v39_conversion_job_by_request("p1", request.request_id)
    assert status == {"ok": True, "found": False, "pending": False}


def test_conversion_close_blocked_by_version_admission_regardless_of_request_source(monkeypatch, tmp_path):
    from platform_core.algorithm_repository import open_retirement_mutation_store

    service = _conversion_service(monkeypatch, tmp_path)
    actor = '["local","alice"]'
    request = _request()
    service.v39_register_conversion_request("p1", request, actor_id=actor)
    job_id = service._deploy_request_job_id("p1", request.request_id)
    project = tmp_path / "projects" / "p1"
    project.mkdir(parents=True, exist_ok=True)
    (project / "algorithms.json").write_text(json.dumps({"algorithms": [{"id": "a1", "versions": []}]}), encoding="utf-8")
    monkeypatch.setattr(api, "list_algorithms_internal", lambda project_id: [{"id": "a1", "versions": []}])
    retirement, scope = open_retirement_mutation_store(project / "algorithms.json")
    retirement.reserve(**scope, algorithm_id="a1", version_id="v1", writer="conversion",
                       kind="conversion_admission", owner=f"conversion-admission:{job_id}",
                       steps=["conversion"], ttl_seconds=3600)
    with pytest.raises(HTTPException) as raised:
        service.v39_close_conversion_request("p1", request.request_id, request, actor_id=actor)
    assert raised.value.status_code == 409
    assert _close_error(raised) == "CONVERSION_REQUEST_NOT_CLOSABLE"
    # A forged non-version source_id is rejected as an identity conflict and
    # still cannot skip the admission evidence check.
    forged = request.model_copy(update={"source_id": "model::forged"})
    with pytest.raises(HTTPException) as raised:
        service.v39_close_conversion_request("p1", forged.request_id, forged, actor_id=actor)
    assert raised.value.status_code == 409
    assert _close_error(raised) == "CONVERSION_REQUEST_IDENTITY_CONFLICT"


def test_conversion_closed_evidence_requires_matching_registration(monkeypatch, tmp_path):
    service = _conversion_service(monkeypatch, tmp_path)
    actor = '["local","alice"]'
    request = _request()
    service.v39_register_conversion_request("p1", request, actor_id=actor)
    service.v39_close_conversion_request("p1", request.request_id, request, actor_id=actor)
    job_id = service._deploy_request_job_id("p1", request.request_id)
    registration_path = service._conversion_record_path(
        service._conversion_record_root("p1", job_id), job_id, "request-registrations")
    original = registration_path.read_text(encoding="utf-8")
    # Missing accompanying registration blocks closed=true and repeated close.
    registration_path.unlink()
    for call in (
        lambda: service.v39_conversion_job_by_request("p1", request.request_id),
        lambda: service.v39_close_conversion_request("p1", request.request_id, request, actor_id=actor),
    ):
        with pytest.raises(HTTPException) as raised:
            call()
        assert raised.value.status_code == 409
        assert _close_error(raised) == "CONVERSION_REQUEST_EVIDENCE_CONFLICT"
    # Corrupt registration.
    registration_path.write_text("{broken", encoding="utf-8")
    with pytest.raises(HTTPException) as raised:
        service.v39_conversion_job_by_request("p1", request.request_id)
    assert _close_error(raised) == "CONVERSION_REQUEST_REGISTRATION_CORRUPT"
    # Identity and actor mismatch between registration and closure.
    record = json.loads(original)
    for mutate in (
        lambda value: {**value, "request_identity": "b" * 64},
        lambda value: {**value, "actor_id": '["local","bob"]'},
    ):
        registration_path.write_text(json.dumps(mutate(record), ensure_ascii=False), encoding="utf-8")
        with pytest.raises(HTTPException) as raised:
            service.v39_conversion_job_by_request("p1", request.request_id)
        assert raised.value.status_code == 409
        assert _close_error(raised) == "CONVERSION_REQUEST_EVIDENCE_CONFLICT"


def test_conversion_closed_evidence_conflicts_with_admission_and_survives_reinit(monkeypatch, tmp_path):
    from platform_core.algorithm_repository import open_retirement_mutation_store

    service = _conversion_service(monkeypatch, tmp_path)
    actor = '["local","alice"]'
    other = '["local","bob"]'
    request = _request()
    service.v39_register_conversion_request("p1", request, actor_id=actor)
    service.v39_close_conversion_request("p1", request.request_id, request, actor_id=actor)
    job_id = service._deploy_request_job_id("p1", request.request_id)

    # Re-initialize the service against the same isolated data directory.
    reinitialized = api._conversion_management_service()
    assert reinitialized.v39_conversion_job_by_request("p1", request.request_id) == {
        "ok": True, "found": False, "pending": False, "closed": True,
    }
    with pytest.raises(HTTPException) as raised:
        reinitialized.v39_create_deploy_job("p1", request, actor_id=actor)
    assert _close_error(raised) == "CONVERSION_REQUEST_CLOSED"
    assert reinitialized.v39_close_conversion_request(
        "p1", request.request_id, request, actor_id=actor)["idempotent"] is True
    with pytest.raises(HTTPException) as raised:
        reinitialized.v39_close_conversion_request("p1", request.request_id, request, actor_id=other)
    assert _close_error(raised) == "CONVERSION_REQUEST_NOT_OWNER"

    # A conflicting admission row makes closed evidence inconsistent.
    project = tmp_path / "projects" / "p1"
    project.mkdir(parents=True, exist_ok=True)
    (project / "algorithms.json").write_text(json.dumps({"algorithms": [{"id": "a1", "versions": []}]}), encoding="utf-8")
    monkeypatch.setattr(api, "list_algorithms_internal", lambda project_id: [{"id": "a1", "versions": []}])
    retirement, scope = open_retirement_mutation_store(project / "algorithms.json")
    retirement.reserve(**scope, algorithm_id="a1", version_id="v1", writer="conversion",
                       kind="conversion_admission", owner=f"conversion-admission:{job_id}",
                       steps=["conversion"], ttl_seconds=3600)
    for call in (
        lambda: reinitialized.v39_conversion_job_by_request("p1", request.request_id),
        lambda: reinitialized.v39_close_conversion_request("p1", request.request_id, request, actor_id=actor),
    ):
        with pytest.raises(HTTPException) as raised:
            call()
        assert raised.value.status_code == 409
        assert _close_error(raised) == "CONVERSION_REQUEST_EVIDENCE_CONFLICT"


def test_closed_evidence_four_exits_report_same_conflict_or_corruption(monkeypatch, tmp_path):
    from platform_core.algorithm_repository import open_retirement_mutation_store

    service = _conversion_service(monkeypatch, tmp_path)
    actor = '["local","alice"]'
    request = _request()
    service.v39_register_conversion_request("p1", request, actor_id=actor)
    service.v39_close_conversion_request("p1", request.request_id, request, actor_id=actor)
    job_id = service._deploy_request_job_id("p1", request.request_id)
    root = service._conversion_record_root("p1", job_id)
    registration_path = service._conversion_record_path(root, job_id, "request-registrations")
    closure_path = service._conversion_record_path(root, job_id, "request-closures")
    original_registration = registration_path.read_text(encoding="utf-8")
    original_closure = closure_path.read_text(encoding="utf-8")

    def calls(service_instance=service):
        return (
            ("query", lambda: service_instance.v39_conversion_job_by_request("p1", request.request_id)),
            ("close", lambda: service_instance.v39_close_conversion_request(
                "p1", request.request_id, request, actor_id=actor)),
            ("register", lambda: service_instance.v39_register_conversion_request(
                "p1", request, actor_id=actor)),
            ("create", lambda: service_instance.v39_create_deploy_job(
                "p1", request, actor_id=actor)),
        )

    def assert_conflict(expected_code, service_instance=service, *, expect_all=True):
        submitted = []
        monkeypatch.setattr(ConversionManagementService, "_v39_create_deploy_job_with_version_fence",
                            staticmethod(lambda project_id, payload: submitted.append(payload.request_id) or {"ok": True}))
        for label, call in calls(service_instance):
            with pytest.raises(HTTPException, match=".") as raised:
                call()
            assert raised.value.status_code == 409, label
            assert _close_error(raised) == expected_code, (label, _close_error(raised))
        assert submitted == []

    # Normal legitimately closed control.
    assert service.v39_conversion_job_by_request("p1", request.request_id)["closed"] is True
    assert service.v39_close_conversion_request(
        "p1", request.request_id, request, actor_id=actor)["idempotent"] is True
    for label, call in calls()[2:]:
        with pytest.raises(HTTPException) as raised:
            call()
        assert _close_error(raised) == "CONVERSION_REQUEST_CLOSED", label

    # Missing registration -> evidence conflict at all four exits.
    registration_path.unlink()
    assert_conflict("CONVERSION_REQUEST_EVIDENCE_CONFLICT")
    # Corrupt registration -> registration corrupt at all four exits.
    registration_path.write_text("{broken", encoding="utf-8")
    assert_conflict("CONVERSION_REQUEST_REGISTRATION_CORRUPT")
    record = json.loads(original_registration)
    # Identity and actor mismatch between registration and closure.
    registration_path.write_text(json.dumps({**record, "request_identity": "b" * 64}), encoding="utf-8")
    assert_conflict("CONVERSION_REQUEST_EVIDENCE_CONFLICT")
    registration_path.write_text(json.dumps({**record, "actor_id": '["local","bob"]'}), encoding="utf-8")
    assert_conflict("CONVERSION_REQUEST_EVIDENCE_CONFLICT")
    registration_path.write_text(original_registration, encoding="utf-8")

    # Task coexisting with closure.
    class FakeTaskRepository:
        def get(self, task_id):
            return object() if task_id == job_id else None
    original_task_repository = api.shared_task_repository
    monkeypatch.setattr(api, "shared_task_repository", lambda *args, **kwargs: FakeTaskRepository())
    assert_conflict("CONVERSION_REQUEST_EVIDENCE_CONFLICT")
    monkeypatch.setattr(api, "shared_task_repository", original_task_repository)

    # Preparation directory coexisting with closure.
    job_path = service._deploy_job_dir("p1", job_id)
    (job_path / "source").mkdir(parents=True)
    assert_conflict("CONVERSION_REQUEST_EVIDENCE_CONFLICT")
    assert (job_path / "source").exists()
    shutil.rmtree(job_path)
    # job.json coexisting with closure.
    service._write_deploy_job("p1", {
        "id": job_id, "project_id": "p1", "request_id": request.request_id,
        "request_identity": service._deploy_request_identity(request),
    })
    assert_conflict("CONVERSION_REQUEST_EVIDENCE_CONFLICT")
    (job_path / "job.json").unlink()
    shutil.rmtree(job_path)
    # Conflicting admission row.
    project = tmp_path / "projects" / "p1"
    project.mkdir(parents=True, exist_ok=True)
    (project / "algorithms.json").write_text(json.dumps({"algorithms": [{"id": "a1", "versions": []}]}), encoding="utf-8")
    monkeypatch.setattr(api, "list_algorithms_internal", lambda project_id: [{"id": "a1", "versions": []}])
    retirement, scope = open_retirement_mutation_store(project / "algorithms.json")
    retirement.reserve(**scope, algorithm_id="a1", version_id="v1", writer="conversion",
                       kind="conversion_admission", owner=f"conversion-admission:{job_id}",
                       steps=["conversion"], ttl_seconds=3600)
    assert_conflict("CONVERSION_REQUEST_EVIDENCE_CONFLICT")
    # Evidence files were never modified or removed by rejected calls.
    assert registration_path.read_text(encoding="utf-8") == original_registration
    assert closure_path.read_text(encoding="utf-8") == original_closure

    # Reinitialized service keeps the same conflict classification.
    reinitialized = api._conversion_management_service()
    assert_conflict("CONVERSION_REQUEST_EVIDENCE_CONFLICT", reinitialized)


def test_remaining_conversion_management_effective_http_contract():
    import re
    import app as application
    from types import SimpleNamespace
    try:
        from fastapi.routing import iter_route_contexts
        contexts = list(iter_route_contexts(application.app.routes))
    except ImportError:
        contexts = [SimpleNamespace(path=r.path, original_route=r) for r in application.app.routes if hasattr(r, "path")]
    expected = [
        ('post', '/api/v30/projects/{project_id}/model-export', 'v30_export_model_package', 'ModelExportReq', 'conversion_management'),
        ('post', '/api/v32/projects/{project_id}/model-export', 'v32_export_model_package', 'ModelExportReq', 'conversion_management'),
        ('get', '/api/v39/deploy/resources', 'v39_list_deploy_resources', None, 'conversion_management'),
        ('post', '/api/v39/deploy/resources', 'v39_create_deploy_resource', 'DeployResourceReq', 'conversion_management'),
        ('put', '/api/v39/deploy/resources/{resource_id}', 'v39_update_deploy_resource', 'DeployResourceReq', 'conversion_management'),
        ('delete', '/api/v39/deploy/resources/{resource_id}', 'v39_delete_deploy_resource', None, 'conversion_management'),
        ('post', '/api/v39/deploy/resources/{resource_id}/detect', 'v39_detect_deploy_resource', None, 'conversion_management'),
        ('post', '/api/v39/deploy/resources/{resource_id}/detect/start', 'v39_start_deploy_resource_detection', None, 'conversion_management'),
        ('get', '/api/v39/deploy/resources/{resource_id}/detect/status', 'v39_conversion_resource_detection_status', None, 'conversion_management'),
        ('post', '/api/v39/deploy/local/auto-detect', 'v39_detect_local_deploy_resources', None, 'conversion_management'),
        ('get', '/api/v39/projects/{project_id}/deploy/source-models', 'v39_deploy_source_models', None, 'conversion_management'),
        ('post', '/api/v39/projects/{project_id}/deploy/resolve', 'v39_resolve_conversion', 'DeployJobReq', 'conversion_management'),
        ('post', '/api/v39/projects/{project_id}/deploy/jobs', 'v39_create_deploy_job', 'DeployJobReq', 'conversion_management'),
        ('get', '/api/v39/projects/{project_id}/deploy/jobs/by-request/{request_id}', 'v39_conversion_job_by_request', None, 'conversion_management'),
        ('get', '/api/v39/projects/{project_id}/deploy/jobs/{job_id}/hardware-tests/preflight', 'v39_rknn_hardware_test_preflight', None, 'conversion_management'),
        ('get', '/api/v39/projects/{project_id}/deploy/jobs/{job_id}/hardware-tests/report', 'v39_rknn_hardware_acceptance_report', None, 'conversion_management'),
        ('post', '/api/v39/projects/{project_id}/deploy/jobs/{job_id}/hardware-tests', 'v39_create_rknn_hardware_test', None, 'conversion_management'),
        ('get', '/api/v39/projects/{project_id}/deploy/jobs', 'v39_list_deploy_jobs', None, 'conversion_management'),
        ('get', '/api/v39/projects/{project_id}/deploy/jobs/{job_id}', 'v39_get_deploy_job', None, 'conversion_management'),
        ('get', '/api/v39/projects/{project_id}/deploy/jobs/{job_id}/numeric-validations', 'v39_list_numeric_validations', None, 'conversion_management'),
        ('get', '/api/v39/projects/{project_id}/deploy/jobs/{job_id}/numeric-validations/{verification_id}', 'v39_get_numeric_validation', None, 'conversion_management'),
        ('post', '/api/v39/projects/{project_id}/deploy/jobs/{job_id}/numeric-validations', 'v39_create_numeric_validation', None, 'conversion_management'),
        ('get', '/api/v39/projects/{project_id}/deploy/jobs/{job_id}/log', 'v39_deploy_job_log', None, 'conversion_management'),
        ('post', '/api/v39/projects/{project_id}/deploy/jobs/{job_id}/stop', 'v39_stop_deploy_job', None, 'conversion_management'),
        ('delete', '/api/v39/projects/{project_id}/deploy/jobs/{job_id}', 'v39_delete_deploy_job', None, 'conversion_management'),
        ('get', '/api/v39/projects/{project_id}/deploy/jobs/{job_id}/package', 'v39_download_deploy_package', None, 'conversion_management'),
        ('get', '/api/v42/projects/{project_id}/algorithms/{algorithm_id}/versions/{version_id}/deployments', 'v423_version_deployments', None, 'conversion_management'),
        ('post', '/api/v61/projects/{project_id}/deployment-tests', 'create_deployment_test', None, 'deployment_validation'),
        ('get', '/api/v61/projects/{project_id}/deployment-test-creations/{creation_id}', 'get_deployment_creation', None, 'deployment_validation'),
        ('post', '/api/v61/projects/{project_id}/deployment-test-creations/{creation_id}/recover', 'recover_deployment_creation', None, 'deployment_validation'),
        ('get', '/api/v61/projects/{project_id}/deployment-tests/{task_id}', 'get_deployment_test', None, 'deployment_validation'),
        ('post', '/api/v61/projects/{project_id}/deployment-tests/{task_id}/retry', 'retry_deployment_test', None, 'deployment_validation'),
        ('post', '/api/v61/projects/{project_id}/deployment-tests/{task_id}/cancel', 'cancel_deployment_test', None, 'deployment_validation'),
        ('post', '/api/v64/projects/{project_id}/deployment-tests/{task_id}/feedback-evidence', 'promote_deployment_test_to_feedback_evidence', None, 'deployment_validation'),
    ]
    schema = application.app.openapi()
    for method, path, name, payload, owner in expected:
        operation = schema["paths"][path][method]
        assert operation["operationId"] == re.sub(r"\W", "_", name + path) + "_" + method
        matches = [c.original_route for c in contexts if c.path == path and method.upper() in getattr(c.original_route, "methods", set())]
        assert len(matches) == 1
        assert matches[0].endpoint.__module__ == "platform_core." + owner + "_api"
        if payload:
            assert operation["requestBody"]["content"]["application/json"]["schema"]["$ref"] == "#/components/schemas/" + payload
