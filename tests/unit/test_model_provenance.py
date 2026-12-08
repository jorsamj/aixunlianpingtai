from pathlib import Path
from types import SimpleNamespace

from platform_core.model_provenance import (
    EXTERNAL_IMPORT, LOCAL_TRAINING, UNKNOWN, is_external_version, source_origin,
)
from platform_core.model_provenance_audit import audit_model_origins, repair_model_origins
from platform_core.task_runtime import TaskKind, TaskStatus


def test_source_origin_requires_local_training_evidence():
    assert source_origin({"model_origin": "local_training"}) == UNKNOWN
    evidence = {"source": "formal_training_archive", "task_id": "t1",
                "snapshot_id": "s1", "artifact_sha256": "a" * 64}
    assert source_origin({"model_origin": "local_training", "model_origin_evidence": evidence}) == LOCAL_TRAINING
    assert source_origin({"model_origin": "external_import"}) == EXTERNAL_IMPORT
    assert source_origin({"source_type": "EXTERNAL_IMPORT"}) == EXTERNAL_IMPORT
    assert source_origin({
        "model_origin": "external_import", "training_job_id": "t1",
        "training_status": "SUCCEEDED", "snapshot_id": "s1",
    }) == EXTERNAL_IMPORT
    assert is_external_version({"pretrained_eligible": True}) is False
    assert is_external_version({
        "pretrained_eligible": True, "pretrained_model_path": "/tmp/a.pt",
    }) is True


class _Repo:
    def __init__(self, versions):
        self.versions = versions
        self.patches = []

    def read_one(self, algorithm_id):
        return {"id": algorithm_id, "versions": self.versions}

    def patch_version(self, algorithm_id, version_id, patch, **kwargs):
        self.patches.append((version_id, patch))


class _Tasks:
    def __init__(self, task):
        self.task = task

    def get(self, task_id):
        return self.task if task_id == "t1" else None


class _Artifacts:
    def read_json(self, task_id, ref, default=None):
        if ref == "result.json":
            return {
                "version_id": "v-local", "snapshot_id": "s1",
                "model_origin_evidence": {
                    "source": "formal_training_archive", "task_id": "t1",
                    "snapshot_id": "s1", "artifact_sha256": "a" * 64,
                    "artifact_size_bytes": 123,
                },
            }
        return {"algorithm_asset_id": "alg"}


def _task():
    return SimpleNamespace(
        project_id="p", kind=TaskKind.TRAINING, status=TaskStatus.SUCCEEDED,
        payload_ref="payload.json",
    )


def test_audit_and_repair_only_proven_local_training(tmp_path, monkeypatch):
    import platform_core.model_artifacts as artifacts_owner
    from contextlib import nullcontext
    monkeypatch.setattr(artifacts_owner, "model_delivery_version_fence", lambda *args, **kwargs: nullcontext())
    versions = [
        {"id": "v-local", "version_name": "local", "model_origin": "external_import",
         "training_job_id": "t1", "training_status": "SUCCEEDED", "snapshot_id": "s1",
         "training_lineage": {"task_id": "t1"}},
        {"id": "v-external", "version_name": "external", "model_origin": "external_import",
         "external_version_id": "e1"},
        {"id": "v-missing", "version_name": "missing", "model_origin": "external_import",
         "training_job_id": "absent", "training_status": "SUCCEEDED"},
    ]
    repo = _Repo(versions)
    audit = audit_model_origins(
        repository=repo, task_repository=_Tasks(_task()), artifacts=_Artifacts(),
        project_id="p", algorithm_id="alg",
    )
    by_id = {row["version_id"]: row for row in audit["items"]}
    assert by_id["v-local"]["classification"] == "repairable"
    assert by_id["v-external"]["classification"] == "external"
    assert by_id["v-missing"]["classification"] == "insufficient"
    repaired = repair_model_origins(
        repository=repo, task_repository=_Tasks(_task()), artifacts=_Artifacts(),
        data_dir=tmp_path, project_id="p", algorithm_id="alg",
    )
    assert repaired["repaired_count"] == 1
    assert repo.patches[0][0] == "v-local"
    assert repo.patches[0][1]["model_origin"] == LOCAL_TRAINING
    assert repo.patches[0][1]["model_origin_evidence"]["task_id"] == "t1"
    assert repo.patches[0][1]["model_origin_evidence"]["artifact_sha256"] == "a" * 64
    audit_file = Path(tmp_path) / "model_provenance_audit" / "p__alg.jsonl"
    assert audit_file.is_file()
    again = repair_model_origins(
        repository=_Repo([{**versions[0], "model_origin": LOCAL_TRAINING}]),
        task_repository=_Tasks(_task()), artifacts=_Artifacts(),
        data_dir=tmp_path, project_id="p", algorithm_id="alg",
    )
    assert again["repaired_count"] == 0

def test_polluted_origin_with_local_training_evidence_is_a_local_conversion_source(tmp_path):
    from platform_core.conversion_management_service import ConversionManagementService
    source = tmp_path / "best.pt"
    source.write_bytes(b"local-trained")
    service = object.__new__(ConversionManagementService)
    resolved = service._resolve_version_source({
        "model_origin": "external_import",
        "training_job_id": "train_local", "training_status": "SUCCEEDED",
        "snapshot_id": "snapshot-1", "training_lineage": {"task_id": "train_local"},
        "stored_path": str(source),
        "artifact_verified": True,
        "model_origin_evidence": {"source": "formal_training_archive", "task_id": "train_local",
                                  "snapshot_id": "snapshot-1", "artifact_sha256": "a" * 64},
    })
    assert resolved["blocked_code"] == ""
    assert resolved["external"] is False
    assert resolved["path"] == source.resolve()
