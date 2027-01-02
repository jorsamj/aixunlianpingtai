"""Picker HTTP contracts on an admitted PostgreSQL project (isolated PG)."""
from __future__ import annotations

import importlib
import json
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
pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from platform_core.annotation_postgres_repository import PostgresAnnotationRepository  # noqa: E402
from platform_core.material_postgres_repository import PostgresMaterialRepository  # noqa: E402
from platform_core.material_repository import write_material_store_admission  # noqa: E402
from platform_core.training_material_picker_api import training_material_picker_router  # noqa: E402
from platform_core.u3_shadow import ensure_schema  # noqa: E402

PROJECT_ID = "u3-picker-api"


def _cleanup() -> None:
    with psycopg.connect(DSN) as connection:
        with connection.cursor() as cursor:
            for table in ("annotation_label_reference", "annotation", "material_label",
                          "material_annotation_scope", "material", "store_revision"):
                cursor.execute(f"DELETE FROM w3_material_gt.{table} WHERE project_id=%s", (PROJECT_ID,))
        connection.commit()


def test_picker_http_contracts_on_an_admitted_project(tmp_path, monkeypatch):
    import platform_core.training_label_tasks as label_tasks

    monkeypatch.setattr(
        label_tasks, "resolve_training_label_contract",
        lambda *_args, **_kwargs: {
            "effective_label_codes": ["fire", "smoke"],
            "task_negative_context": "ctx-1",
            "base_training_mode": "mother_model_init",
        },
    )

    data = tmp_path / "data"
    project = data / "projects" / PROJECT_ID
    project.mkdir(parents=True)
    (project / "meta.json").write_text(json.dumps({
        "id": PROJECT_ID, "name": PROJECT_ID,
        "labels": [{"code": "fire", "class_id": 0, "status": "active"},
                   {"code": "smoke", "class_id": 1, "status": "active"}],
        "label_meta": [{"code": "fire", "class_id": 0, "status": "active"},
                       {"code": "smoke", "class_id": 1, "status": "active"}],
    }), encoding="utf-8")
    with psycopg.connect(DSN) as connection:
        ensure_schema(connection)
        connection.commit()
    _cleanup()
    try:
        materials = PostgresMaterialRepository(project, DSN)
        materials.upsert_many([
            {"id": "m1", "original_name": "a.jpg", "object_key": "uploads/a.jpg",
             "processing_status": "processed", "dataset_id": "d1", "split": "train",
             "content_sha256": "a" * 64,
             "import_batch_id": "batch-api", "zip_folder_source": {"job_id": "batch-api"}},
            {"id": "m2", "original_name": "b.jpg", "object_key": "uploads/b.jpg",
             "processing_status": "processed", "dataset_id": "d1", "split": "train",
             "import_batch_id": "batch-api", "zip_folder_source": {"job_id": "batch-api"}},
        ])
        annotations = PostgresAnnotationRepository(project, DSN)
        box = [{"label": "fire", "class_id": 0, "x1": 1, "y1": 1, "x2": 5, "y2": 5}]
        annotations.upsert("m1", box, annotation_state="annotated", annotation_scope=["fire"], expected_version=0)
        write_material_store_admission(project, dsn=DSN, operator="ops", reason="test")
        monkeypatch.setenv("MATERIAL_STORE_PROVIDER", "postgresql")
        monkeypatch.setenv("MC_MATERIAL_POSTGRES_DSN", DSN)

        from platform_core.annotation_repository import open_annotation_repository

        def review_negative(project_id, item, codes, actor):
            repo = open_annotation_repository(data / "projects" / project_id)
            image_id = str(item["image_id"])
            expected = int(item["expected_version"])
            source = str(item["source_content_sha256"])
            current = repo.get(image_id)
            if any(str(box.get("label") or box.get("code")) in set(codes)
                   for box in current.get("boxes") or []):
                raise ValueError("target present")
            boxes = list(current.get("boxes") or [])
            scope = sorted(set(current.get("annotation_scope") or []) | set(codes))
            repo.upsert(
                image_id, boxes,
                annotation_state="annotated" if boxes else "confirmed_empty",
                annotation_scope=scope,
                expected_version=expected, source_content_sha256=source,
                review_evidence={
                    "actor_id": str(actor["actor_id"]),
                    "reviewed_label_codes": codes,
                    "source_content_sha256": source,
                },
                reviewed_label_codes=codes, project_material=True,
            )

        app = FastAPI()
        app.include_router(training_material_picker_router(
            lambda _pid: None,
            lambda: data,
            project_path_provider=lambda pid: data / "projects" / pid,
            algorithm_provider=lambda _pid, aid: ({"id": aid, "key": "yolo11", "name": "yolo11", "versions": []} if aid else None),
            actor_provider=lambda _request, _pid: {"actor_id": "qa"},
            review_negative_provider=review_negative,
        ))
        client = TestClient(app)
        base = f"/api/v62/projects/{PROJECT_ID}/training-materials"

        page = client.post(base + "/page", json={"page_size": 10})
        assert page.status_code == 200, page.text
        assert page.json()["total"] == 2
        assert {item["id"] for item in page.json()["items"]} == {"m1", "m2"}

        ids = client.get(base + "/ids", params={"limit": 10})
        assert ids.status_code == 200, ids.text
        assert set(ids.json()["items"]) == {"m1", "m2"}
        labelled = client.get(base + "/ids", params={"limit": 10, "label": ["fire"]})
        assert labelled.status_code == 200, labelled.text
        assert set(labelled.json()["items"]) == {"m1"}
        filtered_page = client.post(base + "/page", json={"page_size": 10, "labels": ["fire"]})
        assert filtered_page.status_code == 200, filtered_page.text
        assert filtered_page.json()["total"] == 1

        summary = client.post(base + "/selection-summary", json={"image_ids": ["m1", "m2"]})
        assert summary.status_code == 200, summary.text
        assert summary.json()["requested_count"] == 2
        assert summary.json()["matched_count"] == 2
        assert summary.json()["eligible_count"] == 1

        freeze = client.post(base + "/selection-reference", json={
            "algorithm_asset_id": "alg-1", "image_ids": ["m1", "m2"],
        })
        assert freeze.status_code == 200, freeze.text
        receipt = freeze.json()
        assert receipt.get("selection_ref")
        membership = client.post(base + "/selection-membership", json={
            "selection_ref": receipt["selection_ref"],
            "algorithm_asset_id": "alg-1",
            "image_ids": ["m1", "m2"],
        })
        assert membership.status_code == 200, membership.text
        assert set(membership.json()["items"]) == {"m1", "m2"}
        frozen_summary = client.post(base + "/selection-summary", json={
            "train_selection_ref": receipt["selection_ref"],
            "algorithm_asset_id": "alg-1",
        })
        assert frozen_summary.status_code == 200, frozen_summary.text
        assert frozen_summary.json()["requested_count"] == 2
        assert frozen_summary.json()["selection_reference"] is True

        zip_sources = client.get(base + "/zip-fixed-sources", params={"offset": 0, "limit": 10})
        assert zip_sources.status_code == 200, zip_sources.text
        assert zip_sources.json()["items"][0]["job_id"] == "batch-api"
        assert zip_sources.json()["items"][0]["image_count"] == 2

        role_page = client.post(base + "/role-page", json={
            "page_size": 10, "algorithm_asset_id": "alg-1",
        })
        assert role_page.status_code == 200, role_page.text
        assert role_page.json()["total"] == 2

        def zip_source(job, path, intent):
            return {
                "job_id": job, "source_path": path,
                "folder_key": str(__import__("pathlib").PurePosixPath(path).parent),
                "source_zip_sha256": "a" * 64, "source_scan_digest": "b" * 64,
                "rule_digest": "c" * 64, "usage_intent": intent,
                "classification_status": "applied",
            }

        zip_rows = [
            {"id": "z1", "original_name": "z1.jpg", "object_key": "uploads/z1.jpg",
             "processing_status": "processed", "content_sha256": "d" * 64,
             "import_batch_id": "batch-zip", "source_task_id": "batch-zip",
             "zip_folder_source": zip_source("batch-zip", "zip/z1.jpg", "train")},
            {"id": "z2", "original_name": "z2.jpg", "object_key": "uploads/z2.jpg",
             "processing_status": "processed", "content_sha256": "e" * 64,
             "import_batch_id": "batch-zip", "source_task_id": "batch-zip",
             "zip_folder_source": zip_source("batch-zip", "zip/z2.jpg", "val")},
            {"id": "z3", "original_name": "z3.jpg", "object_key": "uploads/z3.jpg",
             "processing_status": "processed", "content_sha256": "f" * 64,
             "import_batch_id": "batch-zip", "source_task_id": "batch-zip",
             "zip_folder_source": zip_source("batch-zip", "zip/z3.jpg", "test")},
        ]
        materials.upsert_many(zip_rows)
        annotations.upsert("z1", [*box, {**box[0], "label": "smoke"}], annotation_state="annotated",
                           annotation_scope=["fire", "smoke"], expected_version=0)
        annotations.upsert("z2", [], annotation_state="confirmed_empty", annotation_scope=["fire", "smoke"], expected_version=0)
        annotations.upsert("z3", [], annotation_state="confirmed_empty", annotation_scope=["fire", "smoke"], expected_version=0)

        zip_preview = client.post(base + "/zip-fixed-split-preview", json={
            "algorithm_asset_id": "alg-1", "zip_source_job_ids": ["batch-zip"],
        })
        assert zip_preview.status_code == 200, zip_preview.text
        preview_body = zip_preview.json()
        assert preview_body.get("preview_digest"), preview_body
        import uuid

        zip_freeze = client.post(base + "/zip-fixed-split-freeze", json={
            "algorithm_asset_id": "alg-1", "zip_source_job_ids": ["batch-zip"],
            "preview_digest": preview_body["preview_digest"],
            "request_id": str(uuid.uuid4()),
        })
        assert zip_freeze.status_code == 200, zip_freeze.text
        assert zip_freeze.json()["train_selection_ref"]
        assert zip_freeze.json()["validation_selection_ref"]

        review_scopes = client.post(base + "/review-scopes", json={
            "confirmed": True, "algorithm_asset_id": "alg-1",
            "expected_material_revision": materials.current_revision(),
            "expected_annotation_revision": annotations.current_revision(),
            "items": [{"image_id": "m1", "expected_version": 1,
                       "source_content_sha256": "a" * 64,
                       "reviewed_label_codes": ["smoke"]}],
        })
        assert review_scopes.status_code == 200, review_scopes.text
        assert review_scopes.json()["succeeded"] == ["m1"]
        assert "smoke" in PostgresAnnotationRepository(project, DSN).get("m1")["annotation_scope"]

        materials.upsert({"id": "m4", "original_name": "d.jpg", "object_key": "uploads/d.jpg",
                          "processing_status": "processed", "content_sha256": "c" * 64})
        review = client.post(base + "/review-negative", json={
            "confirmed": True, "algorithm_asset_id": "alg-1",
            "items": [{"image_id": "m4", "expected_version": 0,
                       "source_content_sha256": "c" * 64}],
        })
        assert review.status_code == 200, review.text
        assert review.json()["succeeded"] == ["m4"]
        reviewed = PostgresAnnotationRepository(project, DSN).get("m4")
        assert reviewed["annotation_state"] == "confirmed_empty"
        assert reviewed["version"] == 1

        compatibility = client.post(base + "/compatibility", json={
            "algorithm_asset_id": "alg-1", "train_image_ids": ["m1", "m2"],
            "train_labels": ["fire", "smoke"],
        })
        assert compatibility.status_code == 200, compatibility.text
        assert compatibility.json()["material_revision"] >= 1

        materials.upsert({"id": "m5", "original_name": "e.jpg", "object_key": "uploads/e.jpg",
                          "processing_status": "processed", "content_sha256": "b" * 64})
        annotations.upsert("m5", box, annotation_state="annotated",
                           annotation_scope=["fire"], expected_version=0)
        plan = client.post(base + "/review-scope-plans", json={
            "algorithm_asset_id": "alg-1", "train_labels": ["fire", "smoke"],
            "train_image_ids": ["m5"], "test_image_ids": [],
            "expected_material_revision": materials.current_revision(),
            "expected_annotation_revision": annotations.current_revision(),
            "selection": {"all_issues": True},
        })
        assert plan.status_code == 200, plan.text
        plan_body = plan.json()
        plan_id = plan_body.get("task_id") or plan_body.get("plan_id")
        assert plan_id
        executed = client.post(
            base + "/review-scope-plans/" + str(plan_id) + "/execute",
            json={"confirmed": True, "max_items": 10},
        )
        assert executed.status_code == 200, executed.text
        assert "smoke" in PostgresAnnotationRepository(project, DSN).get("m5")["annotation_scope"]

        negative_preview = client.post(base + "/negative-preview", json={
            "algorithm_asset_id": "alg-1", "image_ids": ["m1", "m2"],
        })
        assert negative_preview.status_code == 200, negative_preview.text
        assert "positive" in negative_preview.json()["counts"]
    finally:
        _cleanup()
