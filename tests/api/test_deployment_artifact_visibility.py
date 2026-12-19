import json
import uuid
from pathlib import Path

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
