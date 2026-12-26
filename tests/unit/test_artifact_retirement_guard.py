"""F4: a retired version never receives new conversion artifacts or uploads."""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from platform_core.algorithm_sql_store import AlgorithmSqlStore
from platform_core.algorithm_repository import open_algorithm_repository
from platform_core.errors import PlatformError
from platform_core.model_artifacts import ModelArtifactRepository
from platform_core.version_retirement_store import upsert_tombstone


def seed_artifact_owner(data_dir, project_id, algorithm_id, *version_ids):
    path = data_dir / "projects" / project_id / "algorithms.json"
    catalog = open_algorithm_repository(path)
    catalog.create_algorithm({"id": algorithm_id, "name": f"Fixture {algorithm_id}"})
    for version_id in version_ids:
        catalog.attach_version(algorithm_id, {"id": version_id, "version_name": version_id})


def _authority(tmp_path: Path) -> AlgorithmSqlStore:
    project = tmp_path / "projects" / "p1"
    project.mkdir(parents=True)
    store = AlgorithmSqlStore(project / "algorithms.json")
    store.ensure_ready()
    return store


def _artifact(version_id: str) -> dict:
    return {
        "artifact_id": f"artifact-{version_id}",
        "project_id": "p1",
        "algorithm_id": "a1",
        "version_id": version_id,
        "artifact_kind": "original",
        "target": "original",
        "chip_code": "",
        "conversion_job_id": "",
        "file_name": "best.pt",
        "source_path": "/tmp/best.pt",
        "sha256": "a" * 64,
        "size_bytes": 10,
    }


def test_upsert_refuses_artifacts_for_a_retired_version(tmp_path: Path):
    from platform_core.version_retirement_store import RetirementStore

    store = _authority(tmp_path)
    with sqlite3.connect(store.db_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        upsert_tombstone(
            connection, project_id="p1", algorithm_id="a1", version_id="v5",
            state="RETIRED", operation_id="op-1",
            now="2026-12-02T00:00:00+00:00",
        )
        connection.commit()

    repository = ModelArtifactRepository(tmp_path)
    with pytest.raises(PlatformError) as retired:
        repository.upsert(_artifact("v5"))
    assert retired.value.code == "ALGORITHM_VERSION_RETIRED"

    # A version without a tombstone still archives normally.
    saved = repository.upsert(_artifact("v4"))
    repository.patch(saved["artifact_id"], storage_status="PENDING")
    reservations = RetirementStore(store.db_path).reservation_list(
        project_id=store.project_id, algorithm_id="a1",
    )
    assert [item["state"] for item in reservations] == ["RELEASED", "RELEASED"]
    assert saved["artifact_id"] == "artifact-v4"

def test_upsert_fails_closed_when_retirement_table_is_unreadable(tmp_path: Path):
    store = _authority(tmp_path)
    with sqlite3.connect(store.db_path) as connection:
        connection.execute("DROP TABLE version_retirement_tombstones")
    repository = ModelArtifactRepository(tmp_path)
    with pytest.raises(PlatformError) as unavailable:
        repository.upsert(_artifact("v1"))
    assert unavailable.value.code == "RETIREMENT_AUTHORITY_UNAVAILABLE"


def test_upsert_fails_closed_when_the_project_catalog_is_missing(tmp_path: Path):
    project = tmp_path / "projects" / "p1"
    project.mkdir(parents=True)
    (project / "meta.json").write_text("{}", encoding="utf-8")
    repository = ModelArtifactRepository(tmp_path)
    with pytest.raises(PlatformError) as unavailable:
        repository.upsert(_artifact("v1"))
    assert unavailable.value.code == "RETIREMENT_AUTHORITY_UNAVAILABLE"


def test_upsert_fails_closed_without_any_project_catalog_files(tmp_path: Path):
    repository = ModelArtifactRepository(tmp_path)
    with pytest.raises(PlatformError) as unavailable:
        repository.upsert(_artifact("v1"))
    assert unavailable.value.code == "RETIREMENT_AUTHORITY_UNAVAILABLE"


def test_patch_refuses_upload_retry_for_a_retired_version(tmp_path: Path):
    store = _authority(tmp_path)
    repository = ModelArtifactRepository(tmp_path)
    repository.upsert(_artifact("v4"))
    with sqlite3.connect(store.db_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        upsert_tombstone(
            connection, project_id="p1", algorithm_id="a1", version_id="v4",
            state="RETIRED", operation_id="op-2",
            now="2026-12-02T01:00:00+00:00",
        )
        connection.commit()
    with pytest.raises(PlatformError) as retired:
        repository.patch("artifact-v4", storage_status="FAILED", storage_error="retry")
    assert retired.value.code == "ALGORITHM_VERSION_RETIRED"


@pytest.mark.parametrize("takeover", [False, True])
def test_nested_asset_write_refuses_lost_reservation(tmp_path, monkeypatch, takeover):
    from platform_core import version_retirement_store as retirement
    from platform_core.model_artifacts import model_delivery_reservation

    stamp = "2026-12-02T00:00:00+00:00"
    monkeypatch.setattr(retirement, "utc_now", lambda: stamp)
    catalog = _authority(tmp_path)
    store = retirement.RetirementStore(catalog.db_path)
    reservation = store.reserve(
        project_id="p1", algorithm_id="a1", version_id="v1", steps=["publication"],
        writer="publication", kind="publication_delivery", owner="original", ttl_seconds=1,
    )
    repository = ModelArtifactRepository(tmp_path)
    with model_delivery_reservation(tmp_path, "p1", "a1", "v1", reservation):
        stamp = "2026-12-02T00:00:02+00:00"
        if takeover:
            store.expire_reservation(project_id="p1", reservation_id=reservation["reservation_id"])
            store.reconcile_reservation(project_id="p1", reservation_id=reservation["reservation_id"], owner="recovery")
        with pytest.raises(PlatformError) as refused:
            repository.upsert(_artifact("v1"))
        assert refused.value.code == ("RESERVATION_TOKEN_MISMATCH" if takeover else "RESERVATION_EXPIRED")
    assert repository.get("artifact-v1") is None
