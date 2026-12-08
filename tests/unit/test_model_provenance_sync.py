from pathlib import Path

from platform_core.algorithms import save_algorithms
from platform_core.external_algorithm_platform import (
    PROVIDER_CHANGLIAN, _stable_external_id, sync_external_history,
)


def test_external_history_sync_never_overwrites_proven_local_origin(tmp_path):
    algorithm_id = _stable_external_id(PROVIDER_CHANGLIAN, "p1")
    local = {
        "id": "local-v1", "version_name": "local-v1", "version_no": "1",
        "model_origin": "local_training", "source_type": "LOCAL",
        "training_job_id": "train_local", "training_status": "SUCCEEDED",
        "snapshot_id": "snapshot-1", "training_lineage": {"task_id": "train_local"},
        "external_version_id": "9001", "stored_path": str(tmp_path / "best.pt"),
        "model_origin_evidence": {
            "source": "formal_training_archive", "task_id": "train_local",
            "snapshot_id": "snapshot-1",
            "artifact_sha256": __import__("hashlib").sha256(b"local training artifact" * 7).hexdigest(),
            "artifact_size_bytes": len(b"local training artifact" * 7),
        },
        "label_schema": [{"code": "fire", "class_id": 0, "output_name": "Fire"}],
    }
    path = tmp_path / "algorithms.json"
    save_algorithms(path, [{"id": algorithm_id, "name": "外部产品", "versions": [local]}])
    snapshot = {
        "versions": {"p1": [{
            "algoVersionId": "9001", "versionName": "remote-v1", "versionNo": "1",
        }]},
        "weights": {"9001": []},
    }
    sync_external_history(
        algorithms_path=path, client=object(), products=[{"productId": "p1"}],
        data_dir=tmp_path, project_id="p", provider=PROVIDER_CHANGLIAN,
        remote_snapshot=snapshot, synced_at="2026-12-08T00:00:00+00:00",
    )
    from platform_core.algorithm_repository import open_algorithm_repository
    stored = open_algorithm_repository(path).read_one(algorithm_id)["versions"][0]
    assert stored["model_origin"] == "local_training"
    assert stored["training_job_id"] == "train_local"
    assert stored["training_status"] == "SUCCEEDED"
    assert stored["snapshot_id"] == "snapshot-1"
    assert stored["label_schema"][0]["output_name"] == "Fire"
    sync_external_history(
        algorithms_path=path, client=object(), products=[{"productId": "p1"}],
        data_dir=tmp_path, project_id="p", provider=PROVIDER_CHANGLIAN,
        remote_snapshot=snapshot, synced_at="2026-12-08T00:01:00+00:00",
    )
    repeated = open_algorithm_repository(path).read_one(algorithm_id)["versions"][0]
    assert repeated["model_origin"] == "local_training"
    assert repeated["label_schema"][0]["output_name"] == "Fire"

    import sqlite3
    database = tmp_path / "external_algorithm_publish" / "publications.sqlite3"
    database.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(database) as connection:
        connection.execute(
            "CREATE TABLE external_version_publications ("
            "algorithm_id TEXT, version_id TEXT, external_algo_version_id TEXT, "
            "provider TEXT, project_id TEXT)"
        )
        connection.execute(
            "INSERT INTO external_version_publications VALUES (?,?,?,?,?)",
            (algorithm_id, "local-v1", "9001", PROVIDER_CHANGLIAN, "p"),
        )
        connection.commit()

    from platform_core.conversion_management_service import ConversionManagementService
    source_file = tmp_path / "best.pt"
    source_bytes = b"local training artifact" * 7
    source_file.write_bytes(source_bytes)
    stored["stored_path"] = str(source_file)
    resolved = object.__new__(ConversionManagementService)._resolve_version_source(stored)
    assert resolved["blocked_code"] == ""
    assert resolved["external"] is False
    assert resolved["path"] == source_file.resolve()
