"""U3 negative-pool PostgreSQL owner contracts (isolated real PostgreSQL)."""
from __future__ import annotations

import importlib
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

from platform_core.material_postgres_repository import PostgresMaterialRepository  # noqa: E402
from platform_core.negative_pool import MemberOperationConflict  # noqa: E402
from platform_core.negative_pool_postgres import (  # noqa: E402
    NegativePoolPostgresUnsupported, PostgresNegativePool,
)
from platform_core.u3_shadow import ensure_schema  # noqa: E402

PROJECT_ID = "u3-negative-pool"


def _cleanup() -> None:
    with psycopg.connect(DSN) as connection:
        with connection.cursor() as cursor:
            for table in (
                "negative_pool_link", "negative_pool_algorithm_member", "negative_pool_member",
                "negative_pool_category", "material_label", "material", "store_revision",
            ):
                cursor.execute(f"DELETE FROM w3_material_gt.{table} WHERE project_id=%s", (PROJECT_ID,))
        connection.commit()


def test_postgres_negative_pool_categories_members_and_candidates(tmp_path):
    project = tmp_path / PROJECT_ID
    project.mkdir(parents=True)
    with psycopg.connect(DSN) as connection:
        ensure_schema(connection)
        connection.commit()
    _cleanup()
    try:
        materials = PostgresMaterialRepository(project, DSN)
        for material_id in ("n1", "n2", "n3"):
            materials.upsert({"id": material_id, "original_name": f"{material_id}.jpg",
                              "object_key": f"uploads/{material_id}.jpg"})
        pool = PostgresNegativePool(materials)

        category = pool.category(name="smoke")
        assert category["name"] == "smoke" and int(category["enabled"]) == 1
        second = pool.category(name="rain")
        assert {row["name"] for row in pool.categories()} == {"smoke", "rain"}

        revision_before = pool.revision()
        added = pool.members(["n1", "n2"], category_ids=[category["id"]], report_counts=True)
        assert added["affected"] == 2 and added["added"] == 2
        assert pool.revision() != revision_before
        assert pool.candidate_ids([category["id"]]) == ["n1", "n2"]

        algorithm_add = pool.members(["n1"], algorithm_id="alg-1", report_counts=True)
        assert algorithm_add["affected"] == 1
        assert pool.candidate_ids(algorithm_id="alg-1") == ["n1"]
        removed = pool.members(["n1"], action="remove", report_counts=True)
        assert removed["removed"] == 1
        assert removed["removed_algorithm_links"] == 1
        assert pool.candidate_ids(algorithm_id="alg-1") == []

        snapshot = pool.member_snapshot("n2")
        assert snapshot["member"] and snapshot["categories"] == [category["id"]]

        pool.members(["n2"], action="set", category_ids=[second["id"]], categories_only=True)
        assert pool.candidate_ids([second["id"]]) == ["n2"]

        revision = pool.revision()
        receipt = pool.members(
            ["n3"], category_ids=[category["id"]], expected_revision=revision, operation_id="op-1",
            operation_kind="negative_pool.members.v2",
        )
        assert receipt["operation_id"] == "op-1"
        assert receipt["previous_revision"] == revision
        again = pool.members(
            ["n3"], category_ids=[category["id"]], expected_revision=revision, operation_id="op-1",
            operation_kind="negative_pool.members.v2",
        )
        assert again == receipt
        assert pool.member_operation("op-1", algorithm_id="")["operation_id"] == "op-1"

        snapshot = pool.member_snapshot("n3")
        current_revision = pool.revision()
        restored = pool.restore_members({"n3": snapshot}, expected_revision=current_revision, operation_id="undo-1")
        assert restored["restored"] == 1

        intent = pool.set_positive_upload_intent(["n1"], ["fire"])
        assert intent["sample_type"] == "positive"
        assert materials.get("n1")["upload_intended_label_codes"] == ["fire"]

        page = pool.query(category_ids=[category["id"]], page_size=10)
        assert page["total"] >= 1
        assert page["items"][0]["negative_pool"]["categories"]
    finally:
        _cleanup()


def test_concurrent_member_operations_cannot_share_one_revision(tmp_path):
    project = tmp_path / PROJECT_ID
    project.mkdir(parents=True)
    with psycopg.connect(DSN) as connection:
        ensure_schema(connection)
        connection.commit()
    _cleanup()
    try:
        materials = PostgresMaterialRepository(project, DSN)
        for material_id in ("c1", "c2"):
            materials.upsert({"id": material_id, "original_name": f"{material_id}.jpg",
                              "object_key": f"uploads/{material_id}.jpg"})
        pool = PostgresNegativePool(materials)
        category = pool.category(name="concurrent")
        revision = pool.revision()

        results: list[str] = []

        def add(material_id: str) -> None:
            try:
                pool.members(
                    [material_id], category_ids=[category["id"]], expected_revision=revision,
                    operation_id=f"op-{material_id}", operation_kind="negative_pool.members.v2",
                )
                results.append("ok")
            except (MemberOperationConflict, ValueError):
                results.append("conflict")

        threads = [threading.Thread(target=add, args=(material_id,)) for material_id in ("c1", "c2")]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert sorted(results) == ["conflict", "ok"]
        assert pool.revision() == str(int(revision) + 1)
    finally:
        _cleanup()

def test_deleted_material_cannot_join_the_pool(tmp_path):
    project = tmp_path / PROJECT_ID
    project.mkdir(parents=True)
    with psycopg.connect(DSN) as connection:
        ensure_schema(connection)
        connection.commit()
    _cleanup()
    try:
        materials = PostgresMaterialRepository(project, DSN)
        materials.upsert({"id": "del1", "original_name": "d.jpg",
                          "object_key": "uploads/d.jpg", "deleted": True})
        pool = PostgresNegativePool(materials)
        category = pool.category(name="deleted")
        with pytest.raises(ValueError):
            pool.members(["del1"], category_ids=[category["id"]])
        assert pool.candidate_ids([category["id"]]) == []
    finally:
        _cleanup()
