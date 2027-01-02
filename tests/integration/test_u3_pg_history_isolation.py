"""History isolation must read the admitted PostgreSQL material authority."""
from __future__ import annotations

import hashlib
import importlib
import os

import pytest


def _require_or_skip(module_name: str, reason: str):
    try:
        return importlib.import_module(module_name)
    except ImportError:
        if os.environ.get("MC_REQUIRE_POSTGRES", "").strip() == "1":
            raise RuntimeError(f"MC_REQUIRE_POSTGRES=1 but {module_name} is unavailable: {reason}")
        pytest.skip(reason, allow_module_level=True)


psycopg = _require_or_skip("psycopg", "psycopg 3 is required for PostgreSQL contracts")
DSN = os.environ.get("MC_TEST_POSTGRES_DSN", "").strip()
if not DSN:
    _require_or_skip("__missing_dsn__", "MC_TEST_POSTGRES_DSN is not configured")

PROJECT_ID = "u3-history-pg"


def _cleanup() -> None:
    with psycopg.connect(DSN) as connection:
        with connection.cursor() as cursor:
            for table in ("material_label", "material_annotation_scope", "material", "store_revision"):
                cursor.execute(f"DELETE FROM w3_material_gt.{table} WHERE project_id=%s", (PROJECT_ID,))
        connection.commit()


def test_history_isolation_reads_postgres_material_identity(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from platform_core.material_repository import open_material_repository, write_material_store_admission
    from platform_core.task_runtime.repository import TaskRepository
    from platform_core.training_material_usage import (
        TrainingMaterialUsage, admit_history_selection, assert_formal_test_independence,
    )
    from platform_core.training_splits import SplitMode, SplitRequest
    from platform_core.u3_shadow import ensure_schema
    import platform_core.training_label_tasks as labels

    with psycopg.connect(DSN) as connection:
        ensure_schema(connection)
        connection.commit()
    project = tmp_path / "projects" / PROJECT_ID
    project.mkdir(parents=True)
    _cleanup()
    try:
        write_material_store_admission(project, dsn=DSN, operator="ops", reason="history")
        monkeypatch.setenv("MATERIAL_STORE_PROVIDER", "postgresql")
        monkeypatch.setenv("MC_MATERIAL_POSTGRES_DSN", DSN)
        open_material_repository(project).upsert_many([
            {"id": f"i-{index}", "filename": f"{index}.jpg",
             "content_sha256": f"{index + 1:064x}", "size_bytes": 10}
            for index in range(3)
        ])

        repository = TaskRepository(tmp_path / "task_runtime" / "tasks.sqlite3")
        weight = project / "parent.pt"
        weight.write_bytes(b"verified checkpoint")
        digest = hashlib.sha256(weight.read_bytes()).hexdigest()
        version = {"id": "v", "training_job_id": "missing", "artifact_verified": True,
                   "verified_models": [{"sha256": digest, "verified": True}]}
        monkeypatch.setattr(labels, "_iteration_base",
                            lambda *args: (version, {"base_model_path": str(weight)}))
        context = SimpleNamespace(repository=repository, run_owned=lambda fn: fn())
        task = SimpleNamespace(project_id=PROJECT_ID, task_id="new")
        algorithm = {"id": "a", "versions": [version]}
        split = SplitRequest(SplitMode.RANDOM_TEST_FROM_TRAINING_POOL,
                             ("i-0", "i-1", "i-2"), experiment_percent=20, validation_percent=20)
        admitted, history = admit_history_selection(
            context, task, project, algorithm,
            {"history_policy": "new_for_algorithm"}, split,
        )
        assert admitted.train_image_ids == split.train_image_ids
        assert history["index_health"] == "healthy"

        index = TrainingMaterialUsage(repository)
        frozen = {"snapshot_id": "s", "images": [
            {"image_id": "i-0", "role": "test", "content_sha256": f"{1:064x}"},
        ]}
        # Same SHA256 under a different id is prior exposure, not a fresh image.
        index.record_selected(PROJECT_ID, "a", "older", {"snapshot_id": "old", "images": [
            {"image_id": "old-id", "role": "train", "content_sha256": f"{1:064x}"},
        ]})
        index.record_execution("older", first_batch=True)
        with pytest.raises(ValueError, match="TRAINING_TEST_HISTORY_EXPOSURE|TRAINING_TEST_HISTORY"):
            assert_formal_test_independence(index, frozen, PROJECT_ID, "a")
    finally:
        _cleanup()
