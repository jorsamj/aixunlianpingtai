import json
import uuid
from pathlib import Path

import pytest

import app as platform_app


def test_completed_deployment_artifact_is_listed_downloadable_and_persistent(client, seeded_project):
    project_id, _image = seeded_project
    job_id = f"artifact-{uuid.uuid4().hex[:8]}"
    job_dir = platform_app.deploy_root(project_id) / "jobs" / job_id
    artifacts = job_dir / "artifacts"
    artifacts.mkdir(parents=True, exist_ok=True)
    model = artifacts / "model.onnx"
    model.write_bytes(b"real-conversion-output")
    manifest = artifacts / "manifest.json"
    manifest.write_text(json.dumps({"job_id": job_id, "outputs": [{"name": model.name}]}), encoding="utf-8")
    outputs = [
        {"name": model.name, "path": str(model), "rel": "artifacts/model.onnx", "size_mb": 0.001},
        {"name": manifest.name, "path": str(manifest), "rel": "artifacts/manifest.json", "size_mb": 0.001},
    ]
    (job_dir / "job.json").write_text(json.dumps({
        "id": job_id,
        "project_id": project_id,
        "status": "done",
        "target": "onnx",
        "source_name": "best.pt",
        "resource": {"name": "Ultralytics"},
        "params": {"precision": "fp16", "input_size": 640},
        "created_at": "2026-09-13 00:00:00",
        "finished_at": "2026-09-13 00:01:00",
        "outputs": outputs,
    }, ensure_ascii=False), encoding="utf-8")

    response = client.get(f"/api/v39/projects/{project_id}/deploy/artifacts")
    response.raise_for_status()
    items = response.json()["items"]
    item = next(row for row in items if row["job_id"] == job_id and row["name"] == "model.onnx")
    assert item["target"] == "onnx"
    assert item["source_name"] == "best.pt"
    assert item["download_url"]
    download = client.get(item["download_url"])
    assert download.status_code == 200
    assert download.content == b"real-conversion-output"

    legacy = client.get(f"/api/v12/projects/{project_id}/test_models?probe_optional=false")
    assert legacy.status_code == 200, legacy.text
    selected = next(row for row in legacy.json()["items"]
                    if row.get("model_source") == "deployment_artifact" and row.get("path") == str(model))
    assert selected["model_name"] == "model.onnx"
    assert selected["framework"] == "ultralytics" and selected["runtime_format"] == "onnx"

    # The listing is rebuilt from persisted job metadata + real files, so another API read
    # after in-memory state changes still returns the artifact.
    second = client.get(f"/api/v39/projects/{project_id}/deploy/artifacts")
    second.raise_for_status()
    assert any(row["job_id"] == job_id and row["name"] == "model.onnx" for row in second.json()["items"])


def test_failed_or_missing_deployment_outputs_are_not_exposed_as_artifacts(client, seeded_project):
    project_id, _image = seeded_project
    root = platform_app.deploy_root(project_id) / "jobs"

    failed_id = f"failed-{uuid.uuid4().hex[:8]}"
    failed_dir = root / failed_id
    failed_artifacts = failed_dir / "artifacts"
    failed_artifacts.mkdir(parents=True, exist_ok=True)
    fake = failed_artifacts / "fake.onnx"
    fake.write_bytes(b"must-not-be-listed")
    (failed_dir / "job.json").write_text(json.dumps({
        "id": failed_id, "status": "failed", "target": "onnx",
        "outputs": [{"name": fake.name, "path": str(fake), "rel": "artifacts/fake.onnx"}],
    }), encoding="utf-8")

    missing_id = f"missing-{uuid.uuid4().hex[:8]}"
    missing_dir = root / missing_id
    missing_dir.mkdir(parents=True, exist_ok=True)
    missing_path = missing_dir / "artifacts" / "gone.onnx"
    (missing_dir / "job.json").write_text(json.dumps({
        "id": missing_id, "status": "done", "target": "onnx",
        "outputs": [{"name": "gone.onnx", "path": str(missing_path), "rel": "artifacts/gone.onnx"}],
    }), encoding="utf-8")

    response = client.get(f"/api/v39/projects/{project_id}/deploy/artifacts")
    response.raise_for_status()
    ids = {row["job_id"] for row in response.json()["items"]}
    assert failed_id not in ids
    assert missing_id not in ids


def test_sophon_timeout_candidate_cannot_be_downloaded_or_packaged(client, seeded_project):
    project_id, _image = seeded_project
    job_id = f"candidate-{uuid.uuid4().hex[:8]}"
    job_dir = platform_app.deploy_root(project_id) / "jobs" / job_id
    candidate = job_dir / "work" / "model.bmodel"
    candidate.parent.mkdir(parents=True)
    candidate.write_bytes(b"isolated-candidate")
    (job_dir / "artifacts").mkdir()
    (job_dir / "job.json").write_text(json.dumps({
        "id": job_id, "project_id": project_id, "status": "failed", "target": "sophon",
        "error_code": "SOPHON_BMODEL_SIMULATION_TIMEOUT",
        "outputs": [{"name": candidate.name, "path": str(candidate), "rel": "work/model.bmodel"}],
    }), encoding="utf-8")

    items = client.get(f"/api/v39/projects/{project_id}/deploy/artifacts").json()["items"]
    assert all(item["job_id"] != job_id for item in items)
    base = f"/api/v39/projects/{project_id}/deploy/jobs/{job_id}"
    assert client.get(f"{base}/artifact", params={"rel": "work/model.bmodel"}).status_code == 404
    assert client.get(f"{base}/package").status_code == 400



def test_unconfirmed_tpu_ir_mapping_diagnostic_candidate_is_not_downloadable_from_terminal_job(client, seeded_project):
    from platform_core.deployment import sophon_candidate

    project_id, _image = seeded_project
    job_id = f"diagnostic-{uuid.uuid4().hex[:8]}"
    job_dir = platform_app.deploy_root(project_id) / "jobs" / job_id
    work = job_dir / "work"
    work.mkdir(parents=True)
    bmodel = work / "model_bm1688_f16.bmodel"
    bmodel.write_bytes(b"diagnostic-bmodel")
    (job_dir / "artifacts").mkdir()
    warning = {
        "schema": "sophon-numeric-quality-warning-v1", "status": "failed",
        "summary": "数值对照有差异，转换继续", "conversion_continues": True,
        "numeric_verification": "failed", "hardware_verified": False,
        "formal_activation_eligible": False,
        "differences": [{
            "schema": "sophon-numeric-difference-v1", "category": "numeric_tolerance",
            "status": "failed", "metric": "coordinate_max_abs_error",
            "message": "独立源对照数值差异（诊断）", "stage": "FP16_SOURCE_ONNX_COMPARISON",
            "sample_id": "rgb-gradient", "output_name": "output_Concat",
            "actual": 0.5, "reference_threshold": 0.25,
            "details": {"max_abs_error": 0.5, "thresholds_checked": True, "nms_checked": True},
            "checks": {"coordinates": "failed"},
        }],
        "unexecuted_checks": ["nms"], "unfinished_verifications": [
            "compare_sophon_outputs 未执行", "compare_sophon_simulation_vs_tpu_npz 未执行"],
        "samples": [],
    }
    candidate = {
        "schema_version": 1, "status": "CANDIDATE",
        "compiler_numeric_status": "DIAGNOSTIC_NUMERIC_DIFFERENCES_UNCONFIRMED",
        "official_deploy_status": "UNCONFIRMED_TPU_IR_MAPPING",
        "hardware_verified": False, "formal_activation_eligible": False,
        "chip": "bm1688", "precision": "fp16", "inspection": "BMODEL chip: bm1688",
        "quality_warning": warning, "sophon_quality_warning": warning,
        "tpu_ir_mapping": {"schema": "sophon-output-binding-status-v1",
                           "status": "UNCONFIRMED", "cause": "competing_sdk_alias_candidates",
                           "selection": None, "mapping_source": "none"},
        "not_executed": [{"check": "compare_sophon_outputs", "executed": False},
                         {"check": "compare_sophon_simulation_vs_tpu_npz", "executed": False}],
    }
    (work / "sophon_candidate.json").write_text(json.dumps(candidate), encoding="utf-8")
    (work / "sophon_quality_warning.json").write_text(json.dumps(warning), encoding="utf-8")
    (job_dir / "job.json").write_text(json.dumps({
        "id": job_id, "project_id": project_id, "status": "failed", "target": "sophon",
        "error_code": "SOPHON_OUTPUT_BINDING_FAILED",
        "outputs": [{"name": bmodel.name, "path": str(bmodel), "rel": "work/model_bm1688_f16.bmodel"}],
    }, ensure_ascii=False), encoding="utf-8")

    # Task terminal state -> actual download entry: no listing, download,
    # package, or candidate projection for the unconfirmed diagnostic product.
    listed = client.get(f"/api/v39/projects/{project_id}/deploy/artifacts").json()["items"]
    assert all(item["job_id"] != job_id for item in listed)
    base = f"/api/v39/projects/{project_id}/deploy/jobs/{job_id}"
    detail = client.get(base)
    assert detail.status_code == 200
    assert detail.json().get("status") == "failed"
    assert detail.json().get("sophon_candidate") is None
    assert client.get(f"{base}/artifact", params={"rel": "work/model_bm1688_f16.bmodel"}).status_code == 404
    assert client.get(f"{base}/package").status_code == 400
    assert list(platform_app._business_file_records(
        project_id, "deployment", f"jobs/{job_id}/work/model_bm1688_f16.bmodel")) == []
    assert sophon_candidate.public_candidate_projection(candidate) is None
    with pytest.raises(ValueError):
        sophon_candidate.candidate_download_records(job_dir, {
            "id": job_id, "status": "failed", "sophon_candidate": candidate})


def test_sophon_binding_failure_end_to_end_produces_sanitized_diagnostics_without_download(
        tmp_path, monkeypatch, client, seeded_project):
    import numpy as np
    from types import SimpleNamespace

    import deployment_worker as worker
    from platform_core.conversion import sha256_file
    from platform_core.deployment.conversion_tasks import _finalize_conversion_job
    from platform_core.sophon_runtime import SOPHON_RETENTION_1302
    from platform_core.task_runtime import TaskKind, TaskStatus

    project_id, _image = seeded_project
    job_id = f"binding-failed-{uuid.uuid4().hex[:8]}"
    job_dir = platform_app.deploy_root(project_id) / "jobs" / job_id
    work = job_dir / "work"
    source = job_dir / "source" / "fixture.onnx"
    source.parent.mkdir(parents=True)
    work.mkdir(parents=True)
    import onnx as onnx_model
    from onnx import TensorProto, helper
    graph = helper.make_graph(
        [helper.make_node("Identity", ["images"], ["output"])], "worker-diagnostic-fixture",
        [helper.make_tensor_value_info("images", TensorProto.FLOAT, [1, 3, 32, 32])],
        [helper.make_tensor_value_info("output", TensorProto.FLOAT, [1, 3, 32, 32])],
    )
    onnx_model.save(helper.make_model(
        graph, opset_imports=[helper.make_opsetid("", 12)], ir_version=7), str(source))
    expected = (np.arange(3 * 32 * 32, dtype=np.float32).reshape(1, 3, 32, 32) % 16) / 15
    job = {
        "id": job_id, "project_id": project_id, "status": "queued", "target": "sophon",
        "source_path": str(source), "source_name": "fixture.onnx",
        "source_trace": {"sha256": sha256_file(source)},
        "params": {"chip": "bm1688", "input_height": 32, "input_width": 32, "precision": "fp16"},
        "resource": {},
    }
    (job_dir / "job.json").write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")

    tool_dir = tmp_path / "sophon-tools"
    tool_dir.mkdir()
    tool_paths = {}
    for role in ("model_transform", "model_deploy", "model_tool", "model_runner", "npz_tool"):
        path = tool_dir / f"{role}.py"
        path.write_text("# isolated protocol fixture\n", encoding="utf-8")
        tool_paths[role] = str(path)
    env = {
        "version": "v1.30.2-20260831",
        "tools": tool_paths,
        "python_path": __import__("sys").executable, "reference_supported": True,
        "offline_reference_available": True, "numeric_compare_verified": True,
        "separate_bmodel_simulation": True,
        "artifact_retention": {"supported": True, **SOPHON_RETENTION_1302},
    }

    def arg(argv, flag):
        return Path(argv[argv.index(flag) + 1])

    def run(argv, *a, **kw):
        if "--model_def" in argv:
            arg(argv, "--mlir").write_text('module.weight_file = "fixture_top_weights.npz"',
                                           encoding="utf-8")
            np.savez(work / "fixture_top_weights.npz", weights=np.ones(1, dtype=np.float32))
            np.savez(arg(argv, "--test_result"), output=expected)
            return ""
        if "--quantize" in argv:
            arg(argv, "--model").write_bytes(b"diagnostic-bmodel-bytes")
            np.savez(work / "fixture_bm1688_f16_tpu_outputs.npz",
                     output_Concat=expected, output_Concat_f32=expected + 0.25)
            return ""
        if "--info" in argv:
            return "bm1688"
        if "--help" in argv:
            return "--input --model --output"
        if "--save" in argv:
            raise AssertionError("TPU-dependent comparison must not execute")
        if "--output" in argv and str(arg(argv, "--model")).endswith(".bmodel"):
            np.savez(arg(argv, "--output"), output=expected)
            return ""
        return ""

    def prepare_onnx(source_path, work_dir, resource, params, log_file):
        import shutil
        target = Path(work_dir) / Path(source_path).name
        shutil.copy2(source_path, target)
        return target

    monkeypatch.setattr(worker, "run_cmd", run)
    monkeypatch.setattr(worker, "prepare_onnx", prepare_onnx)
    monkeypatch.setattr(worker, "validate_onnx_runtime", lambda *a, **k: {})
    monkeypatch.setattr(worker, "preflight_vendor_tool", lambda *a, **k: env)
    monkeypatch.setattr("sys.argv", ["deployment_worker.py", "--job-dir", str(job_dir),
                                     "--conversion-attempt", "1"])
    with pytest.raises(Exception) as raised:
        worker.main()
    import traceback
    assert getattr(raised.value, "code", "") == "SOPHON_OUTPUT_BINDING_FAILED", "".join(
        traceback.format_exception(raised.value))
    assert "独立源对照缺项" in str(raised.value)
    assert "label_binding" in str(raised.value)

    finished = json.loads((job_dir / "job.json").read_text(encoding="utf-8"))
    assert finished["status"] == "failed"
    assert finished["error_code"] == "SOPHON_OUTPUT_BINDING_FAILED"
    diagnostic = finished["sophon_failure_diagnostic"]
    assert diagnostic["schema"] == "sophon-failure-diagnostic-v1"
    assert diagnostic["job_id"] == job_id and diagnostic["attempt"] == 1
    assert diagnostic["sdk"] == {"version": "v1.30.2-20260831", "chip": "bm1688", "precision": "fp16"}
    assert diagnostic["compile"]["status"] == "completed"
    assert diagnostic["compile"]["model_deploy"]["exit_code"] == 0
    assert diagnostic["compile"]["model_deploy"]["skip_validation"] is True
    assert diagnostic["bmodel_structure"]["status"] == "passed"
    assert diagnostic["compiler_output_mapping"]["status"] == "MISSING"
    assert diagnostic["compiler_output_mapping"]["evidence"] == "no_trusted_compiler_mapping_artifact"
    assert diagnostic["tpu_ir_mapping"]["status"] == "UNCONFIRMED"
    assert diagnostic["tpu_ir_mapping"]["cause"] == "competing_sdk_alias_candidates"
    assert diagnostic["tpu_ir_mapping"]["selection"] is None
    assert set(diagnostic["tpu_ir_mapping"]["candidate_names"]) == {
        "output_Concat", "output_Concat_f32"}
    assert all(row["shape"] == [1, 3, 32, 32] and row["dtype"] == "<f4"
               for row in diagnostic["tpu_ir_mapping"]["candidates"])
    assert diagnostic["independent_source_comparison"]["status"] == "NOT_EXECUTED"
    assert {item["check"] for item in diagnostic["not_executed"]} == {
        "final_output_mapping", "compare_sophon_outputs",
        "compare_sophon_simulation_vs_tpu_npz", "source_label_and_contract_evidence"}
    missing = next(item for item in diagnostic["not_executed"]
                   if item["check"] == "source_label_and_contract_evidence")
    assert "label_binding" in missing["reason"]
    # Sanitized: no absolute work/source paths in persisted or logged diagnostic.
    serialized = json.dumps(diagnostic, ensure_ascii=False)
    assert str(tmp_path) not in serialized and str(job_dir) not in serialized
    assert "/" + "data/" not in serialized
    # Work files still hold the diagnostic evidence, and it is not a candidate receipt.
    candidate = json.loads((work / "sophon_candidate.json").read_text(encoding="utf-8"))
    assert candidate["compiler_numeric_status"] == "NOT_VERIFIED_AGAINST_SOURCE_ONNX"
    assert candidate.get("terminal_status") is None
    assert (work / "fixture_bm1688_fp16.bmodel").is_file()

    # Existing conversion detail exposes the same sanitized diagnostic.
    base = f"/api/v39/projects/{project_id}/deploy/jobs/{job_id}"
    detail = client.get(base)
    assert detail.status_code == 200
    body = detail.json()
    assert body["status"] == "failed"
    assert body["sophon_failure_diagnostic"] == diagnostic
    assert body.get("sophon_candidate") is None
    # Existing task log endpoint shows the diagnostic summary from convert.log.
    log_response = client.get(f"{base}/log")
    assert log_response.status_code == 200
    log_text = log_response.text
    assert "算能输出归属诊断：" in log_text
    assert "output_Concat_f32" in log_text and "UNCONFIRMED" in log_text
    assert "NOT_EXECUTED" in log_text and "v1.30.2-20260831" in log_text
    # Still no download or package path for the diagnostic BMODEL.
    listed = client.get(f"/api/v39/projects/{project_id}/deploy/artifacts").json()["items"]
    assert all(item["job_id"] != job_id for item in listed)
    assert client.get(f"{base}/artifact",
                      params={"rel": "work/fixture_bm1688_fp16.bmodel"}).status_code == 404
    assert client.get(f"{base}/package").status_code == 400
    assert list(platform_app._business_file_records(
        project_id, "deployment", f"jobs/{job_id}/work/fixture_bm1688_fp16.bmodel")) == []

    # Failed task receipt (durable result) carries the same diagnostic.
    class Artifacts:
        def __init__(self):
            self.values = {}

        def atomic_write_json(self, task_id, ref, value):
            self.values[(task_id, ref)] = value

        def read_json(self, task_id, ref, default=None):
            return self.values.get((task_id, ref), default)

    context = SimpleNamespace(
        task=SimpleNamespace(task_id=job_id, project_id=project_id,
                             kind=TaskKind.MODEL_CONVERSION, status=TaskStatus.RUNNING, attempt=1),
        artifacts=Artifacts(), lease_lost=False,
        assert_current_execution=lambda: None, heartbeat=lambda **kwargs: None,
    )
    status, ref = _finalize_conversion_job(
        context, job_dir / "job.json", json.loads((job_dir / "job.json").read_text(encoding="utf-8")),
        recovered_from_completed_work=False, data_dir=None)
    assert status is TaskStatus.FAILED
    receipt = context.artifacts.values[(job_id, ref)]
    assert receipt["error_code"] == "SOPHON_OUTPUT_BINDING_FAILED"
    assert receipt["sophon_failure_diagnostic"] == diagnostic


def test_candidate_ready_archive_download_checks_project_permission_and_digest(client, seeded_project):
    from platform_core.conversion import file_record, sha256_file
    from platform_core.deployment import sophon_candidate, sophon_warning

    project_id, _image = seeded_project
    job_id = f"candidate-ready-{uuid.uuid4().hex[:8]}"
    job_dir = platform_app.deploy_root(project_id) / "jobs" / job_id
    artifacts = job_dir / "artifacts"
    artifacts.mkdir(parents=True)
    onnx = artifacts / "model.onnx"
    onnx.write_bytes(b"candidate-onnx")
    bmodel = artifacts / "model_bm1688_f16.bmodel"
    bmodel.write_bytes(b"candidate-bmodel")
    identity = {"project_id": project_id, "source_sha256": "a" * 64}
    source_identity = {"job_id": job_id, "project_id": project_id, "source_sha256": "a" * 64}
    warning = sophon_warning.build_numeric_warning(
        differences=[{"schema": "sophon-numeric-difference-v1", "status": "failed",
                      "metric": "coordinate_max_abs_error", "message": "数值对照有差异",
                      "stage": "TOP_MLIR_SUPPLEMENTAL_SAMPLE", "sample_id": "bright",
                      "output_name": "output_Concat", "actual": 0.00381469726562,
                      "reference_threshold": 0.00244140625,
                      "details": {"max_abs_error": 0.00381469726562,
                                  "budget": 0.00244140625, "thresholds_checked": True,
                                  "nms_checked": True}}],
        samples=[{"id": "bright", "source_vs_top": {"status": "failed"}}],
        official={"transform_status": "FAILED", "exit_code": 1, "tolerance": "0.99,0.99"},
        contract={"input_shape": [1, 3, 640, 640]}, source_identity=source_identity,
        attempt=1, checkpoint_identity_sha256=sophon_warning.digest(identity),
    )
    receipt = {
        "schema": sophon_candidate.CANDIDATE_RECEIPT_SCHEMA, "schema_version": 1,
        "status": "CANDIDATE", "terminal_status": "candidate_ready",
        "compiler_numeric_status": "NUMERIC_DIFFERENCES_RECORDED",
        "official_transform_status": "FAILED", "formal_activation_eligible": False,
        "hardware_verified": False, "chip": "bm1688", "precision": "fp16",
        "inspection": "BMODEL chip: bm1688", "artifact": file_record(bmodel),
        "onnx": file_record(onnx), "source_identity": source_identity, "attempt": 1,
        "checkpoint_identity_sha256": sophon_warning.digest(identity),
        "quality_warning": warning, "unfinished_verifications": ["真实图片诊断与目标板端推理未验证"],
    }
    (artifacts / "sophon_candidate.json").write_text(json.dumps(receipt), encoding="utf-8")
    (artifacts / "sophon_quality_warning.json").write_text(json.dumps(warning), encoding="utf-8")
    public = sophon_candidate.public_candidate_projection(receipt)
    outputs = []
    for path in (onnx, bmodel, artifacts / "sophon_candidate.json", artifacts / "sophon_quality_warning.json"):
        outputs.append({"name": path.name, "path": str(path),
                        "rel": path.relative_to(job_dir).as_posix(),
                        "size_bytes": path.stat().st_size, "sha256": sha256_file(path)})
    job = {
        "id": job_id, "project_id": project_id, "status": "candidate_ready",
        "target": "sophon", "params": {"chip": "bm1688", "precision": "fp16"},
        "hardware_verified": False, "progress": 100,
        "sophon_quality_warning": public["quality_warning"], "sophon_candidate": public,
        "outputs": outputs,
    }
    (job_dir / "job.json").write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
    base = f"/api/v39/projects/{project_id}/deploy/jobs/{job_id}"
    detail = client.get(base)
    assert detail.status_code == 200
    detail_json = detail.json()
    assert detail_json["status"] == "candidate_ready"
    assert detail_json["sophon_candidate"]["terminal_status"] == "candidate_ready"
    assert detail_json["sophon_quality_warning"]["status"] == "failed"
    assert "sophon_quality_continuation" not in detail_json
    listed_jobs = client.get(f"/api/v39/projects/{project_id}/deploy/jobs").json()["items"]
    listed_job = next(row for row in listed_jobs if row["id"] == job_id)
    assert listed_job["status"] == "candidate_ready"
    assert listed_job["sophon_candidate"]["numeric_status"] == "failed"
    response = client.get(base + "/artifact", params={"rel": "artifacts/model_bm1688_f16.bmodel"})
    assert response.status_code == 200 and response.content == b"candidate-bmodel"
    assert response.headers["cache-control"] == "private, no-store"
    assert client.get(base + "/package").status_code == 400
    listed = client.get(f"/api/v39/projects/{project_id}/deploy/artifacts").json()["items"]
    assert all(row["job_id"] != job_id for row in listed)
    # Path traversal and registered-parent escape are rejected by the existing owner.
    assert client.get(base + "/artifact", params={"rel": "../job.json"}).status_code in (404, 422)
    # Another project cannot read the same job through its own project root.
    other = client.post("/api/projects", json={"name": f"isolated-other-{uuid.uuid4().hex[:8]}"}).json()
    assert client.get(
        f"/api/v39/projects/{other['id']}/deploy/jobs/{job_id}/artifact",
        params={"rel": "artifacts/model_bm1688_f16.bmodel"},
    ).status_code in (403, 404)
    # Byte tampering fails the existing business-file digest check.
    bmodel.write_bytes(b"tampered-bmodel")
    assert client.get(base + "/artifact", params={"rel": "artifacts/model_bm1688_f16.bmodel"}).status_code == 404
    bmodel.write_bytes(b"candidate-bmodel")
    # A candidate receipt that claims formal eligibility is not exposed for download.
    receipt["formal_activation_eligible"] = True
    (artifacts / "sophon_candidate.json").write_text(json.dumps(receipt), encoding="utf-8")
    assert client.get(base + "/artifact", params={"rel": "artifacts/model_bm1688_f16.bmodel"}).status_code == 404


def test_successful_conversion_record_cannot_be_deleted_independently(client, seeded_project):
    project_id, _image = seeded_project
    job_id = f"immutable-{uuid.uuid4().hex[:8]}"
    job_dir = platform_app.deploy_root(project_id) / "jobs" / job_id
    artifacts = job_dir / "artifacts"
    artifacts.mkdir(parents=True, exist_ok=True)
    model = artifacts / "model.onnx"
    model.write_bytes(b"deliverable")
    (job_dir / "job.json").write_text(json.dumps({
        "id": job_id,
        "project_id": project_id,
        "status": "done",
        "target": "onnx",
        "outputs": [{
            "name": model.name,
            "path": str(model),
            "rel": "artifacts/model.onnx",
        }],
    }), encoding="utf-8")

    response = client.delete(f"/api/v39/projects/{project_id}/deploy/jobs/{job_id}")
    assert response.status_code == 409
    assert "CONVERSION_JOB_DELIVERY_IMMUTABLE" in response.text
    assert job_dir.exists()


def test_candidate_ready_unreferenced_conversion_record_can_be_deleted(client, seeded_project):
    project_id, _image = seeded_project
    job_id = f"candidate-delete-{uuid.uuid4().hex[:8]}"
    job_dir = platform_app.deploy_root(project_id) / "jobs" / job_id
    artifacts = job_dir / "artifacts"
    artifacts.mkdir(parents=True, exist_ok=True)
    (artifacts / "model_bm1688_f16.bmodel").write_bytes(b"candidate-bmodel")
    (job_dir / "job.json").write_text(json.dumps({
        "id": job_id,
        "project_id": project_id,
        "status": "candidate_ready",
        "target": "sophon",
        "outputs": [{
            "name": "model_bm1688_f16.bmodel",
            "rel": "artifacts/model_bm1688_f16.bmodel",
        }],
    }), encoding="utf-8")

    response = client.delete(f"/api/v39/projects/{project_id}/deploy/jobs/{job_id}")
    assert response.status_code == 200, response.text
    assert response.json()["job_id"] == job_id
    assert not job_dir.exists()


def test_failed_unreferenced_conversion_record_can_be_deleted(client, seeded_project):
    project_id, _image = seeded_project
    job_id = f"failed-delete-{uuid.uuid4().hex[:8]}"
    job_dir = platform_app.deploy_root(project_id) / "jobs" / job_id
    job_dir.mkdir(parents=True, exist_ok=True)
    (job_dir / "job.json").write_text(json.dumps({
        "id": job_id,
        "project_id": project_id,
        "status": "failed",
        "target": "onnx",
        "outputs": [],
    }), encoding="utf-8")

    response = client.delete(f"/api/v39/projects/{project_id}/deploy/jobs/{job_id}")
    assert response.status_code == 200, response.text
    assert response.json()["job_id"] == job_id
    assert not job_dir.exists()


def test_failed_conversion_record_with_canonical_artifact_reference_is_blocked(
    client, seeded_project,
):
    project_id, _image = seeded_project
    catalog = platform_app.algorithm_repository(project_id)
    catalog.create_algorithm({"id": "algorithm-test", "name": "Referenced algorithm"})
    catalog.attach_version("algorithm-test", {"id": "version-test", "version_name": "Referenced version"})
    job_id = f"failed-ref-{uuid.uuid4().hex[:8]}"
    job_dir = platform_app.deploy_root(project_id) / "jobs" / job_id
    artifacts = job_dir / "artifacts"
    artifacts.mkdir(parents=True, exist_ok=True)
    model = artifacts / "model.onnx"
    model.write_bytes(b"referenced")
    (job_dir / "job.json").write_text(json.dumps({
        "id": job_id,
        "project_id": project_id,
        "status": "failed",
        "target": "onnx",
        "outputs": [],
    }), encoding="utf-8")

    service = platform_app.ModelArtifactService(
        data_dir=platform_app.DATA_DIR,
        project_dir=platform_app.project_dir,
        algorithms_file=platform_app.algorithms_file,
        storage_sources_factory=platform_app.storage_source_repository,
        storage_credentials_factory=platform_app.storage_credentials,
    )
    service.repository.upsert({
        "artifact_id": f"artifact-{job_id}",
        "project_id": project_id,
        "algorithm_id": "algorithm-test",
        "version_id": "version-test",
        "artifact_kind": "conversion",
        "target": "onnx",
        "chip_code": "",
        "conversion_job_id": job_id,
        "file_name": model.name,
        "source_path": str(model),
        "sha256": __import__("hashlib").sha256(model.read_bytes()).hexdigest(),
        "size_bytes": model.stat().st_size,
        "metadata": {},
    })

    response = client.delete(f"/api/v39/projects/{project_id}/deploy/jobs/{job_id}")
    assert response.status_code == 409
    assert "CONVERSION_JOB_ARTIFACT_REFERENCED" in response.text
    assert job_dir.exists()


def test_legacy_artifact_query_reuses_canonical_reader_and_file_authority(monkeypatch, tmp_path):
    from fastapi import HTTPException
    model = tmp_path / "model.onnx"
    model.write_bytes(b"authorized-conversion")
    monkeypatch.setattr(platform_app, "v39_list_deploy_jobs", lambda project_id: {"items": [{
        "id": "conversion", "status": "done", "target": "onnx",
        "outputs": [{"path": str(model), "rel": "artifacts/model.onnx", "name": "model.onnx"}],
    }]})
    calls = []
    def deny(project_id, kind, identifier):
        calls.append((project_id, kind, identifier))
        raise HTTPException(403, detail="not authorized")
    monkeypatch.setattr(platform_app, "_resolve_business_file", deny)
    result = platform_app.v39_list_deploy_artifacts("project")
    assert result == {"ok": True, "items": []}
    assert calls == [("project", "deployment", "jobs/conversion/artifacts/model.onnx")]
