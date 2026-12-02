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

def test_publication_takes_and_releases_a_trusted_reservation(tmp_path: Path):
    import json

    from platform_core.version_retirement_store import RetirementStore

    store = _authority(tmp_path)
    repository = ExternalPublicationRepository(tmp_path)
    repository.ensure_publication(
        project_id="p", algorithm={"id": "a"}, version={"id": "v4"},
    )
    assert RetirementStore(store.db_path).schema_version() == "3"
    with sqlite3.connect(store.db_path) as connection:
        rows = connection.execute(
            "SELECT state, evidence_json FROM mutation_reservations"
        ).fetchall()
    assert len(rows) == 1
    assert rows[0][0] == "RELEASED"
    evidence = json.loads(rows[0][1])
    assert evidence["publication"]["verdict"] == "done"
    assert evidence["publication"]["natural_key"]


def test_publish_is_refused_while_a_retirement_gate_is_active(tmp_path: Path):
    from platform_core.version_retirement_store import RetirementStore

    store = _authority(tmp_path)
    retirement = RetirementStore(store.db_path)
    operation = retirement.request_operation(
        project_id="p", algorithm_id="a", action="rollback",
        retirement_version_id="v5", target_version_id="v4",
        expected_current_version_id="v5", request_fingerprint="fp-1",
        plan={"preflight_digest": "d" * 64}, operation_id="op-1",
    )
    retirement.advance(
        owner="w1", project_id="p", operation_id="op-1",
        expected_stage="REQUESTED", next_stage="PREFLIGHTED",
        fence_token=operation["fence_token"],
    )
    retirement.prepare(
        project_id="p", operation_id="op-1", lease_owner="w1", fence_token="tok-1",
    )
    repository = ExternalPublicationRepository(tmp_path)
    with pytest.raises(PlatformError) as gate:
        repository.ensure_publication(
            project_id="p", algorithm={"id": "a"}, version={"id": "v4"},
        )
    assert gate.value.code == "RETIREMENT_IN_PROGRESS"

def test_weight_confirmation_is_refused_for_a_retired_version(tmp_path: Path):
    store = _authority(tmp_path)
    repository = ExternalPublicationRepository(tmp_path)
    publication = repository.ensure_publication(
        project_id="p", algorithm={"id": "a"}, version={"id": "v4"},
    )
    repository.ensure_artifact_publication(
        publication["publication_key"], {"artifact_id": "artifact-1"},
        {"compute_platform_id": "cpu"},
    )
    _tombstone(store, "v4")
    with pytest.raises(PlatformError) as retired:
        repository.confirm_weight_publication("artifact-1", "weight-1", {}, {})
    assert retired.value.code == "ALGORITHM_VERSION_RETIRED"


def test_rebind_is_refused_for_a_retired_version(tmp_path: Path):
    store = _authority(tmp_path)
    repository = ExternalPublicationRepository(tmp_path)
    publication = repository.ensure_publication(
        project_id="p", algorithm={"id": "a"}, version={"id": "v4"},
    )
    repository.ensure_artifact_publication(
        publication["publication_key"], {"artifact_id": "artifact-old"},
        {"compute_platform_id": "cpu"},
    )
    _tombstone(store, "v4")
    with pytest.raises(PlatformError) as retired:
        repository.rebind_artifact_publication("artifact-old", "artifact-new")
    assert retired.value.code == "ALGORITHM_VERSION_RETIRED"
