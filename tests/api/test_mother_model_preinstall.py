from __future__ import annotations

import asyncio
import hashlib
from io import BytesIO
import zipfile

import pytest
from fastapi import HTTPException, UploadFile


def _upload(app_module, name: str, payload: bytes):
    return asyncio.run(
        app_module.upload_preinstalled_base_model(
            UploadFile(filename=name, file=BytesIO(payload))
        )
    )


def test_preinstall_is_durable_and_the_same_file_is_idempotent(tmp_path, monkeypatch):
    import app as platform
    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    monkeypatch.setattr(platform, "get_active_ultralytics_env", lambda: {})
    monkeypatch.setattr(platform, "_discovery_cache", lambda: None)
    payload = b"trusted-model-fixture" * 128
    uploaded = _upload(platform, "yolo11n.pt", payload)
    assert uploaded["model_status"] == "FOUND"
    assert uploaded["size_bytes"] == len(payload)
    assert uploaded["sha256"] == hashlib.sha256(payload).hexdigest()
    assert uploaded["reused"] is False
    path = tmp_path / "models" / "yolo11n.pt"
    assert path.read_bytes() == payload

    repeated = _upload(platform, "yolo11n.pt", payload)
    assert repeated["reused"] is True
    assert path.read_bytes() == payload
    with pytest.raises(HTTPException) as blocked:
        platform._ready_ultralytics_mother_model("project-test", "yolo11n.pt")
    assert blocked.value.status_code == 409  # bytes != a verified YOLO checkpoint
    with pytest.raises(HTTPException) as absolute:
        platform._ready_ultralytics_mother_model("project-test", str(path))
    assert absolute.value.detail["code"] == "TRAINING_MOTHER_MODEL_NOT_VERIFIED"
    rows = platform.list_base_models().get("items", [])
    assert any(row.get("source") == "upload" and row.get("asset_id") == uploaded["asset_id"]
               and row.get("public_mother_eligible") is True and row.get("trainable") is False
               for row in rows)


def test_unregistered_absolute_pt_does_not_inherit_legacy_preinstall_trust(tmp_path, monkeypatch):
    import app as platform

    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    outside = tmp_path / "external-copy.pt"
    outside.write_bytes(b"historical-payload" * 100)
    with pytest.raises(HTTPException) as blocked:
        platform._ready_ultralytics_mother_model("", str(outside))
    assert blocked.value.detail["code"] == "TRAINING_MOTHER_MODEL_NOT_REGISTERED"
    legacy = tmp_path / "models" / "legacy-admin-preinstalled.pt"
    legacy.parent.mkdir()
    legacy.write_bytes(outside.read_bytes())
    with pytest.raises(HTTPException) as blocked:
        platform._ready_ultralytics_mother_model("", str(legacy))
    assert blocked.value.detail["code"] == "TRAINING_MOTHER_MODEL_NOT_REGISTERED"
    rows = platform.list_base_models().get("items", [])
    assert any(row.get("asset_id") is None and row.get("public_mother_eligible") is False
               for row in rows)


def test_pinned_official_upload_is_automatically_trainable_without_sandbox(tmp_path, monkeypatch):
    import app as platform
    from platform_core import mother_model_assets

    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("archive/data.pkl", b"official-test-checkpoint" * 120)
    payload = buffer.getvalue()
    digest = hashlib.sha256(payload).hexdigest()
    monkeypatch.setattr(mother_model_assets, "_OFFICIAL_YOLO11_DETECT", {"yolo11n.pt": (len(payload), digest)})
    monkeypatch.setattr(platform, "_verify_mother_model_checkpoint", lambda path: (_ for _ in ()).throw(AssertionError("sandbox must not run")))

    result = _upload(platform, "yolo11n.pt", payload)
    assert result["validation_status"] == "VERIFIED"
    assert platform._ready_ultralytics_mother_model("test-project", f"asset:{result['asset_id']}") == str((tmp_path / "models" / "yolo11n.pt").resolve())
    stored = next(row for row in platform.list_mother_model_assets()["items"] if row["asset_id"] == result["asset_id"])
    assert stored["verification_method"] == "official_release_sha256"
    assert stored["nc"] == 80
    assert _upload(platform, "yolo11n.pt", payload)["reused"] is True


def test_preinstalled_weight_never_overwrites_another_digest(tmp_path, monkeypatch):
    import app as platform
    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    first = b"first" * 256
    _upload(platform, "base.pt", first)
    with pytest.raises(HTTPException) as captured:
        _upload(platform, "base.pt", b"different" * 256)
    assert captured.value.status_code == 409
    assert (tmp_path / "models" / "base.pt").read_bytes() == first
    assert not list((tmp_path / "models").glob("*.model-upload"))


@pytest.mark.parametrize("filename", [
    "../yolo11n.pt", "/tmp/yolo11n.pt", "bad.onnx", "weights/other.pt", ".secret.pt",
])
def test_preinstall_rejects_unsupported_and_unsafe_names(tmp_path, monkeypatch, filename):
    import app as platform
    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    with pytest.raises(HTTPException) as captured:
        _upload(platform, filename, b"file" * 512)
    assert captured.value.status_code == 422


def test_training_requires_available_mother_before_creating_job(tmp_path, monkeypatch):
    import app as platform
    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    monkeypatch.setattr(platform, "get_active_ultralytics_env", lambda: {})
    monkeypatch.setattr(platform, "_discovery_cache", lambda: None)
    with pytest.raises(HTTPException) as captured:
        platform._ready_ultralytics_mother_model("project-test", "yolo11n.pt")
    assert captured.value.status_code == 409
    assert "预置" in str(captured.value.detail)


def test_too_small_model_rejected_without_publishing_model(tmp_path, monkeypatch):
    import app as platform
    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    with pytest.raises(HTTPException) as captured:
        _upload(platform, "tiny.pt", b"hi")
    assert captured.value.status_code == 422
    assert not (tmp_path / "models" / "tiny.pt").exists()


def _scoped_upload(app_module, name, payload, project_id, algorithm_id):
    return asyncio.run(
        app_module._runtime_catalog_service().upload_preinstalled_base_model(
            UploadFile(filename=name, file=BytesIO(payload)),
            project_id=project_id, algorithm_id=algorithm_id,
        )
    )


def _save_project_algorithms(tmp_path, algorithms, project_id="p"):
    from platform_core.algorithms import save_algorithms

    path = tmp_path / "projects" / project_id / "algorithms.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    save_algorithms(path, algorithms)
    return path


def test_upload_identical_to_an_external_pt_is_rejected_and_not_public(tmp_path, monkeypatch):
    import app as platform

    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    monkeypatch.setattr(platform, "get_active_ultralytics_env", lambda: {})
    payload = b"external-business-pt" * 128
    digest = hashlib.sha256(payload).hexdigest()
    _save_project_algorithms(tmp_path, [{
        "id": "a", "name": "新畅联算法", "source_type": "EXTERNAL_IMPORT",
        "versions": [{"id": "v1", "version_name": "v1", "pretrained_sha256": digest,
                      "pretrained_eligible": True, "pretrained_ready": True}],
    }])
    with pytest.raises(HTTPException) as blocked:
        _upload(platform, "copied.pt", payload)
    assert blocked.value.status_code == 409
    assert not (tmp_path / "models" / "copied.pt").exists()
    assert not any(row.get("sha256") == digest and row.get("public_mother_eligible") is True
                   for row in platform.list_mother_model_assets()["items"])


def test_external_without_versions_uses_only_its_own_scoped_pt(tmp_path, monkeypatch):
    import app as platform
    from platform_core import mother_model_assets

    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    monkeypatch.setattr(platform, "get_active_ultralytics_env", lambda: {})
    _save_project_algorithms(tmp_path, [
        {"id": "a", "name": "外部A", "source_type": "EXTERNAL_IMPORT", "versions": []},
        {"id": "b", "name": "外部B", "source_type": "EXTERNAL_IMPORT", "versions": []},
    ])
    algorithm_a = {"id": "a", "name": "外部A", "source_type": "EXTERNAL_IMPORT", "versions": []}
    algorithm_b = {"id": "b", "name": "外部B", "source_type": "EXTERNAL_IMPORT", "versions": []}
    payload = b"algorithm-owned-pt" * 128
    uploaded = _scoped_upload(platform, "own.pt", payload, "p", "a")
    assert uploaded["algorithm_scope"] == {"project_id": "p", "algorithm_id": "a"}
    assert uploaded["public_mother_eligible"] is False
    asset_id = uploaded["asset_id"]
    with pytest.raises(HTTPException) as blocked:
        platform._ready_ultralytics_mother_model("p", f"asset:{asset_id}", algorithm_a)
    assert blocked.value.detail["code"] == "TRAINING_MOTHER_MODEL_NOT_VERIFIED"
    mother_model_assets.put_asset(tmp_path, {
        "asset_id": asset_id, "validation_status": "VERIFIED", "trainable": True,
    })
    assert platform._ready_ultralytics_mother_model(
        "p", f"asset:{asset_id}", algorithm_a) == str(uploaded["path"])
    with pytest.raises(HTTPException) as blocked:
        platform._ready_ultralytics_mother_model("p", f"asset:{asset_id}", algorithm_b)
    assert blocked.value.detail["code"] == "TRAINING_ALGORITHM_PT_SCOPE_REQUIRED"
    options = platform.training_options("p", "a")
    models = options["targets"][0]["base_models"]
    assert any(row.get("asset_id") == asset_id and row.get("trainable") is True
               and row.get("source") == "algorithm_upload" for row in models)
    # The same asset never becomes a public mother model.
    with pytest.raises(HTTPException) as blocked:
        _upload(platform, "copied-again.pt", payload)
    assert blocked.value.status_code == 409


def test_local_first_training_requires_a_public_mother_model(tmp_path, monkeypatch):
    import app as platform
    from platform_core import mother_model_assets

    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    monkeypatch.setattr(platform, "get_active_ultralytics_env", lambda: {})
    _save_project_algorithms(tmp_path, [
        {"id": "local", "name": "本地算法", "source_type": "LOCAL", "versions": []},
        {"id": "a", "name": "外部A", "source_type": "EXTERNAL_IMPORT", "versions": []},
    ])
    local_algorithm = {"id": "local", "source_type": "LOCAL", "versions": []}
    public = _upload(platform, "public.pt", b"public-mother-model" * 128)
    mother_model_assets.put_asset(tmp_path, {
        "asset_id": public["asset_id"], "validation_status": "VERIFIED", "trainable": True,
    })
    assert platform._ready_ultralytics_mother_model(
        "p", f"asset:{public['asset_id']}", local_algorithm) == str(public["path"])

    scoped = _scoped_upload(platform, "scoped.pt", b"algorithm-owned" * 128, "p", "a")
    mother_model_assets.put_asset(tmp_path, {
        "asset_id": scoped["asset_id"], "validation_status": "VERIFIED", "trainable": True,
    })
    with pytest.raises(HTTPException) as blocked:
        platform._ready_ultralytics_mother_model(
            "p", f"asset:{scoped['asset_id']}", local_algorithm)
    assert blocked.value.detail["code"] == "TRAINING_MOTHER_MODEL_NOT_PUBLIC"
    # A local algorithm's public options never contain the scoped asset.
    options = platform.training_options("p", "local")
    values = {row.get("value") for target in options["targets"] for row in target["base_models"]}
    assert f"asset:{scoped['asset_id']}" not in values


def test_discovery_registration_rejects_an_external_pt_identity(tmp_path):
    from platform_core import mother_model_assets

    payload = b"discovered-external-pt" * 128
    digest = hashlib.sha256(payload).hexdigest()
    _save_project_algorithms(tmp_path, [{
        "id": "a", "name": "新畅联算法", "source_type": "EXTERNAL_IMPORT",
        "versions": [{"id": "v1", "pretrained_sha256": digest, "pretrained_ready": True}],
    }])
    outside = tmp_path / "outside" / "best.pt"
    outside.parent.mkdir()
    outside.write_bytes(payload)
    candidate = {"path": str(outside), "size_bytes": len(payload), "candidate_id": "scan-1"}
    with pytest.raises(mother_model_assets.MotherModelDiscoveryError) as blocked:
        mother_model_assets.import_discovered_asset(tmp_path, candidate, verify_official=False)
    assert blocked.value.status == 409
    assert not list((tmp_path / "models").glob("discovered-*.pt"))


def test_scoped_upload_is_refused_when_the_algorithm_already_has_versions(tmp_path, monkeypatch):
    import app as platform

    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    _save_project_algorithms(tmp_path, [{
        "id": "a", "name": "已有版本", "source_type": "EXTERNAL_IMPORT",
        "versions": [{"id": "v1", "version_name": "v1", "pretrained_sha256": "a" * 64}],
    }])
    with pytest.raises(HTTPException) as blocked:
        _scoped_upload(platform, "own.pt", b"owned-pt" * 128, "p", "a")
    assert blocked.value.status_code == 409
    assert "已有历史版本" in str(blocked.value.detail)
