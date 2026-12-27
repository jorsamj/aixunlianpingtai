"""Formal combined business regression for one real algorithm version.

The chain exercised here is the production one, with only the parts the user may
simulate (GPU compute, external ChangLian HTTP, object storage backend) replaced:

    formal training task + result
      -> formal training archive Owner (TrainingHandler finalization)
      -> formal algorithm Repository version commit
      -> formal ModelArtifact archive
      -> simulated ChangLian publication
      -> formal Publication Repository persistence
      -> formal ChangLian history sync (twice)
      -> local training origin and advanced label contract preserved
      -> formal conversion HTTP creation
      -> frozen conversion source SHA/size equal to the original training archive

No trained version, publication mapping or conversion job is fabricated by hand:
the one archived version produced by the real training Owner is used end to end.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

import app as api
from platform_core.algorithm_repository import open_algorithm_repository
from platform_core.algorithms import list_algorithms
from platform_core.external_algorithm_platform import (
    PROVIDER_CHANGLIAN,
    ExternalAlgorithmPlatformService,
    ExternalPlatformRepository,
    _stable_external_id,
    sync_external_history,
)
from platform_core.external_algorithm_publish import (
    ExternalAlgorithmPublishService,
    ExternalPublishConfigPayload,
    TargetMapping,
)
from platform_core.model_artifacts import ModelArtifactConfigPayload, ModelArtifactService
from platform_core.secrets import MemorySecretStore, SecretCredentialStore
from platform_core.snapshots import dataset_revision_document, ensure_dataset_revision
from platform_core.storage.source_repository import StorageSourceRepository
from platform_core.task_runtime import ArtifactStore, TaskKind, TaskRecord, TaskRepository
from platform_core.task_runtime.worker import WorkerContext
from platform_core.training_tasks import TrainingHandler

PRODUCT_ID = "product-formal-1"
ANALYSIS_ID = "analysis-formal-day"
REMOTE_VERSION_ID = "av-formal-1"
BEST_BYTES = b"formal-training-best-model-bytes" * 3
LAST_BYTES = b"formal-training-last-model-bytes" * 4


@pytest.fixture
def task_runtime(tmp_path, monkeypatch):
    """Isolated durable task/artifact runtime shared by every formal Owner in one test."""
    repository = TaskRepository(tmp_path / "task_runtime" / "tasks.sqlite3")
    artifacts = ArtifactStore(tmp_path / "task_runtime" / "artifacts")
    monkeypatch.setattr(api, "shared_task_repository", lambda: repository)
    monkeypatch.setattr(api, "shared_task_artifacts", lambda: artifacts)
    return repository, artifacts


def _sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


class _SyncClient:
    """Remote ChangLian master data/history double (external HTTP is simulated)."""

    base_url = "https://changlian.example"
    access_key = "fixture-ak"

    def __init__(self, **_kwargs) -> None:
        pass

    def category_tree(self):
        return {"code": 200, "data": [{"categoryId": "category-root", "categoryName": "园区安全"}]}

    def products(self, **_filters):
        return {"code": 200, "data": [{
            "productId": PRODUCT_ID, "productType": 3, "status": 1,
            "productName": "正式组合回归", "categoryId": "category-root",
        }]}

    def analyses(self, product_id):
        assert product_id == PRODUCT_ID
        return {"code": 200, "data": [{
            "analysisId": ANALYSIS_ID, "analysisName": "白天视觉分析",
            "analysisType": 1, "status": 1,
        }]}

    def analysis_info(self, analysis_id):
        assert analysis_id == ANALYSIS_ID
        return {"code": 200, "data": {
            "analysisId": ANALYSIS_ID, "productId": PRODUCT_ID,
            "analysisName": "白天视觉分析", "analysisType": 1, "status": 1,
        }}

    def compute_platforms(self):
        return {"code": 200, "data": [{
            "computePlatformId": "cp-rk", "computePlatformName": "瑞芯微 RKNN",
        }]}

    def version_list_by_product(self, product_id):
        # The remote product has no version before this platform publishes one.
        assert product_id == PRODUCT_ID
        return {"code": 200, "data": []}

    def weight_list_by_version(self, external_version_id):
        return {"code": 200, "data": []}


class _PublishClient:
    """Remote ChangLian publish API double; only the transport is simulated."""

    base_url = "https://changlian.example"
    access_key = "fixture-ak"
    versions: list[dict] = []
    weights: list[dict] = []

    def __init__(self, **_kwargs) -> None:
        pass

    @classmethod
    def reset(cls) -> None:
        cls.versions = []
        cls.weights = []

    def list_product_versions(self, product_id):
        return {"code": 200, "data": [dict(row) for row in type(self).versions]}

    def list_analysis_versions(self, analysis_id):
        return {"code": 200, "data": [
            dict(row) for row in type(self).versions
            if str(row.get("analysisId") or "") == str(analysis_id)
        ]}

    def create_algorithm_version(self, payload):
        row = {"algoVersionId": REMOTE_VERSION_ID, "versionName": payload["versionName"]}
        if payload.get("versionNo"):
            row["versionNo"] = payload["versionNo"]
        if payload.get("analysisId"):
            row["analysisId"] = payload["analysisId"]
        type(self).versions.append(row)
        return {"code": 200, "data": {"algoVersionId": REMOTE_VERSION_ID}}

    def version_remove(self, algo_version_ids):
        removed = {str(value) for value in algo_version_ids}
        type(self).versions = [row for row in type(self).versions
                               if str(row.get("algoVersionId")) not in removed]
        return {"code": 200, "data": True}

    def list_weights(self, algo_version_id):
        return {"code": 200, "data": [
            dict(row) for row in type(self).weights
            if str(row.get("algoVersionId") or "") == str(algo_version_id)
        ]}

    def list_version_weights(self, algo_version_id):
        return self.list_weights(algo_version_id)

    def create_weight(self, payload):
        weight_id = f"w-{len(type(self).weights) + 1}"
        type(self).weights.append({"weightId": weight_id, **dict(payload)})
        return {"code": 200, "data": {"weightId": weight_id}}

    def edit_weight(self, payload):
        weight_id = str(payload.get("weightId") or "")
        for row in type(self).weights:
            if str(row.get("weightId")) == weight_id:
                row.update({key: value for key, value in dict(payload).items() if key != "weightId"})
                return {"code": 200, "data": 1}
        raise RuntimeError(f"weight not found: {weight_id}")


def _configure_external_platform(data_dir: Path, memory: MemorySecretStore) -> None:
    repository = ExternalPlatformRepository(data_dir)
    repository.save_config({
        "mode": "external",
        "provider": "changlian",
        "base_url": "https://changlian.example",
        "auto_sync_enabled": False,
        "auto_publish_enabled": False,
        "endpoints": {},
    })
    repository.save_cache({
        "provider": "changlian",
        "synced_at": "2026-12-08T00:00:00Z",
        "master_data_digest": "digest-formal",
        "categories": [{"categoryId": "category-root", "categoryName": "园区安全"}],
        "products": [{"productId": PRODUCT_ID, "productName": "正式组合回归"}],
        "analyses_by_product": {PRODUCT_ID: [{
            "analysisId": ANALYSIS_ID, "analysisName": "白天视觉分析",
            "analysisType": 1, "status": 1,
        }]},
        "compute_platforms": [{
            "computePlatformId": "cp-rk", "computePlatformName": "瑞芯微 RKNN",
        }],
    })
    reference = repository.config()["credential_ref"]
    SecretCredentialStore(memory).set(reference, {"access_key_id": "fixture-ak", "access_secret": "fixture-secret"})


def _project_dir(project_id: str) -> Path:
    return api.project_dir(project_id)


def _new_algorithm(client, project_id: str, name: str = "") -> dict:
    response = client.post(
        f"/api/v12/projects/{project_id}/algorithms",
        json={"name": name or f"formal-{uuid.uuid4().hex[:8]}", "algorithm_type": "yolo_ultralytics"},
    )
    assert response.status_code in (200, 201), response.text
    return response.json()["algorithm"]


def _external_algorithm(data_dir: Path, project_id: str, memory: MemorySecretStore) -> dict:
    """Create the ChangLian-bound algorithm through the formal platform sync Owner."""
    service = ExternalAlgorithmPlatformService(
        data_dir=data_dir, secret_store_factory=lambda: memory, client_factory=_SyncClient,
    )
    result = service.sync(project_id=project_id, algorithms_path=api.algorithms_file(project_id))
    assert result["ok"] is True, result
    algorithm_id = _stable_external_id(PROVIDER_CHANGLIAN, PRODUCT_ID)
    algorithm = next(
        row for row in list_algorithms(api.algorithms_file(project_id))
        if str(row.get("id")) == algorithm_id
    )
    return algorithm


def _write_training_fixture(
    *, project_id: str, project: Path, task_id: str, algorithm_id: str,
    snapshot_id: str, label_schema: list[dict], label_contract: dict,
    payload_extra: dict | None = None,
) -> tuple[TaskRecord, dict, dict]:
    """Persist the durable task body, frozen snapshot and simulated compute result."""
    runtime = api.shared_task_artifacts()
    algorithm_id = str(algorithm_id)
    payload = {
        "schema_version": 3,
        "framework": "ultralytics",
        "target": "local",
        "algorithm_asset_id": algorithm_id,
        "external_analysis_id": ANALYSIS_ID,
        "epochs": 30,
        "reference_version_id": "",
        "device": "cuda:0",
        "label_contract": label_contract,
        **(payload_extra or {}),
    }
    runtime.atomic_write_json(task_id, "payload.json", payload)
    snapshot = ensure_dataset_revision({
        "schema_version": 3,
        "snapshot_id": snapshot_id,
        "counts": {"train": 80, "validation": 10, "test": 10, "total": 100},
        "actual_ratios": {"train": 80.0, "validation": 10.0, "test": 10.0},
        "requested": {"test_source": "explicit"},
        "test_seed": 7,
        "validation_seed": 11,
        "label_schema": label_schema,
        "test_image_ids": [],
        "images": [],
    })
    revision = dataset_revision_document(snapshot)
    runtime.atomic_write_json(task_id, "snapshot.json", snapshot)
    runtime.atomic_write_json(task_id, "dataset-revision.json", revision)
    bundle = runtime.artifact_path(task_id, "work/bundle")
    (bundle / "dataset").mkdir(parents=True)
    (bundle / "dataset" / "data.yaml").write_text(
        "path: .\ntrain: images/train\nval: images/validation\n"
        "names: {0: FireClass, 1: SmokeClass}\n",
        encoding="utf-8",
    )
    runtime.atomic_write_json(task_id, "work/bundle/snapshot.json", snapshot)
    runtime.atomic_write_json(task_id, "work/bundle/dataset-revision.json", revision)
    bundle_snapshot = runtime.artifact_path(task_id, "work/bundle/snapshot.json")
    bundle_revision = runtime.artifact_path(task_id, "work/bundle/dataset-revision.json")
    runtime.atomic_write_json(task_id, "work/bundle/manifest.json", {
        "schema_version": 3,
        "snapshot_id": snapshot["snapshot_id"],
        "dataset_revision_schema_version": snapshot["dataset_revision_schema_version"],
        "canonical_annotation_schema_version": snapshot["canonical_annotation_schema_version"],
        "dataset_revision_id": snapshot["dataset_revision_id"],
        "snapshot_ref": "snapshot.json",
        "snapshot_sha256": hashlib.sha256(bundle_snapshot.read_bytes()).hexdigest(),
        "dataset_revision_ref": "dataset-revision.json",
        "dataset_revision_sha256": hashlib.sha256(bundle_revision.read_bytes()).hexdigest(),
        "data_yaml_ref": "dataset/data.yaml",
        "splits": {"train": [], "validation": [], "test": []},
    })
    models = project / "models"
    models.mkdir(parents=True, exist_ok=True)
    best = models / f"train_{task_id}_best.pt"
    last = models / f"train_{task_id}_last.pt"
    best.write_bytes(BEST_BYTES)
    last.write_bytes(LAST_BYTES)
    job = {
        "id": task_id,
        "task_id": task_id,
        "status": "done",
        "message": "模拟训练完成，产物已校验",
        "artifact_verified": True,
        "verified_models": [str(best), str(last)],
        "best_path": str(best),
        "last_path": str(last),
        "snapshot_id": snapshot["snapshot_id"],
        "dataset_revision_id": snapshot["dataset_revision_id"],
        "asset_algorithm_id": algorithm_id,
        "base_version_id": None,
        "base_version_name": None,
        "base_selection_reason": "mother_model",
        "requested_device": "cuda:0",
        "assigned_device": "cuda:0",
        "actual_device": "cuda:0",
        "device_validation": {"ok": True},
        "actual_train_params": {"epochs": 30, "imgsz": 640},
        "current_epoch": 30,
        "total_epochs": 30,
        "progress_percent": 100,
        "training_outcome": "completed",
        "completion_reason": "training_completed",
        "finished_at": "2026-12-08T10:00:00+00:00",
        "training_report": {
            "metrics": {"metrics/mAP50(B)": 0.81},
            "test_result": {"status": "not_requested", "metrics": {}},
        },
    }
    api.write_json(project / "jobs" / task_id / "job.json", job)
    task = TaskRecord.new(
        task_id, project_id, TaskKind.TRAINING, "payload.json", f"training:{task_id}",
        required_capabilities=("training.ultralytics",),
    )
    repository = api.shared_task_repository()
    repository.create(task)
    return task, payload, job


def _archive_training_result(*, project_id: str, project: Path, task_id: str, algorithm_id: str,
                             snapshot_id: str, label_schema: list[dict], label_contract: dict,
                             payload_extra: dict | None = None) -> dict:
    """Run the formal training archive/finalization Owner for a simulated compute result."""
    _write_training_fixture(
        project_id=project_id, project=project, task_id=task_id, algorithm_id=algorithm_id,
        snapshot_id=snapshot_id, label_schema=label_schema, label_contract=label_contract,
        payload_extra=payload_extra,
    )
    repository = api.shared_task_repository()
    lease = repository.claim_next(
        f"formal-fixture-{uuid.uuid4().hex[:6]}", [TaskKind.TRAINING], {"training.ultralytics"},
    )
    assert lease is not None and lease.task.task_id == task_id
    context = WorkerContext(lease.task, lease, repository, api.shared_task_artifacts())
    status, result_ref = TrainingHandler(Path(api.DATA_DIR)).recover(context)
    context.finish(status, result_ref)
    algorithm = _algorithm(project_id, algorithm_id)
    return next(
        dict(row) for row in algorithm["versions"] if str(row.get("task_id")) == task_id
    )


def _algorithm(project_id: str, algorithm_id: str) -> dict:
    return next(
        dict(row) for row in list_algorithms(api.algorithms_file(project_id))
        if str(row.get("id")) == str(algorithm_id)
    )


def _repository(project_id: str):
    return open_algorithm_repository(api.algorithms_file(project_id))


def _label_contract(algorithm_id: str) -> dict:
    return {
        "schema_version": 1,
        "algorithm_id": algorithm_id,
        "effective_label_codes": ["fire", "smoke"],
        "effective_label_schema": [
            {"code": "fire", "class_id": 0, "canonical_project_class_id": 0, "output_name": "FireClass"},
            {"code": "smoke", "class_id": 1, "canonical_project_class_id": 1, "output_name": "SmokeClass"},
        ],
        "base_training_mode": "mother_model_init",
        "strict_resume": False,
        "optimizer_state_resumed": False,
    }


ADVANCED_LABEL_SCHEMA = [
    {"code": "fire", "class_id": 0, "output_name": "FireClass"},
    {"code": "smoke", "class_id": 1, "output_name": "SmokeClass"},
]


def _model_artifact_service() -> ModelArtifactService:
    return ModelArtifactService(
        data_dir=Path(api.DATA_DIR),
        project_dir=api.project_dir,
        algorithms_file=api.algorithms_file,
        storage_sources_factory=api.storage_source_repository,
        storage_credentials_factory=api.storage_credentials,
    )


def _publish_service(memory: MemorySecretStore) -> ExternalAlgorithmPublishService:
    sources = StorageSourceRepository(
        Path(api.DATA_DIR) / "storage" / "storage_sources.sqlite3"
    )
    return ExternalAlgorithmPublishService(
        data_dir=Path(api.DATA_DIR),
        project_dir=api.project_dir,
        algorithms_file=api.algorithms_file,
        external_secret_store_factory=lambda: memory,
        storage_sources_factory=lambda: sources,
        storage_credentials_factory=lambda: SecretCredentialStore(memory),
        client_factory=_PublishClient,
        artifact_url_probe=lambda _url: None,
    )


def _capture_artifact_storage() -> dict:
    artifacts_service = _model_artifact_service()
    previous_source = api.storage_source_repository().get("default_local")
    return {
        "artifact_config": dict(artifacts_service.repository.config()),
        "source_config": dict(previous_source.config) if previous_source else None,
        "publish_config": dict(_publish_service(MemorySecretStore()).repository.config()),
    }


def _configure_artifact_storage(memory: MemorySecretStore) -> None:
    """Point the canonical artifact archive at the platform local storage source."""
    service = _model_artifact_service()
    service.save_config(ModelArtifactConfigPayload(
        storage_source_id="default_local", root_prefix="formal-regression",
        auto_upload_enabled=True,
    ))
    publish = _publish_service(memory)
    publish.save_config(ExternalPublishConfigPayload(
        storage_source_id="default_local",
        public_base_url="https://platform.example",
        target_mappings={"original": TargetMapping(compute_platform_id="cp-rk", chip_code="")},
    ))


def _restore_artifact_storage(previous: dict) -> None:
    try:
        _model_artifact_service().save_config(ModelArtifactConfigPayload(
            storage_source_id=str(previous["artifact_config"].get("storage_source_id") or ""),
            root_prefix=str(previous["artifact_config"].get("root_prefix") or "changlian-ai/artifacts"),
            auto_upload_enabled=True,
        ))
    except Exception:
        pass
    if previous.get("source_config") is not None:
        try:
            api.storage_source_repository().update(
                "default_local", {"config": dict(previous["source_config"])},
            )
        except Exception:
            pass
    try:
        publish = _publish_service(MemorySecretStore())
        publish.save_config(ExternalPublishConfigPayload(
            target_mappings={
                key: TargetMapping(**value)
                for key, value in (previous["publish_config"].get("target_mappings") or {}).items()
            },
        ))
    except Exception:
        pass


def _capture_platform_config() -> dict:
    repository = ExternalPlatformRepository(Path(api.DATA_DIR))
    return {"config": dict(repository.config()), "cache": dict(repository.cache())}


def _restore_platform_config(previous: dict) -> None:
    try:
        repository = ExternalPlatformRepository(Path(api.DATA_DIR))
        repository.save_config(dict(previous["config"]))
        repository.save_cache(dict(previous["cache"]))
    except Exception:
        pass


def test_formal_combined_business_regression(client, monkeypatch, task_runtime):
    """One real version through training archive, publication, sync and conversion."""
    memory = MemorySecretStore()
    previous_storage = _capture_artifact_storage()
    previous_platform = _capture_platform_config()
    # This chain archives and publishes through their explicit Owners below.
    # Training completion can also wake the shared background worker, whose
    # automatic archive pass acquires the same version fence as conversion.
    # Keep both background actions out of the sequential fixture.
    monkeypatch.setattr(ModelArtifactService, "run_auto_upload_once", lambda self: None)
    monkeypatch.setattr(
        ExternalAlgorithmPublishService, "auto_publish_ready", lambda self: False,
    )
    # The shared session data directory may host another isolated test's durable
    # task. That production guard protects live training/conversion tasks; it is
    # not the contract under test here, so only this fixture's storage config
    # change skips it.
    monkeypatch.setattr(
        ModelArtifactService, "_assert_artifact_storage_mutation_idle", lambda self: None,
    )
    _PublishClient.reset()
    try:
        project = client.post("/api/projects", json={
            "name": f"formal-combined-{uuid.uuid4().hex[:8]}",
            "labels": [
                {"code": "fire", "display_name": "明火"},
                {"code": "smoke", "display_name": "烟雾"},
            ],
        }).json()
        project_id = project["id"]
        project_dir = _project_dir(project_id)
        _configure_external_platform(Path(api.DATA_DIR), memory)

        algorithm = _external_algorithm(Path(api.DATA_DIR), project_id, memory)
        algorithm_id = str(algorithm["id"])
        _configure_artifact_storage(memory)

        task_id = f"formal-chain-{uuid.uuid4().hex[:8]}"
        snapshot_id = f"snapshot-{uuid.uuid4().hex[:8]}"
        version = _archive_training_result(
            project_id=project_id, project=project_dir, task_id=task_id,
            algorithm_id=algorithm_id, snapshot_id=snapshot_id,
            label_schema=ADVANCED_LABEL_SCHEMA,
            label_contract=_label_contract(algorithm_id),
        )
        version_id = str(version["id"])

        # --- formal training archive evidence ---------------------------------
        evidence = version["model_origin_evidence"]
        assert evidence["source"] == "formal_training_archive"
        assert evidence["task_id"] == task_id
        assert evidence["snapshot_id"] == snapshot_id
        archived_best = Path(str(version["stored_path"]))
        assert archived_best.is_file()
        archived_sha = hashlib.sha256(archived_best.read_bytes()).hexdigest()
        archived_size = archived_best.stat().st_size
        assert evidence["artifact_sha256"] == archived_sha
        assert evidence["artifact_size_bytes"] == archived_size
        best_ref = next(row["ref"] for row in version["verified_models"]
                        if str(row["ref"]).endswith("best.pt"))
        last_ref = next(row["ref"] for row in version["verified_models"]
                        if str(row["ref"]).endswith("last.pt"))
        best_row = next(row for row in version["verified_models"] if row["ref"] == best_ref)
        last_row = next(row for row in version["verified_models"] if row["ref"] == last_ref)
        assert best_row["sha256"] == archived_sha
        assert last_row["sha256"] != best_row["sha256"]
        assert version["model_origin"] == "local_training"

        # --- formal ModelArtifact archive -------------------------------------
        artifacts_service = _model_artifact_service()
        ingest = artifacts_service.ingest_version(
            project_id, algorithm, version,
        )
        assert ingest["discovered"] >= 1
        original_rows = [
            row for row in artifacts_service.repository.list(
                project_id=project_id, algorithm_id=algorithm_id, version_id=version_id,
                status="", limit=100, offset=0,
            )
            if str(row.get("sha256")) == archived_sha
        ]
        assert original_rows, "canonical ModelArtifact archive must hold the selected original"
        original_artifact = original_rows[0]
        assert int(original_artifact["size_bytes"]) == archived_size
        assert str(original_artifact["storage_status"]).upper() == "UPLOADED"
        assert str(original_artifact["public_url"]).startswith("https://platform.example/")

        # --- simulated ChangLian publication ----------------------------------
        publish = _publish_service(memory)
        published = publish.publish(
            project_id=project_id, algorithm_id=algorithm_id, version_id=version_id,
        )
        publication = published["publication"]
        assert publication["status"] == "PUBLISHED"
        assert publication["external_algo_version_id"] == REMOTE_VERSION_ID
        assert publication["external_product_id"] == PRODUCT_ID
        assert publication["external_analysis_id"] == ANALYSIS_ID
        stored_publication = publish.repository.publication(project_id, algorithm_id, version_id)
        assert stored_publication["status"] == "PUBLISHED"

        # --- formal ChangLian history sync (and a repeated pass) --------------
        remote_snapshot = {
            "versions": {PRODUCT_ID: [{
                "algoVersionId": REMOTE_VERSION_ID, "versionName": "formal-remote-v1",
                "versionNo": "formal-remote-v1", "analysisId": ANALYSIS_ID,
            }]},
            "weights": {REMOTE_VERSION_ID: [{
                "weightId": "w-original-1", "algoVersionId": REMOTE_VERSION_ID,
                "computePlatformId": "cp-rk", "chipCode": "PYTORCH",
                "fileName": "best.pt", "filePath": "https://platform.example/a/best.pt",
            }]},
        }
        for index in (1, 2):
            counts = sync_external_history(
                algorithms_path=api.algorithms_file(project_id), client=object(),
                products=[{"productId": PRODUCT_ID}], data_dir=Path(api.DATA_DIR),
                project_id=project_id, provider=PROVIDER_CHANGLIAN,
                remote_snapshot=remote_snapshot,
                synced_at=f"2026-12-08T0{index}:00:00+00:00",
            )
            assert counts["history_errors"] == 0
            synced_version = next(
                row for row in list_algorithms(api.algorithms_file(project_id))[0]["versions"]
                if str(row.get("id")) == version_id
            )
            assert synced_version["model_origin"] == "local_training"
            assert synced_version["model_origin_evidence"] == evidence
            assert synced_version["task_id"] == task_id
            assert synced_version["snapshot_id"] == snapshot_id
            assert synced_version["label_schema"] == version["label_schema"]
            assert synced_version["label_codes"] == ["fire", "smoke"]
            assert synced_version["label_contract"]["effective_label_schema"][0]["output_name"] == "FireClass"
            assert synced_version["external_version_id"] == REMOTE_VERSION_ID

        sources = client.get(f"/api/v39/projects/{project_id}/deploy/source-models")
        assert sources.status_code == 200, sources.text
        item = next(row for row in sources.json()["items"] if row["id"] == f"version::{algorithm_id}::{version_id}")
        assert item["model_source_label"] == "本平台训练"
        assert item["publication_status"] == "已发布"
        assert item["publication_status_code"] == "PUBLISHED"
        assert item["artifact_status"] == "已验证"

        # --- formal conversion HTTP creation ----------------------------------
        request_id = f"formal-conversion-{uuid.uuid4().hex[:8]}"
        response = client.post(f"/api/v39/projects/{project_id}/deploy/jobs", json={
            "source_id": f"version::{algorithm_id}::{version_id}",
            "target": "onnx",
            "resource_id": "builtin_ultralytics",
            "params": {"opset": 12},
            "request_id": request_id,
        })
        assert response.status_code == 200, response.text
        job = response.json()["job"]
        job_dir = api.deploy_root(project_id) / "jobs" / str(job["id"])
        frozen_source = Path(str(job["source_path"]))
        assert frozen_source.is_file()
        frozen_bytes = frozen_source.read_bytes()
        # Frozen conversion source equals the original training archive bytes.
        assert hashlib.sha256(frozen_bytes).hexdigest() == archived_sha
        assert len(frozen_bytes) == archived_size
        assert job["source_trace"]["sha256"] == archived_sha
        # The alternative archived output must never be used as this source.
        assert job["source_trace"]["sha256"] != last_row["sha256"]
        # Frozen advanced label contract travels with the conversion evidence:
        # model output names stay separate from canonical project codes.
        assert job["source_trace"]["label_codes"] == ["FireClass", "SmokeClass"]
        assert job["source_trace"]["label_binding"]["status"] == "verified"
        assert job["source_trace"]["label_binding"]["class_ids"] == [0, 1]
        assert [row["code"] for row in job["source_trace"]["label_schema"]] == ["fire", "smoke"]
        assert job["source_trace"]["label_schema"][0]["output_name"] == "FireClass"
        stored_job = json.loads((job_dir / "job.json").read_text(encoding="utf-8"))
        assert stored_job["source_trace"]["sha256"] == archived_sha
        assert Path(stored_job["source_path"]).read_bytes() == frozen_bytes
    finally:
        _restore_artifact_storage(previous_storage)
        _restore_platform_config(previous_platform)


# ---------------------------------------------------------------------------
# Historical repair evidence on the real archived version
# ---------------------------------------------------------------------------
def _new_local_archive(client) -> SimpleNamespace:
    """Create one project/algorithm with a real archived training version."""
    project = client.post("/api/projects", json={
        "name": f"formal-history-{uuid.uuid4().hex[:8]}",
        "labels": [{"code": "fire", "display_name": "明火"}, {"code": "smoke", "display_name": "烟雾"}],
    }).json()
    project_id = project["id"]
    algorithm = _new_algorithm(client, project_id)
    algorithm_id = str(algorithm["id"])
    task_id = f"formal-history-{uuid.uuid4().hex[:8]}"
    snapshot_id = f"snapshot-{uuid.uuid4().hex[:8]}"
    version = _archive_training_result(
        project_id=project_id, project=_project_dir(project_id), task_id=task_id,
        algorithm_id=algorithm_id, snapshot_id=snapshot_id,
        label_schema=ADVANCED_LABEL_SCHEMA,
        label_contract=_label_contract(algorithm_id),
    )
    return SimpleNamespace(
        project_id=project_id, algorithm_id=algorithm_id, task_id=task_id,
        snapshot_id=snapshot_id, version=version,
    )


def _selected_archive_rows(version: dict) -> tuple[dict, dict]:
    best = next(row for row in version["verified_models"] if str(row["ref"]).endswith("best.pt"))
    last = next(row for row in version["verified_models"] if str(row["ref"]).endswith("last.pt"))
    return best, last


def _strip_result_migration_fields(task_id: str) -> dict:
    """Make the durable training result look like the pre-migration archive."""
    artifacts = api.shared_task_artifacts()
    result = artifacts.read_json(task_id, "result.json", default={})
    stripped = {
        key: value for key, value in result.items()
        if key not in {"model_origin_evidence", "version_id"}
    }
    artifacts.atomic_write_json(task_id, "result.json", stripped)
    return result


def _restore_result(task_id: str, result: dict) -> None:
    api.shared_task_artifacts().atomic_write_json(task_id, "result.json", result)


def test_historical_origin_repair_uses_the_real_archived_artifact(client, monkeypatch, task_runtime):
    """A true pre-migration version is repaired from its real archive, then converts."""
    context = _new_local_archive(client)
    version = context.version
    best, last = _selected_archive_rows(version)
    archived_best = Path(str(version["stored_path"]))
    archived_sha = hashlib.sha256(archived_best.read_bytes()).hexdigest()
    assert best["sha256"] == archived_sha != last["sha256"]
    assert best["sha256"] != last["sha256"]

    # Simulate a genuinely old version: the durable result has no migration
    # fields (no model_origin_evidence, no version_id) and the version carries no
    # origin evidence/digest. The old system's formal facts (verified_models,
    # best_model_ref/last_model_ref, Snapshot, training_lineage and the canonical
    # ModelArtifact row) stay intact.
    artifacts_service = _model_artifact_service()
    discovered = artifacts_service.discover_version_artifacts(
        context.project_id, _algorithm(context.project_id, context.algorithm_id), version,
    )
    archived_row = next(item for item in discovered if str(item.get("sha256")) == archived_sha)
    artifacts_service.repository.upsert(archived_row)
    canonical = [
        row for row in artifacts_service.repository.list(
            project_id=context.project_id, algorithm_id=context.algorithm_id,
            version_id=str(version["id"]), status="", limit=50, offset=0,
        ) if str(row.get("sha256")) == archived_sha
    ]
    assert canonical, "the old system's ModelArtifact evidence must survive"
    original_result = _strip_result_migration_fields(context.task_id)
    stored_result = api.shared_task_artifacts().read_json(context.task_id, "result.json", default={})
    # Precondition: the new archive really had written those fields, and the
    # simulated old result no longer has them.
    assert "model_origin_evidence" in original_result
    assert "model_origin_evidence" not in stored_result
    assert not stored_result.get("version_id")
    assert stored_result["best_model_ref"] == best["ref"]
    assert stored_result["last_model_ref"] == last["ref"]
    assert stored_result["verified_models"]
    # The version's own archive rows are reordered so a repair that trusts the
    # first version row (or the version's own SHA claim) would pick last.pt.
    reordered = [last, best]
    _repository(context.project_id).patch_version(
        context.algorithm_id, str(version["id"]),
        {"model_origin": "external_import", "model_origin_evidence": None,
         "model_sha256": "", "model_size_bytes": 0, "verified_models": reordered},
        now="2026-12-08T00:00:00+00:00",
    )
    stored = _algorithm(context.project_id, context.algorithm_id)["versions"][0]
    assert stored["model_origin"] == "external_import"
    assert not stored.get("model_origin_evidence")
    assert not stored.get("model_sha256")
    assert stored["verified_models"][0]["ref"] == last["ref"]
    assert stored["snapshot_id"] == context.snapshot_id

    audit = client.get(
        f"/api/v63/projects/{context.project_id}/algorithms/{context.algorithm_id}/model-origin-audit"
    )
    assert audit.status_code == 200, audit.text
    item = next(row for row in audit.json()["items"] if row["version_id"] == str(version["id"]))
    assert item["classification"] == "repairable"
    # The repaired identity comes from the formal training result and the
    # selected original artifact, not from the version's first declared row.
    assert item["evidence"]["task"]["artifact_sha256"] == archived_sha
    assert item["evidence"]["task"]["artifact_sha256"] != last["sha256"]
    assert item["evidence"]["task"].get("artifact_ref") == best["ref"]

    _PublishClient.reset()
    assert _PublishClient.versions == []
    repaired = client.post(
        f"/api/v63/projects/{context.project_id}/algorithms/{context.algorithm_id}"
        "/model-origin-audit/repair",
        params={"limit": 50},
    )
    assert repaired.status_code == 200, repaired.text
    assert repaired.json()["repaired_count"] == 1
    fixed = _algorithm(context.project_id, context.algorithm_id)["versions"][0]
    assert fixed["model_origin"] == "local_training"
    assert fixed["model_origin_evidence"]["artifact_sha256"] == archived_sha
    assert fixed["model_origin_evidence"]["artifact_size_bytes"] == archived_best.stat().st_size
    assert fixed["model_origin_evidence"]["task_id"] == context.task_id
    assert fixed["model_origin_evidence"]["snapshot_id"] == context.snapshot_id
    assert fixed["model_origin_evidence"]["source"] == "formal_training_archive"

    # Repeated repair is idempotent and never rewrites the repaired evidence.
    before = json.dumps(fixed, ensure_ascii=False, sort_keys=True)
    repeated = client.post(
        f"/api/v63/projects/{context.project_id}/algorithms/{context.algorithm_id}"
        "/model-origin-audit/repair",
        params={"limit": 50},
    )
    assert repeated.status_code == 200, repeated.text
    assert repeated.json()["repaired_count"] == 0
    assert json.dumps(
        _algorithm(context.project_id, context.algorithm_id)["versions"][0],
        ensure_ascii=False, sort_keys=True,
    ) == before

    # The repaired version is usable through the formal conversion entry point.
    response = client.post(f"/api/v39/projects/{context.project_id}/deploy/jobs", json={
        "source_id": f"version::{context.algorithm_id}::{version['id']}",
        "target": "onnx",
        "resource_id": "builtin_ultralytics",
        "params": {"opset": 12},
        "request_id": f"formal-history-conversion-{uuid.uuid4().hex[:8]}",
    })
    assert response.status_code == 200, response.text
    job = response.json()["job"]
    assert job["source_trace"]["sha256"] == archived_sha
    assert Path(str(job["source_path"])).read_bytes() == archived_best.read_bytes()
    _restore_result(context.task_id, original_result)


def _polluted_legacy_context(client) -> SimpleNamespace:
    context = _new_local_archive(client)
    best, last = _selected_archive_rows(context.version)
    _strip_result_migration_fields(context.task_id)
    _repository(context.project_id).patch_version(
        context.algorithm_id, str(context.version["id"]),
        {"model_origin": "external_import", "model_origin_evidence": None,
         "model_sha256": "", "model_size_bytes": 0},
        now="2026-12-08T00:00:00+00:00",
    )
    return context


def _audit_item(client, context) -> dict:
    audit = client.get(
        f"/api/v63/projects/{context.project_id}/algorithms/{context.algorithm_id}/model-origin-audit"
    )
    assert audit.status_code == 200, audit.text
    return next(row for row in audit.json()["items"] if row["version_id"] == str(context.version["id"]))


def test_legacy_repair_refuses_when_the_formal_result_has_no_archive_rows(client, task_runtime):
    context = _polluted_legacy_context(client)
    artifacts = api.shared_task_artifacts()
    result = artifacts.read_json(context.task_id, "result.json", default={})
    without_models = {key: value for key, value in result.items() if key != "verified_models"}
    artifacts.atomic_write_json(context.task_id, "result.json", without_models)
    try:
        item = _audit_item(client, context)
        assert item["classification"] == "insufficient"
        repaired = _repair(client, context)
        assert repaired["repaired_count"] == 0
        assert _algorithm(context.project_id, context.algorithm_id)["versions"][0]["model_origin"] \
            == "external_import"
    finally:
        artifacts.atomic_write_json(context.task_id, "result.json", result)


def test_legacy_repair_refuses_when_the_formal_result_conflicts_with_the_selected_artifact(
    client, task_runtime,
):
    context = _polluted_legacy_context(client)
    artifacts = api.shared_task_artifacts()
    result = artifacts.read_json(context.task_id, "result.json", default={})
    best_ref = result["best_model_ref"]
    tampered = json.loads(json.dumps(result))
    for row in tampered["verified_models"]:
        if row["ref"] == best_ref:
            row["sha256"] = "f" * 64
    artifacts.atomic_write_json(context.task_id, "result.json", tampered)
    try:
        item = _audit_item(client, context)
        assert item["classification"] == "conflict"
        repaired = _repair(client, context)
        assert repaired["repaired_count"] == 0
        assert _algorithm(context.project_id, context.algorithm_id)["versions"][0]["model_origin"] \
            == "external_import"
    finally:
        artifacts.atomic_write_json(context.task_id, "result.json", result)


# ---------------------------------------------------------------------------
# Minimum formal negative cases
# ---------------------------------------------------------------------------
def _conversion_request(context, request_id: str) -> dict:
    return {
        "source_id": f"version::{context.algorithm_id}::{context.version['id']}",
        "target": "onnx",
        "resource_id": "builtin_ultralytics",
        "params": {"opset": 12},
        "request_id": request_id,
    }


def test_same_size_different_local_pt_is_rejected(client, task_runtime):
    context = _new_local_archive(client)
    archived = Path(str(context.version["stored_path"]))
    original = archived.read_bytes()
    archived.write_bytes(b"X" * len(original))
    try:
        response = client.post(
            f"/api/v39/projects/{context.project_id}/deploy/jobs",
            json=_conversion_request(context, f"negative-same-size-{uuid.uuid4().hex[:8]}"),
        )
        assert response.status_code == 409, response.text
        assert "MODEL_LOCAL_SHA256_CHANGED" in str(response.json()["detail"])
    finally:
        archived.write_bytes(original)


def test_external_pt_cannot_bypass_formal_security_qualification(client, task_runtime):
    project = client.post("/api/projects", json={"name": f"negative-external-{uuid.uuid4().hex[:8]}"}).json()
    project_id = project["id"]
    algorithm = _new_algorithm(client, project_id)
    algorithm_id = str(algorithm["id"])
    project_dir = _project_dir(project_id)
    checkpoint = project_dir / "external-best.pt"
    checkpoint.write_bytes(b"external-weights-without-security")
    digest = hashlib.sha256(checkpoint.read_bytes()).hexdigest()
    version = {
        "id": "external-v1", "version_name": "external-v1", "version_no": "external-v1",
        "model_origin": "external_import", "pretrained_eligible": True,
        "pretrained_ready": True, "pretrained_model_path": str(checkpoint),
        "pretrained_sha256": digest, "pretrained_size_bytes": checkpoint.stat().st_size,
        "model_name": checkpoint.name,
    }
    _repository(project_id).attach_version(algorithm_id, version, make_current=True)
    listed = client.get(f"/api/v39/projects/{project_id}/deploy/source-models").json()
    blocked = next(row for row in listed["blocked"]
                   if row["id"] == f"version::{algorithm_id}::external-v1")
    assert blocked["blocked_code"] == "EXTERNAL_PT_SECURITY_UNVERIFIED"
    assert blocked["model_source_label"] == "新畅联导入"
    response = client.post(f"/api/v39/projects/{project_id}/deploy/jobs", json={
        "source_id": f"version::{algorithm_id}::external-v1", "target": "onnx",
        "resource_id": "builtin_ultralytics", "params": {"opset": 12},
        "request_id": f"negative-external-{uuid.uuid4().hex[:8]}",
    })
    assert response.status_code == 409, response.text
    assert "EXTERNAL_PT_SECURITY_UNVERIFIED" in str(response.json()["detail"])


def test_unknown_origin_cannot_claim_trusted_local_source(client, task_runtime):
    project = client.post("/api/projects", json={"name": f"negative-unknown-{uuid.uuid4().hex[:8]}"}).json()
    project_id = project["id"]
    algorithm = _new_algorithm(client, project_id)
    algorithm_id = str(algorithm["id"])
    project_dir = _project_dir(project_id)
    model = project_dir / "unknown-origin.pt"
    model.write_bytes(b"unproven-local-looking-model")
    _repository(project_id).attach_version(algorithm_id, {
        "id": "unknown-v1", "version_name": "unknown-v1", "version_no": "unknown-v1",
        "model_origin": "local_training", "stored_path": str(model),
        "model_name": model.name, "artifact_verified": True,
    }, make_current=True)

    listed = client.get(f"/api/v39/projects/{project_id}/deploy/source-models").json()
    blocked = next(row for row in listed["blocked"]
                   if row["id"] == f"version::{algorithm_id}::unknown-v1")
    assert blocked["blocked_code"] == "MODEL_SOURCE_EVIDENCE_MISSING"
    assert blocked["model_source_label"] == "来源待核实"
    response = client.post(f"/api/v39/projects/{project_id}/deploy/jobs", json={
        "source_id": f"version::{algorithm_id}::unknown-v1", "target": "onnx",
        "resource_id": "builtin_ultralytics", "params": {"opset": 12},
        "request_id": f"negative-unknown-{uuid.uuid4().hex[:8]}",
    })
    assert response.status_code == 409, response.text
    assert "MODEL_SOURCE_EVIDENCE_MISSING" in str(response.json()["detail"])


def _legacy_row_fixture(client, *, with_formal_binding: bool) -> SimpleNamespace:
    project = client.post("/api/projects", json={"name": f"negative-legacy-{uuid.uuid4().hex[:8]}"}).json()
    project_id = project["id"]
    algorithm = _new_algorithm(client, project_id)
    algorithm_id = str(algorithm["id"])
    project_dir = _project_dir(project_id)
    model = project_dir / "legacy-best.pt"
    model.write_bytes(b"historical-legacy-local-model")
    digest = hashlib.sha256(model.read_bytes()).hexdigest()
    version = {
        "id": "legacy-v1", "version_name": "legacy-v1", "version_no": "legacy-v1",
        "stored_path": str(model), "model_name": model.name,
    }
    if with_formal_binding:
        # The old system still recorded its formal archive facts, only without
        # the newer origin fields or archive digest.
        version.update({
            "task_id": "legacy-task", "job_id": "legacy-task",
            "snapshot_id": "legacy-snapshot", "artifact_verified": True,
            "training_status": "SUCCEEDED",
            "training_lineage": {"task_id": "legacy-task", "snapshot_id": "legacy-snapshot"},
            "verified_models": [{
                "ref": "outputs/00_best.pt", "sha256": digest, "size_bytes": model.stat().st_size,
            }],
        })
    _repository(project_id).attach_version(algorithm_id, version, make_current=True)
    return SimpleNamespace(
        project_id=project_id, algorithm_id=algorithm_id, model=model,
        version=_algorithm(project_id, algorithm_id)["versions"][0],
    )


def _legacy_conversion_request(context, request_id: str) -> dict:
    return {
        "source_id": f"version::{context.algorithm_id}::{context.version['id']}",
        "target": "onnx", "resource_id": "builtin_ultralytics",
        "params": {"opset": 12}, "request_id": request_id,
    }


def test_legal_legacy_archive_row_stays_convertible_in_catalog_and_create(client, task_runtime):
    """A pre-migration row with intact formal archive facts keeps the compatibility path."""
    context = _legacy_row_fixture(client, with_formal_binding=True)
    listed = client.get(f"/api/v39/projects/{context.project_id}/deploy/source-models")
    assert listed.status_code == 200, listed.text
    item = next(row for row in listed.json()["items"]
                if row["id"] == f"version::{context.algorithm_id}::legacy-v1")
    assert item["model_source_label"] == "来源待核实"
    response = client.post(
        f"/api/v39/projects/{context.project_id}/deploy/jobs",
        json=_legacy_conversion_request(context, f"legacy-qualified-{uuid.uuid4().hex[:8]}"),
    )
    assert response.status_code == 200, response.text
    job = response.json()["job"]
    assert Path(str(job["source_path"])).read_bytes() == context.model.read_bytes()
    # The compatibility path never becomes a verified local provenance.
    assert _algorithm(context.project_id, context.algorithm_id)["versions"][0] \
        .get("model_origin_evidence") in (None, {})


def test_file_only_row_cannot_buy_the_legacy_compatibility_branch(client, task_runtime):
    """A file without formal archive facts is blocked identically in catalog and create."""
    context = _legacy_row_fixture(client, with_formal_binding=False)
    listed = client.get(f"/api/v39/projects/{context.project_id}/deploy/source-models")
    assert listed.status_code == 200, listed.text
    blocked = next(row for row in listed.json()["blocked"]
                   if row["id"] == f"version::{context.algorithm_id}::legacy-v1")
    assert blocked["blocked_code"] == "MODEL_SOURCE_EVIDENCE_MISSING"
    response = client.post(
        f"/api/v39/projects/{context.project_id}/deploy/jobs",
        json=_legacy_conversion_request(context, f"legacy-unproven-{uuid.uuid4().hex[:8]}"),
    )
    assert response.status_code == 409, response.text
    assert "MODEL_SOURCE_EVIDENCE_MISSING" in str(response.json()["detail"])
    # No conversion job may be created for an unproven source.
    jobs_root = api.deploy_root(context.project_id) / "jobs"
    assert not jobs_root.exists() or not any(jobs_root.iterdir())


def test_correct_digest_without_trusted_archive_cannot_qualify_for_local_conversion(
    client, task_runtime,
):
    """A valid self-declared SHA/size never replaces the trusted archive qualification."""
    context = _legacy_row_fixture(client, with_formal_binding=False)
    model_bytes = context.model.read_bytes()
    digest = hashlib.sha256(model_bytes).hexdigest()
    _repository(context.project_id).patch_version(
        context.algorithm_id, str(context.version["id"]),
        {"model_sha256": digest, "model_size_bytes": len(model_bytes)},
        now="2026-12-08T00:00:00+00:00",
    )
    stored = _algorithm(context.project_id, context.algorithm_id)["versions"][0]
    # The declared digest/size are exactly correct for the file; only the source
    # qualification is missing.
    assert stored["model_sha256"] == digest
    assert int(stored["model_size_bytes"]) == len(model_bytes)
    assert hashlib.sha256(Path(str(stored["stored_path"])).read_bytes()).hexdigest() == digest
    assert not stored.get("verified_models")
    assert not stored.get("task_id") and not stored.get("job_id")
    assert not stored.get("snapshot_id") and not stored.get("training_lineage")

    listed = client.get(f"/api/v39/projects/{context.project_id}/deploy/source-models")
    assert listed.status_code == 200, listed.text
    payload = listed.json()
    assert not any(row["id"] == f"version::{context.algorithm_id}::legacy-v1"
                   for row in payload["items"])
    blocked = next(row for row in payload["blocked"]
                   if row["id"] == f"version::{context.algorithm_id}::legacy-v1")
    assert blocked["blocked_code"] == "MODEL_SOURCE_UNPROVEN"

    request_id = f"digest-only-{uuid.uuid4().hex[:8]}"
    response = client.post(
        f"/api/v39/projects/{context.project_id}/deploy/jobs",
        json=_legacy_conversion_request(context, request_id),
    )
    assert response.status_code == 409, response.text
    assert "MODEL_SOURCE_UNPROVEN" in str(response.json()["detail"])
    assert not (api.deploy_root(context.project_id) / "jobs").exists() or \
        not any((api.deploy_root(context.project_id) / "jobs").iterdir())


def _polluted_version(context) -> None:
    _repository(context.project_id).patch_version(
        context.algorithm_id, str(context.version["id"]),
        {"model_origin": "external_import", "model_origin_evidence": None},
        now="2026-12-08T00:00:00+00:00",
    )


def _repair(client, context) -> dict:
    response = client.post(
        f"/api/v63/projects/{context.project_id}/algorithms/{context.algorithm_id}"
        "/model-origin-audit/repair",
        params={"limit": 50},
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_task_and_version_mismatch_is_not_repaired(client, task_runtime):
    context = _new_local_archive(client)
    _polluted_version(context)
    artifacts = api.shared_task_artifacts()
    result = artifacts.read_json(context.task_id, "result.json", default={})
    artifacts.atomic_write_json(
        context.task_id, "result.json", {**result, "version_id": "another-version"},
    )
    try:
        audit = client.get(
            f"/api/v63/projects/{context.project_id}/algorithms/{context.algorithm_id}/model-origin-audit"
        ).json()
        item = next(row for row in audit["items"] if row["version_id"] == str(context.version["id"]))
        assert item["classification"] == "conflict"
        repaired = _repair(client, context)
        assert repaired["repaired_count"] == 0
        assert _algorithm(context.project_id, context.algorithm_id)["versions"][0]["model_origin"] \
            == "external_import"
    finally:
        artifacts.atomic_write_json(context.task_id, "result.json", result)


def test_one_task_bound_to_several_versions_is_not_repaired(client, task_runtime):
    context = _new_local_archive(client)
    _polluted_version(context)
    twin_id = f"twin-{uuid.uuid4().hex[:8]}"
    twin = dict(context.version)
    twin.update({
        "id": twin_id, "version_name": twin_id, "version_no": twin_id,
        "model_origin": "external_import",
        # The formal repository refuses a second version for one training task, so
        # the duplicate is attached under a placeholder and then the historical
        # corruption (one task pointing at two versions) is written directly.
        "task_id": "", "job_id": "", "training_job_id": "",
    })
    for field in ("model_origin_evidence", "training_lineage", "snapshot_id"):
        twin.pop(field, None)
    _repository(context.project_id).attach_version(context.algorithm_id, twin, make_current=False)
    import sqlite3
    database_path = _repository(context.project_id).db_path
    with sqlite3.connect(database_path) as database:
        database.execute(
            "UPDATE algorithm_versions SET training_job_id=? WHERE id=?",
            (context.task_id, twin_id),
        )
        database.commit()
    audit = client.get(
        f"/api/v63/projects/{context.project_id}/algorithms/{context.algorithm_id}/model-origin-audit"
    ).json()
    item = next(row for row in audit["items"] if row["version_id"] == str(context.version["id"]))
    assert item["classification"] == "conflict"
    repaired = _repair(client, context)
    assert repaired["repaired_count"] == 0
    stored = {str(row["id"]): row for row in
              _algorithm(context.project_id, context.algorithm_id)["versions"]}
    assert stored[str(context.version["id"])]["model_origin"] == "external_import"
    assert stored[twin_id]["model_origin"] == "external_import"


def test_evidence_change_inside_the_fence_blocks_the_write(client, monkeypatch, task_runtime):
    import platform_core.model_artifacts as artifacts_owner

    context = _new_local_archive(client)
    _polluted_version(context)
    real_fence = artifacts_owner.model_delivery_version_fence

    def mutating_fence(*args, **kwargs):
        # Simulate a concurrent worker changing the frozen snapshot between the
        # audit snapshot and the locked re-read.
        repository = _repository(context.project_id)
        repository.patch_version(
            context.algorithm_id, str(context.version["id"]),
            {"snapshot_id": "changed-in-fence"}, now="2026-12-08T00:00:05+00:00",
        )
        return real_fence(*args, **kwargs)

    monkeypatch.setattr(artifacts_owner, "model_delivery_version_fence", mutating_fence)
    repaired = _repair(client, context)
    assert repaired["repaired_count"] == 0
    stored = {str(row["id"]): row for row in
              _algorithm(context.project_id, context.algorithm_id)["versions"]}
    assert stored[str(context.version["id"])]["model_origin"] == "external_import"


def test_repair_is_isolated_across_projects_and_algorithms(client, task_runtime):
    first = _new_local_archive(client)
    _polluted_version(first)
    second = _new_local_archive(client)
    _polluted_version(second)

    repaired = _repair(client, first)
    assert repaired["repaired_count"] == 1
    assert _algorithm(first.project_id, first.algorithm_id)["versions"][0]["model_origin"] \
        == "local_training"
    assert _algorithm(second.project_id, second.algorithm_id)["versions"][0]["model_origin"] \
        == "external_import"

    # A version of another project is not exposed as this project's conversion source.
    listed = client.get(f"/api/v39/projects/{second.project_id}/deploy/source-models")
    ids = {row["id"] for row in listed.json()["items"]} | {
        row["id"] for row in listed.json()["blocked"]
    }
    assert f"version::{first.algorithm_id}::{first.version['id']}" not in ids
    response = client.post(f"/api/v39/projects/{second.project_id}/deploy/jobs", json={
        "source_id": f"version::{first.algorithm_id}::{first.version['id']}", "target": "onnx",
        "resource_id": "builtin_ultralytics", "params": {"opset": 12},
        "request_id": f"negative-cross-project-{uuid.uuid4().hex[:8]}",
    })
    assert response.status_code in (404, 409), response.text
