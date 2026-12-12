import hashlib
from dataclasses import replace

import app as platform
from platform_core.algorithms import save_algorithms
from platform_core.algorithm_repository import open_algorithm_repository
from platform_core.task_runtime import TaskKind, TaskRecord, TaskStatus


def test_model_origin_audit_repairs_real_repository_version(client, seeded_project):
    project_id, _ = seeded_project
    algorithm_id = "audit-alg"
    version_id = "audit-v1"
    task_id = "audit-train-v1"
    model = platform.project_dir(project_id) / "audit-best.pt"
    model.write_bytes(b"formal-audit-model")
    digest = hashlib.sha256(model.read_bytes()).hexdigest()
    repository = platform.shared_task_repository()
    task = replace(
        TaskRecord.new(task_id, project_id, TaskKind.TRAINING, "payload.json", "training:cpu"),
        status=TaskStatus.SUCCEEDED,
    )
    repository.create(task)
    artifacts = platform.shared_task_artifacts()
    artifacts.atomic_write_json(task_id, "payload.json", {"algorithm_asset_id": algorithm_id})
    # Pre-migration durable result: the formal archive rows and the selected ref
    # stay, but there is no model_origin_evidence/version_id yet.
    artifacts.atomic_write_json(task_id, "result.json", {
        "snapshot_id": "audit-snapshot",
        "training_lineage": {"task_id": task_id, "snapshot_id": "audit-snapshot"},
        "best_model_ref": "outputs/00_audit-best.pt",
        "verified_models": [{
            "ref": "outputs/00_audit-best.pt",
            "sha256": digest, "size_bytes": model.stat().st_size,
        }],
    })
    save_algorithms(platform.algorithms_file(project_id), [{
        "id": algorithm_id, "name": "Audit Algorithm", "current_version_id": version_id,
        "versions": [{
            "id": version_id, "version_name": "v1", "job_id": task_id,
            "task_id": task_id, "snapshot_id": "audit-snapshot",
            "training_lineage": {"task_id": task_id, "snapshot_id": "audit-snapshot"},
            "model_origin": "external_import", "stored_path": str(model),
            "model_sha256": digest, "model_size_bytes": model.stat().st_size,
            "training_status": "SUCCEEDED", "artifact_verified": True,
            "verified_models": [{
                "ref": "outputs/00_audit-best.pt",
                "sha256": digest, "size_bytes": model.stat().st_size,
            }],
        }],
    }])
    audit = client.get(f"/api/v63/projects/{project_id}/algorithms/{algorithm_id}/model-origin-audit")
    assert audit.status_code == 200, audit.text
    item = next(row for row in audit.json()["items"] if row["version_id"] == version_id)
    assert item["classification"] == "repairable"
    repaired = client.post(
        f"/api/v63/projects/{project_id}/algorithms/{algorithm_id}/model-origin-audit/repair",
        params={"limit": 50},
    )
    assert repaired.status_code == 200, repaired.text
    assert repaired.json()["repaired_count"] == 1
    stored = open_algorithm_repository(platform.algorithms_file(project_id)).read_one(algorithm_id)["versions"][0]
    assert stored["model_origin"] == "local_training"
    assert stored["model_origin_evidence"]["task_id"] == task_id
    assert stored["model_origin_evidence"]["artifact_sha256"] == digest
    sources = client.get(f"/api/v39/projects/{project_id}/deploy/source-models")
    assert sources.status_code == 200, sources.text
    source = next(row for row in sources.json()["items"] if row["id"] == f"version::{algorithm_id}::{version_id}")
    assert source["model_source_label"] == "本平台训练"
    assert source["artifact_status"] == "已验证"
