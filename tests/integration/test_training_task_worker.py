import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

from PIL import Image
import pytest

from platform_core.algorithms import list_algorithms
from platform_core.task_runtime import ArtifactStore, Scheduler, TaskKind, TaskRecord, TaskRepository, TaskStatus
from platform_core.storage import StorageSourceRepository
from platform_core.remote_training_tasks import TrainingPrepareHandler, RemoteTrainingPreparationError
import platform_core.training_tasks as training_tasks_module
from platform_core.training_tasks import TrainingHandler
from platform_core.task_runtime.payload_publications import VERSION_REF, EVIDENCE_REF


@pytest.mark.parametrize('selection_reference',[False,True])
def test_training_prepare_then_handler_runs_and_commits_verified_result(tmp_path: Path, monkeypatch, selection_reference):
    data_dir = tmp_path / "data"
    project_id = "project-one"
    # CI has no local Torch/Ultralytics training runtime. This test verifies the
    # durable freeze/READY chain, so the environment import probe is stubbed the
    # same way the existing pre-create probe is; the local environment gate has
    # its own contract test (tests/api/test_training_request.py).
    import platform_core.training_runtime_check as runtime_owner

    monkeypatch.setattr(
        runtime_owner, "verify_training_runtime", lambda *args, **kwargs: "ci-runtime-double",
    )
    project = data_dir / "projects" / project_id
    (project / "uploads").mkdir(parents=True)
    (project / "annotations").mkdir()
    (project / "jobs").mkdir()
    (project / "models").mkdir()
    from platform_core import mother_model_assets

    mother_path = project / "models" / "mother.pt"
    mother_path.write_bytes(b"verified-mother-model")
    mother_sha = hashlib.sha256(mother_path.read_bytes()).hexdigest()
    mother_asset = mother_model_assets.initial_asset(
        data_dir, mother_path, mother_sha, source="upload",
    )
    mother_model_assets.put_asset(data_dir, {
        "asset_id": mother_asset["asset_id"], "name": mother_path.name,
        "path": str(mother_path.resolve()), "size_bytes": mother_path.stat().st_size,
        "sha256": mother_sha, "validation_status": "VERIFIED", "trainable": True,
        "public_mother_eligible": True, "algorithm_scope": None,
        "public_mother_code": "", "public_mother_detail": "",
    })
    (project / "meta.json").write_text(
        json.dumps({"id": project_id, "labels": ["fire"], "label_meta": [{"code": "fire", "class_id": 0}]}),
        encoding="utf-8",
    )
    images = []
    external_root = tmp_path / "external-materials"
    (external_root / "incoming").mkdir(parents=True)
    for index in range(8):
        image_id = f"image-{index}"
        stored_name = f"{image_id}.jpg"
        image_path = project / "uploads" / stored_name
        Image.new("RGB", (64, 64), (index * 10, 10, 10)).save(image_path, format="JPEG")
        boxes = [{"label": "fire", "class_id": 0, "x1": 5, "y1": 5, "x2": 40, "y2": 40}]
        images.append(
            {
                "id": image_id,
                "dataset_id": "pool",
                "stored_name": stored_name,
                "width": 64,
                "height": 64,
                "size_bytes": image_path.stat().st_size,
                "content_sha256": hashlib.sha256(image_path.read_bytes()).hexdigest(),
                "group_id": image_id,
                "processing_status": "processed",
                "annotated": True,
            }
        )
        if index in {1, 4}:
            external_path = external_root / "incoming" / stored_name
            image_path.replace(external_path)
            images[-1].update(
                {
                    "storage_source_id": "external_local",
                    "storage_type": "local",
                    "object_key": f"incoming/{stored_name}",
                }
            )
        (project / "annotations" / f"{image_id}.json").write_text(
            json.dumps({"image_id": image_id, "boxes": boxes}), encoding="utf-8"
        )
    (project / "images.json").write_text(json.dumps(images), encoding="utf-8")
    (project / "algorithms.json").write_text(
        json.dumps([{
            "id": "algorithm-one", "name": "fire",
            "source_type": "EXTERNAL_IMPORT" if selection_reference else "LOCAL",
            "versions": [],
        }]), encoding="utf-8"
    )
    StorageSourceRepository(data_dir / "storage" / "storage_sources.sqlite3").create(
        {
            "id": "external_local",
            "name": "External local",
            "type": "local",
            "config": {"root": str(external_root)},
        }
    )

    runtime = data_dir / "task_runtime"
    repository = TaskRepository(runtime / "tasks.sqlite3")
    artifacts = ArtifactStore(runtime / "artifacts")
    payload = {
        "schema_version": 4,
        "framework": "ultralytics",
        "target": "local",
        "training_input_state": "PREPARING",
        "training_prepare_task_id": "trainprep_task-one",
        "algorithm_asset_id": "algorithm-one",
        "model": str(mother_path),
        "split_mode": "random_test_from_training_pool",
        "train_image_ids": [f"image-{index}" for index in range(7)],
        "test_image_ids": [],
        "train_labels": ["fire"],
        "experiment_percent": 25,
        "validation_percent": 20,
        "seed": 7,
        "epochs": 1,
        "imgsz": 64,
        "batch": 2,
        "gpu_policy": "auto",
        "device": "cpu",
        "eval_metric": "map50",
        "continue_threshold": 0.60,
        "stop_threshold": 0.90,
        "label_contract": {
            "schema_version": 1,
            "algorithm_id": "algorithm-one",
            "effective_label_codes": ["fire"],
            "effective_label_schema": [
                {"code": "fire", "class_id": 0, "canonical_project_class_id": 0}
            ],
            "base_training_mode": "mother_model_init",
            "strict_resume": False,
            "optimizer_state_resumed": False,
        },
    }
    if selection_reference:
        from platform_core.training_selection_reference import freeze_selection,selection_context
        context=selection_context(data_dir,project_id,payload)
        receipt=freeze_selection(data_dir,context,payload['train_image_ids'])
        payload['train_selection_ref']=receipt['selection_ref']
    artifacts.atomic_write_json("task-one", "payload.json", payload)
    repository.create(
        TaskRecord.new(
            "task-one",
            project_id,
            TaskKind.TRAINING,
            "payload.json",
            "training:cpu",
            required_capabilities=("training.input.ready",),
        )
    )
    artifacts.atomic_write_json(
        "trainprep_task-one",
        "payload.json",
        {"schema_version": 2, "training_task_id": "task-one", "project_id": project_id},
    )
    repository.create(
        TaskRecord.new(
            "trainprep_task-one",
            project_id,
            TaskKind.TRAINING_PREPARE,
            "payload.json",
            f"training-prepare:{project_id}",
            required_capabilities=("training.prepare",),
        )
    )

    observed_argv = {}

    def fake_runner(context, argv, job_file):
        observed_argv["value"] = list(argv)
        # This fixture simulates a fully completed independent Test. Its
        # claimed image_count must come from the *frozen materialized cohort*,
        # not a guessed count or the mutable project's current materials.
        test_bundle = context.artifacts.read_json(
            context.task.task_id, "work/bundle/manifest.json",
        )
        test_count = len(test_bundle["splits"]["test"])
        assert test_count == 2
        model = project / "models" / "fake-trained.pt"
        model.parent.mkdir(parents=True, exist_ok=True)
        model.write_bytes(b"verified-model")
        job = json.loads(job_file.read_text(encoding="utf-8"))
        job.update(
            {
                "status": "done",
                "artifact_verified": True,
                "verified_models": [str(model)],
                "best_path": str(model),
                "training_outcome": "completed",
                "finished_at": "2026-09-15T01:02:03+00:00",
                "training_report": {
                    "metrics": {"metrics/mAP50(B)": 0.75},
                    "test_result": {
                        "status": "succeeded",
                        "image_count": test_count,
                        "metrics": {
                            "metrics/precision(B)": 0.80,
                            "metrics/recall(B)": 0.78,
                            "metrics/mAP50(B)": 0.75,
                            "metrics/mAP50-95(B)": 0.55,
                        },
                        "per_class": [],
                        "weak_labels": [],
                        "error_samples": [],
                    },
                },
            }
        )
        job_file.write_text(json.dumps(job), encoding="utf-8")
        return job

    # This integration owns Durable TrainingHandler snapshot/materialization/finalization
    # truth. Device-runtime probing has its own focused tests and would otherwise
    # require installing the full Torch runtime in this lightweight CI job.
    monkeypatch.setattr(
        training_tasks_module,
        "validate_training_device",
        lambda _python, device: {
            "requested_device": device,
            "assigned_device": device,
            "actual_device": device,
            "torch_version": "test-runtime",
            "cuda_available": False,
            "gpus": [],
        },
    )

    prepare_handler = TrainingPrepareHandler(data_dir)

    def fake_resource_resolution(context, target, prepared_payload, bundle, selected_images, split_manifest):
        resolved = {
            "schema_version": 1,
            "resource_strategy": "auto",
            "resolved_batch": 2,
            "resolved_workers": 0,
            "resolved_cache": False,
        }
        context.artifacts.atomic_write_json(target.task_id, "resolved-resources.json", resolved)
        context.artifacts.atomic_write_json(
            target.task_id,
            "resource-context.json",
            {
                "train_image_count": split_manifest.counts["train"],
                "decoded_dataset_bytes": len(selected_images) * (64 ** 2) * 3,
            },
        )
        return {
            **prepared_payload,
            "resolved_resources": resolved,
            "resolved_batch": 2,
            "resolved_workers": 0,
            "resolved_cache": False,
        }

    monkeypatch.setattr(prepare_handler, "_resolve_local_resources", fake_resource_resolution)
    prepare_scheduler = Scheduler(
        repository,
        artifacts,
        "training-prepare-test",
        {TaskKind.TRAINING_PREPARE: prepare_handler},
        {"training.prepare"},
    )
    assert prepare_scheduler.run_once() is True
    prepared = repository.get("task-one")
    assert prepared is not None and prepared.status is TaskStatus.QUEUED, prepared.error if prepared else "missing parent"
    ready_match = VERSION_REF.fullmatch(prepared.payload_ref)
    assert ready_match is not None
    prepared_payload = artifacts.read_json(prepared.task_id, prepared.payload_ref)
    assert prepared_payload["training_input_state"] == "READY"
    # READY must extend the committed freeze, never the mutable creation input.
    ready_receipt = artifacts.read_payload_publication_receipt(prepared.task_id, ready_match['operation'])
    assert ready_receipt.identity.data['phase'] == 'training.ready'
    assert ready_receipt.version.payload_ref == prepared.payload_ref
    freeze_ref = ready_receipt.identity.data['expected_payload_ref']
    freeze_match = VERSION_REF.fullmatch(freeze_ref)
    assert freeze_match is not None
    freeze_receipt = artifacts.read_payload_publication_receipt(prepared.task_id, freeze_match['operation'])
    assert freeze_receipt.identity.data['phase'] == 'training.freeze'
    assert freeze_receipt.version.payload_ref == freeze_ref
    assert freeze_receipt.identity.data['expected_payload_ref'] == 'payload.json'
    frozen_payload = artifacts.read_json(prepared.task_id, freeze_ref)
    for field in ('input_freeze_id', 'snapshot_id', 'dataset_revision_id', 'input_freeze_ref',
                  'snapshot_ref', 'dataset_revision_ref', 'history_admission', 'label_contract',
                  'train_image_ids', 'test_image_ids'):
        assert prepared_payload[field] == frozen_payload[field]
    evidence_refs = {field: prepared_payload[field] for field in
                     ('input_freeze_ref', 'snapshot_ref', 'dataset_revision_ref')}
    assert all(EVIDENCE_REF.fullmatch(ref) for ref in evidence_refs.values())
    frozen = artifacts.read_json(prepared.task_id, evidence_refs['input_freeze_ref'])
    prepared_snapshot = artifacts.read_json(prepared.task_id, evidence_refs['snapshot_ref'])
    prepared_revision = artifacts.read_json(prepared.task_id, evidence_refs['dataset_revision_ref'])
    assert training_tasks_module._training_input_freeze_digest(frozen) == prepared_payload['input_freeze_id']
    assert frozen['snapshot_id'] == prepared_snapshot['snapshot_id'] == prepared_payload['snapshot_id']
    assert frozen['dataset_revision_id'] == prepared_snapshot['dataset_revision_id'] == prepared_revision['dataset_revision_id'] == prepared_payload['dataset_revision_id']
    assert frozen['history_admission'] == prepared_payload['history_admission']
    assert frozen['label_contract'] == prepared_payload['label_contract']
    assert prepared_payload['label_contract']['effective_label_codes'] == payload['label_contract']['effective_label_codes']
    for field in ('algorithm_id', 'base_training_mode', 'strict_resume', 'optimizer_state_resumed'):
        assert prepared_payload['label_contract'][field] == payload['label_contract'][field]
    assert prepared_snapshot['label_schema'] == prepared_revision['label_schema'] == frozen['label_schema']
    assert prepared_snapshot['counts'] == {'train': 4, 'validation': 1, 'test': 2, 'total': 7}
    assert set(sum(prepared_snapshot['ids'].values(), [])) == set(payload['train_image_ids'])
    assert artifacts.read_json('task-one', 'payload.json') == payload  # Legacy creation evidence stays original.
    assert (artifacts.artifact_path("task-one", "resolved-resources.json")).is_file()

    # A claimable queued task freezes indices, not a complete image/YOLO copy.
    assert not artifacts.artifact_path("task-one", "work/bundle").exists()
    assert not artifacts.artifact_path("task-one", "remote-training/training-bundle.zip").exists()

    # Recovery after READY must validate the deferred documents without requiring
    # image copies or recreating a bundle before the execution Worker starts.
    recovered = prepare_handler._validate_ready_publication(
        SimpleNamespace(artifacts=artifacts, task=SimpleNamespace(task_id="trainprep_task-one")),
        prepared, prepared_payload,
    )
    assert recovered["snapshot_id"] == prepared_snapshot["snapshot_id"]
    plan = artifacts.read_json("task-one", "input-plan/manifest.json")
    for changed in ({"snapshot_id": "wrong"}, {"counts": {}}, {"materialization_state": "READY"}):
        artifacts.atomic_write_json("task-one", "input-plan/manifest.json", {**plan, **changed})
        with pytest.raises(RemoteTrainingPreparationError, match="incomplete or inconsistent"):
            prepare_handler._validate_ready_publication(
                SimpleNamespace(artifacts=artifacts, task=SimpleNamespace(task_id="trainprep_task-one")),
                prepared, prepared_payload,
            )
    artifacts.atomic_write_json("task-one", "input-plan/manifest.json", plan)
    assert not artifacts.artifact_path("task-one", "work/bundle").exists()

    handler = TrainingHandler(data_dir, process_runner=fake_runner)
    scheduler = Scheduler(
        repository,
        artifacts,
        "training-test",
        {TaskKind.TRAINING: handler},
        {"training.ultralytics"},
    )
    assert scheduler.run_once() is True
    task = repository.get("task-one")
    assert task is not None and task.status is TaskStatus.SUCCEEDED, task.error if task else "missing task"
    worker_argv = observed_argv["value"]
    assert worker_argv[worker_argv.index("--gpu-policy") + 1] == "auto"
    resource_context = artifacts.read_json("task-one", "resource-context.json")
    assert resource_context["train_image_count"] == 4
    assert resource_context["decoded_dataset_bytes"] == 7 * (64 ** 2) * 3
    result = artifacts.read_json("task-one", task.result_ref)
    assert result["counts"] == {"train": 4, "validation": 1, "test": 2, "total": 7}
    snapshot = artifacts.read_json(task.task_id, evidence_refs['snapshot_ref'])
    assert snapshot == prepared_snapshot
    assert result['snapshot_id'] == snapshot['snapshot_id']
    assert result['dataset_revision_id'] == prepared_revision['dataset_revision_id']
    # The execution cache and project snapshot remain supported outputs, while
    # historical truth comes from the immutable evidence selected by READY.
    runtime_snapshot = artifacts.read_json(task.task_id, 'snapshot.json')
    assert {k: v for k, v in runtime_snapshot.items() if k != 'created_at'} == {
        k: v for k, v in snapshot.items() if k != 'created_at'}
    project_snapshot = project / "snapshots" / (snapshot["snapshot_id"] + ".json")
    assert project_snapshot.is_file()
    project_truth = json.loads(project_snapshot.read_text(encoding="utf-8"))
    # TRAINING may replay the same frozen content after PREPARE with a new
    # created_at; the immutable identity must remain the same.
    assert {k: v for k, v in project_truth.items() if k != "created_at"} == {
        k: v for k, v in snapshot.items() if k != "created_at"}
    assert "image-7" not in set(snapshot["ids"]["train"] + snapshot["ids"]["validation"] + snapshot["ids"]["test"])
    assert result["base_selection_reason"] == "mother_model"
    assert result["verified_models"][0]["size_bytes"] > 0
    archived_model = artifacts.artifact_path(
        "task-one", result["verified_models"][0]["ref"],
    )
    assert result["verified_models"][0]["sha256"] == hashlib.sha256(
        archived_model.read_bytes()
    ).hexdigest()
    assert (artifacts.artifact_path("task-one", "work/bundle/manifest.json")).is_file()
    bundle_manifest = artifacts.read_json("task-one", "work/bundle/manifest.json")
    bundled_ids = {
        item["image_id"]
        for role in ("train", "validation", "test")
        for item in bundle_manifest["splits"][role]
    }
    assert "image-1" in bundled_ids and "image-4" in bundled_ids
    assert not (project / "uploads" / "image-1.jpg").exists()
    versions = list_algorithms(project / "algorithms.json")[0]["versions"]
    assert len(versions) == 1
    assert versions[0]["training_status"] == "SUCCEEDED"
    assert len(str(versions[0]["version_name"])) == 14
    assert str(versions[0]["version_name"]).isdigit()
    assert versions[0]["version_no"] == versions[0]["version_name"]
    assert versions[0]["external_analysis_id"] == ""
    assert versions[0]["snapshot_id"] == result["snapshot_id"]
    assert versions[0]["dataset_revision_id"] == result["dataset_revision_id"]
    assert result["label_codes"] == ["fire"]
    assert result["label_schema"][0]["code"] == "fire"
    assert result["label_contract"]["algorithm_id"] == "algorithm-one"
    assert versions[0]["label_codes"] == result["label_codes"]
    assert versions[0]["label_schema"] == result["label_schema"]
    assert versions[0]["label_contract"] == result["label_contract"]
    assert versions[0]["training_lineage"]["task_id"] == "task-one"
    assert versions[0]["training_lineage"]["snapshot_id"] == result["snapshot_id"]
    assert versions[0]["training_lineage"]["dataset_revision_id"] == result["dataset_revision_id"]
    assert versions[0]["evaluation"]["status"] == "succeeded"
    assert versions[0]["evaluation"]["image_count"] == len(bundle_manifest["splits"]["test"]) == 2
    assert versions[0]["evaluation"]["benchmark_scope"]["binding_level"] == "bundle_verified"
    assert versions[0]["evaluation"]["benchmark_scope"]["test_image_count"] == 2
    assert result["evaluation"]["benchmark_scope"] == versions[0]["evaluation"]["benchmark_scope"]
    assert versions[0]["evaluation"]["metrics"]["metrics/mAP50(B)"] == 0.75
    assert versions[0]["iteration_decision"]["decision"] == "continue_training"
    assert versions[0]["iteration_decision"]["quality_gate"]["continue_threshold"] == 0.6
    assert versions[0]["iteration_decision"]["quality_gate"]["stop_threshold"] == 0.9
    assert result["training_lineage"] == versions[0]["training_lineage"]
    assert result["evaluation"] == versions[0]["evaluation"]
    assert result["iteration_decision"] == versions[0]["iteration_decision"]

    from platform_core.training_workspace_lifecycle import TrainingWorkspaceLifecycle
    lifecycle = TrainingWorkspaceLifecycle(data_dir, repository, artifacts)
    protected = [*project.glob("uploads/*"), *external_root.glob("incoming/*"),
                 *project.glob("annotations/*"), archived_model,
                 artifacts.artifact_path("task-one", "snapshot.json"), project_snapshot,
                 artifacts.root / task.task_id / 'payload.json']
    before = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in protected}
    from platform_core.training_material_usage import assert_frozen_formal_test
    gate_args = dict(execution_attempt=task.attempt, execution_payload_ref=task.payload_ref,
                     execution_anchor_ref=f'execution-inputs/v1/attempt-{task.attempt}.json')
    assert assert_frozen_formal_test(project, task.task_id, snapshot['snapshot_id'], **gate_args)['test_count'] == 2
    assert lifecycle.inspect(project_id, "task-one")["eligible"] is True
    cleaned = lifecycle.cleanup(project_id, "task-one", actor="isolated-integration")
    assert cleaned["status"] == "deleted"
    assert not artifacts.artifact_path("task-one", "work/bundle").exists()
    assert artifacts.read_json("task-one", "evidence/bundle/manifest.json") == bundle_manifest
    assert {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in protected} == before
    assert artifacts.read_json(task.task_id, prepared.payload_ref) == prepared_payload
    assert artifacts.read_json(task.task_id, freeze_ref) == frozen_payload
    assert artifacts.read_payload_publication_receipt(task.task_id, ready_match['operation']) == ready_receipt
    assert artifacts.read_payload_publication_receipt(task.task_id, freeze_match['operation']) == freeze_receipt
    assert artifacts.read_json(task.task_id, evidence_refs['input_freeze_ref']) == frozen
    assert artifacts.read_json(task.task_id, evidence_refs['snapshot_ref']) == prepared_snapshot
    assert artifacts.read_json(task.task_id, evidence_refs['dataset_revision_ref']) == prepared_revision
    assert assert_frozen_formal_test(project, task.task_id, snapshot['snapshot_id'], **gate_args)['status'] == 'passed'
    assert repository.get("task-one").status is TaskStatus.SUCCEEDED
    assert lifecycle.cleanup(project_id, "task-one", actor="isolated-integration")["status"] == "already_clean"


def test_training_model_archive_hashes_during_copy():
    import inspect

    source = inspect.getsource(training_tasks_module.TrainingHandler)
    assert "_copy2_with_sha256(source, destination)" in source
    assert "shutil.copy2(source, destination)" not in source
    assert '"sha256": _sha256(destination)' not in source

def test_training_primary_lineage_reuses_verified_model_evidence():
    import inspect

    source = inspect.getsource(training_tasks_module.TrainingHandler)
    assert 'model_sha256 = str(primary_evidence["sha256"])' in source
    assert 'model_size_bytes = int(primary_evidence["size_bytes"])' in source
    assert "_sha256(primary)" not in source

