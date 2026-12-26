"""U3-B PostgreSQL formal GT owner contracts (isolated real PostgreSQL)."""
from __future__ import annotations

import importlib
import json
import os
import threading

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

from platform_core.annotation_postgres_repository import (  # noqa: E402
    AnnotationPostgresUnsupported, PostgresAnnotationRepository,
)
from platform_core.annotation_repository import AnnotationConflictError, AnnotationRepository  # noqa: E402
from platform_core.material_repository import AnnotationMaterialLifecycleError, MaterialRepository  # noqa: E402
from platform_core.material_postgres_repository import PostgresMaterialRepository  # noqa: E402
from platform_core.u3_shadow import ensure_schema  # noqa: E402

PROJECT_ID = "u3-annotation-owner"


def _cleanup() -> None:
    with psycopg.connect(DSN) as connection:
        with connection.cursor() as cursor:
            for statement in (
                "DELETE FROM w3_material_gt.annotation_label_reference WHERE project_id=%s",
                "DELETE FROM w3_material_gt.annotation WHERE project_id=%s",
                "DELETE FROM w3_material_gt.task_negative_confirmation WHERE project_id=%s",
                "DELETE FROM w3_material_gt.material WHERE project_id=%s",
                "DELETE FROM w3_material_gt.store_revision WHERE project_id=%s",
            ):
                cursor.execute(statement, (PROJECT_ID,))
        connection.commit()


def test_postgres_annotation_owner_cas_digest_labels_and_remove(tmp_path):
    project = tmp_path / PROJECT_ID
    project.mkdir(parents=True)
    with psycopg.connect(DSN) as connection:
        ensure_schema(connection)
        connection.commit()
    _cleanup()
    box = {"label": "fire", "class_id": 0, "x1": 1, "y1": 1, "x2": 10, "y2": 10}
    try:
        repository = PostgresAnnotationRepository(project, DSN)
        materials = PostgresMaterialRepository(project, DSN)
        for material_id in ("m1", "m2", "m3", "m4", "m9", "m5"):
            materials.upsert({"id": material_id, "original_name": f"{material_id}.jpg"})
        first = repository.upsert(
            "m1", [box], annotation_state="annotated", annotation_scope=["fire"],
            expected_version=0,
        )
        assert first["version"] == 1
        assert repository.get("m1")["boxes"][0]["label"] == "fire"
        projected = materials.get("m1")
        assert projected["annotation_version"] == 1
        assert projected["annotation_state"] == "annotated"

        # Identical content keeps the version (SQLite contract).
        again = repository.upsert(
            "m1", [box], annotation_state="annotated", annotation_scope=["fire"],
            expected_version=1,
        )
        assert again["version"] == 1

        with pytest.raises(AnnotationConflictError):
            repository.upsert(
                "m1", [box], annotation_state="annotated", annotation_scope=["fire"],
                expected_version=0,
            )

        changed = repository.upsert(
            "m1", [{**box, "x2": 12}], annotation_state="annotated",
            annotation_scope=["fire"], expected_version=1,
        )
        assert changed["version"] == 2

        with psycopg.connect(DSN) as connection, connection.cursor() as cursor:
            cursor.execute(
                "SELECT label_code FROM w3_material_gt.annotation_label_reference "
                "WHERE project_id=%s AND image_id=%s",
                (PROJECT_ID, "m1"),
            )
            assert {row[0] for row in cursor.fetchall()} == {"fire"}

        evidence = repository.upsert(
            "m3", [], annotation_state="confirmed_empty", annotation_scope=["fire"],
            expected_version=0,
            review_evidence={
                "actor_id": "qa", "reviewed_label_codes": ["fire"],
                "source_content_sha256": "b" * 64,
            },
        )
        assert evidence["version"] == 1
        with psycopg.connect(DSN) as connection, connection.cursor() as cursor:
            cursor.execute(
                "SELECT COUNT(*) FROM w3_material_gt.annotation_negative_review "
                "WHERE project_id=%s AND image_id=%s",
                (PROJECT_ID, "m3"),
            )
            assert cursor.fetchone()[0] == 1
        with pytest.raises(ValueError):
            repository.upsert(
                "m4", [], annotation_state="confirmed_empty", annotation_scope=["fire"],
                expected_version=0,
                review_evidence={"reviewed_label_codes": ["fire"]},
            )

        summary = repository.training_ground_truth_summary(["m1"])
        assert summary["eligible_ids"] == ["m1"]
        assert summary["box_count"] >= 1
        assert summary["label_counts"]["fire"] >= 1
        assert summary["revision"] == repository.current_revision()

        current_m1 = repository.get("m1")
        receipt = {
            "receipt_id": "receipt-ctx", "image_id": "m1",
            "annotation_version": current_m1["version"],
            "annotation_hash": current_m1["content_digest"],
        }
        generation_before = repository.evidence_generation()
        assert repository.confirm_task_negatives("ctx-a", [receipt], "qa") == ["receipt-ctx"]
        assert repository.evidence_generation() == generation_before + 1
        assert repository.task_negative_confirmation_generation() == generation_before + 1
        assert repository.task_negative_receipts("ctx-a", ["m1"])[0]["receipt_id"] == "receipt-ctx"
        with pytest.raises(ValueError):
            repository.confirm_task_negatives(
                "ctx-a", [{**receipt, "receipt_id": "receipt-bad", "annotation_version": 0}], "qa",
            )

        with psycopg.connect(DSN) as connection, connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO w3_material_gt.task_negative_confirmation"
                "(project_id,receipt_id,context_key,image_id,evidence) VALUES (%s,%s,%s,%s,%s::jsonb) "
                "ON CONFLICT DO NOTHING",
                (PROJECT_ID, "r1", "ctx", "m2", json.dumps({"image_id": "m2", "context_key": "ctx"})),
            )
            connection.commit()
        assert repository.task_negative_confirmation_revision() >= 1
        receipts = repository.task_negative_receipts("ctx", ["m2"])
        assert receipts[0]["image_id"] == "m2"
        review = repository.negative_review_evidence("m3", 0, "qa", ["fire"], "b" * 64)
        assert review is not None and review["image_id"] == "m3"

        materials.upsert({"id": "m5", "original_name": "m5.jpg", "content_sha256": "a" * 64})
        written = repository.upsert(
            "m5", [box], annotation_state="annotated", annotation_scope=["fire"],
            expected_version=0,
        )
        materials.upsert({"id": "m5", "annotation_version": 0, "annotation_hash": ""})
        repository.repair_candidate_commit_projections([{
            "image_id": "m5", "version": written["version"],
            "content_digest": written["content_digest"], "source_sha256": "a" * 64,
            "summary": {"gt_write_performed": True, "annotation_origin": "ai"},
        }])
        repaired = materials.get("m5")
        assert repaired["annotation_version"] == written["version"]
        assert repaired["annotation_origin"] == "ai"

        with pytest.raises(AnnotationMaterialLifecycleError):
            repository.upsert(
                "missing-material", [box], annotation_state="annotated",
                annotation_scope=["fire"], expected_version=0,
            )
        with pytest.raises(AnnotationMaterialLifecycleError):
            repository.upsert(
                "m2", [box], annotation_state="annotated", annotation_scope=["fire"],
                expected_version=1, source_content_sha256="f" * 64,
            )

        # A candidate receipt without an expected version is rejected, while a
        # proof-only receipt records the commit without editing formal GT.
        with pytest.raises(ValueError):
            repository.upsert(
                "m9", [box], annotation_state="annotated",
                candidate_commit={"task_id": "task-x", "operation_id": "c" * 64},
            )
        repository.upsert(
            "m2", [box], annotation_state="annotated", annotation_scope=["fire"],
            expected_version=0,
        )
        repository.upsert_many([{
            "image_id": "m2", "boxes": [box], "annotation_state": "annotated",
            "annotation_scope": ["fire"], "expected_version": 1,
            "candidate_proof_only": True,
            "candidate_commit": {"task_id": "task-proof", "operation_id": "d" * 64},
        }], return_rows=True)
        assert repository.get("m2")["version"] == 1
        assert repository.candidate_committed_ids("task-proof", ["m2"]) == {"m2"}
        receipts = repository.candidate_commit_receipts("task-proof", "d" * 64, ["m2"])
        assert receipts["m2"]["expected_version"] == 1
        assert receipts["m2"]["version"] == 1
        summary = repository.training_ground_truth_summary(["m1", "m2"])
        assert set(summary["eligible_ids"]) == {"m1", "m2"}
        assert summary["label_counts"]["fire"] >= 2
        with psycopg.connect(DSN) as connection, connection.cursor() as cursor:
            cursor.execute(
                "SELECT COUNT(*) FROM w3_material_gt.annotation_candidate_commit "
                "WHERE project_id=%s AND task_id=%s",
                (PROJECT_ID, "task-proof"),
            )
            assert cursor.fetchone()[0] == 1

        repository.remove(["m1"])
        assert repository.get("m1")["annotation_state"] == "unannotated"
        assert repository.get("m1")["version"] == 0
    finally:
        _cleanup()


def test_concurrent_first_gt_writes_cannot_both_win(tmp_path):
    project_id = "u3-annotation-cas"
    project = tmp_path / project_id
    project.mkdir(parents=True)
    with psycopg.connect(DSN) as connection:
        ensure_schema(connection)
        connection.commit()
        with connection.cursor() as cursor:
            for table in ("annotation_label_reference", "annotation", "candidate_commit",
                          "negative_review", "material_label", "material", "store_revision"):
                try:
                    cursor.execute(
                        f"DELETE FROM w3_material_gt.{table} WHERE project_id=%s", (project_id,),
                    )
                except Exception:
                    connection.rollback()
            connection.commit()
    try:
        materials = PostgresMaterialRepository(project, DSN)
        materials.upsert({"id": "c1", "original_name": "c1.jpg"})
        repository = PostgresAnnotationRepository(project, DSN)
        box = [{"label": "fire", "class_id": 0, "x1": 1, "y1": 1, "x2": 5, "y2": 5}]
        results: list[str] = []

        def write() -> None:
            try:
                repository.upsert(
                    "c1", box, annotation_state="annotated",
                    annotation_scope=["fire"], expected_version=0,
                )
                results.append("ok")
            except AnnotationConflictError:
                results.append("conflict")

        threads = [threading.Thread(target=write) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert sorted(results) == ["conflict", "ok"]
        assert repository.get("c1")["version"] == 1
    finally:
        with psycopg.connect(DSN) as connection:
            with connection.cursor() as cursor:
                cursor.execute("DELETE FROM w3_material_gt.annotation_label_reference WHERE project_id=%s", (project_id,))
                cursor.execute("DELETE FROM w3_material_gt.annotation WHERE project_id=%s", (project_id,))
                cursor.execute("DELETE FROM w3_material_gt.material_label WHERE project_id=%s", (project_id,))
                cursor.execute("DELETE FROM w3_material_gt.material WHERE project_id=%s", (project_id,))
                cursor.execute("DELETE FROM w3_material_gt.store_revision WHERE project_id=%s", (project_id,))
            connection.commit()


SUMMARY_PROJECT_IDS = ("u3-annotation-summary-a", "u3-annotation-summary-b")
SUMMARY_KEYS = {"unannotated", "annotated", "confirmed_empty", "total"}


def _cleanup_annotation_summary_projects(project_ids):
    with psycopg.connect(DSN) as connection:
        with connection.cursor() as cursor:
            for project_id in project_ids:
                for table in (
                    "annotation_label_reference", "annotation", "task_negative_confirmation",
                    "material_label", "material", "store_revision",
                ):
                    cursor.execute(
                        f"DELETE FROM w3_material_gt.{table} WHERE project_id=%s", (project_id,),
                    )
        connection.commit()


def _assert_annotation_summary(sqlite_repository, postgres_repository, expected):
    sqlite_value = sqlite_repository.summary()
    postgres_value = postgres_repository.summary()
    for value in (sqlite_value, postgres_value):
        assert set(value) == SUMMARY_KEYS
        assert all(type(item) is int for item in value.values())
    assert sqlite_value == postgres_value == expected


def test_annotation_summary_sqlite_postgres_parity(tmp_path):
    project_ids = SUMMARY_PROJECT_IDS
    zero = {"unannotated": 0, "annotated": 0, "confirmed_empty": 0, "total": 0}
    paths = {project_id: tmp_path / project_id for project_id in project_ids}
    for project in paths.values():
        project.mkdir(parents=True)
    with psycopg.connect(DSN) as connection:
        ensure_schema(connection)
        connection.commit()
    _cleanup_annotation_summary_projects(project_ids)
    try:
        sqlite_annotations = {pid: AnnotationRepository(paths[pid]) for pid in project_ids}
        sqlite_materials = {pid: MaterialRepository(paths[pid]) for pid in project_ids}
        postgres_annotations = {
            pid: PostgresAnnotationRepository(paths[pid], DSN, project_id=pid) for pid in project_ids
        }
        postgres_materials = {
            pid: PostgresMaterialRepository(paths[pid], DSN, project_id=pid) for pid in project_ids
        }
        project_a, project_b = project_ids

        # 1. Empty projects and material-only rows never create annotation rows.
        for pid in project_ids:
            _assert_annotation_summary(sqlite_annotations[pid], postgres_annotations[pid], zero)
        material_only = "summary-material-only"
        unannotated_id = "summary-unannotated"
        annotated_id = "summary-annotated"
        confirmed_empty_id = "summary-confirmed-empty"
        material_ids = (material_only, unannotated_id, annotated_id, confirmed_empty_id)
        for pid in project_ids:
            for image_id in material_ids:
                record = {
                    "id": image_id, "filename": f"{image_id}.jpg",
                    "original_name": f"{image_id}.jpg", "width": 32, "height": 32,
                }
                sqlite_materials[pid].upsert(record)
                postgres_materials[pid].upsert(record)
        for pid in project_ids:
            assert sqlite_annotations[pid].get(material_only)["annotation_state"] == "unannotated"
            assert postgres_annotations[pid].get(material_only)["annotation_state"] == "unannotated"
            _assert_annotation_summary(sqlite_annotations[pid], postgres_annotations[pid], zero)

        # 2. Three persisted formal states; two boxes are still one annotation row.
        boxes = [
            {"label": "fire", "class_id": 0, "x1": 1, "y1": 1, "x2": 10, "y2": 10},
            {"label": "fire", "class_id": 0, "x1": 20, "y1": 20, "x2": 30, "y2": 30},
        ]
        for repository in (sqlite_annotations[project_a], postgres_annotations[project_a]):
            repository.upsert(
                unannotated_id, [], annotation_state="unannotated",
                annotation_scope=[], expected_version=0,
            )
            repository.upsert(
                annotated_id, boxes, annotation_state="annotated",
                annotation_scope=["fire"], expected_version=0,
            )
            repository.upsert(
                confirmed_empty_id, [], annotation_state="confirmed_empty",
                annotation_scope=["fire"], expected_version=0,
            )
        expected_a = {"unannotated": 1, "annotated": 1, "confirmed_empty": 1, "total": 3}
        _assert_annotation_summary(
            sqlite_annotations[project_a], postgres_annotations[project_a], expected_a,
        )
        _assert_annotation_summary(
            sqlite_annotations[project_b], postgres_annotations[project_b], zero,
        )

        # 3. Same image IDs in another project use different states and stay isolated.
        one_box = [boxes[0]]
        for repository in (sqlite_annotations[project_b], postgres_annotations[project_b]):
            repository.upsert(
                annotated_id, [], annotation_state="confirmed_empty",
                annotation_scope=["fire"], expected_version=0,
            )
            repository.upsert(
                unannotated_id, one_box, annotation_state="annotated",
                annotation_scope=["fire"], expected_version=0,
            )
        expected_b = {"unannotated": 0, "annotated": 1, "confirmed_empty": 1, "total": 2}
        _assert_annotation_summary(
            sqlite_annotations[project_a], postgres_annotations[project_a], expected_a,
        )
        _assert_annotation_summary(
            sqlite_annotations[project_b], postgres_annotations[project_b], expected_b,
        )

        # 4. Removing one persisted row affects only that project and bucket.
        sqlite_annotations[project_a].remove([annotated_id])
        postgres_annotations[project_a].remove([annotated_id])
        expected_a_after_delete = {
            "unannotated": 1, "annotated": 0, "confirmed_empty": 1, "total": 2,
        }
        _assert_annotation_summary(
            sqlite_annotations[project_a], postgres_annotations[project_a], expected_a_after_delete,
        )
        _assert_annotation_summary(
            sqlite_annotations[project_b], postgres_annotations[project_b], expected_b,
        )

        # 5. Repeat reads are pure: no revision movement and stable integer summaries.
        for pid, expected in (
            (project_a, expected_a_after_delete), (project_b, expected_b),
        ):
            revisions_before = (
                sqlite_annotations[pid].current_revision(), postgres_annotations[pid].current_revision(),
            )
            first = sqlite_annotations[pid].summary()
            assert postgres_annotations[pid].summary() == first == expected
            second = sqlite_annotations[pid].summary()
            assert postgres_annotations[pid].summary() == second == expected
            assert set(first) == SUMMARY_KEYS
            assert all(type(item) is int for item in first.values())
            revisions_after = (
                sqlite_annotations[pid].current_revision(), postgres_annotations[pid].current_revision(),
            )
            assert revisions_after == revisions_before
    finally:
        _cleanup_annotation_summary_projects(project_ids)
