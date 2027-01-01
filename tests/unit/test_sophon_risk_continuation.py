"""Same-attempt risk confirmation for blocked Sophon diagnostic BModels."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from platform_core.conversion import file_record
from platform_core.deployment import sophon_numeric, sophon_risk_continuation as risk, sophon_warning
from platform_core.errors import PlatformError
from platform_core.model_artifacts import ModelArtifactRepository


def _fp16_difference():
    return {
        "schema": "sophon-numeric-difference-v1", "category": "numeric_tolerance",
        "status": "failed", "metric": "coordinate_max_abs_error",
        "message": "FP16 源对照坐标绝对误差超出预算（fixture）",
        "stage": "FP16_SOURCE_ONNX_COMPARISON", "sample_id": "rgb-gradient",
        "output_name": "output_Concat", "actual": 0.5, "reference_threshold": 0.25,
        "details": {"max_abs_error": 0.5, "normalized_mae": 0.01,
                    "thresholds_checked": True, "nms_checked": True},
        "checks": {"coordinates": "failed", "thresholds": "passed", "nms": "passed"},
    }


def _fixture(tmp_path: Path, *, chip: str = "bm1688", precision: str = "fp16",
             selection=None, attempt: int = 2):
    project = tmp_path / "projects" / "p1"
    project.mkdir(parents=True)
    job_id = "risk-job-0001"
    job_dir = project / "deployment" / "jobs" / job_id
    work = job_dir / "work"
    work.mkdir(parents=True)
    source = job_dir / "source" / "model.onnx"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"source-onnx-fixture")
    source_sha = file_record(source)["sha256"]
    onnx = work / "model.onnx"
    onnx.write_bytes(source.read_bytes())
    bmodel = work / "model_bm1688_fp16.bmodel"
    bmodel.write_bytes(b"legal-bmodel-diagnostic-fixture")
    contract = {
        "layout": "NCHW_TO_BCN_XYWH_SIGMOID", "objectness": False,
        "embedded_nms": False, "input_shape": [1, 3, 32, 32],
        "input_name": "images", "dtype": "float32", "input": {"owner": "caller"},
        "output_name": "output_Concat", "score_tensor": "score",
        "labels": ["car"],
    }
    samples = []
    for sample_id in sophon_numeric.SYNTHETIC_SAMPLE_IDS:
        input_name = ("sophon_synthetic_input_v1.npz" if sample_id == "rgb-gradient"
                      else f"sophon_top_{sample_id}_input.npz")
        output_name = ("sophon_bmodel_simulated.npz" if sample_id == "rgb-gradient"
                       else f"sophon_fp16_{sample_id.replace('-', '_')}.npz")
        (work / input_name).write_bytes(f"input-{sample_id}".encode())
        (work / output_name).write_bytes(f"output-{sample_id}".encode())
        samples.append({
            "id": sample_id, "input": file_record(work / input_name),
            "output": file_record(work / output_name),
            "output_binding": {"output_Concat": "output_Concat_Concat"},
            "metrics": {"differences": [{**_fp16_difference(), "sample_id": sample_id}]},
        })
    fp16 = {
        "policy": sophon_numeric.FP16_POLICY, "scope": "SYNTHETIC_ONLY",
        "artifact": file_record(bmodel), "source_onnx": file_record(onnx),
        "contract": contract, "samples": samples,
    }
    fp16_path = work / "sophon_fp16_source_comparison.json"
    fp16_path.write_text(json.dumps(fp16, ensure_ascii=False), encoding="utf-8")
    supplemental = {"policy": "sophon-top-detect-v1", "contract": contract,
                    "identity": {"onnx": file_record(onnx)}}
    supplemental_path = work / "sophon_top_supplemental.json"
    supplemental_path.write_text(json.dumps(supplemental, ensure_ascii=False), encoding="utf-8")
    warning = sophon_warning.build_numeric_warning(
        differences=[_fp16_difference()], samples=[],
        official={"transform_status": "FAILED", "tolerance": "0.99,0.99"},
        contract=contract,
        source_identity={"job_id": job_id, "project_id": "p1", "algorithm_id": "algo",
                         "version_id": "version", "source_sha256": source_sha},
        attempt=attempt, checkpoint_identity_sha256="", unfinished_verifications=["真实图片诊断与目标板端推理未验证"],
    )
    (work / "sophon_quality_warning.json").write_text(
        json.dumps(warning, ensure_ascii=False), encoding="utf-8")
    top_reference = work / "sophon_top_reference.npz"
    top_reference.write_bytes(b"top-reference-fixture")
    tpu_output = work / "model_bm1688_f16_tpu_outputs.npz"
    np.savez(tpu_output, output_Concat=np.ones((1, 3, 32, 32), dtype=np.float32),
             output_Concat_f32=np.ones((1, 3, 32, 32), dtype=np.float32) + 0.25)
    tpu_mapping = {
        "status": "UNCONFIRMED", "cause": "competing_sdk_alias_candidates",
        "selection": selection, "candidate_names": ["output_Concat", "output_Concat_f32"],
        "mapping_source": "none", "mapping_evidence": "no_trusted_compiler_mapping_artifact",
        "evidence_identity": {
            "onnx": file_record(onnx), "input": file_record(work / "sophon_synthetic_input_v1.npz"),
            "top_reference": file_record(top_reference), "tpu_ir_output": file_record(tpu_output),
            "chip": chip, "precision": precision,
        },
    }
    diagnostic = {
        "schema": "sophon-failure-diagnostic-v1", "job_id": job_id, "attempt": attempt,
        "sdk": {"version": "v1.30.2-20260831", "chip": chip, "precision": precision},
        "compile": {"status": "completed", "model_deploy": {"exit_code": 0}},
        "bmodel_structure": {"status": "passed"},
        "compiler_output_mapping": {"status": "MISSING", "source": "",
                                    "evidence": "no_trusted_compiler_mapping_artifact"},
        "tpu_ir_mapping": tpu_mapping,
        "independent_source_comparison": {
            "status": "EXECUTED", "evidence": file_record(fp16_path),
            "differences_recorded": True,
        },
        "not_executed": [
            {"stage": "TPU IR 输出归档", "check": "final_output_mapping",
             "reason": "competing_sdk_alias_candidates", "executed": False},
            {"stage": "Sophon TPU IR 官方数值比较", "check": "compare_sophon_outputs",
             "reason": "tpu_ir_output_binding_unconfirmed", "executed": False},
            {"stage": "Sophon BMODEL 官方数值比较",
             "check": "compare_sophon_simulation_vs_tpu_npz",
             "reason": "depends_on_unconfirmed_tpu_ir_output_binding", "executed": False},
        ],
    }
    candidate = {
        "schema_version": 1, "status": "CANDIDATE",
        "compiler_numeric_status": "DIAGNOSTIC_NUMERIC_DIFFERENCES_UNCONFIRMED",
        "formal_activation_eligible": False, "hardware_verified": False,
        "source_identity": {"job_id": job_id, "project_id": "p1", "algorithm_id": "algo",
                            "version_id": "version", "source_sha256": source_sha},
        "artifact": file_record(bmodel), "onnx": file_record(onnx),
        "fp16_source_comparison": file_record(fp16_path),
        "supplemental": file_record(supplemental_path),
        "tpu_ir_mapping": tpu_mapping,
        "sophon_quality_warning": warning,
        "not_executed": diagnostic["not_executed"],
    }
    (work / "sophon_candidate.json").write_text(
        json.dumps(candidate, ensure_ascii=False), encoding="utf-8")
    (work / "sophon_onnx_checkpoint.json").write_text(json.dumps({
        "schema": 1, "job_id": job_id, "attempt": attempt,
        "onnx": file_record(onnx),
        "identity": {"project_id": "p1", "source_id": "version::algo::version",
                     "source_sha256": source_sha},
    }, ensure_ascii=False), encoding="utf-8")
    (project / "algorithms.json").write_text(json.dumps([{
        "id": "algo", "name": "Algo", "versions": [{
            "id": "version", "version_name": "v1", "label_codes": ["car"],
            "status": "done", "training_status": "SUCCEEDED",
        }],
    }], ensure_ascii=False), encoding="utf-8")
    params = {"chip": chip, "precision": precision, "input_height": 32, "input_width": 32}
    job = {
        "id": job_id, "project_id": "p1", "target": "sophon", "status": "failed",
        "error_code": "SOPHON_OUTPUT_BINDING_FAILED", "error": "fixture failure",
        "source_id": "version::algo::version", "source_path": str(source),
        "source_trace": {"algorithm_id": "algo", "version_id": "version",
                         "sha256": source_sha, "label_codes": ["car"]},
        "params": params, "requested_params": dict(params),
        "sophon_failure_diagnostic": diagnostic, "sophon_quality_warning": warning,
        "finished_at": "2026-12-30T10:00:00Z",
    }
    (job_dir / "job.json").write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
    return {
        "root": tmp_path, "job_dir": job_dir, "job": job, "bmodel": bmodel,
        "source_sha": source_sha, "attempt": attempt,
    }


class FakePublishService:
    def __init__(self, *, fail_code: str = ""):
        self.calls = []
        self.reconcile_calls = []
        self.fail_code = fail_code
        self.reconcile_result = None

    def send_risk_confirmed_artifact(self, **kwargs):
        self.calls.append(dict(kwargs))
        if self.fail_code:
            raise PlatformError(self.fail_code, "remote result unknown",
                                kwargs.get("artifact_id", ""), "no automatic resend", 502)
        return {"ok": True, "status": "SYNCED", "artifact_id": kwargs["artifact_id"],
                "external_weight_id": "weight-1", "external_algo_version_id": "ev-1"}

    def reconcile_risk_confirmed_artifact(self, **kwargs):
        self.reconcile_calls.append(dict(kwargs))
        if self.reconcile_result is None:
            return {"status": "UNKNOWN", "error_code": "EXTERNAL_WEIGHT_RECONCILIATION_PENDING",
                    "error": "not found", "external_weight_id": ""}
        return dict(self.reconcile_result)


def test_confirm_archives_registers_downloads_and_sends_single_weight(tmp_path):
    fixture = _fixture(tmp_path)
    publish = FakePublishService()
    before = json.loads((fixture["job_dir"] / "job.json").read_text(encoding="utf-8"))
    projection = risk.confirm(
        fixture["job_dir"], fixture["job"], project_id="p1", expected_attempt=2,
        actor_id="owner", data_dir=fixture["root"],
        publish_service_factory=lambda: publish,
        business_file_url=lambda pid, kind, identifier: f"/api/projects/{pid}/files/{kind}/{identifier}",
    )
    assert projection["schema"] == "sophon-risk-continuation-v1"
    assert projection["available"] is False
    assert projection["status"] == "send_sent"
    assert projection["archive"]["status"] == "archived"
    assert projection["registration"]["status"] == "registered"
    assert projection["download"]["status"] == "available"
    assert projection["send"]["status"] == "sent"
    artifact_id = projection["registration"]["artifact_id"]
    assert projection["download"]["url"].endswith(f"artifacts/{artifact_id}/model_bm1688_fp16.bmodel")
    assert len(publish.calls) == 1
    assert publish.calls[0]["artifact_id"] == artifact_id
    assert publish.calls[0]["confirmation_id"] == projection["confirmation"]["confirmation_id"]
    # Original failed job/evidence terminal state is untouched and no conversion task created.
    after = json.loads((fixture["job_dir"] / "job.json").read_text(encoding="utf-8"))
    assert after == before
    assert len(list((fixture["root"] / "projects" / "p1" / "deployment" / "jobs").iterdir())) == 1
    artifact = ModelArtifactRepository(fixture["root"]).get(artifact_id)
    assert artifact is not None and artifact["sha256"] == file_record(fixture["bmodel"])["sha256"]
    assert artifact["metadata"]["risk_confirmation"]["confirmation_id"] == projection["confirmation"]["confirmation_id"]
    assert artifact["metadata"]["tags"] == ["car"]
    archive = fixture["job_dir"] / "artifacts"
    for name in ("model_bm1688_fp16.bmodel", "model.onnx", "manifest.json",
                 "sophon_fp16_source_comparison.json", "sophon_quality_warning.json",
                 "sophon_candidate.json", "sophon_top_supplemental.json"):
        assert (archive / name).is_file(), name

    repeated = risk.confirm(
        fixture["job_dir"], fixture["job"], project_id="p1", expected_attempt=2,
        actor_id="owner", data_dir=fixture["root"],
        publish_service_factory=lambda: publish,
        business_file_url=lambda pid, kind, identifier: f"/api/projects/{pid}/files/{kind}/{identifier}",
    )
    assert repeated["confirmation"]["confirmation_id"] == projection["confirmation"]["confirmation_id"]
    assert repeated["registration"]["artifact_id"] == artifact_id
    assert repeated["send"]["external_weight_id"] == "weight-1"
    assert len(publish.calls) == 1


def test_ineligible_evidence_is_rejected_without_archive_or_confirmation(tmp_path):
    fixture = _fixture(tmp_path, selection="output_Concat")
    with pytest.raises(PlatformError) as raised:
        risk.confirm(
            fixture["job_dir"], fixture["job"], project_id="p1", expected_attempt=2,
            actor_id="owner", data_dir=fixture["root"],
            publish_service_factory=lambda: FakePublishService(),
        )
    assert raised.value.code == "SOPHON_RISK_CONFIRMATION_INELIGIBLE"
    assert not (fixture["job_dir"] / "artifacts" / "manifest.json").exists()
    assert not (fixture["job_dir"] / "sophon_risk_confirmation.json").exists()

    wrong_chip = _fixture(tmp_path / "other", chip="bm1684x")
    with pytest.raises(PlatformError):
        risk.confirm(
            wrong_chip["job_dir"], wrong_chip["job"], project_id="p1", expected_attempt=2,
            actor_id="owner", data_dir=wrong_chip["root"],
            publish_service_factory=lambda: FakePublishService(),
        )


def test_unknown_send_is_recorded_without_resend_or_rollback(tmp_path):
    fixture = _fixture(tmp_path)
    publish = FakePublishService(fail_code="EXTERNAL_WEIGHT_CREATE_UNKNOWN")
    result = risk.confirm(
        fixture["job_dir"], fixture["job"], project_id="p1", expected_attempt=2,
        actor_id="owner", data_dir=fixture["root"],
        publish_service_factory=lambda: publish,
        business_file_url=lambda pid, kind, identifier: f"/api/projects/{pid}/files/{kind}/{identifier}",
    )
    assert result["registration"]["status"] == "registered"
    assert result["download"]["status"] == "available"
    assert result["send"]["status"] == "unknown"
    assert result["send"]["error_code"] == "EXTERNAL_WEIGHT_CREATE_UNKNOWN"
    assert len(publish.calls) == 1
    repeated = risk.confirm(
        fixture["job_dir"], fixture["job"], project_id="p1", expected_attempt=2,
        actor_id="owner", data_dir=fixture["root"],
        publish_service_factory=lambda: publish,
        business_file_url=lambda pid, kind, identifier: f"/api/projects/{pid}/files/{kind}/{identifier}",
    )
    assert repeated["send"]["status"] == "unknown"
    assert repeated["registration"]["status"] == "registered"
    assert repeated["download"]["status"] == "available"
    assert len(publish.calls) == 1


def test_service_projection_and_confirmation_api_contract(tmp_path, monkeypatch):
    import app as api
    from fastapi import HTTPException
    from platform_core.task_runtime import TaskKind, TaskStatus

    fixture = _fixture(tmp_path)
    monkeypatch.setattr(api, "DATA_DIR", fixture["root"])
    monkeypatch.setattr(api, "get_project", lambda _: {"id": "p1"})
    task = type("Task", (), dict(task_id="risk-job-0001", project_id="p1",
                                 kind=TaskKind.MODEL_CONVERSION, status=TaskStatus.FAILED,
                                 attempt=2, result_ref="conversion/result.json"))()
    class Repo:
        def get(self, task_id):
            return task if str(task_id) == "risk-job-0001" else None
    monkeypatch.setattr(api, "shared_task_repository", lambda: Repo())
    service = api._conversion_management_service()
    detail = service.v39_get_deploy_job("p1", "risk-job-0001")
    projection = detail["sophon_risk_continuation"]
    assert projection["available"] is True
    assert projection["attempt"] == 2
    assert projection["artifact"] is None
    assert projection["risk"]["tpu_ir_mapping"] == "UNCONFIRMED"
    preview = service.v39_preview_sophon_risk_continuation("p1", "risk-job-0001")
    assert preview["artifact"]["sha256"] == file_record(fixture["bmodel"])["sha256"]

    fake = FakePublishService()
    monkeypatch.setattr(service, "_external_publish_service_for_risk_confirmation", lambda: fake)
    with pytest.raises(PlatformError) as rejected:
        service.v39_confirm_sophon_risk_continuation(
            "p1", "risk-job-0001", {"schema": risk.REQUEST_SCHEMA,
                                    "action": risk.REQUEST_ACTION,
                                    "acknowledged": False,
                                    "expected_attempt": 2}, actor_id="owner")
    assert rejected.value.code == "SOPHON_RISK_CONFIRMATION_REQUIRED"
    with pytest.raises(PlatformError) as auth:
        service.v39_confirm_sophon_risk_continuation(
            "p1", "risk-job-0001", {"schema": risk.REQUEST_SCHEMA,
                                    "action": risk.REQUEST_ACTION,
                                    "acknowledged": True,
                                    "expected_attempt": 2}, actor_id="")
    assert auth.value.code == "AUTH_REQUIRED"
    monkeypatch.setenv("MC_EXTERNAL_PUBLISH_OPERATORS", "")
    with pytest.raises(HTTPException) as denied:
        service.v39_confirm_sophon_risk_continuation(
            "p1", "risk-job-0001", {"schema": risk.REQUEST_SCHEMA,
                                    "action": risk.REQUEST_ACTION,
                                    "acknowledged": True,
                                    "expected_attempt": 2}, actor_id="owner")
    assert denied.value.status_code == 403
    assert denied.value.detail["code"] == "EXTERNAL_PUBLISH_OPERATOR_REQUIRED"
    monkeypatch.setenv("MC_EXTERNAL_PUBLISH_OPERATORS", "owner")
    with pytest.raises(PlatformError) as stale:
        service.v39_confirm_sophon_risk_continuation(
            "p1", "risk-job-0001", {"schema": risk.REQUEST_SCHEMA,
                                    "action": risk.REQUEST_ACTION,
                                    "acknowledged": True,
                                    "expected_attempt": 1}, actor_id="owner")
    assert stale.value.code == "SOPHON_RISK_CONFIRMATION_IDENTITY_CHANGED"

    confirmed = service.v39_confirm_sophon_risk_continuation(
        "p1", "risk-job-0001", {"schema": risk.REQUEST_SCHEMA,
                               "action": risk.REQUEST_ACTION,
                               "acknowledged": True,
                               "expected_attempt": 2,
                               "artifact_sha256": file_record(fixture["bmodel"])["sha256"]},
        actor_id="owner")
    assert confirmed["status"] == "send_sent"
    assert confirmed["confirmation"]["confirmed_by"] == "owner"
    assert confirmed["download"]["status"] == "available"
    assert len(fake.calls) == 1
    after = service.v39_get_deploy_job("p1", "risk-job-0001")
    assert after["status"] == "failed"
    assert after["sophon_risk_continuation"]["registration"]["status"] == "registered"
    assert after["sophon_risk_continuation"]["send"]["status"] == "sent"


def test_single_weight_send_reuses_existing_publish_owner_without_whole_version(tmp_path):
    import hashlib
    from platform_core.algorithms import list_algorithms
    from platform_core.external_algorithm_platform import ExternalPlatformRepository
    from platform_core.external_algorithm_publish import (
        ExternalPublishConfigPayload, TargetMapping,
    )
    from platform_core.secrets import MemorySecretStore
    from tests.unit.test_external_algorithm_publish import (
        FakePublishingClient, _algorithms_file, _configure_external, _project_dir,
        _seed_external_algorithm, _service,
    )

    root = tmp_path
    memory = MemorySecretStore()
    _configure_external(root, memory)
    _seed_external_algorithm(root, project_id="p1", version_id="v1")
    repository = ExternalPlatformRepository(root)
    cache = repository.cache()
    cache["compute_platforms"] = [*cache.get("compute_platforms", []),
                                  {"computePlatformId": "cp-sophon", "computePlatformName": "算能 BM1688"}]
    repository.save_cache(cache)
    FakePublishingClient.reset()
    service = _service(root, memory, client_factory=FakePublishingClient)
    service.save_config(ExternalPublishConfigPayload(
        storage_source_id="default_local", public_base_url="https://platform.example",
        target_mappings={
            "original": TargetMapping(compute_platform_id="cp-rk", chip_code="PYTORCH"),
            "sophon": TargetMapping(compute_platform_id="cp-sophon", chip_code="BM1688"),
        },
    ))
    algorithm = next(row for row in list_algorithms(_algorithms_file(root, "p1")) if row["id"] == "a1")
    version = next(row for row in algorithm["versions"] if row["id"] == "v1")
    publication = service.repository.ensure_publication(
        project_id="p1", algorithm=algorithm, version=version,
    )
    service.repository.patch_publication(
        publication["publication_key"], external_algo_version_id="av-1", status="PUBLISHED",
    )
    bmodel = _project_dir(root, "p1") / "deployment" / "jobs" / "risk-job" / "artifacts" / "model.bmodel"
    bmodel.parent.mkdir(parents=True)
    bmodel.write_bytes(b"risk-confirmed-bmodel")
    rec = file_record(bmodel)
    artifact_id = hashlib.sha256(
        f"p1:a1:v1:sophon:bm1688:{rec['sha256']}".encode("utf-8")
    ).hexdigest()[:32]
    service.model_assets.repository.upsert({
        "artifact_id": artifact_id, "project_id": "p1", "algorithm_id": "a1", "version_id": "v1",
        "artifact_kind": "conversion", "target": "sophon", "chip_code": "bm1688",
        "conversion_job_id": "risk-job", "file_name": bmodel.name, "source_path": str(bmodel),
        "sha256": rec["sha256"], "size_bytes": rec["size_bytes"],
        "metadata": {
            "chip_code": "bm1688", "tags": ["smoke"], "class_count": 1,
            "risk_confirmation": {
                "confirmation_id": "c1", "job_id": "risk-job", "artifact_sha256": rec["sha256"],
            },
        },
    })
    first = service.send_risk_confirmed_artifact(
        project_id="p1", algorithm_id="a1", version_id="v1",
        artifact_id=artifact_id, confirmation_id="c1",
    )
    assert first["status"] == "SYNCED"
    assert first["external_weight_id"] == "w-1"
    assert first["external_algo_version_id"] == "av-1"
    assert FakePublishingClient.weight_creates == 1
    assert FakePublishingClient.version_creates == 0
    assert FakePublishingClient.weight_edits == 0
    assert FakePublishingClient.last_weight_payload["chipCode"] == "BM1688"
    assert FakePublishingClient.last_weight_payload["algoVersionId"] == "av-1"
    assert FakePublishingClient.last_weight_payload["tags"] == ["smoke"]
    repeated = service.send_risk_confirmed_artifact(
        project_id="p1", algorithm_id="a1", version_id="v1",
        artifact_id=artifact_id, confirmation_id="c1",
    )
    assert repeated["status"] == "SYNCED"
    assert FakePublishingClient.weight_creates == 1
    assert FakePublishingClient.weight_edits == 0
    # Read-only reconciliation of the original request never writes remotely.
    service.repository.patch_artifact_publication(artifact_id, sync_status="UNKNOWN")
    reconciled = service.reconcile_risk_confirmed_artifact(
        project_id="p1", algorithm_id="a1", version_id="v1",
        artifact_id=artifact_id, confirmation_id="c1",
    )
    assert reconciled["status"] == "SYNCED"
    assert reconciled["external_weight_id"] == "w-1"
    assert FakePublishingClient.weight_creates == 1
    assert FakePublishingClient.weight_edits == 0
    with pytest.raises(PlatformError) as wrong:
        service.send_risk_confirmed_artifact(
            project_id="p1", algorithm_id="a1", version_id="v1",
            artifact_id=artifact_id, confirmation_id="c2",
        )
    assert wrong.value.code == "EXTERNAL_WEIGHT_CONFIRMATION_MISMATCH"
    assert FakePublishingClient.weight_creates == 1


def test_list_and_detail_stay_lightweight_while_preview_and_confirm_verify_files(tmp_path, monkeypatch):
    import app as api
    from platform_core.task_runtime import TaskKind, TaskStatus

    fixture = _fixture(tmp_path)
    monkeypatch.setattr(api, "DATA_DIR", fixture["root"])
    monkeypatch.setattr(api, "get_project", lambda _: {"id": "p1"})
    task = type("Task", (), dict(task_id="risk-job-0001", project_id="p1",
                                 kind=TaskKind.MODEL_CONVERSION, status=TaskStatus.FAILED,
                                 attempt=2, result_ref="conversion/result.json"))()
    class Repo:
        def get(self, task_id):
            return task if str(task_id) == "risk-job-0001" else None
    monkeypatch.setattr(api, "shared_task_repository", lambda: Repo())
    service = api._conversion_management_service()
    full_calls = []
    original_full = risk._verify_full
    monkeypatch.setattr(risk, "_verify_full",
                        lambda *args, **kwargs: full_calls.append(1) or original_full(*args, **kwargs))
    # list, refresh, normal detail polling must never trigger full model hashing.
    listed = service.v39_list_deploy_jobs("p1")
    assert listed["ok"] is True and listed["items"][0]["sophon_risk_continuation"]["available"] is True
    assert full_calls == []
    for _ in range(3):
        detail = service.v39_get_deploy_job("p1", "risk-job-0001")
        assert detail["sophon_risk_continuation"]["available"] is True
    assert full_calls == []
    preview = service.v39_preview_sophon_risk_continuation("p1", "risk-job-0001")
    assert preview["available"] is True
    assert len(full_calls) == 1
    # ordinary detail after preview remains lightweight.
    service.v39_get_deploy_job("p1", "risk-job-0001")
    assert len(full_calls) == 1


def test_remote_diagnostic_record_is_blocked_without_controlled_fetch(tmp_path, monkeypatch):
    import app as api
    from platform_core.task_runtime import TaskKind, TaskStatus

    fixture = _fixture(tmp_path)
    job = fixture["job"]
    job["remote_job_id"] = "remote-job-1"
    job["resource"] = {"mode": "remote", "name": "远端算能服务"}
    (fixture["job_dir"] / "job.json").write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(api, "DATA_DIR", fixture["root"])
    monkeypatch.setattr(api, "get_project", lambda _: {"id": "p1"})
    task = type("Task", (), dict(task_id="risk-job-0001", project_id="p1",
                                 kind=TaskKind.MODEL_CONVERSION, status=TaskStatus.FAILED,
                                 attempt=2, result_ref="conversion/result.json"))()
    class Repo:
        def get(self, task_id):
            return task if str(task_id) == "risk-job-0001" else None
    monkeypatch.setattr(api, "shared_task_repository", lambda: Repo())
    service = api._conversion_management_service()
    detail = service.v39_get_deploy_job("p1", "risk-job-0001")
    projection = detail["sophon_risk_continuation"]
    assert projection["available"] is False
    assert any("受控取回" in reason for reason in projection["reasons"])
    preview = service.v39_preview_sophon_risk_continuation("p1", "risk-job-0001")
    assert preview["available"] is False
    assert any("受控取回" in reason for reason in preview["reasons"])


def test_unknown_send_reconciles_original_weight_without_second_send(tmp_path):
    fixture = _fixture(tmp_path)
    publish = FakePublishService(fail_code="EXTERNAL_WEIGHT_CREATE_UNKNOWN")
    first = risk.confirm(
        fixture["job_dir"], fixture["job"], project_id="p1", expected_attempt=2,
        actor_id="owner", data_dir=fixture["root"],
        publish_service_factory=lambda: publish,
        business_file_url=lambda pid, kind, identifier: f"/api/projects/{pid}/files/{kind}/{identifier}",
    )
    assert first["send"]["status"] == "unknown"
    assert len(publish.calls) == 1 and len(publish.reconcile_calls) == 0
    publish.reconcile_result = {
        "ok": True, "status": "SYNCED", "artifact_id": first["registration"]["artifact_id"],
        "external_weight_id": "weight-from-readback", "external_algo_version_id": "ev-1",
    }
    recovered = risk.confirm(
        fixture["job_dir"], fixture["job"], project_id="p1", expected_attempt=2,
        actor_id="owner", data_dir=fixture["root"],
        publish_service_factory=lambda: publish,
        business_file_url=lambda pid, kind, identifier: f"/api/projects/{pid}/files/{kind}/{identifier}",
    )
    assert recovered["confirmation"]["confirmation_id"] == first["confirmation"]["confirmation_id"]
    assert recovered["send"]["status"] == "sent"
    assert recovered["send"]["external_weight_id"] == "weight-from-readback"
    assert len(publish.calls) == 1
    assert len(publish.reconcile_calls) == 1
    assert publish.reconcile_calls[0]["confirmation_id"] == first["confirmation"]["confirmation_id"]
    assert publish.reconcile_calls[0]["artifact_id"] == first["registration"]["artifact_id"]
