import hashlib
import os
import sqlite3
import json
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
from io import BytesIO
from pathlib import Path

import pytest

from platform_core.errors import PlatformError
from platform_core.algorithms import list_algorithms, save_algorithms
from platform_core.model_artifacts import (
    ARTIFACT_OSS_SOURCE_ID,
    ArtifactOSSConfigPayload,
    ModelArtifactConfigPayload,
    ModelArtifactService,
    build_artifact_object_key,
    build_public_url,
    model_delivery_version_fence,
)
from platform_core.secrets import MemorySecretStore, SecretCredentialStore
from platform_core.storage.models import ObjectMetadata, StorageHealth
from platform_core.storage.source_repository import StorageSourceRepository


from tests.unit.test_artifact_retirement_guard import seed_artifact_owner


def _project_dir(root: Path, project_id: str) -> Path:
    path = root / "projects" / project_id
    path.mkdir(parents=True, exist_ok=True)
    return path


def _stored_path(root: Path, object_key: str) -> Path:
    path = _project_dir(root, "p1") / object_key
    text = str(path)
    if os.name == "nt" and len(text) >= 240 and not text.startswith("\\\\?\\"):
        return Path("\\\\?\\" + text)
    return path


def _algorithms_file(root: Path, project_id: str) -> Path:
    return _project_dir(root, project_id) / "algorithms.json"


def _service(root: Path):
    memory = MemorySecretStore()
    sources = StorageSourceRepository(root / "storage" / "storage_sources.sqlite3")
    credentials = SecretCredentialStore(memory)
    service = ModelArtifactService(
        data_dir=root,
        project_dir=lambda pid: _project_dir(root, pid),
        algorithms_file=lambda pid: _algorithms_file(root, pid),
        storage_sources_factory=lambda: sources,
        storage_credentials_factory=lambda: credentials,
    )
    sources.update("default_local", {
        "config": {
            "prefix": "materials-only",
            "public_base_url": "https://models.example.com",
        },
    })
    service.save_config(ModelArtifactConfigPayload(
        storage_source_id="default_local",
        root_prefix="changlian-ai/artifacts/",
        auto_upload_enabled=True,
    ))
    return service




def test_purge_algorithm_deletes_remote_objects_and_canonical_rows(tmp_path: Path, monkeypatch):
    seed_artifact_owner(tmp_path, "p1", "a1", "v1")
    service = _service(tmp_path)
    source = tmp_path / "projects" / "p1" / "algorithm_versions" / "a1" / "v1" / "best.pt"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(b"model")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    row = service.repository.upsert({
        "artifact_id": "artifact-a1",
        "project_id": "p1",
        "algorithm_id": "a1",
        "version_id": "v1",
        "artifact_kind": "original",
        "target": "original",
        "chip_code": "",
        "conversion_job_id": "",
        "file_name": "best.pt",
        "source_path": str(source),
        "sha256": digest,
        "size_bytes": source.stat().st_size,
        "metadata": {},
    })
    service.repository.patch(
        row["artifact_id"],
        storage_source_id="default_local",
        object_key="models/a1/best.pt",
        public_url="https://models.example.com/models/a1/best.pt",
        storage_status="UPLOADED",
    )

    class Provider:
        def __init__(self):
            self.deleted = []

        def exists(self, key):
            return True

        def delete(self, key):
            self.deleted.append(key)

    provider = Provider()
    monkeypatch.setattr(service, "_provider", lambda _project_id, _source_id: provider)

    result = service.purge_algorithm("p1", "a1")

    assert result == {"artifacts_deleted": 1, "remote_objects_deleted": 1}
    assert provider.deleted == ["models/a1/best.pt"]
    assert service.repository.get("artifact-a1") is None


def test_purge_version_deletes_only_target_version_objects_and_rows(
    tmp_path: Path, monkeypatch,
):
    seed_artifact_owner(tmp_path, "p1", "a1", "v1", "v2")
    service = _service(tmp_path)

    def add(artifact_id: str, version_id: str, object_key: str):
        source = (
            tmp_path / "projects" / "p1" / "algorithm_versions"
            / "a1" / version_id / f"{artifact_id}.pt"
        )
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_bytes(artifact_id.encode("utf-8"))
        service.repository.upsert({
            "artifact_id": artifact_id,
            "project_id": "p1",
            "algorithm_id": "a1",
            "version_id": version_id,
            "artifact_kind": "original",
            "target": "original",
            "chip_code": "",
            "conversion_job_id": "",
            "file_name": source.name,
            "source_path": str(source),
            "sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
            "size_bytes": source.stat().st_size,
            "metadata": {},
        })
        service.repository.patch(
            artifact_id,
            storage_source_id="default_local",
            object_key=object_key,
            public_url=f"https://models.example.com/{object_key}",
            storage_status="UPLOADED",
        )

    add("artifact-v1", "v1", "models/a1/v1.pt")
    add("artifact-v2", "v2", "models/a1/v2.pt")

    class Provider:
        def __init__(self):
            self.deleted = []

        def exists(self, _key):
            return True

        def delete(self, key):
            self.deleted.append(key)

    provider = Provider()
    monkeypatch.setattr(service, "_provider", lambda _project_id, _source_id: provider)

    result = service.purge_version("p1", "a1", "v1")

    assert result == {"artifacts_deleted": 1, "remote_objects_deleted": 1}
    assert provider.deleted == ["models/a1/v1.pt"]
    assert service.repository.get("artifact-v1") is None
    assert service.repository.get("artifact-v2") is not None


def test_purge_version_keeps_canonical_rows_when_remote_delete_fails(
    tmp_path: Path, monkeypatch,
):
    seed_artifact_owner(tmp_path, "p1", "a1", "v1")
    service = _service(tmp_path)
    source = (
        tmp_path / "projects" / "p1" / "algorithm_versions"
        / "a1" / "v1" / "best.pt"
    )
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(b"model")
    service.repository.upsert({
        "artifact_id": "artifact-v1",
        "project_id": "p1",
        "algorithm_id": "a1",
        "version_id": "v1",
        "artifact_kind": "original",
        "target": "original",
        "chip_code": "",
        "conversion_job_id": "",
        "file_name": "best.pt",
        "source_path": str(source),
        "sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "size_bytes": source.stat().st_size,
        "metadata": {},
    })
    service.repository.patch(
        "artifact-v1",
        storage_source_id="default_local",
        object_key="models/a1/v1.pt",
        public_url="https://models.example.com/models/a1/v1.pt",
        storage_status="UPLOADED",
    )

    class Provider:
        def exists(self, _key):
            return True

        def delete(self, _key):
            raise PermissionError("delete denied")

    monkeypatch.setattr(service, "_provider", lambda _project_id, _source_id: Provider())

    with pytest.raises(PlatformError) as exc_info:
        service.purge_version("p1", "a1", "v1")

    assert exc_info.value.code == "ALGORITHM_VERSION_ARTIFACT_PURGE_FAILED"
    assert service.repository.get("artifact-v1") is not None


def test_artifact_oss_config_is_standalone_from_material_storage(tmp_path: Path):
    service = _service(tmp_path)

    result = service.save_artifact_oss_config(ArtifactOSSConfigPayload(
        endpoint="https://oss-cn-hangzhou.aliyuncs.com",
        bucket="new24hlink",
        access_key_id="LTAI-artifact",
        access_key_secret="artifact-secret",
        public_base_url="https://new24hlink.oss-cn-hangzhou.aliyuncs.com",
        root_prefix="changlian-ai/artifacts",
    ))

    assert result["config"]["storage_source_id"] == ARTIFACT_OSS_SOURCE_ID
    assert result["artifact_storage"]["dedicated"] is True
    assert result["artifact_storage"]["endpoint"] == "https://oss-cn-hangzhou.aliyuncs.com"
    assert result["artifact_storage"]["bucket"] == "new24hlink"
    assert result["artifact_storage"]["credential_configured"] is True
    source = service.storage_sources_factory().get(ARTIFACT_OSS_SOURCE_ID)
    assert source is not None
    assert source.type == "oss"
    assert source.config["usage"] == "model_artifact"
    assert source.config["prefix"] == ""
    assert source.config["public_base_url"] == "https://new24hlink.oss-cn-hangzhou.aliyuncs.com"
    credentials = service.storage_credentials_factory().get(source.secret_ref)
    assert credentials == {
        "access_key_id": "LTAI-artifact",
        "access_key_secret": "artifact-secret",
    }


def test_artifact_oss_bucket_domain_is_normalized_to_service_endpoint(tmp_path: Path):
    service = _service(tmp_path)

    result = service.save_artifact_oss_config(ArtifactOSSConfigPayload(
        endpoint="new24hlink.oss-cn-hangzhou.aliyuncs.com",
        bucket="new24hlink",
        access_key_id="LTAI-artifact",
        access_key_secret="artifact-secret",
        public_base_url="https://new24hlink.oss-cn-hangzhou.aliyuncs.com",
        root_prefix="changlian-ai/artifacts",
    ))

    assert result["artifact_storage"]["endpoint"] == "https://oss-cn-hangzhou.aliyuncs.com"
    source = service.storage_sources_factory().get(ARTIFACT_OSS_SOURCE_ID)
    assert source is not None
    assert source.config["endpoint"] == "https://oss-cn-hangzhou.aliyuncs.com"


def test_artifact_oss_endpoint_without_scheme_defaults_to_https(tmp_path: Path):
    service = _service(tmp_path)

    result = service.save_artifact_oss_config(ArtifactOSSConfigPayload(
        endpoint="oss-cn-hangzhou.aliyuncs.com",
        bucket="new24hlink",
        access_key_id="LTAI-artifact",
        access_key_secret="artifact-secret",
        root_prefix="changlian-ai/artifacts",
    ))

    assert result["artifact_storage"]["endpoint"] == "https://oss-cn-hangzhou.aliyuncs.com"


def test_artifact_oss_config_blank_credentials_preserve_existing_secret(tmp_path: Path):
    service = _service(tmp_path)
    service.save_artifact_oss_config(ArtifactOSSConfigPayload(
        endpoint="https://oss-cn-hangzhou.aliyuncs.com",
        bucket="new24hlink",
        access_key_id="LTAI-artifact",
        access_key_secret="artifact-secret",
        public_base_url="https://new24hlink.oss-cn-hangzhou.aliyuncs.com",
        root_prefix="changlian-ai/artifacts",
    ))

    result = service.save_artifact_oss_config(ArtifactOSSConfigPayload(
        endpoint="https://oss-cn-hangzhou.aliyuncs.com",
        bucket="new24hlink",
        public_base_url="https://models.example.com",
        root_prefix="changlian-ai/artifacts-v2",
    ))

    source = service.storage_sources_factory().get(ARTIFACT_OSS_SOURCE_ID)
    assert source is not None
    assert service.storage_credentials_factory().get(source.secret_ref) == {
        "access_key_id": "LTAI-artifact",
        "access_key_secret": "artifact-secret",
    }
    assert result["config"]["root_prefix"] == "changlian-ai/artifacts-v2"
    assert result["artifact_storage"]["public_base_url"] == "https://models.example.com"


def test_artifact_oss_first_save_requires_own_credentials_without_legacy_oss(tmp_path: Path):
    service = _service(tmp_path)

    with pytest.raises(PlatformError) as blocked:
        service.save_artifact_oss_config(ArtifactOSSConfigPayload(
            endpoint="https://oss-cn-hangzhou.aliyuncs.com",
            bucket="new24hlink",
            root_prefix="changlian-ai/artifacts",
        ))

    assert blocked.value.code == "MODEL_ARTIFACT_OSS_CREDENTIAL_REQUIRED"
    assert service.storage_sources_factory().get(ARTIFACT_OSS_SOURCE_ID) is None


def _seed(root: Path):
    project = _project_dir(root, "p1")
    model = project / "algorithm_versions" / "local-a1" / "v1" / "best.pt"
    model.parent.mkdir(parents=True, exist_ok=True)
    model.write_bytes(b"best-model")
    save_algorithms(_algorithms_file(root, "p1"), [{
        "id": "local-a1",
        "name": "本平台自建算法",
        "versions": [{
            "id": "v1",
            "version_name": "20260917150000",
            "training_status": "SUCCEEDED",
            "artifact_verified": True,
            "stored_path": str(model),
            "best_path": str(model),
            "model_name": "best.pt",
        }],
        "current_version_id": "v1",
    }])
    conversion = project / "deployment" / "jobs" / "convert-1"
    output = conversion / "artifacts" / "model.rknn"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(b"rknn-model")
    (conversion / "job.json").write_text(json.dumps({
        "id": "convert-1",
        "status": "done",
        "target": "rockchip",
        "source_id": "version::local-a1::v1",
        "source_meta": {"algorithm_id": "local-a1", "version_id": "v1"},
        "params": {"chip": "rk3568"},
        "outputs": [{"path": str(output), "available": True}],
    }), encoding="utf-8")
    (root / "projects.json").write_text(json.dumps([{"id": "p1", "name": "项目1"}]), encoding="utf-8")
    return model, output


def test_stale_auto_upload_snapshot_does_not_revive_retired_version(tmp_path: Path):
    _seed(tmp_path)
    service = _service(tmp_path)
    algorithm = list_algorithms(_algorithms_file(tmp_path, "p1"))[0]
    stale_version = dict(algorithm["versions"][0])

    current = list_algorithms(_algorithms_file(tmp_path, "p1"))
    current[0]["versions"] = []
    current[0]["current_version_id"] = ""
    save_algorithms(_algorithms_file(tmp_path, "p1"), current)

    summary = service.ingest_version("p1", algorithm, stale_version)

    assert summary == {"discovered": 0, "uploaded": 0, "failed": 0, "pending": 0}
    assert service.repository.list(
        project_id="p1", algorithm_id="local-a1", version_id="v1"
    ) == []


def test_retry_refuses_to_reupload_artifact_after_version_retired(tmp_path: Path):
    _seed(tmp_path)
    service = _service(tmp_path)
    algorithm = list_algorithms(_algorithms_file(tmp_path, "p1"))[0]
    version = algorithm["versions"][0]
    discovered = next(
        item for item in service.discover_version_artifacts("p1", algorithm, version)
        if item["target"] == "original"
    )
    row = service.repository.upsert(discovered)

    current = list_algorithms(_algorithms_file(tmp_path, "p1"))
    current[0]["versions"] = []
    current[0]["current_version_id"] = ""
    save_algorithms(_algorithms_file(tmp_path, "p1"), current)

    with pytest.raises(PlatformError) as error:
        service.retry(row["artifact_id"])
    assert error.value.code == "MODEL_ARTIFACT_VERSION_RETIRED"


def test_auto_upload_stale_snapshot_skips_external_algorithm_delete_pending(tmp_path: Path):
    _seed(tmp_path)
    service = _service(tmp_path)
    stale = list_algorithms(_algorithms_file(tmp_path, "p1"))[0]
    current = list_algorithms(_algorithms_file(tmp_path, "p1"))
    current[0]["source_type"] = "EXTERNAL"
    current[0]["provider_type"] = "CHANG_LIAN"
    current[0]["external_active"] = False
    current[0]["external_delete_pending"] = True
    save_algorithms(_algorithms_file(tmp_path, "p1"), current)

    result = service.ingest_version("p1", stale, stale["versions"][0])

    assert result == {"discovered": 0, "uploaded": 0, "failed": 0, "pending": 0}
    assert service.repository.list(
        project_id="p1", algorithm_id="local-a1", version_id="v1"
    ) == []


def test_retry_refuses_external_algorithm_delete_pending_even_if_version_remains(tmp_path: Path):
    _seed(tmp_path)
    service = _service(tmp_path)
    algorithm = list_algorithms(_algorithms_file(tmp_path, "p1"))[0]
    version = algorithm["versions"][0]
    discovered = next(
        item for item in service.discover_version_artifacts("p1", algorithm, version)
        if item["target"] == "original"
    )
    row = service.repository.upsert(discovered)

    current = list_algorithms(_algorithms_file(tmp_path, "p1"))
    current[0]["source_type"] = "EXTERNAL"
    current[0]["provider_type"] = "CHANG_LIAN"
    current[0]["external_active"] = False
    current[0]["external_delete_pending"] = True
    save_algorithms(_algorithms_file(tmp_path, "p1"), current)

    with pytest.raises(PlatformError) as error:
        service.retry(row["artifact_id"])
    assert error.value.code == "MODEL_ARTIFACT_ALGORITHM_RETIRING"


def test_empty_upsert_does_not_erase_conversion_job_provenance(tmp_path: Path):
    _seed(tmp_path)
    service = _service(tmp_path)
    algorithm = list_algorithms(_algorithms_file(tmp_path, "p1"))[0]
    version = algorithm["versions"][0]
    discovered = next(
        item for item in service.discover_version_artifacts("p1", algorithm, version)
        if item["target"] == "rockchip"
    )
    first = service.repository.upsert(discovered)
    assert first["conversion_job_id"] == "convert-1"

    second = service.repository.upsert({**discovered, "conversion_job_id": ""})
    assert second["artifact_id"] == first["artifact_id"]
    assert second["conversion_job_id"] == "convert-1"


def test_conversion_job_reference_falls_back_to_canonical_identity(tmp_path: Path):
    _seed(tmp_path)
    service = _service(tmp_path)
    algorithm = list_algorithms(_algorithms_file(tmp_path, "p1"))[0]
    version = algorithm["versions"][0]
    discovered = next(
        item for item in service.discover_version_artifacts("p1", algorithm, version)
        if item["target"] == "rockchip"
    )
    row = service.repository.upsert(discovered)
    with sqlite3.connect(service.repository.db_path) as database:
        database.execute(
            "UPDATE model_artifacts SET conversion_job_id='' WHERE artifact_id=?",
            (row["artifact_id"],),
        )

    job = json.loads(
        (
            _project_dir(tmp_path, "p1")
            / "deployment" / "jobs" / "convert-1" / "job.json"
        ).read_text(encoding="utf-8")
    )
    references = service.conversion_job_artifact_references("p1", job)
    assert [item["artifact_id"] for item in references] == [row["artifact_id"]]


def test_conversion_validation_refresh_waits_for_retirement_fence(tmp_path: Path):
    _seed(tmp_path)
    service = _service(tmp_path)
    executor = ThreadPoolExecutor(max_workers=1)
    try:
        with model_delivery_version_fence(tmp_path, "p1", "local-a1", "v1"):
            future = executor.submit(
                service.refresh_conversion_artifacts,
                "p1", "local-a1", "v1", "convert-1",
            )
            with pytest.raises(FutureTimeoutError):
                future.result(timeout=0.05)

            algorithms = list_algorithms(_algorithms_file(tmp_path, "p1"))
            algorithms[0]["versions"] = []
            algorithms[0]["current_version_id"] = ""
            save_algorithms(_algorithms_file(tmp_path, "p1"), algorithms)

        assert future.result(timeout=1) == []
    finally:
        executor.shutdown(wait=True)

    assert service.repository.list(
        project_id="p1", algorithm_id="local-a1", version_id="v1"
    ) == []


def test_conversion_validation_refresh_skips_external_algorithm_delete_pending(tmp_path: Path):
    _seed(tmp_path)
    service = _service(tmp_path)
    algorithms = list_algorithms(_algorithms_file(tmp_path, "p1"))
    algorithms[0]["external_active"] = False
    algorithms[0]["external_delete_pending"] = True
    save_algorithms(_algorithms_file(tmp_path, "p1"), algorithms)

    refreshed = service.refresh_conversion_artifacts(
        "p1", "local-a1", "v1", "convert-1"
    )

    assert refreshed == []
    assert service.repository.list(
        project_id="p1", algorithm_id="local-a1", version_id="v1"
    ) == []


def test_conversion_validation_promotes_on_same_canonical_artifact_identity(tmp_path: Path):
    _seed(tmp_path)
    service = _service(tmp_path)
    algorithms = list_algorithms(_algorithms_file(tmp_path, "p1"))
    algorithm = algorithms[0]
    version = algorithm["versions"][0]

    job_path = (
        _project_dir(tmp_path, "p1")
        / "deployment" / "jobs" / "convert-1" / "job.json"
    )
    job = json.loads(job_path.read_text(encoding="utf-8"))
    job.update({
        "validation_status": "converted_unverified",
        "runtime_verified": False,
        "hardware_verified": False,
        "conversion_status": "converted",
    })
    job_path.write_text(json.dumps(job), encoding="utf-8")

    first = next(
        item for item in service.discover_version_artifacts("p1", algorithm, version)
        if item["target"] == "rockchip"
    )
    first_row = service.repository.upsert(first)
    service.repository.patch(
        first_row["artifact_id"],
        storage_source_id="default_local",
        object_key="immutable/rknn/model.rknn",
        public_url="https://models.example.test/immutable/rknn/model.rknn",
        storage_status="UPLOADED",
    )

    job.update({
        "validation_status": "hardware_verified",
        "runtime_verified": True,
        "hardware_verified": True,
        "conversion_status": "hardware_verified",
    })
    job_path.write_text(json.dumps(job), encoding="utf-8")

    refreshed = service.refresh_conversion_artifacts(
        "p1", "local-a1", "v1", "convert-1"
    )
    assert len(refreshed) == 1
    promoted = refreshed[0]
    assert promoted["artifact_id"] == first_row["artifact_id"]
    from platform_core.algorithm_repository import open_retirement_mutation_store
    store, scope = open_retirement_mutation_store(_algorithms_file(tmp_path, "p1"))
    archives = [row for row in store.reservation_list(**scope, algorithm_id="local-a1") if row["kind"] == "conversion_archive"]
    assert len(archives) == 1 and archives[0]["state"] == "RELEASED"
    assert archives[0]["evidence_json"]["artifacts"]["artifact_ids"] == [promoted["artifact_id"]]
    assert promoted["sha256"] == first_row["sha256"]
    assert promoted["storage_status"] == "UPLOADED"
    assert promoted["object_key"] == "immutable/rknn/model.rknn"
    assert promoted["metadata"]["validation_status"] == "hardware_verified"
    assert promoted["metadata"]["runtime_verified"] is True
    assert promoted["metadata"]["hardware_verified"] is True
    assert promoted["metadata"]["conversion_status"] == "hardware_verified"


@pytest.mark.parametrize(
    ("target", "chip_code", "expected_directory"),
    [
        ("original", "", "training"),
        ("onnx", "", "onnx"),
        ("rockchip", "rk3568", "rknn/rk3568"),
        ("rockchip", "RK3578", "rknn/rk3578"),
        ("report", "", "reports"),
    ],
)
def test_artifact_object_key_builder_uses_one_canonical_root_prefix(
    target: str,
    chip_code: str,
    expected_directory: str,
):
    key = build_artifact_object_key(
        root_prefix="changlian-ai/artifacts/",
        project_id="project-1",
        algorithm_id="algorithm-1",
        version_id="version-1",
        target=target,
        chip_code=chip_code,
        sha256="a" * 64,
        file_name="model.rknn" if target == "rockchip" else "best.pt",
    )

    assert key.startswith(
        "changlian-ai/artifacts/projects/project-1/algorithms/algorithm-1/versions/version-1/"
    )
    assert f"/{expected_directory}/" in f"/{key}/"
    assert key.count("changlian-ai/artifacts") == 1
    assert f"/{'a' * 64}-" in key
    assert key.endswith(("-model.rknn", "-best.pt"))


@pytest.mark.parametrize(
    ("field", "project_id", "algorithm_id", "version_id"),
    [
        ("project_id", "", "algorithm-1", "version-1"),
        ("algorithm_id", "project-1", "", "version-1"),
        ("version_id", "project-1", "algorithm-1", ""),
    ],
)
def test_artifact_object_key_rejects_empty_stable_identity(
    field: str,
    project_id: str,
    algorithm_id: str,
    version_id: str,
):
    with pytest.raises(PlatformError) as blocked:
        build_artifact_object_key(
            root_prefix="changlian-ai/artifacts/",
            project_id=project_id,
            algorithm_id=algorithm_id,
            version_id=version_id,
            target="original",
            sha256="a" * 64,
            file_name="best.pt",
        )

    assert blocked.value.code == "MODEL_ARTIFACT_IDENTITY_REQUIRED"
    assert field in blocked.value.detail


@pytest.mark.parametrize(
    "digest",
    ["", "a" * 16, "a" * 63, "a" * 65, "g" * 64, "not-a-sha256"],
)
def test_artifact_object_key_requires_full_hex_sha256(digest: str):
    with pytest.raises(PlatformError) as blocked:
        build_artifact_object_key(
            root_prefix="changlian-ai/artifacts/",
            project_id="project-1",
            algorithm_id="algorithm-1",
            version_id="version-1",
            target="original",
            sha256=digest,
            file_name="best.pt",
        )

    assert blocked.value.code == "MODEL_ARTIFACT_HASH_INVALID"


def test_public_url_joins_storage_source_base_with_final_object_key_exactly_once():
    key = (
        "changlian-ai/artifacts/projects/p1/algorithms/a1/versions/v1/"
        "training/aaaaaaaaaaaaaaaa-best.pt"
    )

    url = build_public_url(
        "https://company-models.oss-cn-hangzhou.aliyuncs.com/",
        key,
    )

    assert url == (
        "https://company-models.oss-cn-hangzhou.aliyuncs.com/"
        "changlian-ai/artifacts/projects/p1/algorithms/a1/versions/v1/"
        "training/aaaaaaaaaaaaaaaa-best.pt"
    )
    assert url.count("changlian-ai/artifacts") == 1


def test_auto_upload_uses_transport_safe_metadata_header_names(tmp_path: Path, monkeypatch):
    from platform_core.algorithm_repository import open_algorithm_repository
    from platform_core.version_retirement_store import RetirementStore

    _seed(tmp_path)
    service = _service(tmp_path)
    catalog = open_algorithm_repository(_algorithms_file(tmp_path, "p1"))
    retirement = RetirementStore(catalog.db_path)

    class CaptureProvider:
        def __init__(self):
            self.calls = []

        def exists(self, _key):
            return False

        def upload(self, key, source, *, content_type="application/octet-stream", metadata=None):
            reservations = retirement.reservation_list(project_id="p1", algorithm_id="local-a1")
            assert len([item for item in reservations if item["state"] == "ACTIVE"]) == 1
            payload = Path(source).read_bytes()
            meta = dict(metadata or {})
            self.calls.append((key, meta))
            return ObjectMetadata(
                key=key,
                size_bytes=len(payload),
                sha256=str(meta.get("sha256") or ""),
                content_type=content_type,
            )

    provider = CaptureProvider()
    monkeypatch.setattr(service, "_provider", lambda *_args: provider)

    result = service.run_auto_upload_once()

    assert result["uploaded"] == 2
    assert [row["state"] for row in retirement.reservation_list(project_id="p1", algorithm_id="local-a1")] == [
        "RELEASED", "RELEASED",
    ]
    original = next(meta for key, meta in provider.calls if "/training/" in key)
    rockchip = next(meta for key, meta in provider.calls if "/rknn/rk3568/" in key)
    assert "chip_code" not in original
    assert "chip-code" not in original
    assert "chip_code" not in rockchip
    assert rockchip["chip-code"] == "rk3568"


def test_auto_upload_archives_original_and_conversion_for_local_algorithm(tmp_path: Path):
    model, output = _seed(tmp_path)
    service = _service(tmp_path)

    result = service.run_auto_upload_once()
    assert result["versions"] == 1
    assert result["discovered"] == 2
    assert result["uploaded"] == 2
    assert result["failed"] == 0
    rows = service.repository.list(project_id="p1", algorithm_id="local-a1", version_id="v1")
    assert {row["target"] for row in rows} == {"original", "rockchip"}
    assert all(row["storage_status"] == "UPLOADED" for row in rows)
    for row in rows:
        stored = _stored_path(tmp_path, row["object_key"])
        assert stored.is_file()
        expected = model.read_bytes() if row["target"] == "original" else output.read_bytes()
        assert stored.read_bytes() == expected
        assert row["object_key"].startswith(
            "changlian-ai/artifacts/projects/p1/algorithms/local-a1/versions/v1/"
        )
        assert row["public_url"].startswith(
            "https://models.example.com/changlian-ai/artifacts/projects/p1/"
        )
        assert "materials-only" not in row["object_key"]
        assert "materials-only" not in row["public_url"]


def test_same_sha_rockchip_artifacts_remain_distinct_by_chip(tmp_path: Path):
    _model, first_output = _seed(tmp_path)
    shared = b"same-rknn-bytes-different-chip"
    first_output.write_bytes(shared)
    project = _project_dir(tmp_path, "p1")
    conversion = project / "deployment" / "jobs" / "convert-rk3576"
    second_output = conversion / "artifacts" / "model.rknn"
    second_output.parent.mkdir(parents=True, exist_ok=True)
    second_output.write_bytes(shared)
    (conversion / "job.json").write_text(json.dumps({
        "id": "convert-rk3576",
        "status": "done",
        "target": "rockchip",
        "source_id": "version::local-a1::v1",
        "source_meta": {"algorithm_id": "local-a1", "version_id": "v1"},
        "params": {"chip": "rk3576"},
        "outputs": [{"path": str(second_output), "available": True}],
    }), encoding="utf-8")
    service = _service(tmp_path)

    result = service.run_auto_upload_once()

    assert result["discovered"] == 3
    rockchip = [
        row for row in service.repository.list(
            project_id="p1", algorithm_id="local-a1", version_id="v1"
        )
        if row["target"] == "rockchip"
    ]
    assert len(rockchip) == 2
    assert {row["chip_code"] for row in rockchip} == {"rk3568", "rk3576"}
    assert len({row["artifact_id"] for row in rockchip}) == 2
    assert len({row["object_key"] for row in rockchip}) == 2
    assert all(
        f"/{row['chip_code']}/" in f"/{row['object_key']}/"
        for row in rockchip
    )


def test_repository_migrates_legacy_identity_index_to_chip_scope(tmp_path: Path):
    seed_artifact_owner(tmp_path, "p1", "a1", "v1")
    root = tmp_path / "model_artifacts"
    root.mkdir(parents=True, exist_ok=True)
    database_path = root / "artifacts.sqlite3"
    with sqlite3.connect(database_path) as database:
        database.executescript("""
        CREATE TABLE model_artifacts (
            artifact_id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            algorithm_id TEXT NOT NULL,
            version_id TEXT NOT NULL,
            artifact_kind TEXT NOT NULL,
            target TEXT NOT NULL,
            conversion_job_id TEXT NOT NULL DEFAULT '',
            file_name TEXT NOT NULL,
            source_path TEXT NOT NULL,
            sha256 TEXT NOT NULL,
            size_bytes INTEGER NOT NULL,
            storage_source_id TEXT NOT NULL DEFAULT '',
            object_key TEXT NOT NULL DEFAULT '',
            storage_status TEXT NOT NULL DEFAULT 'PENDING',
            storage_error TEXT NOT NULL DEFAULT '',
            uploaded_at TEXT,
            metadata_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE UNIQUE INDEX ux_model_artifacts_identity
        ON model_artifacts(project_id, algorithm_id, version_id, target, sha256);
        """)
        database.execute(
            """
            INSERT INTO model_artifacts (
                artifact_id, project_id, algorithm_id, version_id, artifact_kind,
                target, conversion_job_id, file_name, source_path, sha256,
                size_bytes, metadata_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "legacy-rk3568", "p1", "a1", "v1", "conversion", "rockchip",
                "convert-old", "model.rknn", "/old/model.rknn", "a" * 64, 100,
                json.dumps({"chip_code": "rk3568"}), "2026-09-19T00:00:00Z",
                "2026-09-19T00:00:00Z",
            ),
        )

    from platform_core.model_artifacts import ModelArtifactRepository
    repository = ModelArtifactRepository(tmp_path)

    legacy = repository.get("legacy-rk3568")
    assert legacy["chip_code"] == "rk3568"
    assert legacy["public_url"] == ""
    inserted = repository.upsert({
        "artifact_id": "new-rk3576",
        "project_id": "p1",
        "algorithm_id": "a1",
        "version_id": "v1",
        "artifact_kind": "conversion",
        "target": "rockchip",
        "chip_code": "rk3576",
        "conversion_job_id": "convert-new",
        "file_name": "model.rknn",
        "source_path": "/new/model.rknn",
        "sha256": "a" * 64,
        "size_bytes": 100,
        "metadata": {"chip_code": "rk3576"},
    })
    assert inserted["artifact_id"] == "new-rk3576"
    assert {
        row["chip_code"]
        for row in repository.list(project_id="p1", algorithm_id="a1", version_id="v1")
    } == {"rk3568", "rk3576"}


def test_auto_upload_is_idempotent_and_keeps_one_index_per_content(tmp_path: Path):
    _seed(tmp_path)
    service = _service(tmp_path)

    first = service.run_auto_upload_once()
    second = service.run_auto_upload_once()

    assert first["uploaded"] == 2
    assert second["uploaded"] == 2
    rows = service.repository.list(project_id="p1")
    assert len(rows) == 2
    assert service.repository.summary(project_id="p1") == {"total": 2, "uploaded": 2, "failed": 0, "pending": 0}


def test_missing_storage_config_keeps_artifact_pending_instead_of_failing_training_truth(tmp_path: Path):
    _seed(tmp_path)
    service = _service(tmp_path)
    service.save_config(ModelArtifactConfigPayload(storage_source_id="", object_prefix="model-assets", public_base_url="", auto_upload_enabled=True))
    algorithm = __import__("platform_core.algorithms", fromlist=["list_algorithms"]).list_algorithms(_algorithms_file(tmp_path, "p1"))[0]

    summary = service.ingest_version("p1", algorithm, algorithm["versions"][0])

    assert summary["pending"] == 2
    rows = service.repository.list(project_id="p1")
    assert all(row["storage_status"] == "PENDING" for row in rows)
    assert all("尚未配置" in row["storage_error"] for row in rows)



def test_register_verified_remote_artifact_restats_object_before_marking_uploaded(tmp_path: Path):
    seed_artifact_owner(tmp_path, "p1", "local-a1", "remote-v1")
    service = _service(tmp_path)
    project = _project_dir(tmp_path, "p1")
    object_key = "models-central/p1/local-a1/remote-v1/best/best.pt"
    stored = project / object_key
    stored.parent.mkdir(parents=True, exist_ok=True)
    stored.write_bytes(b"remote-agent-model")
    digest = hashlib.sha256(stored.read_bytes()).hexdigest()

    row = service.register_verified_remote_artifact(
        project_id="p1",
        algorithm_id="local-a1",
        version_id="remote-v1",
        target="best",
        file_name="best.pt",
        sha256=digest,
        size_bytes=stored.stat().st_size,
        storage_source_id="default_local",
        object_key=object_key,
        source_path="",
        metadata={"remote_training": True, "execution_generation": 3},
    )

    assert row["storage_status"] == "UPLOADED"
    assert row["storage_source_id"] == "default_local"
    assert row["object_key"] == object_key
    assert row["sha256"] == digest
    assert row["size_bytes"] == len(b"remote-agent-model")
    assert row["metadata"]["remote_training"] is True


def test_register_verified_remote_artifact_rejects_object_content_mismatch(tmp_path: Path):
    service = _service(tmp_path)
    project = _project_dir(tmp_path, "p1")
    object_key = "models-central/p1/local-a1/remote-v2/best/best.pt"
    stored = project / object_key
    stored.parent.mkdir(parents=True, exist_ok=True)
    stored.write_bytes(b"actual-object")

    with pytest.raises(PlatformError) as mismatch:
        service.register_verified_remote_artifact(
            project_id="p1",
            algorithm_id="local-a1",
            version_id="remote-v2",
            target="best",
            file_name="best.pt",
            sha256=hashlib.sha256(b"different-object").hexdigest(),
            size_bytes=stored.stat().st_size,
            storage_source_id="default_local",
            object_key=object_key,
        )

    assert mismatch.value.code == "MODEL_REMOTE_ARTIFACT_EVIDENCE_MISMATCH"
    assert service.repository.list(
        project_id="p1",
        algorithm_id="local-a1",
        version_id="remote-v2",
    ) == []


def test_public_url_uses_storage_source_base_without_provider_prefix_and_is_persisted(tmp_path: Path):
    _seed(tmp_path)
    service = _service(tmp_path)
    sources = service.storage_sources_factory()
    source = sources.get("default_local")
    assert source is not None

    service.run_auto_upload_once()
    row = next(item for item in service.repository.list(project_id="p1") if item["target"] == "original")
    assert row["public_url"] == service.public_url(row)
    assert row["public_url"].startswith("https://models.example.com/changlian-ai/artifacts/")
    assert "materials-only" not in row["public_url"]


def test_artifact_binding_persists_only_storage_source_and_root_prefix(tmp_path: Path):
    service = _service(tmp_path)

    config = service.repository.config()
    stored = json.loads(service.repository.config_path.read_text(encoding="utf-8"))

    assert config["storage_source_id"] == "default_local"
    assert config["root_prefix"] == "changlian-ai/artifacts"
    assert stored["root_prefix"] == "changlian-ai/artifacts"
    assert "object_prefix" not in stored
    assert "public_base_url" not in stored


def test_artifact_provider_does_not_apply_material_prefix_to_final_object_key(tmp_path: Path, monkeypatch):
    service = _service(tmp_path)
    captured = {}

    def capture_source(_factory, source):
        captured["prefix"] = source.config.get("prefix")
        return object()

    monkeypatch.setattr(
        "platform_core.model_artifacts.StorageProviderFactory.create",
        capture_source,
    )

    service._provider("p1", "default_local")

    assert captured["prefix"] == ""
    original = service.storage_sources_factory().get("default_local")
    assert original is not None
    assert original.config["prefix"] == "materials-only"


def test_model_storage_always_keeps_auto_upload_enabled(tmp_path: Path):
    service = _service(tmp_path)

    saved = service.save_config(ModelArtifactConfigPayload(
        storage_source_id="default_local",
        root_prefix="changlian-ai/artifacts",
        auto_upload_enabled=False,
    ))

    assert saved["auto_upload_enabled"] is True
    assert service.repository.config()["auto_upload_enabled"] is True


def test_auto_upload_discovers_durable_remote_conversion_root(tmp_path: Path):
    _seed(tmp_path)
    service = _service(tmp_path)
    project = _project_dir(tmp_path, "p1")
    remote_job = project / "deploy" / "jobs" / "remote-convert-1"
    output = remote_job / "artifacts" / "model_rk3576.rknn"
    manifest = remote_job / "artifacts" / "manifest.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(b"durable-remote-rknn")
    manifest.write_text('{"status":"converted"}', encoding="utf-8")
    (remote_job / "job.json").write_text(json.dumps({
        "id": "remote-convert-1",
        "status": "done",
        "target": "rockchip",
        "source_trace": {"algorithm_id": "local-a1", "version_id": "v1"},
        "params": {"chip": "rk3576"},
        "outputs": [
            {"path": str(output), "available": True},
            {"path": str(manifest), "available": True},
        ],
    }), encoding="utf-8")

    result = service.run_auto_upload_once()

    assert result["failed"] == 0
    rows = service.repository.list(project_id="p1", algorithm_id="local-a1", version_id="v1")
    durable_rows = [row for row in rows if row["conversion_job_id"] == "remote-convert-1"]
    assert len(durable_rows) == 1
    durable = durable_rows[0]
    assert durable["file_name"] == "model_rk3576.rknn"
    assert durable["target"] == "rockchip"
    assert durable["chip_code"] == "rk3576"
    assert durable["storage_status"] == "UPLOADED"


def test_auto_upload_prefers_durable_remote_conversion_when_job_id_exists_in_both_roots(tmp_path: Path):
    _seed(tmp_path)
    service = _service(tmp_path)
    project = _project_dir(tmp_path, "p1")
    job_id = "remote-collision-1"

    legacy_job = project / "deployment" / "jobs" / job_id
    legacy_job.mkdir(parents=True, exist_ok=True)
    (legacy_job / "job.json").write_text(json.dumps({
        "id": job_id,
        "status": "queued",
        "target": "rockchip",
        "source_trace": {"algorithm_id": "local-a1", "version_id": "v1"},
        "params": {"chip": "rk3576"},
        "outputs": [],
    }), encoding="utf-8")

    remote_job = project / "deploy" / "jobs" / job_id
    output = remote_job / "artifacts" / "model_rk3576.rknn"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(b"durable-remote-rknn-collision")
    (remote_job / "job.json").write_text(json.dumps({
        "id": job_id,
        "status": "done",
        "target": "rockchip",
        "source_trace": {"algorithm_id": "local-a1", "version_id": "v1"},
        "params": {"chip": "rk3576"},
        "outputs": [{"path": str(output), "available": True}],
    }), encoding="utf-8")

    result = service.run_auto_upload_once()

    assert result["failed"] == 0
    rows = service.repository.list(project_id="p1", algorithm_id="local-a1", version_id="v1")
    durable_rows = [row for row in rows if row["conversion_job_id"] == job_id]
    assert len(durable_rows) == 1
    assert durable_rows[0]["file_name"] == "model_rk3576.rknn"
    assert durable_rows[0]["storage_status"] == "UPLOADED"

def test_storage_test_verifies_long_term_delivery_url(tmp_path: Path, monkeypatch):
    service = _service(tmp_path)
    calls = []

    def fake_get(url, **kwargs):
        calls.append((url, kwargs))
        return type("Response", (), {"status_code": 206})()

    monkeypatch.setattr("platform_core.model_artifacts.requests.get", fake_get)

    result = service.test_storage("default_local")

    assert result["ok"] is True
    assert result["public_url_checked"] is True
    assert result["public_url_reachable"] is True
    assert calls
    assert calls[0][0].startswith(
        "https://models.example.com/changlian-ai/artifacts/.changlian-health-check/"
    )
    assert calls[0][1]["headers"]["Range"] == "bytes=0-0"
    assert calls[0][1]["allow_redirects"] is False


class RecordingHealthProvider:
    def __init__(self, *, fail_delete: bool = False):
        self.fail_delete = fail_delete
        self.operations = []
        self.payload = b""
        self.deleted = False

    def health_check(self):
        self.operations.append("health")
        return StorageHealth.available("bucket ready")

    def upload(self, _key, source, **_kwargs):
        self.operations.append("put")
        self.payload = Path(source).read_bytes()
        return ObjectMetadata(key=_key, size_bytes=len(self.payload))

    def stat(self, key):
        self.operations.append("stat")
        return ObjectMetadata(key=key, size_bytes=len(self.payload))

    def open_reader(self, _key):
        self.operations.append("read")
        return BytesIO(self.payload)

    def delete(self, _key):
        self.operations.append("delete")
        if self.fail_delete:
            raise RuntimeError("delete denied")
        self.deleted = True

    def exists(self, _key):
        self.operations.append("exists")
        return not self.deleted


def test_storage_test_runs_put_stat_read_delete_and_public_url_probe(tmp_path: Path, monkeypatch):
    service = _service(tmp_path)
    provider = RecordingHealthProvider()
    monkeypatch.setattr(service, "_provider", lambda *_args: provider)
    monkeypatch.setattr(
        "platform_core.model_artifacts.requests.get",
        lambda *_args, **_kwargs: type("Response", (), {"status_code": 206})(),
    )

    result = service.test_storage("default_local")

    assert provider.operations == ["health", "put", "stat", "read", "delete", "exists"]
    assert result["stages"] == {
        "authenticated": True,
        "written": True,
        "stat_checked": True,
        "read_checked": True,
        "deleted": True,
        "public_url_checked": True,
    }


def test_storage_test_fails_when_health_object_delete_fails(tmp_path: Path, monkeypatch):
    service = _service(tmp_path)
    provider = RecordingHealthProvider(fail_delete=True)
    monkeypatch.setattr(service, "_provider", lambda *_args: provider)
    monkeypatch.setattr(
        "platform_core.model_artifacts.requests.get",
        lambda *_args, **_kwargs: type("Response", (), {"status_code": 206})(),
    )

    with pytest.raises(PlatformError) as blocked:
        service.test_storage("default_local")

    assert blocked.value.code == "MODEL_STORAGE_HEALTH_DELETE_FAILED"


def test_storage_test_rejects_unreadable_delivery_url(tmp_path: Path, monkeypatch):
    service = _service(tmp_path)
    service.storage_sources_factory().update("default_local", {
        "config": {
            "prefix": "materials-only",
            "public_base_url": "https://private.example.com",
        },
    })

    monkeypatch.setattr(
        "platform_core.model_artifacts.requests.get",
        lambda *_args, **_kwargs: type("Response", (), {"status_code": 403})(),
    )

    with pytest.raises(PlatformError) as blocked:
        service.test_storage("default_local")

    assert blocked.value.code == "MODEL_ARTIFACT_PUBLIC_URL_UNREACHABLE"


def _configure_artifact_oss(service: ModelArtifactService, *, public_base_url: str = "") -> str:
    source_id = "artifact_oss"
    service.storage_sources_factory().create({
        "id": source_id,
        "name": "算法产物 OSS",
        "type": "oss",
        "enabled": True,
        "config": {
            "endpoint": "https://oss-cn-hangzhou.aliyuncs.com",
            "bucket": "new24hlink",
            "prefix": "materials-only",
            "public_base_url": public_base_url,
        },
    })
    service.save_config(ModelArtifactConfigPayload(
        storage_source_id=source_id,
        root_prefix="changlian-ai/artifacts/",
        auto_upload_enabled=True,
    ))
    return source_id


class ArtifactCapabilityProvider:
    def __init__(self, *, bucket_info_ok: bool = True, fail_stage: str = ""):
        self.bucket_info_ok = bucket_info_ok
        self.fail_stage = fail_stage
        self.operations = []
        self.payload = b""
        self.deleted = False

    def health_check(self):
        self.operations.append("health")
        if self.bucket_info_ok:
            return StorageHealth.available("bucket ready")
        return StorageHealth.unavailable(
            "AccessDenied: status=403, eventName=GetBucketInfo"
        )

    def upload(self, key, source, **_kwargs):
        self.operations.append("put")
        if self.fail_stage == "put":
            raise RuntimeError("status: 403 AccessDenied: PutObject denied")
        self.payload = Path(source).read_bytes()
        self.deleted = False
        return ObjectMetadata(key=key, size_bytes=len(self.payload))

    def stat(self, key):
        self.operations.append("stat")
        if self.fail_stage == "stat":
            raise RuntimeError("403 AccessDenied: HeadObject denied")
        return ObjectMetadata(key=key, size_bytes=len(self.payload))

    def open_reader(self, _key):
        self.operations.append("read")
        if self.fail_stage == "get":
            raise RuntimeError("403 AccessDenied: GetObject denied")
        return BytesIO(self.payload)

    def delete(self, _key):
        self.operations.append("delete")
        if self.fail_stage == "delete":
            raise RuntimeError("403 AccessDenied: DeleteObject denied")
        self.deleted = True

    def exists(self, _key):
        self.operations.append("exists")
        return not self.deleted




def test_artifact_storage_treats_non_accessdenied_bucket_metadata_failure_as_diagnostic(
    tmp_path: Path,
    monkeypatch,
):
    service = _service(tmp_path)
    source_id = _configure_artifact_oss(service)
    provider = ArtifactCapabilityProvider()

    def metadata_probe_failed():
        return StorageHealth.unavailable("GetBucketInfo diagnostic unavailable: request rejected")

    provider.health_check = metadata_probe_failed
    monkeypatch.setattr(service, "_provider", lambda *_args: provider)

    result = service.test_artifact_storage(source_id)

    assert result["ok"] is True
    assert result["bucket_info_checked"] is False
    assert result["stages"]["bucket_info_checked"] is False
    assert "仅作为诊断" in result["warning"]
    assert provider.operations == ["put", "stat", "read", "delete", "exists"]


def test_artifact_storage_metadata_failure_does_not_hide_put_failure(
    tmp_path: Path,
    monkeypatch,
):
    service = _service(tmp_path)
    source_id = _configure_artifact_oss(service)
    provider = ArtifactCapabilityProvider(fail_stage="put")

    def metadata_probe_failed():
        return StorageHealth.unavailable("GetBucketInfo diagnostic unavailable: request rejected")

    provider.health_check = metadata_probe_failed
    monkeypatch.setattr(service, "_provider", lambda *_args: provider)

    with pytest.raises(PlatformError) as blocked:
        service.test_artifact_storage(source_id)

    assert blocked.value.code == "MODEL_STORAGE_OBJECT_WRITE_FAILED"
    assert "写入失败（PUT）" in blocked.value.message
def test_artifact_storage_allows_bucket_info_access_denied_after_object_roundtrip(
    tmp_path: Path,
    monkeypatch,
):
    service = _service(tmp_path)
    source_id = _configure_artifact_oss(
        service,
        public_base_url="https://new24hlink.oss-cn-hangzhou.aliyuncs.com",
    )
    provider = ArtifactCapabilityProvider(bucket_info_ok=False)
    monkeypatch.setattr(service, "_provider", lambda *_args: provider)
    monkeypatch.setattr(
        "platform_core.model_artifacts.requests.get",
        lambda *_args, **_kwargs: type("Response", (), {"status_code": 206})(),
    )

    result = service.test_artifact_storage(source_id)

    assert result["ok"] is True
    assert result["health"] == "AVAILABLE"
    assert result["bucket_info_checked"] is False
    assert result["stages"]["bucket_info_checked"] is False
    assert "Bucket 元信息查询无权限" in result["warning"]
    assert "不影响算法产物存储" in result["message"]
    assert result["public_url_checked"] is True
    assert result["public_url_reachable"] is True
    assert result["probe_object_key"].startswith(
        "changlian-ai/artifacts/.changlian-health-check/"
    )
    assert provider.operations == ["health", "put", "stat", "read", "delete", "exists"]


def test_artifact_storage_put_403_reports_write_permission(tmp_path: Path, monkeypatch):
    service = _service(tmp_path)
    source_id = _configure_artifact_oss(service)
    provider = ArtifactCapabilityProvider(fail_stage="put")
    monkeypatch.setattr(service, "_provider", lambda *_args: provider)

    with pytest.raises(PlatformError) as blocked:
        service.test_artifact_storage(source_id)

    assert blocked.value.code == "MODEL_STORAGE_OBJECT_WRITE_FAILED"
    assert "写入失败（PUT）" in blocked.value.message


def test_artifact_storage_get_403_reports_read_permission(tmp_path: Path, monkeypatch):
    service = _service(tmp_path)
    source_id = _configure_artifact_oss(service)
    provider = ArtifactCapabilityProvider(fail_stage="get")
    monkeypatch.setattr(service, "_provider", lambda *_args: provider)

    with pytest.raises(PlatformError) as blocked:
        service.test_artifact_storage(source_id)

    assert blocked.value.code == "MODEL_STORAGE_OBJECT_READ_FAILED"
    assert "读取失败（GET）" in blocked.value.message
    assert provider.operations[-2:] == ["delete", "exists"]


def test_artifact_storage_stat_403_reports_read_permission(tmp_path: Path, monkeypatch):
    service = _service(tmp_path)
    source_id = _configure_artifact_oss(service)
    provider = ArtifactCapabilityProvider(fail_stage="stat")
    monkeypatch.setattr(service, "_provider", lambda *_args: provider)

    with pytest.raises(PlatformError) as blocked:
        service.test_artifact_storage(source_id)

    assert blocked.value.code == "MODEL_STORAGE_OBJECT_STAT_FAILED"
    assert "读取权限不足（STAT）" in blocked.value.message
    assert provider.operations[-2:] == ["delete", "exists"]


def test_artifact_storage_nested_post_put_stat_403_is_read_failure_and_cleans_up(
    tmp_path: Path,
    monkeypatch,
):
    service = _service(tmp_path)
    source_id = _configure_artifact_oss(service)
    provider = ArtifactCapabilityProvider()

    def upload_with_nested_stat_error(key, source, **_kwargs):
        provider.operations.extend(["put", "stat"])
        provider.payload = Path(source).read_bytes()
        provider.deleted = False
        raise RuntimeError("upload: stat: status: 403 AccessDenied: HeadObject denied")

    provider.upload = upload_with_nested_stat_error
    monkeypatch.setattr(service, "_provider", lambda *_args: provider)

    with pytest.raises(PlatformError) as blocked:
        service.test_artifact_storage(source_id)

    assert blocked.value.code == "MODEL_STORAGE_OBJECT_STAT_FAILED"
    assert provider.operations == ["health", "put", "stat", "delete", "exists"]


def test_artifact_storage_delete_403_reports_delete_permission(tmp_path: Path, monkeypatch):
    service = _service(tmp_path)
    source_id = _configure_artifact_oss(service)
    provider = ArtifactCapabilityProvider(fail_stage="delete")
    monkeypatch.setattr(service, "_provider", lambda *_args: provider)

    with pytest.raises(PlatformError) as blocked:
        service.test_artifact_storage(source_id)

    assert blocked.value.code == "MODEL_STORAGE_OBJECT_DELETE_FAILED"
    assert "删除失败（DELETE）" in blocked.value.message


def test_artifact_storage_public_url_403_fails_changlian_filepath(
    tmp_path: Path,
    monkeypatch,
):
    service = _service(tmp_path)
    source_id = _configure_artifact_oss(
        service,
        public_base_url="https://new24hlink.oss-cn-hangzhou.aliyuncs.com",
    )
    provider = ArtifactCapabilityProvider()
    monkeypatch.setattr(service, "_provider", lambda *_args: provider)
    monkeypatch.setattr(
        "platform_core.model_artifacts.requests.get",
        lambda *_args, **_kwargs: type("Response", (), {"status_code": 403})(),
    )

    with pytest.raises(PlatformError) as blocked:
        service.test_artifact_storage(source_id)

    assert blocked.value.code == "MODEL_ARTIFACT_PUBLIC_URL_UNREACHABLE"
    assert blocked.value.message == "新畅联 filePath 不可访问"
    assert provider.operations[-2:] == ["delete", "exists"]


def test_artifact_storage_full_bucket_and_object_permissions_pass(
    tmp_path: Path,
    monkeypatch,
):
    service = _service(tmp_path)
    source_id = _configure_artifact_oss(
        service,
        public_base_url="https://new24hlink.oss-cn-hangzhou.aliyuncs.com",
    )
    provider = ArtifactCapabilityProvider()
    monkeypatch.setattr(service, "_provider", lambda *_args: provider)
    monkeypatch.setattr(
        "platform_core.model_artifacts.requests.get",
        lambda *_args, **_kwargs: type("Response", (), {"status_code": 206})(),
    )

    result = service.test_artifact_storage(source_id)

    assert result["ok"] is True
    assert result["bucket_info_checked"] is True
    assert result["warning"] == ""
    assert result["public_url_checked"] is True
    assert result["public_url_reachable"] is True
    assert provider.operations == ["health", "put", "stat", "read", "delete", "exists"]


def test_generic_storage_health_contract_still_blocks_bucket_metadata_access_denied(
    tmp_path: Path,
    monkeypatch,
):
    service = _service(tmp_path)
    source_id = _configure_artifact_oss(service)
    provider = ArtifactCapabilityProvider(bucket_info_ok=False)
    monkeypatch.setattr(service, "_provider", lambda *_args: provider)

    with pytest.raises(PlatformError) as blocked:
        service.test_storage(source_id)

    assert blocked.value.code == "MODEL_STORAGE_HEALTH_AUTH_FAILED"
    assert provider.operations == ["health"]


@pytest.mark.parametrize("kind", ["TRAINING", "MODEL_CONVERSION"])
def test_active_durable_task_blocks_destructive_artifact_oss_changes(tmp_path: Path, kind: str):
    from platform_core.task_runtime import TaskKind, TaskRecord, TaskRepository, TaskStatus

    service = _service(tmp_path)
    original = ArtifactOSSConfigPayload(
        endpoint="https://oss-cn-hangzhou.aliyuncs.com",
        bucket="safe-model-bucket",
        access_key_id="artifact-key",
        access_key_secret="original-secret",
        public_base_url="https://models.example.com",
        root_prefix="changlian-ai/artifacts",
    )
    service.save_artifact_oss_config(original)
    repository = TaskRepository(tmp_path / "task_runtime" / "tasks.sqlite3")
    task_id = "active-artifact-" + kind.lower()
    repository.create(TaskRecord.new(
        task_id, "p1", TaskKind(kind),
        "payload.json", "training:cpu" if kind == "TRAINING" else "conversion:cpu",
    ))

    before = service.storage_sources_factory().get(ARTIFACT_OSS_SOURCE_ID)
    original_secret = service.storage_credentials_factory().get(before.secret_ref)

    for updates in (
        {"bucket": "other-bucket"},
        {"endpoint": "https://oss-cn-shanghai.aliyuncs.com"},
        {"root_prefix": "changed/artifacts"},
        {"access_key_id": "new-key", "access_key_secret": "new-secret"},
    ):
        proposed = original.model_copy(update={
            "access_key_id": "", "access_key_secret": "", **updates,
        })
        with pytest.raises(PlatformError) as blocked:
            service.save_artifact_oss_config(proposed)
        assert blocked.value.code == "MODEL_ARTIFACT_STORAGE_ACTIVE_TASK"
        assert service.storage_sources_factory().get(ARTIFACT_OSS_SOURCE_ID).config == before.config
        assert service.storage_credentials_factory().get(before.secret_ref) == original_secret

    # Public URL also contributes to the StorageSource generation identity;
    # no config field may silently bump the generation of an active task.
    with pytest.raises(PlatformError) as url_blocked:
        service.save_artifact_oss_config(original.model_copy(update={
            "access_key_id": "", "access_key_secret": "",
            "public_base_url": "https://cdn.example.com",
        }))
    assert url_blocked.value.code == "MODEL_ARTIFACT_STORAGE_ACTIVE_TASK"
    same = service.save_artifact_oss_config(original.model_copy(update={
        "access_key_id": "", "access_key_secret": "",
    }))
    assert same["artifact_storage"]["bucket"] == "safe-model-bucket"

    # Legacy configuration route cannot bypass the same active-task fence.
    with pytest.raises(PlatformError) as legacy_blocked:
        service.save_config(ModelArtifactConfigPayload(
            storage_source_id="default_local",
            root_prefix="unsafe/new-root",
            auto_upload_enabled=True,
        ))
    assert legacy_blocked.value.code == "MODEL_ARTIFACT_STORAGE_ACTIVE_TASK"

    repository.fail_queued_precondition(
        task_id, "injected terminal state",
        status=TaskStatus.FAILED,
    )
    service.save_artifact_oss_config(original.model_copy(update={
        "access_key_id": "", "access_key_secret": "",
        "bucket": "other-bucket",
    }))
    assert service.storage_sources_factory().get(ARTIFACT_OSS_SOURCE_ID).config["bucket"] == "other-bucket"


@pytest.mark.parametrize('endpoint', [
    'https://example.com:oss-cn-hangzhou.aliyuncs.com',
    'https://oss-cn-hangzhou.aliyuncs.com:bad-port',
    'https://[not-a-valid-ipv6',
])
def test_artifact_oss_malformed_endpoint_yields_structured_422(endpoint):
    from platform_core.model_artifacts import _normalize_artifact_oss_endpoint

    with pytest.raises(PlatformError) as failure:
        _normalize_artifact_oss_endpoint(endpoint, 'artifact-bucket')
    assert failure.value.code == 'MODEL_ARTIFACT_OSS_ENDPOINT_INVALID'
    assert failure.value.status_code == 422
    assert 'oss-cn-hangzhou.aliyuncs.com:bad-port' not in failure.value.detail



def _metadata_model(tmp_path):
    model = tmp_path / "best.pt"
    model.write_bytes(b"metadata-model")
    return {"id":"v1","stored_path":str(model),"artifact_verified":True,"training_status":"FINISHED",
            "label_codes":["smoke","fire"],"label_schema":[{"class_id":1,"code":"fire"},{"class_id":0,"code":"smoke"}],
            "training_lineage":{"task_id":"train-v1","base":{"model":"yolo11s.pt"},
                "parameters":{"actual":{"imgsz":[384,800],"precision":"fp32"}}}}

@pytest.mark.parametrize("execution", [{"compiler_precision":"F32","artifact_precision":None}, "bad optional evidence"], ids=["valid_optional","invalid_optional"])
@pytest.mark.parametrize("manifest_matches",[True,False])
def test_model_artifact_persists_only_manifest_io_bound_to_actual_output(tmp_path,monkeypatch,manifest_matches,execution):
    seed_artifact_owner(tmp_path, "p1", "a1", "v1")
    service=_service(tmp_path);version=_metadata_model(tmp_path)
    path=tmp_path/"model_bm1684_fp32.bmodel";path.write_bytes(b"compiled-fixture")
    manifest=tmp_path/"manifest.json"
    source_sha=hashlib.sha256(Path(version["stored_path"]).read_bytes()).hexdigest()
    manifest.write_text(json.dumps({"job_id":"c1","source":{"sha256":source_sha},
        "tool":{"name":"tpu-mlir","version":"1.30.2"},"onnx":{"input_shapes":[[1,3,384,640]],"output_names":["output0"],"output_count":1},
        "execution_evidence":execution,
        "sophon_validation":{"structure":"passed","chip":"bm1684","model_validation_status":"incomplete"},
        "outputs":[{"name":path.name,"sha256":hashlib.sha256(path.read_bytes()).hexdigest() if manifest_matches else "0"*64,"size_bytes":path.stat().st_size}]}),encoding="utf-8")
    job={"id":"c1","target":"sophon","status":"done","params":{"chip":"bm1684","precision":"fp32"},
         "manifest_path":str(manifest),"source_trace":{"sha256":source_sha},"outputs":[{"path":str(path)}]}
    monkeypatch.setattr(service,"_conversion_jobs",lambda *a:[job])
    rows=service.discover_version_artifacts("p1",{"id":"a1"},version)
    row=next(r for r in rows if r["target"]=="sophon")
    saved=service.repository.upsert(row)
    if manifest_matches:
        assert saved["metadata"]["model_io"]["onnx"]["input_shapes"]==[[1,3,384,640]]
        assert saved["metadata"]["model_io"]["compiled_model"] is None
        assert saved["metadata"]["sdk_name"]=="tpu-mlir" and saved["metadata"]["sdk_version"]=="1.30.2"
        assert saved["metadata"]["model_validation_status"]=="incomplete"
        assert saved["metadata"]["execution_evidence"]==(execution if isinstance(execution,dict) else {})
        assert saved["metadata"]["manifest_metadata_error"]==""
        if not isinstance(execution,dict):
            assert saved["metadata"]["execution_evidence_note"]
    else:
        assert saved["metadata"].get("model_io") is None
        assert saved["metadata"].get("execution_evidence") is None
        assert "不匹配" in saved["metadata"]["manifest_metadata_error"]
    assert saved["metadata"]["tags"]==["smoke","fire"]


def test_sophon_two_chip_assets_keep_frozen_template_and_local_identity(tmp_path,monkeypatch):
    seed_artifact_owner(tmp_path, "p1", "a1", "v1")
    service=_service(tmp_path);version=_metadata_model(tmp_path)
    original_sha=hashlib.sha256(Path(version["stored_path"]).read_bytes()).hexdigest()
    jobs=[]
    for index,(chip,precision) in enumerate((("bm1684","fp32"),("bm1688","fp16"))):
        path=tmp_path/(chip+".bmodel");path.write_bytes(("fixture-"+chip).encode())
        jobs.append({"id":"c"+str(index),"status":"done","target":"sophon","validation_status":"converted_unverified",
                     "source_trace":{"sha256":original_sha},
                     "params":{"chip":chip,"precision":precision,"input_width":640,"input_height":384,
                               "local_vendor_id":"local-s","local_chip_id":"local-"+chip,"sdk_chip_code":chip,
                               "template_id":"tpu-mlir","template_version":1,"sdk_version":"1.30.2","resource_id":"remote-s"},
                     "outputs":[{"path":str(path)}]})
    monkeypatch.setattr(service,"_conversion_jobs",lambda *a:jobs)
    for item in service.discover_version_artifacts("p1",{"id":"a1","versions":[version]},version):
        service.repository.upsert(item)
    rows=service.repository.list(project_id="p1")
    converted=[r for r in rows if r["target"]=="sophon"]
    assert len(converted)==2 and len({r["artifact_id"] for r in converted})==2
    assert {r["chip_code"] for r in converted}=={"bm1684","bm1688"}
    for row in converted:
        assert row["version_id"]=="v1" and row["metadata"]["tags"]==["smoke","fire"]
        assert row["metadata"]["local_chip_id"]=="local-"+row["chip_code"]
        assert row["metadata"]["template_version"]==1
        assert row["metadata"]["sdk_version"]=="1.30.2"
        assert row["metadata"]["conversion_params"]["input_height"]==384
    # Changing the current catalog never rewrites a committed conversion snapshot.
    service.repository.save_conversion_catalog({"vendors":[],"chips":[]},expected_revision=0)
    from platform_core.model_artifacts import ModelArtifactRepository
    assert ModelArtifactRepository(tmp_path).list(project_id="p1")==rows



@pytest.mark.parametrize("target,suffix,chip", [("original",".pt",""),("onnx",".onnx",""),("rockchip",".rknn","rk3568"),("sophon",".bmodel","bm1684x")])
def test_local_model_metadata_persists_without_external_or_storage_config(tmp_path, monkeypatch, target, suffix, chip):
    from platform_core.model_artifacts import ModelArtifactRepository
    from platform_core.algorithm_repository import open_algorithm_repository
    service = _service(tmp_path)
    service.repository.config_path.write_text('{}',encoding='utf-8')
    version = _metadata_model(tmp_path)
    catalog = open_algorithm_repository(_algorithms_file(tmp_path, "p1"))
    catalog.create_algorithm({"id": "a1", "name": "Local model"})
    catalog.attach_version("a1", version)
    converted=tmp_path/("converted"+suffix);converted.write_bytes(b"target-model")
    jobs=[] if target=="original" else [{"id":"c1","status":"done","target":target,
        "params":{"chip":chip,"precision":"fp16","input_width":640,"input_height":384},
        "source_trace":{"sha256":hashlib.sha256(Path(version["stored_path"]).read_bytes()).hexdigest()},
        "outputs":[{"path":str(converted)}],"validation_status":"converted_unverified"}]
    monkeypatch.setattr(service,"_conversion_jobs",lambda *a:jobs)
    algorithm = catalog.read_one("a1")
    version = algorithm["versions"][0]
    for discovered in service.discover_version_artifacts("p1",algorithm,version):
        service.ensure_uploaded(discovered)
    rows=ModelArtifactRepository(tmp_path).list(project_id="p1")
    artifact=next(r for r in rows if r["target"]==target)
    assert artifact["metadata"]["tags"]==["smoke","fire"]
    assert artifact["metadata"]["image_width"]==(800 if target=="original" else 640)
    assert artifact["metadata"]["image_height"]==384
    assert artifact["metadata"]["yolo_version"]=="YOLOv11s"
    assert artifact["metadata"]["label_validation_status"]=="VERIFIED"
    assert artifact["storage_status"]=="PENDING"
    if target!="original":
        assert artifact["metadata"]["precision"]=="fp16"
        assert artifact["metadata"]["source_artifact_id"] in {r["artifact_id"] for r in rows if r["target"]=="original"}


def test_model_artifact_upsert_does_not_erase_verified_metadata_and_reports_conflict(tmp_path):
    seed_artifact_owner(tmp_path, "p1", "a1", "v1")
    service=_service(tmp_path);version=_metadata_model(tmp_path)
    item=service.discover_version_artifacts("p1",{"id":"a1"},version)[0]
    item["metadata"].update(tags=["smoke","fire"],label_validation_status="VERIFIED",label_source="version_frozen")
    row=service.repository.upsert(item)
    service.repository.patch(row["artifact_id"],object_key="immutable/model.pt",public_url="https://models.example/immutable/model.pt",storage_status="UPLOADED")
    replay=service.repository.upsert({**item,"metadata":{"version_field":"stored_path","tags":None}})
    assert replay["metadata"]["tags"]==["smoke","fire"]
    assert replay["metadata"]["label_validation_status"]=="VERIFIED"
    conflict=service.repository.upsert({**item,"metadata":{**item["metadata"],"tags":["wrong-project"]}})
    assert conflict["metadata"]["tags"]==["smoke","fire"]
    assert conflict["metadata"]["label_validation_status"]=="CONFLICT"
    assert conflict["metadata"]["label_error"]
    assert conflict["object_key"]=="immutable/model.pt" and conflict["public_url"]==replay["public_url"]
    assert conflict["artifact_id"]==row["artifact_id"] and conflict["sha256"]==row["sha256"]


def test_training_attach_records_canonical_metadata_before_external_sync(tmp_path):
    from platform_core.algorithms import attach_version_if_current
    from platform_core.model_artifacts import ModelArtifactRepository
    version=_metadata_model(tmp_path)
    version.update(task_id="train-v1",framework="ultralytics")
    path=_algorithms_file(tmp_path,"p1")
    save_algorithms(path,[{"id":"a1","name":"local algorithm","versions":[]}])
    saved=attach_version_if_current(path,"a1",version,expected_current_version_id=None)
    assert saved["label_codes"]==["smoke","fire"]
    assert saved["model_metadata"]["yolo_version"]=="YOLOv11s"
    rows=ModelArtifactRepository(tmp_path).list(project_id="p1")
    assert len(rows)==1 and rows[0]["metadata"]["tags"]==["smoke","fire"]
    assert rows[0]["storage_status"]=="PENDING"


def test_metadata_registration_reuses_verified_remote_primary_identity(tmp_path):
    service=_service(tmp_path);version=_metadata_model(tmp_path)
    save_algorithms(_algorithms_file(tmp_path,"p1"),[{"id":"a1","versions":[version]}])
    item=service.discover_version_artifacts("p1",{"id":"a1"},version)[0]
    remote=service.repository.upsert({**item,"artifact_id":"old-remote-primary","target":"best","metadata":{"remote_training":True}})
    service.repository.patch(remote["artifact_id"],storage_status="UPLOADED",object_key="old/best.pt",public_url="https://models.example/old/best.pt")
    registered=service.register_version_metadata("p1","a1","v1")
    assert len(registered)==1 and registered[0]["artifact_id"]=="old-remote-primary"
    assert registered[0]["object_key"]=="old/best.pt"
    assert registered[0]["metadata"]["tags"]==["smoke","fire"]
    assert len(service.repository.list(project_id="p1"))==1


def test_conversion_notification_records_local_facts_even_when_external_mode_disabled(tmp_path,monkeypatch):
    from platform_core.external_publish_request import request_external_auto_publish_for_conversion_if_enabled
    service=_service(tmp_path);version=_metadata_model(tmp_path)
    save_algorithms(_algorithms_file(tmp_path,"p1"),[{"id":"a1","versions":[version]}])
    job_dir=_project_dir(tmp_path,"p1")/'deployment/jobs/c1';job_dir.mkdir(parents=True)
    output=job_dir/'model.bmodel';output.write_bytes(b'converted-bmodel')
    job={'id':'c1','status':'blocked_by_hardware','target':'sophon','source_id':'version::a1::v1',
         'params':{'chip':'bm1684x','precision':'fp16','input_size':640},'outputs':[{'path':str(output)}]}
    (job_dir/'job.json').write_text(json.dumps(job),encoding='utf-8')
    assert request_external_auto_publish_for_conversion_if_enabled(data_dir=tmp_path,project_id='p1',conversion_job=job) is False
    rows=service.repository.list(project_id='p1')
    assert {r['target'] for r in rows}=={'original','sophon'}
    assert all(r['metadata']['tags']==['smoke','fire'] and r['storage_status']=='PENDING' for r in rows)


def test_metadata_cli_dry_run_is_read_only_and_local_apply_is_idempotent(tmp_path,capsys):
    from scripts.audit_weight_metadata import audit,main
    service=_service(tmp_path);version=_metadata_model(tmp_path)
    save_algorithms(_algorithms_file(tmp_path,"p1"),[{"id":"a1","versions":[version]}])
    item=service.discover_version_artifacts('p1',{'id':'a1'},version)[0]
    row=service.repository.upsert({**item,'metadata':{}})
    paths=[service.repository.db_path,_project_dir(tmp_path,'p1')/'algorithms.sqlite3']
    before=[hashlib.sha256(p.read_bytes()).hexdigest() for p in paths]
    report=audit(tmp_path,'p1')
    assert report['read_only'] is True and report['external_requests_sent']==0
    assert report['artifacts'][0]['local_state']=='LOCAL_REPAIR_REQUIRED'
    assert report['artifacts'][0]['frozen_tags']==['smoke','fire']
    assert before==[hashlib.sha256(p.read_bytes()).hexdigest() for p in paths]
    assert main(['--data-dir',str(tmp_path),'--project','p1','--apply-local'])==0
    capsys.readouterr()
    assert service.repository.get(row['artifact_id'])['metadata']['tags']==['smoke','fire']
    assert audit(tmp_path,'p1')['artifacts'][0]['local_state']=='LOCAL_VERIFIED'
    assert main(['--data-dir',str(tmp_path),'--project','p1','--apply-local'])==0
    result=json.loads(capsys.readouterr().out)
    assert result['local_repair_results']==[] and len(service.repository.list(project_id='p1'))==1


def test_conversion_discovery_selects_latest_same_content_lineage_and_manifest_utc(tmp_path,monkeypatch):
    service=_service(tmp_path);version=_metadata_model(tmp_path)
    path=tmp_path/"model.rknn";path.write_bytes(b"same-content")
    digest=hashlib.sha256(path.read_bytes()).hexdigest()
    source_sha=hashlib.sha256(Path(version["stored_path"]).read_bytes()).hexdigest()
    manifest=tmp_path/"manifest.json"
    manifest.write_text(json.dumps({"job_id":"new","created_at":"2026-10-20T02:00:00Z","source":{"sha256":source_sha},"outputs":[{"name":path.name,"sha256":digest,"size_bytes":path.stat().st_size}]}),encoding="utf-8")
    common={"target":"rockchip","status":"done","params":{"chip":"rk3568"},"outputs":[{"path":str(path),"sha256":digest,"size_bytes":path.stat().st_size}],"source_trace":{"sha256":source_sha}}
    jobs=[{**common,"id":"new","finished_at":"2026-10-20T10:00:00","manifest_path":str(manifest)},{**common,"id":"old","finished_at":"2026-10-20T01:00:00Z"}]
    monkeypatch.setattr(service,"_conversion_jobs",lambda *a:jobs)
    for order in [jobs,list(reversed(jobs))]:
        monkeypatch.setattr(service,"_conversion_jobs",lambda *a:order)
        rows=service.discover_version_artifacts("p1",{"id":"a1"},version)
        converted=[r for r in rows if r["target"]=="rockchip"]
        assert len(converted)==1 and converted[0]["conversion_job_id"]=="new"
        assert converted[0]["metadata"]["finished_at"]=="2026-10-20T02:00:00Z"
        assert converted[0]["metadata"]["conversion_identity_verified"] is True


def test_original_discovery_keeps_persisted_path_when_best_has_same_bytes(tmp_path):
    service=_service(tmp_path);version=_metadata_model(tmp_path)
    best=tmp_path/"training-best.pt";best.write_bytes(Path(version["stored_path"]).read_bytes());version["best_path"]=str(best)
    originals=[r for r in service.discover_version_artifacts("p1",{"id":"a1"},version) if r["target"]=="original"]
    assert len(originals)==1 and originals[0]["source_path"]==version["stored_path"]


def test_reused_onnx_metadata_uses_verified_graph_shape_without_export_defaults(tmp_path,monkeypatch):
    service=_service(tmp_path);version=_metadata_model(tmp_path)
    # Projection consumes an identity-verified manifest; SDK graph validation has separate tests.
    path=tmp_path/"existing.onnx";path.write_bytes(b"verified-onnx-output")
    manifest=tmp_path/"manifest.json";source_sha=hashlib.sha256(Path(version["stored_path"]).read_bytes()).hexdigest()
    manifest.write_text(json.dumps({"job_id":"reuse","source":{"sha256":source_sha},
        "onnx":{"input_shapes":[[1,3,384,640]]},"execution_evidence":{"onnx_export":"reused_existing_onnx"},
        "outputs":[{"name":path.name,"sha256":hashlib.sha256(path.read_bytes()).hexdigest(),"size_bytes":path.stat().st_size}]}),encoding="utf-8")
    job={"id":"reuse","target":"onnx","status":"done","params":{"onnx_source_reused":True},
        "source_trace":{"sha256":source_sha},"manifest_path":str(manifest),"outputs":[{"path":str(path)}]}
    monkeypatch.setattr(service,"_conversion_jobs",lambda *a:[job])
    artifact=next(r for r in service.discover_version_artifacts("p1",{"id":"a1"},version) if r["target"]=="onnx")
    assert artifact["metadata"]["image_width"]==640 and artifact["metadata"]["image_height"]==384
    assert artifact["metadata"]["execution_evidence"]["onnx_export"]=="reused_existing_onnx"


def test_same_file_cannot_overwrite_stable_local_business_identity(tmp_path):
    seed_artifact_owner(tmp_path, "p1", "a1", "v1")
    service=_service(tmp_path);version=_metadata_model(tmp_path)
    item=service.discover_version_artifacts("p1",{"id":"a1"},version)[0]
    item['metadata'].update(local_vendor_id='vendor-a',local_chip_id='chip-a')
    first=service.repository.upsert(item)
    with pytest.raises(PlatformError,match='MODEL_ARTIFACT_LOCAL_IDENTITY_CONFLICT'):
        service.repository.upsert({**item,'metadata':{**item['metadata'],'local_vendor_id':'vendor-b','local_chip_id':'chip-b'}})
    assert service.repository.get(first['artifact_id'])==first
    assert len(service.repository.list(project_id='p1'))==1



@pytest.mark.parametrize("mismatch", ["", "remote_job_id", "source_sha", "output_sha"])
def test_legacy_remote_onnx_manifest_recovers_only_bound_utc_evidence(tmp_path, monkeypatch, mismatch):
    service = _service(tmp_path)
    version = _metadata_model(tmp_path)
    source_sha = hashlib.sha256(Path(version["stored_path"]).read_bytes()).hexdigest()
    job_dir = _project_dir(tmp_path, "p1") / "deployment/jobs/legacy-local"
    artifacts = job_dir / "artifacts"
    artifacts.mkdir(parents=True)
    old_path = artifacts / "old.onnx"
    old_path.write_bytes(b"legacy-onnx")
    old_sha = hashlib.sha256(old_path.read_bytes()).hexdigest()
    manifest = {
        "job_id": "legacy-remote",
        "created_at": "2026-11-12T06:06:44+00:00",
        "source": {"sha256": source_sha},
        "outputs": [{"name": "old.onnx", "sha256": old_sha, "size_bytes": old_path.stat().st_size}],
    }
    if mismatch == "remote_job_id":
        manifest["job_id"] = "other-remote-id"
    if mismatch == "source_sha":
        manifest["source"]["sha256"] = "0" * 64
    if mismatch == "output_sha":
        manifest["outputs"][0]["sha256"] = "0" * 64
    (artifacts / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    legacy = {
        "id": "legacy-local", "remote_job_id": "legacy-remote",
        "status": "done", "target": "onnx", "source_trace": {"sha256": source_sha},
        "finished_at": "2026-11-12 14:06:47",
        "outputs": [{"path": str(old_path), "size_mb": 0.0}],
    }
    new_dir = _project_dir(tmp_path, "p1") / "deployment/jobs/new-local/artifacts"
    new_dir.mkdir(parents=True)
    new_path = new_dir / "new.onnx"
    new_path.write_bytes(b"new-onnx")
    new_sha = hashlib.sha256(new_path.read_bytes()).hexdigest()
    newer = {
        "id": "new-local", "status": "done", "target": "onnx",
        "source_trace": {"sha256": source_sha},
        "finished_at": "2026-11-12T06:15:49+00:00",
        "outputs": [{"path": str(new_path), "sha256": new_sha,
                     "size_bytes": new_path.stat().st_size}],
    }
    monkeypatch.setattr(service, "_conversion_jobs", lambda *args: [legacy, newer])
    discovered = service.discover_version_artifacts("p1", {"id": "a1"}, version)
    by_name = {row["file_name"]: row for row in discovered if row["target"] == "onnx"}
    old = by_name["old.onnx"]["metadata"]
    new = by_name["new.onnx"]["metadata"]
    assert new["finished_at"] == "2026-11-12T06:15:49+00:00"
    assert new["conversion_identity_verified"] is True
    if mismatch == "":
        assert old["conversion_identity_verified"] is True
        assert old["finished_at"] == manifest["created_at"]
        assert old["completion_evidence_source"] == "bound_conversion_manifest"
        from platform_core.model_artifacts import conversion_completion_rank
        assert conversion_completion_rank(new, "new-local", new_sha) > conversion_completion_rank(old, "legacy-local", old_sha)
    else:
        assert old["conversion_identity_verified"] is False
        assert old["finished_at"] == "2026-11-12 14:06:47"
        assert "不匹配" in old["manifest_metadata_error"]



def test_remote_utc_receipt_and_self_hash_without_manifest_cannot_prove_conversion(tmp_path, monkeypatch):
    service = _service(tmp_path)
    version = _metadata_model(tmp_path)
    output = tmp_path / "remote-no-manifest.onnx"
    output.write_bytes(b"model-without-bound-manifest")
    source_sha = hashlib.sha256(Path(version["stored_path"]).read_bytes()).hexdigest()
    job = {
        "id": "local-received", "remote_job_id": "remote-received",
        "target": "onnx", "status": "done",
        "source_trace": {"sha256": source_sha},
        "conversion_finished_at": "2026-11-12T06:15:49+00:00",
        "outputs": [{
            "path": str(output),
            "sha256": hashlib.sha256(output.read_bytes()).hexdigest(),
            "size_bytes": output.stat().st_size,
        }],
    }
    monkeypatch.setattr(service, "_conversion_jobs", lambda *args: [job])
    item = next(row for row in service.discover_version_artifacts("p1", {"id": "a1"}, version) if row["target"] == "onnx")
    assert item["metadata"]["finished_at"] == "2026-11-12T06:15:49+00:00"
    assert item["metadata"]["remote_job_id"] == "remote-received"
    assert item["metadata"]["conversion_identity_verified"] is False


def _digest_bound_manifest(path, source_sha, *, tamper=False, legacy=False):
    import hashlib as _hashlib
    from platform_core.conversion import source_manifest_digest
    digest = _hashlib.sha256(path.read_bytes()).hexdigest()
    manifest = {
        "job_id": "c1", "created_at": "2026-10-20T02:00:00Z", "status": "runtime_verified",
        "source": {"sha256": source_sha},
        "onnx": {"input_shapes": [[1, 3, 384, 640]], "sha256": digest,
                 "output_names": ["output0"], "output_count": 1},
        "tool": {"name": "ultralytics-export", "version": "8.4.127"},
        "outputs": [{"name": path.name, "sha256": digest, "size_bytes": path.stat().st_size}],
        "source_manifest": {
            "schema_version": 1,
            "source": {"sha256": source_sha, "size_bytes": 1, "file_name": "best.pt"},
            "onnx": {"sha256": digest},
            "outputs": [{"name": path.name, "sha256": digest, "size_bytes": path.stat().st_size}],
        },
    }
    if not legacy:
        manifest["manifest_digest"] = source_manifest_digest(manifest)
        if tamper:
            manifest["manifest_digest"] = "0" * 64
    else:
        manifest.pop("source_manifest")
    return manifest, digest


def test_artifact_metadata_recomputes_source_manifest_digest_and_projects_status(tmp_path, monkeypatch):
    seed_artifact_owner(tmp_path, "p1", "a1", "v1")
    import hashlib as _hashlib
    service = _service(tmp_path)
    version = _metadata_model(tmp_path)
    path = tmp_path / "converted.onnx"
    path.write_bytes(b"real-onnx-bytes-for-digest")
    source_sha = _hashlib.sha256(Path(version["stored_path"]).read_bytes()).hexdigest()
    manifest_path = tmp_path / "manifest.json"
    manifest, output_sha = _digest_bound_manifest(path, source_sha)
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    job = {"id": "c1", "status": "done", "target": "onnx",
           "source_trace": {"sha256": source_sha}, "manifest_path": str(manifest_path),
           "outputs": [{"path": str(path)}],
           "numeric_status": "consistent",
           "publication_status": "numeric_consistent_delivery_evidence_incomplete",
           "numeric_validation": {"verification_id": "nv_1", "verdict": "consistent",
                                  "hardware_verified": False, "ground_truth_used": False,
                                  "sample_count": 2, "internal_field": "ignored"}}
    monkeypatch.setattr(service, "_conversion_jobs", lambda *args: [job])
    row = next(r for r in service.discover_version_artifacts("p1", {"id": "a1"}, version)
               if r["target"] == "onnx")
    metadata = row["metadata"]
    assert metadata["conversion_identity_verified"] is True
    assert metadata["manifest_integrity_status"] == "digest_verified"
    assert metadata["manifest_legacy"] is False
    assert metadata["manifest_digest"] == manifest["manifest_digest"]
    assert metadata["source_manifest"]["source"]["sha256"] == source_sha
    assert metadata["source_manifest"]["onnx"]["sha256"] == output_sha
    assert metadata["source_manifest"]["manifest_digest"] == manifest["manifest_digest"]
    assert metadata["numeric_status"] == "consistent"
    assert metadata["publication_status"] == "numeric_consistent_delivery_evidence_incomplete"
    assert metadata["numeric_validation"]["verdict"] == "consistent"
    assert "internal_field" not in metadata["numeric_validation"]
    # A legacy published summary carries no identity binding: it is copied as
    # before but explicitly reported as unverifiable.
    assert metadata["numeric_validation_binding_status"] == "unavailable"
    saved = service.repository.upsert(row)
    assert saved["metadata"]["manifest_digest"] == manifest["manifest_digest"]
    # A sparse metadata refresh must not erase the frozen manifest identity.
    replay = service.repository.upsert({**row, "metadata": {"version_field": "stored_path"}})
    assert replay["metadata"]["manifest_digest"] == manifest["manifest_digest"]
    assert replay["metadata"]["source_manifest"]["source"]["sha256"] == source_sha

    # A legacy manifest keeps the existing identity check but says "unverified".
    legacy, _ = _digest_bound_manifest(path, source_sha, legacy=True)
    manifest_path.write_text(json.dumps(legacy), encoding="utf-8")
    row = next(r for r in service.discover_version_artifacts("p1", {"id": "a1"}, version)
               if r["target"] == "onnx")
    assert row["metadata"]["manifest_metadata_error"] == ""
    assert row["metadata"]["manifest_integrity_status"] == "legacy_unverified_digest"
    assert row["metadata"]["manifest_legacy"] is True
    assert row["metadata"]["manifest_digest"] == ""

    # A recorded digest that does not recompute means tampering: never trust its IO.
    tampered, _ = _digest_bound_manifest(path, source_sha, tamper=True)
    manifest_path.write_text(json.dumps(tampered), encoding="utf-8")
    row = next(r for r in service.discover_version_artifacts("p1", {"id": "a1"}, version)
               if r["target"] == "onnx")
    assert row["metadata"]["conversion_identity_verified"] is False
    assert row["metadata"]["manifest_integrity_status"] == "digest_mismatch"
    assert "不匹配" in row["metadata"]["manifest_metadata_error"]
    saved = service.repository.upsert(row)
    assert saved["metadata"]["conversion_identity_verified"] is False


def _numeric_bound_job(tmp_path, version, *, identity_overrides=None):
    """Conversion job whose published numeric evidence is bound to its identity."""
    path = tmp_path / "numeric-bound.onnx"
    path.write_bytes(b"numeric-evidence-bound-onnx")
    source_sha = hashlib.sha256(Path(version["stored_path"]).read_bytes()).hexdigest()
    manifest_path = tmp_path / "numeric-manifest.json"
    manifest, output_sha = _digest_bound_manifest(path, source_sha)
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    identity = {
        "project_id": "p1", "algorithm_id": "a1", "version_id": "v1",
        "conversion_job_id": "c1", "source_pt_sha256": source_sha,
        "onnx_sha256": output_sha, "target_artifact_sha256": output_sha,
        "manifest_digest": manifest["manifest_digest"],
        "status": "verified", "identity_digest": "a" * 64,
    }
    identity.update(identity_overrides or {})
    job = {
        "id": "c1", "status": "done", "target": "onnx",
        "source_trace": {"sha256": source_sha, "algorithm_id": "a1", "version_id": "v1"},
        "manifest_path": str(manifest_path),
        "outputs": [{"path": str(path)}],
        "numeric_status": "consistent",
        "publication_status": "numeric_consistent_delivery_evidence_incomplete",
        "numeric_validation": {
            "verification_id": "nv_" + "1" * 32, "status": "completed",
            "verdict": "consistent", "raw_verdict": "consistent",
            "detection_status": "consistent", "sample_count": 2,
            "protocol": "pt-onnx-raw-and-detection-v4", "precision": "fp32",
            "hardware_verified": False, "ground_truth_used": False,
            "completed_at": "2026-11-24T00:00:00+00:00",
            "result_ref": "numeric-validations/nv_x/result.json",
            "evidence_ref": "numeric-validations/nv_x/evidence/nv_x.json",
            "identity": identity, "identity_digest": "a" * 64,
            "content_digest": "b" * 64,
        },
    }
    return job, path, manifest


def test_artifact_metadata_promotes_numeric_evidence_bound_to_current_artifact(tmp_path, monkeypatch):
    seed_artifact_owner(tmp_path, "p1", "a1", "v1")
    service = _service(tmp_path)
    version = _metadata_model(tmp_path)
    job, _, manifest = _numeric_bound_job(tmp_path, version)
    monkeypatch.setattr(service, "_conversion_jobs", lambda *args: [job])
    row = next(r for r in service.discover_version_artifacts("p1", {"id": "a1"}, version)
               if r["target"] == "onnx")
    metadata = row["metadata"]
    assert metadata["conversion_identity_verified"] is True
    assert metadata["numeric_validation_binding_status"] == "verified"
    assert metadata["numeric_status"] == "consistent"
    assert metadata["publication_status"] == "numeric_consistent_delivery_evidence_incomplete"
    assert metadata["numeric_validation"]["binding_status"] == "verified"
    assert metadata["numeric_validation"]["evidence_ref"].endswith(".json")
    assert metadata["numeric_validation"]["identity_digest"] == "a" * 64
    assert metadata["manifest_digest"] == manifest["manifest_digest"]
    saved = service.repository.upsert(row)
    assert saved["metadata"]["numeric_validation_binding_status"] == "verified"
    replay = service.repository.upsert({**row, "metadata": {"version_field": "stored_path"}})
    assert replay["metadata"]["numeric_validation_binding_status"] == "verified"


@pytest.mark.parametrize("overrides", [
    {"onnx_sha256": "0" * 64},
    {"manifest_digest": "0" * 64},
    {"algorithm_id": "another-algorithm"},
], ids=["changed_onnx", "changed_manifest", "changed_algorithm"])
def test_artifact_metadata_downgrades_numeric_evidence_of_another_identity(tmp_path, monkeypatch, overrides):
    service = _service(tmp_path)
    version = _metadata_model(tmp_path)
    job, _, _ = _numeric_bound_job(tmp_path, version, identity_overrides=overrides)
    monkeypatch.setattr(service, "_conversion_jobs", lambda *args: [job])
    row = next(r for r in service.discover_version_artifacts("p1", {"id": "a1"}, version)
               if r["target"] == "onnx")
    metadata = row["metadata"]
    assert metadata["numeric_validation_binding_status"] == "stale"
    # Stale evidence is never presented as the current artifact's quality proof.
    assert metadata["numeric_status"] == "unavailable"
    assert metadata["publication_status"] == "blocked_numeric_stale"
    assert metadata["numeric_validation"]["status"] == "stale"
    assert metadata["numeric_validation"]["binding_status"] == "stale"
    assert metadata["numeric_validation"]["evidence_ref"].endswith(".json")


# ---------------------------------------------------------------------------
# N5.3: delivery quality preflight consuming model SHA / manifest digest /
# numeric evidence / runtime / hardware status. Unverified attachments stay
# deliverable but are never presented as formal activation or hardware pass.
# ---------------------------------------------------------------------------
def _seed_two_versions(root: Path):
    project = _project_dir(root, "p1")
    models = {}
    for version_id in ("v1", "v2"):
        model = project / "algorithm_versions" / "local-a1" / version_id / "best.pt"
        model.parent.mkdir(parents=True, exist_ok=True)
        model.write_bytes(f"best-model-{version_id}".encode())
        models[version_id] = model
    save_algorithms(_algorithms_file(root, "p1"), [{
        "id": "local-a1", "name": "本平台自建算法",
        "current_version_id": "v1",
        "versions": [
            {"id": version_id, "version_name": f"2026010{index}000000",
             "training_status": "SUCCEEDED", "artifact_verified": True,
             "stored_path": str(models[version_id]), "best_path": str(models[version_id]),
             "model_name": "best.pt"}
            for index, version_id in enumerate(("v1", "v2"), start=1)
        ],
        "version_operations": [],
    }])
    conversion = project / "deployment" / "jobs" / "convert-v2"
    output = conversion / "artifacts" / "model.onnx"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(b"onnx-v2-bytes")
    source_sha = hashlib.sha256(models["v2"].read_bytes()).hexdigest()
    (conversion / "job.json").write_text(json.dumps({
        "id": "convert-v2", "status": "done", "target": "onnx", "project_id": "p1",
        "source_id": "version::local-a1::v2",
        "source_meta": {"algorithm_id": "local-a1", "version_id": "v2"},
        "source_trace": {"algorithm_id": "local-a1", "version_id": "v2",
                         "sha256": source_sha},
        "params": {"precision": "fp32"},
        "outputs": [{"path": str(output), "available": True,
                     "sha256": hashlib.sha256(output.read_bytes()).hexdigest(),
                     "size_bytes": output.stat().st_size}],
    }), encoding="utf-8")
    return models, output


def test_delivery_quality_preflight_unverified_conversion_is_attachment_only(tmp_path):
    from platform_core.model_artifacts import delivery_artifact_quality_preflight

    models, _ = _seed_two_versions(tmp_path)
    service = _service(tmp_path)
    algorithm = list_algorithms(_algorithms_file(tmp_path, "p1"))[0]
    version = next(row for row in algorithm["versions"] if row["id"] == "v2")
    discovered = service.discover_version_artifacts("p1", algorithm, version)
    conversion = next(row for row in discovered if row["target"] == "onnx")
    preflight = delivery_artifact_quality_preflight(tmp_path, conversion)
    assert preflight["schema"] == "delivery-quality-preflight-v1"
    assert preflight["formal_activation_eligible"] is False
    assert preflight["present_as_formal_activation"] is False
    assert preflight["delivery_presentation"] == "UNVERIFIED_ATTACHMENT"
    assert preflight["attachment_delivery_allowed"] is True
    assert preflight["present_as_hardware_accepted"] is False
    assert preflight["hardware_acceptance"] == "NOT_VERIFIED"
    assert preflight["numeric_status_alone_is_sufficient"] is False
    assert preflight["model_sha_matches"] is True
    assert preflight["model_sha256"] == conversion["sha256"]
    # No bound manifest: its digest cannot be trusted even though the raw output
    # bytes are self-consistent; numeric evidence is absent.
    assert "MANIFEST_DIGEST_UNVERIFIED" in preflight["reasons"]
    assert "NUMERIC_EVIDENCE_MISSING" in preflight["reasons"]
    assert "RUNTIME_VERIFICATION_UNAVAILABLE" in preflight["reasons"]
    original = next(row for row in discovered if row["target"] == "original")
    original_preflight = delivery_artifact_quality_preflight(tmp_path, original)
    assert original_preflight["formal_activation_eligible"] is True
    assert original_preflight["delivery_presentation"] == "FORMAL_ACTIVATION"
    assert original_preflight["hardware_acceptance"] == "NOT_VERIFIED"


def test_delivery_quality_preflight_never_trusts_numeric_status_alone(tmp_path):
    from platform_core.model_artifacts import delivery_artifact_quality_preflight

    model = tmp_path / "artifact.onnx"
    model.write_bytes(b"artifact-bytes")
    sha = hashlib.sha256(model.read_bytes()).hexdigest()
    metadata = {
        "manifest_digest": "a" * 64, "manifest_integrity_status": "digest_verified",
        "conversion_identity_verified": True, "runtime_verified": True,
        "hardware_verified": False, "numeric_status": "consistent",
        "numeric_validation": {},
    }
    artifact = {"artifact_id": "a1", "target": "onnx", "file_name": model.name,
                "source_path": str(model), "sha256": sha, "metadata": metadata}
    preflight = delivery_artifact_quality_preflight(tmp_path, artifact)
    assert preflight["formal_activation_eligible"] is False
    assert preflight["delivery_presentation"] == "UNVERIFIED_ATTACHMENT"
    assert preflight["attachment_delivery_allowed"] is True
    assert "NUMERIC_EVIDENCE_MISSING" in preflight["reasons"]
    assert "NUMERIC_STATUS_WITHOUT_EVIDENCE" in preflight["reasons"]
    # A published evidence reference that is missing on disk is fail-closed even
    # though the mutable record claims a verified binding.
    projected = {
        **artifact,
        "metadata": {**metadata, "numeric_validation": {
            "verification_id": "nv_" + "1" * 32, "content_digest": "b" * 64,
            "evidence_ref": "numeric-validations/nv_x/evidence/nv_x.json",
        }},
    }
    missing = delivery_artifact_quality_preflight(tmp_path, projected)
    assert missing["formal_activation_eligible"] is False
    assert missing["numeric_evidence"]["code"] in {
        "EVIDENCE_REQUEST_UNREADABLE", "EVIDENCE_REF_UNREADABLE",
        "EVIDENCE_RESULT_UNAVAILABLE", "EVIDENCE_BINDING_MISSING",
    }
    # Artifact bytes changing after discovery invalidates the model SHA identity.
    tampered = {**artifact, "sha256": "0" * 64}
    changed = delivery_artifact_quality_preflight(tmp_path, tampered)
    assert changed["formal_activation_eligible"] is False
    assert changed["model_sha_matches"] is False
    assert "MODEL_SHA_MISMATCH" in changed["reasons"]


# ---------------------------------------------------------------------------
# N5.4: read-only deployment activation / rollback dry-runs. Tests assert no
# state change and cover operation_id, duplicates, lost response, late requests
# and concurrency conflicts without touching a device or external platform.
# ---------------------------------------------------------------------------
def _version_operations(tmp_path: Path, operations: list[dict]):
    algorithms = list_algorithms(_algorithms_file(tmp_path, "p1"))
    algorithms[0]["version_operations"] = operations
    save_algorithms(_algorithms_file(tmp_path, "p1"), algorithms)


def _dry_run_snapshot(tmp_path: Path, service) -> dict:
    from platform_core.algorithms import algorithm_store_revision

    algorithms = list_algorithms(_algorithms_file(tmp_path, "p1"))
    return {
        "revision": algorithm_store_revision(_algorithms_file(tmp_path, "p1")),
        "current_version_id": algorithms[0]["current_version_id"],
        "version_ids": sorted(row["id"] for row in algorithms[0]["versions"]),
        "version_operations": json.loads(json.dumps(
            algorithms[0].get("version_operations") or [])),
        "artifact_rows": len(service.repository.list(project_id="p1", limit=500)),
    }


def test_deployment_activation_dry_run_is_read_only_and_guards_operations(tmp_path):
    _seed_two_versions(tmp_path)
    service = _service(tmp_path)
    before = _dry_run_snapshot(tmp_path, service)
    plan = service.deployment_activation_dry_run(
        "p1", "local-a1", "v2",
        operation_id="op-activate-1", expected_current_version_id="v1",
    )
    assert plan["schema"] == "deployment-activation-dry-run-v1"
    assert plan["dry_run"] is True and plan["state_unchanged"] is True
    assert plan["device_calls"] is False and plan["external_platform_calls"] is False
    assert plan["project_id"] == "p1" and plan["algorithm_id"] == "local-a1"
    assert plan["version_id"] == "v2" and plan["current_version_id"] == "v1"
    assert plan["expected_current_version_id"] == "v1"
    assert plan["already_current"] is False
    assert plan["activation_eligible"] is True, plan
    assert plan["would_change_state"] is True
    assert plan["hardware_acceptance"] == "NOT_VERIFIED"
    assert plan["dependency_check"] == "NOT_EVALUATED"
    presentations = {row["target"]: row["delivery_presentation"] for row in plan["artifacts"]}
    assert presentations["original"] == "FORMAL_ACTIVATION"
    assert presentations["onnx"] == "UNVERIFIED_ATTACHMENT"
    assert plan["unverified_attachment_artifacts"]
    assert plan["side_effects"] == []
    assert _dry_run_snapshot(tmp_path, service) == before
    # Replayed dry-run is deterministic and still changes nothing (lost response).
    replay = service.deployment_activation_dry_run(
        "p1", "local-a1", "v2",
        operation_id="op-activate-1", expected_current_version_id="v1",
    )
    assert replay == plan
    assert _dry_run_snapshot(tmp_path, service) == before
    # Late request built on an obsolete current pointer is refused, not replanned.
    stale = service.deployment_activation_dry_run(
        "p1", "local-a1", "v2",
        operation_id="op-activate-2", expected_current_version_id="v0",
    )
    assert stale["stale_request"] is True
    assert stale["code"] == "ALGORITHM_VERSION_CONFLICT"
    assert stale["would_change_state"] is False
    assert _dry_run_snapshot(tmp_path, service) == before
    # Duplicate operation id / lost response converges without another plan.
    _version_operations(tmp_path, [
        {"id": "op-activate-1", "action": "activate", "to_version_id": "v2"},
    ])
    applied = service.deployment_activation_dry_run(
        "p1", "local-a1", "v2",
        operation_id="op-activate-1", expected_current_version_id="v1",
    )
    assert applied["already_applied"] is True and applied["idempotent"] is True
    assert applied["would_change_state"] is False
    assert applied["code"] == "OPERATION_ALREADY_APPLIED"
    # Reusing the same operation id for another target is a conflict.
    reused = service.deployment_activation_dry_run(
        "p1", "local-a1", "v1",
        operation_id="op-activate-1", expected_current_version_id="v1",
    )
    assert reused["operation_conflict"] is True
    assert reused["code"] == "OPERATION_ID_CONFLICT"
    # Concurrency: a pointer moved by another request makes this plan stale.
    algorithms = list_algorithms(_algorithms_file(tmp_path, "p1"))
    algorithms[0]["current_version_id"] = "v2"
    save_algorithms(_algorithms_file(tmp_path, "p1"), algorithms)
    moved = service.deployment_activation_dry_run(
        "p1", "local-a1", "v1",
        operation_id="op-activate-3", expected_current_version_id="v1",
    )
    assert moved["stale_request"] is True
    assert moved["code"] == "ALGORITHM_VERSION_CONFLICT"
    after = _dry_run_snapshot(tmp_path, service)
    assert after["current_version_id"] == "v2"


def test_rollback_dry_run_is_read_only_and_guards_operations(tmp_path):
    _seed_two_versions(tmp_path)
    service = _service(tmp_path)
    before = _dry_run_snapshot(tmp_path, service)
    plan = service.rollback_dry_run(
        "p1", "local-a1", "v2",
        operation_id="op-rollback-1", expected_current_version_id="v1",
    )
    assert plan["schema"] == "deployment-rollback-dry-run-v1"
    assert plan["dry_run"] is True and plan["state_unchanged"] is True
    assert plan["device_calls"] is False and plan["external_platform_calls"] is False
    assert plan["current_version_id"] == "v1"
    assert plan["target_version_id"] == "v2"
    assert plan["deleted_version_id"] == "v1"
    assert plan["would_change_state"] is True
    assert plan["remote_delete"] == "DRY_RUN_NOT_PERFORMED"
    assert plan["cleanup"] == "DRY_RUN_NOT_PERFORMED"
    assert plan["hardware_acceptance"] == "NOT_VERIFIED"
    assert plan["deletion_artifacts"]
    assert all(row["delivery_presentation"] for row in plan["deletion_artifacts"])
    assert plan["side_effects"] == []
    assert _dry_run_snapshot(tmp_path, service) == before
    # Lost response: the same request is replanned identically, state untouched.
    assert service.rollback_dry_run(
        "p1", "local-a1", "v2",
        operation_id="op-rollback-1", expected_current_version_id="v1",
    ) == plan
    assert _dry_run_snapshot(tmp_path, service) == before
    # Late request on an obsolete pointer.
    stale = service.rollback_dry_run(
        "p1", "local-a1", "v2",
        operation_id="op-rollback-2", expected_current_version_id="v0",
    )
    assert stale["stale_request"] is True
    assert stale["code"] == "ALGORITHM_VERSION_CONFLICT"
    assert stale["would_change_state"] is False
    # Target already current: idempotent, no state change.
    current = service.rollback_dry_run(
        "p1", "local-a1", "v1",
        operation_id="op-rollback-3", expected_current_version_id="v1",
    )
    assert current["code"] == "ALGORITHM_VERSION_ALREADY_CURRENT"
    assert current["idempotent"] is True
    assert current["would_change_state"] is False
    # Missing target version never guesses.
    missing = service.rollback_dry_run(
        "p1", "local-a1", "v9",
        operation_id="op-rollback-4", expected_current_version_id="v1",
    )
    assert missing["code"] == "ALGORITHM_VERSION_NOT_FOUND"
    assert missing["would_change_state"] is False
    # Duplicate operation id (already applied) converges without a second write.
    _version_operations(tmp_path, [
        {"id": "op-rollback-1", "action": "rollback_and_delete", "to_version_id": "v2"},
    ])
    applied = service.rollback_dry_run(
        "p1", "local-a1", "v2",
        operation_id="op-rollback-1", expected_current_version_id="v1",
    )
    assert applied["already_applied"] is True and applied["idempotent"] is True
    assert applied["would_change_state"] is False
    assert applied["code"] == "OPERATION_ALREADY_APPLIED"
    # Same operation id aimed at another target is a conflict, not a retry.
    conflict = service.rollback_dry_run(
        "p1", "local-a1", "v1",
        operation_id="op-rollback-1", expected_current_version_id="v1",
    )
    assert conflict["operation_conflict"] is True
    assert conflict["code"] == "OPERATION_ID_CONFLICT"
    after = _dry_run_snapshot(tmp_path, service)
    assert after["current_version_id"] == "v1"
    assert after["version_ids"] == ["v1", "v2"]
