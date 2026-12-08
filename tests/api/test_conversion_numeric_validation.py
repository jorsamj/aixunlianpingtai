from platform_core.conversion_management_service import ConversionManagementService
import platform_core.conversion_management_service as conversion_management_owner
import platform_core.deployment_validation_service as deployment_validation_owner
import hashlib
import io
import json
from pathlib import Path

from fastapi import HTTPException, UploadFile
from PIL import Image
import pytest

import app as api


class FakeTasks:
    def __init__(self):
        self.records = {}
        self.created = 0

    def create(self, task):
        self.records[task.task_id] = task
        self.created += 1

    def get(self, task_id):
        return self.records.get(task_id)


class FakeArtifacts:
    def __init__(self):
        self.writes = {}

    def atomic_write_json(self, task_id, name, data):
        self.writes[(task_id, name)] = data


def _setup(monkeypatch, tmp_path):
    root = tmp_path / "deployment"
    job_dir = root / "jobs" / "j1"
    (job_dir / "source").mkdir(parents=True)
    (job_dir / "artifacts").mkdir(parents=True)
    pt = job_dir / "source" / "original.pt"
    onnx = job_dir / "artifacts" / "model.onnx"
    pt.write_bytes(b"frozen-source")
    onnx.write_bytes(b"frozen-onnx")
    job = {"id": "j1", "status": "blocked_by_hardware", "target": "sophon",
           "source_path": str(pt), "params": {"precision": "fp16", "input_color_order": "rgb"},
           "source_trace": {"sha256": api.sha256_file(pt)}}
    tasks, artifacts = FakeTasks(), FakeArtifacts()
    monkeypatch.setattr(api, "DATA_DIR", tmp_path)
    monkeypatch.setattr(api, "deploy_root", lambda project_id: root)
    monkeypatch.setattr(ConversionManagementService, "_deploy_job_dir", staticmethod(lambda project_id, job_id: job_dir))
    monkeypatch.setattr(ConversionManagementService, "_read_deploy_job", staticmethod(lambda project_id, job_id: job))
    monkeypatch.setattr(api, "shared_task_repository", lambda: tasks)
    monkeypatch.setattr(api, "shared_task_artifacts", lambda: artifacts)
    monkeypatch.setattr(api, "task_to_public", lambda task, repository: {"status": task.status.value})
    monkeypatch.setattr(conversion_management_owner, 'task_to_public', api.task_to_public)
    monkeypatch.setattr(deployment_validation_owner, 'task_to_public', api.task_to_public)
    return root, tasks, artifacts


def _image(name="test.png", invalid=False):
    if invalid:
        return UploadFile(file=io.BytesIO(b"broken image"), filename=name)
    output = io.BytesIO()
    Image.new("RGB", (32, 32), (20, 40, 60)).save(output, format="PNG")
    output.seek(0)
    return UploadFile(file=output, filename=name)


def test_numeric_verification_has_one_durable_task_and_idempotent_retry(monkeypatch, tmp_path):
    root, tasks, artifacts = _setup(monkeypatch, tmp_path)
    service = api._conversion_management_service()
    uploaded = _image()
    digest = hashlib.sha256(uploaded.file.getbuffer()).hexdigest()
    first = service.v39_create_numeric_validation("p1", "j1", [uploaded], request_id="stable-verification-1", sample_sha256=digest)
    second = service.v39_create_numeric_validation("p1", "j1", [_image()], request_id="stable-verification-1", sample_sha256=digest)
    with pytest.raises(HTTPException) as wrong_sample:
        service.v39_create_numeric_validation("p1", "j1", [_image(invalid=True)], request_id="stable-verification-1", sample_sha256=digest)
    assert wrong_sample.value.status_code == 409
    assert first["id"] == second["id"]
    assert second["idempotent"] is True
    assert tasks.created == 1
    receipt = api.read_json(root / "numeric-validations" / first["id"] / "request.json", {})
    assert receipt["source_sha256"]
    assert receipt["onnx_sha256"] == api.sha256_file(root / "jobs" / "j1" / "artifacts" / "model.onnx")
    assert receipt["bmodel_expected"] is True
    assert receipt["bmodel_path"] == ""
    assert receipt["image_names"] == ["image_01.png"]
    assert artifacts.writes[(first["id"], "request.json")]["execution_mode"] == "numeric_verification"
    assert api.v39_get_numeric_validation("p1", "j1", first["id"])["id"] == first["id"]
    service = api._conversion_management_service()
    assert service.v39_find_numeric_validation("p1", "j1", "stable-verification-1")["id"] == first["id"]
    with pytest.raises(HTTPException) as missing:
        service.v39_find_numeric_validation("p1", "j1", "different-request-1")
    assert missing.value.status_code == 404
    assert len(api.v39_list_numeric_validations("p1", "j1")["items"]) == 1


@pytest.mark.parametrize("gated", [False, True])
def test_version_numeric_admission_uses_durable_task_and_retirement_authority(monkeypatch, tmp_path, gated):
    from platform_core.errors import PlatformError
    from platform_core.task_runtime import ArtifactStore, FencedTaskRepository
    from platform_core.version_retirement_service import prepare_from_confirmed_preflight
    from platform_core.version_retirement_store import RetirementStore
    from tests.unit.test_algorithm_retirement_guard import _preflight, _prepare, _store

    root, _, _ = _setup(monkeypatch, tmp_path)
    project = tmp_path / "projects" / "p1"
    project.mkdir(parents=True)
    catalog = _store(project)
    tasks = FencedTaskRepository(tmp_path / "tasks.sqlite3")
    artifacts = ArtifactStore(tmp_path / "task-artifacts")
    monkeypatch.setattr(api, "shared_task_repository", lambda: tasks)
    monkeypatch.setattr(api, "shared_task_artifacts", lambda: artifacts)
    service = api._conversion_management_service()
    job = service._read_deploy_job("p1", "j1")
    job["source_id"] = "version::a::v5"
    if gated:
        _prepare(catalog)
        with pytest.raises(PlatformError) as blocked:
            service.v39_create_numeric_validation("p1", "j1", [_image()], request_id="retire-gated")
        assert blocked.value.code in {"RETIREMENT_IN_PROGRESS", "ALGORITHM_VERSION_RETIRED"}
        assert not any((root / "numeric-validations").iterdir())
        return

    preflight = _preflight(catalog)
    create = tasks.create

    def check_freeze_before_create(record):
        assert artifacts.read_json(record.task_id, record.payload_ref)["version_id"] == "v5"
        assert tasks.get(record.task_id) is None
        during = _preflight(catalog)
        assert during["preflight_passed"] is False
        assert during["reservation_watermark"]["unresolved"] == 1
        return create(record)

    monkeypatch.setattr(tasks, "create", check_freeze_before_create)
    result = service.v39_create_numeric_validation("p1", "j1", [_image()], request_id="retire-visible")
    task = tasks.get(result["id"])
    request = artifacts.read_json(task.task_id, task.payload_ref)
    assert (request["algorithm_id"], request["version_id"]) == ("a", "v5")
    rows = RetirementStore(catalog.db_path).reservation_list(project_id="p1", algorithm_id="a")
    assert len(rows) == 1 and rows[0]["state"] == "RELEASED"
    assert rows[0]["evidence_json"]["task"]["natural_key"] == task.task_id
    assert set(rows[0]["evidence_json"]["delivery_effects"]) == {"freeze-inputs", "create-task"}
    assert catalog.algorithm_revision("a") == preflight["algorithm_revision"]
    with pytest.raises(PlatformError) as conflict:
        prepare_from_confirmed_preflight(catalog, preflight=preflight, operator="ops", lease_owner="retire")
    assert conflict.value.code == "RETIREMENT_RESERVATION_WATERMARK_CHANGED"
    def active_references(algorithm, version):
        return api._algorithm_catalog_service()._algorithm_version_active_references("p1", algorithm, version)

    fresh = _preflight(catalog, active_references=active_references)
    assert fresh["preflight_passed"] is False
    assert any(reference["id"] == task.task_id for reference in fresh["active_references"])
    assert tasks.request_cancel(task.task_id).status.value == "CANCELLED"
    after_cancel = _preflight(catalog, active_references=active_references)
    assert after_cancel["preflight_passed"] is True, after_cancel["blockers"]


def test_conflicting_idempotency_receipt_returns_409_and_preserves_existing_task(monkeypatch, tmp_path):
    root, tasks, _ = _setup(monkeypatch, tmp_path)
    first = api.v39_create_numeric_validation("p1", "j1", [_image()], request_id="conflict-verification-01")
    path = root / "numeric-validations" / first["id"] / "request.json"
    receipt = api.read_json(path, {})
    receipt["request_id"] = "another-request-identity"
    path.write_text(json.dumps(receipt, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(HTTPException) as raised:
        api.v39_create_numeric_validation("p1", "j1", [_image()], request_id="conflict-verification-01")
    assert raised.value.status_code == 409
    assert path.is_file()
    assert tasks.created == 1


def test_orphaned_numeric_directory_fails_closed_without_deleting_evidence(monkeypatch, tmp_path):
    root, tasks, _ = _setup(monkeypatch, tmp_path)
    request_id = "orphan-verification-01"
    verification_id = "nv_" + hashlib.sha256(f"p1:j1:{request_id}".encode()).hexdigest()[:24]
    existing = root / "numeric-validations" / verification_id
    existing.mkdir(parents=True)
    (existing / "forensics.txt").write_text("keep", encoding="utf-8")
    with pytest.raises(HTTPException) as raised:
        api.v39_create_numeric_validation("p1", "j1", [_image()], request_id=request_id)
    assert raised.value.status_code == 409
    assert (existing / "forensics.txt").read_text(encoding="utf-8") == "keep"
    assert tasks.created == 0


def test_corrupt_image_is_rejected_without_leaking_partial_files(monkeypatch, tmp_path):
    root, tasks, _ = _setup(monkeypatch, tmp_path)
    try:
        api.v39_create_numeric_validation("p1", "j1", [_image(invalid=True)], request_id="invalid-verification-1")
        assert False, "broken image should be rejected"
    except HTTPException as error:
        assert error.status_code == 422
    assert tasks.created == 0
    assert not list((root / "numeric-validations").glob("nv_*"))


def test_numeric_verification_identifier_cannot_traverse(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path)
    try:
        api._numeric_conversion_dir("p1", "../../other")
        assert False, "traversal must reject"
    except HTTPException as error:
        assert error.status_code == 422


def test_numeric_report_cannot_be_reused_across_project(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path)
    receipt = api.v39_create_numeric_validation("p1", "j1", [_image()], request_id="project-isolation-0001")
    try:
        api.v39_get_numeric_validation("another-project", "j1", receipt["id"])
        assert False, "different project should not receive the report"
    except HTTPException as error:
        assert error.status_code == 404


def test_numeric_validation_resolves_manifest_artifact_not_alphabetical_stale_file(monkeypatch, tmp_path):
    root, tasks, _ = _setup(monkeypatch, tmp_path)
    artifact_dir = root / "jobs" / "j1" / "artifacts"
    trusted = artifact_dir / "model.onnx"
    (artifact_dir / "a_old.onnx").write_bytes(b"stale")
    (artifact_dir / "manifest.json").write_text(json.dumps({"outputs": [{
        "name": "model.onnx", "sha256": api.sha256_file(trusted), "size_bytes": trusted.stat().st_size,
    }]}), encoding="utf-8")
    created = api.v39_create_numeric_validation("p1", "j1", [_image()], request_id="unique-artifact-0001")
    receipt = api.read_json(root / "numeric-validations" / created["id"] / "request.json", {})
    assert receipt["onnx_path"] == str(trusted.resolve())
    assert receipt["artifact_identity"]["onnx"] == "verified"
    assert tasks.created == 1


def test_numeric_validation_rejects_tampered_manifest_artifact(monkeypatch, tmp_path):
    root, tasks, _ = _setup(monkeypatch, tmp_path)
    artifact_dir = root / "jobs" / "j1" / "artifacts"
    (artifact_dir / "manifest.json").write_text(json.dumps({"outputs": [{
        "name": "model.onnx", "sha256": "a" * 64, "size_bytes": 11,
    }]}), encoding="utf-8")
    with pytest.raises(HTTPException, match="SHA256"):
        api.v39_create_numeric_validation("p1", "j1", [_image()], request_id="tampered-artifact-01")
    assert tasks.created == 0


def test_numeric_validation_freezes_thresholds_and_rejects_changed_idempotency(monkeypatch, tmp_path):
    root, tasks, _ = _setup(monkeypatch, tmp_path)
    created = api.v39_create_numeric_validation("p1", "j1", [_image()], request_id="threshold-identity-1",
                                                confidence=0.42, nms_iou=0.62)
    receipt = api.read_json(root / "numeric-validations" / created["id"] / "request.json", {})
    assert receipt["confidence"] == 0.42 and receipt["nms_iou"] == 0.62
    with pytest.raises(HTTPException, match="阈值不同"):
        api.v39_create_numeric_validation("p1", "j1", [_image()], request_id="threshold-identity-1",
                                         confidence=0.25, nms_iou=0.62)
    with pytest.raises(HTTPException, match="0 与 1"):
        api.v39_create_numeric_validation("p1", "j1", [_image()], confidence=float('nan'))
    assert tasks.created == 1
