"""FP-02: creation-time base selection for local iteration and external PT."""

import pytest
from fastapi import HTTPException

from platform_core.training_create_service import (
    freeze_training_mother_model,
    resolve_algorithm_asset,
    resolve_base_admission,
)
from platform_core.external_algorithm_platform import resolve_base_from_versions


class Payload:
    def __init__(self, base_version_id=None, algorithm_asset_id="a", model=""):
        self.base_version_id = base_version_id
        self.algorithm_asset_id = algorithm_asset_id
        self.model = model


def code(error):
    return error.value.detail["code"]


def resolution(effective, blocked="", detail="", latest=""):
    return {
        "effective_base_version": {"version_id": effective} if effective else None,
        "latest_version": {"version_id": latest} if latest else None,
        "blocked_reason": blocked,
        "latest_block_detail": detail,
    }


def local(versions):
    return {"id": "a", "source_type": "LOCAL", "versions": versions}


def external(versions):
    return {"id": "a", "source_type": "EXTERNAL_IMPORT", "versions": versions}


VERSIONS = [
    {"id": "v2", "version_no": "2", "training_status": "SUCCEEDED",
     "artifact_verified": True, "trainable": True},
    {"id": "v1", "version_no": "1", "training_status": "SUCCEEDED",
     "artifact_verified": True, "trainable": True},
]


def test_a_first_training_uses_the_formal_mother_model_only():
    assert resolve_base_admission(
        asset_algorithm=local([]), payload=Payload(), reference_version_id="",
    ) == ""
    with pytest.raises(HTTPException) as error:
        resolve_base_admission(
            asset_algorithm=local([]), payload=Payload("v1"),
            reference_version_id="",
        )
    assert code(error) == "TRAINING_BASE_NOT_AVAILABLE"


def test_a_local_iteration_can_only_inherit_the_current_version():
    assert resolve_base_admission(
        asset_algorithm=local(VERSIONS), payload=Payload("v2"),
        reference_version_id="v2", resolution=resolution("v2"),
    ) == "v2"
    with pytest.raises(HTTPException) as error:
        resolve_base_admission(
            asset_algorithm=local(VERSIONS), payload=Payload("v1"),
            reference_version_id="v2", resolution=resolution("v2"),
        )
    assert code(error) == "TRAINING_BASE_NOT_CURRENT"


def test_a_legacy_null_pointer_is_pinned_to_the_effective_version():
    """A NULL formal pointer must not let an arbitrary historical PT through."""
    assert resolve_base_admission(
        asset_algorithm=local(VERSIONS), payload=Payload(),
        reference_version_id="", resolution=resolution("v2"),
    ) == "v2"
    with pytest.raises(HTTPException) as error:
        resolve_base_admission(
            asset_algorithm=local(VERSIONS), payload=Payload("v1"),
            reference_version_id="", resolution=resolution("v2"),
        )
    assert code(error) == "TRAINING_BASE_NOT_CURRENT"


def test_an_external_algorithm_must_use_the_latest_effective_pt():
    # The pointer already names the effective PT: it is the base that is frozen.
    assert resolve_base_admission(
        asset_algorithm=external(VERSIONS), payload=Payload("v6"),
        reference_version_id="v6", resolution=resolution("v6"),
    ) == "v6"
    # A stale pointer is refused instead of silently freezing a non-current PT.
    with pytest.raises(HTTPException) as error:
        resolve_base_admission(
            asset_algorithm=external(VERSIONS), payload=Payload("v6"),
            reference_version_id="v5", resolution=resolution("v6"),
        )
    assert code(error) == "TRAINING_EXTERNAL_BASE_STALE"
    with pytest.raises(HTTPException) as error:
        resolve_base_admission(
            asset_algorithm=external(VERSIONS), payload=Payload("v5"),
            reference_version_id="v5", resolution=resolution("v6"),
        )
    assert code(error) == "TRAINING_BASE_NOT_CURRENT"
    # A legacy null pointer is pinned to the effective business PT.
    assert resolve_base_admission(
        asset_algorithm=external(VERSIONS), payload=Payload(),
        reference_version_id="", resolution=resolution("v6"),
    ) == "v6"


def test_a_blocked_latest_local_version_cannot_be_replaced_by_an_older_one():
    with pytest.raises(HTTPException) as error:
        resolve_base_admission(
            asset_algorithm=local(VERSIONS), payload=Payload(),
            reference_version_id="v3",
            resolution=resolution("", "LATEST_NOT_TRAINABLE", "VERSION_NOT_TRAINABLE", latest="v3"),
        )
    assert code(error) == "TRAINING_BASE_NOT_READY"
    with pytest.raises(HTTPException) as error:
        resolve_base_admission(
            asset_algorithm=local(VERSIONS), payload=Payload(),
            reference_version_id="",
            resolution=resolution("", "NO_TRAINABLE_VERSION", "VERSION_NOT_TRAINABLE", latest="v3"),
        )
    assert code(error) == "TRAINING_BASE_NOT_READY"
    # A formal rollback pointer that is not the blocked latest stays authoritative.
    assert resolve_base_admission(
        asset_algorithm=local(VERSIONS), payload=Payload(),
        reference_version_id="v2",
        resolution=resolution("", "LATEST_NOT_TRAINABLE", "VERSION_NOT_TRAINABLE", latest="v3"),
    ) == "v2"


def test_an_unavailable_or_missing_external_pt_blocks_instead_of_downgrading():
    with pytest.raises(HTTPException) as error:
        resolve_base_admission(
            asset_algorithm=external(VERSIONS), payload=Payload(),
            reference_version_id="v5",
            resolution=resolution("", "LATEST_NOT_TRAINABLE", "PT_NOT_READY:DOWNLOADING"),
        )
    assert code(error) == "TRAINING_EXTERNAL_BASE_UNAVAILABLE"


def test_external_without_versions_is_a_normal_first_training():
    # No synced version: a 新畅联 algorithm is a normal first training and may
    # use the same qualified public mother model as a local algorithm. The
    # mother-model freeze still enforces provenance/security.
    assert resolve_base_admission(
        asset_algorithm=external([]), payload=Payload(),
        reference_version_id="", resolution=resolution(""),
    ) == ""
    with pytest.raises(HTTPException) as error:
        resolve_base_admission(
            asset_algorithm=external([]), payload=Payload("v1"),
            reference_version_id="", resolution=resolution(""),
        )
    assert code(error) == "TRAINING_BASE_NOT_AVAILABLE"


def test_freeze_receives_the_algorithm_so_scope_is_enforced_by_the_owner():
    from types import SimpleNamespace

    seen = {}

    def freeze(project_id, model, algorithm):
        seen.update(project_id=project_id, model=model, algorithm=algorithm)
        return "/tmp/scoped.pt"

    frozen = freeze_training_mother_model(
        project_id="p", payload=Payload(model="asset:pt_scoped"),
        asset_algorithm=external([]),
        dependencies=SimpleNamespace(freeze_mother_model=freeze),
    )
    assert frozen == "/tmp/scoped.pt"
    assert seen["model"] == "asset:pt_scoped"
    assert seen["algorithm"]["id"] == "a"


def test_read_api_publishes_the_same_creation_base_as_creation(tmp_path):
    from platform_core.algorithms import save_algorithms
    from platform_core.external_algorithm_platform import ExternalAlgorithmPlatformService

    path = tmp_path / "projects" / "p" / "algorithms.json"
    path.parent.mkdir(parents=True)
    v2_path = tmp_path / "projects" / "p" / "v2.pt"
    v1_path = tmp_path / "projects" / "p" / "v1.pt"
    v2_path.write_bytes(b"v2-model-file")
    v1_path.write_bytes(b"v1-model-file")
    local_versions = [
        {"id": "v2", "version_no": "2", "training_status": "SUCCEEDED",
         "artifact_verified": True, "trainable": True,
         "stored_path": str(v2_path), "model_name": "v2.pt",
         "size_bytes": v2_path.stat().st_size},
        {"id": "v1", "version_no": "1", "training_status": "SUCCEEDED",
         "artifact_verified": True, "trainable": True,
         "stored_path": str(v1_path), "model_name": "v1.pt",
         "size_bytes": v1_path.stat().st_size},
    ]
    save_algorithms(path, [
        {"id": "local", "name": "本地", "source_type": "LOCAL",
         "current_version_id": "v1", "versions": local_versions},
        {"id": "ext", "name": "外部", "source_type": "EXTERNAL_IMPORT",
         "current_version_id": "ev3", "versions": [
             {"id": "ev3", "version_no": "3", "source_type": "EXTERNAL_IMPORT",
              "pretrained_ready": True, "pretrained_sha256": "d" * 64},
             {"id": "ev2", "version_no": "2", "source_type": "EXTERNAL_IMPORT",
              "pretrained_ready": True, "pretrained_sha256": "e" * 64},
         ]},
        {"id": "ext-none", "name": "外部无版本", "source_type": "EXTERNAL_IMPORT",
         "versions": []},
    ])
    service = ExternalAlgorithmPlatformService(
        data_dir=tmp_path, secret_store_factory=lambda: None)

    # A formal rollback leaves the persisted current version authoritative even
    # when a newer trainable version exists.
    local = service.resolve_training_base(project_id="p", algorithm_id="local")
    assert local["creation_base"]["allowed"] is True
    assert local["creation_base"]["version_id"] == "v1"
    assert local["creation_base"]["file_name"] == "v1.pt"
    assert local["creation_base"]["size_bytes"] == v1_path.stat().st_size
    assert "本平台" in local["creation_base"]["source"]

    external = service.resolve_training_base(project_id="p", algorithm_id="ext")
    assert external["creation_base"]["allowed"] is True
    assert external["creation_base"]["version_id"] == "ev3"

    # No synced version: first training is allowed; the freeze enforces the
    # algorithm-scoped PT instead of a generic mother model.
    empty = service.resolve_training_base(project_id="p", algorithm_id="ext-none")
    assert empty["creation_base"]["allowed"] is True
    assert empty["creation_base"]["version_id"] == ""


def test_imported_verified_pt_is_the_formal_base_without_local_training_success(tmp_path):
    from platform_core.algorithms import save_algorithms
    from platform_core.external_algorithm_platform import ExternalAlgorithmPlatformService

    path = tmp_path / "projects" / "p" / "algorithms.json"
    path.parent.mkdir(parents=True)
    save_algorithms(path, [{
        "id": "ext", "name": "新畅联导入", "source_type": "EXTERNAL_IMPORT",
        "current_version_id": "v1", "versions": [{
            "id": "v1", "version_name": "V1", "version_no": "1",
            "source_type": "EXTERNAL_IMPORT",
            "training_status": "IMPORTED", "artifact_verified": False,
            "pretrained_ready": True, "pretrained_security_status": "VERIFIED",
            "pretrained_sha256": "c" * 64, "pretrained_source_weight_id": "weight-1",
            "external_version_id": "ext-v1", "pretrained_framework": "ultralytics",
            "label_schema": [{"code": "fire", "class_id": 0}],
        }],
    }])
    service = ExternalAlgorithmPlatformService(
        data_dir=tmp_path, secret_store_factory=lambda: None)
    resolution = service.resolve_training_base(project_id="p", algorithm_id="ext")
    creation = resolution["creation_base"]
    assert creation["allowed"] is True
    assert creation["version_id"] == "v1"
    assert creation["pretrained_ready"] is True
    assert creation["security_status"] == "VERIFIED"
    assert creation["training_status"] == "IMPORTED"
    assert creation["artifact_verified"] is False

    algorithm = {
        "id": "ext", "source_type": "EXTERNAL_IMPORT",
        "current_version_id": "v1",
        "versions": [{
            "id": "v1", "version_name": "V1", "version_no": "1",
            "source_type": "EXTERNAL_IMPORT",
            "training_status": "IMPORTED", "artifact_verified": False,
            "pretrained_ready": True, "pretrained_security_status": "VERIFIED",
            "pretrained_sha256": "c" * 64, "pretrained_source_weight_id": "weight-1",
        }],
    }
    assert resolve_base_admission(
        asset_algorithm=algorithm, payload=Payload("v1"), reference_version_id="v1",
    ) == "v1"
    assert resolve_base_admission(
        asset_algorithm=algorithm, payload=Payload(), reference_version_id="v1",
    ) == "v1"
    with pytest.raises(HTTPException) as error:
        resolve_base_admission(
            asset_algorithm=algorithm, payload=Payload("v0"), reference_version_id="v1",
        )
    assert code(error) == "TRAINING_BASE_NOT_CURRENT"

    blocked = {
        **algorithm,
        "versions": [{
            **algorithm["versions"][0],
            "pretrained_ready": False, "pretrained_security_status": "PENDING",
        }],
    }
    blocked_resolution = resolve_base_from_versions(blocked["versions"])
    assert blocked_resolution["blocked_reason"] == "NO_TRAINABLE_VERSION"
    with pytest.raises(HTTPException) as error:
        resolve_base_admission(
            asset_algorithm=blocked, payload=Payload("v1"), reference_version_id="v1",
            resolution=blocked_resolution,
        )
    assert code(error) == "TRAINING_EXTERNAL_BASE_UNAVAILABLE"

    conflict = {
        **algorithm,
        "versions": [{
            **algorithm["versions"][0],
            "pretrained_source_conflict": True,
            "external_weights": [
                {"weight_id": "weight-1", "role": "pt", "download_status": "DOWNLOADED"},
                {"weight_id": "weight-2", "role": "pt", "download_status": "DOWNLOADED"},
            ],
        }],
    }
    conflict_resolution = resolve_base_from_versions(conflict["versions"])
    assert conflict_resolution["blocked_reason"] == "NO_TRAINABLE_VERSION"
    with pytest.raises(HTTPException) as error:
        resolve_base_admission(
            asset_algorithm=conflict, payload=Payload("v1"), reference_version_id="v1",
            resolution=conflict_resolution,
        )
    assert code(error) == "TRAINING_EXTERNAL_BASE_UNAVAILABLE"


def test_creation_uses_the_admission_through_the_asset_resolver():
    from types import SimpleNamespace

    dependencies = SimpleNamespace(
        list_algorithms=lambda _project: [local(VERSIONS)],
        current_version_id=lambda _algorithm: "v2",
    )
    algorithm, reference = resolve_algorithm_asset(
        project_id="p", payload=Payload("v2"), dependencies=dependencies,
    )
    assert algorithm["id"] == "a" and reference == "v2"
    with pytest.raises(HTTPException) as error:
        resolve_algorithm_asset(
            project_id="p", payload=Payload("v1"), dependencies=dependencies,
        )
    assert code(error) == "TRAINING_BASE_NOT_CURRENT"


def test_patch_version_rejects_a_stale_expected_identity_snapshot(tmp_path):
    from platform_core.algorithms import save_algorithms
    from platform_core.algorithm_repository import open_algorithm_repository
    from platform_core.errors import PlatformError

    path = tmp_path / "projects" / "p" / "algorithms.json"
    path.parent.mkdir(parents=True)
    save_algorithms(path, [{
        "id": "a", "name": "A", "source_type": "LOCAL",
        "versions": [{"id": "v1", "sha256": "", "size_bytes": 0, "stored_path": "/old.pt"}],
    }])
    repo = open_algorithm_repository(path)
    stale = next(row for row in repo.read_one("a")["versions"] if row["id"] == "v1")
    repo.patch_version("a", "v1", {"sha256": "b" * 64, "size_bytes": 99},
                       now="2026-12-07T00:00:00+00:00")
    with pytest.raises(PlatformError) as conflict:
        repo.patch_version("a", "v1", {"sha256": "a" * 64, "size_bytes": 100},
                           now="2026-12-07T00:00:01+00:00",
                           expected={"sha256": stale.get("sha256"),
                                     "size_bytes": stale.get("size_bytes")})
    assert conflict.value.code == "ALGORITHM_VERSION_CONFLICT"
    current = next(row for row in repo.read_one("a")["versions"] if row["id"] == "v1")
    assert current["sha256"] == "b" * 64
    assert current["size_bytes"] == 99
