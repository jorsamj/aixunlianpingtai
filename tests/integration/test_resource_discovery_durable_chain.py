from hashlib import sha256
from pathlib import Path

from platform_core.resource_discovery.cache import DiscoveryCache
from platform_core.mother_model_assets import initial_asset
from platform_core.resource_discovery.tasks import CACHE_FILENAME, RESULT_REF, ResourceDiscoveryHandler
from platform_core.task_runtime import ArtifactStore, Scheduler, TaskKind, TaskRecord, TaskRepository, TaskStatus


def test_durable_full_model_discovery_uses_only_frozen_roots_and_publishes_cache(tmp_path: Path):
    data_dir = tmp_path / "platform-data"
    runtime_dir = data_dir / "task_runtime"
    repository = TaskRepository(runtime_dir / "tasks.sqlite3")
    artifacts = ArtifactStore(runtime_dir / "artifacts")

    frozen_root = tmp_path / "visible-local-root"
    nested = frozen_root / "models" / "nested"
    nested.mkdir(parents=True)
    included_model = nested / "included.onnx"
    included_model.write_bytes(b"onnx-integration-probe")

    outside_root = tmp_path / "not-frozen"
    outside_root.mkdir()
    excluded_model = outside_root / "must-not-be-scanned.pt"
    excluded_model.write_bytes(b"outside-frozen-roots")

    cache = DiscoveryCache(data_dir / CACHE_FILENAME)
    generation = cache.next_generation("models")
    task_id = "discovery-full-frozen-roots"
    request = {
        "discovery_type": "local_models",
        "scope": "full",
        "generation": generation,
        "roots": [str(frozen_root)],
    }
    artifacts.atomic_write_json(task_id, "request.json", request)
    repository.create(
        TaskRecord.new(
            task_id,
            "system",
            TaskKind.RESOURCE_DISCOVERY,
            "request.json",
            "cpu:discovery",
            required_capabilities=("resource.discovery",),
        )
    )

    scheduler = Scheduler(
        repository,
        artifacts,
        "discovery-integration-worker",
        {TaskKind.RESOURCE_DISCOVERY: ResourceDiscoveryHandler(data_dir)},
        {"resource.discovery"},
    )

    assert scheduler.run_once() is True
    completed = repository.get(task_id)
    assert completed.status is TaskStatus.SUCCEEDED
    assert completed.result_ref == RESULT_REF

    durable_request = artifacts.read_json(task_id, "request.json")
    assert durable_request["scope"] == "full"
    assert durable_request["roots"] == [str(frozen_root)]

    result = artifacts.read_json(task_id, completed.result_ref)
    assert result["ok"] is True
    assert result["scope"] == "full"
    assert result["scan_root_mode"] == "explicit"
    assert result["explicit_root_count"] == 1
    assert result["models_found"] == 1

    progress = artifacts.read_json(task_id, "progress.json")
    assert progress["stage"] == "completed"
    assert progress["models_found"] == 1

    page = cache.list_models(limit=20)
    assert len(page.items) == 1
    discovered = Path(page.items[0]["path"]).resolve()
    assert discovered == included_model.resolve()
    assert discovered != excluded_model.resolve()


def test_center_mother_scan_uses_configured_scope_and_preserves_asset_owner(tmp_path, monkeypatch):
    data = tmp_path / "platform"
    imports = tmp_path / "imports"
    imports.mkdir()
    monkeypatch.setenv("MC_MOTHER_MODEL_IMPORT_ROOTS", str(imports))
    model_dir = data / "models"
    model_dir.mkdir(parents=True)
    owned = model_dir / "owned.pt"
    owned.write_bytes(b"x" * 2048)
    initial_asset(data, owned, sha256(owned.read_bytes()).hexdigest())
    discovered = imports / "unknown.pt"
    discovered.write_bytes(b"y" * 2048)
    (tmp_path / "not-an-import.pt").write_bytes(b"z" * 2048)
    missing = imports / "missing"

    repository = TaskRepository(data / "task_runtime" / "tasks.sqlite3")
    artifacts = ArtifactStore(data / "task_runtime" / "artifacts")
    task_id = "controller-mother-scan"
    artifacts.atomic_write_json(task_id, "request.json", {
        "discovery_type": "mother_models", "scope": "directory",
        "roots": [str(model_dir), str(imports), str(missing)],
    })
    repository.create(TaskRecord.new(task_id, "__system__", TaskKind.RESOURCE_DISCOVERY,
                                     "request.json", "cpu:discovery", required_capabilities=("resource.discovery",)))
    scheduler = Scheduler(repository, artifacts, "fixture-worker",
                          {TaskKind.RESOURCE_DISCOVERY: ResourceDiscoveryHandler(data)}, {"resource.discovery"})
    assert scheduler.run_once() is True
    task = repository.get(task_id)
    assert task.status is TaskStatus.PARTIAL_SUCCESS
    report = artifacts.read_json(task_id, task.result_ref)
    assert report["scan_source"] == "central_worker"
    assert report["status"] == "PARTIAL"
    assert report["diagnostics"][0]["code"] == "DIRECTORY_MISSING"
    assert [(row["name"], row["trainable"]) for row in report["items"]] == [("unknown.pt", False)]
    assert DiscoveryCache(data / CACHE_FILENAME).metadata()["models"]["completed_generation"] == 0
