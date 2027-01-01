import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import deployment_worker as worker
from platform_core.conversion import ConversionError, file_record
from platform_core.deployment import sophon_candidate, sophon_warning
from platform_core.deployment.conversion_tasks import _finalize_conversion_job, ConversionHandler
from platform_core.task_runtime import TaskKind, TaskStatus


IDENTITY = {"project_id": "p1", "source_sha256": "a" * 64,
            "parameters": {"chip": "bm1688", "precision": "fp16"}}
SOURCE_IDENTITY = {"job_id": "job-candidate", "project_id": "p1",
                   "algorithm_id": "a1", "version_id": "v1", "source_sha256": "a" * 64}


def _candidate_files(tmp_path):
    tmp_path.mkdir(parents=True, exist_ok=True)
    work = tmp_path / "work"
    work.mkdir()
    onnx = work / "model.onnx"
    onnx.write_bytes(b"isolated-onnx")
    bmodel = work / "model_bm1688_f16.bmodel"
    bmodel.write_bytes(b"isolated-bmodel")
    warning = sophon_warning.build_numeric_warning(
        differences=[{
            "schema": "sophon-numeric-difference-v1", "status": "failed",
            "metric": "coordinate_max_abs_error",
            "message": "TOP 坐标绝对误差超过输入像素尺度预算：max_abs_error=0.00381469726562, "
                       "budget=0.00244140625, input_extent=640",
            "stage": "TOP_MLIR_SUPPLEMENTAL_SAMPLE", "sample_id": "bright",
            "output_name": "output_Concat", "actual": 0.00381469726562,
            "reference_threshold": 0.00244140625,
            "details": {"max_abs_error": 0.00381469726562, "budget": 0.00244140625,
                        "input_extent": 640, "thresholds_checked": True, "nms_checked": True},
            "checks": {"coordinates": "failed", "thresholds": "passed", "nms": "passed"},
        }],
        samples=[{"id": "bright", "source_vs_top": {"status": "failed",
                 "differences": [{"metric": "coordinate_max_abs_error"}],
                 "checks": {"coordinates": {"status": "failed"}, "nms": {"status": "passed"}}}}],
        official={"transform_status": "FAILED", "exit_code": 1, "tolerance": "0.99,0.99",
                  "failed_tensors": ["score_Sigmoid"], "original_compared": 2,
                  "sdk_version": "1.30.2"},
        contract={"input_shape": [1, 3, 640, 640]},
        source_identity=SOURCE_IDENTITY, attempt=1,
        checkpoint_identity_sha256=sophon_warning.digest(IDENTITY),
        unfinished_verifications=["真实图片诊断与目标板端推理未验证"],
    )
    candidate = {
        "schema": sophon_candidate.CANDIDATE_RECEIPT_SCHEMA, "schema_version": 1,
        "status": "CANDIDATE", "terminal_status": "candidate_ready",
        "compiler_numeric_status": "NUMERIC_DIFFERENCES_RECORDED",
        "official_transform_status": "FAILED",
        "formal_activation_eligible": False, "hardware_verified": False,
        "chip": "bm1688", "precision": "fp16", "inspection": "BMODEL chip: bm1688",
        "artifact": file_record(bmodel), "onnx": file_record(onnx),
        "source_identity": SOURCE_IDENTITY, "attempt": 1,
        "checkpoint_identity_sha256": sophon_warning.digest(IDENTITY),
        "quality_warning": warning, "sophon_quality_warning": warning,
        "unfinished_verifications": ["真实图片诊断与目标板端推理未验证"],
    }
    (work / "sophon_candidate.json").write_text(json.dumps(candidate), encoding="utf-8")
    (work / "sophon_quality_warning.json").write_text(json.dumps(warning), encoding="utf-8")
    return work, onnx, bmodel, candidate


def _persist(tmp_path):
    work, onnx, bmodel, candidate = _candidate_files(tmp_path)
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    job_file = tmp_path / "job.json"
    job = {"id": "job-candidate", "project_id": "p1", "status": "running", "target": "sophon"}
    worker.update(job_file, **job)
    public = worker.persist_sophon_candidate_ready(
        job_file=job_file, job=job, work=work, artifacts=artifacts,
        onnx=onnx, bmodel=bmodel, params={"chip": "bm1688", "precision": "fp16"},
        source_identity=SOURCE_IDENTITY, attempt=1, checkpoint_contract=IDENTITY,
        environment={"version": "1.30.2"},
        source_sha_recheck={"status": "matched", "recorded_sha256": "a" * 64,
                            "computed_sha256": "a" * 64, "reason": ""},
        log_file=tmp_path / "convert.log",
    )
    return public, job_file, work, artifacts, candidate


def test_persist_candidate_ready_binds_evidence_before_terminal_and_excludes_formal_states(tmp_path):
    public, job_file, work, artifacts, candidate = _persist(tmp_path)
    job = json.loads(job_file.read_text(encoding="utf-8"))
    assert job["status"] == "candidate_ready"
    assert job["progress"] == 100
    assert job["stage"] == "候选已生成"
    assert job["message"] == "候选已生成 · 数值对照有差异"
    assert job["conversion_status"] == "candidate_ready"
    assert job["validation_status"] == "candidate_unverified"
    assert job["hardware_verified"] is False
    assert job["sophon_candidate"]["terminal_status"] == "candidate_ready"
    assert job["sophon_candidate"]["numeric_status"] == "failed"
    assert job["sophon_candidate"]["artifact_integrity"] == "verified"
    assert job["sophon_candidate"]["structure_status"] == "passed"
    assert job["sophon_candidate"]["hardware_status"] == "not_verified"
    assert job["sophon_quality_warning"]["status"] == "failed"
    assert job["sophon_quality_warning"]["numeric_verification"] == "failed"
    assert job["sophon_quality_warning"]["official"]["transform_status"] == "FAILED"
    assert job["candidate_evidence"]["sha256"] == file_record(work / "sophon_candidate.json")["sha256"]
    names = {row["name"] for row in job["outputs"]}
    assert {"model.onnx", "model_bm1688_f16.bmodel", "sophon_candidate.json",
            "sophon_quality_warning.json"} <= names
    assert all(row["sha256"] and row["size_bytes"] > 0 for row in job["outputs"])
    assert not (tmp_path / "sophon_validation.json").exists()
    assert not (tmp_path / "manifest.json").exists()
    assert not (artifacts / "manifest.json").exists()
    assert public["formal_activation_eligible"] is False
    assert public["hardware_verified"] is False


def test_candidate_persistence_fails_closed_on_tamper_or_identity_mismatch(tmp_path):
    work, onnx, bmodel, candidate = _candidate_files(tmp_path)
    bmodel.write_bytes(b"tampered-bmodel")
    job_file = tmp_path / "job.json"
    worker.update(job_file, id="job-candidate", project_id="p1", status="running")
    with pytest.raises(ConversionError) as raised:
        worker.persist_sophon_candidate_ready(
            job_file=job_file, job={"id": "job-candidate", "project_id": "p1"},
            work=work, artifacts=tmp_path / "artifacts", onnx=onnx, bmodel=bmodel,
            params={"chip": "bm1688", "precision": "fp16"}, source_identity=SOURCE_IDENTITY,
            attempt=1, checkpoint_contract=IDENTITY, environment={"version": "1.30.2"},
            source_sha_recheck={"status": "matched"}, log_file=tmp_path / "convert.log",
        )
    assert raised.value.code == "SOPHON_NUMERIC_EVIDENCE_FAILED"
    assert not (tmp_path / "artifacts" / "model_bm1688_f16.bmodel").exists()

    work2, onnx2, bmodel2, candidate2 = _candidate_files(tmp_path / "second")
    job_file2 = tmp_path / "second" / "job.json"
    worker.update(job_file2, id="job-candidate", project_id="p1", status="running")
    with pytest.raises(ConversionError):
        worker.persist_sophon_candidate_ready(
            job_file=job_file2, job={"id": "job-candidate", "project_id": "p1"},
            work=work2, artifacts=tmp_path / "second" / "artifacts", onnx=onnx2, bmodel=bmodel2,
            params={"chip": "bm1688", "precision": "fp16"}, source_identity={**SOURCE_IDENTITY, "source_sha256": "b" * 64},
            attempt=1, checkpoint_contract=IDENTITY, environment={"version": "1.30.2"},
            source_sha_recheck={"status": "matched"}, log_file=tmp_path / "second" / "convert.log",
        )


def test_candidate_download_records_require_valid_receipt_and_matching_digests(tmp_path):
    _, job_file, work, artifacts, candidate = _persist(tmp_path)
    job = json.loads(job_file.read_text(encoding="utf-8"))
    records = sophon_candidate.candidate_download_records(
        tmp_path, job, expected_identity={"job_id": "job-candidate"},
    )
    assert {row["name"] for row in records} >= {"model_bm1688_f16.bmodel", "model.onnx",
                                               "sophon_candidate.json"}
    # Tampered bytes fail the existing business-file digest check.
    (artifacts / "model_bm1688_f16.bmodel").write_bytes(b"changed")
    with pytest.raises(ValueError):
        sophon_candidate.candidate_download_records(tmp_path, job)
    # A non-candidate status or top-level candidate receipt with formal eligibility fails.
    with pytest.raises(ValueError):
        sophon_candidate.candidate_download_records(tmp_path, {**job, "status": "done"})
    (artifacts / "model_bm1688_f16.bmodel").write_bytes(b"isolated-bmodel")
    tampered = json.loads((artifacts / "sophon_candidate.json").read_text(encoding="utf-8"))
    tampered["formal_activation_eligible"] = True
    (artifacts / "sophon_candidate.json").write_text(json.dumps(tampered), encoding="utf-8")
    with pytest.raises(ValueError):
        sophon_candidate.candidate_download_records(tmp_path, job)


def test_worker_main_candidate_branch_persists_before_terminal(tmp_path, monkeypatch):
    import hashlib
    import sys
    from platform_core.deployment import sophon_checkpoint

    job_dir = tmp_path / "job"
    source_dir = job_dir / "source"
    work = job_dir / "work"
    source_dir.mkdir(parents=True)
    work.mkdir(parents=True)
    source = source_dir / "detector.onnx"
    import onnx as onnx_model
    from onnx import TensorProto, helper
    graph = helper.make_graph(
        [helper.make_node("Identity", ["images"], ["output"])], "direct-onnx-labels",
        [helper.make_tensor_value_info("images", TensorProto.FLOAT, [1, 3, 32, 32])],
        [helper.make_tensor_value_info("output", TensorProto.FLOAT, [1, 5, 2])],
    )
    model = helper.make_model(
        graph, opset_imports=[helper.make_opsetid("", 12)], ir_version=7)
    model.metadata_props.add(key="names", value=json.dumps(["car"]))
    onnx_model.save(model, str(source))
    source_sha = hashlib.sha256(source.read_bytes()).hexdigest()
    tools = {}
    for role in ("model_transform", "model_deploy", "model_runner", "npz_tool", "model_tool"):
        path = tmp_path / f"{role}.py"
        path.write_text(f"tool:{role}", encoding="utf-8")
        tools[role] = str(path)
    python = tmp_path / "python.exe"
    python.write_bytes(b"python-fixture")
    labels = ["car"]
    label_binding = {
        "status": "verified", "source_sha256": source_sha,
        "class_ids": [0], "class_count": 1,
        "mapping_sha256": hashlib.sha256(json.dumps(labels, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest(),
        "schema_sha256": hashlib.sha256(json.dumps(
            [{"class_id": 0, "code": "car"}], ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode()).hexdigest(),
    }
    job = {
        "id": "job-main-candidate", "project_id": "p1",
        "source_id": "version::a1::v1", "resource_id": "res-1",
        "source_path": str(source), "target": "sophon",
        "params": {"chip": "bm1688", "precision": "fp16", "input_height": 32, "input_width": 32},
        "source_trace": {
            "algorithm_id": "a1", "version_id": "v1", "sha256": source_sha,
            "label_codes": labels, "label_schema": [{"class_id": 0, "code": "car"}],
            "label_binding": label_binding, "output_contract": {"layout": "yolo"},
        },
        "source_meta": {"algorithm_id": "a1", "version_id": "v1"},
        "status": "queued", "resource": {"name": "isolated-sophon"},
    }
    (job_dir / "job.json").write_text(json.dumps(job), encoding="utf-8")
    onnx_validation = {
        "input_shapes": [[1, 3, 32, 32]], "input_names": ["images"],
        "input_types": ["tensor(float)"], "output_names": ["output"],
        "output_shapes": [[1, 5, 2]], "output_types": ["tensor(float)"],
        "output_dtypes": ["float32"], "output_inferred_shapes": [[1, 5, 2]],
        "floating_tensor_types": ["tensor(float)"], "opset_imports": {},
    }
    environment = {
        "version": "1.30.2", "tools": tools, "python_path": str(python),
        "reference_supported": True, "offline_reference_available": True,
        "numeric_compare_verified": True, "separate_bmodel_simulation": False,
    }
    monkeypatch.setattr(worker, "preflight_vendor_tool", lambda *a, **k: environment)
    monkeypatch.setattr(worker, "validate_target", lambda target, params: {
        "kind": "sophon", "chip": "bm1688", "precision": "fp16", "batch": 1,
        "num_core": 1, "dynamic": False, "input_height": 32, "input_width": 32,
        "preprocessing": {},
    })
    def fake_prepare(_source, out_dir, *_args, **_kwargs):
        target = out_dir / _source.name
        target.write_bytes(_source.read_bytes())
        (out_dir / "pt_detect_export.json").write_text(json.dumps(file_record(target)), encoding="utf-8")
        return target
    monkeypatch.setattr(worker, "prepare_onnx", fake_prepare)
    monkeypatch.setattr(worker, "validate_onnx_runtime", lambda *a, **k: dict(onnx_validation))
    monkeypatch.setattr(worker, "verify_sophon_pt_class_identity", lambda *a, **k: "matched")

    def fake_build(onnx, out_dir, resource, params, calibration_dir, log_file, *,
                   verified_toolchain=None, verified_detect_labels=(), source_identity=None,
                   stage_update=None, checkpoint_identity=None, attempt=None, quality_continuation=None,
                   label_evidence_missing=()):
        assert list(verified_detect_labels) == ["car"]
        assert list(label_evidence_missing) == []
        (out_dir / "pt_detect_export.json").write_text(
            json.dumps({"name": onnx.name, "sha256": hashlib.sha256(onnx.read_bytes()).hexdigest(),
                        "size_bytes": onnx.stat().st_size}), encoding="utf-8")
        bmodel = out_dir / "model_bm1688_f16.bmodel"
        bmodel.write_bytes(b"main-candidate-bmodel")
        warning = sophon_warning.build_numeric_warning(
            differences=[{"schema": "sophon-numeric-difference-v1", "status": "failed",
                          "metric": "coordinate_max_abs_error", "message": "数值对照有差异",
                          "stage": "TOP_MLIR_SUPPLEMENTAL_SAMPLE", "sample_id": "bright",
                          "output_name": "output_Concat", "actual": 0.00381469726562,
                          "reference_threshold": 0.00244140625,
                          "details": {"thresholds_checked": True, "nms_checked": True},
                          "checks": {"coordinates": "failed", "nms": "passed"}}],
            samples=[{"id": "bright", "source_vs_top": {"status": "failed"}}],
            official={"transform_status": "FAILED", "exit_code": 1, "tolerance": "0.99,0.99"},
            contract={"input_shape": [1, 3, 640, 640]}, source_identity=source_identity,
            attempt=attempt, checkpoint_identity_sha256=sophon_warning.digest(checkpoint_identity),
        )
        record = {
            "schema": sophon_candidate.CANDIDATE_RECEIPT_SCHEMA, "schema_version": 1,
            "status": "CANDIDATE", "terminal_status": "candidate_ready",
            "compiler_numeric_status": "NUMERIC_DIFFERENCES_RECORDED",
            "official_transform_status": "FAILED", "formal_activation_eligible": False,
            "hardware_verified": False, "chip": "bm1688", "precision": "fp16",
            "inspection": "BMODEL chip: bm1688", "artifact": file_record(bmodel),
            "onnx": file_record(onnx), "source_identity": source_identity, "attempt": attempt,
            "checkpoint_identity_sha256": sophon_warning.digest(checkpoint_identity),
            "quality_warning": warning,
        }
        (out_dir / "sophon_candidate.json").write_text(json.dumps(record), encoding="utf-8")
        (out_dir / "sophon_quality_warning.json").write_text(json.dumps(warning), encoding="utf-8")
        return bmodel

    monkeypatch.setattr(worker, "build_sophon", fake_build)
    monkeypatch.setattr(sys, "argv", ["deployment_worker.py", "--job-dir", str(job_dir),
                                      "--conversion-attempt", "1"])
    worker.main()
    saved = json.loads((job_dir / "job.json").read_text(encoding="utf-8"))
    assert saved["status"] == "candidate_ready"
    assert saved["progress"] == 100
    assert saved["validation_status"] == "candidate_unverified"
    assert saved["conversion_status"] == "candidate_ready"
    assert saved["sophon_candidate"]["terminal_status"] == "candidate_ready"
    assert saved["sophon_quality_warning"]["status"] == "failed"
    assert saved["sophon_quality_warning"]["numeric_verification"] == "failed"
    assert saved["hardware_verified"] is False
    assert (job_dir / "artifacts" / "model_bm1688_f16.bmodel").is_file()
    assert (job_dir / "artifacts" / "sophon_candidate.json").is_file()
    assert not (job_dir / "artifacts" / "manifest.json").exists()
    assert not (job_dir / "work" / "sophon_validation.json").exists()


def test_candidate_ready_finalization_and_recovery_are_terminal_and_idempotent(tmp_path):
    _, job_file, _, _, _ = _persist(tmp_path)
    job = json.loads(job_file.read_text(encoding="utf-8"))

    class Artifacts:
        def __init__(self):
            self.values = {}

        def atomic_write_json(self, task_id, ref, value):
            self.values[(task_id, ref)] = value

        def read_json(self, task_id, ref, default=None):
            return self.values.get((task_id, ref), default)

    context = SimpleNamespace(
        task=SimpleNamespace(task_id="job-candidate", project_id="p1", kind=TaskKind.MODEL_CONVERSION,
                             status=TaskStatus.RUNNING, attempt=1),
        artifacts=Artifacts(),
        last_heartbeat=None,
        assert_current_execution=lambda: None,
        heartbeat=lambda **kwargs: setattr(context, "last_heartbeat", kwargs),
    )
    status, ref = _finalize_conversion_job(
        context, job_file, job, recovered_from_completed_work=False, data_dir=tmp_path,
    )
    assert status is TaskStatus.PARTIAL_SUCCESS
    assert context.last_heartbeat["progress"] == 100.0
    assert context.artifacts.values[("job-candidate", ref)]["sophon_candidate"]["terminal_status"] == "candidate_ready"
    # Recovery of a terminal candidate must not relaunch the worker.
    request = {"job_dir": str(tmp_path), "target": "sophon"}
    context.artifacts.values[("job-candidate", "payload")] = request
    context.task.payload_ref = "payload"
    context.task.status = TaskStatus.PARTIAL_SUCCESS
    status2, ref2 = ConversionHandler().recover(context)
    assert status2 is TaskStatus.PARTIAL_SUCCESS
    assert ref2 == ref
