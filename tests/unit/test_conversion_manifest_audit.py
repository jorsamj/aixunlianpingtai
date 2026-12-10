"""Historical conversion manifest audit and recoverable repair (CONV-P0-B)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from platform_core.conversion import (
    build_manifest,
    build_source_manifest,
    file_record,
    finalize_conversion_manifest,
    sha256_file,
    source_manifest_digest,
    verify_source_manifest_digest,
)
from platform_core.conversion_manifest_audit import (
    ARTIFACT_IDENTITY_MISMATCH,
    DEPENDENT_EVIDENCE_REVIEW_REQUIRED,
    INFERENCE_CONTRACT_MISMATCH,
    KNOWN_PRODUCER_ORDER_BUG,
    LEGACY_NO_DIGEST,
    MANIFEST_JOB_MISMATCH,
    REPAIR_PARTIAL,
    SOURCE_IDENTITY_MISMATCH,
    UNSUPPORTED_MISMATCH,
    VALID,
    VERSION_IDENTITY_MISMATCH,
    ConversionManifestAuditError,
    audit_conversion_manifests,
    repair_conversion_manifest,
)

PROJECT = "p1"
ALGORITHM = "ext_chang_lian_test"
VERSION = "d09448de1b91"
JOB_ID = "job-conv-known-bug"
LABELS = ["Fire", "Smoke"]


def _write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def _params():
    return {
        "chip": "bm1688", "precision": "fp16", "input_height": 640, "input_width": 640,
        "preprocessing": {"color_order": "RGB", "mean": [0, 0, 0], "scale": [1 / 255]},
        "csc_contract": {"input_color": "BGR", "model_color": "RGB"},
    }


def _build_job(tmp_path, *, bug=True, project=PROJECT, job_id=JOB_ID, version=VERSION,
               with_version=True):
    """A conversion job directory shaped exactly like the historical producer."""
    data_dir = tmp_path / "data"
    project_dir = data_dir / "projects" / project
    job_dir = data_dir / "projects" / project / "deployment" / "jobs" / job_id
    artifacts = job_dir / "artifacts"
    artifacts.mkdir(parents=True, exist_ok=True)
    source = job_dir / "source" / "best.pt"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(b"pt-weights-" + job_id.encode())
    onnx = artifacts / "model.onnx"
    onnx.write_bytes(b"onnx-bytes")
    bmodel = artifacts / "model.bmodel"
    bmodel.write_bytes(b"bmodel-bytes-" * 8)
    csc = artifacts / "csc_deployment_contract.json"
    csc.write_text('{"schema_version":1}', encoding="utf-8")

    params = _params()
    source_sha = sha256_file(source)
    binding = {"status": "verified", "mapping_sha256": "a" * 64, "source": "pt_names"}
    outputs = [file_record(path, relative_to=artifacts) for path in (onnx, bmodel, csc)]
    manifest = build_manifest(
        source={"sha256": source_sha, "size_bytes": source.stat().st_size,
                "file_name": "best.pt", "algorithm_id": ALGORITHM, "version_id": version,
                "label_codes": LABELS, "label_binding": binding},
        target={"kind": "sophon", "chip": "bm1688", "precision": "fp16"},
        tool={"name": "sophon", "version": "1.18.0"},
        outputs=outputs, hardware_verified=False,
        onnx={"sha256": sha256_file(onnx), "size_bytes": onnx.stat().st_size,
              "input_shapes": [[1, 3, 640, 640]], "output_names": ["out0"],
              "output_count": 1, "status": "verified"},
        parameters=params,
    )
    manifest["job_id"] = job_id
    manifest["source_manifest"] = build_source_manifest(
        source={"sha256": source_sha, "size_bytes": source.stat().st_size,
                "file_name": "best.pt", "algorithm_id": ALGORITHM, "version_id": version,
                "label_codes": LABELS, "label_binding": binding},
        export={"opset": 12, "dynamic": False, "simplify": False, "batch": 1,
                "imgsz": [640, 640], "precision": "fp16", "half": False},
        tool={"name": "sophon", "version": "1.18.0"},
        onnx={"sha256": sha256_file(onnx), "size_bytes": onnx.stat().st_size,
              "input_shapes": [[1, 3, 640, 640]], "output_names": ["out0"],
              "output_count": 1, "status": "verified"},
        outputs=outputs,
    )
    if bug:
        # Historical producer order: seal the digest, then add the contract.
        manifest["manifest_digest"] = source_manifest_digest(manifest)
        manifest["manifest_integrity"] = {
            "status": "digest_recorded", "manifest_digest": manifest["manifest_digest"],
            "schema_version": 1,
        }
    manifest["inference_contract"] = {
        "schema_version": 1,
        "model_sha256": file_record(bmodel, relative_to=artifacts)["sha256"],
        "source_model_sha256": source_sha,
        "input": dict(params["preprocessing"]),
        "input_shape": [1, 3, 640, 640],
        "output_names": ["out0"],
        "output_count": 1,
        "output_decoder": "unverified_external",
        "postprocessing": {"owner": "caller", "nms": "external", "confidence_threshold": None,
                           "nms_iou_threshold": None, "coordinates": "unverified"},
        "class_mapping": [{"class_id": 0, "code": "Fire"}, {"class_id": 1, "code": "Smoke"}],
        "class_mapping_sha256": binding["mapping_sha256"],
        "class_mapping_status": "verified_pt_and_version",
        "caller_acknowledged": False,
        "status": "requires_caller_ack",
    }
    manifest["execution_evidence"] = {
        "compiler_completed": True, "manifest_digest": manifest.get("manifest_digest", ""),
        "source_pt_label_check": "matched", "deployment_contract_status": "requires_caller_ack",
    }
    if not bug:
        finalize_conversion_manifest(manifest)
    _write(artifacts / "manifest.json", manifest)

    job = {
        "id": job_id, "project_id": project, "target": "sophon",
        "source_path": str(source),
        "source_trace": {"sha256": source_sha, "algorithm_id": ALGORITHM,
                         "version_id": version, "label_codes": LABELS, "label_binding": binding},
        "source_meta": {"algorithm_id": ALGORITHM, "version_id": version},
        "params": params, "status": "done", "validation_status": "converted_unverified",
        "finished_at": "2026-12-07T13:03:54+00:00",
        "manifest_path": str(artifacts / "manifest.json"),
        "manifest_digest": manifest.get("manifest_digest", ""),
        "manifest_integrity": dict(manifest.get("manifest_integrity") or {}),
        "execution_evidence": {"manifest_digest": manifest.get("manifest_digest", "")},
        "outputs": [{"name": row["name"], "path": str(artifacts / row["name"]),
                     "sha256": row["sha256"], "size_bytes": row["size_bytes"]}
                    for row in outputs],
    }
    _write(job_dir / "job.json", job)
    if with_version:
        # A repair may only complete when the exact version really exists, so the
        # fixture owns a legitimate algorithm version instead of a bare id.
        from platform_core.algorithms import save_algorithms

        save_algorithms(project_dir / "algorithms.json", [{
            "id": ALGORITHM, "name": "历史转换算法", "source_type": "EXTERNAL",
            "provider_type": "CHANGLIAN", "external_product_id": "1",
            "versions": [{"id": version, "version_name": "20261207210354",
                          "training_status": "SUCCEEDED", "artifact_verified": True,
                          "framework": "ultralytics"}],
            "version_operations": [],
        }])
    return data_dir, job_dir, manifest, job


def _audit(data_dir, **kwargs):
    return audit_conversion_manifests(data_dir, project_id=PROJECT, **kwargs)


def _repair(data_dir, job_id=JOB_ID, **kwargs):
    payload = {"project_id": PROJECT, "job_id": job_id,
               "operation_id": "repair-0001", "reason": "known producer order bug",
               "actor": "ops", "apply": True}
    payload.update(kwargs)
    return repair_conversion_manifest(data_dir, **payload)


def test_audit_is_read_only_and_classifies_the_known_bug(tmp_path):
    data_dir, job_dir, manifest, _job = _build_job(tmp_path)
    before = {p: p.read_bytes() for p in job_dir.rglob("*") if p.is_file()}
    result = _audit(data_dir)
    item = result["items"][0]
    assert result["read_only"] is True
    assert item["status"] == KNOWN_PRODUCER_ORDER_BUG and item["repairable"] is True
    assert item["repair_mode"] == "seal_and_reconcile"
    # The defect is reproduced: the persisted manifest never matched its digest.
    assert verify_source_manifest_digest(manifest)["valid"] is False
    assert item["original_digest"] == manifest["manifest_digest"]
    # Removing exactly the late field reproduces the recorded digest byte for byte.
    assert item["legacy_digest"] == item["original_digest"]
    assert item["time_evidence"] == "trusted"
    after = {p: p.read_bytes() for p in job_dir.rglob("*") if p.is_file()}
    assert after == before, "audit must never write"


def test_repair_dry_run_never_writes(tmp_path):
    data_dir, job_dir, _manifest, _job = _build_job(tmp_path)
    before = sorted(p.name for p in job_dir.rglob("*"))
    plan = _repair(data_dir, apply=False)
    assert plan["applied"] is False and plan["allowed"] is True
    assert sorted(p.name for p in job_dir.rglob("*")) == before


def test_repair_reseals_identity_and_preserves_every_fact(tmp_path):
    data_dir, job_dir, manifest, job = _build_job(tmp_path)
    original_time = manifest.get("completed_at") or job["finished_at"]
    bmodel = job_dir / "artifacts" / "model.bmodel"
    onnx = job_dir / "artifacts" / "model.onnx"
    bmodel_sha, onnx_sha = sha256_file(bmodel), sha256_file(onnx)
    result = _repair(data_dir, expected_digest=manifest["manifest_digest"])
    assert result["applied"] is True, result
    assert result["repair"]["stage"] == "REPAIR_COMPLETE"
    repaired = json.loads((job_dir / "artifacts" / "manifest.json").read_text(encoding="utf-8"))
    assert verify_source_manifest_digest(repaired)["valid"] is True
    assert repaired["manifest_digest"] != manifest["manifest_digest"]
    assert repaired["inference_contract"] == manifest["inference_contract"]
    assert repaired["execution_evidence"]["manifest_digest"] == repaired["manifest_digest"]
    # Real product identity is untouched: same bytes, same time, same hardware state.
    assert sha256_file(bmodel) == bmodel_sha and sha256_file(onnx) == onnx_sha
    assert (repaired.get("completed_at") or job["finished_at"]) == original_time
    assert repaired["hardware_verified"] is False
    assert repaired["status"] == manifest["status"]
    updated_job = json.loads((job_dir / "job.json").read_text(encoding="utf-8"))
    assert updated_job["manifest_digest"] == repaired["manifest_digest"]
    assert updated_job["manifest_integrity"]["status"] == "digest_recorded"
    assert updated_job["manifest_repair"]["repair_id"] == "repair-0001"
    assert updated_job["finished_at"] == job["finished_at"]
    backup = job_dir / "manifest-repair" / "repair-0001" / "backup" / "manifest.json"
    assert json.loads(backup.read_text(encoding="utf-8")) == manifest
    record = json.loads((job_dir / "manifest-repair" / "repair-0001" / "repair.json").read_text(encoding="utf-8"))
    assert record["producer_bug_code"] == KNOWN_PRODUCER_ORDER_BUG
    # The repair's own registration is not blocked by the delivery guard.
    assert record["artifact_registration"]["status"] == "registered"
    assert record["artifact_registration"]["artifacts_registered"] >= 1
    assert record["registered_deliverable_ids"]
    assert record["actor"] == "ops" and record["repair_reason"]
    assert [row["stage"] for row in record["stage_history"]][:6] == [
        "PRECHECKED", "BACKUP_COMPLETE", "MANIFEST_WRITE_PENDING",
        "MANIFEST_UPDATED", "JOB_UPDATED", "ARTIFACT_RECONCILED"]
    assert _audit(data_dir)["items"][0]["status"] == VALID


def test_repair_is_idempotent_for_the_same_repair_id(tmp_path):
    data_dir, job_dir, manifest, _job = _build_job(tmp_path)
    first = _repair(data_dir, expected_digest=manifest["manifest_digest"])
    assert first["applied"] is True
    sealed = (job_dir / "artifacts" / "manifest.json").read_bytes()
    second = _repair(data_dir, expected_digest=manifest["manifest_digest"])
    assert second["applied"] is False and second.get("reused") is True
    assert (job_dir / "artifacts" / "manifest.json").read_bytes() == sealed


def test_repair_stops_after_manifest_write_and_resumes_cleanly(tmp_path, monkeypatch):
    """Fault injection: the process dies between manifest and job.json writes."""
    data_dir, job_dir, manifest, job = _build_job(tmp_path)
    from platform_core import conversion_manifest_audit as module

    real_write = module._write_json

    def failing_write(path, value):
        if path.name == "job.json" and path.parent == job_dir:
            raise OSError("injected crash after manifest write")
        return real_write(path, value)

    monkeypatch.setattr(module, "_write_json", failing_write)
    with pytest.raises(OSError):
        _repair(data_dir, expected_digest=manifest["manifest_digest"])
    monkeypatch.setattr(module, "_write_json", real_write)
    # The half-finished state is never reported as a complete repair or as valid.
    partial = _audit(data_dir)["items"][0]
    assert partial["status"] == REPAIR_PARTIAL
    assert partial["repairable"] is True
    stale_job = json.loads((job_dir / "job.json").read_text(encoding="utf-8"))
    assert stale_job["manifest_digest"] == job["manifest_digest"]
    resumed = _repair(data_dir, expected_digest=manifest["manifest_digest"])
    assert resumed["applied"] is True
    final = json.loads((job_dir / "job.json").read_text(encoding="utf-8"))
    sealed = json.loads((job_dir / "artifacts" / "manifest.json").read_text(encoding="utf-8"))
    assert final["manifest_digest"] == sealed["manifest_digest"]
    assert _audit(data_dir)["items"][0]["status"] == VALID


def test_unknown_digest_mismatch_is_refused(tmp_path):
    data_dir, job_dir, _manifest, _job = _build_job(tmp_path)
    manifest = json.loads((job_dir / "artifacts" / "manifest.json").read_text(encoding="utf-8"))
    manifest["parameters"]["extra_immutable_note"] = "tampered after sealing"
    _write(job_dir / "artifacts" / "manifest.json", manifest)
    item = _audit(data_dir)["items"][0]
    assert item["status"] == UNSUPPORTED_MISMATCH and item["repairable"] is False
    with pytest.raises(ConversionManifestAuditError) as error:
        _repair(data_dir)
    assert error.value.code == "REPAIR_REFUSED"


@pytest.mark.parametrize("name", ["model.bmodel", "model.onnx", "csc_deployment_contract.json"])
def test_changed_artifact_bytes_block_repair(tmp_path, name):
    data_dir, job_dir, manifest, _job = _build_job(tmp_path)
    (job_dir / "artifacts" / name).write_bytes(b"different content")
    item = _audit(data_dir)["items"][0]
    assert item["status"] == ARTIFACT_IDENTITY_MISMATCH and item["repairable"] is False
    with pytest.raises(ConversionManifestAuditError):
        _repair(data_dir, expected_digest=manifest["manifest_digest"])


def test_changed_source_model_blocks_repair(tmp_path):
    data_dir, job_dir, manifest, job = _build_job(tmp_path)
    (job_dir / "source" / "best.pt").write_bytes(b"a different checkpoint")
    item = _audit(data_dir)["items"][0]
    assert item["status"] == SOURCE_IDENTITY_MISMATCH and item["repairable"] is False
    with pytest.raises(ConversionManifestAuditError):
        _repair(data_dir, expected_digest=manifest["manifest_digest"])


def test_rebuilt_contract_mismatch_blocks_repair(tmp_path):
    data_dir, job_dir, manifest, _job = _build_job(tmp_path)
    tampered = json.loads((job_dir / "artifacts" / "manifest.json").read_text(encoding="utf-8"))
    tampered["inference_contract"]["class_mapping"] = [
        {"class_id": 0, "code": "Smoke"}, {"class_id": 1, "code": "Fire"}]
    _write(job_dir / "artifacts" / "manifest.json", tampered)
    item = _audit(data_dir)["items"][0]
    assert item["status"] == INFERENCE_CONTRACT_MISMATCH and item["repairable"] is False


def test_manifest_and_job_identity_must_agree(tmp_path):
    data_dir, job_dir, manifest, job = _build_job(tmp_path)
    job["manifest_digest"] = "f" * 64
    _write(job_dir / "job.json", job)
    item = _audit(data_dir)["items"][0]
    assert item["status"] == MANIFEST_JOB_MISMATCH and item["repairable"] is False


def test_manifest_and_job_version_must_agree(tmp_path):
    data_dir, job_dir, _manifest, job = _build_job(tmp_path)
    job["source_trace"]["version_id"] = "another-version"
    _write(job_dir / "job.json", job)
    item = _audit(data_dir)["items"][0]
    assert item["status"] == VERSION_IDENTITY_MISMATCH and item["repairable"] is False


def test_numeric_or_hardware_evidence_requires_review(tmp_path):
    data_dir, job_dir, manifest, job = _build_job(tmp_path)
    job["numeric_validation"] = {"verification_id": "v-1", "status": "consistent"}
    _write(job_dir / "job.json", job)
    item = _audit(data_dir)["items"][0]
    assert item["status"] == DEPENDENT_EVIDENCE_REVIEW_REQUIRED and item["repairable"] is False
    with pytest.raises(ConversionManifestAuditError):
        _repair(data_dir, expected_digest=manifest["manifest_digest"])


def test_legacy_manifest_without_digest_is_not_repaired(tmp_path):
    data_dir, job_dir, _manifest, job = _build_job(tmp_path)
    manifest = json.loads((job_dir / "artifacts" / "manifest.json").read_text(encoding="utf-8"))
    manifest.pop("manifest_digest", None)
    manifest.pop("manifest_integrity", None)
    _write(job_dir / "artifacts" / "manifest.json", manifest)
    job["manifest_digest"] = ""
    job["manifest_integrity"] = {}
    _write(job_dir / "job.json", job)
    item = _audit(data_dir)["items"][0]
    assert item["status"] == LEGACY_NO_DIGEST and item["repairable"] is False


def test_expected_digest_mismatch_aborts_before_writing(tmp_path):
    data_dir, job_dir, _manifest, _job = _build_job(tmp_path)
    sealed = (job_dir / "artifacts" / "manifest.json").read_bytes()
    with pytest.raises(ConversionManifestAuditError) as error:
        _repair(data_dir, expected_digest="0" * 64)
    assert error.value.code == "REPAIR_DIGEST_CHANGED"
    assert (job_dir / "artifacts" / "manifest.json").read_bytes() == sealed


def test_cross_project_scope_never_reaches_another_project(tmp_path):
    data_dir, _job_dir, _manifest, _job = _build_job(tmp_path)
    _build_job(tmp_path, bug=True, project="p2", job_id="job-other")
    result = audit_conversion_manifests(data_dir, project_id=PROJECT)
    assert [item["job_id"] for item in result["items"]] == [JOB_ID]
    with pytest.raises(ConversionManifestAuditError) as error:
        repair_conversion_manifest(
            data_dir, project_id="p3", job_id="job-other", operation_id="repair-x",
            reason="scope probe", actor="scope-probe", apply=False)
    assert error.value.code == "REPAIR_JOB_NOT_FOUND"


def test_audit_limit_is_bounded(tmp_path):
    data_dir, _job_dir, _manifest, _job = _build_job(tmp_path)
    for index in range(3):
        _build_job(tmp_path, bug=True, job_id=f"job-extra-{index}")
    result = audit_conversion_manifests(data_dir, project_id=PROJECT, limit=2)
    assert len(result["items"]) == 2


def test_repaired_manifest_restores_delivery_identity_and_trusted_time(tmp_path):
    """The formal artifact reader refuses the buggy manifest and accepts it after repair."""
    from platform_core.model_artifacts import ModelArtifactService
    from platform_core.secrets import MemorySecretStore, SecretCredentialStore
    from platform_core.storage.source_repository import StorageSourceRepository

    data_dir, job_dir, manifest, _job = _build_job(tmp_path)
    service = ModelArtifactService(
        data_dir=data_dir,
        project_dir=lambda pid: data_dir / "projects" / pid,
        algorithms_file=lambda pid: data_dir / "projects" / pid / "algorithms.json",
        storage_sources_factory=lambda: StorageSourceRepository(
            data_dir / "storage" / "storage_sources.sqlite3"),
        storage_credentials_factory=lambda: SecretCredentialStore(MemorySecretStore()),
    )
    algorithm, version = {"id": ALGORITHM}, {"id": VERSION, "name": "20261207210354"}

    def sophon_row():
        rows = service.discover_version_artifacts(PROJECT, algorithm, version)
        return next(row for row in rows if row["target"] == "sophon")

    before = sophon_row()["metadata"]
    assert before["manifest_integrity_status"] == "digest_mismatch"
    assert before["conversion_identity_verified"] is False
    # Only a verified manifest may certify the conversion completion itself.
    assert before.get("completion_evidence_source") != "bound_conversion_manifest"

    assert _repair(data_dir, expected_digest=manifest["manifest_digest"])["applied"] is True

    after = sophon_row()["metadata"]
    repaired = json.loads((job_dir / "artifacts" / "manifest.json").read_text(encoding="utf-8"))
    assert after["manifest_integrity_status"] == "digest_verified"
    assert after["conversion_identity_verified"] is True
    assert after["manifest_digest"] == repaired["manifest_digest"]
    assert after["completion_evidence_source"] == "bound_conversion_manifest"
    assert after["finished_at"] == repaired["created_at"]
    # The repair never upgrades hardware truth or invents numeric evidence.
    assert after["numeric_status"] in {"", "unavailable", "unknown", None} or \
        after.get("numeric_validation_binding_status") in {None, "unavailable"}
    assert repaired["hardware_verified"] is False


def test_resume_after_job_updated_when_artifact_stage_failed(tmp_path, monkeypatch):
    """The reported defect: a failure after JOB_UPDATED must be resumable.

    The manifest and job.json are already durable at that point, so the retry
    must continue at the artifact stage instead of being refused because the
    manifest now looks valid.
    """
    from platform_core import model_artifacts as artifacts_module

    data_dir, job_dir, manifest, _job = _build_job(tmp_path)
    bmodel = next(row for row in manifest["outputs"] if row["name"].endswith(".bmodel"))
    calls = []

    def flaky_registration(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            raise RuntimeError("artifact store unavailable")
        return {"status": "registered", "artifacts_registered": 1,
                "artifact_ids": ["art-bmodel"], "reason": "", "error_code": "",
                "artifacts": [{"artifact_id": "art-bmodel", "target": "sophon",
                               "file_name": bmodel["name"], "sha256": bmodel["sha256"],
                               "size_bytes": bmodel["size_bytes"],
                               "storage_status": "", "conversion_job_id": JOB_ID}]}

    monkeypatch.setattr(artifacts_module, "refresh_conversion_artifact_registration",
                        flaky_registration)
    with pytest.raises(ConversionManifestAuditError) as error:
        _repair(data_dir, expected_digest=manifest["manifest_digest"])
    assert error.value.code == "REPAIR_ARTIFACT_RECONCILE_FAILED"
    record = json.loads((job_dir / "manifest-repair" / "repair-0001" / "repair.json").read_text(encoding="utf-8"))
    assert record["stage"] == "JOB_UPDATED"
    assert record["repaired_manifest_digest"] and record["original_manifest_digest"] == manifest["manifest_digest"]
    # The manifest write is durable; only the artifact stage is missing.
    assert (job_dir / "artifacts" / "manifest.json").is_file()
    resumed = _repair(data_dir, expected_digest=manifest["manifest_digest"])
    assert resumed["applied"] is True
    assert resumed["repair"]["stage"] == "REPAIR_COMPLETE"
    assert resumed["repair"]["artifact_registration"]["status"] == "registered"
    assert len(calls) == 2
    sealed_digest = json.loads((job_dir / "artifacts" / "manifest.json").read_text(encoding="utf-8"))["manifest_digest"]
    assert resumed["repair"]["repaired_manifest_digest"] == sealed_digest
    assert _audit(data_dir)["items"][0]["status"] == VALID


def test_resume_after_the_final_stage_was_written(tmp_path, monkeypatch):
    """A crash between ARTIFACT_RECONCILED and REPAIR_COMPLETE is recoverable."""
    data_dir, job_dir, manifest, _job = _build_job(tmp_path)
    from platform_core import conversion_manifest_audit as module

    real = module._record_stage

    def stop_before_complete(job_dir_arg, record, stage, **extra):
        if stage == "REPAIR_COMPLETE":
            raise OSError("injected crash before completing")
        return real(job_dir_arg, record, stage, **extra)

    monkeypatch.setattr(module, "_record_stage", stop_before_complete)
    with pytest.raises(OSError):
        _repair(data_dir, expected_digest=manifest["manifest_digest"])
    monkeypatch.setattr(module, "_record_stage", real)
    record = json.loads((job_dir / "manifest-repair" / "repair-0001" / "repair.json").read_text(encoding="utf-8"))
    assert record["stage"] == "ARTIFACT_RECONCILED"
    resumed = _repair(data_dir, expected_digest=manifest["manifest_digest"])
    assert resumed["applied"] is True and resumed["repair"]["stage"] == "REPAIR_COMPLETE"


def test_unknown_stale_job_digest_requires_review(tmp_path):
    """A stale job pointer without a matching repair record is never repaired."""
    data_dir, job_dir, _manifest, job = _build_job(tmp_path, bug=False)
    job["manifest_digest"] = "a" * 64
    _write(job_dir / "job.json", job)
    item = _audit(data_dir)["items"][0]
    assert item["status"] == MANIFEST_JOB_MISMATCH
    assert item["repairable"] is False
    with pytest.raises(ConversionManifestAuditError) as error:
        _repair(data_dir, expected_digest=job["manifest_digest"])
    assert error.value.code == "REPAIR_REFUSED"


def test_forged_repair_record_does_not_authorise_a_stale_job_pointer(tmp_path):
    data_dir, job_dir, manifest, job = _build_job(tmp_path, bug=False)
    job["manifest_digest"] = "b" * 64
    _write(job_dir / "job.json", job)
    forged = {
        "repair_id": "forged-1", "stage": "JOB_UPDATED", "job_id": JOB_ID,
        "project_id": PROJECT, "producer_bug_code": KNOWN_PRODUCER_ORDER_BUG,
        "original_manifest_digest": "b" * 64,
        # Claims a different new digest than the manifest really carries.
        "repaired_manifest_digest": "c" * 64,
    }
    _write(job_dir / "manifest-repair" / "forged-1" / "repair.json", forged)
    item = _audit(data_dir)["items"][0]
    assert item["status"] == MANIFEST_JOB_MISMATCH and item["repairable"] is False
    with pytest.raises(ConversionManifestAuditError):
        _repair(data_dir, operation_id="forged-1", expected_digest="b" * 64)


def test_repair_record_of_another_job_is_refused(tmp_path):
    data_dir, job_dir, manifest, _job = _build_job(tmp_path)
    _repair(data_dir, expected_digest=manifest["manifest_digest"])
    record_dir = job_dir / "manifest-repair" / "repair-0001"
    other_data, other_dir, other_manifest, _other = _build_job(
        tmp_path, bug=True, job_id="job-other")
    copied = json.loads((record_dir / "repair.json").read_text(encoding="utf-8"))
    copied["stage"] = "JOB_UPDATED"
    _write(other_dir / "manifest-repair" / "repair-0001" / "repair.json", copied)
    with pytest.raises(ConversionManifestAuditError) as error:
        repair_conversion_manifest(
            other_data, project_id=PROJECT, job_id="job-other", operation_id="repair-0001",
            reason="cross job probe", actor="ops", apply=True)
    assert error.value.code in {"REPAIR_RECORD_MISMATCH", "REPAIR_EVIDENCE_INVALID"}
    # The foreign record is evidence, never a licence to touch this job.
    assert json.loads((other_dir / "artifacts" / "manifest.json").read_text(encoding="utf-8")) \
        ["manifest_digest"] == other_manifest["manifest_digest"]


def test_numeric_receipt_of_the_job_blocks_repair(tmp_path):
    data_dir, job_dir, manifest, _job = _build_job(tmp_path)
    receipts = job_dir.parent.parent / "numeric-validations" / "nv_0001"
    receipts.mkdir(parents=True)
    (receipts / "request.json").write_text(
        json.dumps({"id": "nv_0001", "conversion_job_id": JOB_ID}), encoding="utf-8")
    item = _audit(data_dir)["items"][0]
    assert item["status"] == DEPENDENT_EVIDENCE_REVIEW_REQUIRED
    assert any("数值验证回执" in reason for reason in item["reasons"])
    with pytest.raises(ConversionManifestAuditError):
        _repair(data_dir, expected_digest=manifest["manifest_digest"])


def test_archived_artifact_of_the_job_blocks_repair(tmp_path):
    import sqlite3

    from platform_core.model_artifacts import ModelArtifactRepository

    data_dir, job_dir, manifest, _manifest_job = _build_job(tmp_path)
    repository = ModelArtifactRepository(data_dir)  # creates the canonical schema
    with sqlite3.connect(repository.db_path) as database:
        database.execute(
            "INSERT INTO model_artifacts (artifact_id, project_id, algorithm_id, version_id,"
            " artifact_kind, target, conversion_job_id, file_name, source_path, sha256,"
            " size_bytes, storage_status, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            ("art-1", PROJECT, ALGORITHM, VERSION, "conversion", "sophon", JOB_ID,
             "model.bmodel", str(job_dir / "artifacts" / "model.bmodel"), "d" * 64, 12,
             "UPLOADED", "2026-12-07T13:03:54+00:00", "2026-12-07T13:03:54+00:00"))
    item = _audit(data_dir)["items"][0]
    assert item["status"] == DEPENDENT_EVIDENCE_REVIEW_REQUIRED
    assert any("已归档" in reason for reason in item["reasons"])
    with pytest.raises(ConversionManifestAuditError):
        _repair(data_dir, expected_digest=manifest["manifest_digest"])


@pytest.mark.parametrize("registration", [
    {"status": "no_matching_artifacts", "artifacts_registered": 0, "artifact_ids": [],
     "reason": "当前转换任务没有可登记的正式产物"},
    {"status": "version_missing", "artifacts_registered": 0, "artifact_ids": [],
     "reason": "目标算法版本不存在，未登记任何产物"},
    {"status": "version_retired", "artifacts_registered": 0, "artifact_ids": [],
     "reason": "目标版本处于退休或删除中，禁止重新登记产物"},
    {"status": "not_bound", "artifacts_registered": 0, "artifact_ids": [],
     "reason": "转换任务未绑定正式算法版本"},
    {"status": "failed", "artifacts_registered": 0, "artifact_ids": [],
     "error_code": "PlatformError", "reason": "登记投影不可用"},
    {"status": "something_new", "artifacts_registered": 0, "artifact_ids": [], "reason": ""},
])
def test_repair_never_completes_without_a_registered_deliverable(tmp_path, monkeypatch,
                                                                registration):
    """P0-FINAL-01: only a real deliverable registration may finish a repair."""
    from platform_core import model_artifacts as artifacts_module

    data_dir, job_dir, manifest, job = _build_job(tmp_path)
    original_time = job["finished_at"]
    bmodel = next(row for row in manifest["outputs"] if row["name"].endswith(".bmodel"))
    monkeypatch.setattr(artifacts_module, "refresh_conversion_artifact_registration",
                        lambda **kwargs: dict(registration))
    with pytest.raises(ConversionManifestAuditError) as error:
        _repair(data_dir, expected_digest=manifest["manifest_digest"])
    assert error.value.code == "REPAIR_ARTIFACT_REGISTRATION_INCOMPLETE"
    record = json.loads((job_dir / "manifest-repair" / "repair-0001" / "repair.json").read_text(encoding="utf-8"))
    assert record["stage"] == "JOB_UPDATED"
    assert "ARTIFACT_RECONCILED" not in [row["stage"] for row in record["stage_history"]]
    # The already sealed manifest is not re-sealed and the history time is intact.
    sealed = json.loads((job_dir / "artifacts" / "manifest.json").read_text(encoding="utf-8"))
    assert verify_source_manifest_digest(sealed)["valid"] is True
    assert record["repaired_manifest_digest"] == sealed["manifest_digest"]
    updated_job = json.loads((job_dir / "job.json").read_text(encoding="utf-8"))
    assert updated_job["finished_at"] == original_time
    assert updated_job["manifest_repair"]["stage"] == "JOB_UPDATED"
    # The page/reader still sees an unfinished repair, never a deliverable one.
    assert _audit(data_dir)["items"][0]["status"] == REPAIR_PARTIAL
    monkeypatch.undo()
    resumed = _repair(data_dir, expected_digest=manifest["manifest_digest"])
    assert resumed["applied"] is True
    assert resumed["repair"]["artifact_registration"]["status"] == "registered"
    sealed_after = json.loads((job_dir / "artifacts" / "manifest.json").read_text(encoding="utf-8"))
    assert sealed_after["manifest_digest"] == sealed["manifest_digest"]
    assert sealed_after["completed_at"] if "completed_at" in sealed_after else True


def test_registered_without_the_required_deliverable_is_not_enough(tmp_path, monkeypatch):
    """One unrelated ONNX artifact must not prove the BMODEL was registered."""
    from platform_core import model_artifacts as artifacts_module

    data_dir, job_dir, manifest, _job = _build_job(tmp_path)
    monkeypatch.setattr(
        artifacts_module, "refresh_conversion_artifact_registration",
        lambda **kwargs: {"status": "registered", "artifacts_registered": 1,
                          "artifact_ids": ["art-onnx"], "reason": "", "error_code": "",
                          "artifacts": [{"artifact_id": "art-onnx", "target": "onnx",
                                         "file_name": "model.onnx", "sha256": "e" * 64,
                                         "size_bytes": 10, "storage_status": "",
                                         "conversion_job_id": JOB_ID}]})
    with pytest.raises(ConversionManifestAuditError) as error:
        _repair(data_dir, expected_digest=manifest["manifest_digest"])
    assert error.value.code == "REPAIR_ARTIFACT_REGISTRATION_INCOMPLETE"
    assert "bmodel" in error.value.detail or ".bmodel" in error.value.detail


def test_a_retired_version_is_never_reactivated_by_repair(tmp_path):
    from platform_core.algorithms import list_algorithms, save_algorithms

    data_dir, job_dir, manifest, _job = _build_job(tmp_path)
    algorithms_path = data_dir / "projects" / PROJECT / "algorithms.json"
    algorithms = list_algorithms(algorithms_path)
    algorithms[0]["versions"][0]["retired"] = True
    save_algorithms(algorithms_path, algorithms)
    with pytest.raises(ConversionManifestAuditError) as error:
        _repair(data_dir, expected_digest=manifest["manifest_digest"])
    assert error.value.code == "REPAIR_ARTIFACT_REGISTRATION_INCOMPLETE"
    assert "退休" in error.value.detail
    sealed = json.loads((job_dir / "artifacts" / "manifest.json").read_text(encoding="utf-8"))
    assert verify_source_manifest_digest(sealed)["valid"] is True
    assert _audit(data_dir)["items"][0]["status"] == REPAIR_PARTIAL


def test_an_incomplete_backup_blocks_the_manifest_write(tmp_path, monkeypatch):
    """Window A: the job backup never landed, so the identity must not move."""
    from platform_core import conversion_manifest_audit as module

    data_dir, job_dir, manifest, _job = _build_job(tmp_path)
    real_backup = module._backup

    def manifest_only_backup(job_dir_arg, record, manifest_path, manifest_value):
        result = real_backup(job_dir_arg, record, manifest_path, manifest_value)
        (module.repair_root(job_dir_arg, str(record["repair_id"])) / "backup" / "job.json").unlink()
        return result

    monkeypatch.setattr(module, "_backup", manifest_only_backup)
    with pytest.raises(ConversionManifestAuditError) as error:
        _repair(data_dir, expected_digest=manifest["manifest_digest"])
    assert error.value.code in {"REPAIR_BACKUP_INCONSISTENT", "REPAIR_BACKUP_INCOMPLETE"}
    current = json.loads((job_dir / "artifacts" / "manifest.json").read_text(encoding="utf-8"))
    assert current["manifest_digest"] == manifest["manifest_digest"], "manifest must not be written"


def test_write_intent_is_persisted_before_the_manifest_is_replaced(tmp_path, monkeypatch):
    """Window B: the intent is durable while the manifest is still unsealed."""
    from platform_core import conversion_manifest_audit as module

    data_dir, job_dir, manifest, _job = _build_job(tmp_path)
    real_write = module._write_json

    def fail_on_manifest(path, value):
        target = Path(str(path))
        if target.name == "manifest.json" and target.parent.name == "artifacts":
            raise OSError("injected crash before manifest replacement")
        return real_write(path, value)

    monkeypatch.setattr(module, "_write_json", fail_on_manifest)
    with pytest.raises(OSError):
        _repair(data_dir, expected_digest=manifest["manifest_digest"])
    record = json.loads((job_dir / "manifest-repair" / "repair-0001" / "repair.json").read_text(encoding="utf-8"))
    assert record["stage"] == "MANIFEST_WRITE_PENDING"
    assert record["expected_manifest_digest"]
    current = json.loads((job_dir / "artifacts" / "manifest.json").read_text(encoding="utf-8"))
    assert current["manifest_digest"] == manifest["manifest_digest"], "historic manifest untouched"
    monkeypatch.setattr(module, "_write_json", real_write)
    resumed = _repair(data_dir, expected_digest=manifest["manifest_digest"])
    assert resumed["applied"] is True
    assert resumed["repair"]["repaired_manifest_digest"] == record["expected_manifest_digest"]


def test_manifest_replaced_but_stage_receipt_missing_is_recoverable(tmp_path, monkeypatch):
    """Window C: the exact reported gap — write landed, MANIFEST_UPDATED did not."""
    from platform_core import conversion_manifest_audit as module

    data_dir, job_dir, manifest, _job = _build_job(tmp_path)
    real_stage = module._record_stage

    def stop_after_write(job_dir_arg, record, stage, **extra):
        if stage == "MANIFEST_UPDATED":
            raise OSError("injected crash after manifest replacement")
        return real_stage(job_dir_arg, record, stage, **extra)

    monkeypatch.setattr(module, "_record_stage", stop_after_write)
    with pytest.raises(OSError):
        _repair(data_dir, expected_digest=manifest["manifest_digest"])
    record = json.loads((job_dir / "manifest-repair" / "repair-0001" / "repair.json").read_text(encoding="utf-8"))
    assert record["stage"] == "MANIFEST_WRITE_PENDING"
    intent = record["expected_manifest_digest"]
    sealed = json.loads((job_dir / "artifacts" / "manifest.json").read_text(encoding="utf-8"))
    assert sealed["manifest_digest"] == intent, "the write really landed"
    assert verify_source_manifest_digest(sealed)["valid"] is True
    assert _audit(data_dir)["items"][0]["status"] == REPAIR_PARTIAL
    monkeypatch.setattr(module, "_record_stage", real_stage)
    resumed = _repair(data_dir, expected_digest=manifest["manifest_digest"])
    assert resumed["applied"] is True
    after = json.loads((job_dir / "artifacts" / "manifest.json").read_text(encoding="utf-8"))
    assert after["manifest_digest"] == intent, "recovery must not re-derive a different digest"


def test_job_replaced_but_stage_missing_is_recoverable(tmp_path, monkeypatch):
    """Window D: job.json already points at the new digest, stage did not advance."""
    from platform_core import conversion_manifest_audit as module

    data_dir, job_dir, manifest, _job = _build_job(tmp_path)
    real_stage = module._record_stage

    def stop_before_job_stage(job_dir_arg, record, stage, **extra):
        if stage == "JOB_UPDATED":
            raise OSError("injected crash after job.json replacement")
        return real_stage(job_dir_arg, record, stage, **extra)

    monkeypatch.setattr(module, "_record_stage", stop_before_job_stage)
    with pytest.raises(OSError):
        _repair(data_dir, expected_digest=manifest["manifest_digest"])
    record = json.loads((job_dir / "manifest-repair" / "repair-0001" / "repair.json").read_text(encoding="utf-8"))
    assert record["stage"] == "MANIFEST_UPDATED"
    job_after = json.loads((job_dir / "job.json").read_text(encoding="utf-8"))
    sealed = json.loads((job_dir / "artifacts" / "manifest.json").read_text(encoding="utf-8"))
    assert job_after["manifest_digest"] == sealed["manifest_digest"]
    monkeypatch.setattr(module, "_record_stage", real_stage)
    resumed = _repair(data_dir, expected_digest=manifest["manifest_digest"])
    assert resumed["applied"] is True


def test_a_second_operation_id_cannot_touch_a_repaired_job(tmp_path):
    data_dir, job_dir, manifest, _job = _build_job(tmp_path)
    assert _repair(data_dir, expected_digest=manifest["manifest_digest"])["applied"] is True
    sealed = (job_dir / "artifacts" / "manifest.json").read_bytes()
    with pytest.raises(ConversionManifestAuditError) as error:
        _repair(data_dir, operation_id="repair-0002",
                expected_digest=json.loads(sealed)["manifest_digest"])
    assert error.value.code == "REPAIR_REFUSED"
    assert (job_dir / "artifacts" / "manifest.json").read_bytes() == sealed


def test_an_unfinished_repair_is_not_a_delivery_candidate(tmp_path, monkeypatch):
    """P0-FINAL-03: partial repair must not read as a verified artifact."""
    from platform_core import model_artifacts as artifacts_module
    from platform_core.secrets import MemorySecretStore, SecretCredentialStore
    from platform_core.storage.source_repository import StorageSourceRepository

    data_dir, job_dir, manifest, _job = _build_job(tmp_path)
    monkeypatch.setattr(
        artifacts_module, "refresh_conversion_artifact_registration",
        lambda **kwargs: {"status": "no_matching_artifacts", "artifacts_registered": 0,
                          "artifact_ids": [], "reason": "当前转换任务没有可登记的正式产物"})
    with pytest.raises(ConversionManifestAuditError):
        _repair(data_dir, expected_digest=manifest["manifest_digest"])

    service = artifacts_module.ModelArtifactService(
        data_dir=data_dir,
        project_dir=lambda pid: data_dir / "projects" / pid,
        algorithms_file=lambda pid: data_dir / "projects" / pid / "algorithms.json",
        storage_sources_factory=lambda: StorageSourceRepository(
            data_dir / "storage" / "storage_sources.sqlite3"),
        storage_credentials_factory=lambda: SecretCredentialStore(MemorySecretStore()))
    algorithm, version = {"id": ALGORITHM}, {"id": VERSION, "name": "20261207210354"}
    rows = service.discover_version_artifacts(PROJECT, algorithm, version)
    row = next(row for row in rows if row["target"] == "sophon")
    assert row["metadata"]["manifest_integrity_status"] == "repair_incomplete"
    assert row["metadata"]["conversion_identity_verified"] is False
    assert row["metadata"]["manifest_repair_stage"] == "JOB_UPDATED"

    monkeypatch.undo()
    assert _repair(data_dir, expected_digest=manifest["manifest_digest"])["applied"] is True
    rows = service.discover_version_artifacts(PROJECT, algorithm, version)
    row = next(row for row in rows if row["target"] == "sophon")
    assert row["metadata"]["manifest_integrity_status"] == "digest_verified"
    assert row["metadata"]["conversion_identity_verified"] is True


def test_a_completed_repair_replay_compensates_a_missing_job_projection(tmp_path, monkeypatch):
    """Boundary 2: crash between REPAIR_COMPLETE and its job projection.

    The record is complete, so the replay must not redo the repair; it must
    restore the derived projection and stay idempotent afterwards.
    """
    from platform_core import conversion_manifest_audit as module

    data_dir, job_dir, manifest, _job = _build_job(tmp_path)
    real_sync = module._sync_job_repair_stage

    def crash_on_complete(job_dir_arg, operation_id, stage):
        if stage == "REPAIR_COMPLETE":
            raise OSError("injected crash before the completed stage was projected")
        return real_sync(job_dir_arg, operation_id, stage)

    monkeypatch.setattr(module, "_sync_job_repair_stage", crash_on_complete)
    with pytest.raises(OSError):
        _repair(data_dir, expected_digest=manifest["manifest_digest"])
    record = json.loads((job_dir / "manifest-repair" / "repair-0001" / "repair.json").read_text(encoding="utf-8"))
    assert record["stage"] == "REPAIR_COMPLETE"
    stale_job = json.loads((job_dir / "job.json").read_text(encoding="utf-8"))
    assert stale_job["manifest_repair"]["stage"] == "ARTIFACT_RECONCILED"
    # The durable record alone already blocks delivery during that window.
    from platform_core.model_artifacts import _open_repair_evidence

    evidence = _open_repair_evidence(stale_job, job_dir)
    assert evidence["stage"] == "ARTIFACT_RECONCILED"

    monkeypatch.setattr(module, "_sync_job_repair_stage", real_sync)
    planned = _repair(data_dir, expected_digest=manifest["manifest_digest"], apply=False)
    assert planned["compensation_required"] is True
    assert json.loads((job_dir / "job.json").read_text(encoding="utf-8"))["manifest_repair"]["stage"] \
        == "ARTIFACT_RECONCILED", "a dry run must not write"

    compensated = _repair(data_dir, expected_digest=manifest["manifest_digest"])
    assert compensated["compensated"] is True
    assert compensated["repair"]["stage"] == "REPAIR_COMPLETE"
    assert compensated["repair"]["compensations"]
    repaired_job = json.loads((job_dir / "job.json").read_text(encoding="utf-8"))
    assert repaired_job["manifest_repair"]["stage"] == "REPAIR_COMPLETE"
    assert repaired_job["manifest_digest"] == record["repaired_manifest_digest"]
    assert _audit(data_dir)["items"][0]["status"] == VALID

    # A fully consistent replay performs no write at all.
    job_bytes = (job_dir / "job.json").read_bytes()
    record_bytes = (job_dir / "manifest-repair" / "repair-0001" / "repair.json").read_bytes()
    replay = _repair(data_dir, expected_digest=manifest["manifest_digest"])
    assert replay["reused"] is True and replay.get("compensated") is not True
    assert (job_dir / "job.json").read_bytes() == job_bytes
    assert (job_dir / "manifest-repair" / "repair-0001" / "repair.json").read_bytes() == record_bytes


def test_a_pending_manifest_write_blocks_delivery_before_the_job_projection(tmp_path, monkeypatch):
    """Boundary 1: the durable record must block delivery on its own.

    In the window between the manifest replacement and the job.json projection
    the manifest already looks sealed, so only the persisted repair record can
    keep this job undeliverable.
    """
    from platform_core import conversion_manifest_audit as module
    from platform_core.model_artifacts import ModelArtifactService, _open_repair_evidence
    from platform_core.secrets import MemorySecretStore, SecretCredentialStore
    from platform_core.storage.source_repository import StorageSourceRepository

    data_dir, job_dir, manifest, _job = _build_job(tmp_path)
    real_stage = module._record_stage

    def stop_after_write(job_dir_arg, record, stage, **extra):
        if stage == "MANIFEST_UPDATED":
            raise OSError("injected crash after manifest replacement")
        return real_stage(job_dir_arg, record, stage, **extra)

    monkeypatch.setattr(module, "_record_stage", stop_after_write)
    with pytest.raises(OSError):
        _repair(data_dir, expected_digest=manifest["manifest_digest"])
    monkeypatch.setattr(module, "_record_stage", real_stage)

    job = json.loads((job_dir / "job.json").read_text(encoding="utf-8"))
    assert "manifest_repair" not in job, "the projection has not been written yet"
    sealed = json.loads((job_dir / "artifacts" / "manifest.json").read_text(encoding="utf-8"))
    assert verify_source_manifest_digest(sealed)["valid"] is True
    evidence = _open_repair_evidence(job, job_dir)
    assert evidence["stage"] == "MANIFEST_WRITE_PENDING"

    service = ModelArtifactService(
        data_dir=data_dir,
        project_dir=lambda pid: data_dir / "projects" / pid,
        algorithms_file=lambda pid: data_dir / "projects" / pid / "algorithms.json",
        storage_sources_factory=lambda: StorageSourceRepository(
            data_dir / "storage" / "storage_sources.sqlite3"),
        storage_credentials_factory=lambda: SecretCredentialStore(MemorySecretStore()))
    rows = service.discover_version_artifacts(
        PROJECT, {"id": ALGORITHM}, {"id": VERSION, "name": "20261207210354"})
    row = next(row for row in rows if row["target"] == "sophon")
    assert row["metadata"]["manifest_integrity_status"] == "repair_incomplete"
    assert row["metadata"]["conversion_identity_verified"] is False
    assert row["metadata"]["manifest_repair_stage"] == "MANIFEST_WRITE_PENDING"

    # The repair itself can still finish and register its own artifacts.
    resumed = _repair(data_dir, expected_digest=manifest["manifest_digest"])
    assert resumed["applied"] is True
    assert resumed["repair"]["stage"] == "REPAIR_COMPLETE"
    assert resumed["repair"]["artifact_registration"]["status"] == "registered"
    rows = service.discover_version_artifacts(
        PROJECT, {"id": ALGORITHM}, {"id": VERSION, "name": "20261207210354"})
    row = next(row for row in rows if row["target"] == "sophon")
    assert row["metadata"]["manifest_integrity_status"] == "digest_verified"


def test_a_job_without_any_repair_record_is_not_blocked(tmp_path):
    from platform_core.model_artifacts import _open_repair_evidence

    _data_dir, job_dir, _manifest, _job = _build_job(tmp_path)
    assert _open_repair_evidence({}, job_dir) == {}
    assert _open_repair_evidence({}, None) == {}


def _rewrite_manifest_keeping_digest_string(job_dir: Path) -> None:
    """Edit immutable manifest content without touching the recorded digest string."""
    path = job_dir / "artifacts" / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest["source"]["label_codes"] = ["Fire"]
    _write(path, manifest)


def test_a_completed_repair_refuses_compensation_after_a_content_edit(tmp_path):
    """P0-READ-03: a same-looking digest string is not proof of the same content."""
    data_dir, job_dir, manifest, _job = _build_job(tmp_path)
    assert _repair(data_dir, expected_digest=manifest["manifest_digest"])["applied"] is True
    repaired = json.loads((job_dir / "artifacts" / "manifest.json").read_text(encoding="utf-8"))
    job = json.loads((job_dir / "job.json").read_text(encoding="utf-8"))
    job["manifest_digest"] = "0" * 64          # force a projection gap
    _write(job_dir / "job.json", job)
    _rewrite_manifest_keeping_digest_string(job_dir)
    tampered = json.loads((job_dir / "artifacts" / "manifest.json").read_text(encoding="utf-8"))
    assert tampered["manifest_digest"] == repaired["manifest_digest"], "digest string is unchanged"
    with pytest.raises(ConversionManifestAuditError) as error:
        _repair(data_dir, expected_digest=repaired["manifest_digest"])
    assert error.value.code == "REPAIR_COMPENSATION_REFUSED"
    # Nothing was rewritten by the refused compensation.
    assert json.loads((job_dir / "job.json").read_text(encoding="utf-8"))["manifest_digest"] == "0" * 64


def test_a_completed_repair_refuses_compensation_for_a_foreign_identity(tmp_path):
    from platform_core.conversion_manifest_audit import _repair_projection_gap

    data_dir, job_dir, manifest, _job = _build_job(tmp_path)
    assert _repair(data_dir, expected_digest=manifest["manifest_digest"])["applied"] is True
    record_path = job_dir / "manifest-repair" / "repair-0001" / "repair.json"
    record = json.loads(record_path.read_text(encoding="utf-8"))
    # The gap check itself refuses a version that does not own this operation.
    gap = _repair_projection_gap(job_dir, record, project_id=PROJECT,
                                 algorithm_id=ALGORITHM, version_id="another-version")
    assert gap["complete"] is False and gap["writable"] is False
    assert "version_id" in gap["reason"] or "版本" in gap["reason"]
    record["version_id"] = "another-version"
    _write(record_path, record)
    job = json.loads((job_dir / "job.json").read_text(encoding="utf-8"))
    job["manifest_digest"] = "0" * 64
    _write(job_dir / "job.json", job)
    with pytest.raises(ConversionManifestAuditError) as error:
        _repair(data_dir, expected_digest=manifest["manifest_digest"])
    assert error.value.code in {"REPAIR_COMPENSATION_REFUSED", "REPAIR_RECORD_MISMATCH"}
    # The refused replay wrote nothing.
    assert json.loads((job_dir / "job.json").read_text(encoding="utf-8"))["manifest_digest"] == "0" * 64


def _corrupt_record(job_dir: Path, repair_id: str = "repair-0009") -> Path:
    root = job_dir / "manifest-repair" / repair_id
    root.mkdir(parents=True, exist_ok=True)
    path = root / "repair.json"
    path.write_text("{not json", encoding="utf-8")
    return path


def _artifact_service(data_dir: Path):
    from platform_core.model_artifacts import ModelArtifactService
    from platform_core.secrets import MemorySecretStore, SecretCredentialStore
    from platform_core.storage.source_repository import StorageSourceRepository

    return ModelArtifactService(
        data_dir=data_dir,
        project_dir=lambda pid: data_dir / "projects" / pid,
        algorithms_file=lambda pid: data_dir / "projects" / pid / "algorithms.json",
        storage_sources_factory=lambda: StorageSourceRepository(
            data_dir / "storage" / "storage_sources.sqlite3"),
        storage_credentials_factory=lambda: SecretCredentialStore(MemorySecretStore()))


def _sophon_metadata(data_dir: Path, job_dir: Path) -> dict:
    service = _artifact_service(data_dir)
    rows = service.discover_version_artifacts(
        PROJECT, {"id": ALGORITHM}, {"id": VERSION, "name": "20261207210354"})
    return next(row for row in rows if row["target"] == "sophon")["metadata"]


def test_a_corrupt_repair_record_blocks_delivery_through_the_artifact_owner(tmp_path):
    """P0-READ-01: a corrupt record must never read as "no repair"."""
    from platform_core.model_artifacts import _open_repair_evidence

    data_dir, job_dir, manifest, _job = _build_job(tmp_path)
    assert _repair(data_dir, expected_digest=manifest["manifest_digest"])["applied"] is True
    _corrupt_record(job_dir)
    job = json.loads((job_dir / "job.json").read_text(encoding="utf-8"))
    evidence = _open_repair_evidence(job, job_dir)
    assert evidence["stage"] == "REPAIR_STATE_INVALID"
    assert evidence["reason"].startswith("corrupt:")
    metadata = _sophon_metadata(data_dir, job_dir)
    assert metadata["manifest_integrity_status"] == "repair_incomplete"
    assert metadata["conversion_identity_verified"] is False


def test_an_unreadable_repair_record_blocks_delivery(tmp_path):
    from platform_core.model_artifacts import _open_repair_evidence

    data_dir, job_dir, manifest, _job = _build_job(tmp_path)
    assert _repair(data_dir, expected_digest=manifest["manifest_digest"])["applied"] is True
    # A directory where the record file belongs makes the read fail.
    (job_dir / "manifest-repair" / "repair-0001" / "repair.json").unlink()
    (job_dir / "manifest-repair" / "repair-0001" / "repair.json").mkdir()
    job = json.loads((job_dir / "job.json").read_text(encoding="utf-8"))
    evidence = _open_repair_evidence(job, job_dir)
    assert evidence["stage"] == "REPAIR_STATE_UNREADABLE"
    assert _sophon_metadata(data_dir, job_dir)["manifest_integrity_status"] == "repair_incomplete"


@pytest.mark.parametrize("mutation", [
    lambda record: record.pop("stage"),
    lambda record: record.pop("project_id"),
    lambda record: record.update(job_id="another-job"),
    lambda record: record.update(stage="NOT_A_STAGE"),
    lambda record: record.update(started_at="not-a-time", updated_at="also-not-a-time"),
])
def test_an_invalid_repair_record_blocks_delivery(tmp_path, mutation):
    from platform_core.model_artifacts import _open_repair_evidence

    data_dir, job_dir, manifest, _job = _build_job(tmp_path)
    assert _repair(data_dir, expected_digest=manifest["manifest_digest"])["applied"] is True
    record_path = job_dir / "manifest-repair" / "repair-0001" / "repair.json"
    record = json.loads(record_path.read_text(encoding="utf-8"))
    mutation(record)
    _write(record_path, record)
    job = json.loads((job_dir / "job.json").read_text(encoding="utf-8"))
    evidence = _open_repair_evidence(job, job_dir)
    assert evidence["stage"] == "REPAIR_STATE_INVALID", evidence
    assert _sophon_metadata(data_dir, job_dir)["manifest_integrity_status"] == "repair_incomplete"


def test_a_corrupt_record_cannot_bypass_the_mid_repair_window(tmp_path, monkeypatch):
    """P0-READ-01: manifest replaced, job projection absent, record corrupt."""
    from platform_core import conversion_manifest_audit as module
    from platform_core.model_artifacts import _open_repair_evidence

    data_dir, job_dir, manifest, _job = _build_job(tmp_path)
    real_stage = module._record_stage

    def stop_after_write(job_dir_arg, record, stage, **extra):
        if stage == "MANIFEST_UPDATED":
            raise OSError("injected crash after manifest replacement")
        return real_stage(job_dir_arg, record, stage, **extra)

    monkeypatch.setattr(module, "_record_stage", stop_after_write)
    with pytest.raises(OSError):
        _repair(data_dir, expected_digest=manifest["manifest_digest"])
    monkeypatch.setattr(module, "_record_stage", real_stage)
    job = json.loads((job_dir / "job.json").read_text(encoding="utf-8"))
    assert "manifest_repair" not in job
    sealed = json.loads((job_dir / "artifacts" / "manifest.json").read_text(encoding="utf-8"))
    assert verify_source_manifest_digest(sealed)["valid"] is True
    record_path = job_dir / "manifest-repair" / "repair-0001" / "repair.json"
    record_path.write_text("{broken", encoding="utf-8")
    evidence = _open_repair_evidence(job, job_dir)
    assert evidence["stage"] == "REPAIR_STATE_INVALID"
    metadata = _sophon_metadata(data_dir, job_dir)
    assert metadata["manifest_integrity_status"] == "repair_incomplete"
    assert metadata["conversion_identity_verified"] is False


def test_a_completed_record_never_masks_an_unfinished_one(tmp_path):
    """P0-READ-02: directory order must not decide which operation is authoritative."""
    from platform_core.model_artifacts import _open_repair_evidence

    data_dir, job_dir, manifest, _job = _build_job(tmp_path)
    assert _repair(data_dir, expected_digest=manifest["manifest_digest"])["applied"] is True
    finished = json.loads((job_dir / "manifest-repair" / "repair-0001" / "repair.json")
                          .read_text(encoding="utf-8"))
    # Lexicographically last but opened *earlier* than the finished operation.
    older = {**finished, "repair_id": "zzz-older", "stage": "JOB_UPDATED",
             "started_at": "2026-12-01T00:00:00+00:00",
             "updated_at": "2026-12-01T00:00:00+00:00"}
    _write(job_dir / "manifest-repair" / "zzz-older" / "repair.json", older)
    job = json.loads((job_dir / "job.json").read_text(encoding="utf-8"))
    evidence = _open_repair_evidence(job, job_dir)
    assert evidence["stage"] == "JOB_UPDATED", "an unfinished operation must still block"
    assert _sophon_metadata(data_dir, job_dir)["manifest_integrity_status"] == "repair_incomplete"
    # Two unfinished operations are ambiguous: refuse and explain.
    second = {**older, "repair_id": "aaa-second", "stage": "MANIFEST_WRITE_PENDING",
              "started_at": "2026-12-02T00:00:00+00:00",
              "updated_at": "2026-12-02T00:00:00+00:00"}
    _write(job_dir / "manifest-repair" / "aaa-second" / "repair.json", second)
    conflict = _open_repair_evidence(job, job_dir)
    assert conflict["stage"] == "REPAIR_STATE_CONFLICT"
    assert "多个未完成" in conflict["reason"]


def test_a_legitimate_finished_history_does_not_block_forever(tmp_path):
    """P0-READ-02: an older completed operation is history, not a delivery block."""
    from platform_core.model_artifacts import _open_repair_evidence

    data_dir, job_dir, manifest, _job = _build_job(tmp_path)
    assert _repair(data_dir, expected_digest=manifest["manifest_digest"])["applied"] is True
    finished = json.loads((job_dir / "manifest-repair" / "repair-0001" / "repair.json")
                          .read_text(encoding="utf-8"))
    older = {**finished, "repair_id": "zzz-history",
             "started_at": "2026-12-01T00:00:00+00:00",
             "updated_at": "2026-12-01T00:00:00+00:00"}
    _write(job_dir / "manifest-repair" / "zzz-history" / "repair.json", older)
    job = json.loads((job_dir / "job.json").read_text(encoding="utf-8"))
    assert _open_repair_evidence(job, job_dir) == {}
    assert _sophon_metadata(data_dir, job_dir)["manifest_integrity_status"] == "digest_verified"
    assert _audit(data_dir)["items"][0]["status"] == VALID


def test_repair_refuses_until_broken_or_conflicting_evidence_is_resolved(tmp_path):
    """P0-READ-01/02: the repair itself refuses on untrustworthy evidence."""
    data_dir, job_dir, manifest, _job = _build_job(tmp_path)
    _corrupt_record(job_dir)
    with pytest.raises(ConversionManifestAuditError) as error:
        _repair(data_dir, expected_digest=manifest["manifest_digest"])
    assert error.value.code == "REPAIR_EVIDENCE_INVALID"
    # A second open operation on the same job is refused as ambiguous.
    corrupt = job_dir / "manifest-repair" / "repair-0009" / "repair.json"
    corrupt.unlink()
    stale = {"repair_id": "repair-0009", "job_id": JOB_ID, "project_id": PROJECT,
             "algorithm_id": ALGORITHM, "version_id": VERSION,
             "producer_bug_code": KNOWN_PRODUCER_ORDER_BUG, "stage": "PRECHECKED",
             "original_manifest_digest": manifest["manifest_digest"],
             "started_at": "2026-12-01T00:00:00+00:00",
             "updated_at": "2026-12-01T00:00:00+00:00"}
    _write(corrupt, stale)
    with pytest.raises(ConversionManifestAuditError) as error:
        _repair(data_dir, expected_digest=manifest["manifest_digest"])
    assert error.value.code == "REPAIR_OPERATION_CONFLICT"
    assert "repair-0009" in error.value.detail


def test_cli_audit_is_read_only_and_repair_is_explicit(tmp_path, capsys):
    from platform_core.conversion_manifest_audit_cli import main

    data_dir, job_dir, manifest, _job = _build_job(tmp_path)
    assert main(["audit", "--data-dir", str(data_dir), "--project", PROJECT]) == 0
    audited = json.loads(capsys.readouterr().out)
    assert audited["items"][0]["status"] == KNOWN_PRODUCER_ORDER_BUG
    assert not (job_dir / "manifest-repair").exists()

    common = ["repair", "--data-dir", str(data_dir), "--project", PROJECT,
              "--job", JOB_ID, "--operation-id", "cli-repair-1",
              "--reason", "known producer order bug"]
    assert main(common) == 0
    dry = json.loads(capsys.readouterr().out)
    assert dry["applied"] is False and dry["allowed"] is True
    assert not (job_dir / "manifest-repair").exists()

    assert main([*common, "--apply", "--expected-digest", "0" * 64]) == 2
    assert json.loads(capsys.readouterr().out)["error"] == "REPAIR_DIGEST_CHANGED"

    assert main([*common, "--apply", "--expected-digest", manifest["manifest_digest"]]) == 0
    applied = json.loads(capsys.readouterr().out)
    assert applied["applied"] is True and applied["repair"]["stage"] == "REPAIR_COMPLETE"
    assert _audit(data_dir)["items"][0]["status"] == VALID
