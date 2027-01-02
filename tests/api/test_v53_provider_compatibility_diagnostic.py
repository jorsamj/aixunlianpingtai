"""Provider-boundary regressions for v53 compatibility reads.

They preserve the default SQLite entry and do not change v53 ownership,
permissions, recovery hooks, or any cutover decision.
"""

from __future__ import annotations

import pytest

import app as platform
from platform_core.annotation_repository import AnnotationRepository, open_annotation_repository
from platform_core.material_repository import (
    MaterialStoreProviderError,
    open_material_repository,
    write_material_store_admission,
)


def test_v53_default_sqlite_core_revisions_and_snapshot_stay_unchanged(seeded_project):
    project, _ = seeded_project
    revisions = platform._v53_core_revisions(project)
    assert set(revisions) == {"algorithm", "material", "annotation", "project", "datasets"}
    assert all(isinstance(revisions[key], int) for key in ("algorithm", "material", "annotation"))
    assert all(isinstance(revisions[key], str) for key in ("project", "datasets"))
    snapshot = platform._v53_build_core_snapshot(project)
    assert snapshot["core_only"] is True
    assert snapshot["core_revisions"] == revisions
    assert snapshot["project"]["id"] == project
    assert snapshot["algorithm_revision"] == revisions["algorithm"]


def test_selected_postgres_without_dsn_or_admission_refuses_existing_sqlite(seeded_project, monkeypatch):
    project, _ = seeded_project
    project_path = platform.project_dir(project)
    assert platform._v53_core_revisions(project) is not None
    monkeypatch.setenv("MATERIAL_STORE_PROVIDER", "postgresql")
    monkeypatch.delenv("MC_MATERIAL_POSTGRES_DSN", raising=False)
    with pytest.raises(MaterialStoreProviderError, match="DSN_MISSING"):
        platform._v53_core_revisions(project)
    with pytest.raises(MaterialStoreProviderError, match="DSN_MISSING"):
        platform._v53_build_core_snapshot(project)
    with pytest.raises(MaterialStoreProviderError, match="DSN_MISSING"):
        open_material_repository(project_path)
    with pytest.raises(MaterialStoreProviderError, match="DSN_MISSING"):
        open_annotation_repository(project_path)

    monkeypatch.setenv("MC_MATERIAL_POSTGRES_DSN", "postgresql://unavailable.invalid/u3")
    with pytest.raises(MaterialStoreProviderError, match="ADMISSION_REQUIRED"):
        open_material_repository(project_path)
    assert isinstance(AnnotationRepository(project_path), AnnotationRepository)


def test_selected_postgres_provider_unavailable_refuses_without_sqlite_fallback(
    seeded_project, monkeypatch,
):
    project, _ = seeded_project
    project_path = platform.project_dir(project)
    dsn = "postgresql://provider-unavailable.invalid/u3"
    write_material_store_admission(
        project_path, dsn=dsn, operator="isolated-test", reason="Batch 5 fail-closed probe",
    )
    monkeypatch.setenv("MATERIAL_STORE_PROVIDER", "postgresql")
    monkeypatch.setenv("MC_MATERIAL_POSTGRES_DSN", dsn)
    from platform_core.annotation_postgres_repository import PostgresAnnotationRepository
    from platform_core.material_postgres_repository import PostgresMaterialRepository

    material_attempts = []
    annotation_attempts = []

    def unavailable_material(self):
        material_attempts.append(self.project_id)
        raise OSError("isolated PostgreSQL provider unavailable")

    def unavailable_annotation(self):
        annotation_attempts.append(self.project_id)
        raise OSError("isolated PostgreSQL provider unavailable")

    monkeypatch.setattr(PostgresMaterialRepository, "_connect", unavailable_material)
    monkeypatch.setattr(PostgresAnnotationRepository, "_connect", unavailable_annotation)
    material = open_material_repository(project_path)
    annotation = open_annotation_repository(project_path)
    assert isinstance(material, PostgresMaterialRepository)
    assert isinstance(annotation, PostgresAnnotationRepository)
    with pytest.raises(OSError, match="provider unavailable"):
        platform._v53_core_revisions(project)
    assert material_attempts == [project]
    # The public v63/annotation factory is fail-closed too; the direct class is
    # only the v53 compatibility defect recorded in the next diagnostic test.
    with pytest.raises(OSError, match="provider unavailable"):
        annotation.current_revision()
    assert annotation_attempts == [project]


def test_v53_core_revisions_selects_annotation_factory_and_refuses_without_dsn(
    seeded_project, monkeypatch,
):
    """The annotation revision must come from the selected provider factory."""
    project, _ = seeded_project
    baseline = platform._v53_core_revisions(project)
    material_summary = platform.material_store(project).summary()
    calls = []

    class SelectedMaterialStore:
        def current_revision(self):
            return baseline["material"] + 41

        def summary(self):
            return dict(material_summary)

    monkeypatch.setenv("MATERIAL_STORE_PROVIDER", "postgresql")
    monkeypatch.delenv("MC_MATERIAL_POSTGRES_DSN", raising=False)
    monkeypatch.delenv("ALGORITHM_STORE_PROVIDER", raising=False)
    monkeypatch.setattr(platform, "material_store", lambda _project: SelectedMaterialStore())
    original_factory = platform.open_annotation_repository

    def tracked_factory(*args, **kwargs):
        calls.append("annotation")
        return original_factory(*args, **kwargs)

    monkeypatch.setattr(platform, "open_annotation_repository", tracked_factory)
    with pytest.raises(MaterialStoreProviderError, match="DSN_MISSING"):
        platform._v53_core_revisions(project)
    with pytest.raises(MaterialStoreProviderError, match="DSN_MISSING"):
        platform._v53_build_core_snapshot(project)
    with pytest.raises(MaterialStoreProviderError, match="DSN_MISSING"):
        platform._v53_build_snapshot(project, core_only=False)
    assert calls
    with pytest.raises(MaterialStoreProviderError, match="DSN_MISSING"):
        open_annotation_repository(platform.project_dir(project))


def test_v53_core_revisions_algorithm_source_is_provider_aware(seeded_project, monkeypatch):
    """Positive source evidence: selecting unavailable PG for algorithms refuses."""
    project, _ = seeded_project
    monkeypatch.setenv("ALGORITHM_STORE_PROVIDER", "postgresql")
    monkeypatch.delenv("ALGORITHM_STORE_POSTGRES_DSN", raising=False)
    from platform_core.algorithm_repository import AlgorithmProviderConfigError
    with pytest.raises(AlgorithmProviderConfigError) as revisions_error:
        platform._v53_core_revisions(project)
    assert revisions_error.value.code == "ALGORITHM_POSTGRES_DSN_MISSING"
    with pytest.raises(AlgorithmProviderConfigError) as snapshot_error:
        platform._v53_build_core_snapshot(project)
    assert snapshot_error.value.code == "ALGORITHM_POSTGRES_DSN_MISSING"


def test_v53_core_snapshot_does_not_mix_injected_material_with_sqlite_annotation(
    seeded_project, monkeypatch,
):
    """A provider switch cannot publish an old SQLite annotation summary."""
    project, _ = seeded_project
    baseline = platform._v53_core_revisions(project)
    sqlite_annotation = AnnotationRepository(platform.project_dir(project)).summary()

    class SelectedMaterialStore:
        def current_revision(self):
            return baseline["material"] + 58

        def summary(self):
            return {"revision": baseline["material"] + 58, "source": "injected-provider-aware-store"}

    monkeypatch.setenv("MATERIAL_STORE_PROVIDER", "postgresql")
    monkeypatch.delenv("MC_MATERIAL_POSTGRES_DSN", raising=False)
    monkeypatch.delenv("ALGORITHM_STORE_PROVIDER", raising=False)
    monkeypatch.setattr(platform, "material_store", lambda _project: SelectedMaterialStore())
    with pytest.raises(MaterialStoreProviderError, match="DSN_MISSING"):
        platform._v53_build_core_snapshot(project)
    assert sqlite_annotation == AnnotationRepository(platform.project_dir(project)).summary()
