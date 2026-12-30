import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest

import app as api
from platform_core.conversion import file_record
from platform_core.conversion_management_service import ConversionManagementService
from platform_core.deployment import sophon_quality as quality
from platform_core.task_runtime import TaskKind, TaskStatus


def _make_original(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "DATA_DIR", tmp_path)
    monkeypatch.setattr(api, "get_project", lambda _: {"id": "p1"})
    service = api._conversion_management_service()
    old_id = "a" * 12
    old_dir = service._deploy_job_dir("p1", old_id)
    work = old_dir / "work"
    work.mkdir(parents=True)
    source = work / "model.onnx"
    source.write_bytes(b"onnx source fixture")
    identity = {
        "project_id": "p1", "source_id": "version::algo::version", "resource_id": "sophon-local",
        "source_trace": {"algorithm_id": "algo", "version_id": "version", "sha256": "a" * 64},
        "source_sha256": "a" * 64,
        "parameters": {"chip": "bm1688", "precision": "fp16"},
        "sdk_version": "1.30.2", "tools": {}, "python": {},
    }
    checkpoint = work / "sophon_onnx_checkpoint.json"
    checkpoint.write_text(json.dumps({
        "job_id": old_id, "attempt": 2, "identity": identity,
        "onnx": file_record(source),
    }), encoding="utf-8")
    exception = quality.build_exception(
        category="numeric_tolerance", stage="TOP_MLIR_SUPPLEMENTAL_SAMPLE",
        sample_id="bright", output_name="output_Concat",
        metric="coordinate_max_abs_error",
        details={"max_abs_error": 0.00381469726562, "budget": 0.00244140625,
                 "input_extent": 640, "p99_abs_error": 0.001,
                 "thresholds_checked": False, "nms_checked": False},
        original_error_code="SOPHON_TRANSFORM_NUMERIC_FAILED",
        original_message="TOP 坐标绝对误差超过输入像素尺度预算",
        original_job_id=old_id, attempt=2, checkpoint_identity=identity,
        identity={"onnx": file_record(source)}, sdk_version="1.30.2",
        contract={"input_shape": [1, 3, 640, 640]}, failed_tensor="score_Sigmoid",
    )
    job = {
        "id": old_id, "project_id": "p1", "source_id": "version::algo::version",
        "resource_id": "sophon-local", "target": "sophon", "status": "failed",
        "error_code": "SOPHON_TRANSFORM_NUMERIC_FAILED",
        "requested_params": {"chip": "bm1688", "precision": "fp16"},
        "source_trace": identity["source_trace"], "quality_exception": exception,
        "params": {"chip": "bm1688", "precision": "fp16"},
    }
    (old_dir / "job.json").write_text(json.dumps(job), encoding="utf-8")
    task = SimpleNamespace(task_id=old_id, project_id="p1", kind=TaskKind.MODEL_CONVERSION,
                           status=TaskStatus.FAILED, attempt=2, result_ref="conversion/result.json")
    receipt = {"job_id": old_id, "sophon_onnx_checkpoint": {
        **file_record(checkpoint), "attempt": 2}}
    task_map = {old_id: task}
    receipts = {(old_id, "conversion/result.json"): receipt}

    class Repository:
        def get(self, task_id):
            return task_map.get(str(task_id))

    class Artifacts:
        def read_json(self, task_id, ref, default=None):
            return receipts.get((str(task_id), str(ref)), default)

        def atomic_write_json(self, task_id, ref, value):
            receipts[(str(task_id), str(ref))] = dict(value)

    monkeypatch.setattr(api, "shared_task_repository", lambda: Repository())
    monkeypatch.setattr(api, "shared_task_artifacts", lambda: Artifacts())
    return service, old_dir, exception, checkpoint, receipts


def _payload(exception, checkpoint, request_id="quality-request-00001", **overrides):
    return api.DeployJobReq(
        source_id="version::algo::version", target="sophon", resource_id="sophon-local",
        request_id=request_id,
        params={"chip": "bm1688", "precision": "fp16",
                "sophon_resume_onnx_from": exception["original_job_id"]},
        sophon_quality_confirmation={
            "schema": quality.CONTINUATION_SCHEMA, "action": "continue_compile",
            "original_job_id": exception["original_job_id"], "attempt": exception["attempt"],
            "failure_digest": exception["failure_digest"],
            "checkpoint_sha256": file_record(checkpoint)["sha256"], "acknowledged": True,
        },
        **overrides,
    )


def test_quality_continuation_projection_and_idempotent_creation(tmp_path, monkeypatch):
    _, old_dir, exception, checkpoint, _ = _make_original(tmp_path, monkeypatch)
    created = []
    service = api._conversion_management_service()

    def fake_create(project_id, payload):
        created.append(payload)
        job_id = api._deploy_request_job_id(project_id, payload.request_id)
        job = {
            "id": job_id, "project_id": project_id, "source_id": payload.source_id,
            "target": payload.target, "resource_id": payload.resource_id,
            "request_id": payload.request_id,
            "request_identity": api._deploy_request_identity(payload),
            "status": "queued", "requested_params": dict(payload.params),
            "quality_continuation": {"decision_id": quality.decision_id(
                project_id, exception["original_job_id"], exception["attempt"],
                exception["failure_digest"], file_record(checkpoint)["sha256"])},
        }
        api._write_deploy_job(project_id, job)
        return {"ok": True, "job": job}

    monkeypatch.setattr(ConversionManagementService, "_v39_create_deploy_job_with_version_fence",
                        staticmethod(fake_create))
    projection = api.v39_get_deploy_job("p1", exception["original_job_id"])
    quality_view = projection["sophon_quality_continuation"]
    assert quality_view["available"] is True
    assert quality_view["exception"]["sample_id"] == "bright"
    assert quality_view["exception"]["details"]["max_abs_error"] == pytest.approx(0.00381469726562)
    assert quality_view["exception"]["preserved_failure"] is True
    assert quality_view["hardware_verified"] is False
    assert quality_view["formal_activation_eligible"] is False
    assert quality_view["reason_code"] if "reason_code" in quality_view else True

    payload = _payload(exception, checkpoint)
    first = api.v39_create_deploy_job("p1", payload)
    repeated = api.v39_create_deploy_job("p1", _payload(exception, checkpoint, request_id="quality-request-00002"))
    assert first["job"]["id"] == repeated["job"]["id"]
    assert len(created) == 1
    assert repeated["idempotent"] is True
    assert repeated["quality_continuation"]["reused"] is True
    decision = json.loads((old_dir / "quality-continuations" / f"{payload.sophon_quality_confirmation['failure_digest'] and quality.decision_id('p1', exception['original_job_id'], exception['attempt'], exception['failure_digest'], file_record(checkpoint)['sha256'])}.json").read_text(encoding="utf-8"))
    assert decision["status"] == "created"
    assert decision["job_id"] == first["job"]["id"]
    # Original failure evidence and status remain untouched.
    prior = json.loads((old_dir / "job.json").read_text(encoding="utf-8"))
    assert prior["status"] == "failed"
    assert prior["quality_exception"] == exception

    # A stopped continuation task still never creates a second compilation.
    new_job_path = api._deploy_job_dir("p1", first["job"]["id"]) / "job.json"
    new_job = json.loads(new_job_path.read_text(encoding="utf-8"))
    new_job["status"] = "stopped"
    new_job_path.write_text(json.dumps(new_job), encoding="utf-8")
    after_stop = api.v39_create_deploy_job("p1", _payload(exception, checkpoint, request_id="quality-request-00003"))
    assert after_stop["job"]["id"] == first["job"]["id"]
    assert after_stop["job"]["status"] == "stopped"
    assert len(created) == 1


def test_concurrent_confirmation_creates_one_task_even_after_job_receipt_crash(tmp_path, monkeypatch):
    _, old_dir, exception, checkpoint, _ = _make_original(tmp_path, monkeypatch)
    created = []
    calls_lock = threading.Lock()
    fail_after_write = {"value": True}

    def fake_create(project_id, payload):
        with calls_lock:
            created.append(payload)
            if fail_after_write["value"]:
                fail_after_write["value"] = False
                job_id = api._deploy_request_job_id(project_id, payload.request_id)
                job = {
                    "id": job_id, "project_id": project_id, "source_id": payload.source_id,
                    "target": payload.target, "resource_id": payload.resource_id,
                    "request_id": payload.request_id,
                    "request_identity": api._deploy_request_identity(payload),
                    "status": "failed", "error_code": "SOPHON_QUALITY_EXCEPTION_CANDIDATE",
                    "requested_params": dict(payload.params),
                }
                api._write_deploy_job(project_id, job)
                raise RuntimeError("response lost after job created")
        time.sleep(0.15)
        job_id = api._deploy_request_job_id(project_id, payload.request_id)
        job = {
            "id": job_id, "project_id": project_id, "source_id": payload.source_id,
            "target": payload.target, "resource_id": payload.resource_id,
            "request_id": payload.request_id,
            "request_identity": api._deploy_request_identity(payload),
            "status": "queued", "requested_params": dict(payload.params),
        }
        api._write_deploy_job(project_id, job)
        return {"ok": True, "job": job}

    monkeypatch.setattr(ConversionManagementService, "_v39_create_deploy_job_with_version_fence",
                        staticmethod(fake_create))
    first_payload = _payload(exception, checkpoint, request_id="quality-request-00011")
    with pytest.raises(RuntimeError):
        api.v39_create_deploy_job("p1", first_payload)
    decision_id = quality.decision_id(
        "p1", exception["original_job_id"], exception["attempt"],
        exception["failure_digest"], file_record(checkpoint)["sha256"])
    pending = json.loads((old_dir / "quality-continuations" / f"{decision_id}.json").read_text(encoding="utf-8"))
    assert pending["status"] == "creating"

    payloads = [
        _payload(exception, checkpoint, request_id="quality-request-00012"),
        _payload(exception, checkpoint, request_id="quality-request-00013"),
    ]
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda p: api.v39_create_deploy_job("p1", p), payloads))
    assert results[0]["job"]["id"] == results[1]["job"]["id"]
    assert len(created) == 1
    decision = json.loads((old_dir / "quality-continuations" / f"{decision_id}.json").read_text(encoding="utf-8"))
    assert decision["status"] == "created"
    assert all(result["ok"] for result in results)


def test_quality_continuation_rejects_mismatched_or_non_quality_failures(tmp_path, monkeypatch):
    service, old_dir, exception, checkpoint, _ = _make_original(tmp_path, monkeypatch)
    monkeypatch.setattr(ConversionManagementService, "_v39_create_deploy_job_with_version_fence",
                        staticmethod(lambda *args, **kwargs: pytest.fail("must not create")))
    bad = _payload(exception, checkpoint)
    bad.sophon_quality_confirmation = {
        **bad.sophon_quality_confirmation, "acknowledged": False,
    }
    with pytest.raises(api.HTTPException) as refused:
        api.v39_create_deploy_job("p1", bad)
    assert refused.value.status_code == 409

    bad_attempt = _payload(exception, checkpoint)
    bad_attempt.sophon_quality_confirmation = {
        **bad_attempt.sophon_quality_confirmation, "attempt": 9,
    }
    with pytest.raises(api.HTTPException) as refused:
        api.v39_create_deploy_job("p1", bad_attempt)
    assert refused.value.status_code == 409

    # Structural/inspection failures never expose manual continuation.
    prior_path = old_dir / "job.json"
    prior = json.loads(prior_path.read_text(encoding="utf-8"))
    prior["error_code"] = "SOPHON_OUTPUT_STRUCTURE_FAILED"
    prior_path.write_text(json.dumps(prior), encoding="utf-8")
    projection = api.v39_get_deploy_job("p1", exception["original_job_id"])
    assert projection["sophon_quality_continuation"]["available"] is False


def test_sophon_quality_list_projection_is_explicit_for_vue_and_legacy_rows(tmp_path, monkeypatch):
    from platform_core.algorithms import save_algorithms

    service, old_dir, exception, checkpoint, _ = _make_original(tmp_path, monkeypatch)
    legacy = api.v39_list_deploy_jobs("p1")
    legacy_row = next(row for row in legacy["items"] if row["id"] == exception["original_job_id"])
    legacy_quality = legacy_row["sophon_quality_continuation"]
    assert legacy_quality["available"] is True
    assert legacy_quality["action"] == "continue_compile"
    assert legacy_quality["exception"]["failure_digest"] == exception["failure_digest"]
    assert legacy_quality["hardware_verified"] is False
    assert legacy_quality["formal_activation_eligible"] is False

    path = tmp_path / "p1" / "algorithms.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    save_algorithms(path, [{
        "id": "algo", "name": "算能算法", "current_version_id": "version",
        "versions": [{"id": "version", "version_name": "V1"}],
    }])
    monkeypatch.setattr(api, "algorithms_file", lambda project: path)
    view = api.v423_version_deployments("p1", "algo", "version", asset_view=True)
    vue_row = next(row for row in view["items"] if row["id"] == exception["original_job_id"])
    vue_quality = vue_row["sophon_quality_continuation"]
    assert vue_quality["available"] is True
    assert vue_quality["decision_id"] == legacy_quality["decision_id"]
    assert vue_quality["exception"]["failure_digest"] == exception["failure_digest"]
    assert vue_quality["formal_activation_eligible"] is False
