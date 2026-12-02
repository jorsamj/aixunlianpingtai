"""F2: a retired version cannot gain a new publication or weight mapping."""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from platform_core.algorithm_sql_store import AlgorithmSqlStore
from platform_core.errors import PlatformError
from platform_core.external_algorithm_publish import ExternalPublicationRepository
from platform_core.version_retirement_store import upsert_tombstone


def _authority(tmp_path: Path) -> AlgorithmSqlStore:
    project = tmp_path / "projects" / "p"
    project.mkdir(parents=True)
    store = AlgorithmSqlStore(project / "algorithms.json")
    store.ensure_ready()
    return store


def _tombstone(store: AlgorithmSqlStore, version_id: str) -> None:
    with sqlite3.connect(store.db_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        upsert_tombstone(
            connection, project_id="p", algorithm_id="a", version_id=version_id,
            state="RETIRED", operation_id="op-1",
            now="2026-12-02T00:00:00+00:00",
        )
        connection.commit()


def test_ensure_publication_refuses_a_retired_version(tmp_path: Path):
    store = _authority(tmp_path)
    _tombstone(store, "v5")
    repository = ExternalPublicationRepository(tmp_path)

    with pytest.raises(PlatformError) as retired:
        repository.ensure_publication(
            project_id="p", algorithm={"id": "a"}, version={"id": "v5"},
        )
    assert retired.value.code == "ALGORITHM_VERSION_RETIRED"

    # A version without a tombstone still gets its normal publication row.
    publication = repository.ensure_publication(
        project_id="p", algorithm={"id": "a"}, version={"id": "v4"},
    )
    assert publication["version_id"] == "v4"


def test_ensure_artifact_publication_refuses_the_retired_version(tmp_path: Path):
    store = _authority(tmp_path)
    repository = ExternalPublicationRepository(tmp_path)
    publication = repository.ensure_publication(
        project_id="p", algorithm={"id": "a"}, version={"id": "v4"},
    )
    _tombstone(store, "v4")

    with pytest.raises(PlatformError) as retired:
        repository.ensure_artifact_publication(
            publication["publication_key"],
            {"artifact_id": "artifact-1"},
            {"compute_platform_id": "cpu"},
        )
    assert retired.value.code == "ALGORITHM_VERSION_RETIRED"
