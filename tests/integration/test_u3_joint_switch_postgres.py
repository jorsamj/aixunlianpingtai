"""Joint U3 migration → admission → business read/write → rollback (isolated PG)."""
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

from platform_core.annotation_postgres_repository import PostgresAnnotationRepository  # noqa: E402
from platform_core.annotation_repository import AnnotationRepository  # noqa: E402
from platform_core.algorithm_cutover import admit_cutover as admit_u1, cutover_status as u1_status  # noqa: E402
from platform_core.algorithm_sql_store import AlgorithmSqlStore  # noqa: E402
from platform_core.authority_cutover import (  # noqa: E402
    apply_u1_u2_admission, apply_u3_admission, revoke_u3_admission,
)
from platform_core.storage.source_repository import StorageSourceRepository  # noqa: E402
from platform_core.storage_source_cutover import (  # noqa: E402
    admit_cutover as admit_u2, cutover_status as u2_status,
)
from platform_core.legacy_migration_center import migrate, project_pg_authority  # noqa: E402
from platform_core.material_postgres_repository import PostgresMaterialRepository  # noqa: E402
from platform_core.material_repository import (  # noqa: E402
    MaterialRepository, material_store_admission, open_material_repository,
)
from platform_core.u3_shadow import ensure_schema  # noqa: E402

PROJECT_ID = "joint-p1"


def _cleanup() -> None:
    with psycopg.connect(DSN) as connection:
        with connection.cursor() as cursor:
            for table in ("annotation_label_reference", "annotation", "material_label",
                          "material_annotation_scope", "material", "store_revision"):
                cursor.execute(f"DELETE FROM w3_material_gt.{table} WHERE project_id=%s", (PROJECT_ID,))
        connection.commit()


def _revisions() -> dict[str, int]:
    with psycopg.connect(DSN) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT store, revision FROM w3_material_gt.store_revision WHERE project_id=%s",
                (PROJECT_ID,),
            )
            return {str(row[0]): int(row[1] or 0) for row in cursor.fetchall()}


def test_joint_migration_admission_business_and_rollback(tmp_path, monkeypatch):
    data = tmp_path / "data"
    project = data / "projects" / PROJECT_ID
    project.mkdir(parents=True)
    (project / "meta.json").write_text(json.dumps({
        "id": PROJECT_ID, "name": PROJECT_ID,
        "labels": [{"code": "fire", "class_id": 0, "status": "active"}],
    }), encoding="utf-8")

    sqlite_materials = MaterialRepository(project)
    sqlite_materials.upsert_many([
        {"id": "m1", "original_name": "a.jpg", "object_key": "uploads/a.jpg",
         "processing_status": "processed", "dataset_id": "d1", "split": "train"},
        {"id": "m2", "original_name": "b.jpg", "object_key": "uploads/b.jpg",
         "processing_status": "processed", "dataset_id": "d1", "split": "val"},
    ])
    from platform_core.negative_pool import open_negative_pool

    open_negative_pool(sqlite_materials).category(name="seed")
    sqlite_annotations = AnnotationRepository(project)
    box = [{"label": "fire", "class_id": 0, "x1": 1, "y1": 1, "x2": 5, "y2": 5}]
    sqlite_annotations.upsert("m1", box, annotation_state="annotated", annotation_scope=["fire"], expected_version=0)

    store = AlgorithmSqlStore(project / "algorithms.json")
    store.ensure_ready()
    store.create_algorithm({"id": "a1", "name": "A1", "algorithm_type": "yolo_ultralytics"})
    store.attach_version("a1", {"id": "v1", "version_name": "v1"})
    storage_path = data / "storage" / "storage_sources.sqlite3"
    storage_path.parent.mkdir(parents=True, exist_ok=True)
    StorageSourceRepository(storage_path).create({
        "id": "migration-local", "name": "迁移本地", "type": "local",
        "config": {"root": str(tmp_path / "objects")}, "is_default": True,
    })

    with psycopg.connect(DSN) as connection:
        ensure_schema(connection)
        connection.commit()
    _cleanup()
    try:
        report = migrate(data, dsn=DSN, task_id="joint-1", project_ids=[PROJECT_ID])
        assert int(report.get("completed") or 0) >= 1, report
        assert not report.get("failed"), report
        assert report["acceptance"]["u1_verified"] == 1, report["acceptance"]
        assert report["acceptance"]["storage_verified"] is True, report["acceptance"]
        assert project_pg_authority(project) is False

        with psycopg.connect(DSN) as connection:
            joint = apply_u1_u2_admission(
                data, [PROJECT_ID], dsn=DSN, operator="ops", reason="joint",
                acknowledge=True, preflight_report={"ready": True},
                admit_u1=lambda conn, db_path, project_id, **kwargs: admit_u1(
                    conn, db_path=db_path, project_id=project_id,
                    expected_generation=0, **kwargs,
                ),
                admit_u2=admit_u2,
                connection_factory=psycopg.connect,
            )
            assert not joint["failures"], joint["failures"]
            assert {step["stage"] for step in joint["applied"]} == {"U1", "U2"}, joint
            assert u1_status(connection, PROJECT_ID)["authoritative_provider"] == "postgresql"
            storage_state = u2_status(storage_path)
            assert storage_state.get("admission_record"), storage_state
        failed = apply_u1_u2_admission(
            data, [PROJECT_ID], dsn=DSN, operator="ops", reason="joint",
            acknowledge=True, preflight_report={"ready": True},
            admit_u1=lambda *args, **kwargs: pytest.fail("U1 must not run after U2 failure"),
            admit_u2=lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("U2 failed")),
            connection_factory=psycopg.connect,
        )
        assert failed["failures"] and failed["failures"][0]["stage"] == "U2", failed
        assert not any(step["stage"] == "U1" for step in failed["applied"]), failed

        with pytest.raises(ValueError, match="BUSINESS_CAPABILITY_NOT_READY"):
            apply_u3_admission(
                data, [PROJECT_ID], dsn=DSN, operator="ops", reason="joint",
                acknowledge=True, preflight_report={"ready": True},
                business_report={"ready": False, "checks": {"picker_authority": {"ok": False}}},
            )
        assert material_store_admission(project) is None

        before = _revisions()
        apply_u3_admission(
            data, [PROJECT_ID], dsn=DSN, operator="ops", reason="joint",
            acknowledge=True, preflight_report={"ready": True},
            business_report={"ready": True, "checks": {}}, revisions={PROJECT_ID: before},
        )
        assert material_store_admission(project)["provider"] == "postgresql"
        monkeypatch.setenv("MATERIAL_STORE_PROVIDER", "postgresql")
        monkeypatch.setenv("MC_MATERIAL_POSTGRES_DSN", DSN)
        admitted = open_material_repository(project)
        assert isinstance(admitted, PostgresMaterialRepository)
        assert {row["id"] for row in admitted.read().rows} == {"m1", "m2"}
        annotations = PostgresAnnotationRepository(project, DSN)
        assert annotations.get("m1")["boxes"][0]["label"] == "fire"

        # A clean rollback with no new PostgreSQL writes is allowed.
        monkeypatch.delenv("MATERIAL_STORE_PROVIDER", raising=False)
        monkeypatch.delenv("MC_MATERIAL_POSTGRES_DSN", raising=False)
        clean = revoke_u3_admission(
            data, [PROJECT_ID], acknowledge=True, reason="rollback",
            current_revisions={PROJECT_ID: before}, dsn=DSN,
        )
        assert clean["revoked"] == [PROJECT_ID]
        assert material_store_admission(project) is None
        rolled_back = open_material_repository(project)
        assert isinstance(rolled_back, MaterialRepository)
        assert {row["id"] for row in rolled_back.read().rows} == {"m1", "m2"}

        # Re-admit, then write new PostgreSQL data.
        apply_u3_admission(
            data, [PROJECT_ID], dsn=DSN, operator="ops", reason="joint-again",
            acknowledge=True, preflight_report={"ready": True},
            business_report={"ready": True, "checks": {}}, revisions={PROJECT_ID: before},
        )
        monkeypatch.setenv("MATERIAL_STORE_PROVIDER", "postgresql")
        monkeypatch.setenv("MC_MATERIAL_POSTGRES_DSN", DSN)
        admitted = open_material_repository(project)
        assert isinstance(admitted, PostgresMaterialRepository)
        annotations = PostgresAnnotationRepository(project, DSN)
        admitted.upsert({"id": "m3", "original_name": "c.jpg", "object_key": "uploads/c.jpg",
                         "processing_status": "processed"})
        annotations.upsert("m3", [], annotation_state="confirmed_empty",
                           annotation_scope=["fire"], expected_version=0, project_material=True)
        after = _revisions()

        with pytest.raises(ValueError, match="WOULD_LOSE_PG_WRITES"):
            revoke_u3_admission(
                data, [PROJECT_ID], acknowledge=True, reason="rollback",
                current_revisions={PROJECT_ID: after}, dsn=DSN,
            )
        with pytest.raises(ValueError, match="LOSS_NOT_PERMITTED"):
            revoke_u3_admission(
                data, [PROJECT_ID], acknowledge=True, reason="rollback",
                current_revisions={PROJECT_ID: after}, acknowledge_newer_pg_writes=True,
            )
        assert material_store_admission(project)["provider"] == "postgresql"
        still_pg = open_material_repository(project)
        assert "m3" in {row["id"] for row in still_pg.read().rows}
        assert annotations.get("m3")["annotation_state"] == "confirmed_empty"
    finally:
        _cleanup()
