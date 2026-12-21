"""Real PostgreSQL v53 annotation HTTP acceptance on GitHub-hosted CI."""
from __future__ import annotations

import io
import os
import socket
import uuid
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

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
    pytest.skip("psycopg 3 is required for the PostgreSQL HTTP contract", allow_module_level=True)

from fastapi.testclient import TestClient

import app as platform
from platform_core.annotation_postgres_repository import PostgresAnnotationRepository
from platform_core.annotation_repository import AnnotationRepository, open_annotation_repository
from platform_core.material_postgres_repository import PostgresMaterialRepository
from platform_core.material_repository import (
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
ADMISSION_OPERATOR = "github-hosted-v53-http-contract"
ADMISSION_REASON = "isolated real PostgreSQL v53 HTTP acceptance"
INTERNAL_FIELDS = ("_v53_annotation_authority", "_v53_annotation_revision")


def _bootstrap_initial_status():
    return {
        "status": "idle",
        "progress": 0,
        "stage": "尚未开始",
        "message": "",
        "started_at": "",
        "finished_at": "",
        "active_project_id": "",
        "error": "",
        "readiness_scope": "core",
        "maintenance_status": "not_started",
    }


def _wait_for_bootstrap(previous_thread, timeout=60):
    thread = platform._V53_BOOTSTRAP_THREAD
    assert thread is not None
    assert thread is not previous_thread
    thread.join(timeout)
    assert not thread.is_alive(), "background v53 bootstrap did not finish in time"
    assert platform._V53_BOOTSTRAP_STATUS.get("status") == "ready", platform._V53_BOOTSTRAP_STATUS
    return thread


def _assert_no_internal_fields(payload):
    for field in INTERNAL_FIELDS:
        assert field not in payload


def _assert_database_unavailable(response):
    assert response.status_code == 503, response.text
    assert response.json()["code"] == "BOOTSTRAP_DATABASE_UNAVAILABLE"
    assert response.headers.get("Cache-Control") == "no-store"
    assert "annotation_summary" not in response.json()


def _write_admission(project_path, dsn):
    return write_material_store_admission(
        project_path,
        dsn=dsn,
        operator=ADMISSION_OPERATOR,
        reason=ADMISSION_REASON,
    )


def _cleanup_postgres_project(project_id):
    with psycopg.connect(DSN) as connection:
        with connection.cursor() as cursor:
            for table in PG_TABLES:
                cursor.execute(
                    f"DELETE FROM w3_material_gt.{table} WHERE project_id=%s",
                    (project_id,),
                )
        connection.commit()


def _loopback_dsn_without_listener(port):
    parts = urlsplit(DSN)
    userinfo = parts.netloc.rsplit("@", 1)[0] if "@" in parts.netloc else ""
    host_port = f"127.0.0.1:{port}"
    netloc = f"{userinfo}@{host_port}" if userinfo else host_port
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


@pytest.fixture(scope="module")
def http_client():
    """TestClient without a lifespan context: no startup bootstrap thread races."""
    client = TestClient(platform.app, raise_server_exceptions=False)
    try:
        yield client
    finally:
        client.close()


def test_v53_annotation_http_real_postgres_roundtrip_and_connection_refusal_recovery(
    http_client, monkeypatch,
):
    assert Path(platform.DATA_DIR).resolve() == Path(os.environ["MC_TRAIN_DATA_DIR"]).resolve()
    assert platform.ALLOW_MULTIPLE_PROJECTS_FOR_TESTS is True
    monkeypatch.setattr(platform, "_V53_BOOTSTRAP_SNAPSHOT", {})
    monkeypatch.setattr(platform, "_V53_BOOTSTRAP_STATUS", _bootstrap_initial_status())
    monkeypatch.setattr(platform, "_V53_BOOTSTRAP_THREAD", None)
    client = http_client
    project_id = None
    rejecting_socket = None
    postgres_schema_ready = False
    try:
        created = client.post(
            "/api/projects",
            json={
                "name": f"v53-http-real-pg-{uuid.uuid4().hex[:8]}",
                "labels": [{"code": "fire", "display_name": "明火"}],
            },
        )
        assert created.status_code == 200, created.text
        project_id = created.json()["id"]
        project_path = Path(platform.project_dir(project_id)).resolve()
        project_app = Path(platform.DATA_DIR).resolve() / "projects"
        assert project_path.parent == project_app

        image_bytes = io.BytesIO()
        from PIL import Image

        Image.new("RGB", (16, 16), "white").save(image_bytes, format="JPEG")
        uploaded = client.post(
            f"/api/projects/{project_id}/images",
            files=[("files", ("v53-http-seed.jpg", image_bytes.getvalue(), "image/jpeg"))],
            data={"dataset_id": "default"},
        )
        assert uploaded.status_code == 200, uploaded.text

        sqlite_baseline_summary = AnnotationRepository(project_path).summary()
        sqlite_baseline_revision = AnnotationRepository(project_path).current_revision()
        assert sqlite_baseline_summary == {
            "unannotated": 1,
            "annotated": 0,
            "confirmed_empty": 0,
            "total": 1,
        }

        # 1. SQLite baseline through the real HTTP core snapshot path. The first
        # miss starts the original background bootstrap thread; wait for it.
        first_baseline = client.get(
            "/api/v53/bootstrap/snapshot",
            params={"core": True, "preferred_project_id": project_id},
        )
        assert first_baseline.status_code == 503
        assert first_baseline.json()["code"] == "BOOTSTRAP_PENDING"
        baseline_thread = _wait_for_bootstrap(None)
        baseline_response = client.get(
            "/api/v53/bootstrap/snapshot",
            params={"core": True, "preferred_project_id": project_id},
        )
        assert baseline_response.status_code == 200, baseline_response.text
        baseline = baseline_response.json()
        assert baseline_response.headers.get("X-Bootstrap-Cache") == "fresh"
        assert baseline["annotation_summary"] == sqlite_baseline_summary
        assert baseline["core_revisions"]["annotation"] == sqlite_baseline_revision
        _assert_no_internal_fields(baseline)

        # Switch only this test process to the existing PostgreSQL admission
        # factory and seed isolated PG material + two formal annotation rows.
        _write_admission(project_path, DSN)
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
        for image_id in ("v53-pg-annotated", "v53-pg-confirmed-empty"):
            postgres_materials.upsert({
                "id": image_id,
                "original_name": f"{image_id}.jpg",
            })
        box = {"label": "fire", "class_id": 0, "x1": 1, "y1": 1, "x2": 10, "y2": 10}
        postgres_annotations.upsert(
            "v53-pg-annotated",
            [box],
            annotation_state="annotated",
            annotation_scope=["fire"],
            expected_version=0,
        )
        postgres_annotations.upsert(
            "v53-pg-confirmed-empty",
            [],
            annotation_state="confirmed_empty",
            annotation_scope=["fire"],
            expected_version=0,
        )
        expected_pg_initial = {
            "unannotated": 0,
            "annotated": 1,
            "confirmed_empty": 1,
            "total": 2,
        }
        assert postgres_annotations.summary() == expected_pg_initial
        pg_initial_revision = postgres_annotations.current_revision()
        assert expected_pg_initial != sqlite_baseline_summary

        # 2. Core cache miss must build through the existing background flow and
        # return the real PG summary/revision, never the old SQLite summary.
        pg_core_pending = client.get(
            "/api/v53/bootstrap/snapshot",
            params={"core": True, "preferred_project_id": project_id},
        )
        assert pg_core_pending.status_code == 503
        assert pg_core_pending.json()["code"] == "BOOTSTRAP_PENDING"
        assert "annotation_summary" not in pg_core_pending.json()
        _wait_for_bootstrap(baseline_thread)
        pg_core_response = client.get(
            "/api/v53/bootstrap/snapshot",
            params={"core": True, "preferred_project_id": project_id},
        )
        assert pg_core_response.status_code == 200, pg_core_response.text
        pg_core = pg_core_response.json()
        assert pg_core["annotation_summary"] == expected_pg_initial
        assert pg_core["annotation_summary"] != sqlite_baseline_summary
        assert pg_core["core_revisions"]["annotation"] == pg_initial_revision
        _assert_no_internal_fields(pg_core)

        # 3. Full snapshot refresh, hot-cache hit, then a real PG annotation
        # update that must invalidate the cached summary and expose new counts.
        pg_full_response = client.get(
            "/api/v53/bootstrap/snapshot",
            params={"core": False, "refresh": True, "preferred_project_id": project_id},
        )
        assert pg_full_response.status_code == 200, pg_full_response.text
        pg_full = pg_full_response.json()
        assert pg_full["annotation_summary"] == expected_pg_initial
        project_row = next(row for row in pg_full["projects"] if row.get("id") == project_id)
        assert project_row["bootstrap_counts"]["images"] == 2
        _assert_no_internal_fields(pg_full)
        cached_full = platform._V53_BOOTSTRAP_SNAPSHOT
        assert cached_full["_v53_annotation_revision"] == pg_initial_revision

        original_build_snapshot = platform._v53_build_snapshot

        def forbid_rebuild(*args, **kwargs):
            raise AssertionError("valid full snapshot cache unexpectedly rebuilt")

        monkeypatch.setattr(platform, "_v53_build_snapshot", forbid_rebuild)
        try:
            cache_hit = client.get(
                "/api/v53/bootstrap/snapshot",
                params={"core": False, "preferred_project_id": project_id},
            )
        finally:
            monkeypatch.setattr(platform, "_v53_build_snapshot", original_build_snapshot)
        assert cache_hit.status_code == 200, cache_hit.text
        assert cache_hit.json()["annotation_summary"] == expected_pg_initial
        assert platform._V53_BOOTSTRAP_SNAPSHOT is cached_full

        current_version = postgres_annotations.get("v53-pg-confirmed-empty")["version"]
        updated = postgres_annotations.upsert(
            "v53-pg-confirmed-empty",
            [box],
            annotation_state="annotated",
            annotation_scope=["fire"],
            expected_version=current_version,
        )
        assert updated["version"] == current_version + 1
        expected_pg_after = {
            "unannotated": 0,
            "annotated": 2,
            "confirmed_empty": 0,
            "total": 2,
        }
        assert postgres_annotations.summary() == expected_pg_after
        pg_after_revision = postgres_annotations.current_revision()
        assert pg_after_revision > pg_initial_revision
        after_update = client.get(
            "/api/v53/bootstrap/snapshot",
            params={"core": False, "preferred_project_id": project_id},
        )
        assert after_update.status_code == 200, after_update.text
        after_body = after_update.json()
        assert after_body["annotation_summary"] == expected_pg_after
        assert after_body["annotation_summary"] != expected_pg_initial
        assert platform._V53_BOOTSTRAP_SNAPSHOT["annotation_summary"] == expected_pg_after
        assert platform._V53_BOOTSTRAP_SNAPSHOT["_v53_annotation_revision"] == pg_after_revision
        _assert_no_internal_fields(after_body)

        # 4. 真实驱动连接拒绝：keep a valid PG cache, replace this project's
        # DSN/admission with a bound-but-not-listening local port, let real
        # psycopg fail, then restore the original test DSN/admission.
        valid_cached = platform._V53_BOOTSTRAP_SNAPSHOT
        valid_summary = dict(valid_cached["annotation_summary"])
        valid_revision = valid_cached["_v53_annotation_revision"]
        rejecting_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        rejecting_socket.bind(("127.0.0.1", 0))
        rejecting_port = rejecting_socket.getsockname()[1]
        refused_dsn = _loopback_dsn_without_listener(rejecting_port)
        _write_admission(project_path, refused_dsn)
        monkeypatch.setenv("MC_MATERIAL_POSTGRES_DSN", refused_dsn)
        with pytest.raises(psycopg.OperationalError):
            psycopg.connect(refused_dsn, connect_timeout=3)

        hot_failure = client.get(
            "/api/v53/bootstrap/snapshot",
            params={"core": False, "preferred_project_id": project_id},
        )
        _assert_database_unavailable(hot_failure)
        assert platform._V53_BOOTSTRAP_SNAPSHOT is valid_cached
        assert platform._V53_BOOTSTRAP_SNAPSHOT["annotation_summary"] == valid_summary
        assert platform._V53_BOOTSTRAP_SNAPSHOT["_v53_annotation_revision"] == valid_revision

        refresh_failure = client.get(
            "/api/v53/bootstrap/snapshot",
            params={"core": False, "refresh": True, "preferred_project_id": project_id},
        )
        _assert_database_unavailable(refresh_failure)
        assert platform._V53_BOOTSTRAP_SNAPSHOT is valid_cached
        assert platform._V53_BOOTSTRAP_SNAPSHOT["annotation_summary"] == valid_summary
        assert platform._V53_BOOTSTRAP_SNAPSHOT["_v53_annotation_revision"] == valid_revision

        _write_admission(project_path, DSN)
        monkeypatch.setenv("MC_MATERIAL_POSTGRES_DSN", DSN)
        rejecting_socket.close()
        rejecting_socket = None
        recovered = client.get(
            "/api/v53/bootstrap/snapshot",
            params={"core": False, "preferred_project_id": project_id},
        )
        assert recovered.status_code == 200, recovered.text
        assert recovered.json()["annotation_summary"] == expected_pg_after
        assert recovered.json()["annotation_summary"] == postgres_annotations.summary()
        assert platform._V53_BOOTSTRAP_SNAPSHOT is valid_cached
        assert platform._V53_BOOTSTRAP_SNAPSHOT["annotation_summary"] == expected_pg_after
        _assert_no_internal_fields(recovered.json())
    finally:
        if rejecting_socket is not None:
            rejecting_socket.close()
        thread = platform._V53_BOOTSTRAP_THREAD
        if thread is not None and thread.is_alive():
            thread.join(30)
        try:
            if project_id and postgres_schema_ready:
                _cleanup_postgres_project(project_id)
        finally:
            if project_id:
                deleted = client.delete(f"/api/projects/{project_id}")
                assert deleted.status_code in {200, 404}, deleted.text
