import json
from types import SimpleNamespace

from platform_core.deployment.conversion_tasks import (
    _finalize_conversion_job,
    conversion_outcome,
)
from platform_core.task_runtime import TaskStatus


def test_vendor_artifact_without_board_runtime_is_not_passed():
    assert conversion_outcome({"status": "done", "target": "rockchip", "hardware_verified": False}) is TaskStatus.BLOCKED_BY_HARDWARE
    assert conversion_outcome({"status": "done", "target": "ascend", "hardware_verified": False}) is TaskStatus.BLOCKED_BY_HARDWARE


def test_runtime_verified_onnx_conversion_can_succeed():
    assert conversion_outcome({"status": "done", "target": "onnx"}) is TaskStatus.SUCCEEDED


def test_missing_vendor_sdk_is_environment_blocked():
    assert conversion_outcome({"status": "failed", "error_code": "RKNN_TOOLKIT_NOT_FOUND"}) is TaskStatus.BLOCKED_BY_ENVIRONMENT


def test_deliverable_conversion_finalization_requests_existing_publish_owner(
    tmp_path, monkeypatch
):
    requests = []
    monkeypatch.setattr(
        "platform_core.external_publish_request.request_external_auto_publish_for_conversion_if_enabled",
        lambda **kwargs: requests.append(kwargs) or True,
    )

    class FakeArtifacts:
        def __init__(self):
            self.values = {}

        def atomic_write_json(self, task_id, relative_path, value):
            self.values[(task_id, relative_path)] = value

    class FakeContext:
        def __init__(self):
            self.task = SimpleNamespace(task_id="convert-rk", project_id="p1")
            self.artifacts = FakeArtifacts()
            self.last_heartbeat = None

        def assert_current_execution(self):
            return self.task

        def heartbeat(self, **kwargs):
            self.last_heartbeat = kwargs

    job_dir = tmp_path / "projects" / "p1" / "deploy" / "jobs" / "convert-rk"
    job_dir.mkdir(parents=True)
    job_file = job_dir / "job.json"
    job = {
        "id": "convert-rk",
        "status": "done",
        "target": "rockchip",
        "source_trace": {"algorithm_id": "a1", "version_id": "v1"},
        "params": {"chip": "rk3568"},
        "hardware_verified": False,
        "outputs": [{"path": str(job_dir / "artifacts" / "model_rk3568.rknn")}],
    }
    context = FakeContext()

    status, result_ref = _finalize_conversion_job(
        context,
        job_file,
        job,
        recovered_from_completed_work=False,
        data_dir=tmp_path,
    )

    committed = json.loads(job_file.read_text(encoding="utf-8"))
    assert status is TaskStatus.BLOCKED_BY_HARDWARE
    assert result_ref == "conversion/result.json"
    assert committed["status"] == "blocked_by_hardware"
    assert committed["params"]["chip"] == "rk3568"
    assert len(requests) == 1
    assert requests[0]["project_id"] == "p1"
    assert requests[0]["conversion_job"]["status"] == "blocked_by_hardware"


def _fake_context(task_id="convert-sophon", project_id="p1"):
    class FakeArtifacts:
        def __init__(self):
            self.values = {}

        def atomic_write_json(self, task_id_, relative_path, value):
            self.values[(task_id_, relative_path)] = value

    class FakeContext:
        def __init__(self):
            self.task = SimpleNamespace(task_id=task_id, project_id=project_id)
            self.artifacts = FakeArtifacts()
            self.last_heartbeat = None

        def assert_current_execution(self):
            return self.task

        def heartbeat(self, **kwargs):
            self.last_heartbeat = kwargs

    return FakeContext()


def test_failed_sophon_result_binds_onnx_checkpoint_to_exact_attempt(tmp_path):
    from platform_core.conversion import sha256_file
    from platform_core.deployment.sophon_checkpoint import CHECKPOINT

    context = _fake_context()
    context.task.attempt = 2
    work = tmp_path / "work"
    work.mkdir()
    checkpoint = work / CHECKPOINT
    evidence = {"job_id": context.task.task_id, "attempt": 2, "identity": {"project_id": "p1"}}
    checkpoint.write_text(json.dumps(evidence), encoding="utf-8")
    job = {"id": context.task.task_id, "status": "failed", "target": "sophon"}
    status, ref = _finalize_conversion_job(context, tmp_path / "job.json", job,
                                           recovered_from_completed_work=False)
    assert status is TaskStatus.FAILED
    result = context.artifacts.values[(context.task.task_id, ref)]
    assert result["sophon_onnx_checkpoint"]["sha256"] == sha256_file(checkpoint)
    assert result["sophon_onnx_checkpoint"]["attempt"] == 2

    context.task.attempt = 3
    _finalize_conversion_job(context, tmp_path / "job.json", job, recovered_from_completed_work=True)
    assert "sophon_onnx_checkpoint" not in context.artifacts.values[(context.task.task_id, ref)]


def test_failed_sophon_output_binding_keeps_formal_onnx_checkpoint_but_not_residual_bmodel_candidate(tmp_path):
    from platform_core.deployment.sophon_checkpoint import BMODEL_CHECKPOINT, CHECKPOINT

    context = _fake_context()
    context.task.attempt = 2
    work = tmp_path / "work"
    work.mkdir()
    onnx_record = {"name": "model.onnx", "size_bytes": 12, "sha256": "a" * 64}
    evidence = {"job_id": context.task.task_id, "attempt": 2,
                "identity": {"project_id": "p1"}, "onnx": onnx_record}
    (work / CHECKPOINT).write_text(json.dumps(evidence), encoding="utf-8")
    candidate = {
        "source_identity": {"job_id": context.task.task_id}, "attempt": 2,
        "checkpoint_identity": evidence["identity"], "onnx": onnx_record,
        "compiler_numeric_status": "PASSED_SYNTHETIC_SOURCE_COMPARISON",
        "tpu_ir_official_status": "PASSED",
    }
    (work / BMODEL_CHECKPOINT).write_text(json.dumps(candidate), encoding="utf-8")
    job = {"id": context.task.task_id, "status": "failed", "target": "sophon",
           "error_code": "SOPHON_OUTPUT_BINDING_FAILED"}
    status, ref = _finalize_conversion_job(context, tmp_path / "job.json", job,
                                           recovered_from_completed_work=False)
    assert status is TaskStatus.FAILED
    result = context.artifacts.values[(context.task.task_id, ref)]
    assert result["sophon_onnx_checkpoint"]["attempt"] == 2
    assert "sophon_bmodel_checkpoint" not in result


def test_hardware_blocked_sophon_conversion_still_registers_its_artifact(tmp_path, monkeypatch):
    """A converted-but-hardware-unverified sophon job is a deliverable artifact.

    The finalizer rewrites the worker status to ``blocked_by_hardware``; that
    state must still register the artifact, otherwise a real BMODEL never
    reaches the delivery owner even though the conversion itself succeeded.
    """
    from platform_core import model_artifacts as artifacts_module

    registered = []

    def fake_registration(**kwargs):
        registered.append(kwargs)
        return {"status": "registered", "artifacts_registered": 1,
                "artifact_ids": ["art-bmodel"], "reason": "", "error_code": ""}

    monkeypatch.setattr(artifacts_module, "refresh_conversion_artifact_registration",
                        fake_registration)
    monkeypatch.setattr(
        "platform_core.external_publish_request.request_external_auto_publish_for_conversion_if_enabled",
        lambda **kwargs: True,
    )
    job_dir = tmp_path / "projects" / "p1" / "deploy" / "jobs" / "convert-sophon"
    job_dir.mkdir(parents=True)
    job_file = job_dir / "job.json"
    job = {
        "id": "convert-sophon", "status": "done", "target": "sophon",
        "source_id": "version::a1::v1",
        "source_trace": {"algorithm_id": "a1", "version_id": "v1"},
        "params": {"chip": "bm1688", "precision": "fp16"},
        "hardware_verified": False,
        "outputs": [{"path": str(job_dir / "artifacts" / "model.bmodel")}],
    }
    context = _fake_context()
    status, _ = _finalize_conversion_job(context, job_file, job,
                                         recovered_from_completed_work=False, data_dir=tmp_path)
    assert status is TaskStatus.BLOCKED_BY_HARDWARE
    assert registered == [{"data_dir": tmp_path, "project_id": "p1", "algorithm_id": "a1",
                           "version_id": "v1", "conversion_job_id": "convert-sophon"}]
    result = context.artifacts.values[("convert-sophon", "conversion/result.json")]
    assert result["delivery_chain"]["artifact_registration"]["status"] == "registered"
    assert result["delivery_chain"]["artifact_registration"]["artifacts_registered"] == 1
    assert result["delivery_chain"]["artifact_registration"]["artifact_ids"] == ["art-bmodel"]
    assert result["delivery_chain"]["publish_request"]["status"] == "requested"
    # Waiting for hardware verification is preserved, never upgraded.
    assert json.loads(job_file.read_text(encoding="utf-8"))["hardware_verified"] is False


def test_an_empty_registration_result_is_never_reported_as_success(tmp_path, monkeypatch):
    from platform_core import model_artifacts as artifacts_module

    monkeypatch.setattr(
        artifacts_module, "refresh_conversion_artifact_registration",
        lambda **kwargs: {"status": "no_matching_artifacts", "artifacts_registered": 0,
                          "artifact_ids": [], "error_code": "",
                          "reason": "当前转换任务没有可登记的正式产物"})
    monkeypatch.setattr(
        "platform_core.external_publish_request.request_external_auto_publish_for_conversion_if_enabled",
        lambda **kwargs: False,
    )
    job_dir = tmp_path / "projects" / "p1" / "deploy" / "jobs" / "convert-empty"
    job_dir.mkdir(parents=True)
    job_file = job_dir / "job.json"
    job = {"id": "convert-empty", "status": "done", "target": "sophon",
           "source_id": "version::a1::v1", "params": {"chip": "bm1688"},
           "outputs": [{"path": str(job_dir / "artifacts" / "model.bmodel")}]}
    context = _fake_context("convert-empty")
    _finalize_conversion_job(context, job_file, job,
                             recovered_from_completed_work=False, data_dir=tmp_path)
    registration = context.artifacts.values[
        ("convert-empty", "conversion/result.json")]["delivery_chain"]["artifact_registration"]
    assert registration["status"] == "no_matching_artifacts"
    assert registration["artifacts_registered"] == 0
    assert "没有可登记的正式产物" in registration["reason"]


def test_delivery_chain_reports_a_registration_failure_without_downgrading(tmp_path, monkeypatch):
    from platform_core import model_artifacts as artifacts_module

    def failing_registration(**kwargs):
        raise RuntimeError("artifact projection unavailable")

    monkeypatch.setattr(artifacts_module, "refresh_conversion_artifact_registration",
                        failing_registration)
    monkeypatch.setattr(
        "platform_core.external_publish_request.request_external_auto_publish_for_conversion_if_enabled",
        lambda **kwargs: False,
    )
    job_dir = tmp_path / "projects" / "p1" / "deploy" / "jobs" / "convert-rk"
    job_dir.mkdir(parents=True)
    job_file = job_dir / "job.json"
    job = {"id": "convert-rk", "status": "done", "target": "rockchip",
           "source_id": "version::a1::v1", "params": {"chip": "rk3568"},
           "outputs": [{"path": str(job_dir / "artifacts" / "model_rk3568.rknn")}]}
    context = _fake_context("convert-rk")
    status, _ = _finalize_conversion_job(context, job_file, job,
                                         recovered_from_completed_work=False, data_dir=tmp_path)
    # The conversion itself stays successful; only the chain stage is failed.
    assert status in {TaskStatus.SUCCEEDED, TaskStatus.BLOCKED_BY_HARDWARE}
    chain = context.artifacts.values[("convert-rk", "conversion/result.json")]["delivery_chain"]
    assert chain["artifact_registration"]["status"] == "failed"
    assert chain["artifact_registration"]["error_code"] == "RuntimeError"
    assert chain["artifact_registration"]["reason"] == "artifact projection unavailable"
    assert chain["publish_request"]["status"] == "not_requested"
    assert chain["publish_request"]["reason"]


def test_unbound_conversion_records_that_it_cannot_be_registered_or_published(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "platform_core.external_publish_request.request_external_auto_publish_for_conversion_if_enabled",
        lambda **kwargs: False,
    )
    job_dir = tmp_path / "projects" / "p1" / "deploy" / "jobs" / "convert-standalone"
    job_dir.mkdir(parents=True)
    job_file = job_dir / "job.json"
    job = {"id": "convert-standalone", "status": "done", "target": "onnx",
           "params": {"precision": "fp32"},
           "outputs": [{"path": str(job_dir / "artifacts" / "model.onnx")}]}
    context = _fake_context("convert-standalone")
    _finalize_conversion_job(context, job_file, job,
                             recovered_from_completed_work=False, data_dir=tmp_path)
    chain = context.artifacts.values[("convert-standalone", "conversion/result.json")]["delivery_chain"]
    assert chain["artifact_registration"]["status"] == "not_bound"
    assert "未绑定正式算法版本" in chain["artifact_registration"]["reason"]


def test_candidate_ready_is_partial_success_and_never_registers_or_auto_publishes(tmp_path, monkeypatch):
    from platform_core import model_artifacts as artifacts_module

    config = tmp_path / "external_algorithm_platform" / "config.json"
    config.parent.mkdir(parents=True)
    config.write_text(json.dumps({"mode": "external"}), encoding="utf-8")
    project = tmp_path / "projects" / "p1"
    project.mkdir(parents=True)
    (project / "algorithms.json").write_text(json.dumps([{
        "id": "a1", "source_type": "EXTERNAL",
        "versions": [{"id": "v1", "external_publish_status": "READY"}],
    }]), encoding="utf-8")
    registered = []
    monkeypatch.setattr(
        artifacts_module, "refresh_conversion_artifact_registration",
        lambda **kwargs: registered.append(kwargs) or {
            "status": "registered", "artifacts_registered": 1,
            "artifact_ids": ["should-not-register"], "reason": "", "error_code": ""},
    )
    job_dir = project / "deployment" / "jobs" / "convert-candidate"
    (job_dir / "artifacts").mkdir(parents=True)
    job_file = job_dir / "job.json"
    job = {
        "id": "convert-candidate", "project_id": "p1",
        "status": "candidate_ready", "target": "sophon",
        "source_id": "version::a1::v1",
        "source_trace": {"algorithm_id": "a1", "version_id": "v1"},
        "params": {"chip": "bm1688", "precision": "fp16"},
        "hardware_verified": False, "formal_activation_eligible": False,
        "progress": 100,
        "outputs": [{"path": str(job_dir / "artifacts" / "model.bmodel")}],
        "sophon_quality_warning": {"schema": "sophon-numeric-quality-warning-v1",
                                   "status": "failed", "summary": "数值对照有差异，转换继续"},
        "sophon_candidate": {"schema": "sophon-candidate-result-v1",
                             "status": "candidate_ready", "numeric_status": "failed"},
    }
    context = _fake_context("convert-candidate")
    status, ref = _finalize_conversion_job(
        context, job_file, job, recovered_from_completed_work=False, data_dir=tmp_path,
    )
    assert status is TaskStatus.PARTIAL_SUCCESS
    assert conversion_outcome({"status": "candidate_ready"}) is TaskStatus.PARTIAL_SUCCESS
    committed = json.loads(job_file.read_text(encoding="utf-8"))
    assert committed["status"] == "candidate_ready"
    assert committed["progress"] == 100
    assert context.last_heartbeat["progress"] == 100.0
    result = context.artifacts.values[("convert-candidate", ref)]
    assert result["sophon_quality_warning"]["status"] == "failed"
    assert result["sophon_candidate"]["status"] == "candidate_ready"
    assert result["delivery_chain"]["artifact_registration"]["status"] == "not_applicable"
    assert result["delivery_chain"]["artifact_registration"]["artifacts_registered"] == 0
    assert result["delivery_chain"]["publish_request"]["status"] == "not_requested"
    assert registered == []
    versions = json.loads((project / "algorithms.json").read_text(encoding="utf-8"))[0]["versions"]
    assert "external_publish_requested_at" not in versions[0]
    # Replaying the same completed receipt is idempotent and never promotes it.
    replay_status, replay_ref = _finalize_conversion_job(
        context, job_file, committed, recovered_from_completed_work=True, data_dir=tmp_path,
    )
    assert replay_status is TaskStatus.PARTIAL_SUCCESS
    assert replay_ref == ref
    assert registered == []
    replay = context.artifacts.values[("convert-candidate", ref)]
    assert replay["delivery_chain"] == result["delivery_chain"]
    assert "external_publish_requested_at" not in json.loads(
        (project / "algorithms.json").read_text(encoding="utf-8"))[0]["versions"][0]


def _numeric_layout(tmp_path):
    deploy = tmp_path / "deployment"
    job_id = "conversion-numeric-1"
    verification = deploy / "numeric-validations" / "nv_0123456789abcdef01234567"
    (verification / "images").mkdir(parents=True)
    (verification / "images" / "frame.png").write_bytes(b"frozen-image")
    job_dir = deploy / "jobs" / job_id
    job_dir.mkdir(parents=True)
    job_path = job_dir / "job.json"
    job_path.write_text(json.dumps({"id": job_id, "project_id": "p1", "status": "done",
                                    "target": "onnx"}), encoding="utf-8")
    source = job_dir / "source.pt"
    onnx = job_dir / "model.onnx"
    source.write_bytes(b"frozen-pt")
    onnx.write_bytes(b"frozen-onnx")
    receipt = {"id": verification.name, "project_id": "p1", "conversion_job_id": job_id,
               "request_id": "numeric-recovery-0001", "precision": "fp32",
               "confidence": 0.25, "nms_iou": 0.7, "input_color_order": "rgb",
               "source_path": str(source), "onnx_path": str(onnx),
               "source_sha256": __import__("hashlib").sha256(b"frozen-pt").hexdigest(),
               "onnx_sha256": __import__("hashlib").sha256(b"frozen-onnx").hexdigest(),
               "image_names": ["frame.png"]}
    (verification / "request.json").write_text(json.dumps(receipt), encoding="utf-8")
    return verification, job_path


def test_crash_between_evidence_and_state_converges_through_durable_recovery(tmp_path, monkeypatch):
    from platform_core.deployment import numeric_consistency as numeric
    from platform_core.deployment.conversion_tasks import run_numeric_verification

    verification, job_path = _numeric_layout(tmp_path)
    calls = {"verify": 0}

    def stub_verify(*args, **kwargs):
        calls["verify"] += 1
        return {"status": "completed", "verdict": "consistent", "raw_verdict": "consistent",
                "detection_status": "consistent", "sample_count": 1,
                "protocol": numeric.PROTOCOL, "precision": "fp32",
                "created_at": "2026-11-24T00:00:00+00:00",
                "completed_at": "2026-11-24T00:00:00+00:00",
                "hardware_verified": False, "ground_truth_used": False}

    monkeypatch.setattr(numeric, "verify_images", stub_verify)
    real_project = numeric.project_numeric_status
    monkeypatch.setattr(numeric, "project_numeric_status",
                        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("crash window")))
    import pytest
    with pytest.raises(RuntimeError, match="crash window"):
        numeric.run_verification_directory(verification)
    # Evidence is complete and immutable; the conversion state is untouched.
    result = json.loads((verification / "result.json").read_text(encoding="utf-8"))
    evidence = result["verification"]
    evidence_path = verification / "evidence" / (evidence["verification_id"] + ".json")
    assert evidence_path.is_file()
    assert json.loads(job_path.read_text(encoding="utf-8")).get("numeric_status") is None

    monkeypatch.setattr(numeric, "project_numeric_status", real_project)
    worker = tmp_path / "worker.py"
    worker.write_text("# the durable recovery path must not launch the worker again\n", encoding="utf-8")

    class FakeArtifacts:
        def __init__(self):
            self.values = {}

        def atomic_write_json(self, task_id, relative_path, value):
            self.values[(task_id, relative_path)] = value

    class FakeContext:
        def __init__(self):
            self.task = SimpleNamespace(task_id="numeric-task")
            self.artifacts = FakeArtifacts()
            self.heartbeats = []

        def assert_current_execution(self):
            return self.task

        def heartbeat(self, **kwargs):
            self.heartbeats.append(kwargs)

    context = FakeContext()
    status, result_ref = run_numeric_verification(
        context, {"verification_dir": str(verification), "worker_path": str(worker)})
    assert status is TaskStatus.SUCCEEDED
    assert calls["verify"] == 1  # inference is never rerun on recovery
    job = json.loads(job_path.read_text(encoding="utf-8"))
    assert job["numeric_status"] == "consistent"
    assert job["numeric_validation"]["verification_id"] == evidence["verification_id"]
    published = context.artifacts.values[(context.task.task_id, result_ref)]
    assert published["status_projection"]["status"] == "projected"
    assert context.heartbeats[-1]["progress"] == 100
    # A second recovery is idempotent: no rewrite of the published summary.
    before = job_path.read_bytes()
    again = FakeContext()
    status_again, _ = run_numeric_verification(
        again, {"verification_dir": str(verification), "worker_path": str(worker)})
    assert status_again is TaskStatus.SUCCEEDED and calls["verify"] == 1
    assert job_path.read_bytes() == before


# ---------------------------------------------------------------------------
# N5.2: all conversion job.json writers (worker progress/finalize + numeric
# evidence projection) must share the same lock identity and whole-file
# replacement contract. The projection fields must never be lost or torn.
# ---------------------------------------------------------------------------
def test_conversion_job_writers_share_lock_and_keep_numeric_projection(tmp_path):
    import deployment_worker as worker
    from platform_core.deployment.conversion_tasks import _write

    job_path = tmp_path / "job.json"
    projection = {
        "verification_id": "nv_" + "1" * 32, "status": "completed",
        "verdict": "consistent", "content_digest": "d" * 64,
        "evidence_ref": "numeric-validations/nv_x/evidence/nv_x.json",
    }
    job_path.write_text(json.dumps({
        "id": "convert-1", "status": "running", "progress": 10,
        "numeric_status": "consistent", "publication_status": "numeric_consistent_delivery_evidence_incomplete",
        "numeric_validation": projection,
    }), encoding="utf-8")
    # The worker progress writer must keep an existing numeric projection intact
    # and must not leave a torn temporary record behind.
    updated = worker.update(job_path, progress=55, stage="导出 ONNX")
    on_disk = json.loads(job_path.read_text(encoding="utf-8"))
    assert updated["progress"] == 55 and on_disk["progress"] == 55
    assert on_disk["numeric_status"] == "consistent"
    assert on_disk["numeric_validation"] == projection
    assert not list(job_path.parent.glob(".job.json.*.tmp"))
    # The durable finalizer writes through the same lock + atomic replacement.
    _write(job_path, {**on_disk, "status": "done", "progress": 100})
    committed = json.loads(job_path.read_text(encoding="utf-8"))
    assert committed["status"] == "done" and committed["progress"] == 100
    assert committed["numeric_validation"] == projection
    assert not list(job_path.parent.glob(".job.json.*.tmp"))
    # Evidence-ref identity survives both writers byte-for-byte.
    assert committed["numeric_validation"]["verification_id"] == projection["verification_id"]
    assert committed["numeric_validation"]["content_digest"] == projection["content_digest"]
