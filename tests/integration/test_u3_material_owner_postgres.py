"""U3-A PostgreSQL material owner contracts (isolated real PostgreSQL)."""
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

from platform_core.material_repository import (  # noqa: E402
    AnnotationMaterialLifecycleError,
    AnnotationProjectionConflictError,
    open_material_repository, write_material_store_admission,
)
from platform_core.material_postgres_repository import PostgresMaterialRepository  # noqa: E402
from platform_core.u3_shadow import ensure_schema  # noqa: E402

PROJECT_ID = "u3-material-owner"


def _cleanup() -> None:
    with psycopg.connect(DSN) as connection:
        with connection.cursor() as cursor:
            for statement in (
                "DELETE FROM w3_material_gt.material_label WHERE project_id=%s",
                "DELETE FROM w3_material_gt.material_annotation_scope WHERE project_id=%s",
                "DELETE FROM w3_material_gt.material WHERE project_id=%s",
                "DELETE FROM w3_material_gt.store_revision WHERE project_id=%s",
            ):
                cursor.execute(statement, (PROJECT_ID,))
        connection.commit()


CLAIM_PROJECT_IDS = ("u3-material-delete-claims-a", "u3-material-delete-claims-b")
LOOKUP_PROJECT_IDS = ("u3-material-read-lookups-a", "u3-material-read-lookups-b")


def _cleanup_claim_projects() -> None:
    with psycopg.connect(DSN) as connection:
        with connection.cursor() as cursor:
            for project_id in CLAIM_PROJECT_IDS:
                for statement in (
                    "DELETE FROM w3_material_gt.annotation_label_reference WHERE project_id=%s",
                    "DELETE FROM w3_material_gt.annotation WHERE project_id=%s",
                    "DELETE FROM w3_material_gt.task_negative_confirmation WHERE project_id=%s",
                    "DELETE FROM w3_material_gt.material_label WHERE project_id=%s",
                    "DELETE FROM w3_material_gt.material_annotation_scope WHERE project_id=%s",
                    "DELETE FROM w3_material_gt.material WHERE project_id=%s",
                    "DELETE FROM w3_material_gt.store_revision WHERE project_id=%s",
                ):
                    cursor.execute(statement, (project_id,))
        connection.commit()


def _cleanup_lookup_projects() -> None:
    with psycopg.connect(DSN) as connection:
        with connection.cursor() as cursor:
            for project_id in LOOKUP_PROJECT_IDS:
                for statement in (
                    "DELETE FROM w3_material_gt.material_label WHERE project_id=%s",
                    "DELETE FROM w3_material_gt.material_annotation_scope WHERE project_id=%s",
                    "DELETE FROM w3_material_gt.material WHERE project_id=%s",
                    "DELETE FROM w3_material_gt.store_revision WHERE project_id=%s",
                ):
                    cursor.execute(statement, (project_id,))
        connection.commit()


def _rows() -> list[dict]:
    return [
        {"id": "m1", "object_key": "uploads/m1.jpg", "original_name": "fire.jpg", "created_at": "2026-01-01T00:00:00+00:00",
         "split": "train", "processing_status": "processed", "labels": {"fire": 1},
         "annotated": 1, "box_count": 1, "size_bytes": 10, "content_sha256": "a" * 64},
        {"id": "m2", "object_key": "uploads/m2.jpg", "original_name": "smoke.jpg", "created_at": "2026-01-02T00:00:00+00:00",
         "split": "val", "processing_status": "processed", "labels": {"smoke": 2},
         "annotated": 1, "box_count": 2},
        {"id": "m3", "object_key": "uploads/m3.jpg", "original_name": "other.jpg", "created_at": "2026-01-03T00:00:00+00:00",
         "split": "test", "processing_status": "unprocessed"},
    ]


def test_postgres_material_owner_crud_and_queries(tmp_path):
    project = tmp_path / PROJECT_ID
    project.mkdir(parents=True)
    with psycopg.connect(DSN) as connection:
        ensure_schema(connection)
        connection.commit()
    _cleanup()
    try:
        write_material_store_admission(project, dsn=DSN, operator="ci", reason="material owner contract")
        repository = open_material_repository(project, provider="postgresql", dsn=DSN)
        assert isinstance(repository, PostgresMaterialRepository)

        stored = repository.upsert_many(_rows())
        assert [row["id"] for row in stored] == ["m1", "m2", "m3"]
        assert repository.current_revision() >= 1

        assert repository.get("m1")["split"] == "train"
        assert [row["id"] for row in repository.get_many(["m3", "m1"])] == ["m3", "m1"]
        assert repository.count_filtered({}) == 3
        assert repository.count_filtered({"query": "smoke"}) == 1
        assert [row["id"] for row in repository.list_page({"labels": ["fire"]})] == ["m1"]
        assert [row["id"] for row in repository.list_page({"split": "val"})] == ["m2"]
        assert [row["id"] for row in repository.list_page({"processing_status": "unprocessed"})] == ["m3"]

        admitted = repository.assert_formal_annotation_admission(
            {"m1": "a" * 64, "m2": None},
        )
        assert set(admitted) == {"m1", "m2"}
        with pytest.raises(AnnotationMaterialLifecycleError):
            repository.assert_formal_annotation_admission({"absent": None})
        with pytest.raises(AnnotationMaterialLifecycleError):
            repository.assert_formal_annotation_admission({"m2": "b" * 64})

        projected = repository.patch_annotation_projections({
            "m1": {"annotation_version": 1, "annotation_hash": "c" * 64,
                   "annotation_preview": [{"label": "fire"}], "labels": {"fire": 1}},
        })
        assert [row["id"] for row in projected] == ["m1"]
        assert repository.get("m1")["annotation_preview"][0]["label"] == "fire"
        with pytest.raises(AnnotationProjectionConflictError):
            repository.patch_annotation_projections({
                "m1": {"annotation_version": 1, "annotation_hash": "d" * 64},
            })

        # A partial upsert merges with the stored payload instead of replacing it.
        partial = repository.upsert({"id": "m1", "split": "val"})
        assert partial["original_name"] == "fire.jpg"
        assert partial["split"] == "val"
        assert repository.get("m1")["processing_status"] == "processed"

        repository.patch({"m1": {"dataset_id": "review"}})
        refreshed = repository.get("m1")
        assert refreshed["dataset_id"] == "review"
        assert refreshed["original_name"] == "fire.jpg"

        references = repository.label_reference_usage()
        assert references["fire"]["positive_images"] == 1
        assert references["fire"]["affected_images"] == 1
        pending, total = repository.annotation_index_counts()
        assert total == 3
        assert pending == 3

        counters = repository.processing_status_counts()
        assert counters["total"] == 3
        assert counters["processed"] == 2
        assert counters["unprocessed"] == 1
        assert repository.label_usage()["fire"] == {"images": 1, "boxes": 1}
        assert repository.label_usage()["smoke"] == {"images": 1, "boxes": 2}

        def assign_dataset(rows):
            for row in rows:
                row["dataset_id"] = "review"

        repository.mutate_ids(["m1", "m2"], assign_dataset)
        assert repository.get("m1")["dataset_id"] == "review"
        assert repository.get("m2")["dataset_id"] == "review"

        def move_dataset(rows):
            for row in rows:
                row["dataset_id"] = "moved"

        repository.mutate_dataset("review", move_dataset)
        assert repository.get("m1")["dataset_id"] == "moved"
        assert repository.get("m3").get("dataset_id") != "moved"

        def rename(rows):
            rows[0]["id"] = "renamed"

        with pytest.raises(ValueError):
            repository.mutate_ids(["m1"], rename)

        first_page = repository.iter_filtered_ids({}, limit=2)
        assert len(first_page.items) == 2 and first_page.total == 3
        assert first_page.next_cursor
        second_page = repository.iter_filtered_ids({}, cursor=first_page.next_cursor, limit=2)
        assert len(second_page.items) == 1

        removed = repository.remove(["m3"])
        assert [row["id"] for row in removed] == ["m3"]
        assert removed[0]["original_name"] == "other.jpg"
        snapshot = repository.read()
        assert {row["id"] for row in snapshot.rows} == {"m1", "m2"}
        assert repository.summary()["total"] == 2
        assert repository.current_revision() >= 2
    finally:
        _cleanup()


def test_postgres_dataset_delete_claim_list_and_orphan_cleanup(tmp_path):
    from platform_core.annotation_postgres_repository import PostgresAnnotationRepository
    from platform_core.material_repository import DATASET_DELETE_CLAIM_FIELD

    for project_id in CLAIM_PROJECT_IDS:
        (tmp_path / project_id).mkdir(parents=True)
    with psycopg.connect(DSN) as connection:
        ensure_schema(connection)
        connection.commit()
    _cleanup_claim_projects()
    try:
        repository = PostgresMaterialRepository(tmp_path / CLAIM_PROJECT_IDS[0], DSN)
        other_project = PostgresMaterialRepository(tmp_path / CLAIM_PROJECT_IDS[1], DSN)
        annotations = PostgresAnnotationRepository(tmp_path / CLAIM_PROJECT_IDS[0], DSN)
        missing = object()

        specs = (
            ("alpha-plain", "alpha", "2026-03-01T00:00:01+00:00"),
            ("alpha-stale", "alpha", "2026-03-01T00:00:02+00:00"),
            ("alpha-active", "alpha", "2026-03-01T00:00:03+00:00"),
            ("beta-orphan", "beta", "2026-03-01T00:00:04+00:00"),
            ("default-missing", missing, "2026-03-01T00:00:05+00:00"),
            ("default-empty", "", "2026-03-01T00:00:06+00:00"),
            ("default-zero", 0, "2026-03-01T00:00:07+00:00"),
            ("default-false", False, "2026-03-01T00:00:08+00:00"),
            ("alpha-false-claim", "alpha", "2026-03-01T00:00:09+00:00"),
        )
        initial_rows = []
        for index, (image_id, dataset, created_at) in enumerate(specs, start=1):
            row = {
                "id": image_id,
                "original_name": f"{image_id}.jpg",
                "object_key": f"uploads/{image_id}.jpg",
                "created_at": created_at,
                "updated_at": created_at,
                "source_type": "raw",
                "storage_source_id": "default_local",
                "storage_type": "local",
                "content_sha256": f"{index:064x}",
                "size_bytes": 100 + index,
                "etag": f"etag-{image_id}",
                "processing_status": "processed",
                "box_count": 0,
                "annotated": False,
                "labels": {"fire": 1},
                "annotation_scope": ["fire"],
                "custom_note": f"keep-{image_id}",
            }
            if dataset is not missing:
                row["dataset_id"] = dataset
            initial_rows.append(row)
        repository.upsert_many(initial_rows)
        other_project.upsert({
            "id": "other-project-orphan",
            "original_name": "other-project-orphan.jpg",
            "object_key": "uploads/other-project-orphan.jpg",
            "created_at": "2026-03-01T00:00:10+00:00",
            "dataset_id": "alpha",
            "processing_status": "processed",
            "custom_note": "other-project-keep",
        })

        box = {"label": "fire", "class_id": 0, "x1": 1, "y1": 1, "x2": 10, "y2": 10}
        annotations.upsert(
            "alpha-stale", [box], annotation_state="annotated",
            annotation_scope=["fire"], expected_version=0,
        )

        # With no claims, listing and cleanup are read-only and bump nothing.
        revision_without_claims = repository.current_revision()
        assert repository.list_dataset_delete_claims() == []
        assert repository.list_dataset_delete_claims("alpha") == []
        assert repository.clear_orphan_dataset_delete_claims("alpha", set()) == []
        assert repository.clear_orphan_dataset_delete_claims("default", set()) == []
        assert repository.current_revision() == revision_without_claims

        repository.patch({
            "alpha-stale": {DATASET_DELETE_CLAIM_FIELD: "orphan-alpha"},
            "alpha-active": {DATASET_DELETE_CLAIM_FIELD: "valid-token"},
            "beta-orphan": {DATASET_DELETE_CLAIM_FIELD: "orphan-beta"},
            "default-missing": {DATASET_DELETE_CLAIM_FIELD: "orphan-default-missing"},
            "default-empty": {DATASET_DELETE_CLAIM_FIELD: "orphan-default-empty"},
            "default-zero": {DATASET_DELETE_CLAIM_FIELD: "orphan-default-zero"},
            "default-false": {DATASET_DELETE_CLAIM_FIELD: "orphan-default-false"},
            "alpha-false-claim": {DATASET_DELETE_CLAIM_FIELD: False},
        })
        other_project.patch({
            "other-project-orphan": {DATASET_DELETE_CLAIM_FIELD: "orphan-alpha"},
        })
        revision_with_claims = repository.current_revision()
        all_claim_ids = [
            "alpha-stale", "alpha-active", "beta-orphan",
            "default-missing", "default-empty", "default-zero", "default-false",
        ]
        assert [row["id"] for row in repository.list_dataset_delete_claims()] == all_claim_ids
        assert [row["id"] for row in repository.list_dataset_delete_claims("alpha")] == [
            "alpha-stale", "alpha-active",
        ]
        assert [row["id"] for row in repository.list_dataset_delete_claims("beta")] == [
            "beta-orphan",
        ]
        assert [row["id"] for row in repository.list_dataset_delete_claims("default")] == [
            "default-missing", "default-empty", "default-zero", "default-false",
        ]
        assert repository.current_revision() == revision_with_claims
        before = {image_id: repository.get(image_id) for image_id, _, _ in specs}
        assert before["alpha-active"]["labels"] == {"fire": 1}
        other_before = other_project.get("other-project-orphan")
        annotation_before = annotations.get("alpha-stale")
        annotation_summary_before = annotations.summary()
        annotation_revision_before = annotations.current_revision()
        assert repository.current_revision() == revision_with_claims

        cleared_alpha = repository.clear_orphan_dataset_delete_claims("alpha", {"valid-token"})
        assert cleared_alpha == ["alpha-stale"]
        assert repository.current_revision() == revision_with_claims + 1
        for image_id, _, _ in specs:
            after = repository.get(image_id)
            if image_id == "alpha-stale":
                assert after == {
                    key: value for key, value in before[image_id].items()
                    if key != DATASET_DELETE_CLAIM_FIELD
                }
            else:
                assert after == before[image_id]
        assert other_project.get("other-project-orphan") == other_before
        assert annotations.get("alpha-stale") == annotation_before
        assert annotations.summary() == annotation_summary_before
        assert annotations.current_revision() == annotation_revision_before
        assert [row["id"] for row in repository.list_dataset_delete_claims("alpha")] == [
            "alpha-active",
        ]

        revision_after_alpha = repository.current_revision()
        assert repository.clear_orphan_dataset_delete_claims("alpha", {"valid-token"}) == []
        assert repository.current_revision() == revision_after_alpha

        cleared_default = repository.clear_orphan_dataset_delete_claims("default", set())
        assert cleared_default == [
            "default-missing", "default-empty", "default-zero", "default-false",
        ]
        assert repository.current_revision() == revision_after_alpha + 1
        for image_id in cleared_default:
            assert repository.get(image_id) == {
                key: value for key, value in before[image_id].items()
                if key != DATASET_DELETE_CLAIM_FIELD
            }
        assert repository.get("alpha-active")[DATASET_DELETE_CLAIM_FIELD] == "valid-token"
        assert repository.get("beta-orphan") == before["beta-orphan"]
        assert other_project.get("other-project-orphan") == other_before
        assert annotations.get("alpha-stale") == annotation_before
        assert annotations.summary() == annotation_summary_before
        assert annotations.current_revision() == annotation_revision_before

        revision_after_default = repository.current_revision()
        assert repository.clear_orphan_dataset_delete_claims("default", set()) == []
        assert repository.current_revision() == revision_after_default
    finally:
        _cleanup_claim_projects()

def test_task_input_admission_rejects_changed_and_deleting_material(tmp_path):
    from platform_core.material_repository import (
        DATASET_DELETE_CLAIM_FIELD, MATERIAL_BATCH_DELETE_CLAIM_FIELD,
        MaterialTaskInputConflictError,
    )

    project = tmp_path / PROJECT_ID
    project.mkdir(parents=True)
    with psycopg.connect(DSN) as connection:
        ensure_schema(connection)
        connection.commit()
    _cleanup()
    try:
        repository = PostgresMaterialRepository(project, DSN)
        row = {
            "id": "m1", "object_key": "uploads/m1.jpg", "original_name": "fire.jpg",
            "processing_status": "processed", "storage_source_id": "src-1",
            "size_bytes": 10, "content_sha256": "a" * 64, "split": "train",
        }
        repository.upsert_many([row])
        expected = {
            "image_id": "m1", "storage_source_id": "src-1",
            "object_key": "uploads/m1.jpg", "size_bytes": 10,
            "content_sha256": "a" * 64,
        }
        repository.assert_task_input_admission(["m1"], expected_inputs=[expected])

        with pytest.raises(MaterialTaskInputConflictError) as changed:
            repository.assert_task_input_admission(
                ["m1"], expected_inputs=[{**expected, "content_sha256": "b" * 64}],
            )
        assert changed.value.code == "MATERIAL_INPUT_IDENTITY_CHANGED"

        with pytest.raises(MaterialTaskInputConflictError) as missing:
            repository.assert_task_input_admission(["absent"])
        assert missing.value.code == "MATERIAL_INPUT_UNAVAILABLE"

        repository.patch({"m1": {MATERIAL_BATCH_DELETE_CLAIM_FIELD: {"job": "delete-1"}}})
        with pytest.raises(MaterialTaskInputConflictError) as deleting:
            repository.assert_task_input_admission(["m1"])
        assert deleting.value.code == "MATERIAL_DELETE_IN_PROGRESS"
    finally:
        _cleanup()

def test_pg_lifecycle_fence_serializes_concurrent_writes(tmp_path):
    import threading
    import time

    from platform_core.material_repository import material_annotation_lifecycle_fence

    project = tmp_path / PROJECT_ID
    project.mkdir(parents=True)
    with psycopg.connect(DSN) as connection:
        ensure_schema(connection)
        connection.commit()
    _cleanup()
    try:
        repository = PostgresMaterialRepository(project, DSN)
        done = threading.Event()

        def writer():
            repository.upsert({"id": "fence-1", "object_key": "uploads/f.jpg",
                               "original_name": "f.jpg", "processing_status": "processed"})
            done.set()

        with material_annotation_lifecycle_fence(project):
            thread = threading.Thread(target=writer, daemon=True)
            thread.start()
            time.sleep(0.3)
            assert not done.is_set(), "PG write must wait for the lifecycle fence"
        thread.join(5)
        assert done.is_set()
        assert repository.get("fence-1") is not None

        patched = threading.Event()

        def projection_writer():
            repository.patch_annotation_projections({
                "fence-1": {"annotation_version": 1, "annotation_hash": "a" * 64},
            })
            patched.set()

        with material_annotation_lifecycle_fence(project):
            thread = threading.Thread(target=projection_writer, daemon=True)
            thread.start()
            time.sleep(0.3)
            assert not patched.is_set(), "GT projection must wait for the lifecycle fence"
        thread.join(5)
        assert patched.is_set()
        assert repository.get("fence-1")["annotation_version"] == 1
    finally:
        _cleanup()

def test_pg_cleaning_freezes_and_consumes_the_same_filtered_members(tmp_path, monkeypatch):
    from contextlib import closing
    import hashlib
    from PIL import Image
    from platform_core.material_batches import BatchSelection, MaterialBatchHandler, SELECTION_REF, estimate_batch, prepare_batch, publish_prepared_batch
    from platform_core.material_repository import MaterialRepository
    from platform_core.material_selection import MaterialFilters, MaterialSelectionSpec
    from platform_core.task_runtime import ArtifactStore, FencedTaskRepository, Scheduler, TaskKind, TaskStatus

    project = tmp_path / "projects" / PROJECT_ID
    project.mkdir(parents=True)
    with psycopg.connect(DSN) as connection:
        ensure_schema(connection)
    _cleanup()
    try:
        write_material_store_admission(project, dsn=DSN, operator="ci", reason="isolated cleaning provider validation")
        monkeypatch.setenv("MATERIAL_STORE_PROVIDER", "postgresql")
        monkeypatch.setenv("MC_MATERIAL_POSTGRES_DSN", DSN)
        postgres = open_material_repository(project)
        sqlite = MaterialRepository(tmp_path / "sqlite-copy")
        rows = _rows() + [
            {"id": "m4", "filename": "empty.png", "annotation_state": "confirmed_empty", "dataset_id": "target"},
            {"id": "m5", "filename": "unknown.png", "annotation_state": "legacy_unknown", "dataset_id": "target"},
        ]
        rows[0].update(dataset_id="target", annotation_state="annotated")
        rows[2].update(dataset_id="target", source_type="video_frame", video_task_id="fixture-extract")
        rows[3].update(source_type="storage_import", import_batch_id="fixture-zip")
        for row in rows:
            key = f"{row['id']}.png"
            path = project / key
            Image.new("RGB", (64, 64), "gray").save(path)
            row.update(object_key=key, storage_source_id="default_local", storage_type="local",
                       size_bytes=path.stat().st_size, content_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        postgres.upsert_many(rows)
        sqlite.upsert_many(rows)
        filters = MaterialFilters(dataset_id="target", annotation_state="all")
        expected = {"total": 4, "annotated": 1, "unannotated": 1, "confirmed_empty": 1, "unknown": 1}
        assert postgres.annotation_counts(filters) == sqlite.annotation_counts(filters) == expected
        first = postgres.read_catalog_page(filters, page=1, limit=2)
        second = postgres.read_catalog_page(filters, page=2, limit=2)
        assert first.total == second.total == 4
        assert {row["id"] for row in first.items + second.items} == {"m1", "m3", "m4", "m5"}
        scope = {"scope": "FILTERED", "filters": {"dataset_id": "target", "annotation_state": "all"},
                 "excluded_image_ids": ["m1", "m5"]}
        payload = {"operation": "CLEAN", "selection_spec": scope, "options": {"annotation_audit": False}}
        assert postgres.clean_selection_summary(MaterialSelectionSpec.from_mapping(scope, allow_filtered_exclusions=True))[2] == 2
        estimate = estimate_batch(PROJECT_ID, postgres, payload)
        assert estimate["count"] == estimate_batch(PROJECT_ID, sqlite, payload)["count"] == 2
        tasks = FencedTaskRepository(tmp_path / "tasks.sqlite3")
        artifacts = ArtifactStore(tmp_path / "artifacts")
        task = prepare_batch(PROJECT_ID, postgres, artifacts, {**payload, "selection_spec": estimate["selection_spec"]})
        with closing(BatchSelection(artifacts.artifact_path(task.task_id, SELECTION_REF))) as manifest:
            assert manifest.frozen()
            assert {row["image_id"] for row in manifest.rows()} == {"m3", "m4"}
        publish_prepared_batch(task, tasks, artifacts)
        scheduler = Scheduler(tasks, artifacts, "isolated-cleaner", {TaskKind.MATERIAL_BATCH: MaterialBatchHandler(tmp_path)},
                              {"materials.batch"}, lease_seconds=20, poll_seconds=0.01)
        assert scheduler.run_once()
        result = tasks.get(task.task_id)
        assert result.status is TaskStatus.SUCCEEDED, result.error
        with closing(BatchSelection(artifacts.artifact_path(task.task_id, SELECTION_REF))) as manifest:
            assert {row["image_id"] for row in manifest.rows(("succeeded",))} == {"m3", "m4"}
        assert postgres.get("m3")["clean_result_task_id"] == task.task_id
        assert postgres.get("m1").get("clean_result_task_id") is None
    finally:
        _cleanup()


def test_postgres_storage_import_readonly_lookups(tmp_path, monkeypatch):
    """Read-only candidates drive scan/confirm prefetch without project-wide loads."""
    for project_id in LOOKUP_PROJECT_IDS:
        (tmp_path / project_id).mkdir(parents=True)
    with psycopg.connect(DSN) as connection:
        ensure_schema(connection)
        connection.commit()
    _cleanup_lookup_projects()
    try:
        project_id, other_id = LOOKUP_PROJECT_IDS
        repository = PostgresMaterialRepository(tmp_path / project_id, DSN)
        other_project = PostgresMaterialRepository(tmp_path / other_id, DSN)

        def material(
            image_id, content_hash, *, source="source-a", key=None,
            created="2026-05-01T00:00:01+00:00",
        ):
            return {
                "id": image_id,
                "original_name": f"{image_id}.jpg",
                "storage_source_id": source,
                "storage_type": "local",
                "object_key": key or f"uploads/{image_id}.jpg",
                "created_at": created,
                "updated_at": created,
                "processing_status": "processed",
                "size_bytes": 10,
                "content_sha256": content_hash,
                "annotated": 0,
                "box_count": 0,
                "labels": [],
            }

        legacy_hash = "  " + "A" * 64 + "  "
        rows = [
            material("legacy-hash", legacy_hash, key="uploads/shared.jpg"),
            material("source-b-shared", "b" * 64, source="source-b", key="uploads/shared.jpg"),
            material("source-a-only", "c" * 64, key="uploads/a-only.jpg"),
            material("zz-first", "d" * 64, key="uploads/duplicate.jpg",
                     created="2026-05-01T00:00:02+00:00"),
            material("tie-z", "e" * 64, key="uploads/duplicate.jpg",
                     created="2026-05-01T00:00:03+00:00"),
            material("tie-a", "1" * 64, key="uploads/duplicate.jpg",
                     created="2026-05-01T00:00:03+00:00"),
            material("tie-ref-z", "2" * 64, key="uploads/tie.jpg",
                     created="2026-05-01T00:00:04+00:00"),
            material("tie-ref-a", "3" * 64, key="uploads/tie.jpg",
                     created="2026-05-01T00:00:04+00:00"),
        ]
        other_rows = [
            material("project-b-shared", "4" * 64, source="source-b",
                     key="uploads/shared.jpg", created="2026-05-01T00:00:00+00:00"),
            material("project-b-only", "5" * 64, key="uploads/b-only.jpg",
                     created="2026-05-01T00:00:00+00:00"),
        ]
        repository.upsert_many(rows)
        other_project.upsert_many(other_rows)
        revision_before = repository.current_revision()
        hash_batches: list[int] = []
        reference_batches: list[int] = []
        original_connect = repository._connect

        class ObservedCursor:
            def __init__(self, cursor):
                self._cursor = cursor

            def __enter__(self):
                self._cursor.__enter__()
                return self

            def __exit__(self, *args):
                return self._cursor.__exit__(*args)

            def execute(self, query, params=None, **kwargs):
                if "SELECT DISTINCT lower(btrim(content_sha256))" in query and params:
                    hash_batches.append(len(params[1]))
                if "SELECT DISTINCT m.storage_source_id, m.object_key" in query and params:
                    reference_batches.append(len(params[0]))
                return self._cursor.execute(query, params, **kwargs)

            def __getattr__(self, name):
                return getattr(self._cursor, name)

        class ObservedConnection:
            def __init__(self, connection):
                self._connection = connection

            def cursor(self, *args, **kwargs):
                return ObservedCursor(self._connection.cursor(*args, **kwargs))

            def close(self):
                return self._connection.close()

            def __getattr__(self, name):
                return getattr(self._connection, name)

        monkeypatch.setattr(
            repository, "_connect",
            lambda: ObservedConnection(original_connect()),
        )

        assert repository.find_existing_content_hashes([]) == set()
        assert repository.find_existing_content_hashes(iter(())) == set()
        assert repository.find_existing_storage_references([]) == set()
        assert repository.find_existing_storage_references(iter(())) == set()
        assert repository.get_by_storage_references([]) == {}
        assert repository.get_by_storage_references(iter(())) == {}
        assert hash_batches == [] and reference_batches == []

        missing_hashes = (f"{index + 100000:064x}" for index in range(1201))
        assert repository.find_existing_content_hashes(missing_hashes) == set()
        assert hash_batches == [500, 500, 201]

        missing_references = (
            (f"source-missing-{index}", f"uploads/missing-{index}.jpg")
            for index in range(1201)
        )
        assert repository.find_existing_storage_references(missing_references) == set()
        assert reference_batches == [500, 500, 201]

        expected_hashes = {
            "a" * 64, "b" * 64, "c" * 64, "d" * 64,
            "e" * 64, "1" * 64, "2" * 64, "3" * 64,
        }
        requested_hashes = [
            "", " ", None, "  " + "A" * 64 + "  ", "a" * 64,
            *(value.upper() for value in expected_hashes),
            "4" * 64, "5" * 64, "f" * 64,
        ]
        assert repository.find_existing_content_hashes(
            value for value in requested_hashes
        ) == expected_hashes
        assert all(0 < count <= 500 for count in hash_batches)
        assert other_project.find_existing_content_hashes(
            ["a" * 64, "4" * 64, "5" * 64]
        ) == {"4" * 64, "5" * 64}

        expected_references = {
            ("source-a", "uploads/shared.jpg"),
            ("source-b", "uploads/shared.jpg"),
            ("source-a", "uploads/a-only.jpg"),
            ("source-a", "uploads/duplicate.jpg"),
            ("source-a", "uploads/tie.jpg"),
        }
        requested_references = [
            (" source-a ", "uploads/shared.jpg"),
            ("source-a", "uploads/shared.jpg"),
            ("source-b", "uploads/shared.jpg"),
            ("source-b", "uploads/a-only.jpg"),
            ("source-a", "uploads/a-only.jpg"),
            ("source-a", "uploads/b-only.jpg"),
            ("source-a", "uploads/shared.jpg "),
            ("source-a", "uploads/duplicate.jpg"),
            ("source-a", "uploads/tie.jpg"),
            ("", "uploads/shared.jpg"),
            ("source-a", ""),
            ("source-a", None),
            (None, "uploads/shared.jpg"),
        ]
        assert repository.find_existing_storage_references(
            value for value in requested_references
        ) == expected_references
        assert all(0 < count <= 500 for count in reference_batches)
        assert other_project.find_existing_storage_references(
            [("source-a", "uploads/b-only.jpg"), ("source-b", "uploads/shared.jpg")]
        ) == {
            ("source-a", "uploads/b-only.jpg"),
            ("source-b", "uploads/shared.jpg"),
        }

        mapped = repository.get_by_storage_references(
            value for value in requested_references
        )
        assert set(mapped) == expected_references
        assert mapped[("source-a", "uploads/shared.jpg")]["id"] == "legacy-hash"
        assert mapped[("source-a", "uploads/duplicate.jpg")]["id"] == "zz-first"
        assert mapped[("source-a", "uploads/tie.jpg")]["id"] == "tie-ref-a"
        other_mapped = other_project.get_by_storage_references(
            [
                ("source-b", "uploads/shared.jpg"),
                ("source-a", "uploads/b-only.jpg"),
                ("source-a", "uploads/a-only.jpg"),
            ]
        )
        assert set(other_mapped) == {
            ("source-b", "uploads/shared.jpg"),
            ("source-a", "uploads/b-only.jpg"),
        }
        assert other_mapped[("source-b", "uploads/shared.jpg")]["id"] == "project-b-shared"

        with pytest.raises(
            ValueError, match="storage reference lookup is limited to 500",
        ):
            repository.get_by_storage_references(
                (("source-a", "uploads/shared.jpg") for _ in range(501))
            )
        assert repository.get_by_storage_references(
            [("source-a", "uploads/shared.jpg")] * 500
        ) == {
            ("source-a", "uploads/shared.jpg"): mapped[
                ("source-a", "uploads/shared.jpg")
            ],
        }
        assert repository.current_revision() == revision_before
        assert repository.get("legacy-hash")["content_sha256"] == legacy_hash
        assert {row["id"] for row in repository.read().rows} == {
            row["id"] for row in rows
        }
    finally:
        _cleanup_lookup_projects()
