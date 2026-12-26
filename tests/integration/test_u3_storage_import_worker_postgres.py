"""Real PostgreSQL storage-import Worker: YOLO scan, confirmation, indexing, rescan."""
from __future__ import annotations

import importlib
import io
import json
import os
from pathlib import Path

import pytest


def _require_or_skip(module_name: str, reason: str):
    try:
        return importlib.import_module(module_name)
    except ImportError:
        if os.environ.get("MC_REQUIRE_POSTGRES", "").strip() == "1":
            raise RuntimeError(
                f"MC_REQUIRE_POSTGRES=1 but {module_name} is unavailable: {reason}"
            )
        pytest.skip(reason, allow_module_level=True)


psycopg = _require_or_skip("psycopg", "psycopg 3 is required for PostgreSQL contracts")
DSN = os.environ.get("MC_TEST_POSTGRES_DSN", "").strip()
if not DSN:
    _require_or_skip("__missing_dsn__", "MC_TEST_POSTGRES_DSN is not configured")

from PIL import Image  # noqa: E402

from platform_core.annotation_postgres_repository import (  # noqa: E402
    PostgresAnnotationRepository,
)
from platform_core.annotation_repository import (  # noqa: E402
    AnnotationRepository,
    open_annotation_repository,
)
from platform_core.material_postgres_repository import (  # noqa: E402
    PostgresMaterialRepository,
)
from platform_core.material_repository import (  # noqa: E402
    MaterialRepository,
    open_material_repository,
    write_material_store_admission,
)
from platform_core.storage import LocalStorageProvider, StorageSourceRepository  # noqa: E402
from platform_core.storage.import_candidates import ImportCandidateStore  # noqa: E402
from platform_core.storage.import_confirmation import confirm_import  # noqa: E402
from platform_core.storage.import_tasks import StorageImportHandler  # noqa: E402
from platform_core.task_runtime import (  # noqa: E402
    ArtifactStore,
    Scheduler,
    TaskKind,
    TaskRecord,
    TaskRepository,
    TaskStatus,
)
from platform_core.u3_shadow import ensure_schema  # noqa: E402


PROJECT_ID = "u3-storage-import-worker"
PG_TABLES = (
    "annotation_label_reference",
    "annotation",
    "task_negative_confirmation",
    "material_label",
    "material_annotation_scope",
    "material",
    "store_revision",
)


def _cleanup_postgres(project_id: str) -> None:
    with psycopg.connect(DSN) as connection:
        with connection.cursor() as cursor:
            for table in PG_TABLES:
                cursor.execute(
                    f"DELETE FROM w3_material_gt.{table} WHERE project_id=%s",
                    (project_id,),
                )
        connection.commit()


def _jpg(color: str) -> bytes:
    stream = io.BytesIO()
    Image.new("RGB", (32, 24), color).save(stream, format="JPEG")
    return stream.getvalue()


def _stage_scan(
    artifacts: ArtifactStore, task_id: str, payload_ref: str,
) -> None:
    artifacts.atomic_write_json(task_id, payload_ref, {
        "mode": "storage_scan",
        "execution_mode": "local",
        "storage_source_id": "u3-external-yolo",
        "prefix": "incoming",
        "recursive": True,
        "import_format": "yolo",
        "dataset_yaml": "incoming/data.yaml",
    })


def test_storage_import_worker_real_postgres_scan_confirm_and_existing_reference_recheck(
    tmp_path, monkeypatch,
):
    data = tmp_path / "data"
    project = data / "projects" / PROJECT_ID
    project.mkdir(parents=True)
    platform_labels = [
        {"code": "smoke", "display_name": "吸烟", "status": "active"},
        {"code": "fire", "display_name": "烟火", "status": "active"},
    ]
    (project / "meta.json").write_text(
        json.dumps({
            "labels": ["smoke", "fire"],
            "label_meta": platform_labels,
        }, ensure_ascii=False),
        encoding="utf-8",
    )

    source_root = tmp_path / "external-yolo"
    source_files = {
        "incoming/data.yaml": (
            "path: .\n"
            "train: images/train\n"
            "val: images/val\n"
            "names:\n"
            "  0: cigarette\n"
            "  1: flame\n"
        ).encode("utf-8"),
        "incoming/images/train/positive.jpg": _jpg("red"),
        "incoming/images/val/negative.jpg": _jpg("blue"),
        "incoming/labels/train/positive.txt": (
            "0 0.5 0.5 0.5 0.5\n1 0.25 0.25 0.25 0.5\n"
        ).encode("utf-8"),
        "incoming/labels/val/negative.txt": b"",
    }
    for relative, content in source_files.items():
        path = source_root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    provider = LocalStorageProvider("u3-external-yolo", source_root)
    sources = StorageSourceRepository(data / "storage" / "storage_sources.sqlite3")
    sources.create({
        "id": "u3-external-yolo",
        "name": "u3-external-yolo",
        "type": "local",
        "config": {"root": str(source_root)},
    })

    with psycopg.connect(DSN) as connection:
        ensure_schema(connection)
        connection.commit()
    _cleanup_postgres(PROJECT_ID)
    try:
        write_material_store_admission(
            project,
            dsn=DSN,
            operator="github-hosted-storage-import-worker-contract",
            reason="isolated real PostgreSQL storage-import Worker acceptance",
        )
        monkeypatch.setenv("MATERIAL_STORE_PROVIDER", "postgresql")
        monkeypatch.setenv("MC_MATERIAL_POSTGRES_DSN", DSN)
        monkeypatch.delenv("ALGORITHM_STORE_PROVIDER", raising=False)
        monkeypatch.delenv("STORAGE_SOURCE_PROVIDER", raising=False)

        pg_materials = open_material_repository(project)
        pg_annotations = open_annotation_repository(project)
        assert isinstance(pg_materials, PostgresMaterialRepository)
        assert isinstance(pg_annotations, PostgresAnnotationRepository)

        task_root = data / "task_runtime"
        repository = TaskRepository(task_root / "tasks.sqlite3")
        artifacts = ArtifactStore(task_root / "artifacts")
        scheduler = Scheduler(
            repository,
            artifacts,
            "postgres-storage-import-worker",
            {TaskKind.MATERIAL_IMPORT: StorageImportHandler(data)},
            {"storage.import"},
        )
        task_id = "u3-storage-import-worker"
        task = TaskRecord.new(
            task_id, PROJECT_ID, TaskKind.MATERIAL_IMPORT,
            "request.json", "storage:u3-external-yolo",
        )
        _stage_scan(artifacts, task_id, task.payload_ref)
        repository.create(task)

        assert scheduler.run_once() is True
        waiting = repository.get(task_id)
        assert waiting.status is TaskStatus.AWAITING_CONFIRMATION
        scan_result = artifacts.read_json(task_id, waiting.result_ref)
        assert scan_result["stage"] == "awaiting_confirmation"
        assert scan_result["scanned_files"] == 2
        assert scan_result["importable_images"] == 2
        assert scan_result["duplicates"] == 0
        assert scan_result["manifest_ref"] == "scan/candidates.sqlite3"
        assert scan_result["import_format"] == "yolo"
        assert scan_result["external_classes"] == [
            {"class_id": 0, "name": "cigarette"},
            {"class_id": 1, "name": "flame"},
        ]

        store = ImportCandidateStore(
            artifacts.artifact_path(task_id, scan_result["manifest_ref"])
        )
        keys = [row["object_key"] for row in store.iter_status("IMPORTABLE")]
        assert keys == [
            "incoming/images/train/positive.jpg",
            "incoming/images/val/negative.jpg",
        ]
        assert store.counts() == {"IMPORTABLE": 2}
        assert store.quality_summary()["annotation_status"] == {
            "annotated": 1, "confirmed_empty": 1,
        }
        candidate_annotations = store.annotations_for_keys(keys)
        assert candidate_annotations[keys[0]]["annotation_status"] == "annotated"
        assert candidate_annotations[keys[1]]["annotation_status"] == "confirmed_empty"
        assert pg_materials.count_filtered() == 0
        assert pg_annotations.summary() == {
            "unannotated": 0, "annotated": 0, "confirmed_empty": 0, "total": 0,
        }

        confirmation = confirm_import(
            store,
            artifacts,
            task_id,
            object_keys=keys,
            label_mapping={"0": "smoke", "1": "fire"},
            create_labels=[],
            accept_quality_report=True,
            labels=platform_labels,
            create_label=lambda code: code,
        )
        assert confirmation["label_mapping"] == {"0": "smoke", "1": "fire"}
        assert confirmation["selected_count"] == 2
        assert pg_materials.count_filtered() == 0
        assert pg_annotations.summary()["total"] == 0
        resumed = repository.resume_after_confirmation(task_id)
        assert resumed.status is TaskStatus.QUEUED

        assert scheduler.run_once() is True
        completed = repository.get(task_id)
        assert completed.status is TaskStatus.SUCCEEDED, completed.error
        final = artifacts.read_json(task_id, completed.result_ref)
        assert final["task_id"] == task_id
        assert final["selected"] == final["indexed"] == final["imported"] == 2
        assert final["annotations_written"] == 2
        assert final["boxes_imported"] == 2
        assert final["negative_samples"] == 1
        assert final["new_materials_indexed"] == 2
        assert final["failed"] == 0

        material_snapshot = pg_materials.read()
        assert material_snapshot.rows and len(material_snapshot.rows) == 2
        by_name = {row["filename"]: row for row in material_snapshot.rows}
        positive = by_name["positive.jpg"]
        negative = by_name["negative.jpg"]
        for material, key, split in (
            (positive, "incoming/images/train/positive.jpg", "train"),
            (negative, "incoming/images/val/negative.jpg", "val"),
        ):
            assert material["id"]
            assert material["storage_source_id"] == "u3-external-yolo"
            assert material["object_key"] == key
            assert material["imported_split"] == split
            assert material["content_sha256"] == next(
                candidate["content_sha256"]
                for candidate in store.iter_status("IMPORTABLE")
                if candidate["object_key"] == key
            )
            assert provider.exists(key)
        assert pg_materials.count_filtered() == 2

        material_revision = pg_materials.current_revision()
        annotation_revision = pg_annotations.current_revision()
        assert pg_annotations.summary() == {
            "unannotated": 0, "annotated": 1, "confirmed_empty": 1, "total": 2,
        }
        positive_ann = pg_annotations.get(positive["id"])
        negative_ann = pg_annotations.get(negative["id"])
        assert positive_ann["image_id"] == positive["id"]
        assert int(positive_ann["version"]) >= 1
        assert positive_ann["annotation_state"] == "annotated"
        assert positive_ann["annotation_scope"] == ["fire", "smoke"]
        assert [(box["label"], box["class_id"]) for box in positive_ann["boxes"]] == [
            ("smoke", 0), ("fire", 1),
        ]
        assert all(
            box["source_task_id"] == task_id
            and box["source_format"] == "yolo"
            and box["source_class_id"] in {"0", "1"}
            for box in positive_ann["boxes"]
        )
        smoke_box, fire_box = positive_ann["boxes"]
        assert (smoke_box["x1"], smoke_box["y1"], smoke_box["x2"], smoke_box["y2"]) == (
            8.0, 6.0, 24.0, 18.0,
        )
        assert (fire_box["x1"], fire_box["y1"], fire_box["x2"], fire_box["y2"]) == (
            4.0, 0.0, 12.0, 12.0,
        )
        assert negative_ann["image_id"] == negative["id"]
        assert int(negative_ann["version"]) >= 1
        assert negative_ann["annotation_state"] == "confirmed_empty"
        assert negative_ann["boxes"] == []
        assert negative_ann["annotation_scope"] == ["fire", "smoke"]

        sqlite_materials = MaterialRepository(project)
        sqlite_annotations = AnnotationRepository(project)
        assert sqlite_materials.count_filtered() == 0
        assert all(
            sqlite_annotations.exists(row["id"]) is False
            for row in (positive, negative)
        )
        assert not (project / "uploads").exists()
        for relative, content in source_files.items():
            assert provider.exists(relative)
            assert (source_root / relative).read_bytes() == content

        recheck_id = "u3-storage-import-worker-recheck"
        recheck_task = TaskRecord.new(
            recheck_id, PROJECT_ID, TaskKind.MATERIAL_IMPORT,
            "request.json", "storage:u3-external-yolo",
        )
        artifacts.atomic_write_json(recheck_id, recheck_task.payload_ref, {
            "mode": "storage_scan",
            "execution_mode": "local",
            "storage_source_id": "u3-external-yolo",
            "prefix": "incoming/images",
            "recursive": True,
            "import_format": "images",
        })
        repository.create(recheck_task)
        assert scheduler.run_once() is True
        recheck = repository.get(recheck_id)
        assert recheck.status is TaskStatus.AWAITING_CONFIRMATION
        recheck_result = artifacts.read_json(recheck_id, recheck.result_ref)
        assert recheck_result["stage"] == "awaiting_confirmation"
        assert recheck_result["scanned_files"] == 2
        assert recheck_result["importable_images"] == 0
        assert recheck_result["duplicates"] == 2
        assert recheck_result["skipped_files"] == 0
        assert recheck_result["import_format"] == "images"
        recheck_store = ImportCandidateStore(
            artifacts.artifact_path(recheck_id, recheck_result["manifest_ref"])
        )
        assert recheck_store.counts() == {"DUPLICATE": 2}
        assert list(recheck_store.iter_status("IMPORTABLE")) == []
        duplicates = list(recheck_store.iter_status("DUPLICATE"))
        assert {row["object_key"] for row in duplicates} == set(keys)
        assert all(int(row["duplicate"]) == 1 for row in duplicates)
        assert pg_materials.count_filtered() == 2
        assert pg_materials.current_revision() == material_revision
        assert pg_annotations.current_revision() == annotation_revision
        assert pg_annotations.summary() == {
            "unannotated": 0, "annotated": 1, "confirmed_empty": 1, "total": 2,
        }
        assert sqlite_materials.count_filtered() == 0
        assert all(
            sqlite_annotations.exists(row["id"]) is False
            for row in (positive, negative)
        )
        for relative, content in source_files.items():
            assert (source_root / relative).read_bytes() == content
    finally:
        _cleanup_postgres(PROJECT_ID)
