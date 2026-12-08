from pathlib import Path
import hashlib
from types import SimpleNamespace

from platform_core.model_provenance import (
    EXTERNAL_IMPORT, LOCAL_TRAINING, UNKNOWN, is_external_version, source_origin,
)
from platform_core.model_provenance_audit import audit_model_origins, repair_model_origins
from platform_core.task_runtime import TaskKind, TaskStatus


def test_source_origin_requires_local_training_evidence():
    assert source_origin({"model_origin": "local_training"}) == UNKNOWN
    evidence = {"source": "formal_training_archive", "task_id": "t1",
                "snapshot_id": "s1", "artifact_sha256": "a" * 64,
                "artifact_size_bytes": 10}
    # Evidence alone is not proof: the version must carry the same producing
    # task and frozen snapshot the archive recorded.
    assert source_origin({"model_origin": "local_training", "model_origin_evidence": evidence}) == UNKNOWN
    assert source_origin({
        "model_origin": "local_training", "model_origin_evidence": evidence,
        "task_id": "t1", "snapshot_id": "s1",
    }) == LOCAL_TRAINING
    assert source_origin({
        "model_origin": "local_training", "model_origin_evidence": evidence,
        "task_id": "other-task", "snapshot_id": "s1",
    }) == UNKNOWN
    assert source_origin({
        "model_origin": "local_training", "model_origin_evidence": evidence,
        "task_id": "t1", "snapshot_id": "other-snapshot",
    }) == UNKNOWN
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
        self.expected = kwargs.get("expected") or {}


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
    source_bytes = b"local-trained" * 10
    source.write_bytes(source_bytes)
    service = object.__new__(ConversionManagementService)
    resolved = service._resolve_version_source({
        "model_origin": "external_import",
        "training_job_id": "train_local", "training_status": "SUCCEEDED",
        "snapshot_id": "snapshot-1", "training_lineage": {"task_id": "train_local"},
        "stored_path": str(source),
        "artifact_verified": True,
        "model_origin_evidence": {"source": "formal_training_archive", "task_id": "train_local",
                                  "snapshot_id": "snapshot-1",
                                  "artifact_sha256": hashlib.sha256(source_bytes).hexdigest(),
                                  "artifact_size_bytes": len(source_bytes)},
    })
    assert resolved["blocked_code"] == ""
    assert resolved["external"] is False
    assert resolved["path"] == source.resolve()

def test_local_conversion_rejects_same_size_changed_artifact(tmp_path):
    from platform_core.conversion_management_service import ConversionManagementService
    import hashlib
    path = tmp_path / "best.pt"
    original = b"original-local-model"
    path.write_bytes(original)
    version = {
        "id": "v1", "model_origin": "local_training", "stored_path": str(path),
        "model_origin_evidence": {
            "source": "formal_training_archive", "task_id": "t1", "snapshot_id": "s1",
            "artifact_sha256": hashlib.sha256(original).hexdigest(),
            "artifact_size_bytes": len(original),
        },
    }
    path.write_bytes(b"X" * len(original))
    resolved = object.__new__(ConversionManagementService)._resolve_version_source(version, verify_sha=True)
    assert resolved["blocked_code"] == "MODEL_LOCAL_SHA256_CHANGED"


def test_repair_cas_uses_only_persisted_version_fields(tmp_path, monkeypatch):
    from contextlib import nullcontext
    import platform_core.model_artifacts as artifacts_owner
    monkeypatch.setattr(artifacts_owner, "model_delivery_version_fence", lambda *args, **kwargs: nullcontext())
    class Artifacts:
        def read_json(self, task_id, ref, default=None):
            if ref == "result.json":
                return {"version_id": "v1", "snapshot_id": "s1", "training_lineage": {"task_id": "t1", "snapshot_id": "s1"}}
            return {"algorithm_asset_id": "alg"}
    version = {
        "id": "v1", "model_origin": "external_import", "job_id": "t1",
        "task_id": "t1", "snapshot_id": "s1",
        "training_lineage": {"task_id": "t1", "snapshot_id": "s1"},
        "verified_models": [{"sha256": "c" * 64, "size_bytes": 55}],
    }
    repo = _Repo([version])
    repair_model_origins(
        repository=repo, task_repository=_Tasks(_task()), artifacts=Artifacts(),
        data_dir=tmp_path, project_id="p", algorithm_id="alg",
    )
    assert "training_job_id" not in repo.expected
    assert repo.expected["job_id"] == "t1"
    assert repo.expected["task_id"] == "t1"

def test_real_sqlite_repository_cas_can_use_job_id_without_training_job_id(tmp_path):
    from platform_core.algorithms import save_algorithms
    from platform_core.algorithm_repository import open_algorithm_repository
    import pytest
    from platform_core.errors import PlatformError
    path = tmp_path / "algorithms.json"
    save_algorithms(path, [{"id": "a", "name": "A", "versions": [
        {"id": "v", "job_id": "t", "model_origin": "external_import", "snapshot_id": "s"}]}])
    repository = open_algorithm_repository(path)
    updated = repository.patch_version(
        "a", "v", {"model_origin": "local_training"}, now="2026-12-08T00:00:00+00:00",
        expected={"model_origin": "external_import", "job_id": "t", "snapshot_id": "s"},
    )
    assert updated["model_origin"] == "local_training"
    with pytest.raises(PlatformError):
        repository.patch_version(
            "a", "v", {"model_origin": "local_training"}, now="2026-12-08T00:01:00+00:00",
            expected={"model_origin": "external_import", "job_id": "t", "snapshot_id": "s"},
        )
