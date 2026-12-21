"""Real PostgreSQL plain upload and upload-request replay HTTP acceptance."""
from __future__ import annotations

import copy
import io
import os
import uuid
from pathlib import Path

import pytest


DSN = os.environ.get("MC_TEST_POSTGRES_DSN", "").strip()
REQUIRE_POSTGRES = os.environ.get("MC_REQUIRE_POSTGRES", "").strip() == "1"
if not DSN:
    if REQUIRE_POSTGRES:
        raise RuntimeError("MC_REQUIRE_POSTGRES=1 but MC_TEST_POSTGRES_DSN is not configured")
    pytest.skip("MC_TEST_POSTGRES_DSN is not configured", allow_module_level=True)

try:
    import psycopg
except ImportError as error:
    if REQUIRE_POSTGRES:
        raise RuntimeError("MC_REQUIRE_POSTGRES=1 but psycopg is unavailable") from error
    pytest.skip("psycopg 3 is required for the PostgreSQL upload HTTP contract", allow_module_level=True)

from fastapi.testclient import TestClient
from PIL import Image

import app as platform
from platform_core.annotation_postgres_repository import PostgresAnnotationRepository
from platform_core.annotation_repository import (
    AnnotationRepository,
    open_annotation_repository,
)
from platform_core.material_postgres_repository import PostgresMaterialRepository
from platform_core.material_repository import (
    MaterialRepository,
    open_material_repository,
    write_material_store_admission,
)
from platform_core.u3_shadow import ensure_schema


PG_TABLES = (
    "annotation_label_reference",
    "annotation",
    "task_negative_confirmation",
    "material_label",
    "material",
    "store_revision",
)
ADMISSION_OPERATOR = "github-hosted-plain-upload-contract"
ADMISSION_REASON = "isolated real PostgreSQL plain upload HTTP acceptance"


def _cleanup_postgres_project(project_id):
    with psycopg.connect(DSN) as connection:
        with connection.cursor() as cursor:
            for table in PG_TABLES:
                cursor.execute(
                    f"DELETE FROM w3_material_gt.{table} WHERE project_id=%s",
                    (project_id,),
                )
        connection.commit()


def _write_admission(project_path):
    return write_material_store_admission(
        project_path,
        dsn=DSN,
        operator=ADMISSION_OPERATOR,
        reason=ADMISSION_REASON,
    )


@pytest.fixture(scope="module")
def http_client():
    """TestClient without lifespan: no unrelated bootstrap background threads."""
    client = TestClient(platform.app, raise_server_exceptions=False)
    try:
        yield client
    finally:
        client.close()


def test_plain_upload_http_real_postgres_replay_and_legacy_total(http_client, monkeypatch):
    assert Path(platform.DATA_DIR).resolve() == Path(os.environ["MC_TRAIN_DATA_DIR"]).resolve()
    assert platform.ALLOW_MULTIPLE_PROJECTS_FOR_TESTS is True
    client = http_client
    project_id = None
    postgres_schema_ready = False
    try:
        created = client.post(
            "/api/projects",
            json={
                "name": f"v53-plain-upload-pg-{uuid.uuid4().hex[:8]}",
                "labels": [],
            },
        )
        assert created.status_code == 200, created.text
        project_id = created.json()["id"]
        project_path = Path(platform.project_dir(project_id)).resolve()
        assert MaterialRepository(project_path).count_filtered() == 0

        _write_admission(project_path)
        monkeypatch.setenv("MATERIAL_STORE_PROVIDER", "postgresql")
        monkeypatch.setenv("MC_MATERIAL_POSTGRES_DSN", DSN)
        monkeypatch.delenv("ALGORITHM_STORE_PROVIDER", raising=False)
        with psycopg.connect(DSN) as connection:
            ensure_schema(connection)
            connection.commit()
        postgres_schema_ready = True
        postgres_materials = open_material_repository(project_path)
        postgres_annotations = open_annotation_repository(project_path)
        assert isinstance(postgres_materials, PostgresMaterialRepository)
        assert isinstance(postgres_annotations, PostgresAnnotationRepository)

        original_count_filtered = PostgresMaterialRepository.count_filtered
        count_calls = []

        def observed_count_filtered(repository, *args, **kwargs):
            count_calls.append(repository.project_id)
            return original_count_filtered(repository, *args, **kwargs)

        monkeypatch.setattr(PostgresMaterialRepository, "count_filtered", observed_count_filtered)
        image_bytes = io.BytesIO()
        Image.new("RGB", (32, 24), (25, 80, 160)).save(image_bytes, format="PNG")
        image_payload = image_bytes.getvalue()
        request_id = f"plain-upload-pg-{uuid.uuid4().hex[:12]}"
        upload_url = f"/api/projects/{project_id}/images"
        form = {
            "dataset_id": "default",
            "storage_source_id": "default_local",
            "upload_request_id": request_id,
        }

        def post_same_image(request_key):
            return client.post(
                upload_url,
                files=[("files", ("plain-pg.png", image_payload, "image/png"))],
                data={**form, "upload_request_id": request_key},
            )

        first = post_same_image(request_id)
        assert first.status_code == 200, first.text
        first_body = first.json()
        assert first_body["batch_id"] == request_id
        assert first_body["replayed"] is False
        assert first_body["uploaded_count"] == 1, {
            "uploaded_count": first_body.get("uploaded_count"),
            "failed": first_body.get("failed"),
        }
        assert first_body["failed_count"] == 0
        assert first_body["failed"] == []
        assert first_body["total"] == 1
        image_id = first_body["uploaded_image_ids"][0]
        assert [row["id"] for row in first_body["uploaded"]] == [image_id]
        assert count_calls == [project_id]

        # The response succeeds above using the selected PostgreSQL store's count.
        assert original_count_filtered(postgres_materials) == 1
        assert MaterialRepository(project_path).count_filtered() == 0
        pg_material = postgres_materials.get(image_id)
        assert pg_material is not None
        assert pg_material["id"] == image_id
        assert pg_material["annotation_state"] == "unannotated"

        expected_initial = {
            "unannotated": 1,
            "annotated": 0,
            "confirmed_empty": 0,
            "total": 1,
        }
        assert isinstance(postgres_annotations, PostgresAnnotationRepository)
        assert postgres_annotations.summary() == expected_initial
        pg_annotation = postgres_annotations.get(image_id)
        assert pg_annotation["image_id"] == image_id
        assert pg_annotation["annotation_state"] == "unannotated"
        assert int(pg_annotation["version"]) >= 1
        assert AnnotationRepository(project_path).exists(image_id) is False

        receipt_response = client.get(
            f"/api/v55/projects/{project_id}/upload-batches/{request_id}"
        )
        assert receipt_response.status_code == 200, receipt_response.text
        receipt = receipt_response.json()
        assert receipt["upload_request_status"] == "SUCCEEDED"
        assert receipt["upload_material_total"] == 1
        assert [item["image_id"] for item in receipt["items"]] == [image_id]
        assert receipt["items"][0]["image"]["id"] == image_id

        # Same request ID and file: receipt total is reused without a new store count.
        count_calls.clear()
        replay = post_same_image(request_id)
        assert replay.status_code == 200, replay.text
        replay_body = replay.json()
        assert replay_body["replayed"] is True
        assert replay_body["batch_id"] == request_id
        assert replay_body["uploaded_image_ids"] == [image_id]
        assert replay_body["uploaded_count"] == 1
        assert replay_body["total"] == 1
        assert replay_body["failed_count"] == 0
        assert count_calls == []
        assert original_count_filtered(postgres_materials) == 1
        assert MaterialRepository(project_path).count_filtered() == 0
        assert postgres_annotations.summary() == expected_initial

        # An isolated legacy receipt without the total field forces the existing
        # fallback read through the selected PostgreSQL material repository.
        store = platform.upload_batch_store(project_id)
        stored = store.read(request_id)
        legacy_id = f"legacy-no-total-{uuid.uuid4().hex[:10]}"
        legacy = copy.deepcopy(stored)
        legacy["id"] = legacy_id
        legacy.pop("upload_material_total", None)
        store._write_unlocked(legacy_id, legacy)
        assert "upload_material_total" not in store.read(legacy_id)

        count_calls.clear()
        legacy_replay = post_same_image(legacy_id)
        assert legacy_replay.status_code == 200, legacy_replay.text
        legacy_body = legacy_replay.json()
        assert legacy_body["replayed"] is True
        assert legacy_body["batch_id"] == legacy_id
        assert legacy_body["uploaded_image_ids"] == [image_id]
        assert legacy_body["uploaded_count"] == 1
        assert legacy_body["total"] == 1
        assert count_calls == [project_id]
        assert original_count_filtered(postgres_materials) == 1
        assert MaterialRepository(project_path).count_filtered() == 0
        assert postgres_annotations.summary() == expected_initial
    finally:
        try:
            if project_id and postgres_schema_ready:
                _cleanup_postgres_project(project_id)
        finally:
            if project_id:
                deleted = client.delete(f"/api/projects/{project_id}")
                assert deleted.status_code in {200, 404}, deleted.text
