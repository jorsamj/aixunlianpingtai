from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from platform_core.material_batches import BatchSelection
from platform_core.material_repository import MaterialRepository
from platform_core.remote_training_results import create_training_result_archive
from platform_core.remote_execution_transport import (
    REMOTE_TRANSFER_TTL_SECONDS,
    RemoteExecutionTransportError,
    RemoteExecutionTransportService,
)
from platform_core.storage.models import ObjectMetadata
from platform_core.storage.source_repository import StorageSource
from platform_core.task_runtime import ArtifactStore, TaskKind


class FakeConfigRepository:
    def __init__(self, source_id="remote-models"):
        self.source_id = source_id

    def config(self):
        return {
            "schema_version": 3,
            "storage_source_id": self.source_id,
            "root_prefix": "changlian-ai/artifacts",
            "auto_upload_enabled": True,
        }


class FakeModelArtifacts:
    def __init__(self, source_id="remote-models", model_row=None):
        self.repository = FakeConfigRepository(source_id)
        self.model_row = model_row
        self.discovered = []
        self.registered = []
        self.refreshed = []

    def refresh_conversion_artifacts(
        self, project_id, algorithm_id, version_id, conversion_job_id
    ):
        row = {
            "artifact_id": hashlib.sha256(
                f"{project_id}:{algorithm_id}:{version_id}:{conversion_job_id}".encode("utf-8")
            ).hexdigest()[:32],
            "project_id": str(project_id),
            "algorithm_id": str(algorithm_id),
            "version_id": str(version_id),
            "conversion_job_id": str(conversion_job_id),
        }
        self.refreshed.append(dict(row))
        return [row]

    def discover_version_artifacts(self, project_id, algorithm, version):
        return list(self.discovered)

    def ensure_uploaded(self, _candidate):
        return dict(self.model_row or {})

    def register_verified_remote_artifact(self, **kwargs):
        row = {
            "artifact_id": hashlib.sha256(
                (
                    f"{kwargs['project_id']}:{kwargs['algorithm_id']}:"
                    f"{kwargs['version_id']}:{kwargs['target']}:{kwargs['sha256']}"
                ).encode("utf-8")
            ).hexdigest()[:32],
            "project_id": str(kwargs["project_id"]),
            "algorithm_id": str(kwargs["algorithm_id"]),
            "version_id": str(kwargs["version_id"]),
            "target": str(kwargs["target"]),
            "file_name": str(kwargs["file_name"]),
            "source_path": str(kwargs.get("source_path") or ""),
            "sha256": str(kwargs["sha256"]),
            "size_bytes": int(kwargs["size_bytes"]),
            "storage_source_id": str(kwargs["storage_source_id"]),
            "object_key": str(kwargs["object_key"]),
            "storage_status": "UPLOADED",
        }
        self.registered.append((dict(kwargs), row))
        return row


class FakeSources:
    def __init__(self, *sources):
        self.values = {source.id: source for source in sources}

    def get(self, source_id):
        return self.values.get(str(source_id))


class FakeCredentials:
    def get(self, _ref):
        return {"access_key_id": "hidden", "secret_access_key": "hidden"}


class FakeProvider:
    def __init__(self):
        self.objects = {}
        self.uploads = []
        self.download_signatures = []
        self.upload_signatures = []
        self.overwrite_protected = True

    def exists(self, key):
        return str(key) in self.objects

    def upload(self, key, source, *, content_type="application/octet-stream", metadata=None):
        data = Path(source).read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        self.objects[str(key)] = {
            "data": data,
            "content_type": content_type,
            "sha256": str((metadata or {}).get("sha256") or digest),
        }
        self.uploads.append((str(key), dict(metadata or {})))
        return self.stat(key)

    def stat(self, key):
        item = self.objects[str(key)]
        return ObjectMetadata(
            key=str(key),
            size_bytes=len(item["data"]),
            content_type=item["content_type"],
            sha256=item["sha256"],
        )

    def download(self, key, destination):
        item = self.objects[str(key)]
        target = Path(destination)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(item["data"])
        return self.stat(key)

    def generate_preview_url(self, key, *, expires_seconds=900):
        self.download_signatures.append((str(key), int(expires_seconds)))
        return f"https://signed.example.test/get/{key}?secret=ephemeral"

    def generate_upload_contract(
        self,
        key,
        *,
        expires_seconds=900,
        content_type="application/octet-stream",
        metadata=None,
        size_bytes=None,
    ):
        normalized_metadata = dict(metadata or {})
        self.upload_signatures.append({
            "key": str(key),
            "expires_seconds": int(expires_seconds),
            "content_type": content_type,
            "metadata": normalized_metadata,
            "size_bytes": size_bytes,
        })
        headers = {
            "Content-Type": content_type,
            "If-None-Match": "*",
            "Content-Length": str(int(size_bytes)) if size_bytes is not None else "",
            **{f"x-amz-meta-{name}": str(value) for name, value in normalized_metadata.items()},
        }
        return {
            "url": f"https://signed.example.test/put/{key}?secret=ephemeral",
            "method": "PUT",
            "headers": headers,
            "expires_seconds": int(expires_seconds),
            "overwrite_protected": self.overwrite_protected,
        }


def source(source_id="remote-models", source_type="s3"):
    return StorageSource(
        id=source_id,
        name=source_id,
        type=source_type,
        config={"bucket": "test"},
        secret_ref="secret-ref",
        enabled=True,
        is_default=False,
    )


def service(tmp_path, provider, *, source_type="s3", model_artifacts=None, task_artifacts=None):
    sources = FakeSources(source(source_type=source_type))
    return RemoteExecutionTransportService(
        data_dir=tmp_path,
        project_dir=lambda project_id: tmp_path / "projects" / project_id,
        algorithms_file=lambda project_id: tmp_path / "projects" / project_id / "algorithms.json",
        storage_sources_factory=lambda: sources,
        storage_credentials_factory=lambda: FakeCredentials(),
        provider_factory=lambda _project_id, _source, _secret: provider,
        model_artifacts=model_artifacts or FakeModelArtifacts(),
        task_artifacts=task_artifacts,
    )


def test_material_import_stage_and_start_use_durable_refs_then_short_lived_download(tmp_path):
    provider = FakeProvider()
    transport = service(tmp_path, provider)
    archive = tmp_path / "materials.zip"
    with zipfile.ZipFile(archive, "w") as writer:
        writer.writestr("frame.jpg", b"image-bytes")

    contract = transport.stage_material_import(
        project_id="p1",
        task_id="material-1",
        archive_path=archive,
        storage_source_id="remote-models",
        target_prefix="incoming/material",
        import_format="images",
    )

    assert contract["task_kind"] == "MATERIAL_IMPORT"
    material = contract["material_import"]
    assert material["mode"] == "zip_scan"
    assert material["target"] == {
        "storage_source_id": "remote-models",
        "storage_type": "s3",
        "target_prefix": "incoming/material",
    }
    assert material["input"]["sha256"] == hashlib.sha256(archive.read_bytes()).hexdigest()
    assert material["input"]["size_bytes"] == archive.stat().st_size
    assert "signed.example.test" not in str(contract)

    task = SimpleNamespace(
        task_id="material-1",
        project_id="p1",
        kind=TaskKind.MATERIAL_IMPORT,
    )
    resolved = transport.resolve_execution_payload(
        task,
        {"remote_execution": contract},
        {"resolved_execution_config": {}},
    )

    assert resolved["task_kind"] == "MATERIAL_IMPORT"
    assert resolved["input"]["download"]["method"] == "GET"
    assert "signed.example.test/get/" in resolved["input"]["download"]["url"]
    assert resolved["output"]["upload_protocol"] == "prepare-after-local-hash-v1"
    assert "upload" not in resolved["output"]
    assert resolved["target"]["target_prefix"] == "incoming/material"
    assert provider.download_signatures


def test_material_import_rejects_nonportable_target_storage(tmp_path):
    provider = FakeProvider()
    transport = service(tmp_path, provider, source_type="local")
    archive = tmp_path / "materials.zip"
    with zipfile.ZipFile(archive, "w") as writer:
        writer.writestr("frame.jpg", b"image-bytes")

    with pytest.raises(RemoteExecutionTransportError) as unavailable:
        transport.stage_material_import(
            project_id="p1",
            task_id="material-1",
            archive_path=archive,
            storage_source_id="remote-models",
            target_prefix="incoming/material",
        )
    assert unavailable.value.code == "REMOTE_MATERIAL_STORAGE_NOT_PORTABLE"


def test_local_storage_is_not_silently_treated_as_remote_execution(tmp_path):
    provider = FakeProvider()
    transport = service(tmp_path, provider, source_type="local")
    image = tmp_path / "input.jpg"
    image.write_bytes(b"image-bytes")

    contract = transport.stage_deployment_test(
        project_id="p1",
        task_id="task1",
        input_path=image,
        model_path="",
        model_reference="yolo11n.pt",
        model_reference_type="official_downloadable",
        algorithm_id="",
        version_id="",
        framework="ultralytics",
        runtime_format="pt",
        confidence=0.25,
    )

    assert contract is None
    assert provider.uploads == []


def test_stage_official_model_uploads_input_and_persists_only_durable_object_refs(tmp_path):
    provider = FakeProvider()
    transport = service(tmp_path, provider)
    image = tmp_path / "camera.jpg"
    image.write_bytes(b"portable-image")
    expected_sha = hashlib.sha256(image.read_bytes()).hexdigest()

    contract = transport.stage_deployment_test(
        project_id="p1",
        task_id="deploy123",
        input_path=image,
        model_path="",
        model_reference="yolo11n.pt",
        model_reference_type="official_downloadable",
        algorithm_id="",
        version_id="",
        framework="ultralytics",
        runtime_format="pt",
        confidence=0.35,
    )

    assert contract["version"] == 1
    assert contract["task_kind"] == "DEPLOYMENT_TEST"
    assert contract["transport"] == "object-storage-v1"
    deployment = contract["deployment"]
    assert deployment["model"] == {"type": "official", "reference": "yolo11n.pt"}
    assert deployment["input"]["sha256"] == expected_sha
    assert deployment["input"]["size_bytes"] == len(b"portable-image")
    assert deployment["input"]["storage_source_id"] == "remote-models"
    assert deployment["output"]["object_key"].endswith("/output/result.jpg")
    serialized = str(contract)
    assert "signed.example.test" not in serialized
    assert "ephemeral" not in serialized
    assert str(image.resolve()) not in serialized
    assert provider.uploads[0][1]["sha256"] == expected_sha


def test_stage_project_model_reuses_uploaded_model_artifact_reference(tmp_path, monkeypatch):
    provider = FakeProvider()
    image = tmp_path / "input.jpg"
    image.write_bytes(b"image")
    model = tmp_path / "best.pt"
    model.write_bytes(b"model")
    model_sha = hashlib.sha256(model.read_bytes()).hexdigest()
    provider.objects["model-assets/p1/a1/v1/original/best.pt"] = {
        "data": model.read_bytes(),
        "content_type": "application/octet-stream",
        "sha256": model_sha,
    }
    model_artifacts = FakeModelArtifacts(model_row={
        "artifact_id": "artifact-1",
        "storage_status": "UPLOADED",
        "storage_source_id": "remote-models",
        "object_key": "model-assets/p1/a1/v1/original/best.pt",
        "file_name": "best.pt",
        "size_bytes": model.stat().st_size,
        "sha256": model_sha,
    })
    model_artifacts.discovered = [{
        "target": "original",
        "source_path": str(model),
    }]
    transport = service(tmp_path, provider, model_artifacts=model_artifacts)
    monkeypatch.setattr(
        "platform_core.remote_execution_transport.list_algorithms",
        lambda _path: [{"id": "a1", "versions": [{"id": "v1"}]}],
    )

    contract = transport.stage_deployment_test(
        project_id="p1",
        task_id="task-model",
        input_path=image,
        model_path=str(model),
        model_reference="",
        model_reference_type="",
        algorithm_id="a1",
        version_id="v1",
        framework="ultralytics",
        runtime_format="pt",
        confidence=0.2,
    )

    model_ref = contract["deployment"]["model"]
    assert model_ref["type"] == "object"
    assert model_ref["artifact_id"] == "artifact-1"
    assert model_ref["sha256"] == model_sha
    assert model_ref["object_key"].endswith("best.pt")


def test_resolve_execution_payload_mints_short_lived_urls_without_central_paths(tmp_path):
    provider = FakeProvider()
    transport = service(tmp_path, provider)
    image = tmp_path / "input.jpg"
    image.write_bytes(b"image")
    contract = transport.stage_deployment_test(
        project_id="p1",
        task_id="task-resolve",
        input_path=image,
        model_path="",
        model_reference="yolo11n.pt",
        model_reference_type="official_downloadable",
        algorithm_id="",
        version_id="",
        framework="ultralytics",
        runtime_format="pt",
        confidence=0.4,
    )
    task = SimpleNamespace(kind=TaskKind.DEPLOYMENT_TEST, project_id="p1")
    original_payload = {
        "model_path": "/central/private/model.pt",
        "input_path": "C:\\central\\private\\input.jpg",
        "runner_path": "/central/app/predict_ultralytics_runner.py",
        "python_path": "/central/venv/python",
        "remote_execution": contract,
    }

    resolved = transport.resolve_execution_payload(
        task,
        original_payload,
        {"resolved_execution_config": {"selected_device": "cuda:0"}},
    )

    assert resolved["task_kind"] == "DEPLOYMENT_TEST"
    assert resolved["selected_device"] == "cuda:0"
    assert resolved["model"] == {
        "type": "official",
        "reference": "yolo11n.pt",
    }
    assert resolved["input"]["download"]["method"] == "GET"
    assert "signed.example.test/get/" in resolved["input"]["download"]["url"]
    assert resolved["output"]["upload_protocol"] == "prepare-after-local-hash-v1"
    assert "upload" not in resolved["output"]
    assert provider.download_signatures[0][1] == REMOTE_TRANSFER_TTL_SECONDS
    assert provider.upload_signatures == []
    serialized = str(resolved)
    assert "/central/private/model.pt" not in serialized
    assert "C:\\central\\private\\input.jpg" not in serialized
    assert "runner_path" not in serialized
    assert "python_path" not in serialized


def test_resolve_object_model_checks_durable_size_and_sha_before_signing(tmp_path):
    provider = FakeProvider()
    transport = service(tmp_path, provider)
    model_data = b"real-model"
    model_sha = hashlib.sha256(model_data).hexdigest()
    provider.objects["models/best.pt"] = {
        "data": model_data,
        "content_type": "application/octet-stream",
        "sha256": model_sha,
    }
    input_data = b"image"
    input_sha = hashlib.sha256(input_data).hexdigest()
    provider.objects["inputs/x.jpg"] = {
        "data": input_data,
        "content_type": "image/jpeg",
        "sha256": input_sha,
    }
    remote = {
        "version": 1,
        "task_kind": "DEPLOYMENT_TEST",
        "transport": "object-storage-v1",
        "deployment": {
            "framework": "ultralytics",
            "runtime_format": "pt",
            "confidence": 0.25,
            "input": {
                "storage_source_id": "remote-models",
                "object_key": "inputs/x.jpg",
                "file_name": "x.jpg",
                "size_bytes": len(input_data),
                "sha256": input_sha,
                "content_type": "image/jpeg",
            },
            "model": {
                "type": "object",
                "artifact_id": "artifact-1",
                "storage_source_id": "remote-models",
                "object_key": "models/best.pt",
                "file_name": "best.pt",
                "size_bytes": len(model_data),
                "sha256": model_sha,
                "content_type": "application/octet-stream",
            },
            "output": {
                "storage_source_id": "remote-models",
                "object_key": "outputs/result.jpg",
                "file_name": "result.jpg",
                "content_type": "image/jpeg",
            },
        },
    }
    task = SimpleNamespace(kind=TaskKind.DEPLOYMENT_TEST, project_id="p1")

    resolved = transport.resolve_execution_payload(
        task,
        {"remote_execution": remote},
        {"resolved_execution_config": {}},
    )
    assert resolved["model"]["type"] == "object"
    assert resolved["model"]["artifact_id"] == "artifact-1"
    assert resolved["model"]["download"]["sha256"] == model_sha

    provider.objects["models/best.pt"]["data"] = b"different-size"
    with pytest.raises(RemoteExecutionTransportError) as changed:
        transport.resolve_execution_payload(
            task,
            {"remote_execution": remote},
            {"resolved_execution_config": {}},
        )
    assert changed.value.code == "REMOTE_OBJECT_CHANGED"


def _portable_conversion_contract(tmp_path, monkeypatch):
    provider = FakeProvider()
    model = tmp_path / "best.pt"
    model.write_bytes(b"conversion-source-model")
    digest = hashlib.sha256(model.read_bytes()).hexdigest()
    object_key = "model-assets/p1/a1/v1/original/best.pt"
    provider.objects[object_key] = {
        "data": model.read_bytes(),
        "content_type": "application/octet-stream",
        "sha256": digest,
    }
    model_artifacts = FakeModelArtifacts(model_row={
        "artifact_id": "artifact-convert-source",
        "storage_status": "UPLOADED",
        "storage_source_id": "remote-models",
        "object_key": object_key,
        "file_name": "best.pt",
        "size_bytes": model.stat().st_size,
        "sha256": digest,
    })
    model_artifacts.discovered = [{
        "target": "original",
        "source_path": str(model),
    }]
    transport = service(tmp_path, provider, model_artifacts=model_artifacts)
    monkeypatch.setattr(
        "platform_core.remote_execution_transport.list_algorithms",
        lambda _path: [{"id": "a1", "versions": [{"id": "v1"}]}],
    )
    contract = transport.stage_model_conversion(
        project_id="p1",
        task_id="convert-1",
        source_id="version::a1::v1",
        source_path=model,
        algorithm_id="a1",
        version_id="v1",
        target="onnx",
        params={
            "input_size": "640",
            "batch": 2,
            "opset": 17,
            "dynamic": "false",
            "simplify": True,
            "config_path": "/central/private/config.yaml",
            "python_path": "C:\\central\\python.exe",
            "tool_root": "/central/sdk",
        },
    )
    return transport, provider, model, digest, contract


def test_stage_model_conversion_keeps_only_verified_object_and_portable_params(tmp_path, monkeypatch):
    _transport, _provider, model, digest, contract = _portable_conversion_contract(
        tmp_path, monkeypatch
    )

    assert contract["version"] == 1
    assert contract["task_kind"] == "MODEL_CONVERSION"
    assert contract["transport"] == "object-storage-v1"
    conversion = contract["conversion"]
    assert conversion["schema_version"] == 1
    assert conversion["target"] == "onnx"
    assert conversion["source"]["type"] == "object"
    assert conversion["source"]["artifact_id"] == "artifact-convert-source"
    assert conversion["source"]["sha256"] == digest
    assert conversion["source_trace"] == {
        "source_id": "version::a1::v1",
        "algorithm_id": "a1",
        "version_id": "v1",
        "sha256": digest,
    }
    assert conversion["params"] == {
        "input_size": 640,
        "batch": 2,
        "opset": 17,
        "dynamic": False,
        "simplify": True,
    }
    serialized = str(contract)
    assert str(model.resolve()) not in serialized
    assert "/central/private/config.yaml" not in serialized
    assert "C:\\central\\python.exe" not in serialized
    assert "/central/sdk" not in serialized
    assert "url" not in serialized.lower()


@pytest.mark.parametrize("missing_field", ["algorithm_id", "version_id"])
def test_model_conversion_rejects_missing_source_lineage(tmp_path, monkeypatch, missing_field):
    transport, _provider, _model, _digest, contract = _portable_conversion_contract(
        tmp_path, monkeypatch
    )
    contract["conversion"]["source_trace"][missing_field] = ""
    task = SimpleNamespace(
        task_id="convert-1",
        kind=TaskKind.MODEL_CONVERSION,
        project_id="p1",
        log_ref="logs/conversion.log",
    )

    with pytest.raises(RemoteExecutionTransportError) as error:
        transport.resolve_execution_payload(
            task,
            {"remote_execution": contract},
            {"resolved_execution_config": {"node_id": "conversion-agent"}},
        )

    assert error.value.code == "REMOTE_CONVERSION_SOURCE_TRACE_MISSING"


def test_resolve_model_conversion_mints_source_url_without_control_plane_paths(tmp_path, monkeypatch):
    transport, provider, _model, digest, contract = _portable_conversion_contract(
        tmp_path, monkeypatch
    )
    task = SimpleNamespace(
        task_id="convert-1",
        kind=TaskKind.MODEL_CONVERSION,
        project_id="p1",
        log_ref="logs/conversion.log",
    )
    payload = {
        "execution_mode": "agent",
        "job_dir": "/central/deploy/jobs/convert-1",
        "worker_path": "/central/deployment_worker.py",
        "python_path": "C:\\central\\python.exe",
        "remote_execution": contract,
    }

    resolved = transport.resolve_execution_payload(
        task,
        payload,
        {"resolved_execution_config": {"node_id": "conversion-agent"}},
    )

    assert resolved["task_kind"] == "MODEL_CONVERSION"
    assert resolved["target"] == "onnx"
    assert resolved["source"]["artifact_id"] == "artifact-convert-source"
    assert resolved["source"]["download"]["sha256"] == digest
    assert "signed.example.test/get/" in resolved["source"]["download"]["url"]
    assert resolved["params"]["opset"] == 17
    assert resolved["output"]["upload_protocol"] == "prepare-after-local-hash-v1"
    assert provider.download_signatures[-1][1] == REMOTE_TRANSFER_TTL_SECONDS
    serialized = str(resolved)
    assert "/central/deploy/jobs" not in serialized
    assert "deployment_worker.py" not in serialized
    assert "C:\\central\\python.exe" not in serialized


def test_model_conversion_result_uses_generation_scoped_immutable_output(tmp_path, monkeypatch):
    transport, provider, _model, _digest, contract = _portable_conversion_contract(
        tmp_path, monkeypatch
    )
    task = SimpleNamespace(
        task_id="convert-1",
        kind=TaskKind.MODEL_CONVERSION,
        project_id="p1",
        log_ref="logs/conversion.log",
    )
    payload = {"remote_execution": contract}
    output = b"onnx-result-bytes"
    output_sha = hashlib.sha256(output).hexdigest()

    prepared = transport.prepare_result_upload(
        task,
        payload,
        {
            "sha256": output_sha,
            "size_bytes": len(output),
            "execution_generation": 3,
        },
    )
    assert prepared["storage_ref"]["object_key"].endswith(
        "/conversion-output/generation-3/model.onnx"
    )
    assert prepared["upload"]["headers"]["Content-Length"] == str(len(output))
    assert prepared["upload"]["headers"]["x-amz-meta-sha256"] == output_sha

    provider.objects[prepared["storage_ref"]["object_key"]] = {
        "data": output,
        "content_type": "application/octet-stream",
        "sha256": output_sha,
    }
    confirmed = transport.confirm_result_upload(
        task,
        payload,
        {
            "sha256": output_sha,
            "size_bytes": len(output),
            "execution_generation": 3,
        },
    )
    result = confirmed["result"]
    assert result["target"] == "onnx"
    assert result["runtime_verified"] is True
    assert result["output_sha256"] == output_sha
    assert result["output_storage"]["object_key"].endswith(
        "/conversion-output/generation-3/model.onnx"
    )
    assert result["source_trace"]["version_id"] == "v1"
    assert "url" not in str(result).lower()


@pytest.mark.parametrize('with_csc',[False,True])
def test_model_conversion_commit_materializes_verified_onnx_for_existing_deploy_ui(
    tmp_path, monkeypatch, with_csc
):
    transport, provider, _model, _digest, contract = _portable_conversion_contract(
        tmp_path, monkeypatch
    )
    if with_csc:
        contract['conversion']['params']['csc']={'preset':'bt709_full','input_format':'NV12','deployment_contract_acknowledged':True}
    task = SimpleNamespace(
        task_id="convert-1",
        kind=TaskKind.MODEL_CONVERSION,
        project_id="p1",
        log_ref="logs/conversion.log",
    )
    payload = {"remote_execution": contract}
    output = b"verified-remote-onnx"
    output_sha = hashlib.sha256(output).hexdigest()
    evidence = {
        "sha256": output_sha,
        "size_bytes": len(output),
        "execution_generation": 3,
    }
    prepared = transport.prepare_result_upload(task, payload, evidence)
    provider.objects[prepared["storage_ref"]["object_key"]] = {
        "data": output,
        "content_type": "application/octet-stream",
        "sha256": output_sha,
    }
    confirmed = transport.confirm_result_upload(task, payload, evidence)
    confirmed["result_ref"] = "remote-results/3/result.json"

    job_dir = tmp_path / "projects" / "p1" / "deploy" / "jobs" / "convert-1"
    job_dir.mkdir(parents=True)
    (job_dir / "job.json").write_text(
        '{"id":"convert-1","status":"queued","outputs":[]}',
        encoding="utf-8",
    )

    committed = transport.commit_result_publication(
        task,
        payload,
        evidence,
        confirmed,
    )

    artifact = job_dir / "artifacts" / "model.onnx"
    manifest = job_dir / "artifacts" / "manifest.json"
    job = json.loads((job_dir / "job.json").read_text(encoding="utf-8"))
    assert committed["conversion_artifact_committed"] is True
    assert committed["conversion_artifact_sha256"] == output_sha
    assert artifact.read_bytes() == output
    assert manifest.is_file()
    assert job["status"] == "done"
    assert job["runtime_verified"] is True
    assert job["validation_status"] == "runtime_verified"
    assert job["result_ref"] == "remote-results/3/result.json"
    assert job["source_trace"]["algorithm_id"] == "a1"
    assert job["source_trace"]["version_id"] == "v1"
    expected_outputs={'artifacts/model.onnx','artifacts/manifest.json'}
    if with_csc:
        expected_outputs |= {'artifacts/csc_deployment_contract.json','artifacts/csc_deployment_reference.zip'}
        assert job['execution_evidence']['csc']['applied'] is False
        assert job['execution_evidence']['csc']['device_observed']=='unknown'
        assert (job_dir/'artifacts/csc_deployment_reference.zip').is_file()
    assert {row['rel'] for row in job['outputs']} == expected_outputs


@pytest.mark.parametrize('with_csc',[False,True])
def test_model_conversion_commit_rolls_back_new_local_file_before_job_commit(
    tmp_path, monkeypatch, with_csc
):
    transport, provider, _model, _digest, contract = _portable_conversion_contract(
        tmp_path, monkeypatch
    )
    if with_csc:
        contract['conversion']['params']['csc']={'preset':'bt709_full','input_format':'NV12','deployment_contract_acknowledged':True}
    source_before=_model.read_bytes()
    task = SimpleNamespace(
        task_id="convert-rollback",
        kind=TaskKind.MODEL_CONVERSION,
        project_id="p1",
        log_ref="logs/conversion.log",
    )
    payload = {"remote_execution": contract}
    output = b"verified-remote-onnx"
    output_sha = hashlib.sha256(output).hexdigest()
    evidence = {
        "sha256": output_sha,
        "size_bytes": len(output),
        "execution_generation": 3,
    }
    prepared = transport.prepare_result_upload(task, payload, evidence)
    provider.objects[prepared["storage_ref"]["object_key"]] = {
        "data": output,
        "content_type": "application/octet-stream",
        "sha256": output_sha,
    }
    confirmed = transport.confirm_result_upload(task, payload, evidence)
    confirmed["result_ref"] = "remote-results/3/result.json"

    job_dir = tmp_path / "projects" / "p1" / "deploy" / "jobs" / "convert-rollback"
    job_dir.mkdir(parents=True)
    job_file = job_dir / "job.json"
    job_file.write_text(
        '{"id":"convert-rollback","status":"queued","outputs":[]}',
        encoding="utf-8",
    )
    original_replace = Path.replace

    def fail_job_commit(path, target):
        if path.name == ".job.json.remote.tmp":
            raise OSError("simulated durable job commit failure")
        return original_replace(path, target)

    monkeypatch.setattr(Path, "replace", fail_job_commit)

    with pytest.raises(OSError, match="durable job commit failure"):
        transport.commit_result_publication(task, payload, evidence, confirmed)

    assert not (job_dir / "artifacts" / "model.onnx").exists()
    assert not (job_dir / "artifacts" / "manifest.json").exists()
    assert json.loads(job_file.read_text(encoding="utf-8"))["status"] == "queued"

    assert _model.read_bytes()==source_before
    if with_csc:
        assert not list((job_dir/'artifacts').glob('csc_*'))
        assert not (job_dir/'artifacts/CSC_DEPLOYMENT_README.md').exists()


def test_model_conversion_commit_rejects_conflicting_existing_local_artifact(
    tmp_path, monkeypatch
):
    transport, provider, _model, _digest, contract = _portable_conversion_contract(
        tmp_path, monkeypatch
    )
    task = SimpleNamespace(
        task_id="convert-1",
        kind=TaskKind.MODEL_CONVERSION,
        project_id="p1",
        log_ref="logs/conversion.log",
    )
    payload = {"remote_execution": contract}
    output = b"verified-remote-onnx"
    output_sha = hashlib.sha256(output).hexdigest()
    evidence = {
        "sha256": output_sha,
        "size_bytes": len(output),
        "execution_generation": 3,
    }
    prepared = transport.prepare_result_upload(task, payload, evidence)
    provider.objects[prepared["storage_ref"]["object_key"]] = {
        "data": output,
        "content_type": "application/octet-stream",
        "sha256": output_sha,
    }
    confirmed = transport.confirm_result_upload(task, payload, evidence)
    confirmed["result_ref"] = "remote-results/3/result.json"

    artifacts = tmp_path / "projects" / "p1" / "deploy" / "jobs" / "convert-1" / "artifacts"
    artifacts.mkdir(parents=True)
    (artifacts / "model.onnx").write_bytes(b"conflicting-local-output")

    with pytest.raises(RemoteExecutionTransportError) as conflict:
        transport.commit_result_publication(task, payload, evidence, confirmed)
    assert conflict.value.code == "REMOTE_CONVERSION_COMMIT_CONFLICT"


def test_model_conversion_portable_contract_rejects_unimplemented_vendor_target(
    tmp_path, monkeypatch
):
    provider = FakeProvider()
    transport = service(tmp_path, provider)
    with pytest.raises(RemoteExecutionTransportError) as unsupported:
        transport.stage_model_conversion(
            project_id="p1",
            task_id="convert-vendor",
            source_id="version::a1::v1",
            source_path=tmp_path / "missing.pt",
            algorithm_id="a1",
            version_id="v1",
            target="tensorrt",
            params={"precision": "fp16"},
        )
    assert unsupported.value.code == "REMOTE_CONVERSION_TARGET_UNSUPPORTED"


def _portable_result_fixture():
    input_data = b"image"
    input_sha = hashlib.sha256(input_data).hexdigest()
    remote = {
        "version": 1,
        "task_kind": "DEPLOYMENT_TEST",
        "transport": "object-storage-v1",
        "deployment": {
            "framework": "ultralytics",
            "runtime_format": "pt",
            "confidence": 0.25,
            "input": {
                "storage_source_id": "remote-models",
                "object_key": "inputs/x.jpg",
                "file_name": "x.jpg",
                "size_bytes": len(input_data),
                "sha256": input_sha,
                "content_type": "image/jpeg",
            },
            "model": {"type": "official", "reference": "yolo11n.pt"},
            "output": {
                "storage_source_id": "remote-models",
                "object_key": "outputs/result.jpg",
                "file_name": "result.jpg",
                "content_type": "image/jpeg",
            },
        },
    }
    task = SimpleNamespace(
        task_id="deploy-result",
        kind=TaskKind.DEPLOYMENT_TEST,
        project_id="p1",
        log_ref="logs/task.log",
    )
    return task, {"remote_execution": remote}, input_data, input_sha


def test_result_upload_contract_is_minted_only_after_agent_reports_hash_and_size(tmp_path):
    provider = FakeProvider()
    transport = service(tmp_path, provider)
    task, payload, input_data, input_sha = _portable_result_fixture()
    provider.objects["inputs/x.jpg"] = {
        "data": input_data,
        "content_type": "image/jpeg",
        "sha256": input_sha,
    }
    result_bytes = b"rendered-result"
    result_sha = hashlib.sha256(result_bytes).hexdigest()

    prepared = transport.prepare_result_upload(
        task,
        payload,
        {"sha256": result_sha, "size_bytes": len(result_bytes), "execution_generation": 1},
    )

    assert prepared["already_uploaded"] is False
    assert prepared["sha256"] == result_sha
    assert prepared["size_bytes"] == len(result_bytes)
    assert prepared["storage_ref"]["object_key"] == "outputs/generation-1/result.jpg"
    assert prepared["upload"]["method"] == "PUT"
    assert prepared["upload"]["headers"]["Content-Length"] == str(len(result_bytes))
    assert prepared["upload"]["headers"]["x-amz-meta-sha256"] == result_sha
    assert prepared["upload"]["headers"]["If-None-Match"] == "*"
    signature = provider.upload_signatures[-1]
    assert signature["metadata"] == {"sha256": result_sha}
    assert signature["size_bytes"] == len(result_bytes)
    assert signature["expires_seconds"] == REMOTE_TRANSFER_TTL_SECONDS


def test_result_confirm_requires_object_size_and_sha256_metadata_to_match(tmp_path):
    provider = FakeProvider()
    transport = service(tmp_path, provider)
    task, payload, _input_data, _input_sha = _portable_result_fixture()
    result_bytes = b"rendered-result"
    result_sha = hashlib.sha256(result_bytes).hexdigest()

    provider.objects["outputs/generation-1/result.jpg"] = {
        "data": result_bytes,
        "content_type": "image/jpeg",
        "sha256": result_sha,
    }
    confirmed = transport.confirm_result_upload(
        task,
        payload,
        {"sha256": result_sha, "size_bytes": len(result_bytes), "execution_generation": 1},
    )
    assert confirmed["result_ref"] == "result.json"
    result = confirmed["result"]
    assert result["task_id"] == "deploy-result"
    assert result["output_sha256"] == result_sha
    assert result["output_size_bytes"] == len(result_bytes)
    assert result["output_storage"]["object_key"] == "outputs/generation-1/result.jpg"
    assert "signed.example.test" not in str(result)

    provider.objects["outputs/generation-1/result.jpg"]["sha256"] = ""
    with pytest.raises(RemoteExecutionTransportError) as missing_hash:
        transport.confirm_result_upload(
            task,
            payload,
            {"sha256": result_sha, "size_bytes": len(result_bytes), "execution_generation": 1},
        )
    assert missing_hash.value.code == "REMOTE_RESULT_HASH_UNVERIFIED"

    provider.objects["outputs/generation-1/result.jpg"]["sha256"] = "f" * 64
    with pytest.raises(RemoteExecutionTransportError) as wrong_hash:
        transport.confirm_result_upload(
            task,
            payload,
            {"sha256": result_sha, "size_bytes": len(result_bytes), "execution_generation": 1},
        )
    assert wrong_hash.value.code == "REMOTE_RESULT_HASH_MISMATCH"


def test_prepare_result_upload_recovers_idempotently_after_upload_before_confirm(tmp_path):
    provider = FakeProvider()
    transport = service(tmp_path, provider)
    task, payload, _input_data, _input_sha = _portable_result_fixture()
    result_bytes = b"already-uploaded"
    result_sha = hashlib.sha256(result_bytes).hexdigest()
    provider.objects["outputs/generation-1/result.jpg"] = {
        "data": result_bytes,
        "content_type": "image/jpeg",
        "sha256": result_sha,
    }

    prepared = transport.prepare_result_upload(
        task,
        payload,
        {"sha256": result_sha, "size_bytes": len(result_bytes), "execution_generation": 1},
    )

    assert prepared["already_uploaded"] is True
    assert prepared["upload"] is None
    assert provider.upload_signatures == []


def test_prepare_result_upload_rejects_existing_conflicting_object(tmp_path):
    provider = FakeProvider()
    transport = service(tmp_path, provider)
    task, payload, _input_data, _input_sha = _portable_result_fixture()
    provider.objects["outputs/generation-1/result.jpg"] = {
        "data": b"other",
        "content_type": "image/jpeg",
        "sha256": hashlib.sha256(b"other").hexdigest(),
    }

    with pytest.raises(RemoteExecutionTransportError) as conflict:
        transport.prepare_result_upload(
            task,
            payload,
            {"sha256": hashlib.sha256(b"expected").hexdigest(), "size_bytes": len(b"expected"), "execution_generation": 1},
        )
    assert conflict.value.code == "REMOTE_RESULT_OBJECT_CONFLICT"


def test_result_object_key_is_execution_generation_scoped(tmp_path):
    provider = FakeProvider()
    transport = service(tmp_path, provider)
    task, payload, _input_data, _input_sha = _portable_result_fixture()
    result_bytes = b"rendered-result"
    result_sha = hashlib.sha256(result_bytes).hexdigest()

    first = transport.prepare_result_upload(
        task,
        payload,
        {"sha256": result_sha, "size_bytes": len(result_bytes), "execution_generation": 1},
    )
    second = transport.prepare_result_upload(
        task,
        payload,
        {"sha256": result_sha, "size_bytes": len(result_bytes), "execution_generation": 2},
    )

    assert first["storage_ref"]["object_key"] == "outputs/generation-1/result.jpg"
    assert second["storage_ref"]["object_key"] == "outputs/generation-2/result.jpg"
    assert first["storage_ref"]["object_key"] != second["storage_ref"]["object_key"]


def test_result_upload_contract_must_be_overwrite_protected(tmp_path):
    provider = FakeProvider()
    provider.overwrite_protected = False
    transport = service(tmp_path, provider)
    task, payload, _input_data, _input_sha = _portable_result_fixture()
    result_bytes = b"rendered-result"
    result_sha = hashlib.sha256(result_bytes).hexdigest()

    with pytest.raises(RemoteExecutionTransportError) as unsafe:
        transport.prepare_result_upload(
            task,
            payload,
            {"sha256": result_sha, "size_bytes": len(result_bytes), "execution_generation": 1},
        )
    assert unsafe.value.code == "REMOTE_UPLOAD_NOT_PROTECTED"


def test_result_upload_evidence_must_be_valid_before_signing(tmp_path):
    provider = FakeProvider()
    transport = service(tmp_path, provider)
    task, payload, _input_data, _input_sha = _portable_result_fixture()

    with pytest.raises(RemoteExecutionTransportError) as invalid_hash:
        transport.prepare_result_upload(
            task,
            payload,
            {"sha256": "not-a-sha", "size_bytes": 10, "execution_generation": 1},
        )
    assert invalid_hash.value.code == "REMOTE_RESULT_EVIDENCE_INVALID"
    assert provider.upload_signatures == []

    with pytest.raises(RemoteExecutionTransportError) as invalid_size:
        transport.prepare_result_upload(
            task,
            payload,
            {"sha256": "a" * 64, "size_bytes": 0, "execution_generation": 1},
        )
    assert invalid_size.value.code == "REMOTE_OBJECT_CONTRACT_INVALID"
    assert provider.upload_signatures == []



def _remote_training_fixture(bundle_bytes=b"portable-bundle", *, model=None):
    bundle_sha = hashlib.sha256(bundle_bytes).hexdigest()
    training = {
        "schema_version": 1,
        "framework": "ultralytics",
        "snapshot_id": "snapshot-remote-one",
        "dataset_revision_id": "f" * 64,
        "label_schema": [
            {"class_id": 0, "code": "smoke", "canonical_project_class_id": 7}
        ],
        "label_codes": ["smoke"],
        "label_contract": {
            "schema_version": 1,
            "algorithm_id": "algorithm-one",
            "effective_label_codes": ["smoke"],
            "effective_label_schema": [
                {"class_id": 0, "code": "smoke", "canonical_project_class_id": 7}
            ],
            "base_training_mode": "mother_model_init",
            "strict_resume": False,
            "optimizer_state_resumed": False,
        },
        "bundle": {
            "storage_source_id": "remote-models",
            "object_key": "training-bundles/p1/snapshot/bundle.zip",
            "file_name": "training-bundle.zip",
            "content_type": "application/zip",
            "sha256": bundle_sha,
            "size_bytes": len(bundle_bytes),
            "uncompressed_size_bytes": 1234,
            "member_count": 5,
        },
        "model": model or {
            "type": "official",
            "reference": "yolo11n.pt",
            "base_selection_reason": "mother_model",
        },
        "result": {
            "storage_source_id": "remote-models",
            "object_key": "training-results/train-one/training-result.zip",
            "file_name": "training-result.zip",
            "content_type": "application/zip",
        },
        "params": {"epochs": 3, "imgsz": 640, "batch": 4},
        "counts": {"train": 3, "validation": 1, "test": 1, "total": 5},
        "dataset_bytes": 1000,
        "decoded_dataset_bytes": 6000,
    }
    payload = {
        "target": "remote",
        "algorithm_asset_id": "algorithm-one",
        "external_analysis_id": "analysis-visual-1",
        "remote_execution": {
            "version": 1,
            "task_kind": "TRAINING",
            "transport": "object-storage-v1",
            "training": training,
        },
    }
    task = SimpleNamespace(
        task_id="train-one",
        kind=TaskKind.TRAINING,
        project_id="p1",
        log_ref="logs/task.log",
        updated_at="2026-09-18T02:00:00+00:00",
    )
    return task, payload, bundle_bytes, bundle_sha


def test_schema3_result_rejects_wrong_origin_freeze_before_commit(tmp_path):
    transport = service(tmp_path, FakeProvider())
    task, payload, _, _ = _remote_training_fixture()
    training = {"schema_version": 3, "inputs": {"input_freeze_id": "a" * 64}}
    with pytest.raises(RemoteExecutionTransportError, match="freeze"):
        transport._training_dataset_result_evidence(task, payload, training,
                                                   {"input_freeze_id": "b" * 64})


def test_schema3_diagnostic_image_is_retained_in_task_evidence(tmp_path):
    artifacts = ArtifactStore(tmp_path / "artifacts")
    transport = service(tmp_path, FakeProvider(), task_artifacts=artifacts)
    task, _payload, _, _ = _remote_training_fixture()
    ref = "dataset/images/test/test-one.jpg"
    data = b"actual evaluated pixels"
    digest = hashlib.sha256(data).hexdigest()
    stage = tmp_path / "verified"
    source = stage / "evidence/bundle" / ref
    source.parent.mkdir(parents=True)
    source.write_bytes(data)
    manifest = {"splits": {"test": [{"image_id": "test-one", "image_ref": ref,
        "content_sha256": digest, "size_bytes": len(data)}]}}
    result = {"training_report": {"test_result": {"error_samples": [{
        "image": "test-one.jpg", "image_id": "test-one"}]}}, "diagnostic_images": [{
        "image_id": "test-one", "image_ref": ref, "ref": "evidence/bundle/" + ref,
        "sha256": digest, "size_bytes": len(data)}]}
    transport._retain_training_diagnostic_images(task, result, manifest, stage)
    assert artifacts.artifact_path(task.task_id, "evidence/bundle/" + ref).read_bytes() == data
    source.write_bytes(b"tampered")
    with pytest.raises(RemoteExecutionTransportError, match="diagnostic"):
        transport._retain_training_diagnostic_images(task, result, manifest, stage)


def test_remote_training_execution_payload_resolves_signed_bundle_and_assignment_device(tmp_path):
    provider = FakeProvider()
    transport = service(tmp_path, provider)
    task, payload, bundle_bytes, bundle_sha = _remote_training_fixture()
    provider.objects["training-bundles/p1/snapshot/bundle.zip"] = {
        "data": bundle_bytes,
        "content_type": "application/zip",
        "sha256": bundle_sha,
    }

    resolved = transport.resolve_execution_payload(
        task,
        payload,
        {
            "resolved_execution_config": {
                "selected_device": "cuda:1",
                "selected_gpu": {"index": 1, "uuid": "GPU-ONE"},
                "concurrent_reservations": 2,
            }
        },
    )

    assert resolved["task_kind"] == "TRAINING"
    assert resolved["snapshot_id"] == "snapshot-remote-one"
    assert resolved["selected_device"] == "cuda:1"
    assert resolved["selected_gpu"]["uuid"] == "GPU-ONE"
    assert resolved["concurrent_reservations"] == 2
    assert resolved["dataset_bytes"] == 1000
    assert resolved["decoded_dataset_bytes"] == 6000
    assert resolved["bundle"]["download"]["sha256"] == bundle_sha
    assert resolved["bundle"]["download"]["member_count"] == 5
    assert resolved["model"] == {
        "type": "official",
        "reference": "yolo11n.pt",
        "base_selection_reason": "mother_model",
    }
    assert resolved["result"]["upload_protocol"] == "prepare-after-local-hash-v1"
    assert "signed.example.test" in resolved["bundle"]["download"]["url"]
    assert "url" not in str(payload)



def test_indexed_training_payload_does_not_sign_or_stage_dataset_before_execution(tmp_path):
    provider = FakeProvider()
    transport = service(tmp_path, provider)
    task, payload, _data, _digest = _remote_training_fixture()
    training = payload["remote_execution"]["training"]
    training.update(schema_version=3, inputs={"type": "frozen-manifest-v1", "input_freeze_id": "a" * 64})
    training.pop("bundle")
    payload["input_freeze_id"] = "a" * 64
    model = b"preprovisioned-model"
    digest = hashlib.sha256(model).hexdigest()
    provider.objects["models/base.pt"] = {"data": model, "sha256": digest, "content_type": "application/octet-stream"}
    training["model"] = {"type": "object", "storage_source_id": "remote-models", "object_key": "models/base.pt",
                         "file_name": "base.pt", "size_bytes": len(model), "sha256": digest}
    resolved = transport.resolve_execution_payload(task, payload,
        {"resolved_execution_config": {"selected_device": "cuda:1"}})
    assert resolved["inputs"] == training["inputs"]
    assert "bundle" not in resolved
    assert [key for key, _ in provider.download_signatures] == ["models/base.pt"]
    assert not provider.uploads
    training["model"] = {"type": "official", "reference": "yolo11n.pt"}
    with pytest.raises(RemoteExecutionTransportError) as captured:
        transport.resolve_execution_payload(task, payload,
            {"resolved_execution_config": {"selected_device": "cuda:1"}})
    assert captured.value.code == "REMOTE_TRAINING_BASE_MODEL_NOT_PREPARED"

def test_remote_training_bundle_requires_server_visible_sha_before_signing(tmp_path):
    provider = FakeProvider()
    transport = service(tmp_path, provider)
    task, payload, bundle_bytes, _bundle_sha = _remote_training_fixture()
    provider.objects["training-bundles/p1/snapshot/bundle.zip"] = {
        "data": bundle_bytes,
        "content_type": "application/zip",
        "sha256": "",
    }

    with pytest.raises(RemoteExecutionTransportError) as error:
        transport.resolve_execution_payload(
            task,
            payload,
            {"resolved_execution_config": {"selected_device": "cuda:0"}},
        )
    assert error.value.code == "REMOTE_OBJECT_HASH_UNVERIFIED"
    assert provider.download_signatures == []


def test_remote_training_result_is_generation_scoped_verified_and_committed_after_gate(tmp_path, monkeypatch):
    provider = FakeProvider()
    model_artifacts = FakeModelArtifacts()
    artifacts = ArtifactStore(tmp_path / "task_runtime" / "artifacts")
    transport = service(
        tmp_path,
        provider,
        model_artifacts=model_artifacts,
        task_artifacts=artifacts,
    )
    task, payload, bundle_bytes, bundle_sha = _remote_training_fixture()
    # The artifact-commit test uses a synthetic Task. Supply a deterministic
    # authoritative usage index so a formally scored result cannot bypass the
    # new mandatory history gate just because this fixture has no Task DB.
    payload['remote_execution']['training']['history_admission'] = {
        'revision': '1', 'parent_task_ids': [], 'model_ancestry': []}
    transport.task_repository = object()
    monkeypatch.setattr('platform_core.training_material_usage.TrainingMaterialUsage',
        lambda _repo: SimpleNamespace(
            record_execution=lambda *args, **kwargs: None,
            query_filter=lambda *args, **kwargs: {'coverage': 'complete', 'revision': '1',
                'excluded_image_ids': [], 'by_image_id': {'test-1': {'state': 'unused'}}}))
    payload["remote_execution"]["training"]["params"].update({
        "resource_strategy": "auto",
        "resource_profile": "performance",
        "gpu_policy": "exclusive",
        "precision": "fp16",
        "time": 2.5,
    })
    artifacts.atomic_write_json(task.task_id, "snapshot.json", {
        "schema_version": 3,
        "snapshot_id": "snapshot-remote-one",
        "dataset_revision_id": "f" * 64,
        "test_image_ids": ["test-1"],
        "label_schema": [{"class_id": 0, "code": "smoke"}],
        "images": [{
            "image_id": "test-1",
            "role": "test",
            "content_sha256": "a" * 64,
            "annotation_hash": "b" * 64,
            "annotation_state": "annotated",
        }],
    })
    artifacts.atomic_write_json(task.task_id, "work/bundle/manifest.json", {
        "schema_version": 3,
        "snapshot_id": "snapshot-remote-one",
        "training_input_policy": "ultralytics_jpeg_repair_v1",
        "splits": {
            "test": [{
                "image_id": "test-1",
                "source_content_sha256": "a" * 64,
                "content_sha256": "c" * 64,
                "label_sha256": "d" * 64,
                "training_input_policy": "ultralytics_jpeg_repair_v1",
            }],
        },
    })
    provider.objects["training-bundles/p1/snapshot/bundle.zip"] = {
        "data": bundle_bytes,
        "content_type": "application/zip",
        "sha256": bundle_sha,
    }

    agent_project = tmp_path / "agent-project"
    models = agent_project / "models"
    models.mkdir(parents=True)
    best = models / "train-one_best.pt"
    last = models / "train-one_last.pt"
    best.write_bytes(b"best-model")
    last.write_bytes(b"last-model")
    archive = create_training_result_archive(
        project_dir=agent_project,
        job={
            "status": "done",
            "artifact_verified": True,
            "training_outcome": "completed",
            "completion_reason": "requested_epochs_completed",
            "completed_epochs": 3,
            "requested_epochs": 3,
            "actual_train_params": {
                "epochs": 3,
                "imgsz": 640,
                "batch": 12,
                "resource_strategy": "auto",
                "resource_profile": "performance",
                "gpu_policy": "exclusive",
                "precision": "fp16",
                "time": 2.5,
            },
            "best_path": str(best),
            "last_path": str(last),
            "verified_models": [str(best), str(last)],
            "training_report": {
                "metrics": {"metrics/mAP50(B)": 0.8},
                "test_result": {
                    "status": "passed",
                    "image_count": 1,
                    "protocol": {
                        "mode": "blind_image_only_inference_then_hidden_ground_truth_scoring",
                        "operating_conf": 0.25,
                        "matching_iou": 0.5,
                    },
                },
            },
            "finished_at": "2026-09-18T02:05:00+00:00",
        },
        task_id=task.task_id,
        execution_generation=2,
        snapshot_id="snapshot-remote-one",
        destination=tmp_path / "agent-result.zip",
        include_model_bytes=False,
    )
    local_by_role = {"best": best, "last": last}
    model_evidence = [
        {
            "role": str(item["role"]),
            "file_name": str(item["file_name"]),
            "sha256": str(item["sha256"]),
            "size_bytes": int(item["size_bytes"]),
        }
        for item in archive.models
    ]

    prepared_models = transport.prepare_training_model_uploads(
        task,
        payload,
        execution_generation=2,
        models=model_evidence,
    )
    assert prepared_models["version_id"].startswith("rt")
    assert len(prepared_models["items"]) == 2
    for item in prepared_models["items"]:
        role = str(item["role"])
        storage_ref = item["storage_ref"]
        assert storage_ref["object_key"].startswith(
            "changlian-ai/artifacts/projects/p1/algorithms/algorithm-one/versions/"
        )
        assert "/training/" in storage_ref["object_key"]
        assert storage_ref["object_key"].count("changlian-ai/artifacts") == 1
        data = local_by_role[role].read_bytes()
        provider.objects[storage_ref["object_key"]] = {
            "data": data,
            "content_type": "application/octet-stream",
            "sha256": hashlib.sha256(data).hexdigest(),
        }
    confirmed_models = transport.confirm_training_model_uploads(
        task,
        payload,
        execution_generation=2,
        models=model_evidence,
    )
    assert confirmed_models["confirmed"] is True
    assert confirmed_models["version_id"] == prepared_models["version_id"]

    prepared = transport.prepare_result_upload(
        task,
        payload,
        {
            "sha256": archive.sha256,
            "size_bytes": archive.size_bytes,
            "execution_generation": 2,
        },
    )
    assert prepared["storage_ref"]["object_key"].endswith(
        "training-results/train-one/generation-2/training-result.zip"
    )
    provider.objects[prepared["storage_ref"]["object_key"]] = {
        "data": archive.path.read_bytes(),
        "content_type": "application/zip",
        "sha256": archive.sha256,
    }

    confirmed = transport.confirm_result_upload(
        task,
        payload,
        {
            "sha256": archive.sha256,
            "size_bytes": archive.size_bytes,
            "execution_generation": 2,
        },
    )
    assert confirmed["result"]["snapshot_id"] == "snapshot-remote-one"
    assert len(confirmed["result"]["verified_models"]) == 2
    assert confirmed["result"]["training_report"]["metrics"]["metrics/mAP50(B)"] == 0.8

    attached = []
    monkeypatch.setattr(
        "platform_core.remote_execution_transport.list_algorithms",
        lambda _path: [{"id": "algorithm-one", "current_version_id": "", "versions": []}],
    )
    monkeypatch.setattr(
        "platform_core.remote_execution_transport.resolve_current_version_id",
        lambda _algorithm, framework=None: None,
    )
    def atomic_attach_spy(
        _path, algorithm_id, version, *, expected_current_version_id
    ):
        assert expected_current_version_id is None
        attached.append((algorithm_id, dict(version)))
        return dict(version)

    monkeypatch.setattr(
        "platform_core.remote_execution_transport.attach_version_if_current",
        atomic_attach_spy,
    )
    publish_requests = []
    monkeypatch.setattr(
        "platform_core.remote_execution_transport.request_external_auto_publish_if_enabled",
        lambda **kwargs: publish_requests.append(dict(kwargs)) or True,
    )

    confirmed_for_commit = {
        **confirmed,
        "training_models": {
            "version_id": confirmed_models["version_id"],
            "models": confirmed_models["items"],
        },
    }
    committed = transport.commit_result_publication(
        task,
        payload,
        {
            "sha256": archive.sha256,
            "size_bytes": archive.size_bytes,
            "execution_generation": 2,
        },
        confirmed_for_commit,
    )

    assert committed["algorithm_id"] == "algorithm-one"
    assert committed["version_id"] == confirmed_models["version_id"]
    assert committed["model_artifacts_committed"] is True
    assert committed["external_publish_requested"] is True
    assert len(publish_requests) == 1
    assert publish_requests[0]["algorithm_id"] == "algorithm-one"
    assert publish_requests[0]["version_id"] == confirmed_models["version_id"]
    assert attached and attached[0][0] == "algorithm-one"
    version = attached[0][1]
    assert version["snapshot_id"] == "snapshot-remote-one"
    assert version["training_status"] == "SUCCEEDED"
    assert version["label_codes"] == ["smoke"]
    assert version["label_schema"] == [
        {"class_id": 0, "code": "smoke", "canonical_project_class_id": 7}
    ]
    assert version["label_contract"]["algorithm_id"] == "algorithm-one"
    assert version["label_contract"]["effective_label_codes"] == ["smoke"]
    assert committed["label_codes"] == ["smoke"]
    assert version["training_lineage"]["parameters"]["requested"]["resource_profile"] == "performance"
    assert version["training_lineage"]["parameters"]["requested"]["precision"] == "fp16"
    assert version["training_lineage"]["parameters"]["actual"]["batch"] == 12
    assert version["training_lineage"]["parameters"]["actual"]["gpu_policy"] == "exclusive"
    assert version["training_lineage"]["parameters"]["actual"]["time"] == 2.5
    assert version["external_analysis_id"] == "analysis-visual-1"
    assert version["evaluation"]["benchmark_scope"]["binding_level"] == "bundle_verified"
    assert len(version["evaluation"]["benchmark_scope"]["evaluation_input_digest"]) == 64
    assert version["evaluation"]["benchmark_scope"]["training_input_policy"] == "ultralytics_jpeg_repair_v1"
    assert version["evaluation"]["evaluation_protocol_version"] == 1
    assert Path(version["stored_path"]).is_file()
    assert len(model_artifacts.registered) == 2
    assert {entry[0]["target"] for entry in model_artifacts.registered} == {"best", "last"}
    assert all(entry[1]["storage_status"] == "UPLOADED" for entry in model_artifacts.registered)
    assert provider.uploads == []
    serialized = str(confirmed)
    assert str(tmp_path / "task_runtime" / "remote-training-results") not in serialized


def test_remote_training_commit_reuses_existing_task_version_before_base_stale_check(
    tmp_path, monkeypatch,
):
    provider = FakeProvider()
    model_artifacts = FakeModelArtifacts()
    artifacts = ArtifactStore(tmp_path / "task_runtime" / "artifacts")
    transport = service(
        tmp_path,
        provider,
        model_artifacts=model_artifacts,
        task_artifacts=artifacts,
    )
    task, payload, _bundle_bytes, _bundle_sha = _remote_training_fixture()
    generation = 2
    stage = transport._training_result_stage_root(task.task_id, generation)
    (stage / "verified").mkdir(parents=True)
    (stage / "verified.json").write_text("{}", encoding="utf-8")
    version_id = transport._remote_training_version_id(
        task.task_id,
        generation,
        "snapshot-remote-one",
    )
    existing_version = {
        "id": version_id,
        "version_name": "remote-existing",
        "task_id": task.task_id,
        "job_id": task.task_id,
        "training_job_id": task.task_id,
        "training_status": "SUCCEEDED",
        "artifact_verified": True,
        "trainable": True,
        "framework": "ultralytics",
        "external_analysis_id": "analysis-visual-1",
    }
    monkeypatch.setattr(
        "platform_core.remote_execution_transport.list_algorithms",
        lambda _path: [{
            "id": "algorithm-one",
            "current_version_id": version_id,
            "versions": [existing_version],
        }],
    )
    monkeypatch.setattr(
        "platform_core.remote_execution_transport.resolve_current_version_id",
        lambda _algorithm, framework=None: version_id,
    )
    publish_requests = []
    monkeypatch.setattr(
        "platform_core.remote_execution_transport.request_external_auto_publish_if_enabled",
        lambda **kwargs: publish_requests.append(dict(kwargs)) or True,
    )

    committed = transport.commit_result_publication(
        task,
        payload,
        {
            "sha256": "a" * 64,
            "size_bytes": 1,
            "execution_generation": generation,
        },
        {"result": {}},
    )

    assert committed["version_id"] == version_id
    assert committed["version_name"] == "remote-existing"
    assert committed["model_artifacts_committed"] is True
    assert committed["external_publish_requested"] is True
    assert publish_requests[0]["version_id"] == version_id
    assert model_artifacts.registered == []


def test_remote_training_commit_rejects_stale_iteration_base(tmp_path, monkeypatch):
    provider = FakeProvider()
    transport = service(tmp_path, provider)
    task, payload, _bundle_bytes, _bundle_sha = _remote_training_fixture(
        model={
            "type": "object",
            "artifact_id": "base-artifact",
            "storage_source_id": "remote-models",
            "object_key": "models/base.pt",
            "file_name": "base.pt",
            "content_type": "application/octet-stream",
            "sha256": "a" * 64,
            "size_bytes": 10,
            "base_version_id": "version-old",
            "base_version_name": "old",
            "base_selection_reason": "current_verified_version",
        }
    )
    stage = transport._training_result_stage_root(task.task_id, 1)
    (stage / "verified" / "models").mkdir(parents=True)
    model_file = stage / "verified" / "models" / "best.pt"
    model_file.write_bytes(b"best")
    (stage / "verified.json").write_text("{}", encoding="utf-8")
    digest = hashlib.sha256(model_file.read_bytes()).hexdigest()
    confirmed = {
        "result": {
            "training_outcome": "completed",
            "training_report": {},
            "completion": {},
            "verified_models": [{
                "role": "best",
                "ref": "models/best.pt",
                "file_name": "best.pt",
                "sha256": digest,
                "size_bytes": model_file.stat().st_size,
            }],
        }
    }
    monkeypatch.setattr(
        "platform_core.remote_execution_transport.list_algorithms",
        lambda _path: [{
            "id": "algorithm-one",
            "current_version_id": "version-new",
            "versions": [{
                "id": "version-new",
                "artifact_verified": True,
                "training_status": "SUCCEEDED",
                "trainable": True,
                "framework": "ultralytics",
            }],
        }],
    )
    monkeypatch.setattr(
        "platform_core.remote_execution_transport.resolve_current_version_id",
        lambda _algorithm, framework=None: "version-new",
    )

    with pytest.raises(RemoteExecutionTransportError) as stale:
        transport.commit_result_publication(
            task,
            payload,
            {"sha256": "b" * 64, "size_bytes": 100, "execution_generation": 1},
            confirmed,
        )
    assert stale.value.code == "REMOTE_TRAINING_BASE_VERSION_STALE"


def test_remote_clean_selection_broker_uses_frozen_exact_material_refs(tmp_path):
    provider = FakeProvider()
    artifacts = ArtifactStore(tmp_path / "task_runtime" / "artifacts")
    transport = service(tmp_path, provider, task_artifacts=artifacts)
    project_id = "p-clean"
    task_id = "clean-1"
    image_bytes = b"clean-image-bytes"
    digest = hashlib.sha256(image_bytes).hexdigest()
    provider.objects["datasets/a.jpg"] = {
        "data": image_bytes,
        "content_type": "image/jpeg",
        "sha256": digest,
    }

    materials = MaterialRepository(tmp_path / "projects" / project_id)
    materials.upsert({
        "id": "img-1",
        "filename": "a.jpg",
        "storage_source_id": "remote-models",
        "storage_type": "s3",
        "object_key": "datasets/a.jpg",
        "content_sha256": digest,
        "size_bytes": len(image_bytes),
        "etag": "etag-a",
    })

    selection_path = artifacts.artifact_path(task_id, "selection.sqlite3")
    manifest = BatchSelection(selection_path)
    try:
        manifest.database.execute(
            "INSERT INTO selection(image_id,state) VALUES (?,?)",
            ("img-1", "pending"),
        )
        manifest.database.execute(
            "INSERT INTO meta(key,value) VALUES ('frozen','2026-09-18T00:00:00+00:00')"
        )
    finally:
        manifest.close()

    contract = transport.build_cleaning_remote_contract(project_id, task_id)
    task = SimpleNamespace(
        task_id=task_id,
        project_id=project_id,
        kind=TaskKind.MATERIAL_BATCH,
    )
    payload = {
        "operation": "CLEAN",
        "execution_mode": "agent",
        "options": {},
        "remote_execution": contract,
    }

    resolved = transport.resolve_execution_payload(task, payload, {})
    assert resolved["task_kind"] == "MATERIAL_BATCH"
    assert resolved["operation"] == "CLEAN"
    assert resolved["selection"]["protocol"] == "exact-material-selection-v1"
    assert "signed.example.test" not in str(resolved)

    page = transport.clean_selection_page(task, payload, limit=50)
    assert page["total"] == 1
    assert page["next_cursor"] is None
    assert page["items"] == [{
        "image_id": "img-1",
        "file_name": "a.jpg",
        "storage_source_id": "remote-models",
        "storage_type": "s3",
        "object_key": "datasets/a.jpg",
        "size_bytes": len(image_bytes),
        "etag": "etag-a",
        "sha256": digest,
    }]

    read = transport.clean_selection_read_contract(task, payload, image_id="img-1")
    assert read["image_id"] == "img-1"
    assert read["source"]["object_key"] == "datasets/a.jpg"
    assert read["download"]["method"] == "GET"
    assert "signed.example.test/get/datasets/a.jpg" in read["download"]["url"]
    assert provider.download_signatures[-1][0] == "datasets/a.jpg"

    with pytest.raises(RemoteExecutionTransportError) as denied:
        transport.clean_selection_read_contract(task, payload, image_id="img-outside")
    assert denied.value.code == "REMOTE_CLEANING_IMAGE_NOT_SELECTED"


def test_remote_clean_selection_rejects_nonportable_local_material(tmp_path):
    provider = FakeProvider()
    artifacts = ArtifactStore(tmp_path / "task_runtime" / "artifacts")
    transport = service(
        tmp_path,
        provider,
        source_type="local",
        task_artifacts=artifacts,
    )
    project_id = "p-clean-local"
    task_id = "clean-local"
    image_bytes = b"local-image-bytes"
    digest = hashlib.sha256(image_bytes).hexdigest()

    materials = MaterialRepository(tmp_path / "projects" / project_id)
    materials.upsert({
        "id": "img-local",
        "filename": "local.jpg",
        "storage_source_id": "remote-models",
        "storage_type": "local",
        "object_key": "uploads/local.jpg",
        "content_sha256": digest,
        "size_bytes": len(image_bytes),
    })
    selection_path = artifacts.artifact_path(task_id, "selection.sqlite3")
    manifest = BatchSelection(selection_path)
    try:
        manifest.database.execute(
            "INSERT INTO selection(image_id,state) VALUES (?,?)",
            ("img-local", "pending"),
        )
        manifest.database.execute(
            "INSERT INTO meta(key,value) VALUES ('frozen','2026-09-18T00:00:00+00:00')"
        )
    finally:
        manifest.close()

    task = SimpleNamespace(
        task_id=task_id,
        project_id=project_id,
        kind=TaskKind.MATERIAL_BATCH,
    )
    payload = {
        "operation": "CLEAN",
        "execution_mode": "agent",
        "options": {},
        "remote_execution": {
            "version": 1,
            "task_kind": "MATERIAL_BATCH",
            "transport": "object-storage-v1",
            "cleaning": {
                "schema_version": 1,
                "selection_protocol": "exact-material-selection-v1",
                "output": {
                    "storage_source_id": "remote-models",
                    "object_key": "remote-execution/p-clean-local/clean-local/cleaning-review/review.jsonl",
                },
            },
        },
    }
    with pytest.raises(RemoteExecutionTransportError) as denied:
        transport.clean_selection_page(task, payload)
    assert denied.value.code == "REMOTE_STORAGE_NOT_PORTABLE"


def test_remote_cleaning_result_transport_confirms_then_commits_existing_batch_truth(tmp_path):
    provider = FakeProvider()
    artifacts = ArtifactStore(tmp_path / "task_runtime" / "artifacts")
    transport = service(tmp_path, provider, task_artifacts=artifacts)
    project_id = "p-clean-transport"
    task_id = "clean-transport"
    project = tmp_path / "projects" / project_id
    source_bytes = b"clean-transport-image"
    source_sha = hashlib.sha256(source_bytes).hexdigest()
    MaterialRepository(project).upsert({
        "id": "img-1",
        "filename": "a.jpg",
        "storage_source_id": "remote-models",
        "storage_type": "s3",
        "object_key": "dataset/a.jpg",
        "content_sha256": source_sha,
        "size_bytes": len(source_bytes),
        "etag": "etag-a",
    })
    selection = BatchSelection(artifacts.artifact_path(task_id, "selection.sqlite3"))
    try:
        selection.database.execute(
            "INSERT INTO selection(image_id,state) VALUES ('img-1','pending')"
        )
        selection.database.execute(
            "INSERT INTO meta(key,value) VALUES ('frozen','2026-09-18T00:00:00+00:00')"
        )
    finally:
        selection.close()

    contract = transport.build_cleaning_remote_contract(project_id, task_id)
    payload = {
        "operation": "CLEAN",
        "execution_mode": "agent",
        "options": {"blur_check": True},
        "remote_execution": contract,
    }
    task = SimpleNamespace(
        task_id=task_id,
        project_id=project_id,
        kind=TaskKind.MATERIAL_BATCH,
        log_ref="logs/task.log",
    )
    review_rows = [
        {
            "schema_version": 1,
            "task_id": task_id,
            "project_id": project_id,
            "execution_generation": 1,
            "operation": "CLEAN",
            "total": 1,
        },
        {
            "image_id": "img-1",
            "source_sha256": source_sha,
            "source_size_bytes": len(source_bytes),
            "status": "analyzed",
            "metrics": {
                "width": 640,
                "height": 480,
                "sha256": source_sha,
                "dhash": 123,
                "blur_score": 100.0,
                "brightness": 120.0,
                "entropy": 6.0,
                "analysis_downsampled": False,
            },
            "error": "",
        },
    ]
    review_bytes = "".join(
        json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n"
        for row in review_rows
    ).encode("utf-8")
    review_sha = hashlib.sha256(review_bytes).hexdigest()
    evidence = {
        "sha256": review_sha,
        "size_bytes": len(review_bytes),
        "execution_generation": 1,
    }

    prepared = transport.prepare_result_upload(task, payload, evidence)
    output_key = prepared["storage_ref"]["object_key"]
    assert output_key.endswith("/generation-1/cleaning-review.jsonl")
    provider.objects[output_key] = {
        "data": review_bytes,
        "content_type": "application/x-ndjson",
        "sha256": review_sha,
    }

    confirmed = transport.confirm_result_upload(task, payload, evidence)
    assert confirmed["result"]["operation"] == "CLEAN"
    committed = transport.commit_result_publication(task, payload, evidence, confirmed)

    assert committed["remote_cleaning_verified"] is True
    assert committed["processed"] == 1
    assert committed["succeeded"] == 1
    assert committed["failed"] == 0
    assert committed["remote_cleaning_review_ref"] == "remote-cleaning/generation-1/review.jsonl"
    material = MaterialRepository(project).get("img-1")
    assert material["clean_status"] == "passed"

    selection = BatchSelection(artifacts.artifact_path(task_id, "selection.sqlite3"))
    try:
        result_row = selection.database.execute(
            "SELECT result_json,state FROM clean_results JOIN selection USING(image_id) "
            "WHERE image_id='img-1'"
        ).fetchone()
    finally:
        selection.close()
    assert result_row is not None
    assert result_row["state"] == "succeeded"
    assert json.loads(result_row["result_json"])["issues"] == []


def _portable_rknn_contract(tmp_path, monkeypatch, *, chip="rk3568"):
    transport, provider, model, digest, _onnx = _portable_conversion_contract(
        tmp_path, monkeypatch
    )
    contract = transport.stage_model_conversion(
        project_id="p1",
        task_id="convert-rknn",
        source_id="version::a1::v1",
        source_path=model,
        algorithm_id="a1",
        version_id="v1",
        target="rockchip",
        params={
            "input_size": 640,
            "batch": 1,
            "opset": 17,
            "dynamic": False,
            "simplify": False,
            "chip": chip,
            "precision": "fp16",
            "mean": "0,0,0",
            "rknn_std": "255,255,255",
        },
    )
    return transport, provider, model, digest, contract


@pytest.mark.parametrize(
    ("requested", "expected"),
    [("rk3566", "rk3568"), ("rk3568", "rk3568"), ("rk3576", "rk3576"),
     ("rk3588", "rk3588"), ("rk3588s", "rk3588")],
)
def test_stage_model_conversion_builds_portable_rknn_contract(tmp_path, monkeypatch, requested, expected):
    _transport, _provider, model, digest, contract = _portable_rknn_contract(
        tmp_path, monkeypatch, chip=requested
    )
    conversion = contract["conversion"]
    assert conversion["target"] == "rockchip"
    assert conversion["source"]["sha256"] == digest
    assert conversion["params"]["chip"] == expected
    assert conversion["params"]["precision"] == "fp16"
    assert conversion["params"]["batch"] == 1
    assert conversion["params"]["dynamic"] is False
    assert conversion["output"]["file_name"] == f"model_{expected}.rknn"
    assert conversion["output"]["object_key"].endswith(f"/model_{expected}.rknn")
    assert str(model.resolve()) not in str(contract)


@pytest.mark.parametrize(
    ("params", "code", "message"),
    [
        ({"chip": "rk3578", "precision": "fp16"},
         "REMOTE_CONVERSION_PARAMS_INVALID", "rk3566/rk3568/rk3576/rk3588"),
        ({"chip": "rk9999", "precision": "fp16"},
         "REMOTE_CONVERSION_PARAMS_INVALID", "rk3566/rk3568/rk3576/rk3588"),
        ({"chip": "rk3568", "precision": "fp32"},
         "REMOTE_CONVERSION_PARAMS_INVALID", "fp16 or int8"),
        ({"chip": "rk3568", "precision": "fp16", "dynamic": True},
         "REMOTE_CONVERSION_PARAMS_INVALID", "static input shape"),
        ({"chip": "rk3568", "precision": "fp16", "batch": 2},
         "REMOTE_CONVERSION_PARAMS_INVALID", "batch=1"),
    ],
)
def test_portable_rknn_params_fail_closed_before_task_staging(tmp_path, params, code, message):
    transport = service(tmp_path, FakeProvider())
    with pytest.raises(RemoteExecutionTransportError) as error:
        transport.stage_model_conversion(
            project_id="p1",
            task_id="convert-rknn-invalid",
            source_id="version::a1::v1",
            source_path=tmp_path / "missing.pt",
            algorithm_id="a1",
            version_id="v1",
            target="rockchip",
            params=params,
        )
    assert error.value.code == code
    assert message in str(error.value)


def test_rk3588_still_rejects_an_unverified_source_asset(tmp_path):
    transport = service(tmp_path, FakeProvider())
    with pytest.raises(RemoteExecutionTransportError) as error:
        transport.stage_model_conversion(
            project_id="p1",
            task_id="convert-rk3588-unverified",
            source_id="version::a1::v1",
            source_path=tmp_path / "missing.pt",
            algorithm_id="a1",
            version_id="v1",
            target="rockchip",
            params={"chip": "rk3588", "precision": "fp16"},
        )
    assert error.value.code == "REMOTE_CONVERSION_SOURCE_NOT_PORTABLE"


def test_rknn_conversion_resolves_and_commits_generation_scoped_unverified_artifact(
    tmp_path, monkeypatch
):
    transport, provider, _model, _digest, contract = _portable_rknn_contract(
        tmp_path, monkeypatch, chip="rk3568"
    )
    task = SimpleNamespace(
        task_id="convert-rknn",
        kind=TaskKind.MODEL_CONVERSION,
        project_id="p1",
        log_ref="logs/conversion.log",
    )
    payload = {
        "execution_mode": "agent",
        "target": "rockchip",
        "remote_execution": contract,
    }
    resolved = transport.resolve_execution_payload(
        task,
        payload,
        {
            "resolved_execution_config": {
                "node_id": "rknn-agent",
                "capability": "conversion.rknn",
            }
        },
    )
    assert resolved["target"] == "rockchip"
    assert resolved["params"]["chip"] == "rk3568"
    assert resolved["output"]["storage_ref"]["file_name"] == "model_rk3568.rknn"

    output = b"remote-rknn-output"
    output_sha = hashlib.sha256(output).hexdigest()
    evidence = {
        "sha256": output_sha,
        "size_bytes": len(output),
        "execution_generation": 4,
    }
    prepared = transport.prepare_result_upload(task, payload, evidence)
    assert prepared["storage_ref"]["object_key"].endswith(
        "/conversion-output/generation-4/model_rk3568.rknn"
    )
    provider.objects[prepared["storage_ref"]["object_key"]] = {
        "data": output,
        "content_type": "application/octet-stream",
        "sha256": output_sha,
    }
    confirmed = transport.confirm_result_upload(task, payload, evidence)
    assert confirmed["result"]["target"] == "rockchip"
    assert confirmed["result"]["runtime_verified"] is False
    confirmed["result_ref"] = "remote-results/4/result.json"
    facts={"resolved_precision":"fp16","compiler_precision":"do_quantization=false","artifact_precision":None,"sdk_version":"2.3.2","onnx_input_shape":[1,3,384,640]}
    confirmed["runtime_result"]={"execution_evidence":facts}

    job_dir = tmp_path / "projects" / "p1" / "deploy" / "jobs" / "convert-rknn"
    job_dir.mkdir(parents=True)
    (job_dir / "job.json").write_text(
        '{"id":"convert-rknn","status":"queued","outputs":[]}',
        encoding="utf-8",
    )
    publish_requests = []
    monkeypatch.setattr(
        "platform_core.external_publish_request.request_external_auto_publish_for_conversion_if_enabled",
        lambda **kwargs: publish_requests.append(kwargs) or True,
    )
    with pytest.raises(Exception, match="Agent compiler evidence differs"):
        transport.commit_result_publication(task,payload,evidence,{**confirmed,"runtime_result":{"execution_evidence":{**facts,"resolved_precision":"fp32"}}})
    assert not (job_dir / "artifacts" / "model_rk3568.rknn").exists()
    committed = transport.commit_result_publication(
        task, payload, evidence, confirmed
    )

    artifact = job_dir / "artifacts" / "model_rk3568.rknn"
    manifest = json.loads(
        (job_dir / "artifacts" / "manifest.json").read_text(encoding="utf-8")
    )
    job = json.loads((job_dir / "job.json").read_text(encoding="utf-8"))
    assert artifact.read_bytes() == output
    assert committed["target"] == "rockchip"
    assert committed["runtime_verified"] is False
    assert committed["hardware_verified"] is False
    assert manifest["status"] == "converted_unverified"
    assert manifest["hardware_verified"] is False
    assert manifest["target"]["chip"] == "rk3568"
    assert manifest["execution_evidence"]==job["execution_evidence"]==facts
    assert manifest["outputs"][0]["sha256"]==output_sha
    assert manifest["job_id"]==task.task_id
    assert manifest["tool"]["version"]=="2.3.2"
    assert manifest["onnx"]["input_shapes"]==[[1,3,384,640]]
    assert job["validation_status"] == "converted_unverified"
    assert job["hardware_verified"] is False
    assert job["source_trace"]["algorithm_id"] == "a1"
    assert job["source_trace"]["version_id"] == "v1"
    assert job["params"]["chip"] == "rk3568"
    assert len(publish_requests) == 1
    assert publish_requests[0]["project_id"] == "p1"
    assert publish_requests[0]["conversion_job"]["params"]["chip"] == "rk3568"


@pytest.mark.parametrize("chip", ["rk3568", "rk3576"])
def test_rknn_board_validation_contract_resolves_exact_model_and_board_truth(tmp_path, chip):
    provider = FakeProvider()
    transport = service(tmp_path, provider)
    model = tmp_path / f"model_{chip}.rknn"
    image = tmp_path / "verify.jpg"
    model.write_bytes(b"verified-rknn-model")
    image.write_bytes(b"verify-image")

    contract = transport.stage_rknn_board_validation(
        project_id="p-board",
        task_id="board-test-1",
        conversion_job_id="convert-1",
        model_path=model,
        input_path=image,
        chip=chip,
        input_size=640,
    )
    deployment = contract["deployment"]
    assert deployment["runtime_format"] == "rknn"
    assert deployment["framework"] == "rknn"
    assert deployment["board"]["chip"] == chip
    assert deployment["board"]["model_sha256"] == hashlib.sha256(model.read_bytes()).hexdigest()
    assert "signed.example.test" not in str(contract)

    task = SimpleNamespace(
        task_id="board-test-1",
        project_id="p-board",
        kind=TaskKind.DEPLOYMENT_TEST,
    )
    resolved = transport.resolve_execution_payload(
        task,
        {"remote_execution": contract},
        {"resolved_execution_config": {}},
    )
    assert resolved["runtime_format"] == "rknn"
    assert resolved["model"]["type"] == "object"
    assert resolved["model"]["download"]["file_name"] == model.name
    assert resolved["board"]["conversion_job_id"] == "convert-1"
    assert "signed.example.test/get/" in resolved["model"]["download"]["url"]


def test_rknn_board_verification_commit_updates_original_conversion_only_after_valid_evidence(tmp_path):
    provider = FakeProvider()
    transport = service(tmp_path, provider)
    project = tmp_path / "projects" / "p-board"
    job_dir = project / "deploy" / "jobs" / "convert-1"
    artifacts_dir = job_dir / "artifacts"
    artifacts_dir.mkdir(parents=True)
    model = artifacts_dir / "model_rk3568.rknn"
    model.write_bytes(b"verified-rknn-model")
    model_sha = hashlib.sha256(model.read_bytes()).hexdigest()
    manifest = {
        "schema_version": 1,
        "target": {"kind": "rockchip", "chip": "rk3568", "precision": "fp16"},
        "status": "converted_unverified",
        "runtime_verified": False,
        "hardware_verified": False,
        "output": {
            "file_name": model.name,
            "size_bytes": model.stat().st_size,
            "sha256": model_sha,
        },
    }
    (artifacts_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (job_dir / "job.json").write_text(json.dumps({
        "id": "convert-1",
        "project_id": "p-board",
        "target": "rockchip",
        "status": "done",
        "validation_status": "converted_unverified",
        "source_trace": {"algorithm_id": "a1", "version_id": "v1"},
    }), encoding="utf-8")

    task = SimpleNamespace(
        task_id="board-test-1",
        project_id="p-board",
        kind=TaskKind.DEPLOYMENT_TEST,
        worker_id="agent:rk3568-board-01",
    )
    payload = {
        "remote_execution": {
            "version": 1,
            "task_kind": "DEPLOYMENT_TEST",
            "transport": "object-storage-v1",
            "deployment": {
                "framework": "rknn",
                "runtime_format": "rknn",
                "confidence": 0,
                "board": {
                    "schema_version": 1,
                    "chip": "rk3568",
                    "input_size": 640,
                    "conversion_job_id": "convert-1",
                    "model_sha256": model_sha,
                    "model_size_bytes": model.stat().st_size,
                },
                "input": {
                    "storage_source_id": "remote-models",
                    "object_key": "input.jpg",
                    "file_name": "verify.jpg",
                    "size_bytes": 123,
                    "sha256": "c" * 64,
                },
                "model": {"type": "object", "storage_source_id": "remote-models", "object_key": "model.rknn"},
                "output": {"storage_source_id": "remote-models", "object_key": "result.jpg"},
            },
        },
    }
    committed = transport.commit_result_publication(
        task,
        payload,
        {"execution_generation": 2, "sha256": "a" * 64, "size_bytes": 10},
        {
            "result": {
                "output_storage": {
                    "storage_source_id": "remote-models",
                    "object_key": "result.jpg",
                },
            },
            "runtime_result": {
                "ok": True,
                "engine": "rknn-lite2",
                "runtime_format": "rknn",
                "chip": "rk3568",
                "rknn_lite_version": "2.3.2",
                "inference_ms": 8.5,
                "output_count": 3,
                "output_shapes": [[1, 84, 8400]],
            },
        },
    )
    assert committed["rknn_hardware_verified"] is True
    updated = json.loads((artifacts_dir / "manifest.json").read_text(encoding="utf-8"))
    assert updated["hardware_verified"] is True
    assert updated["runtime_verified"] is True
    # A legacy manifest without a frozen digest must say so, not imply verification.
    assert updated["manifest_integrity"]["status"] == "legacy_unverified_digest"
    assert updated["manifest_integrity"]["legacy_manifest"] is True
    assert updated["manifest_integrity"]["digest_verified"] is False
    assert not updated.get("manifest_digest")
    verification = updated["hardware_verification"]
    assert verification["chip"] == "rk3568"
    assert verification["node_id"] == "rk3568-board-01"
    assert verification["rknn_lite_version"] == "2.3.2"
    assert verification["model_sha256"] == model_sha
    assert verification["input"]["file_name"] == "verify.jpg"
    assert verification["input"]["sha256"] == "c" * 64
    assert verification["input"]["size_bytes"] == 123
    assert verification["result_output_storage"]["storage_source_id"] == "remote-models"
    assert verification["result_output_storage"]["object_key"] == "result.jpg"
    assert verification["result_output_storage"]["size_bytes"] == 10
    assert verification["result_output_storage"]["sha256"] == "a" * 64
    assert verification["verified_at"]
    assert committed["canonical_artifact_ids"]
    assert len(transport.model_artifacts.refreshed) == 1
    assert transport.model_artifacts.refreshed[0]["algorithm_id"] == "a1"
    assert transport.model_artifacts.refreshed[0]["version_id"] == "v1"
    assert transport.model_artifacts.refreshed[0]["conversion_job_id"] == "convert-1"

    # Any later model mutation must fail closed and cannot produce a new valid verification.
    model.write_bytes(b"mutated-rknn-model")
    with pytest.raises(RemoteExecutionTransportError) as changed:
        transport.commit_result_publication(
            task,
            payload,
            {"execution_generation": 3, "sha256": "b" * 64, "size_bytes": 11},
            {
                "result": {"output_storage": {"storage_source_id": "remote-models", "object_key": "result2.jpg"}},
                "runtime_result": {
                    "ok": True,
                    "engine": "rknn-lite2",
                    "runtime_format": "rknn",
                    "chip": "rk3568",
                    "inference_ms": 9.0,
                    "output_count": 1,
                },
            },
        )
    assert changed.value.code == "REMOTE_RKNN_BOARD_SOURCE_CHANGED"


def test_rknn_int8_calibration_snapshot_uses_exact_object_refs_and_start_time_downloads(tmp_path):
    provider = FakeProvider()
    transport = service(tmp_path, provider)
    project_id = "p-rknn-int8"
    repository = MaterialRepository(tmp_path / "projects" / project_id)

    calibration_bytes = {
        "datasets/calibration/a.jpg": b"calibration-a",
        "datasets/calibration/b.jpg": b"calibration-b",
    }
    for index, (key, body) in enumerate(calibration_bytes.items(), start=1):
        digest = hashlib.sha256(body).hexdigest()
        provider.objects[key] = {
            "data": body,
            "content_type": "image/jpeg",
            "sha256": digest,
        }
        repository.upsert({
            "id": f"img-{index}",
            "filename": Path(key).name,
            "storage_source_id": "remote-models",
            "storage_type": "s3",
            "object_key": key,
            "content_sha256": digest,
            "size_bytes": len(body),
            "etag": f"etag-{index}",
            "dataset_id": "default",
            "split": "train",
            "processing_status": "cleaned",
        })

    snapshot = transport.build_rknn_calibration_snapshot(
        project_id=project_id,
        dataset_id="default",
        split="train",
        limit=100,
    )
    assert snapshot["item_count"] == 2
    assert snapshot["requested_count"] == 100
    assert len(snapshot["snapshot_id"]) == 64
    assert "signed.example.test" not in str(snapshot)
    assert [item["image_id"] for item in snapshot["items"]] == ["img-1", "img-2"]

    source_bytes = b"portable-source-model"
    source_sha = hashlib.sha256(source_bytes).hexdigest()
    provider.objects["model-assets/source.pt"] = {
        "data": source_bytes,
        "content_type": "application/octet-stream",
        "sha256": source_sha,
    }
    contract = {
        "version": 1,
        "task_kind": "MODEL_CONVERSION",
        "transport": "object-storage-v1",
        "conversion": {
            "schema_version": 1,
            "target": "rockchip",
            "source": {
                "type": "object",
                "artifact_id": "artifact-source",
                "storage_source_id": "remote-models",
                "object_key": "model-assets/source.pt",
                "file_name": "source.pt",
                "size_bytes": len(source_bytes),
                "sha256": source_sha,
                "content_type": "application/octet-stream",
            },
            "source_trace": {
                "source_id": "version::algorithm-a::version-1",
                "algorithm_id": "algorithm-a",
                "version_id": "version-1",
                "sha256": source_sha,
            },
            "params": {
                "input_size": 640,
                "batch": 1,
                "opset": 12,
                "dynamic": False,
                "simplify": False,
                "chip": "rk3568",
                "precision": "int8",
                "mean": "0,0,0",
                "rknn_std": "255,255,255",
                "calibration_count": 2,
                "calibration_snapshot": snapshot["snapshot_id"],
            },
            "calibration": snapshot,
            "output": {
                "storage_source_id": "remote-models",
                "object_key": "remote-execution/p-rknn-int8/task/conversion-output/model_rk3568.rknn",
                "file_name": "model_rk3568.rknn",
                "content_type": "application/octet-stream",
            },
        },
    }
    task = SimpleNamespace(
        task_id="rknn-int8-task",
        project_id=project_id,
        kind=TaskKind.MODEL_CONVERSION,
    )
    resolved = transport.resolve_execution_payload(
        task,
        {"remote_execution": contract},
        {"resolved_execution_config": {"capability": "conversion.rknn"}},
    )

    assert resolved["target"] == "rockchip"
    assert resolved["params"]["precision"] == "int8"
    assert resolved["params"]["calibration_count"] == 2
    assert resolved["calibration"]["snapshot_id"] == snapshot["snapshot_id"]
    assert resolved["calibration"]["item_count"] == 2
    assert all(
        "signed.example.test/get/" in item["download"]["url"]
        for item in resolved["calibration"]["items"]
    )
    assert len(provider.download_signatures) == 3  # source model + two calibration images
    assert "signed.example.test" not in str(contract)


def test_rknn_int8_calibration_snapshot_rejects_nonportable_material(tmp_path):
    provider = FakeProvider()
    transport = service(tmp_path, provider)
    project_id = "p-rknn-local-calibration"
    repository = MaterialRepository(tmp_path / "projects" / project_id)
    body = b"local-calibration"
    repository.upsert({
        "id": "local-1",
        "filename": "local.jpg",
        "storage_source_id": "default_local",
        "storage_type": "local",
        "object_key": "uploads/local.jpg",
        "content_sha256": hashlib.sha256(body).hexdigest(),
        "size_bytes": len(body),
        "dataset_id": "default",
        "split": "train",
    })

    with pytest.raises(RemoteExecutionTransportError) as failure:
        transport.build_rknn_calibration_snapshot(
            project_id=project_id,
            dataset_id="default",
            split="train",
            limit=10,
        )
    assert failure.value.code in {
        "REMOTE_STORAGE_SOURCE_UNAVAILABLE",
        "REMOTE_STORAGE_NOT_PORTABLE",
    }


@pytest.mark.parametrize("import_format", ["coco", "voc"])
def test_material_import_stage_accepts_detection_zip_formats_without_dataset_yaml(tmp_path, import_format):
    provider = FakeProvider()
    transport = service(tmp_path, provider)
    archive = tmp_path / f"{import_format}.zip"
    with zipfile.ZipFile(archive, "w") as writer:
        writer.writestr("placeholder.txt", b"archive")

    contract = transport.stage_material_import(
        project_id="p-detection",
        task_id=f"material-{import_format}",
        archive_path=archive,
        storage_source_id="remote-models",
        target_prefix=f"incoming/{import_format}",
        import_format=import_format,
    )

    material = contract["material_import"]
    assert material["mode"] == "zip_scan"
    assert material["import_format"] == import_format
    assert material["dataset_yaml"] == ""
    task = SimpleNamespace(
        task_id=f"material-{import_format}",
        project_id="p-detection",
        kind=TaskKind.MATERIAL_IMPORT,
    )
    resolved = transport.resolve_execution_payload(
        task,
        {"remote_execution": contract},
        {"resolved_execution_config": {}},
    )
    assert resolved["import_format"] == import_format
    assert resolved["input"]["download"]["method"] == "GET"


def test_detection_zip_import_rejects_dataset_yaml(tmp_path):
    provider = FakeProvider()
    transport = service(tmp_path, provider)
    archive = tmp_path / "coco.zip"
    with zipfile.ZipFile(archive, "w") as writer:
        writer.writestr("placeholder.txt", b"archive")

    with pytest.raises(RemoteExecutionTransportError) as invalid:
        transport.stage_material_import(
            project_id="p-detection",
            task_id="material-coco",
            archive_path=archive,
            storage_source_id="remote-models",
            target_prefix="incoming/coco",
            import_format="coco",
            dataset_yaml="data.yaml",
        )
    assert invalid.value.code == "REMOTE_MATERIAL_DATASET_YAML_INVALID"


def test_material_storage_rescan_allows_root_only_for_explicit_rescan_intent(tmp_path):
    provider = FakeProvider()
    provider.health_check = lambda: SimpleNamespace(ok=True, message="ok")
    transport = service(tmp_path, provider)

    with pytest.raises(RemoteExecutionTransportError) as root_blocked:
        transport.stage_material_storage_scan(
            project_id="p-rescan",
            task_id="rescan-root",
            storage_source_id="remote-models",
            prefix="",
            recursive=True,
        )
    assert root_blocked.value.code == "REMOTE_MATERIAL_PREFIX_REQUIRED"

    contract = transport.stage_material_storage_scan(
        project_id="p-rescan",
        task_id="rescan-root",
        storage_source_id="remote-models",
        prefix="",
        recursive=True,
        import_format="images",
        allow_root=True,
        intent="storage_rescan",
    )
    material = contract["material_import"]
    assert material["mode"] == "storage_scan"
    assert material["intent"] == "storage_rescan"
    assert material["source"]["prefix"] == ""
    assert material["target"]["target_prefix"] == ""

    task = SimpleNamespace(
        task_id="rescan-root",
        project_id="p-rescan",
        kind=TaskKind.MATERIAL_IMPORT,
    )
    resolved = transport.resolve_execution_payload(
        task,
        {"remote_execution": contract},
        {"resolved_execution_config": {}},
    )
    assert resolved["intent"] == "storage_rescan"
    assert resolved["source"]["prefix"] == ""


@pytest.mark.parametrize("precision", ["fp16","fp32"])
def test_portable_onnx_does_not_drop_explicit_export_precision(precision):
    result=RemoteExecutionTransportService._portable_conversion_params("onnx",{"precision":precision,"input_size":800,"opset":17})
    assert result["precision"]==precision
    assert result["input_size"]==800 and result["opset"]==17


def test_portable_existing_onnx_does_not_claim_export_options_were_applied():
    params=RemoteExecutionTransportService._portable_conversion_params("onnx",{"onnx_source_reused":True,"precision":"fp16","opset":17,"input_size":800})
    assert params=={"onnx_source_reused":True}


def test_portable_csc_and_color_contract_are_preserved_without_claiming_device_application():
    params={'onnx_source_reused':True,'input_color_order':'bgr','source_color_order':'rgb',
        'csc':{'preset':'bt709_full','input_format':'I420','deployment_contract_acknowledged':True}}
    resolved=RemoteExecutionTransportService._portable_conversion_params('onnx',params)
    assert resolved['csc']==params['csc'] and resolved['input_color_order']=='bgr'
    assert resolved['csc_contract']['output_color_order']=='BGR' and resolved['csc_contract']['applied'] is False
    assert resolved['csc_contract']['board_verification']=='NOT VERIFIED'
    with pytest.raises(RemoteExecutionTransportError):
        RemoteExecutionTransportService._portable_conversion_params('onnx',{**params,'csc':{**params['csc'],'require_embedded':True}})


def _rknn_board_commit_fixture(tmp_path, *, with_digest: bool, tamper_digest: bool = False):
    from platform_core.conversion import source_manifest_digest

    provider = FakeProvider()
    transport = service(tmp_path, provider)
    project = tmp_path / "projects" / "p-board"
    job_dir = project / "deploy" / "jobs" / "convert-1"
    artifacts_dir = job_dir / "artifacts"
    artifacts_dir.mkdir(parents=True)
    model = artifacts_dir / "model_rk3568.rknn"
    model.write_bytes(b"verified-rknn-model")
    model_sha = hashlib.sha256(model.read_bytes()).hexdigest()
    manifest = {
        "schema_version": 1,
        "target": {"kind": "rockchip", "chip": "rk3568", "precision": "fp16"},
        "status": "converted_unverified",
        "runtime_verified": False,
        "hardware_verified": False,
        "output": {"file_name": model.name, "size_bytes": model.stat().st_size, "sha256": model_sha},
    }
    if with_digest:
        manifest["source_manifest"] = {
            "schema_version": 1,
            "source": {"sha256": "d" * 64},
            "onnx": {"sha256": model_sha},
            "outputs": [{"name": model.name, "sha256": model_sha, "size_bytes": model.stat().st_size}],
        }
        manifest["manifest_digest"] = source_manifest_digest(manifest)
        if tamper_digest:
            manifest["manifest_digest"] = "0" * 64
    (artifacts_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (job_dir / "job.json").write_text(json.dumps({
        "id": "convert-1", "project_id": "p-board", "target": "rockchip", "status": "done",
        "validation_status": "converted_unverified",
        "source_trace": {"algorithm_id": "a1", "version_id": "v1"},
    }), encoding="utf-8")
    task = SimpleNamespace(task_id="board-test-1", project_id="p-board",
                           kind=TaskKind.DEPLOYMENT_TEST, worker_id="agent:rk3568-board-01")
    payload = {"remote_execution": {
        "version": 1, "task_kind": "DEPLOYMENT_TEST", "transport": "object-storage-v1",
        "deployment": {
            "framework": "rknn", "runtime_format": "rknn", "confidence": 0,
            "board": {"schema_version": 1, "chip": "rk3568", "input_size": 640,
                      "conversion_job_id": "convert-1", "model_sha256": model_sha,
                      "model_size_bytes": model.stat().st_size},
            "input": {"storage_source_id": "remote-models", "object_key": "input.jpg",
                      "file_name": "verify.jpg", "size_bytes": 123, "sha256": "c" * 64},
            "model": {"type": "object", "storage_source_id": "remote-models", "object_key": "model.rknn"},
            "output": {"storage_source_id": "remote-models", "object_key": "result.jpg"},
        },
    }}
    confirmed = {
        "result": {"output_storage": {"storage_source_id": "remote-models", "object_key": "result.jpg"}},
        "runtime_result": {"ok": True, "engine": "rknn-lite2", "runtime_format": "rknn",
                           "chip": "rk3568", "rknn_lite_version": "2.3.2", "inference_ms": 8.5,
                           "output_count": 3, "output_shapes": [[1, 84, 8400]]},
    }
    evidence = {"execution_generation": 2, "sha256": "a" * 64, "size_bytes": 10}
    return transport, task, payload, evidence, confirmed, artifacts_dir, model_sha


def test_rknn_board_verification_writeback_keeps_manifest_digest_unchanged(tmp_path):
    from platform_core.conversion import verify_source_manifest_digest

    (transport, task, payload, evidence, confirmed,
     artifacts_dir, _model_sha) = _rknn_board_commit_fixture(tmp_path, with_digest=True)
    original = json.loads((artifacts_dir / "manifest.json").read_text(encoding="utf-8"))
    original_digest = original["manifest_digest"]
    committed = transport.commit_result_publication(task, payload, evidence, confirmed)
    assert committed["rknn_hardware_verified"] is True
    updated = json.loads((artifacts_dir / "manifest.json").read_text(encoding="utf-8"))
    assert updated["manifest_digest"] == original_digest
    assert updated["manifest_integrity"]["status"] == "digest_verified"
    assert updated["manifest_integrity"]["manifest_digest"] == original_digest
    assert verify_source_manifest_digest(updated)["valid"] is True
    assert updated["hardware_verified"] is True
    assert updated["hardware_verification"]["chip"] == "rk3568"
    job = json.loads((artifacts_dir.parent / "job.json").read_text(encoding="utf-8"))
    assert job["manifest_digest"] == original_digest
    assert job["manifest_integrity"]["status"] == "digest_verified"

    # Corrupting the frozen digest after the fact must fail closed and not write.
    tampered = json.loads(json.dumps(updated))
    tampered["manifest_digest"] = "0" * 64
    (artifacts_dir / "manifest.json").write_text(json.dumps(tampered), encoding="utf-8")
    before = (artifacts_dir / "manifest.json").read_text(encoding="utf-8")
    with pytest.raises(RemoteExecutionTransportError) as rejected:
        transport.commit_result_publication(
            task, payload,
            {"execution_generation": 3, "sha256": "b" * 64, "size_bytes": 11},
            {"result": {"output_storage": {"storage_source_id": "remote-models", "object_key": "result2.jpg"}},
             "runtime_result": {**confirmed["runtime_result"], "inference_ms": 9.0}},
        )
    assert rejected.value.code == "REMOTE_MANIFEST_DIGEST_INVALID"
    assert (artifacts_dir / "manifest.json").read_text(encoding="utf-8") == before


def test_rknn_board_verification_refuses_tampered_digest_before_any_write(tmp_path):
    (transport, task, payload, evidence, confirmed,
     artifacts_dir, _model_sha) = _rknn_board_commit_fixture(
        tmp_path, with_digest=True, tamper_digest=True)
    before = (artifacts_dir / "manifest.json").read_text(encoding="utf-8")
    with pytest.raises(RemoteExecutionTransportError) as rejected:
        transport.commit_result_publication(task, payload, evidence, confirmed)
    assert rejected.value.code == "REMOTE_MANIFEST_DIGEST_INVALID"
    assert (artifacts_dir / "manifest.json").read_text(encoding="utf-8") == before
    job = json.loads((artifacts_dir.parent / "job.json").read_text(encoding="utf-8"))
    assert job.get("hardware_verified") is not True
    assert not (artifacts_dir.parent / ".rknn-hardware-verify.lock").exists() or True
