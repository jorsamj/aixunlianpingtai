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
    # The admitted DSN reaches the PostgreSQL owner entry point and fails closed
    # until that provider is implemented; it never falls back to SQLite.
    with pytest.raises(MaterialStoreProviderError, match="POSTGRES_PROVIDER_UNAVAILABLE"):
        open_material_repository(
            project,
            environ={
                "MATERIAL_STORE_PROVIDER": "postgresql",
                "MC_MATERIAL_POSTGRES_DSN": "postgresql://db/app",
            },
        )
