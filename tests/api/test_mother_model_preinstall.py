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


def test_official_mother_identity_and_class_metadata_reach_training_options(tmp_path, monkeypatch):
    import app as platform
    from platform_core import mother_model_assets

    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    monkeypatch.setattr(platform, "get_active_ultralytics_env", lambda: {})
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("archive/data.pkl", b"official-projection-checkpoint" * 90)
    payload = buffer.getvalue()
    monkeypatch.setattr(
        mother_model_assets, "_OFFICIAL_YOLO11_DETECT",
        {"yolo11n.pt": (len(payload), hashlib.sha256(payload).hexdigest())},
    )
    uploaded = _upload(platform, "yolo11n.pt", payload)
    assert uploaded["validation_status"] == "VERIFIED"

    # The scheduler/Agent projection reads the same owner function, so only the
    # local target is asserted here; both must carry the official evidence.
    owner_rows = platform._prepared_mother_model_rows()
    owner_row = next(row for row in owner_rows if row.get("asset_id") == uploaded["asset_id"])
    assert owner_row["verification_method"] == "official_release_sha256"
    assert owner_row["validation_status"] == "VERIFIED"
    assert owner_row["trainable"] is True
    assert owner_row["public_mother_eligible"] is True
    assert owner_row["nc"] == 80 and len(owner_row["names"]) == 80

    options = platform.training_options()
    local = next(target for target in options["targets"] if target["id"] == "local_ultralytics")
    projected = next(row for row in local["base_models"] if row.get("asset_id") == uploaded["asset_id"])
    assert projected["verification_method"] == "official_release_sha256"
    assert projected["validation_status"] == "VERIFIED"
    assert projected["trainable"] is True
    assert projected["public_mother_eligible"] is True
    assert projected["nc"] == 80 and len(projected["names"]) == 80


def test_third_party_file_named_like_an_official_weight_stays_unverified(tmp_path, monkeypatch):
    import app as platform

    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    monkeypatch.setattr(platform, "get_active_ultralytics_env", lambda: {})
    monkeypatch.setattr(platform, "_discovery_cache", lambda: None)
    uploaded = _upload(platform, "yolo11n.pt", b"third-party-bytes-disguised" * 160)
    stored = next(
        row for row in platform.list_mother_model_assets()["items"]
        if row["asset_id"] == uploaded["asset_id"]
    )
    assert stored.get("verification_method") != "official_release_sha256"
    rows = [
        row for target in platform.training_options()["targets"]
        for row in target.get("base_models", [])
    ]
    projected = next(row for row in rows if row.get("asset_id") == uploaded["asset_id"])
    assert projected.get("verification_method") != "official_release_sha256"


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


def test_external_without_versions_uses_public_mother_and_scoped_pt_stays_owned(tmp_path, monkeypatch):
    import app as platform
    from platform_core import mother_model_assets

    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    monkeypatch.setattr(platform, "get_active_ultralytics_env", lambda: {})
    monkeypatch.setattr(platform, "_auth_test_bypass_enabled", lambda: False)
    monkeypatch.setattr(platform, "list_projects", lambda: [{"id": "p"}])
    platform.write_json(tmp_path / "projects" / "p" / "meta.json", {"id": "p", "name": "隔离项目"})
    _save_project_algorithms(tmp_path, [
        {"id": "a", "name": "外部A", "source_type": "EXTERNAL_IMPORT", "versions": []},
        {"id": "b", "name": "外部B", "source_type": "EXTERNAL_IMPORT", "versions": []},
    ])
    algorithm_a = {"id": "a", "name": "外部A", "source_type": "EXTERNAL_IMPORT", "versions": []}
    algorithm_b = {"id": "b", "name": "外部B", "source_type": "EXTERNAL_IMPORT", "versions": []}
    public_payload = b"external-first-public-mother" * 128
    public = _upload(platform, "public-first.pt", public_payload)
    mother_model_assets.put_asset(tmp_path, {
        "asset_id": public["asset_id"], "validation_status": "VERIFIED", "trainable": True,
    })
    assert platform._ready_ultralytics_mother_model(
        "p", f"asset:{public['asset_id']}", algorithm_a) == str(public["path"])
    assert platform._ready_ultralytics_mother_model(
        "p", f"asset:{public['asset_id']}", algorithm_b) == str(public["path"])
    options = platform.training_options("p", "a")
    public_rows = [row for target in options["targets"] for row in target.get("base_models", [])]
    assert any(row.get("asset_id") == public["asset_id"] for row in public_rows)
    assert not any(row.get("source") == "algorithm_upload" for row in public_rows)

    payload = b"algorithm-owned-pt" * 128
    uploaded = _scoped_upload(platform, "own.pt", payload, "p", "a")
    assert uploaded["algorithm_scope"] == {"project_id": "p", "algorithm_id": "a"}
    assert uploaded["public_mother_eligible"] is False
    asset_id = uploaded["asset_id"]
    with pytest.raises(HTTPException) as blocked:
        platform._ready_ultralytics_mother_model("p", f"asset:{asset_id}", algorithm_a)
    assert blocked.value.detail["code"] == "TRAINING_MOTHER_MODEL_NOT_VERIFIED"
    assert all(not row.get("algorithm_base_models") for row in platform.training_options("p", "a")["targets"])
    mother_model_assets.put_asset(tmp_path, {
        "asset_id": asset_id, "validation_status": "VERIFIED", "trainable": True,
    })
    assert platform._ready_ultralytics_mother_model(
        "p", f"asset:{asset_id}", algorithm_a) == str(uploaded["path"])
    with pytest.raises(HTTPException) as blocked:
        platform._ready_ultralytics_mother_model("p", f"asset:{asset_id}", algorithm_b)
    assert blocked.value.detail["code"] == "TRAINING_ALGORITHM_PT_SCOPE_REQUIRED"
    # A scoped PT is still never offered as a public first-training option.
    options = platform.training_options("p", "a")
    models = options["targets"][0]["base_models"]
    assert not any(row.get("source") == "algorithm_upload" for row in models)
    assert any(row.get("asset_id") == public["asset_id"] for row in models)
    assert [row["asset_id"] for row in options["targets"][0]["algorithm_base_models"]] == [asset_id]
    assert all(not row.get("algorithm_base_models") for row in platform.training_options("p", "b")["targets"])
    monkeypatch.setattr(platform, "list_projects", lambda: [{"id": "another-project"}])
    assert all(not row.get("algorithm_base_models") for row in platform.training_options("p", "a")["targets"])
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
    assert blocked.value.detail["code"] == "TRAINING_ALGORITHM_PT_SCOPE_REQUIRED"
    # A local algorithm's public options never contain the scoped asset.
    options = platform.training_options("p", "local")
    values = {row.get("value") for target in options["targets"] for row in target["base_models"]}
    assert f"asset:{scoped['asset_id']}" not in values
    assert all(not row.get("algorithm_base_models") for row in options["targets"])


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


def test_scoped_upload_is_idempotent_and_never_rebinds_another_algorithm(tmp_path, monkeypatch):
    import app as platform

    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    _save_project_algorithms(tmp_path, [
        {"id": "a", "name": "外部A", "source_type": "EXTERNAL_IMPORT", "versions": []},
        {"id": "b", "name": "外部B", "source_type": "EXTERNAL_IMPORT", "versions": []},
    ])
    payload = b"scoped-idempotent-pt" * 128
    digest = hashlib.sha256(payload).hexdigest()
    first = _scoped_upload(platform, "first.pt", payload, "p", "a")
    second = _scoped_upload(platform, "second.pt", payload, "p", "a")
    assert second["asset_id"] == first["asset_id"]
    assert second["idempotent"] is True
    assert second["algorithm_scope"] == {"project_id": "p", "algorithm_id": "a"}
    assert not (tmp_path / "projects" / "p" / "algorithms" / "a" / "uploaded_pt" / "second.pt").exists()
    with pytest.raises(HTTPException) as blocked:
        _scoped_upload(platform, "third.pt", payload, "p", "b")
    assert blocked.value.status_code == 409
    assert not (tmp_path / "projects" / "p" / "algorithms" / "b" / "uploaded_pt" / "third.pt").exists()
    rows = [row for row in platform.list_mother_model_assets()["items"]
            if row.get("sha256") == digest]
    assert len(rows) == 1
    assert rows[0]["algorithm_scope"] == {"project_id": "p", "algorithm_id": "a"}


def test_public_and_scoped_identity_cannot_be_converted(tmp_path, monkeypatch):
    import app as platform

    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    _save_project_algorithms(tmp_path, [
        {"id": "a", "name": "外部A", "source_type": "EXTERNAL_IMPORT", "versions": []},
    ])
    public_payload = b"public-identity" * 128
    public = _upload(platform, "public.pt", public_payload)
    with pytest.raises(HTTPException) as blocked:
        _scoped_upload(platform, "as-scoped.pt", public_payload, "p", "a")
    assert blocked.value.status_code == 409

    scoped_payload = b"scoped-identity" * 128
    scoped = _scoped_upload(platform, "own.pt", scoped_payload, "p", "a")
    with pytest.raises(HTTPException) as blocked:
        _upload(platform, "as-public.pt", scoped_payload)
    assert blocked.value.status_code == 409
    assert not (tmp_path / "models" / "as-public.pt").exists()
    assert scoped["asset_id"] != public["asset_id"]


def test_same_filename_different_algorithm_and_content_stays_distinct(tmp_path, monkeypatch):
    import app as platform

    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    _save_project_algorithms(tmp_path, [
        {"id": "a", "name": "外部A", "source_type": "EXTERNAL_IMPORT", "versions": []},
        {"id": "b", "name": "外部B", "source_type": "EXTERNAL_IMPORT", "versions": []},
    ])
    first = _scoped_upload(platform, "best.pt", b"algorithm-a-best" * 128, "p", "a")
    second = _scoped_upload(platform, "best.pt", b"algorithm-b-best" * 128, "p", "b")
    assert first["asset_id"] != second["asset_id"]
    assert first["path"] != second["path"]
    assert first["algorithm_scope"] == {"project_id": "p", "algorithm_id": "a"}
    assert second["algorithm_scope"] == {"project_id": "p", "algorithm_id": "b"}


def test_concurrent_scoped_identity_has_exactly_one_owner(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    import app as platform

    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    _save_project_algorithms(tmp_path, [
        {"id": "a", "name": "外部A", "source_type": "EXTERNAL_IMPORT", "versions": []},
        {"id": "b", "name": "外部B", "source_type": "EXTERNAL_IMPORT", "versions": []},
    ])
    payload = b"concurrent-scoped-identity" * 128

    def attempt(algorithm_id):
        try:
            return ("ok", _scoped_upload(platform, f"{algorithm_id}.pt", payload, "p", algorithm_id))
        except HTTPException as error:
            return ("conflict", error)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, ["a", "b"]))
    successes = [value for state, value in results if state == "ok"]
    conflicts = [value for state, value in results if state == "conflict"]
    assert len(successes) == 1 and len(conflicts) == 1
    assert conflicts[0].status_code == 409
    winner = successes[0]
    rows = [row for row in platform.list_mother_model_assets()["items"]
            if row.get("sha256") == winner["sha256"]]
    assert len(rows) == 1
    assert rows[0]["algorithm_scope"]["algorithm_id"] == winner["algorithm_scope"]["algorithm_id"]
    for algorithm_id in ("a", "b"):
        directory = tmp_path / "projects" / "p" / "algorithms" / algorithm_id / "uploaded_pt"
        files = list(directory.glob("*.pt")) if directory.is_dir() else []
        if algorithm_id != winner["algorithm_scope"]["algorithm_id"]:
            assert files == []


def test_external_pt_identity_revokes_an_old_public_licence(tmp_path, monkeypatch):
    import app as platform
    from platform_core import mother_model_assets

    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    _save_project_algorithms(tmp_path, [
        {"id": "local", "name": "本地算法", "source_type": "LOCAL", "versions": []},
    ])
    local_algorithm = {"id": "local", "source_type": "LOCAL", "versions": []}
    payload = b"late-external-conflict" * 128
    digest = hashlib.sha256(payload).hexdigest()
    uploaded = _upload(platform, "public.pt", payload)
    mother_model_assets.put_asset(tmp_path, {
        "asset_id": uploaded["asset_id"], "validation_status": "VERIFIED", "trainable": True,
    })
    assert platform._ready_ultralytics_mother_model(
        "p", f"asset:{uploaded['asset_id']}", local_algorithm) == str(uploaded["path"])

    # The same bytes later become a 新畅联 business PT; the formal sync owner
    # revokes the old public licence.
    _save_project_algorithms(tmp_path, [
        {"id": "local", "name": "本地算法", "source_type": "LOCAL", "versions": []},
        {"id": "ext", "name": "外部", "source_type": "EXTERNAL_IMPORT",
         "versions": [{"id": "ev1", "pretrained_sha256": digest, "pretrained_ready": True}]},
    ])
    invalidated = mother_model_assets.invalidate_public_mother_model_identity(tmp_path, digest)
    assert invalidated == 1
    with pytest.raises(HTTPException) as blocked:
        platform._ready_ultralytics_mother_model(
            "p", f"asset:{uploaded['asset_id']}", local_algorithm)
    assert blocked.value.detail["code"] == "TRAINING_MOTHER_MODEL_NOT_PUBLIC"
    stored = mother_model_assets.get_asset(tmp_path, uploaded["asset_id"])
    assert stored["public_mother_eligible"] is False
    with pytest.raises(HTTPException) as renamed:
        _upload(platform, "renamed.pt", payload)
    assert renamed.value.status_code == 409
    options = platform.training_options("p", "local")
    values = {row.get("value") for target in options["targets"] for row in target["base_models"]}
    assert f"asset:{uploaded['asset_id']}" not in values


def test_unreadable_project_root_saves_a_pending_asset(tmp_path, monkeypatch):
    import app as platform

    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    (tmp_path / "projects").write_bytes(b"not a directory")
    uploaded = _upload(platform, "unproven.pt", b"unproven-identity" * 128)
    assert uploaded["ok"] is True
    assert uploaded["pending_public"] is True
    assert uploaded["public_mother_eligible"] is False
    assert uploaded["public_mother_code"] == "PUBLIC_ELIGIBILITY_UNPROVEN"


def test_missing_project_root_does_not_block_a_normal_upload(tmp_path, monkeypatch):
    import app as platform

    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    uploaded = _upload(platform, "normal.pt", b"normal-public-model" * 128)
    assert uploaded["public_mother_eligible"] is True


def test_missing_artifact_without_persisted_digest_is_saved_but_not_trainable(tmp_path, monkeypatch):
    import app as platform

    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    payload = b"missing-artifact-same-size" * 128
    _save_project_algorithms(tmp_path, [
        {"id": "local", "name": "本地算法", "source_type": "LOCAL", "versions": [
            {"id": "lv1", "stored_path": str(tmp_path / "missing-best.pt"),
             "size_mb": round(len(payload) / 1024 / 1024, 4)},
        ]},
    ])
    uploaded = _upload(platform, "candidate.pt", payload)
    assert uploaded["pending_public"] is True
    assert uploaded["public_mother_eligible"] is False
    assert uploaded["public_unproven_versions"][0]["version_id"] == "lv1"
    from platform_core import mother_model_assets
    mother_model_assets.put_asset(tmp_path, {
        "asset_id": uploaded["asset_id"], "validation_status": "VERIFIED", "trainable": True,
    })
    with pytest.raises(HTTPException) as blocked:
        platform._ready_ultralytics_mother_model(
            "p", f"asset:{uploaded['asset_id']}",
            {"id": "local", "source_type": "LOCAL", "versions": []},
        )
    assert blocked.value.detail["code"] == "TRAINING_MOTHER_MODEL_NOT_PUBLIC"


def test_persisted_artifact_digest_rejects_without_reading_the_file(tmp_path, monkeypatch):
    import app as platform

    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    payload = b"persisted-artifact-digest" * 128
    digest = hashlib.sha256(payload).hexdigest()
    _save_project_algorithms(tmp_path, [
        {"id": "local", "name": "本地算法", "source_type": "LOCAL", "versions": [
            {"id": "lv1", "sha256": digest, "stored_path": str(tmp_path / "already-missing.pt")},
        ]},
    ])
    with pytest.raises(HTTPException) as blocked:
        _upload(platform, "candidate.pt", payload)
    assert blocked.value.status_code == 409


def test_official_pinned_identity_stays_public_even_if_copied(tmp_path, monkeypatch):
    import app as platform
    from platform_core import mother_model_assets

    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    payload = b"official-public-identity" * 128
    digest = hashlib.sha256(payload).hexdigest()
    monkeypatch.setattr(mother_model_assets, "_OFFICIAL_YOLO11_DETECT",
                        {"official.pt": (len(payload), digest)})
    _save_project_algorithms(tmp_path, [
        {"id": "ext", "name": "外部", "source_type": "EXTERNAL_IMPORT",
         "versions": [{"id": "ev1", "pretrained_sha256": digest, "pretrained_ready": True}]},
    ])
    uploaded = _upload(platform, "official.pt", payload)
    assert uploaded["public_mother_eligible"] is True


def test_training_options_show_no_mother_candidates_for_algorithms_with_versions(tmp_path, monkeypatch):
    import app as platform
    from platform_core import mother_model_assets

    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    monkeypatch.setattr(platform, "get_active_ultralytics_env", lambda: {})
    public = _upload(platform, "public.pt", b"public-first-training" * 128)
    mother_model_assets.put_asset(tmp_path, {
        "asset_id": public["asset_id"], "validation_status": "VERIFIED", "trainable": True,
    })
    _save_project_algorithms(tmp_path, [
        {"id": "local", "name": "本地已有版本", "source_type": "LOCAL",
         "current_version_id": "lv2", "versions": [
             {"id": "lv2", "version_no": "2", "training_status": "SUCCEEDED",
              "artifact_verified": True, "trainable": True},
         ]},
    ])
    options = platform.training_options("p", "local")
    assert all(not target.get("base_models") for target in options["targets"])
    missing = platform.training_options("p", "missing-algorithm")
    assert all(not target.get("base_models") for target in missing["targets"])


def test_prepare_rechecks_the_registered_mother_model_identity_and_scope(tmp_path, monkeypatch):
    import app as platform
    from platform_core import mother_model_assets
    from platform_core.training_tasks import _assert_prepare_mother_model_identity

    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    _save_project_algorithms(tmp_path, [
        {"id": "local", "name": "本地算法", "source_type": "LOCAL", "versions": []},
        {"id": "a", "name": "外部A", "source_type": "EXTERNAL_IMPORT", "versions": []},
    ])
    local_algorithm = {"id": "local", "source_type": "LOCAL", "versions": []}
    public = _upload(platform, "public.pt", b"prepare-public-mother" * 128)
    mother_model_assets.put_asset(tmp_path, {
        "asset_id": public["asset_id"], "validation_status": "VERIFIED", "trainable": True,
    })
    _assert_prepare_mother_model_identity(
        tmp_path, payload={"project_id": "p"}, algorithm=local_algorithm,
        model_path=str(public["path"]),
    )
    external_algorithm = {"id": "a", "source_type": "EXTERNAL_IMPORT", "versions": []}
    _assert_prepare_mother_model_identity(
        tmp_path, payload={"project_id": "p"}, algorithm=external_algorithm,
        model_path=str(public["path"]),
    )
    with pytest.raises(ValueError):
        _assert_prepare_mother_model_identity(
            tmp_path, payload={"project_id": "p"}, algorithm=local_algorithm,
            model_path=str(tmp_path / "unregistered.pt"),
        )
    scoped = _scoped_upload(platform, "scope.pt", b"prepare-scoped-pt" * 128, "p", "a")
    mother_model_assets.put_asset(tmp_path, {
        "asset_id": scoped["asset_id"], "validation_status": "VERIFIED", "trainable": True,
    })
    with pytest.raises(ValueError):
        _assert_prepare_mother_model_identity(
            tmp_path, payload={"project_id": "p"}, algorithm=local_algorithm,
            model_path=str(scoped["path"]),
        )
    external_algorithm = {"id": "a", "source_type": "EXTERNAL_IMPORT", "versions": []}
    _assert_prepare_mother_model_identity(
        tmp_path, payload={"project_id": "p"}, algorithm=external_algorithm,
        model_path=str(scoped["path"]),
    )
    # Execution uses the task's project as the authoritative owner when the
    # frozen training payload no longer carries a project_id field.
    _assert_prepare_mother_model_identity(
        tmp_path, payload={}, algorithm=external_algorithm,
        model_path=str(scoped["path"]), project_id="p",
    )
    with pytest.raises(ValueError):
        _assert_prepare_mother_model_identity(
            tmp_path, payload={"project_id": "p"}, algorithm=external_algorithm,
            model_path=str(scoped["path"]), project_id="other",
        )


def test_discovery_and_scoped_upload_share_one_identity_owner(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from platform_core import mother_model_assets

    import app as platform

    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    _save_project_algorithms(tmp_path, [
        {"id": "a", "name": "外部A", "source_type": "EXTERNAL_IMPORT", "versions": []},
    ])
    payload = b"scan-and-upload-shared-identity" * 128
    digest = hashlib.sha256(payload).hexdigest()
    outside = tmp_path / "outside" / "best.pt"
    outside.parent.mkdir()
    outside.write_bytes(payload)
    candidate = {"path": str(outside), "size_bytes": len(payload), "candidate_id": "scan-race"}

    def scan():
        try:
            return ("public", mother_model_assets.import_discovered_asset(
                tmp_path, candidate, verify_official=False))
        except mother_model_assets.MotherModelDiscoveryError as error:
            return ("blocked", error)

    def upload():
        try:
            return ("scoped", _scoped_upload(platform, "race.pt", payload, "p", "a"))
        except HTTPException as error:
            return ("blocked", error)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda fn: fn(), [scan, upload]))
    successes = [value for state, value in results if state != "blocked"]
    assert len(successes) == 1, results
    rows = [row for row in platform.list_mother_model_assets()["items"]
            if row.get("sha256") == digest]
    assert len(rows) == 1
    if results[0][0] == "public":
        assert rows[0]["public_mother_eligible"] is True
        assert rows[0]["algorithm_scope"] is None
    else:
        assert rows[0]["public_mother_eligible"] is False
        assert rows[0]["algorithm_scope"] == {"project_id": "p", "algorithm_id": "a"}
        assert not list((tmp_path / "models").glob("discovered-*.pt"))


def test_discovery_registration_is_idempotent_and_keeps_origins(tmp_path):
    from platform_core import mother_model_assets

    payload = b"discovery-idempotent" * 128
    outside = tmp_path / "outside" / "best.pt"
    outside.parent.mkdir()
    outside.write_bytes(payload)
    first = mother_model_assets.import_discovered_asset(tmp_path, {
        "path": str(outside), "size_bytes": len(payload), "candidate_id": "scan-a",
    }, verify_official=False)
    second = mother_model_assets.import_discovered_asset(tmp_path, {
        "path": str(outside), "size_bytes": len(payload), "candidate_id": "scan-b",
    }, verify_official=False)
    assert first["asset_id"] == second["asset_id"]
    assert second["reused"] is True
    asset = mother_model_assets.get_asset(tmp_path, first["asset_id"])
    assert asset["discovery_origins"] == ["scan-a", "scan-b"]
    assert asset["public_mother_eligible"] is True


def test_public_invalidation_marker_blocks_a_stale_public_boolean(tmp_path, monkeypatch):
    from platform_core import mother_model_assets

    import app as platform

    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    _save_project_algorithms(tmp_path, [
        {"id": "local", "name": "本地", "source_type": "LOCAL", "versions": []},
    ])
    payload = b"revoked-public-identity" * 128
    uploaded = _upload(platform, "public.pt", payload)
    mother_model_assets.put_asset(tmp_path, {
        "asset_id": uploaded["asset_id"], "validation_status": "VERIFIED", "trainable": True,
    })
    assert mother_model_assets.invalidate_public_mother_model_identity(
        tmp_path, uploaded["sha256"]) == 1
    # Simulate a stale row update from an older writer: the persistent marker
    # must still block creation and converge the flag.
    mother_model_assets.put_asset(tmp_path, {
        "asset_id": uploaded["asset_id"], "public_mother_eligible": True,
    })
    with pytest.raises(HTTPException) as blocked:
        platform._ready_ultralytics_mother_model(
            "p", f"asset:{uploaded['asset_id']}",
            {"id": "local", "source_type": "LOCAL", "versions": []},
        )
    assert blocked.value.detail["code"] == "TRAINING_MOTHER_MODEL_NOT_PUBLIC"
    assert mother_model_assets.get_asset(tmp_path, uploaded["asset_id"])["public_mother_eligible"] is False
    assert not any(row.get("asset_id") == uploaded["asset_id"]
                   for target in platform.training_options("p", "local")["targets"]
                   for row in target.get("base_models", []))


def test_public_invalidation_racing_with_upload_never_restores_public(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from platform_core import mother_model_assets

    import app as platform

    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    payload = b"upload-revoke-race" * 128
    digest = hashlib.sha256(payload).hexdigest()

    def upload():
        try:
            return ("uploaded", _upload(platform, "race-public.pt", payload))
        except HTTPException as error:
            return ("blocked", error)

    def revoke():
        return ("revoked", mother_model_assets.invalidate_public_mother_model_identity(tmp_path, digest))

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda fn: fn(), [upload, revoke]))
    state, value = results[0]
    assert state == "blocked" or value["public_mother_eligible"] is True
    rows = [row for row in mother_model_assets.list_assets(tmp_path)
            if row.get("sha256") == digest]
    assert not [row for row in rows if row.get("public_mother_eligible") is True]
    assert mother_model_assets.public_mother_model_identity_conflict(tmp_path, digest)


def test_invalidation_failure_is_not_silently_ignored(tmp_path, monkeypatch):
    from platform_core import external_algorithm_platform, mother_model_assets

    payload = b"revocation-failure" * 128
    digest = hashlib.sha256(payload).hexdigest()
    service = object.__new__(external_algorithm_platform.ExternalAlgorithmPlatformService)
    service.data_dir = tmp_path

    def broken_marker(*_args, **_kwargs):
        raise OSError("marker store unavailable")

    monkeypatch.setattr(mother_model_assets, "_write_public_invalidation_marker", broken_marker)
    with pytest.raises(HTTPException) as blocked:
        service._invalidate_public_identity({"pretrained_sha256": digest})
    assert blocked.value.status_code == 409
    assert "PUBLIC_IDENTITY_REVOCATION_FAILED" in str(blocked.value.detail)


def test_official_pinned_identity_is_explicitly_exempt_from_invalidation(tmp_path, monkeypatch):
    from platform_core import mother_model_assets

    import app as platform

    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    payload = b"official-pinned-content" * 128
    digest = hashlib.sha256(payload).hexdigest()
    monkeypatch.setattr(mother_model_assets, "_OFFICIAL_YOLO11_DETECT",
                        {"official.pt": (len(payload), digest)})
    uploaded = _upload(platform, "official.pt", payload)
    mother_model_assets.put_asset(tmp_path, {
        "asset_id": uploaded["asset_id"], "validation_status": "VERIFIED", "trainable": True,
    })
    assert mother_model_assets.invalidate_public_mother_model_identity(tmp_path, digest) == 0
    assert mother_model_assets.get_asset(tmp_path, uploaded["asset_id"])["public_mother_eligible"] is True
    assert mother_model_assets.public_mother_model_identity_conflict(tmp_path, digest) is None


def test_reverification_cannot_restore_a_licence_revoked_during_the_probe(tmp_path, monkeypatch):
    from platform_core import mother_model_assets

    payload = b"reverify-race" * 128
    digest = hashlib.sha256(payload).hexdigest()
    path = tmp_path / "models" / "reverify.pt"
    path.parent.mkdir(parents=True)
    path.write_bytes(payload)
    asset = mother_model_assets.initial_asset(tmp_path, path, digest, source="upload")
    mother_model_assets.put_asset(tmp_path, {
        "asset_id": asset["asset_id"], "name": path.name, "path": str(path.resolve()),
        "size_bytes": len(payload), "sha256": digest, "validation_status": "FOUND",
        "trainable": False, "public_mother_eligible": True, "algorithm_scope": None,
    })

    def verified_with_concurrent_revoke(*_args, **_kwargs):
        mother_model_assets.invalidate_public_mother_model_identity(tmp_path, digest)
        return {"validation_status": "VERIFIED", "trainable": True, "validation_error": ""}

    monkeypatch.setattr(mother_model_assets, "verify_checkpoint_in_sandbox", verified_with_concurrent_revoke)
    result = mother_model_assets.verify_registered_asset(tmp_path, asset["asset_id"])
    assert result["validation_status"] == "VERIFIED"
    assert result["public_mother_eligible"] is False
    assert mother_model_assets.public_mother_model_identity_conflict(tmp_path, digest)


def test_real_file_with_different_size_is_not_an_unproven_identity(tmp_path, monkeypatch):
    import app as platform

    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    history = tmp_path / "history-best.pt"
    history.write_bytes(b"a-real-historical-model-with-a-different-size")
    _save_project_algorithms(tmp_path, [{
        "id": "local", "name": "本地算法", "source_type": "LOCAL",
        "versions": [{"id": "lv1", "stored_path": str(history), "model_name": history.name}],
    }])
    uploaded = _upload(platform, "custom.pt", b"custom-model" * 128)
    assert uploaded["public_mother_eligible"] is True
    assert uploaded["pending_public"] is False


def test_external_version_without_local_digest_is_not_unknown_local_training(tmp_path, monkeypatch):
    import app as platform

    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    _save_project_algorithms(tmp_path, [{
        "id": "external", "name": "新畅联算法", "source_type": "EXTERNAL_IMPORT",
        "versions": [{
            "id": "ev1", "version_name": "v1", "model_origin": "external_import",
            "pretrained_eligible": True, "pretrained_ready": False,
            "pretrained_model_path": "", "size_mb": 0,
        }],
    }])
    uploaded = _upload(platform, "custom.pt", b"custom-external-unrelated" * 128)
    assert uploaded["public_mother_eligible"] is True


def test_failed_or_cancelled_version_without_artifact_does_not_block(tmp_path, monkeypatch):
    import app as platform

    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    _save_project_algorithms(tmp_path, [{
        "id": "local", "name": "本地算法", "source_type": "LOCAL",
        "versions": [
            {"id": "failed", "training_status": "FAILED", "stored_path": "", "size_mb": 0},
            {"id": "cancelled", "training_status": "CANCELLED", "stored_path": "", "size_mb": 0},
        ],
    }])
    uploaded = _upload(platform, "custom.pt", b"custom-after-failures" * 128)
    assert uploaded["public_mother_eligible"] is True


def test_registered_original_model_artifact_proves_a_different_identity(tmp_path, monkeypatch):
    from platform_core.model_artifacts import ModelArtifactRepository

    import app as platform

    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    other = tmp_path / "other-artifact.pt"
    other.write_bytes(b"registered-original-artifact")
    other_sha = hashlib.sha256(other.read_bytes()).hexdigest()
    _save_project_algorithms(tmp_path, [{
        "id": "local", "name": "本地算法", "source_type": "LOCAL",
        "versions": [{"id": "lv1", "stored_path": "", "size_mb": 0}],
    }])
    repository = ModelArtifactRepository(tmp_path)
    repository.upsert({
        "artifact_id": "artifact-original-1", "project_id": "p",
        "algorithm_id": "local", "version_id": "lv1",
        "artifact_kind": "original", "target": "original",
        "file_name": other.name, "source_path": str(other),
        "sha256": other_sha, "size_bytes": other.stat().st_size, "metadata": {},
    })
    uploaded = _upload(platform, "custom.pt", b"custom-artifact-unrelated" * 128)
    assert uploaded["public_mother_eligible"] is True


def test_backfill_version_digest_from_a_real_file_is_idempotent(tmp_path):
    from platform_core import mother_model_assets
    from platform_core.algorithms import list_algorithms

    model = tmp_path / "projects" / "p" / "algorithms" / "local" / "real-version.pt"
    model.parent.mkdir(parents=True)
    model.write_bytes(b"real-version-file" * 64)
    _save_project_algorithms(tmp_path, [{
        "id": "local", "name": "本地算法", "source_type": "LOCAL",
        "versions": [{"id": "lv1", "stored_path": str(model)}],
    }])
    first = mother_model_assets.backfill_version_artifact_digest(
        tmp_path, project_id="p", algorithm_id="local", version_id="lv1",
    )
    second = mother_model_assets.backfill_version_artifact_digest(
        tmp_path, project_id="p", algorithm_id="local", version_id="lv1",
    )
    assert first["changed"] is True
    assert second["changed"] is False
    version = list_algorithms(tmp_path / "projects" / "p" / "algorithms.json")[0]["versions"][0]
    assert version["sha256"] == hashlib.sha256(model.read_bytes()).hexdigest()
    assert version["size_bytes"] == model.stat().st_size


def test_pending_asset_can_be_restored_after_artifact_evidence(tmp_path, monkeypatch):
    from platform_core.model_artifacts import ModelArtifactRepository

    import app as platform

    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    _save_project_algorithms(tmp_path, [{
        "id": "local", "name": "本地算法", "source_type": "LOCAL",
        "versions": [{"id": "lv1", "stored_path": "", "size_mb": 0, "job_id": "train-pending"}],
    }])
    uploaded = _upload(platform, "custom.pt", b"pending-public-model" * 128)
    assert uploaded["pending_public"] is True
    other = tmp_path / "artifact.pt"
    other.write_bytes(b"registered-different-artifact")
    repository = ModelArtifactRepository(tmp_path)
    repository.upsert({
        "artifact_id": "artifact-original-2", "project_id": "p",
        "algorithm_id": "local", "version_id": "lv1",
        "artifact_kind": "original", "target": "original",
        "file_name": other.name, "source_path": str(other),
        "sha256": hashlib.sha256(other.read_bytes()).hexdigest(),
        "size_bytes": other.stat().st_size, "metadata": {},
    })
    result = platform._runtime_catalog_service().recheck_mother_model_public_eligibility(
        uploaded["asset_id"], backfill=False,
    )
    assert result["public_mother_eligible"] is True
    rows = [row for row in platform.list_mother_model_assets()["items"]
            if row.get("sha256") == uploaded["sha256"]]
    assert len(rows) == 1


def test_same_sha_rename_reuses_one_public_asset(tmp_path, monkeypatch):
    import app as platform

    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    payload = b"renamed-public-identity" * 128
    digest = hashlib.sha256(payload).hexdigest()
    first = _upload(platform, "original.pt", payload)
    second = _upload(platform, "renamed.pt", payload)
    assert second["asset_id"] == first["asset_id"]
    assert second["idempotent"] is True
    assert not (tmp_path / "models" / "renamed.pt").exists()
    rows = [row for row in platform.list_mother_model_assets()["items"]
            if row.get("sha256") == digest]
    assert len(rows) == 1


def test_external_known_weights_without_local_path_do_not_block(tmp_path, monkeypatch):
    import app as platform

    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    _save_project_algorithms(tmp_path, [{
        "id": "external", "name": "新畅联算法", "source_type": "EXTERNAL_IMPORT",
        "versions": [{
            "id": "ev1", "model_origin": "external_import", "pretrained_eligible": True,
            "external_weights": [
                {"weight_id": "w1", "file_sha256": "1" * 64, "file_size": 123},
                {"weight_id": "w2", "file_sha256": "2" * 64, "file_size": 456},
            ],
        }],
    }])
    uploaded = _upload(platform, "custom.pt", b"custom-external-known" * 128)
    assert uploaded["public_mother_eligible"] is True


def test_external_unknown_weight_is_not_masked_by_other_weights(tmp_path, monkeypatch):
    import app as platform

    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    _save_project_algorithms(tmp_path, [{
        "id": "external", "name": "新畅联算法", "source_type": "EXTERNAL_IMPORT",
        "versions": [{
            "id": "ev1", "model_origin": "external_import", "pretrained_eligible": True,
            "external_weights": [
                {"weight_id": "w1", "file_sha256": "1" * 64, "file_size": 123},
                {"weight_id": "w2", "file_name": "best.pt", "file_size": 123},
            ],
        }],
    }])
    uploaded = _upload(platform, "custom.pt", b"custom-external-unknown" * 128)
    assert uploaded["pending_public"] is True
    assert uploaded["public_mother_eligible"] is False
    assert "外部权重" in uploaded["public_mother_detail"]


def test_backfill_refuses_best_last_without_official_stored_path(tmp_path):
    from platform_core import mother_model_assets
    from platform_core.algorithms import list_algorithms

    best = tmp_path / "projects" / "p" / "best.pt"
    last = tmp_path / "projects" / "p" / "last.pt"
    best.parent.mkdir(parents=True)
    best.write_bytes(b"best-version-output")
    last.write_bytes(b"last-version-output")
    _save_project_algorithms(tmp_path, [{
        "id": "local", "name": "本地算法", "source_type": "LOCAL",
        "versions": [{"id": "lv1", "best_path": str(best), "last_path": str(last)}],
    }])
    with pytest.raises(mother_model_assets.MotherModelDiscoveryError):
        mother_model_assets.backfill_version_artifact_digest(
            tmp_path, project_id="p", algorithm_id="local", version_id="lv1",
        )
    version = list_algorithms(tmp_path / "projects" / "p" / "algorithms.json")[0]["versions"][0]
    assert not version.get("sha256") and not version.get("model_sha256")


def test_backfill_external_records_pretrained_identity_only(tmp_path):
    from platform_core import mother_model_assets
    from platform_core.algorithms import list_algorithms

    model = tmp_path / "projects" / "p" / "external.pt"
    model.parent.mkdir(parents=True)
    model.write_bytes(b"external-pretrained-file" * 64)
    _save_project_algorithms(tmp_path, [{
        "id": "external", "name": "新畅联算法", "source_type": "EXTERNAL_IMPORT",
        "versions": [{
            "id": "ev1", "model_origin": "external_import", "pretrained_eligible": True,
            "pretrained_model_path": str(model),
            "external_weights": [{
                "weight_id": "w1", "local_path": str(model),
                "file_sha256": hashlib.sha256(model.read_bytes()).hexdigest(),
            }],
        }],
    }])
    result = mother_model_assets.backfill_version_artifact_digest(
        tmp_path, project_id="p", algorithm_id="external", version_id="ev1",
    )
    assert result["identity_kind"] == "external_weight"
    assert result["weight_id"] == "w1"
    version = list_algorithms(tmp_path / "projects" / "p" / "algorithms.json")[0]["versions"][0]
    assert version["pretrained_sha256"] == hashlib.sha256(model.read_bytes()).hexdigest()
    assert version["pretrained_size_bytes"] == model.stat().st_size
    assert version["external_weights"][0]["local_sha256"] == version["pretrained_sha256"]
    assert not version.get("sha256")


def test_backfill_never_overwrites_an_existing_trusted_digest(tmp_path):
    from platform_core import mother_model_assets
    from platform_core.algorithms import list_algorithms

    model = tmp_path / "projects" / "p" / "actual.pt"
    model.parent.mkdir(parents=True)
    model.write_bytes(b"actual-file-content")
    trusted = "a" * 64
    _save_project_algorithms(tmp_path, [{
        "id": "local", "name": "本地算法", "source_type": "LOCAL",
        "versions": [{"id": "lv1", "stored_path": str(model), "sha256": trusted,
                      "size_bytes": model.stat().st_size}],
    }])
    result = mother_model_assets.backfill_version_artifact_digest(
        tmp_path, project_id="p", algorithm_id="local", version_id="lv1",
    )
    assert result["changed"] is False
    version = list_algorithms(tmp_path / "projects" / "p" / "algorithms.json")[0]["versions"][0]
    assert version["sha256"] == trusted


def test_different_size_file_does_not_mask_an_external_weight_conflict(tmp_path, monkeypatch):
    import app as platform

    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    payload = b"same-as-external-weight" * 128
    digest = hashlib.sha256(payload).hexdigest()
    different = tmp_path / "projects" / "p" / "different.pt"
    different.parent.mkdir(parents=True)
    different.write_bytes(b"clearly-a-different-size")
    _save_project_algorithms(tmp_path, [{
        "id": "external", "name": "新畅联算法", "source_type": "EXTERNAL_IMPORT",
        "versions": [{
            "id": "ev1", "model_origin": "external_import", "pretrained_eligible": True,
            "stored_path": str(different),
            "external_weights": [{"weight_id": "w1", "file_sha256": digest, "file_size": len(payload)}],
        }],
    }])
    with pytest.raises(HTTPException) as blocked:
        _upload(platform, "candidate.pt", payload)
    assert blocked.value.status_code == 409
    assert "新畅联" in str(blocked.value.detail)


def test_failed_task_with_checkpoint_receipt_stays_pending(tmp_path, monkeypatch):
    import app as platform

    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    job = tmp_path / "projects" / "p" / "jobs" / "train-failed" / "job.json"
    job.parent.mkdir(parents=True)
    job.write_text('{"status":"failed","best_path":"best.pt"}', encoding="utf-8")
    _save_project_algorithms(tmp_path, [{
        "id": "local", "name": "本地算法", "source_type": "LOCAL",
        "versions": [{"id": "lv1", "training_status": "FAILED",
                      "job_id": "train-failed", "stored_path": "", "size_mb": 0}],
    }])
    uploaded = _upload(platform, "candidate.pt", b"failed-task-checkpoint" * 128)
    assert uploaded["pending_public"] is True
    assert uploaded["public_mother_eligible"] is False
    assert "任务回执" in uploaded["public_mother_detail"]


def test_external_weight_with_verified_exact_size_different_is_excluded(tmp_path, monkeypatch):
    import app as platform

    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    _save_project_algorithms(tmp_path, [{
        "id": "external", "name": "新畅联算法", "source_type": "EXTERNAL_IMPORT",
        "versions": [{
            "id": "ev1", "model_origin": "external_import",
            "external_weights": [{"weight_id": "w1", "local_verified_size": 7}],
        }],
    }])
    uploaded = _upload(platform, "custom.pt", b"custom-public-model" * 128)
    assert uploaded["public_mother_eligible"] is True


def test_known_local_artifact_does_not_mask_an_unknown_external_weight(tmp_path, monkeypatch):
    import app as platform

    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    _save_project_algorithms(tmp_path, [{
        "id": "external", "name": "新畅联算法", "source_type": "EXTERNAL_IMPORT",
        "versions": [{
            "id": "ev1", "model_origin": "external_import",
            "sha256": "a" * 64, "size_bytes": 123,
            "external_weights": [{"weight_id": "unknown-weight"}],
        }],
    }])
    uploaded = _upload(platform, "custom.pt", b"custom-vs-unknown-weight" * 128)
    assert uploaded["pending_public"] is True
    assert uploaded["public_mother_eligible"] is False


def test_external_weight_units_do_not_mask_each_other(tmp_path, monkeypatch):
    import app as platform

    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    payload = b"same-as-one-external-weight" * 128
    digest = hashlib.sha256(payload).hexdigest()
    _save_project_algorithms(tmp_path, [{
        "id": "external", "name": "新畅联算法", "source_type": "EXTERNAL_IMPORT",
        "versions": [{
            "id": "ev1", "model_origin": "external_import",
            "external_weights": [
                {"weight_id": "different", "file_sha256": "1" * 64},
                {"weight_id": "unknown"},
                {"weight_id": "same", "file_sha256": digest},
            ],
        }],
    }])
    with pytest.raises(HTTPException) as blocked:
        _upload(platform, "candidate.pt", payload)
    assert blocked.value.status_code == 409
    assert "新畅联" in str(blocked.value.detail)


def test_external_weight_backfill_clears_a_pending_asset_without_reupload(tmp_path, monkeypatch):
    import app as platform
    from platform_core import mother_model_assets

    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    external_model = tmp_path / "projects" / "p" / "external" / "weight.pt"
    external_model.parent.mkdir(parents=True)
    external_model.write_bytes(b"external-formal-weight" * 64)
    _save_project_algorithms(tmp_path, [{
        "id": "external", "name": "新畅联算法", "source_type": "EXTERNAL_IMPORT",
        "versions": [{
            "id": "ev1", "model_origin": "external_import", "pretrained_eligible": True,
            "pretrained_model_path": str(external_model),
            "pretrained_source_weight_id": "w1",
            "external_weights": [{"weight_id": "w1"}],
        }],
    }])
    uploaded = _upload(platform, "custom.pt", b"pending-custom-public" * 128)
    assert uploaded["pending_public"] is True
    result = platform._runtime_catalog_service().recheck_mother_model_public_eligibility(
        uploaded["asset_id"], backfill=True,
    )
    assert result["public_mother_eligible"] is True
    assert result["backfilled"]
    assert result["backfilled"][0]["weight_id"] == "w1"
    rows = [row for row in platform.list_mother_model_assets()["items"]
            if row.get("sha256") == uploaded["sha256"]]
    assert len(rows) == 1 and rows[0]["asset_id"] == uploaded["asset_id"]


def test_scoped_asset_recheck_never_grants_public_eligibility(tmp_path, monkeypatch):
    import app as platform
    from platform_core import mother_model_assets

    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    _save_project_algorithms(tmp_path, [
        {"id": "a", "name": "外部A", "source_type": "EXTERNAL_IMPORT", "versions": []},
    ])
    scoped = _scoped_upload(platform, "scoped.pt", b"scoped-public-never" * 128, "p", "a")
    mother_model_assets.put_asset(tmp_path, {
        "asset_id": scoped["asset_id"], "validation_status": "VERIFIED", "trainable": True,
    })
    result = platform._runtime_catalog_service().recheck_mother_model_public_eligibility(
        scoped["asset_id"], backfill=False,
    )
    assert result["public_mother_eligible"] is False
    assert mother_model_assets.get_asset(tmp_path, scoped["asset_id"])["public_mother_eligible"] is False


def test_no_version_local_and_external_share_the_qualified_public_set(tmp_path, monkeypatch):
    import app as platform
    from platform_core import mother_model_assets

    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    monkeypatch.setattr(platform, "get_active_ultralytics_env", lambda: {})
    _save_project_algorithms(tmp_path, [
        {"id": "local", "name": "本地", "source_type": "LOCAL", "versions": []},
        {"id": "external", "name": "新畅联", "source_type": "EXTERNAL_IMPORT", "versions": []},
    ])
    public = _upload(platform, "public.pt", b"shared-public-first-training" * 128)
    mother_model_assets.put_asset(tmp_path, {
        "asset_id": public["asset_id"], "validation_status": "VERIFIED", "trainable": True,
    })
    def values(algorithm_id):
        return {
            row.get("value")
            for target in platform.training_options("p", algorithm_id)["targets"]
            for row in target.get("base_models", [])
        }
    local_values = values("local")
    external_values = values("external")
    assert f"asset:{public['asset_id']}" in local_values
    assert local_values == external_values


def test_backfill_refuses_another_algorithms_stored_path(tmp_path):
    from platform_core import mother_model_assets

    other = tmp_path / "projects" / "p" / "algorithms" / "other" / "best.pt"
    other.parent.mkdir(parents=True)
    other.write_bytes(b"other-algorithm-artifact")
    _save_project_algorithms(tmp_path, [{
        "id": "local", "name": "本地算法", "source_type": "LOCAL",
        "versions": [{"id": "lv1", "stored_path": str(other)}],
    }])
    with pytest.raises(mother_model_assets.MotherModelDiscoveryError):
        mother_model_assets.backfill_version_artifact_digest(
            tmp_path, project_id="p", algorithm_id="local", version_id="lv1",
        )


def test_backfill_refuses_external_file_without_weight_binding(tmp_path):
    from platform_core import mother_model_assets

    model = tmp_path / "projects" / "p" / "external" / "best.pt"
    model.parent.mkdir(parents=True)
    model.write_bytes(b"unbound-external-file")
    _save_project_algorithms(tmp_path, [{
        "id": "external", "name": "新畅联算法", "source_type": "EXTERNAL_IMPORT",
        "versions": [{
            "id": "ev1", "model_origin": "external_import",
            "pretrained_model_path": str(model),
            "external_weights": [{"weight_id": "w1", "local_path": ""}],
        }],
    }])
    with pytest.raises(mother_model_assets.MotherModelDiscoveryError):
        mother_model_assets.backfill_version_artifact_digest(
            tmp_path, project_id="p", algorithm_id="external", version_id="ev1",
        )


def test_model_artifact_read_failure_is_pending_not_absent(tmp_path, monkeypatch):
    import app as platform
    from platform_core import mother_model_assets

    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    _save_project_algorithms(tmp_path, [{
        "id": "local", "name": "本地算法", "source_type": "LOCAL",
        "versions": [{"id": "lv1", "stored_path": "", "job_id": "train-artifact-read"}],
    }])
    monkeypatch.setattr(
        mother_model_assets, "_version_original_artifact_units",
        lambda *_args, **_kwargs: ([], True),
    )
    uploaded = _upload(platform, "candidate.pt", b"artifact-read-failure" * 128)
    assert uploaded["pending_public"] is True
    assert "ModelArtifact" in uploaded["public_mother_detail"]


def test_external_weight_identity_resolves_paths_relative_to_data_dir(tmp_path, monkeypatch):
    import app as platform

    data_dir = tmp_path / "platform-data"
    cwd = tmp_path / "process-cwd"
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    monkeypatch.setattr(platform, "DATA_DIR", data_dir)
    weight_file = data_dir / "projects" / "p" / "external" / "weight.pt"
    weight_file.parent.mkdir(parents=True)
    weight_file.write_bytes(b"relative-external-weight" * 32)
    _save_project_algorithms(data_dir, [{
        "id": "external", "name": "新畅联算法", "source_type": "EXTERNAL_IMPORT",
        "versions": [{
            "id": "ev1", "model_origin": "external_import",
            "external_weights": [{
                "weight_id": "w1",
                "local_path": "projects/p/external/weight.pt",
                "local_verified_size": weight_file.stat().st_size,
            }],
        }],
    }])
    uploaded = _upload(platform, "custom.pt", b"custom-model-vs-relative-weight" * 64)
    assert uploaded["public_mother_eligible"] is True


def test_external_backfill_binds_relative_weight_path(tmp_path, monkeypatch):
    from platform_core import mother_model_assets

    data_dir = tmp_path / "platform-data"
    cwd = tmp_path / "process-cwd"
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    weight_file = data_dir / "projects" / "p" / "external" / "weight.pt"
    weight_file.parent.mkdir(parents=True)
    weight_file.write_bytes(b"relative-backfill-weight" * 32)
    _save_project_algorithms(data_dir, [{
        "id": "external", "name": "新畅联算法", "source_type": "EXTERNAL_IMPORT",
        "versions": [{
            "id": "ev1", "model_origin": "external_import",
            "pretrained_model_path": str(weight_file),
            "external_weights": [{
                "weight_id": "w1",
                "local_path": "projects/p/external/weight.pt",
            }],
        }],
    }])
    result = mother_model_assets.backfill_version_artifact_digest(
        data_dir, project_id="p", algorithm_id="external", version_id="ev1",
    )
    assert result["identity_kind"] == "external_weight"
    assert result["weight_id"] == "w1"
    from pathlib import Path
    from platform_core.algorithms import list_algorithms
    version = list_algorithms(data_dir / "projects" / "p" / "algorithms.json")[0]["versions"][0]
    assert Path(version["external_weights"][0]["local_path"]) == Path("projects/p/external/weight.pt")
    assert version["external_weights"][0]["local_sha256"]


def test_backfill_never_overwrites_conflicting_external_weight_digests(tmp_path):
    from platform_core import mother_model_assets
    from platform_core.algorithms import list_algorithms

    model = tmp_path / "projects" / "p" / "external" / "weight.pt"
    model.parent.mkdir(parents=True)
    model.write_bytes(b"conflicting-external-weight" * 32)
    remote_sha = hashlib.sha256(model.read_bytes()).hexdigest()
    _save_project_algorithms(tmp_path, [{
        "id": "external", "name": "新畅联算法", "source_type": "EXTERNAL_IMPORT",
        "versions": [{
            "id": "ev1", "model_origin": "external_import",
            "pretrained_model_path": str(model),
            "external_weights": [{
                "weight_id": "w1", "local_path": str(model),
                "file_sha256": remote_sha,
                "local_sha256": "b" * 64,
            }],
        }],
    }])
    with pytest.raises(mother_model_assets.MotherModelDiscoveryError):
        mother_model_assets.backfill_version_artifact_digest(
            tmp_path, project_id="p", algorithm_id="external", version_id="ev1",
        )
    version = list_algorithms(tmp_path / "projects" / "p" / "algorithms.json")[0]["versions"][0]
    assert version["external_weights"][0]["local_sha256"] == "b" * 64
    assert not version.get("pretrained_sha256")


def _register_original_artifact(data_dir, algorithm_id, version_id, artifact_id,
                                role, sha256, size_bytes):
    from platform_core.model_artifacts import ModelArtifactRepository
    ModelArtifactRepository(data_dir).upsert({
        "artifact_id": artifact_id, "project_id": "p",
        "algorithm_id": algorithm_id, "version_id": version_id,
        "artifact_kind": "original", "target": "original",
        "file_name": f"{role}.pt", "source_path": "", "sha256": sha256,
        "size_bytes": int(size_bytes), "metadata": {"version_field": role},
    })


def _production_original_pair(tmp_path, monkeypatch):
    import app as platform
    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    best = tmp_path / "projects" / "p" / "best.pt"
    last = tmp_path / "projects" / "p" / "last.pt"
    best.parent.mkdir(parents=True)
    best.write_bytes(b"B" * 4096)
    last.write_bytes(b"L" * 4096)
    best_sha = hashlib.sha256(best.read_bytes()).hexdigest()
    last_sha = hashlib.sha256(last.read_bytes()).hexdigest()
    assert best.stat().st_size == last.stat().st_size
    assert best_sha != last_sha
    _save_project_algorithms(tmp_path, [{
        "id": "local", "name": "本地算法", "source_type": "LOCAL",
        "versions": [{
            "id": "lv1", "stored_path": str(best), "last_path": str(last),
            "size_bytes": best.stat().st_size, "model_name": "best.pt",
            "training_status": "SUCCEEDED", "artifact_verified": True,
            "trainable": True, "framework": "ultralytics",
        }],
    }])
    _register_original_artifact(tmp_path, "local", "lv1", "art-best", "stored_path",
                                best_sha, best.stat().st_size)
    _register_original_artifact(tmp_path, "local", "lv1", "art-last", "last_path",
                                last_sha, last.stat().st_size)
    return platform, best, last, best_sha, last_sha


def test_best_and_last_are_independent_original_pt_identities(tmp_path, monkeypatch):
    platform, best, last, best_sha, last_sha = _production_original_pair(tmp_path, monkeypatch)
    uploaded = _upload(platform, "fire_smoke1111.pt", b"unrelated-fire-smoke" * 256)
    assert uploaded["public_mother_eligible"] is True


def test_upload_matching_best_is_rejected(tmp_path, monkeypatch):
    platform, best, last, best_sha, last_sha = _production_original_pair(tmp_path, monkeypatch)
    with pytest.raises(HTTPException) as blocked:
        _upload(platform, "best-copy.pt", best.read_bytes())
    assert blocked.value.status_code == 409


def test_upload_matching_last_is_rejected(tmp_path, monkeypatch):
    platform, best, last, best_sha, last_sha = _production_original_pair(tmp_path, monkeypatch)
    with pytest.raises(HTTPException) as blocked:
        _upload(platform, "last-copy.pt", last.read_bytes())
    assert blocked.value.status_code == 409


def test_conversion_output_does_not_make_original_pt_ambiguous(tmp_path, monkeypatch):
    platform, best, last, best_sha, last_sha = _production_original_pair(tmp_path, monkeypatch)
    from platform_core.model_artifacts import ModelArtifactRepository
    ModelArtifactRepository(tmp_path).upsert({
        "artifact_id": "art-rknn", "project_id": "p", "algorithm_id": "local",
        "version_id": "lv1", "artifact_kind": "conversion", "target": "rknn",
        "file_name": "model.rknn", "source_path": "", "sha256": "c" * 64,
        "size_bytes": 2048, "metadata": {"chip_code": "rk3588"},
    })
    uploaded = _upload(platform, "fire_smoke1111.pt", b"unrelated-with-rknn" * 256)
    assert uploaded["public_mother_eligible"] is True


def test_backfill_binds_only_the_stored_path_artifact(tmp_path):
    from platform_core import mother_model_assets
    from platform_core.algorithms import list_algorithms
    best = tmp_path / "projects" / "p" / "algorithms" / "local" / "best.pt"
    last = tmp_path / "projects" / "p" / "algorithms" / "local" / "last.pt"
    best.parent.mkdir(parents=True)
    best.write_bytes(b"best-main-checkpoint" * 32)
    last.write_bytes(b"last-aux-checkpoint" * 32)
    _save_project_algorithms(tmp_path, [{
        "id": "local", "name": "本地算法", "source_type": "LOCAL",
        "versions": [{
            "id": "lv1", "stored_path": str(best), "last_path": str(last),
            "size_bytes": best.stat().st_size,
        }],
    }])
    _register_original_artifact(tmp_path, "local", "lv1", "art-best", "stored_path",
                                hashlib.sha256(best.read_bytes()).hexdigest(), best.stat().st_size)
    _register_original_artifact(tmp_path, "local", "lv1", "art-last", "last_path",
                                hashlib.sha256(last.read_bytes()).hexdigest(), last.stat().st_size)
    mother_model_assets.backfill_version_artifact_digest(
        tmp_path, project_id="p", algorithm_id="local", version_id="lv1",
    )
    version = list_algorithms(tmp_path / "projects" / "p" / "algorithms.json")[0]["versions"][0]
    assert version["sha256"] == hashlib.sha256(best.read_bytes()).hexdigest()
    assert version["sha256"] != hashlib.sha256(last.read_bytes()).hexdigest()


def test_unknown_additional_original_artifact_stays_pending(tmp_path, monkeypatch):
    platform, best, last, best_sha, last_sha = _production_original_pair(tmp_path, monkeypatch)
    from platform_core.model_artifacts import ModelArtifactRepository
    ModelArtifactRepository(tmp_path).upsert({
        "artifact_id": "art-unknown", "project_id": "p", "algorithm_id": "local",
        "version_id": "lv1", "artifact_kind": "original", "target": "original",
        "file_name": "unknown.pt", "source_path": "", "sha256": "",
        "size_bytes": 0, "metadata": {"version_field": "path"},
    })
    uploaded = _upload(platform, "candidate.pt", b"unknown-additional-artifact" * 256)
    assert uploaded["pending_public"] is True


def test_artifact_identity_beyond_display_limit_is_checked(tmp_path, monkeypatch):
    import app as platform
    monkeypatch.setattr(platform, "DATA_DIR", tmp_path)
    payload = b"late-artifact-identity" * 256
    digest = hashlib.sha256(payload).hexdigest()
    _save_project_algorithms(tmp_path, [{
        "id": "local", "name": "本地算法", "source_type": "LOCAL",
        "versions": [{"id": "lv1", "stored_path": "", "size_mb": 0}],
    }])
    for index in range(20):
        _register_original_artifact(
            tmp_path, "local", "lv1", f"art-{index}", "last_path",
            f"{index:02x}" * 32, 4096 + index,
        )
    _register_original_artifact(tmp_path, "local", "lv1", "art-late", "last_path",
                                digest, len(payload))
    with pytest.raises(HTTPException) as blocked:
        _upload(platform, "late-copy.pt", payload)
    assert blocked.value.status_code == 409


def test_pending_asset_recovers_when_artifact_identity_read_recovers(tmp_path, monkeypatch):
    platform, best, last, best_sha, last_sha = _production_original_pair(tmp_path, monkeypatch)
    from platform_core import mother_model_assets
    original_units = mother_model_assets._version_original_artifact_units
    monkeypatch.setattr(
        mother_model_assets, "_version_original_artifact_units",
        lambda *_args, **_kwargs: ([], True),
    )
    uploaded = _upload(platform, "fire_smoke1111.pt", b"pending-fire-smoke" * 256)
    assert uploaded["pending_public"] is True
    monkeypatch.setattr(
        mother_model_assets, "_version_original_artifact_units", original_units,
    )
    result = platform._runtime_catalog_service().recheck_mother_model_public_eligibility(
        uploaded["asset_id"], backfill=False,
    )
    assert result["public_mother_eligible"] is True
    assert len([row for row in platform.list_mother_model_assets()["items"]
                if row.get("sha256") == uploaded["sha256"]]) == 1


def test_existing_pending_asset_recovers_after_multi_artifact_fix(tmp_path, monkeypatch):
    platform, best, last, best_sha, last_sha = _production_original_pair(tmp_path, monkeypatch)
    from platform_core import mother_model_assets
    uploaded = _upload(platform, "fire_smoke1111.pt", b"existing-pending-fire-smoke" * 256)
    mother_model_assets.put_asset(tmp_path, {
        "asset_id": uploaded["asset_id"],
        "public_mother_eligible": False,
        "public_mother_code": "PUBLIC_ELIGIBILITY_UNPROVEN",
        "public_mother_detail": "历史多原始产物",
    })
    result = platform._runtime_catalog_service().recheck_mother_model_public_eligibility(
        uploaded["asset_id"], backfill=False,
    )
    assert result["public_mother_eligible"] is True
    assert len([row for row in platform.list_mother_model_assets()["items"]
                if row.get("sha256") == uploaded["sha256"]]) == 1
