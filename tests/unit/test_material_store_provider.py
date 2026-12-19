from __future__ import annotations

from pathlib import Path

import pytest

from platform_core.material_repository import (
    MaterialRepository,
    MaterialStoreProviderError,
    material_store_admission,
    open_material_repository,
    write_material_store_admission,
)


def _project(tmp_path: Path) -> Path:
    project = tmp_path / "p1"
    project.mkdir(parents=True)
    return project


def test_default_provider_keeps_the_existing_sqlite_owner(tmp_path):
    repo = open_material_repository(_project(tmp_path), environ={})
    assert isinstance(repo, MaterialRepository)


def test_unknown_provider_is_refused(tmp_path):
    with pytest.raises(MaterialStoreProviderError, match="PROVIDER_UNKNOWN"):
        open_material_repository(
            _project(tmp_path), environ={"MATERIAL_STORE_PROVIDER": "mysql"},
        )


def test_postgres_requires_a_dsn_and_an_admission_record(tmp_path):
    project = _project(tmp_path)
    with pytest.raises(MaterialStoreProviderError, match="DSN_MISSING"):
        open_material_repository(
            project, environ={"MATERIAL_STORE_PROVIDER": "postgresql"},
        )
    with pytest.raises(MaterialStoreProviderError, match="ADMISSION_REQUIRED"):
        open_material_repository(
            project,
            environ={
                "MATERIAL_STORE_PROVIDER": "postgresql",
                "MC_MATERIAL_POSTGRES_DSN": "postgresql://db/app",
            },
        )


def test_admission_binds_the_dsn_and_blocks_stale_sqlite(tmp_path):
    project = _project(tmp_path)
    write_material_store_admission(
        project, dsn="postgresql://db/app", operator="ops", reason="migration test",
    )
    record = material_store_admission(project)
    assert record["provider"] == "postgresql"
    assert record["project_id"] == "p1"
    assert "postgresql://db/app" not in (project / "material_store_admission.json").read_text(encoding="utf-8")

    with pytest.raises(MaterialStoreProviderError, match="DSN_MISMATCH"):
        open_material_repository(
            project,
            environ={
                "MATERIAL_STORE_PROVIDER": "postgresql",
                "MC_MATERIAL_POSTGRES_DSN": "postgresql://db/other",
            },
        )
    with pytest.raises(MaterialStoreProviderError, match="ADMISSION_ACTIVE"):
        open_material_repository(project, environ={})
    # An admitted DSN opens the PostgreSQL owner (no connection until first use)
    # and must never fall back to SQLite.
    from platform_core.material_postgres_repository import PostgresMaterialRepository

    repo = open_material_repository(
        project,
        environ={
            "MATERIAL_STORE_PROVIDER": "postgresql",
            "MC_MATERIAL_POSTGRES_DSN": "postgresql://db/app",
        },
    )
    assert isinstance(repo, PostgresMaterialRepository)
    assert repo.project_id == "p1"

def test_material_postgres_row_roundtrip_keeps_the_business_payload():
    from platform_core.material_repository import (
        material_from_postgres, material_postgres_row,
    )

    row = {
        "id": "m1", "original_name": "a.jpg", "storage_source_id": "s1",
        "object_key": "k/1.jpg", "content_sha256": "a" * 64, "size_bytes": 10,
        "processing_status": "processed", "box_count": 2, "annotated": 1,
        "split": "train", "dataset_id": "d1",
    }
    stored = material_postgres_row("p1", row)
    assert stored["project_id"] == "p1" and stored["id"] == "m1"
    assert stored["filename"] == "a.jpg" and stored["payload"] == row
    assert material_from_postgres(stored)["split"] == "train"

    with pytest.raises(MaterialStoreProviderError, match="ROW_ID_REQUIRED"):
        material_postgres_row("p1", {"original_name": "x.jpg"})


def test_material_from_postgres_prefers_payload_over_columns():
    from platform_core.material_repository import material_from_postgres

    restored = material_from_postgres({
        "id": "m1", "filename": "column.jpg", "payload": {"id": "m1", "original_name": "payload.jpg"},
    })
    assert restored["original_name"] == "payload.jpg"


def test_annotation_factory_uses_the_same_admission_gate(tmp_path):
    from platform_core.annotation_repository import AnnotationRepository, open_annotation_repository
    from platform_core.material_repository import write_material_store_admission

    project = _project(tmp_path)
    assert isinstance(open_annotation_repository(project, environ={}), AnnotationRepository)

    write_material_store_admission(project, dsn="postgresql://db/app", operator="ops", reason="test")
    with pytest.raises(MaterialStoreProviderError, match="ADMISSION_ACTIVE"):
        open_annotation_repository(project, environ={})
    # A stale SQLite read is allowed only with an explicit override.
    assert isinstance(
        open_annotation_repository(project, environ={}, allow_stale_sqlite=True),
        AnnotationRepository,
    )

    from platform_core.annotation_postgres_repository import PostgresAnnotationRepository

    repository = open_annotation_repository(
        project,
        environ={
            "MATERIAL_STORE_PROVIDER": "postgresql",
            "MC_MATERIAL_POSTGRES_DSN": "postgresql://db/app",
        },
    )
    assert isinstance(repository, PostgresAnnotationRepository)
    assert repository.project_id == "p1"
