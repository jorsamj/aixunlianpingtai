"""Historical conversion manifest audit and recoverable repair (CONV-P0-B)."""
from __future__ import annotations

import json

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


def _build_job(tmp_path, *, bug=True, project=PROJECT, job_id=JOB_ID, version=VERSION):
    """A conversion job directory shaped exactly like the historical producer."""
    data_dir = tmp_path / "data"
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
    assert record["actor"] == "ops" and record["repair_reason"]
    assert [row["stage"] for row in record["stage_history"]][:5] == [
        "PRECHECKED", "BACKUP_COMPLETE", "MANIFEST_UPDATED", "JOB_UPDATED", "ARTIFACT_RECONCILED"]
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

    calls = []

    def flaky_registration(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            raise RuntimeError("artifact store unavailable")
        return {"status": "registered", "artifacts_registered": 1,
                "artifact_ids": ["art-bmodel"], "reason": "", "error_code": ""}

    monkeypatch.setattr(artifacts_module, "refresh_conversion_artifact_registration",
                        flaky_registration)
    data_dir, job_dir, manifest, _job = _build_job(tmp_path)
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
    assert error.value.code == "REPAIR_RECORD_MISMATCH"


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
