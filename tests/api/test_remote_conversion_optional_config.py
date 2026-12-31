"""Regression: the legacy remote uploader must not treat an empty config path as '.'."""
from platform_core.conversion_management_service import ConversionManagementService
import platform_core.conversion_management_service as conversion_management_owner

import io
import json
import hashlib
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
import zipfile

import pytest

import app as api


@pytest.mark.parametrize("changed", [False, True])
def test_expired_conversion_admission_without_task_reconciles_original_request(tmp_path, monkeypatch, changed):
    from fastapi import HTTPException
    from platform_core.algorithm_repository import open_algorithm_repository
    from platform_core.task_runtime import ArtifactStore, TaskKind, TaskRepository
    from platform_core.version_retirement_store import RetirementStore

    project, task_id = "isolated-project", "half-committed-conversion"
    path = tmp_path / "projects" / project / "algorithms.json"
    catalog = open_algorithm_repository(path)
    catalog.create_algorithm({"id":"a1", "name":"Isolated conversion"})
    catalog.attach_version("a1", {"id":"v1", "version_name":"V1"})
    tasks = TaskRepository(tmp_path / "isolated-tasks.sqlite3")
    artifacts = ArtifactStore(tmp_path / "isolated-artifacts")
    monkeypatch.setattr(api, "DATA_DIR", tmp_path)
    monkeypatch.setattr(api, "shared_task_repository", lambda: tasks)
    monkeypatch.setattr(api, "shared_task_artifacts", lambda: artifacts)
    service = api._conversion_management_service()
    source = tmp_path / "isolated-source.onnx"
    source.write_bytes(b"isolated input")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    request = {"algorithm_id":"a1", "version_id":"v1", "execution_mode":"local"}
    job = {"id":task_id, "source_id":"version::a1::v1", "source_trace":{"sha256":digest},
           "source_path":str(source), "request_identity":"original-request", "target":"onnx"}
    admission = service._begin_conversion_admission(project, {"algorithm_id":"a1", "version_id":"v1"}, task_id, "original-request")
    store, scope, row, _ = admission
    service._record_conversion_effect(admission, "freeze-inputs", task_id, observation={"source_sha256":digest})
    service._record_conversion_effect(admission, "create-task", task_id, request_digest=service._conversion_task_digest(request))
    artifacts.atomic_write_json(task_id, "request.json", request)
    assert tasks.get(task_id) is None

    original_clock = RetirementStore._now
    monkeypatch.setattr(RetirementStore, "_now", lambda self:"2099-01-01T00:00:00+00:00" if self.db_path == store.db_path else original_clock(self))
    if changed:
        source.write_bytes(b"changes invalidate the original request")
        with pytest.raises(HTTPException, match="转换冻结证据不可安全恢复"):
            service._reconcile_conversion_admission(project, job)
        assert tasks.get(task_id) is None
        assert store.reservation_list(**scope, algorithm_id="a1", unresolved_only=True)[0]["state"] == "EXPIRED_UNRESOLVED"
        return

    service._reconcile_conversion_admission(project, job)
    task = tasks.get(task_id)
    assert task.kind is TaskKind.MODEL_CONVERSION and task.project_id == project and task.payload_ref == "request.json"
    assert artifacts.read_json(task_id, task.payload_ref) == request
    released, = store.reservation_list(**scope, algorithm_id="a1")
    assert released["reservation_id"] == row["reservation_id"] and released["state"] == "RELEASED"
    assert released["evidence_json"]["conversion"]["task_id"] == task_id
    service._reconcile_conversion_admission(project, job)
    assert len(tasks.list(project_id=project, kinds=[TaskKind.MODEL_CONVERSION]).items) == 1


def _probe_remote_upload(tmp_path, monkeypatch, params, *, source_override=None, version_bound=False, response_lost=False):
    job_dir = tmp_path / "remote-job"
    job_dir.mkdir()
    source = job_dir / "source.onnx"
    source.write_bytes(b"fixture-model")
    api.write_json(job_dir / "job.json", {
        "id": "remote-fixture",
        "resource_id": "remote-fixture-resource",
        "source_path": str(source) if source_override is None else source_override,
        "target": "onnx",
        "params": params,
        "status": "queued",
        **({"source_id": "version::a1::v1"} if version_bound else {}),
    })
    monkeypatch.setattr(ConversionManagementService, "_deploy_job_dir", staticmethod(lambda _project, _job_id: job_dir))
    monkeypatch.setattr(api, "_deploy_resource_by_id", lambda _resource_id: {
        "base_url": "https://remote-fixture.invalid", "api_key": "fixture-key",
    })
    monkeypatch.setattr(
        api, "request_external_auto_publish_for_conversion_if_enabled",
        lambda **_kwargs: None,
    )
    monkeypatch.setattr(conversion_management_owner, 'request_external_auto_publish_for_conversion_if_enabled', api.request_external_auto_publish_for_conversion_if_enabled)

    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("converted.onnx", b"fixture-result")
    uploads = []

    def fake_post(_url, *, files, **_kwargs):
        uploads.append({name: part[1].read() for name, part in files.items()})
        if version_bound:
            row, = store.reservation_list(**scope, algorithm_id="a1", unresolved_only=True)
            assert row["evidence_json"]["delivery_effects"]["remote-send"]["state"] == "AUTHORIZED"
        if response_lost:
            raise TimeoutError("isolated remote response lost")
        return SimpleNamespace(ok=True, text="", json=lambda: {"job_id": "remote-fixture-id"})

    def fake_get(url, **_kwargs):
        if url.endswith("/log"):
            return SimpleNamespace(ok=True, text="remote fixture log")
        if url.endswith("/artifacts.zip"):
            return SimpleNamespace(ok=True, content=archive.getvalue())
        return SimpleNamespace(
            ok=True, text="",
            json=lambda: {"status": "done", "stage": "mocked remote completion", "progress": 100},
        )

    monkeypatch.setattr(api.requests, "post", fake_post)
    monkeypatch.setattr(api.requests, "get", fake_get)
    if version_bound:
        from platform_core.algorithm_sql_store import AlgorithmSqlStore

        monkeypatch.setattr(api, "DATA_DIR", tmp_path)
        catalog = AlgorithmSqlStore(tmp_path / "projects" / "project-fixture" / "algorithms.json")
        catalog.ensure_ready()
        catalog.create_algorithm({"id": "a1", "name": "Version-bound remote test", "algorithm_type": "yolo_ultralytics"})
        catalog.attach_version("a1", {"id": "v1", "version_name": "V1"})
        service = api._conversion_management_service()
        admission = service._begin_conversion_admission("project-fixture", {"algorithm_id": "a1", "version_id": "v1"},
                                                        "remote-fixture", "request-digest")
        store, scope, _row, _digest = admission
        service._record_conversion_effect(admission, "freeze-inputs", "remote-fixture", observation={"source_sha256": hashlib.sha256(source.read_bytes()).hexdigest()})
        service._sync_remote_deploy_job("project-fixture", "remote-fixture", admission)
        saved, = store.reservation_list(**scope, algorithm_id="a1")
        if response_lost:
            assert saved["state"] == "ACTIVE"
            assert saved["evidence_json"]["delivery_effects"]["remote-send"]["state"] == "AUTHORIZED"
        else:
            assert saved["state"] == "RELEASED"
            assert saved["evidence_json"]["conversion"]["remote_job_id"] == "remote-fixture-id"
    else:
        api._sync_remote_deploy_job("project-fixture", "remote-fixture")
    return json.loads((job_dir / "job.json").read_text(encoding="utf-8")), uploads


@pytest.mark.parametrize("response_lost", [False, True])
def test_legacy_version_conversion_keeps_original_remote_send_receipt(tmp_path, monkeypatch, response_lost):
    job, uploads = _probe_remote_upload(tmp_path, monkeypatch, {}, version_bound=True, response_lost=response_lost)
    assert len(uploads) == 1
    assert job["status"] == ("failed" if response_lost else "done")


def test_legacy_remote_candidate_sync_preserves_evidence_without_resubmitting(tmp_path, monkeypatch):
    from tests.unit.test_remote_conversion_transport import _candidate_bundle
    job_dir = tmp_path / "remote-candidate"
    job_dir.mkdir()
    source = job_dir / "source.onnx"
    source.write_bytes(b"candidate-source")
    source_sha = hashlib.sha256(source.read_bytes()).hexdigest()
    job_id = "same-id"
    api.write_json(job_dir / "job.json", {
        "id": job_id, "resource_id": "remote-fixture-resource",
        "source_path": str(source), "target": "sophon",
        "source_trace": {"sha256": source_sha},
        "params": {"chip": "bm1688", "precision": "fp16"},
        "status": "running", "remote_job_id": job_id, "remote_upload_attempted": True,
    })
    monkeypatch.setattr(ConversionManagementService, "_deploy_job_dir", staticmethod(lambda _project, _job_id: job_dir))
    monkeypatch.setattr(api, "_deploy_resource_by_id", lambda _resource_id: {
        "base_url": "https://remote-fixture.invalid", "api_key": "fixture-key",
    })
    payload, public = _candidate_bundle(job_id=job_id, source_sha=source_sha)
    remote_job = {
        "status": "candidate_ready", "stage": "候选已生成",
        "message": "候选已生成 · 数值对照有差异", "progress": 100,
        "sophon_candidate": public, "sophon_quality_warning": public["quality_warning"],
    }
    calls = {"post": [], "get": []}

    def fake_post(*args, **kwargs):
        calls["post"].append(args)
        raise AssertionError("reconnect must not resubmit legacy remote conversion")

    def fake_get(url, **_kwargs):
        calls["get"].append(url)
        if url.endswith("/artifacts.zip"):
            return SimpleNamespace(ok=True, content=payload)
        if url.endswith("/log"):
            return SimpleNamespace(ok=True, text="candidate log")
        return SimpleNamespace(ok=True, text="", json=lambda: remote_job)

    monkeypatch.setattr(api.requests, "post", fake_post)
    monkeypatch.setattr(api.requests, "get", fake_get)
    service = api._conversion_management_service()
    service._sync_remote_deploy_job("p1", job_id)
    saved = json.loads((job_dir / "job.json").read_text(encoding="utf-8"))
    assert saved["status"] == "candidate_ready", saved.get("error")
    assert saved["conversion_status"] == "candidate_ready"
    assert saved["validation_status"] == "candidate_unverified"
    assert saved["sophon_candidate"]["terminal_status"] == "candidate_ready"
    assert saved["sophon_quality_warning"]["status"] == "failed"
    assert saved["outputs"] and all(row["sha256"] for row in saved["outputs"])
    assert (job_dir / "artifacts" / "model.bmodel").is_file()
    assert calls["post"] == []
    before = len(calls["get"])
    service._sync_remote_deploy_job("p1", job_id)
    assert len(calls["get"]) == before and calls["post"] == []


@pytest.mark.parametrize("case", ["matching", "wrong_job", "stale_attempt",
                                  "unsanitized", "old_remote_without_diagnostic",
                                  "old_remote_without_authoritative_attempt"])
def test_legacy_remote_failed_binding_diagnostic_validation(tmp_path, monkeypatch, case):
    from tests.unit.test_remote_conversion_transport import _binding_diagnostic

    job_dir = tmp_path / "remote-failed"
    job_dir.mkdir()
    source = job_dir / "source.onnx"
    source.write_bytes(b"failed-source")
    source_sha = hashlib.sha256(source.read_bytes()).hexdigest()
    # Local scheduling attempt 2 recovers the same remote conversion attempt 1;
    # matching must still be accepted through the legacy sync path.
    local_attempt = 2
    initial = {
        "id": "same-id", "resource_id": "remote-fixture-resource",
        "source_path": str(source), "target": "sophon",
        "source_trace": {"sha256": source_sha},
        "params": {"chip": "bm1688", "precision": "fp16"},
        "status": "running", "remote_job_id": "same-id",
        "remote_upload_attempted": True, "attempt": local_attempt,
        "sophon_failure_diagnostic": _binding_diagnostic(attempt=1),
        "sophon_quality_warning": {"stale": True},
    }
    api.write_json(job_dir / "job.json", initial)
    monkeypatch.setattr(ConversionManagementService, "_deploy_job_dir",
                        staticmethod(lambda _project, _job_id: job_dir))
    monkeypatch.setattr(api, "_deploy_resource_by_id", lambda _resource_id: {
        "base_url": "https://remote-fixture.invalid", "api_key": "fixture-key",
    })
    diagnostic = _binding_diagnostic(attempt=1)
    remote_attempt = 1
    if case == "wrong_job":
        diagnostic = _binding_diagnostic(job_id="other-job", attempt=1)
    elif case == "unsanitized":
        diagnostic = _binding_diagnostic(argv=["--model", "/data/platform/secret.bmodel"])
    elif case == "stale_attempt":
        remote_attempt = 2  # remote authoritative attempt 2 vs stale diagnostic attempt 1
    remote_job = {
        "id": "same-id", "attempt": remote_attempt, "status": "failed", "stage": "转换失败",
        "progress": 45, "message": "TPU IR 输出归属未确认",
        "error": "TPU IR 输出归属未确认",
        "error_code": "SOPHON_OUTPUT_BINDING_FAILED",
        "solution": "保留本次 BMODEL、质量告警与未执行检查报告",
    }
    if case != "old_remote_without_diagnostic":
        remote_job["sophon_failure_diagnostic"] = diagnostic
    if case in {"old_remote_without_diagnostic", "old_remote_without_authoritative_attempt"}:
        remote_job.pop("attempt", None)
    calls = {"post": [], "zip": 0, "log": []}

    def fake_post(*args, **kwargs):
        calls["post"].append(args)
        raise AssertionError("legacy reconnect must not resubmit")

    def fake_get(url, **_kwargs):
        if url.endswith("/artifacts.zip"):
            calls["zip"] += 1
            raise AssertionError("failed diagnostic job must not download artifacts")
        if url.endswith("/log"):
            calls["log"].append(url)
            return SimpleNamespace(ok=True, text="legacy remote failure log")
        return SimpleNamespace(ok=True, text="", json=lambda: remote_job)

    monkeypatch.setattr(api.requests, "post", fake_post)
    monkeypatch.setattr(api.requests, "get", fake_get)
    service = api._conversion_management_service()
    service._sync_remote_deploy_job("p1", "same-id")
    saved = json.loads((job_dir / "job.json").read_text(encoding="utf-8"))
    assert saved["status"] == "failed"
    assert saved["error_code"] == "SOPHON_OUTPUT_BINDING_FAILED"
    assert saved["error"] == "TPU IR 输出归属未确认"
    assert calls["post"] == [] and calls["zip"] == 0
    assert calls["log"] and (job_dir / "convert.log").read_text(encoding="utf-8") == "legacy remote failure log"
    if case == "matching":
        assert saved["sophon_failure_diagnostic"] == diagnostic
    else:
        assert "sophon_failure_diagnostic" not in saved
        assert "sophon_quality_warning" not in saved
    assert "sophon_failure_diagnostic" not in (saved.get("remote_status") or {})
    assert "sophon_quality_warning" not in (saved.get("remote_status") or {})
    assert not (job_dir / "artifacts").exists() or not list(
        (job_dir / "artifacts").glob("*.bmodel"))


@pytest.mark.parametrize("config", [None, "", "  ", "omitted"])
def test_blank_config_does_not_upload_current_directory(tmp_path, monkeypatch, config):
    params = {} if config == "omitted" else {"config_path": config}
    job, uploads = _probe_remote_upload(tmp_path, monkeypatch, params)
    assert job["status"] == "done", job.get("error")
    assert uploads == [{"source_model": b"fixture-model"}]
    assert {entry["name"] for entry in job["outputs"]} == {"converted.onnx"}


def test_valid_explicit_config_uploads_normally(tmp_path, monkeypatch):
    config = tmp_path / "model.yml"
    config.write_bytes(b"model: fixture")
    job, uploads = _probe_remote_upload(tmp_path, monkeypatch, {"config_path": str(config)})
    assert job["status"] == "done", job.get("error")
    assert uploads == [{"source_model": b"fixture-model", "config_file": b"model: fixture"}]


@pytest.mark.parametrize("kind", ["dot", "directory", "missing"])
def test_directory_or_missing_config_fails_before_upload(tmp_path, monkeypatch, kind):
    config = "." if kind == "dot" else str(
        tmp_path if kind == "directory" else tmp_path / "missing-model.yml"
    )
    job, uploads = _probe_remote_upload(tmp_path, monkeypatch, {"config_path": config})
    assert job["status"] == "failed"
    assert "远程转换配置文件不存在或不是有效文件" in job["error"]
    assert "Is a directory" not in job["error"]
    assert uploads == []


def test_blank_source_fails_before_upload(tmp_path, monkeypatch):
    job, uploads = _probe_remote_upload(tmp_path, monkeypatch, {}, source_override="")
    assert job["status"] == "failed"
    assert "远程转换源模型不存在或不是有效文件" in job["error"]
    assert uploads == []



def test_remote_receipt_uses_utc_and_freezes_real_output_identity(tmp_path, monkeypatch):
    job, uploads = _probe_remote_upload(tmp_path, monkeypatch, {})
    assert job["status"] == "done"
    stamp = datetime.fromisoformat(job["conversion_finished_at"])
    assert stamp.tzinfo is not None and stamp.utcoffset().total_seconds() == 0
    assert job["finished_at"] == job["conversion_finished_at"]
    assert job["conversion_completion_source"] == "local_artifact_receipt_utc"
    output = next(row for row in job["outputs"] if row["name"] == "converted.onnx")
    assert output["sha256"] == hashlib.sha256(b"fixture-result").hexdigest()
    assert output["size_bytes"] == len(b"fixture-result")
    assert output["rel"] == "artifacts/converted.onnx"
    assert uploads == [{"source_model": b"fixture-model"}]
