"""Opt-in PostgreSQL scale contract for the picker/freeze owners.

Runs only when MC_U3_SCALE_COUNT is set (20k/30k/200k). Seeding uses a bulk COPY
for the large prefix plus the formal Owner for a small prefix; every read path
under test uses the formal PostgreSQL owners, never SQLite.
"""
from __future__ import annotations

import importlib
import json
import os
import statistics
import time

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
COUNT = int(os.environ.get("MC_U3_SCALE_COUNT", "0") or 0)
if COUNT <= 0:
    pytest.skip("set MC_U3_SCALE_COUNT to run the PostgreSQL scale contract", allow_module_level=True)

from pathlib import Path  # noqa: E402

from platform_core.annotation_postgres_repository import PostgresAnnotationRepository  # noqa: E402
from platform_core.material_postgres_repository import PostgresMaterialRepository  # noqa: E402
from platform_core.training_material_picker_pg import (  # noqa: E402
    picker_page, role_page, selection_summary,
)
from platform_core.u3_shadow import ensure_schema  # noqa: E402

PROJECT_ID = f"u3-scale-{COUNT}"
OWNER_PREFIX = min(1000, COUNT)
GT_LABEL = "fire"


def _cleanup() -> None:
    with psycopg.connect(DSN) as connection:
        with connection.cursor() as cursor:
            for table in ("annotation_label_reference", "annotation", "material_label",
                          "material_annotation_scope", "material", "store_revision"):
                cursor.execute(f"DELETE FROM w3_material_gt.{table} WHERE project_id=%s", (PROJECT_ID,))
        connection.commit()


def _seed(project: Path) -> tuple[PostgresMaterialRepository, PostgresAnnotationRepository]:
    materials = PostgresMaterialRepository(project, DSN)
    annotations = PostgresAnnotationRepository(project, DSN)
    owner_rows = [
        {"id": f"m{index:07d}", "original_name": f"m{index}.jpg",
         "object_key": f"uploads/m{index}.jpg", "processing_status": "processed",
         "dataset_id": "d1", "split": "train" if index % 2 else "val"}
        for index in range(OWNER_PREFIX)
    ]
    for offset in range(0, len(owner_rows), 500):
        materials.upsert_many(owner_rows[offset:offset + 500])
    for offset in range(0, len(owner_rows), 500):
        chunk = owner_rows[offset:offset + 500]
        annotations.upsert_many([{
            "image_id": row["id"],
            "boxes": [{"label": GT_LABEL, "class_id": 0, "x1": 1, "y1": 1, "x2": 5, "y2": 5}],
            "annotation_state": "annotated", "annotation_scope": [GT_LABEL],
            "expected_version": 0,
        } for row in chunk], return_rows=True)

    remaining = COUNT - OWNER_PREFIX
    if remaining > 0:
        with psycopg.connect(DSN) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "INSERT INTO w3_material_gt.store_revision(project_id, store, revision, recorded_at) "
                    "VALUES (%s,'materials',%s,now()) ON CONFLICT (project_id, store) "
                    "DO UPDATE SET revision=EXCLUDED.revision",
                    (PROJECT_ID, COUNT),
                )
                cursor.execute(
                    "INSERT INTO w3_material_gt.store_revision(project_id, store, revision, recorded_at) "
                    "VALUES (%s,'annotations',%s,now()) ON CONFLICT (project_id, store) "
                    "DO UPDATE SET revision=EXCLUDED.revision",
                    (PROJECT_ID, COUNT // 2),
                )
                with cursor.copy(
                    "COPY w3_material_gt.material(project_id,id,filename,storage_source_id,"
                    "storage_type,object_key,content_sha256,size_bytes,etag,processing_status,"
                    "box_count,annotated,created_at,updated_at,payload) FROM STDIN"
                ) as copy:
                    for index in range(OWNER_PREFIX, COUNT):
                        material_id = f"m{index:07d}"
                        payload = {
                            "id": material_id, "original_name": f"m{index}.jpg",
                            "object_key": f"uploads/m{index}.jpg", "processing_status": "processed",
                            "dataset_id": "d1", "split": "train" if index % 2 else "val",
                        }
                        copy.write_row((
                            PROJECT_ID, material_id, f"m{index}.jpg", "", "", f"uploads/m{index}.jpg",
                            "", None, "", "processed", None, None,
                            f"2026-01-01T00:{index % 60:02d}:00+00:00",
                            f"2026-01-01T00:{index % 60:02d}:00+00:00",
                            json.dumps(payload, ensure_ascii=False),
                        ))
                with cursor.copy(
                    "COPY w3_material_gt.annotation(project_id,image_id,annotation_state,version,"
                    "content_digest,boxes,scope,created_at,updated_at) FROM STDIN"
                ) as copy:
                    for index in range(OWNER_PREFIX, COUNT, 2):
                        material_id = f"m{index:07d}"
                        boxes = [{"label": GT_LABEL, "class_id": 0, "x1": 1, "y1": 1, "x2": 5, "y2": 5}]
                        copy.write_row((
                            PROJECT_ID, material_id, "annotated", 1,
                            f"{index:064d}", json.dumps(boxes, ensure_ascii=False),
                            json.dumps([GT_LABEL]), "2026-01-01T00:00:00+00:00",
                            "2026-01-01T00:00:00+00:00",
                        ))
                with cursor.copy(
                    "COPY w3_material_gt.annotation_label_reference(project_id,image_id,label_code,"
                    "box_count,scope_ref,annotation_state,source_kind) FROM STDIN"
                ) as copy:
                    for index in range(OWNER_PREFIX, COUNT, 2):
                        copy.write_row((PROJECT_ID, f"m{index:07d}", GT_LABEL, 1, 1, "annotated", "postgresql"))
            connection.commit()
    return materials, annotations


def _timings(action, repeat: int = 5) -> dict:
    samples = []
    for _ in range(repeat):
        started = time.perf_counter()
        action()
        samples.append((time.perf_counter() - started) * 1000)
    return {
        "p50_ms": round(statistics.median(samples), 2),
        "p95_ms": round(sorted(samples)[max(0, int(len(samples) * 0.95) - 1)], 2),
        "samples": len(samples),
    }


def test_postgres_picker_scale(tmp_path):
    try:
        import resource
    except ImportError:  # Windows/CI-without-resource
        resource = None

    project = tmp_path / PROJECT_ID
    project.mkdir(parents=True)
    with psycopg.connect(DSN) as connection:
        ensure_schema(connection)
        connection.commit()
    _cleanup()
    try:
        materials, annotations = _seed(project)
        expected_gt = OWNER_PREFIX + (COUNT - OWNER_PREFIX + 1) // 2

        first = picker_page(
            materials, annotations, limit=60, page=1, labels=[GT_LABEL],
            filters={"dataset_id": "d1"}, count_mode="exact", include_payload=True,
        )
        assert first["total"] == expected_gt
        assert len(first["items"]) == min(60, expected_gt)
        metrics = {
            "count": COUNT,
            "gt_expected": expected_gt,
            "picker_page": _timings(lambda: picker_page(
                materials, annotations, limit=60, page=1, labels=[GT_LABEL],
                filters={"dataset_id": "d1"}, count_mode="deferred", include_payload=True,
            )),
            "picker_deep_page": _timings(lambda: picker_page(
                materials, annotations, limit=60, page=max(1, expected_gt // 120),
                labels=[GT_LABEL], filters={"dataset_id": "d1"},
                count_mode="deferred", include_payload=True,
            )),
        }
        if COUNT <= 30000:
            # Exact role counting scans every candidate; keep it to the 20k job.
            metrics["role_page"] = _timings(lambda: role_page(
                materials, annotations, {"effective_label_codes": [GT_LABEL]}, limit=60,
            ), repeat=2)
        selected = [f"m{index:07d}" for index in range(min(20000, COUNT))]
        summary = selection_summary(materials, annotations, selected)
        assert summary["requested_count"] == len(selected)
        metrics["summary_20000"] = _timings(
            lambda: selection_summary(materials, annotations, selected), repeat=2,
        )
        metrics["maxrss_kb"] = (
            resource.getrusage(resource.RUSAGE_SELF).ru_maxrss if resource else None
        )
        print("U3_SCALE_METRICS " + json.dumps(metrics, sort_keys=True))
    finally:
        _cleanup()
