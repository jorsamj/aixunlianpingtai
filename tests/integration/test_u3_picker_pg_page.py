"""Picker page engine on PostgreSQL (isolated real PostgreSQL)."""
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

from platform_core.annotation_postgres_repository import PostgresAnnotationRepository  # noqa: E402
from platform_core.material_postgres_repository import PostgresMaterialRepository  # noqa: E402
from platform_core.training_material_picker_pg import picker_page, selection_summary  # noqa: E402
from platform_core.u3_shadow import ensure_schema  # noqa: E402

PROJECT_ID = "u3-picker-page"


def _cleanup() -> None:
    with psycopg.connect(DSN) as connection:
        with connection.cursor() as cursor:
            for table in ("annotation_label_reference", "annotation", "material_label",
                          "material_annotation_scope", "material", "store_revision"):
                cursor.execute(f"DELETE FROM w3_material_gt.{table} WHERE project_id=%s", (PROJECT_ID,))
        connection.commit()


def test_picker_page_reads_formal_gt_and_payload_filters(tmp_path, monkeypatch):
    project = tmp_path / PROJECT_ID
    project.mkdir(parents=True)
    with psycopg.connect(DSN) as connection:
        ensure_schema(connection)
        connection.commit()
    _cleanup()
    try:
        materials = PostgresMaterialRepository(project, DSN)
        rows = [
            {"id": "m1", "original_name": "a.jpg", "object_key": "uploads/a.jpg",
             "processing_status": "processed", "dataset_id": "d1", "split": "train"},
            {"id": "m2", "original_name": "b.jpg", "object_key": "uploads/b.jpg",
             "processing_status": "processed", "dataset_id": "d1", "split": "val"},
            {"id": "m3", "original_name": "c.jpg", "object_key": "uploads/c.jpg",
             "processing_status": "processed", "dataset_id": "d2", "split": "train"},
        ]
        materials.upsert_many(rows)
        annotations = PostgresAnnotationRepository(project, DSN)
        box = [{"label": "fire", "class_id": 0, "x1": 1, "y1": 1, "x2": 5, "y2": 5}]
        annotations.upsert("m1", box, annotation_state="annotated", annotation_scope=["fire"], expected_version=0)
        annotations.upsert("m2", box, annotation_state="annotated", annotation_scope=["fire"], expected_version=0)

        page = picker_page(
            materials, annotations, include_payload=True, limit=10, page=1, labels=["fire"],
            filters={"dataset_id": "d1", "split": "train"},
        )
        assert [item["id"] for item in page["items"]] == ["m1"]
        assert page["total"] == 1
        assert page["annotation_revision"] >= 1

        page = picker_page(
            materials, annotations, include_payload=True, limit=10, page=1, labels=["fire"],
            filters={"usage_excluded_image_ids": ["m1"]},
        )
        assert [item["id"] for item in page["items"]] == ["m2"]

        intersection = picker_page(
            materials, annotations, include_payload=True, limit=10, page=1,
            filters={"image_ids": ["m1", "m2"], "usage_image_ids": ["m2"]},
        )
        assert [item["id"] for item in intersection["items"]] == ["m2"]
        empty_usage = picker_page(
            materials, annotations, include_payload=True, limit=10, page=1,
            filters={"usage_image_ids": []},
        )
        assert empty_usage["items"] == [] and empty_usage["total"] == 0
        empty_scope = picker_page(
            materials, annotations, include_payload=True, limit=10, page=1,
            filters={"image_ids": []},
        )
        assert empty_scope["items"] == [] and empty_scope["total"] == 0

        page = picker_page(
            materials, annotations, include_payload=True, limit=1, page=1, labels=["fire"], filters={},
        )
        assert page["total"] == 2 and page["has_next"] is True and len(page["items"]) == 1

        from platform_core.training_material_picker_pg import role_page

        contract = {"effective_label_codes": ["fire"]}
        roles = role_page(materials, annotations, contract, limit=10)
        assert roles["total"] == 3
        assert sum(roles["sample_role_counts"].values()) == 3
        positives = role_page(materials, annotations, contract, sample_role="positive", limit=10)
        assert all(item["sample_role"] == "positive" for item in positives["items"])
        assert positives["total"] == roles["sample_role_counts"]["positive"]

        summary = selection_summary(materials, annotations, ["m1", "m2", "absent"])
        assert summary["requested_count"] == 3
        assert summary["matched_count"] == 2
        assert summary["missing_image_ids"] == ["absent"]
        assert summary["eligible_count"] == 2
        assert summary["pending_annotation_count"] == 0
        assert summary["label_counts"]["fire"] == 2
        assert summary["annotation_revision"] == annotations.current_revision()

        first = picker_page(
            materials, annotations, include_payload=True, limit=1, labels=["fire"], filters={}, sort_order="oldest",
        )
        assert [item["id"] for item in first["items"]] == ["m1"]
        assert first["next_cursor"]
        second = picker_page(
            materials, annotations, include_payload=True, limit=1, labels=["fire"], filters={},
            sort_order="oldest", cursor=first["next_cursor"],
        )
        assert [item["id"] for item in second["items"]] == ["m2"]

        import platform_core.training_material_picker_api as picker_api

        monkeypatch.setattr(
            picker_api, "_cached_usage_pool",
            lambda *_args, **_kwargs: {"excluded_image_ids": ["m1"]},
        )
        page = picker_page(
            materials, annotations, include_payload=True, limit=10, page=1,
            filters={"__usage_sql_exclusion": {
                "path": str(tmp_path / "tasks.sqlite3"), "algorithm_id": "alg-1",
                "revision": "1", "role": "train", "include_train_history": True,
            }},
        )
        assert {item["id"] for item in page["items"]} == {"m2", "m3"}
    finally:
        _cleanup()

def test_selection_context_reads_admitted_provider_revisions(tmp_path, monkeypatch):
    from platform_core.material_repository import write_material_store_admission
    from platform_core.training_selection_reference import selection_context

    data = tmp_path / "data"
    project = data / "projects" / PROJECT_ID
    project.mkdir(parents=True)
    with psycopg.connect(DSN) as connection:
        ensure_schema(connection)
        connection.commit()
    _cleanup()
    try:
        materials = PostgresMaterialRepository(project, DSN)
        materials.upsert({"id": "ctx1", "original_name": "x.jpg", "object_key": "uploads/x.jpg"})
        write_material_store_admission(project, dsn=DSN, operator="ops", reason="test")
        monkeypatch.setenv("MATERIAL_STORE_PROVIDER", "postgresql")
        monkeypatch.setenv("MC_MATERIAL_POSTGRES_DSN", DSN)
        context = selection_context(
            data, PROJECT_ID, {"algorithm_asset_id": "alg-1"}, "train",
        )
        assert context["revisions"][0] == str(materials.current_revision())
        assert context["revisions"][0] != "0"
    finally:
        _cleanup()

def test_selected_project_images_merges_pg_gt(tmp_path, monkeypatch):
    from platform_core.training_tasks import _selected_project_images

    project = tmp_path / PROJECT_ID
    project.mkdir(parents=True)
    with psycopg.connect(DSN) as connection:
        ensure_schema(connection)
        connection.commit()
    _cleanup()
    try:
        materials = PostgresMaterialRepository(project, DSN)
        materials.upsert({"id": "m1", "original_name": "a.jpg", "object_key": "uploads/a.jpg"})
        annotations = PostgresAnnotationRepository(project, DSN)
        box = [{"label": "fire", "class_id": 0, "x1": 1, "y1": 1, "x2": 5, "y2": 5}]
        annotations.upsert("m1", box, annotation_state="annotated", annotation_scope=["fire"], expected_version=0)
        from platform_core.material_repository import write_material_store_admission
        write_material_store_admission(project, dsn=DSN, operator="ops", reason="test")
        monkeypatch.setenv("MATERIAL_STORE_PROVIDER", "postgresql")
        monkeypatch.setenv("MC_MATERIAL_POSTGRES_DSN", DSN)
        rows = _selected_project_images(materials, project, ["m1"])
        assert rows[0]["id"] == "m1"
        assert rows[0]["annotation_state"] == "annotated"
        assert rows[0]["boxes"][0]["label"] == "fire"
        assert rows[0]["annotated"] is True
    finally:
        _cleanup()

def test_zip_sources_page_reads_postgres_batches(tmp_path):
    from platform_core.zip_fixed_training import sources_page

    project = tmp_path / PROJECT_ID
    project.mkdir(parents=True)
    with psycopg.connect(DSN) as connection:
        ensure_schema(connection)
        connection.commit()
    _cleanup()
    try:
        materials = PostgresMaterialRepository(project, DSN)
        materials.upsert_many([
            {"id": "z1", "original_name": "a.jpg", "object_key": "uploads/a.jpg",
             "import_batch_id": "batch-1", "zip_folder_source": {"job_id": "batch-1"}},
            {"id": "z2", "original_name": "b.jpg", "object_key": "uploads/b.jpg",
             "import_batch_id": "batch-1", "zip_folder_source": {"job_id": "batch-1"}},
            {"id": "z3", "original_name": "c.jpg", "object_key": "uploads/c.jpg",
             "import_batch_id": "batch-2", "zip_folder_source": {"job_id": "batch-2"}},
        ])
        page = sources_page(materials, 0, 10)
        counts = {item["job_id"]: item["image_count"] for item in page["items"]}
        assert counts == {"batch-1": 2, "batch-2": 1}
        assert page["next_offset"] is None
    finally:
        _cleanup()

def test_role_page_cache_invalidates_on_annotation_change(tmp_path):
    from platform_core.training_material_picker_pg import role_page

    project = tmp_path / PROJECT_ID
    project.mkdir(parents=True)
    with psycopg.connect(DSN) as connection:
        ensure_schema(connection)
        connection.commit()
    _cleanup()
    try:
        materials = PostgresMaterialRepository(project, DSN)
        annotations = PostgresAnnotationRepository(project, DSN)
        materials.upsert_many([
            {"id": "m1", "original_name": "a.jpg", "object_key": "uploads/a.jpg",
             "processing_status": "processed", "dataset_id": "d1"},
            {"id": "m2", "original_name": "b.jpg", "object_key": "uploads/b.jpg",
             "processing_status": "processed", "dataset_id": "d1"},
        ])
        box = [{"label": "fire", "class_id": 0, "x1": 1, "y1": 1, "x2": 5, "y2": 5}]
        annotations.upsert("m1", box, annotation_state="annotated",
                           annotation_scope=["fire"], expected_version=0)
        contract = {"effective_label_codes": ["fire"]}
        first = role_page(materials, annotations, contract, limit=10)
        assert first["sample_role_counts"]["positive"] == 1

        annotations.upsert("m2", box, annotation_state="annotated",
                           annotation_scope=["fire"], expected_version=0)
        second = role_page(materials, annotations, contract, limit=10)
        assert second["sample_role_counts"]["positive"] == 2
        assert second["annotation_revision"] != first["annotation_revision"]
    finally:
        _cleanup()

def test_role_cache_key_binds_authority_and_never_publishes_stale(tmp_path, monkeypatch):
    from platform_core import training_material_picker_pg as picker_pg
    from platform_core.training_material_picker_pg import role_page

    project = tmp_path / PROJECT_ID
    project.mkdir(parents=True)
    with psycopg.connect(DSN) as connection:
        ensure_schema(connection)
        connection.commit()
    _cleanup()
    try:
        materials = PostgresMaterialRepository(project, DSN)
        annotations = PostgresAnnotationRepository(project, DSN)
        materials.upsert_many([
            {"id": "m1", "original_name": "a.jpg", "object_key": "uploads/a.jpg",
             "processing_status": "processed", "dataset_id": "d1"},
        ])
        box = [{"label": "fire", "class_id": 0, "x1": 1, "y1": 1, "x2": 5, "y2": 5}]
        annotations.upsert("m1", box, annotation_state="annotated",
                           annotation_scope=["fire"], expected_version=0)
        contract = {"effective_label_codes": ["fire"]}
        with picker_pg._ROLE_INDEX_LOCK:
            picker_pg._ROLE_INDEX_CACHE.clear()
            picker_pg._ROLE_INDEX_ORDER.clear()

        keys = []
        monkeypatch.setattr(picker_pg, "_role_cache_get", lambda key: keys.append(key) or None)
        role_page(materials, annotations, contract, limit=10)
        materials.dsn = DSN + ("&" if "?" in DSN else "?") + "application_name=scale-identity"
        role_page(materials, annotations, contract, limit=10)
        assert keys[0] != keys[1], "different PG authorities must not share the role index"

        with picker_pg._ROLE_INDEX_LOCK:
            picker_pg._ROLE_INDEX_CACHE.clear()
            picker_pg._ROLE_INDEX_ORDER.clear()
        puts = []
        monkeypatch.setattr(picker_pg, "_role_cache_put", lambda key, value: puts.append(key))
        revisions = iter([int(annotations.current_revision()), int(annotations.current_revision()) + 1])
        monkeypatch.setattr(annotations, "current_revision", lambda: next(revisions))
        with pytest.raises(ValueError, match="素材或标注已更新"):
            role_page(materials, annotations, contract, limit=10)
        assert puts == [], "a stale index must never be published"
    finally:
        _cleanup()
