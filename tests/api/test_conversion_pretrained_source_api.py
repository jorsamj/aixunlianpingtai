from pathlib import Path

import app as app_module
from platform_core.algorithms import save_algorithms


def test_conversion_source_api_lists_verified_pretrained_pt(client):
    project = client.post("/api/projects", json={"name": "conversion imported"}).json()
    project_dir = Path(app_module.project_dir(project["id"]))
    checkpoint = project_dir / "history.pt"
    checkpoint.write_bytes(b"pt")
    save_algorithms(app_module.algorithms_file(project["id"]), [{
        "id": "a1", "name": "Imported", "algorithm_type": "yolo_ultralytics",
        "current_version_id": "", "versions": [{
            "id": "v1", "version_name": "v1", "pretrained_eligible": True, "pretrained_ready": True,
            "pretrained_security_status": "VERIFIED",
            "pretrained_model_path": str(checkpoint), "pretrained_framework": "ultralytics", "pretrained_sha256": __import__("hashlib").sha256(checkpoint.read_bytes()).hexdigest(), "pretrained_size_bytes": checkpoint.stat().st_size,
        }],
    }])
    response = client.get(f"/api/v39/projects/{project['id']}/deploy/source-models")
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    item = next(row for row in items if row["id"] == "version::a1::v1")
    assert item["path"] == str(checkpoint)
    assert item["framework"] == "ultralytics"


def test_conversion_source_picker_reads_only_selected_or_visible_versions(client, monkeypatch):
    import hashlib

    project = client.post("/api/projects", json={"name": "source picker scope"}).json()
    other = client.post("/api/projects", json={"name": "other picker scope"}).json()
    checkpoint = Path(app_module.project_dir(project["id"])) / "source.pt"
    checkpoint.write_bytes(b"picker-fixture")
    versions = [{
        "id": version_id, "version_name": name, "pretrained_eligible": True, "pretrained_ready": True,
        "pretrained_security_status": "VERIFIED", "pretrained_model_path": str(checkpoint),
        "pretrained_framework": "ultralytics", "pretrained_sha256": hashlib.sha256(checkpoint.read_bytes()).hexdigest(),
        "pretrained_size_bytes": checkpoint.stat().st_size,
    } for version_id, name in (("v1", "Night camera"), ("v2", "Day camera"), ("v3", "Night radar"))]
    save_algorithms(app_module.algorithms_file(project["id"]), [{
        "id": "a1", "name": "Inspection", "algorithm_type": "yolo_ultralytics",
        "current_version_id": "v1", "versions": versions,
    }])

    def forbid_full_catalog(*_args, **_kwargs):
        raise AssertionError("source picker entered the legacy all-algorithm projection")

    monkeypatch.setattr(app_module, "list_algorithms_internal", forbid_full_catalog)
    root = f"/api/v39/projects/{project['id']}/deploy/source-models"
    response = client.get(root, params={"source_id": "version::a1::v2"})
    assert response.status_code == 200, response.text
    assert [row["id"] for row in response.json()["items"]] == ["version::a1::v2"]
    assert response.json()["items"][0]["is_current_version"] is False

    first = client.get(root, params={"search": "night", "limit": 1}).json()
    assert [row["version_id"] for row in first["items"]] == ["v1"]
    assert first["items"][0]["is_current_version"] is True
    assert first["next_offset"] == 1
    second = client.get(root, params={"search": "night", "limit": 1, "offset": 1}).json()
    assert [row["version_id"] for row in second["items"]] == ["v3"]
    assert second["next_offset"] is None

    other_root = f"/api/v39/projects/{other['id']}/deploy/source-models"
    assert client.get(other_root, params={"source_id": "version::a1::v2"}).json()["items"] == []
    assert client.get(other_root, params={"search": "night", "limit": 1}).json()["items"] == []


def _save_source_version(project_id, version):
    from platform_core.algorithms import save_algorithms
    save_algorithms(app_module.algorithms_file(project_id), [{
        "id": "a1", "name": "Imported", "algorithm_type": "yolo_ultralytics",
        "current_version_id": "", "versions": [version],
    }])


def test_conversion_source_api_reports_blocked_reason_and_real_size(client):
    import hashlib
    import pytest
    from fastapi import HTTPException

    project = client.post("/api/projects", json={"name": "conversion blocked sources"}).json()
    project_dir = Path(app_module.project_dir(project["id"]))
    checkpoint = project_dir / "history.pt"
    checkpoint.write_bytes(b"verified-history-pt")
    digest = hashlib.sha256(checkpoint.read_bytes()).hexdigest()
    _save_source_version(project["id"], {
        "id": "v1", "version_name": "20261015181405",
        "model_origin": "external_import", "pretrained_eligible": True,
        "pretrained_ready": True, "pretrained_security_status": "VERIFIED",
        "pretrained_model_path": str(checkpoint),
        "pretrained_sha256": digest,
        "pretrained_size_bytes": checkpoint.stat().st_size,
        "model_name": checkpoint.name,
    })
    response = client.get(f"/api/v39/projects/{project['id']}/deploy/source-models")
    assert response.status_code == 200, response.text
    payload = response.json()
    item = next(row for row in payload["items"] if row["id"] == "version::a1::v1")
    assert item["size_mb"] == round(checkpoint.stat().st_size / (1024 * 1024), 2)
    assert item["source_origin"] == "changlian_pretrained"
    assert item["model_source_label"] == "新畅联导入"
    assert item["publication_status"] == "外部导入"
    assert item["publication_status_code"] == "EXTERNAL_IMPORT"
    assert item["qualification_status"] == "ready"
    assert payload["blocked"] == []

    _save_source_version(project["id"], {
        "id": "v1", "version_name": "20261015181405",
        "model_origin": "external_import", "pretrained_eligible": True,
        "pretrained_security_status": "VERIFIED",
        "pretrained_ready": False, "pretrained_model_path": "",
    })
    blocked_payload = client.get(f"/api/v39/projects/{project['id']}/deploy/source-models").json()
    assert blocked_payload["items"] == []
    blocked = next(row for row in blocked_payload["blocked"] if row["id"] == "version::a1::v1")
    assert blocked["blocked_code"] == "EXTERNAL_PT_NOT_READY"
    assert blocked["qualification_status"] == "blocked"
    assert blocked["model_source_label"] == "新畅联导入"
    assert "下载" in blocked["blocked_action"]

    with pytest.raises(HTTPException) as raised:
        app_module._resolve_deploy_source(project["id"], "version::a1::v1")
    assert raised.value.status_code == 409
    assert "EXTERNAL_PT_NOT_READY" in str(raised.value.detail)


def test_conversion_source_directory_and_empty_path_are_rejected_not_directory_error(client):
    import pytest
    from fastapi import HTTPException

    project = client.post("/api/projects", json={"name": "conversion invalid path"}).json()
    project_dir = Path(app_module.project_dir(project["id"]))
    empty_dir = project_dir / "empty-model-dir"
    empty_dir.mkdir()
    _save_source_version(project["id"], {
        "id": "v1", "version_name": "v1", "stored_path": str(empty_dir),
        "model_name": "empty-model-dir",
    })
    with pytest.raises(HTTPException) as raised:
        app_module._resolve_deploy_source(project["id"], "version::a1::v1")
    assert raised.value.status_code == 409
    assert "MODEL_PATH_NOT_FILE" in str(raised.value.detail)
    assert "Is a directory" not in str(raised.value.detail)

    _save_source_version(project["id"], {
        "id": "v1", "version_name": "v1", "model_name": "no-path",
    })
    with pytest.raises(HTTPException) as raised:
        app_module._resolve_deploy_source(project["id"], "version::a1::v1")
    assert raised.value.status_code == 409
    assert "MODEL_PATH_EMPTY" in str(raised.value.detail)


def test_conversion_create_rejects_directory_source_before_any_job_directory(client):
    project = client.post("/api/projects", json={"name": "conversion create invalid"}).json()
    project_dir = Path(app_module.project_dir(project["id"]))
    empty_dir = project_dir / "directory-source"
    empty_dir.mkdir()
    _save_source_version(project["id"], {
        "id": "v1", "version_name": "v1", "stored_path": str(empty_dir),
        "model_name": "directory-source",
    })
    request = {
        "source_id": "version::a1::v1", "target": "onnx",
        "resource_id": "local-onnx", "params": {"opset": 12},
        "request_id": "conversion-directory-source",
    }
    preflight = client.post(f"/api/v39/projects/{project['id']}/deploy/resolve", json=request)
    assert preflight.status_code == 409, preflight.text
    assert "MODEL_PATH_NOT_FILE" in str(preflight.json()["detail"])
    response = client.post(f"/api/v39/projects/{project['id']}/deploy/jobs", json=request)
    assert response.status_code == 409, response.text
    assert "MODEL_PATH_NOT_FILE" in str(response.json()["detail"])
    job_id = app_module._deploy_request_job_id(project["id"], request["request_id"])
    assert not (app_module.deploy_root(project["id"]) / "jobs" / job_id).exists()


def test_conversion_source_api_blocks_missing_pt_security_status(client):
    import hashlib
    import pytest
    from fastapi import HTTPException

    project = client.post("/api/projects", json={"name": "conversion missing security"}).json()
    project_dir = Path(app_module.project_dir(project["id"]))
    checkpoint = project_dir / "missing-security.pt"
    checkpoint.write_bytes(b"ready-without-security")
    digest = hashlib.sha256(checkpoint.read_bytes()).hexdigest()
    _save_source_version(project["id"], {
        "id": "v1", "version_name": "v1", "model_origin": "external_import",
        "pretrained_eligible": True, "pretrained_ready": True,
        "pretrained_model_path": str(checkpoint),
        "pretrained_sha256": digest,
        "pretrained_size_bytes": checkpoint.stat().st_size,
    })
    listed = client.get(f"/api/v39/projects/{project['id']}/deploy/source-models").json()
    assert listed["items"] == []
    blocked = next(row for row in listed["blocked"] if row["id"] == "version::a1::v1")
    assert blocked["blocked_code"] == "EXTERNAL_PT_SECURITY_UNVERIFIED"
    with pytest.raises(HTTPException) as raised:
        app_module._resolve_deploy_source(project["id"], "version::a1::v1")
    assert raised.value.status_code == 409
    assert "EXTERNAL_PT_SECURITY_UNVERIFIED" in str(raised.value.detail)

def test_conversion_source_publication_state_without_external_id_uses_publication_repository(client):
    import sqlite3
    project = client.post("/api/projects", json={"name": "conversion publication pending"}).json()
    project_dir = Path(app_module.project_dir(project["id"]))
    checkpoint = project_dir / "pending.pt"
    checkpoint.write_bytes(b"pending-local-model")
    digest = __import__("hashlib").sha256(checkpoint.read_bytes()).hexdigest()
    # A locally trained version carries its formal archive binding; the recorded
    # digest alone never qualifies a conversion source.
    _save_source_version(project["id"], {
        "id": "v1", "version_name": "v1", "stored_path": str(checkpoint),
        "training_status": "SUCCEEDED", "artifact_verified": True,
        "model_origin": "local_training",
        "model_sha256": digest,
        "model_size_bytes": checkpoint.stat().st_size,
        "task_id": "train-pending-v1", "job_id": "train-pending-v1",
        "training_job_id": "train-pending-v1",
        "snapshot_id": "snapshot-pending-v1",
        "training_lineage": {"task_id": "train-pending-v1", "snapshot_id": "snapshot-pending-v1"},
        "verified_models": [{
            "ref": "outputs/00_pending.pt", "sha256": digest,
            "size_bytes": checkpoint.stat().st_size,
        }],
    })
    database = Path(app_module.DATA_DIR) / "external_algorithm_publish" / "publications.sqlite3"
    database.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(database) as connection:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS external_version_publications ("
            "provider TEXT, project_id TEXT, algorithm_id TEXT, version_id TEXT, status TEXT)"
        )
        connection.execute(
            "INSERT INTO external_version_publications(publication_key,provider,project_id,algorithm_id,version_id,external_product_id,version_name,status,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            ("pub-pending", "CHANG_LIAN", project["id"], "a1", "v1", "p1", "v1", "PENDING",
             "2026-12-08T00:00:00+00:00", "2026-12-08T00:00:00+00:00"),
        )
        connection.commit()
    item = next(row for row in client.get(f"/api/v39/projects/{project['id']}/deploy/source-models").json()["items"]
                if row["id"] == "version::a1::v1")
    assert item["publication_status"] == "发布中"
    assert item["publication_status_code"] == "PENDING"
