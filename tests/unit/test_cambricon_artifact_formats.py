"""MagicMind .magicmind naming, legacy compatibility and publish admission."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from platform_core import cambricon_runtime as mm
from platform_core.cambricon_artifact import (
    MAGICMIND_OUTPUT_NAME, verify_magicmind_artifact, magicmind_publish_block,
)
from platform_core.conversion import file_record
from platform_core.model_artifacts import ModelArtifactService, _is_conversion_deliverable


def _evidence(name: str, payload: bytes, **overrides):
    return {
        "deserialized": True, "version": "1.14.2",
        "artifact_sha256": hashlib.sha256(payload).hexdigest(),
        "artifact_size_bytes": len(payload), "artifact_file_name": name,
        **overrides,
    }


def test_magicmind_format_evidence_and_legacy_suffix_publish_refusal():
    payload = b"magicmind-serialized"
    good = {
        "target": "cambricon", "chip_code": "mlu370-s4",
        "file_name": MAGICMIND_OUTPUT_NAME, "sha256": hashlib.sha256(payload).hexdigest(),
        "size_bytes": len(payload),
        "metadata": {"execution_evidence": {"magicmind": _evidence(MAGICMIND_OUTPUT_NAME, payload)}},
    }
    assert verify_magicmind_artifact(good)["valid"] is True
    assert magicmind_publish_block(good) is None
    # Legacy suffixes keep original bytes/name and stay non-publishable even with valid evidence.
    for legacy_name in ("mlu370-s4-fp16.mm_model", "model.mm"):
        legacy = {
            **good, "file_name": legacy_name,
            "metadata": {"execution_evidence": {"magicmind": _evidence(legacy_name, payload)}},
        }
        assert verify_magicmind_artifact(legacy)["valid"] is True
        assert verify_magicmind_artifact(legacy)["legacy"] is True
        block = magicmind_publish_block(legacy)
        assert block is not None and block[0] == "CAMBRICON_LEGACY_FORMAT_NOT_PUBLISHABLE"
    # Missing evidence, wrong chip, wrong SHA, wrong SDK, renamed copy or pseudo suffix reject.
    invalid_cases = []
    missing = {**good, "metadata": {}}
    invalid_cases.append(missing)
    invalid_cases.append({**good, "chip_code": "mlu590"})
    invalid_cases.append({**good, "sha256": "b" * 64})
    invalid_cases.append({
        **good, "metadata": {"execution_evidence": {"magicmind": _evidence(MAGICMIND_OUTPUT_NAME, payload, version="1.14.1")}},
    })
    renamed = {
        **good, "metadata": {"execution_evidence": {"magicmind": _evidence("mlu370-s4-fp16.mm_model", payload)}},
    }
    invalid_cases.append(renamed)
    pseudo = {**good, "file_name": "mlu370-s4-fp16.magicmind.exe"}
    invalid_cases.append(pseudo)
    for case in invalid_cases:
        verdict = verify_magicmind_artifact(case)
        assert verdict["valid"] is False
        assert magicmind_publish_block(case) is not None
    assert _is_conversion_deliverable("cambricon", Path("model.magicmind")) is True
    assert _is_conversion_deliverable("cambricon", Path("model.mm_model")) is True
    assert _is_conversion_deliverable("cambricon", Path("model.mm")) is True
    assert _is_conversion_deliverable("cambricon", Path("model.magicmind.txt")) is False
    assert _is_conversion_deliverable("cambricon", Path("model.bin")) is False


def test_discovery_keeps_legacy_names_and_rejects_unevidenced_suffixes(tmp_path):
    project = tmp_path / "projects" / "p1"
    (project / "deployment" / "jobs").mkdir(parents=True)
    algorithms = [{"id": "a1", "name": "A", "versions": [{
        "id": "v1", "version_name": "v1", "label_codes": ["car"], "training_status": "SUCCEEDED",
    }]}]
    (project / "algorithms.json").write_text(json.dumps(algorithms), encoding="utf-8")
    service = ModelArtifactService(
        data_dir=tmp_path, project_dir=lambda pid: tmp_path / "projects" / pid,
        algorithms_file=lambda pid: tmp_path / "projects" / pid / "algorithms.json",
        storage_sources_factory=lambda: None, storage_credentials_factory=lambda: None,
    )
    algorithm = algorithms[0]; version = algorithms[0]["versions"][0]
    jobs = [
        ("job-new", "model.magicmind", b"new-bytes", True),
        ("job-mlu370", "mlu370-new.magicmind", b"mlu370-bytes", True),
        ("job-model", "model.mm_model", b"legacy-model-bytes", True),
        ("job-mm", "model.mm", b"legacy-mm-bytes", True),
        ("job-bad", "model.mm", b"arbitrary-mm", False),
    ]
    for job_id, name, payload, evidenced in jobs:
        job_dir = project / "deployment" / "jobs" / job_id
        artifacts = job_dir / "artifacts"; artifacts.mkdir(parents=True)
        output = artifacts / name; output.write_bytes(payload)
        rec = file_record(output)
        execution = {}
        if evidenced:
            interface = ({"interface_contract": mm.HALF_INTERFACE_CONTRACT,
                          "input_dtypes": ["float16"], "output_dtypes": ["float16"]}
                         if job_id == "job-mlu370" else {})
            execution = {"magicmind": _evidence(name, payload, **interface)}
        job = {
            "id": job_id, "target": "cambricon", "status": "blocked_by_hardware",
            "source_id": "version::a1::v1", "source_meta": {"algorithm_id": "a1", "version_id": "v1"},
            "params": {"chip": "mlu370" if job_id == "job-mlu370" else "mlu370-s4",
                       "precision": "fp16"},
            "execution_evidence": execution,
            "outputs": [{"name": name, "path": str(output), "rel": f"artifacts/{name}",
                         "sha256": rec["sha256"], "size_bytes": rec["size_bytes"], "size_mb": 0.01}],
        }
        (job_dir / "job.json").write_text(json.dumps(job), encoding="utf-8")
    discovered = service.discover_version_artifacts("p1", algorithm, version)
    by_name = {row["file_name"]: row for row in discovered}
    assert set(by_name) == {"model.magicmind", "mlu370-new.magicmind", "model.mm_model", "model.mm"}
    assert by_name["model.magicmind"]["artifact_id"] == hashlib.sha256(
        f"p1:a1:v1:cambricon:mlu370-s4:{hashlib.sha256(b'new-bytes').hexdigest()}".encode()
    ).hexdigest()[:32]
    assert by_name["mlu370-new.magicmind"]["artifact_id"] == hashlib.sha256(
        f"p1:a1:v1:cambricon:mlu370:{hashlib.sha256(b'mlu370-bytes').hexdigest()}".encode()
    ).hexdigest()[:32]
    assert by_name["mlu370-new.magicmind"]["metadata"]["magicmind_format"]["valid"] is True
    assert by_name["mlu370-new.magicmind"]["metadata"]["magicmind_format"]["interface_contract"] == mm.HALF_INTERFACE_CONTRACT
    assert by_name["mlu370-new.magicmind"]["metadata"]["magicmind_format"]["input_dtypes"] == ["float16"]
    assert by_name["mlu370-new.magicmind"]["metadata"]["magicmind_format"]["output_dtypes"] == ["float16"]
    assert by_name["mlu370-new.magicmind"]["metadata"]["model_io"]["compiled_model"]["input_dtypes"] == ["float16"]
    assert by_name["model.magicmind"]["metadata"]["magicmind_format"]["interface_contract"] == mm.LEGACY_FP32_INTERFACE_CONTRACT
    assert by_name["model.mm_model"]["source_path"].endswith("model.mm_model")
    assert by_name["model.mm_model"]["sha256"] == hashlib.sha256(b"legacy-model-bytes").hexdigest()
    for row in discovered:
        assert row["metadata"]["magicmind_format"]["valid"] is True


def test_business_file_records_gate_unevidenced_magicmind_and_keep_legacy_download(tmp_path, monkeypatch):
    import app as api
    from platform_core.business_files import BusinessFileService
    from platform_core.secrets import MemorySecretStore
    from platform_core.storage.source_repository import StorageSourceRepository
    from platform_core.external_algorithm_publish import (
        ExternalAlgorithmPublishService, ExternalPublishConfigPayload, TargetMapping,
    )
    from tests.unit.test_external_algorithm_publish import (
        FakePublishingClient, _algorithms_file, _configure_external, _project_dir,
        _seed_external_algorithm, _service,
    )
    from platform_core.external_algorithm_platform import ExternalPlatformRepository

    root = tmp_path
    monkeypatch.setattr(api, "DATA_DIR", root)
    monkeypatch.setattr(api, "get_project", lambda _: {"id": "p1"})
    monkeypatch.setattr(api, "list_algorithm_assets", lambda _: [])
    project = _project_dir(root, "p1")
    job_dir = project / "deployment" / "jobs" / "job-cam"
    artifacts = job_dir / "artifacts"; artifacts.mkdir(parents=True)
    good_bytes = b"good-magicmind"
    legacy_bytes = b"legacy-mm-model"
    bad_bytes = b"arbitrary-mm"
    for name, payload in (("model.magicmind", good_bytes), ("model.mm_model", legacy_bytes), ("model.mm", bad_bytes)):
        (artifacts / name).write_bytes(payload)
    good_rec = file_record(artifacts / "model.magicmind")
    legacy_rec = file_record(artifacts / "model.mm_model")
    bad_rec = file_record(artifacts / "model.mm")
    job = {
        "id": "job-cam", "project_id": "p1", "target": "cambricon", "status": "blocked_by_hardware",
        "params": {"chip": "mlu370", "precision": "fp16"},
        "execution_evidence": {"magicmind": _evidence("model.magicmind", good_bytes)},
        "outputs": [
            {"name": "model.magicmind", "path": str(artifacts / "model.magicmind"), "rel": "artifacts/model.magicmind",
             "sha256": good_rec["sha256"], "size_bytes": good_rec["size_bytes"]},
            {"name": "model.mm_model", "path": str(artifacts / "model.mm_model"), "rel": "artifacts/model.mm_model",
             "sha256": legacy_rec["sha256"], "size_bytes": legacy_rec["size_bytes"]},
            {"name": "model.mm", "path": str(artifacts / "model.mm"), "rel": "artifacts/model.mm",
             "sha256": bad_rec["sha256"], "size_bytes": bad_rec["size_bytes"]},
        ],
    }
    (job_dir / "job.json").write_text(json.dumps(job), encoding="utf-8")
    from platform_core.business_files import BusinessFileNotFound
    service = BusinessFileService(root, records=lambda pid, kind: api._business_file_records(pid, kind, "jobs/job-cam/artifacts/model.magicmind"))
    resolved = service.resolve("p1", "deployment", "jobs/job-cam/artifacts/model.magicmind")
    assert resolved.path == artifacts / "model.magicmind"
    # Arbitrary .mm output lacks matching evidence and is not downloadable.
    bad_service = BusinessFileService(root, records=lambda pid, kind: api._business_file_records(pid, kind, "jobs/job-cam/artifacts/model.mm"))
    with pytest.raises(BusinessFileNotFound):
        bad_service.resolve("p1", "deployment", "jobs/job-cam/artifacts/model.mm")
    # A historical .mm_model with bound evidence keeps its original name/path/bytes and downloads.
    hist_dir = project / "deployment" / "jobs" / "job-hist" / "artifacts"; hist_dir.mkdir(parents=True)
    hist_file = hist_dir / "model.mm_model"; hist_file.write_bytes(legacy_bytes)
    hist_rec = file_record(hist_file)
    (hist_dir.parent / "job.json").write_text(json.dumps({
        "id": "job-hist", "project_id": "p1", "target": "cambricon", "status": "blocked_by_hardware",
        "params": {"chip": "mlu370-s4", "precision": "fp16"},
        "execution_evidence": {"magicmind": _evidence("model.mm_model", legacy_bytes)},
        "outputs": [{"name": "model.mm_model", "path": str(hist_file), "rel": "artifacts/model.mm_model",
                     "sha256": hist_rec["sha256"], "size_bytes": hist_rec["size_bytes"]}],
    }), encoding="utf-8")
    hist_service = BusinessFileService(root, records=lambda pid, kind: api._business_file_records(pid, kind, "jobs/job-hist/artifacts/model.mm_model"))
    hist_resolved = hist_service.resolve("p1", "deployment", "jobs/job-hist/artifacts/model.mm_model")
    assert hist_resolved.path == hist_file and hist_resolved.path.read_bytes() == legacy_bytes

    # Publish double: legacy .mm_model is blocked before upload/remote write; valid .magicmind sends one weight.
    memory = MemorySecretStore()
    _configure_external(root, memory)
    _seed_external_algorithm(root, project_id="p1", version_id="v1")
    external_repo = ExternalPlatformRepository(root)
    cache = external_repo.cache()
    cache["compute_platforms"] = [*cache.get("compute_platforms", []),
                                  {"computePlatformId": "cp-cam", "computePlatformName": "寒武纪 MLU370-S4"}]
    external_repo.save_cache(cache)
    FakePublishingClient.reset()
    publish = _service(root, memory, client_factory=FakePublishingClient)
    publish.save_config(ExternalPublishConfigPayload(
        storage_source_id="default_local", public_base_url="https://platform.example",
        target_mappings={
            "original": TargetMapping(compute_platform_id="cp-rk", chip_code="PYTORCH"),
            "cambricon": TargetMapping(compute_platform_id="cp-cam", chip_code="MLU370-S4"),
        },
    ))
    from platform_core.algorithms import list_algorithms
    algorithm = next(row for row in list_algorithms(_algorithms_file(root, "p1")) if row["id"] == "a1")
    version = next(row for row in algorithm["versions"] if row["id"] == "v1")
    # Replace job outputs with two evidenced conversions to test admission at publish loop.
    publish._seed_cambricon_job = None  # no-op marker for readability
    good_job = {
        "id": "job-good", "project_id": "p1", "target": "cambricon", "status": "blocked_by_hardware",
        "finished_at": "2026-12-31T00:00:00Z", "conversion_finished_at": "2026-12-31T00:00:00Z",
        "source_id": "version::a1::v1", "source_meta": {"algorithm_id": "a1", "version_id": "v1"},
        "params": {"chip": "mlu370-s4", "precision": "fp16"},
        "execution_evidence": {"magicmind": _evidence(MAGICMIND_OUTPUT_NAME, good_bytes)},
        "outputs": [{"name": MAGICMIND_OUTPUT_NAME, "path": str(artifacts / MAGICMIND_OUTPUT_NAME),
                     "rel": f"artifacts/{MAGICMIND_OUTPUT_NAME}",
                     "sha256": good_rec["sha256"], "size_bytes": good_rec["size_bytes"]}],
    }
    (artifacts / MAGICMIND_OUTPUT_NAME).write_bytes(good_bytes)
    good_job["outputs"][0]["sha256"] = file_record(artifacts / MAGICMIND_OUTPUT_NAME)["sha256"]
    good_job["execution_evidence"]["magicmind"] = _evidence(MAGICMIND_OUTPUT_NAME, good_bytes)
    good_dir = project / "deployment" / "jobs" / "job-good"; good_dir.mkdir(parents=True, exist_ok=True)
    (good_dir / "job.json").write_text(json.dumps(good_job), encoding="utf-8")
    legacy_job = {**good_job, "id": "job-legacy", "execution_evidence": {
        "magicmind": _evidence("model.mm_model", legacy_bytes)}, "outputs": [
        {"name": "model.mm_model", "path": str(project / "deployment" / "jobs" / "job-legacy" / "artifacts" / "model.mm_model"),
         "rel": "artifacts/model.mm_model", "sha256": legacy_rec["sha256"], "size_bytes": legacy_rec["size_bytes"]}]}
    legacy_dir = project / "deployment" / "jobs" / "job-legacy" / "artifacts"; legacy_dir.mkdir(parents=True)
    (legacy_dir / "model.mm_model").write_bytes(legacy_bytes)
    (legacy_dir.parent / "job.json").write_text(json.dumps(legacy_job), encoding="utf-8")

    result = publish.publish(project_id="p1", algorithm_id="a1", version_id="v1")
    assert result["ok"] is True
    assert FakePublishingClient.version_creates == 1
    sends = [row for row in FakePublishingClient.weights if row.get("fileName") == MAGICMIND_OUTPUT_NAME]
    assert len(sends) == 1, {k: result.get(k) for k in ("conversion_failures", "deferred_conversions")}
    assert sends[0]["chipCode"] == "MLU370-S4"
    assert sends[0]["algoVersionId"] == "av-1"
    assert all(row.get("fileName") != "model.mm_model" for row in FakePublishingClient.weights)
    assert any("CAMBRICON_LEGACY_FORMAT_NOT_PUBLISHABLE" in item
               for item in result.get("deferred_conversions", []))
    uploaded = publish.model_assets.repository.list(project_id="p1", algorithm_id="a1", version_id="v1", limit=100)
    assert all(not (str(row.get("source_path") or "").endswith("model.mm_model")
                    and str(row.get("storage_status") or "").upper() == "UPLOADED") for row in uploaded)


def test_magicmind_download_rejects_cross_project_path_and_keeps_legacy_mm_bytes(tmp_path, monkeypatch):
    import app as api
    from platform_core.business_files import BusinessFileNotFound, BusinessFileService

    root = tmp_path
    monkeypatch.setattr(api, "DATA_DIR", root)
    monkeypatch.setattr(api, "get_project", lambda _: {"id": "p1"})
    monkeypatch.setattr(api, "list_algorithm_assets", lambda _: [])
    p1 = root / "projects" / "p1"; p2 = root / "projects" / "p2"
    out2 = p2 / "deployment" / "jobs" / "other" / "artifacts" / "model.magicmind"
    out2.parent.mkdir(parents=True)
    payload = b"cross-project-bmodel"
    out2.write_bytes(payload)
    rec = file_record(out2)
    job1 = p1 / "deployment" / "jobs" / "job-cross"
    job1.mkdir(parents=True)
    (job1 / "job.json").write_text(json.dumps({
        "id": "job-cross", "project_id": "p1", "target": "cambricon", "status": "blocked_by_hardware",
        "params": {"chip": "mlu370-s4", "precision": "fp16"},
        "execution_evidence": {"magicmind": _evidence("model.magicmind", payload)},
        "outputs": [{"name": "model.magicmind", "path": str(out2), "rel": "artifacts/model.magicmind",
                     "sha256": rec["sha256"], "size_bytes": rec["size_bytes"]}],
    }), encoding="utf-8")
    cross_service = BusinessFileService(root, records=lambda pid, kind: api._business_file_records(pid, kind, "jobs/job-cross/artifacts/model.magicmind"))
    with pytest.raises(BusinessFileNotFound):
        cross_service.resolve("p1", "deployment", "jobs/job-cross/artifacts/model.magicmind")

    # Historical .mm keeps its name/path/bytes and remains downloadable.
    hist_dir = p1 / "deployment" / "jobs" / "job-mm" / "artifacts"
    hist_dir.mkdir(parents=True)
    hist_file = hist_dir / "legacy.mm"; hist_file.write_bytes(b"legacy-mm-bytes")
    hist_rec = file_record(hist_file)
    (hist_dir.parent / "job.json").write_text(json.dumps({
        "id": "job-mm", "project_id": "p1", "target": "cambricon", "status": "blocked_by_hardware",
        "params": {"chip": "mlu370-s4", "precision": "fp16"},
        "execution_evidence": {"magicmind": _evidence("legacy.mm", b"legacy-mm-bytes")},
        "outputs": [{"name": "legacy.mm", "path": str(hist_file), "rel": "artifacts/legacy.mm",
                     "sha256": hist_rec["sha256"], "size_bytes": hist_rec["size_bytes"]}],
    }), encoding="utf-8")
    mm_service = BusinessFileService(root, records=lambda pid, kind: api._business_file_records(pid, kind, "jobs/job-mm/artifacts/legacy.mm"))
    resolved = mm_service.resolve("p1", "deployment", "jobs/job-mm/artifacts/legacy.mm")
    assert resolved.path == hist_file and resolved.path.read_bytes() == b"legacy-mm-bytes"
    assert magicmind_publish_block({
        "target": "cambricon", "chip_code": "mlu370-s4", "file_name": "legacy.mm",
        "sha256": hist_rec["sha256"], "size_bytes": len(b"legacy-mm-bytes"),
        "metadata": {"execution_evidence": {"magicmind": _evidence("legacy.mm", b"legacy-mm-bytes")}},
    })[0] == "CAMBRICON_LEGACY_FORMAT_NOT_PUBLISHABLE"
