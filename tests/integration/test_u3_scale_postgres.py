"""Opt-in PostgreSQL scale contract: paging, role counts and real input freezes.

Run only with MC_U3_SCALE_COUNT=20000|30000|200000 in CI. Seeding uses COPY for
speed but writes rows that satisfy the formal material/GT/label/dataset contract;
every read and freeze uses the real PostgreSQL owners and the real freeze
primitive (no selection-summary or ZIP preview substitutes).
"""
from __future__ import annotations

import importlib
import json
import math
import os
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
from platform_core.material_repository import write_material_store_admission  # noqa: E402
from platform_core.negative_pool import open_negative_pool  # noqa: E402
from platform_core.training_selection_reference import (  # noqa: E402
    freeze_selection, read_selection, selection_context,
)
from platform_core.training_material_usage import TrainingMaterialUsage  # noqa: E402
from platform_core.training_splits import SplitMode, SplitRequest  # noqa: E402
from platform_core.training_tasks import (  # noqa: E402
    freeze_training_inputs, resolve_training_input_freeze,
)
from platform_core.u3_shadow import ensure_schema  # noqa: E402

PROJECT_ID = f"u3-scale-{COUNT}"
# The 20k/30k contracts require 16000/4000 and 24000/6000 plus an independent
# Test set of two, so those runs seed COUNT + 2 rows.
TOTAL = COUNT + 2 if COUNT in (20000, 30000) else COUNT
OWNER_PREFIX = min(1000, TOTAL)
GT_LABEL = "fire"
SCALE_ALGORITHM = "scale-alg"


def _split_plan(count: int) -> tuple[int, int]:
    """Train/Val sizes; Test is always the final two rows."""
    if COUNT == 20000:
        return 16000, 4000
    if COUNT == 30000:
        return 24000, 6000
    if count >= 200000:
        return 160000, 40000
    train = max(1, int((count - 2) * 0.8))
    return train, max(1, count - 2 - train)


def _split_for(index: int, train: int, val: int) -> str:
    if index < train:
        return "train"
    if index < train + val:
        return "val"
    return "test"


def _cleanup() -> None:
    with psycopg.connect(DSN) as connection:
        with connection.cursor() as cursor:
            for table in ("annotation_label_reference", "annotation", "material_label",
                          "material_annotation_scope", "material", "store_revision"):
                cursor.execute(f"DELETE FROM w3_material_gt.{table} WHERE project_id=%s", (PROJECT_ID,))
        connection.commit()


def _seed(project: Path):
    train, val = _split_plan(TOTAL)
    materials = PostgresMaterialRepository(project, DSN)
    annotations = PostgresAnnotationRepository(project, DSN)
    rows = [
        {"id": f"m{index:07d}", "original_name": f"m{index}.jpg",
         "object_key": f"uploads/m{index}.jpg", "processing_status": "processed",
         "dataset_id": "d1", "split": _split_for(index, train, val),
         "content_sha256": f"{index:064d}", "size_bytes": 1024,
         "width": 128, "height": 128}
        for index in range(OWNER_PREFIX)
    ]
    for offset in range(0, len(rows), 500):
        materials.upsert_many(rows[offset:offset + 500])
    box = [{"label": GT_LABEL, "class_id": 0, "x1": 1, "y1": 1, "x2": 5, "y2": 5}]
    for offset in range(0, len(rows), 500):
        chunk = rows[offset:offset + 500]
        annotations.upsert_many([{
            "image_id": row["id"], "boxes": box, "annotation_state": "annotated",
            "annotation_scope": [GT_LABEL], "expected_version": 0,
        } for row in chunk])

    remaining = TOTAL - OWNER_PREFIX
    if remaining > 0:
        stamp = "2026-01-01T00:00:00+00:00"
        with psycopg.connect(DSN) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "INSERT INTO w3_material_gt.store_revision(project_id, store, revision, recorded_at) "
                    "VALUES (%s,'materials',%s,now()) ON CONFLICT (project_id, store) "
                    "DO UPDATE SET revision=EXCLUDED.revision",
                    (PROJECT_ID, TOTAL),
                )
                cursor.execute(
                    "INSERT INTO w3_material_gt.store_revision(project_id, store, revision, recorded_at) "
                    "VALUES (%s,'annotations',%s,now()) ON CONFLICT (project_id, store) "
                    "DO UPDATE SET revision=EXCLUDED.revision",
                    (PROJECT_ID, TOTAL),
                )
                payloads = []
                for index in range(OWNER_PREFIX, TOTAL):
                    payloads.append((
                        PROJECT_ID, f"m{index:07d}", f"m{index}.jpg", "", "",
                        f"uploads/m{index}.jpg", f"{index:064d}", 1024, "", "processed",
                        None, None, stamp, stamp,
                        json.dumps({
                            "id": f"m{index:07d}", "original_name": f"m{index}.jpg",
                            "object_key": f"uploads/m{index}.jpg", "processing_status": "processed",
                            "dataset_id": "d1", "split": _split_for(index, train, val),
                            "content_sha256": f"{index:064d}", "size_bytes": 1024,
                            "width": 128, "height": 128,
                        }, ensure_ascii=False),
                    ))
                with cursor.copy(
                    "COPY w3_material_gt.material(project_id,id,filename,storage_source_id,"
                    "storage_type,object_key,content_sha256,size_bytes,etag,processing_status,"
                    "box_count,annotated,created_at,updated_at,payload) FROM STDIN"
                ) as copy:
                    for row in payloads:
                        copy.write_row(row)
                with cursor.copy(
                    "COPY w3_material_gt.annotation(project_id,image_id,annotation_state,version,"
                    "content_digest,boxes,scope,created_at,updated_at) FROM STDIN"
                ) as copy:
                    for index in range(OWNER_PREFIX, TOTAL):
                        copy.write_row((
                            PROJECT_ID, f"m{index:07d}", "annotated", 1,
                            f"{index:064d}", json.dumps(box, ensure_ascii=False),
                            json.dumps([GT_LABEL]), stamp, stamp,
                        ))
                with cursor.copy(
                    "COPY w3_material_gt.annotation_label_reference(project_id,image_id,label_code,"
                    "box_count,scope_ref,annotation_state,source_kind) FROM STDIN"
                ) as copy:
                    for index in range(OWNER_PREFIX, TOTAL):
                        copy.write_row((PROJECT_ID, f"m{index:07d}", GT_LABEL, 1, 1, "annotated", "postgresql"))
            connection.commit()
    return materials, annotations


def _timings(action, repeat: int) -> dict:
    samples = []
    for _ in range(repeat):
        started = time.perf_counter()
        action()
        samples.append((time.perf_counter() - started) * 1000)
    ordered = sorted(samples)
    p95_index = max(0, math.ceil(0.95 * len(ordered)) - 1)
    return {
        "p50_ms": round(ordered[len(ordered) // 2], 2),
        "p95_ms": round(ordered[p95_index], 2),
        "samples": len(ordered),
    }


def _sql_diagnostics(deep_offset: int) -> dict | None:
    """Explain the two hot read shapes once at 200k (diagnostics, not tuning)."""
    if COUNT < 200000:
        return None
    where = (
        "FROM w3_material_gt.material m "
        "WHERE m.project_id=%s AND m.processing_status='processed' "
        "AND EXISTS (SELECT 1 FROM w3_material_gt.annotation_label_reference r "
        "WHERE r.project_id=m.project_id AND r.image_id=m.id AND r.label_code=%s)"
    )

    def summary(plan) -> dict:
        entry = plan[0] if isinstance(plan, list) else plan
        root = entry.get("Plan") or {}
        return {
            "planning_ms": entry.get("Planning Time"),
            "execution_ms": entry.get("Execution Time"),
            "shared_hit_blocks": root.get("Shared Hit Blocks"),
            "shared_read_blocks": root.get("Shared Read Blocks"),
            "rows": root.get("Actual Rows"),
        }

    with psycopg.connect(DSN) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) SELECT count(*) " + where,
                (PROJECT_ID, GT_LABEL),
            )
            count_plan = summary(cursor.fetchone()[0])
            cursor.execute(
                "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) SELECT m.id " + where
                + " ORDER BY m.id LIMIT 60 OFFSET %s",
                (PROJECT_ID, GT_LABEL, int(deep_offset)),
            )
            page_plan = summary(cursor.fetchone()[0])
    return {"count": count_plan, "page": page_plan}


def _role_ids(connection, role: str) -> list[str]:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT id FROM w3_material_gt.material WHERE project_id=%s "
            "AND payload->>'split'=%s ORDER BY id",
            (PROJECT_ID, role),
        )
        return [str(row[0]) for row in cursor.fetchall()]


def test_postgres_picker_and_training_input_scale(tmp_path):
    try:
        import resource
    except ImportError:
        resource = None

    project = tmp_path / "projects" / PROJECT_ID
    project.mkdir(parents=True)
    (project / "meta.json").write_text(json.dumps({
        "id": PROJECT_ID, "name": PROJECT_ID,
        "labels": [{"code": GT_LABEL, "class_id": 0, "status": "active"}],
        "label_meta": [{"code": GT_LABEL, "class_id": 0, "status": "active"}],
    }), encoding="utf-8")
    with psycopg.connect(DSN) as connection:
        ensure_schema(connection)
        connection.commit()
    _cleanup()
    try:
        materials, annotations = _seed(project)
        train_n, val_n = _split_plan(TOTAL)
        expected_gt = TOTAL
        metrics = {"count": TOTAL, "gt_expected": expected_gt,
                   "train": train_n, "validation": val_n, "test": TOTAL - train_n - val_n}

        exact = picker_page(
            materials, annotations, limit=60, page=1, labels=[GT_LABEL],
            filters={"dataset_id": "d1"}, count_mode="exact", include_payload=True,
        )
        assert exact["total"] == expected_gt
        deferred = picker_page(
            materials, annotations, limit=60, page=1, labels=[GT_LABEL],
            filters={"dataset_id": "d1"}, count_mode="deferred", include_payload=True,
        )
        assert len(deferred["items"]) == 60
        metrics["picker_exact"] = _timings(lambda: picker_page(
            materials, annotations, limit=60, page=1, labels=[GT_LABEL],
            filters={"dataset_id": "d1"}, count_mode="exact", include_payload=True,
        ), repeat=5)
        metrics["picker_deferred"] = _timings(lambda: picker_page(
            materials, annotations, limit=60, page=1, labels=[GT_LABEL],
            filters={"dataset_id": "d1"}, count_mode="deferred", include_payload=True,
        ), repeat=5)
        deep_page = max(1, expected_gt // 120)
        deep = picker_page(
            materials, annotations, limit=60, page=deep_page, labels=[GT_LABEL],
            filters={"dataset_id": "d1"}, count_mode="deferred", include_payload=True,
        )
        assert len(deep["items"]) == 60
        metrics["picker_deep"] = _timings(lambda: picker_page(
            materials, annotations, limit=60, page=deep_page, labels=[GT_LABEL],
            filters={"dataset_id": "d1"}, count_mode="deferred", include_payload=True,
        ), repeat=3)

        with psycopg.connect(DSN) as connection:
            expected_roles = {
                "train": train_n, "val": val_n, "test": TOTAL - train_n - val_n,
            }
            for role, expected in expected_roles.items():
                ids = _role_ids(connection, role)
                assert len(ids) == expected, (role, len(ids), expected)

        role = role_page(materials, annotations,
                         {"effective_label_codes": [GT_LABEL]}, limit=60)
        assert role["total"] == expected_gt
        if COUNT >= 100000:
            started = time.perf_counter()
            role_page(materials, annotations, {"effective_label_codes": [GT_LABEL]}, limit=60)
            metrics["role_page_single_ms"] = round((time.perf_counter() - started) * 1000, 2)
        else:
            metrics["role_page"] = _timings(lambda: role_page(
                materials, annotations, {"effective_label_codes": [GT_LABEL]}, limit=60,
            ), repeat=3)

        if COUNT <= 30000:
            for role_name, ids in (
                ("train", [f"m{i:07d}" for i in range(train_n)]),
                ("validation", [f"m{i:07d}" for i in range(train_n, train_n + val_n)]),
                ("test", [f"m{i:07d}" for i in range(train_n + val_n, TOTAL)]),
            ):
                context = selection_context(
                    tmp_path, PROJECT_ID,
                    {"algorithm_asset_id": SCALE_ALGORITHM, "train_labels": [GT_LABEL]},
                    role=role_name,
                )
                started = time.perf_counter()
                receipt = freeze_selection(tmp_path, context, ids)
                elapsed = round((time.perf_counter() - started) * 1000, 2)
                assert receipt["count"] == len(ids), (role_name, receipt["count"])
                restored = read_selection(tmp_path, receipt["selection_ref"], context)
                assert list(restored) == ids
                metrics[f"freeze_{role_name}"] = {
                    "count": len(ids), "ms": elapsed,
                    "selection_ref": receipt["selection_ref"],
                }
                sample = ids[:200]
                gt_rows = annotations.get_many(sample)
                assert all(row.get("annotation_state") == "annotated" for row in gt_rows.values())

        if COUNT <= 30000:
            for role_name, ids in (
                ("train", [f"m{i:07d}" for i in range(train_n)]),
                ("validation", [f"m{i:07d}" for i in range(train_n, train_n + val_n)]),
                ("test", [f"m{i:07d}" for i in range(train_n + val_n, TOTAL)]),
            ):
                context = selection_context(
                    tmp_path, PROJECT_ID,
                    {"algorithm_asset_id": SCALE_ALGORITHM, "train_labels": [GT_LABEL]},
                    role=role_name,
                )
                started = time.perf_counter()
                receipt = freeze_selection(tmp_path, context, ids)
                elapsed = round((time.perf_counter() - started) * 1000, 2)
                assert receipt["count"] == len(ids), (role_name, receipt["count"])
                restored = read_selection(tmp_path, receipt["selection_ref"], context)
                assert list(restored) == ids
                metrics[f"freeze_{role_name}"] = {
                    "count": len(ids), "ms": elapsed,
                    "selection_ref": receipt["selection_ref"],
                }
                sample = ids[:200]
                gt_rows = annotations.get_many(sample)
                assert all(row.get("annotation_state") == "annotated" for row in gt_rows.values())

        if COUNT <= 30000:
            monkeypatch_env = {
                "MATERIAL_STORE_PROVIDER": "postgresql",
                "MC_MATERIAL_POSTGRES_DSN": DSN,
            }
            previous_env = {key: os.environ.get(key) for key in monkeypatch_env}
            os.environ.update(monkeypatch_env)
            write_material_store_admission(
                project, dsn=DSN, operator="scale", reason="scale-freeze",
            )
            from platform_core.annotation_repository import open_annotation_repository
            from platform_core.material_repository import open_material_repository

            assert isinstance(open_material_repository(project), PostgresMaterialRepository)
            assert isinstance(open_annotation_repository(project), PostgresAnnotationRepository)
            assert open_negative_pool(open_material_repository(project)) is not None
            revision_context = selection_context(
                tmp_path, PROJECT_ID,
                {"algorithm_asset_id": SCALE_ALGORITHM, "train_labels": [GT_LABEL]},
                role="train",
            )
            expected_revisions = [
                str(materials.current_revision()), str(annotations.current_revision()),
                str(TrainingMaterialUsage(tmp_path / "task_runtime" / "tasks.sqlite3").read_revision()),
                str(open_negative_pool(materials).revision()),
                str(annotations.task_negative_confirmation_revision()),
            ]
            assert len(revision_context["revisions"]) == 5
            assert list(revision_context["revisions"]) == expected_revisions
            pool = [f"m{i:07d}" for i in range(train_n + val_n)]
            test_ids = [f"m{i:07d}" for i in range(train_n + val_n, TOTAL)]
            split = SplitRequest(
                mode=SplitMode.INDEPENDENT_TEST_SET,
                train_image_ids=tuple(pool), test_image_ids=tuple(test_ids),
                validation_percent=20,
            )
            started = time.perf_counter()
            frozen = freeze_training_inputs(project, split, seed=7)
            freeze_ms = round((time.perf_counter() - started) * 1000, 2)
            assert frozen.get("input_freeze_id"), frozen.keys()
            _rows, _schema, manifest, _snapshot = resolve_training_input_freeze(
                frozen, split, seed=7,
            )
            if COUNT in (20000, 30000):
                assert len(manifest.ids["train"]) == (16000 if COUNT == 20000 else 24000)
                assert len(manifest.ids["validation"]) == (4000 if COUNT == 20000 else 6000)
            else:
                assert manifest.ids["train"] and manifest.ids["validation"]
            assert set(manifest.ids["test"]) == set(test_ids)
            assert not (set(manifest.ids["train"]) & set(manifest.ids["test"]))
            assert not (set(manifest.ids["validation"]) & set(manifest.ids["test"]))
            role_samples = {
                "train": manifest.ids["train"][:200],
                "validation": manifest.ids["validation"][:200],
                "test": test_ids,
            }
            annotations_pg = PostgresAnnotationRepository(project, DSN)
            for role_name, sample in role_samples.items():
                gt = annotations_pg.get_many(list(sample))
                assert set(gt) == {*sample}, (role_name, len(gt), len(sample))
                assert all(row.get("annotation_state") == "annotated" for row in gt.values())
                assert all(box.get("label") == GT_LABEL for row in gt.values() for box in row.get("boxes") or [])
            metrics["training_input_freeze"] = {
                "input_freeze_id": frozen["input_freeze_id"],
                "train": len(manifest.ids["train"]),
                "validation": len(manifest.ids["validation"]),
                "test": len(manifest.ids["test"]),
                "ms": freeze_ms,
                "schema_version": frozen.get("schema_version"),
            }

        selected = [f"m{index:07d}" for index in range(min(20000, TOTAL))]
        summary = selection_summary(materials, annotations, selected)
        assert summary["requested_count"] == len(selected)
        metrics["summary_20000"] = _timings(
            lambda: selection_summary(materials, annotations, selected), repeat=3,
        )
        metrics["sql_diagnostics"] = _sql_diagnostics((deep_page - 1) * 60)
        metrics["maxrss_kb"] = (
            resource.getrusage(resource.RUSAGE_SELF).ru_maxrss if resource else None
        )
        print("U3_SCALE_METRICS " + json.dumps(metrics, sort_keys=True))
    finally:
        os.environ.pop("MATERIAL_STORE_PROVIDER", None)
        os.environ.pop("MC_MATERIAL_POSTGRES_DSN", None)
        _cleanup()
