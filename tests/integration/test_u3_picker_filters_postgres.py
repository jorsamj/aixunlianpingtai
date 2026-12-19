"""Picker filter contracts on the PostgreSQL read provider (isolated PG)."""
from __future__ import annotations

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

from platform_core.material_postgres_repository import PostgresMaterialRepository  # noqa: E402
from platform_core.training_material_picker_read import (  # noqa: E402
    PickerFilter, PickerQuery, PostgresPickerReadProvider,
)
from platform_core.u3_shadow import ensure_schema  # noqa: E402

PROJECT_ID = "u3-picker-filters"


def _cleanup() -> None:
    with psycopg.connect(DSN) as connection:
        with connection.cursor() as cursor:
            for table in ("material_label", "material_annotation_scope", "material", "store_revision"):
                cursor.execute(f"DELETE FROM w3_material_gt.{table} WHERE project_id=%s", (PROJECT_ID,))
        connection.commit()


def _ids(filters: PickerFilter) -> list[str]:
    query = PickerQuery(project_id=PROJECT_ID, filters=filters, verify_owner=False)
    clauses, params = PostgresPickerReadProvider._where(query)
    with psycopg.connect(DSN) as connection, connection.cursor() as cursor:
        cursor.execute(
            "SELECT m.id FROM w3_material_gt.material m WHERE "
            + " AND ".join(clauses) + " ORDER BY m.id",
            params,
        )
        return [str(row[0]) for row in cursor.fetchall()]


def test_picker_provider_filters_dataset_split_quality_and_batch(tmp_path):
    project = tmp_path / PROJECT_ID
    project.mkdir(parents=True)
    with psycopg.connect(DSN) as connection:
        ensure_schema(connection)
        connection.commit()
    _cleanup()
    try:
        materials = PostgresMaterialRepository(project, DSN)
        rows = [
            {"id": "p1", "original_name": "a.jpg", "object_key": "uploads/a.jpg",
             "processing_status": "processed", "dataset_id": "d1", "split": "train",
             "import_batch_id": "batch-a"},
            {"id": "p2", "original_name": "b.jpg", "object_key": "uploads/b.jpg",
             "processing_status": "processed", "dataset_id": "d2", "split": "val",
             "import_batch_id": "batch-b"},
            {"id": "p3", "original_name": "c.jpg", "object_key": "uploads/c.jpg",
             "processing_status": "processed", "split": "train"},
        ]
        materials.upsert_many(rows)

        assert _ids(PickerFilter(dataset_id="d1")) == ["p1"]
        assert _ids(PickerFilter(split="train")) == ["p1", "p3"]
        assert _ids(PickerFilter(source_batch_id="batch-b")) == ["p2"]
        assert _ids(PickerFilter(dataset_id="default")) == ["p3"]
    finally:
        _cleanup()
