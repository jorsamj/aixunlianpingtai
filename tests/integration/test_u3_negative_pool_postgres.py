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

def _clean_project(project_id: str) -> None:
    with psycopg.connect(DSN) as connection:
        with connection.cursor() as cursor:
            for table in (
                "negative_pool_link", "negative_pool_algorithm_member", "negative_pool_member",
                "negative_pool_category", "annotation_transfer_evidence", "annotation_label_reference",
                "annotation", "material_label", "material_annotation_scope", "material", "store_revision",
            ):
                # Evidence tables are created lazily by their owner.
                cursor.execute("SELECT to_regclass(%s)", (f"w3_material_gt.{table}",))
                present = cursor.fetchone()
                if not present or present[0] is None:
                    continue
                cursor.execute(f"DELETE FROM w3_material_gt.{table} WHERE project_id=%s", (project_id,))
        connection.commit()


def test_postgres_restricted_identity_members_aliases_and_project_isolation(tmp_path):
    """Direct members, content aliases and liveness must match the SQLite owner."""
    project_id, foreign_id, empty_pool_id = (
        "u3-np-restricted", "u3-np-foreign", "u3-np-empty-pool")
    for name in (project_id, foreign_id, empty_pool_id):
        _clean_project(name)
    with psycopg.connect(DSN) as connection:
        ensure_schema(connection)
        connection.commit()
    try:
        digest = "a" * 64
        project = tmp_path / project_id
        project.mkdir(parents=True)
        materials = PostgresMaterialRepository(project, DSN)
        materials.upsert({"id": "member", "original_name": "member.jpg",
                          "object_key": "uploads/member.jpg", "content_sha256": digest})
        materials.upsert({"id": "alias", "original_name": "alias.jpg",
                          "object_key": "uploads/alias.jpg", "content_sha256": digest})
        materials.upsert({"id": "empty_digest", "original_name": "empty.jpg",
                          "object_key": "uploads/empty.jpg", "content_sha256": ""})
        materials.upsert({"id": "deleted_member", "original_name": "deleted.jpg",
                          "object_key": "uploads/deleted.jpg", "content_sha256": "b" * 64})
        foreign = PostgresMaterialRepository(tmp_path / foreign_id, DSN)
        foreign.upsert({"id": "foreign_alias", "original_name": "fa.jpg",
                        "object_key": "uploads/fa.jpg", "content_sha256": digest})
        foreign.upsert({"id": "foreign_member", "original_name": "fm.jpg",
                        "object_key": "uploads/fm.jpg", "content_sha256": "c" * 64})
        empty_project = PostgresMaterialRepository(tmp_path / empty_pool_id, DSN)
        empty_project.upsert({"id": "lonely", "original_name": "l.jpg",
                              "object_key": "uploads/l.jpg", "content_sha256": digest})

        pool = PostgresNegativePool(materials)
        pool.members(["member", "deleted_member"])
        # The member joins while it is live, then the material is marked deleted:
        # a genuinely deleted member must stop answering as live, while adding an
        # already-deleted material is refused by the provider (fail-closed).
        materials.upsert({"id": "deleted_member", "original_name": "deleted.jpg",
                          "object_key": "uploads/deleted.jpg", "content_sha256": "b" * 64,
                          "deleted": 1})
        PostgresNegativePool(foreign).members(["foreign_member"])
        PostgresNegativePool(empty_project)

        answer = pool.restricted_identity([
            "member", "alias", "empty_digest", "deleted_member", "unknown_material",
            "foreign_member", "foreign_alias",
        ])
        assert answer["member_ids"] == {"member"}
        assert answer["alias_ids"] == {"alias"}
        # A deleted member is not live: it is neither a member nor an alias source.
        assert "deleted_member" not in answer["member_ids"] | answer["alias_ids"]
        # An empty digest never links two materials and unknown ids never answer.
        assert "empty_digest" not in answer["member_ids"] | answer["alias_ids"]
        assert "unknown_material" not in answer["member_ids"] | answer["alias_ids"]
        # Another project's member and another project's same-digest material never leak.
        assert not ({"foreign_member", "foreign_alias"} & (answer["member_ids"] | answer["alias_ids"]))
        assert pool.restricted_identity([]) == {"member_ids": set(), "alias_ids": set()}
        assert PostgresNegativePool(empty_project).restricted_identity(["lonely"]) == {
            "member_ids": set(), "alias_ids": set()}
        # Membership reads honour the same liveness rule as the SQLite owner.
        assert pool.scoped_member_ids(["member", "deleted_member"], scope="project") == {"member"}
    finally:
        for name in (project_id, foreign_id, empty_pool_id):
            _clean_project(name)


def test_postgres_consume_many_and_fingerprint_match_the_row_oracle(tmp_path, monkeypatch):
    """The bounded reader must not change the confirmation fingerprint bytes."""
    import hashlib as _hashlib
    import json as _json
    from platform_core.annotation_postgres_repository import PostgresAnnotationRepository
    from platform_core.material_repository import MATERIAL_READ_CHUNK, write_material_store_admission
    from platform_core.training_label_tasks import training_background_selection_fingerprint

    project_id = "u3-np-fingerprint"
    _clean_project(project_id)
    with psycopg.connect(DSN) as connection:
        ensure_schema(connection)
        connection.commit()
    try:
        project = tmp_path / project_id
        project.mkdir(parents=True)
        write_material_store_admission(project, dsn=DSN, operator="u3", reason="fingerprint")
        monkeypatch.setenv("MATERIAL_STORE_PROVIDER", "postgresql")
        monkeypatch.setenv("MC_MATERIAL_POSTGRES_DSN", DSN)
        materials = PostgresMaterialRepository(project, DSN)
        ids = [f"fp-{index}" for index in range(6)]
        for index, image_id in enumerate(ids):
            materials.upsert({
                "id": image_id, "original_name": image_id + ".jpg",
                "object_key": "uploads/" + image_id + ".jpg",
                "content_sha256": _hashlib.sha256(image_id.encode()).hexdigest(),
            })
        annotations = PostgresAnnotationRepository(project, DSN, project_id=project_id)
        annotations.upsert_many([
            {"image_id": image_id,
             "annotation_state": "annotated" if index % 3 else "confirmed_empty",
             "annotation_scope": ["fire"] if index % 3 else [],
             "boxes": [] if not index % 3 else [
                 {"class_id": 0, "label": "fire", "x1": 10, "y1": 10, "x2": 60, "y2": 60}],
             "source_content_sha256": _hashlib.sha256(image_id.encode()).hexdigest()}
            for index, image_id in enumerate(ids)
        ])

        # Bounded reader: one connection, input order, missing ids absent.
        chunks = []
        materials.consume_many(ids[:2] + ["fp-missing"] + ids[2:], lambda chunk, by_id: chunks.append(
            (list(chunk), sorted(by_id))), chunk_size=2)
        assert [len(chunk) for chunk, _ in chunks] == [2, 2, 2, 1]
        assert [value for chunk, _ in chunks for value in chunk] == ids[:2] + ["fp-missing"] + ids[2:]
        assert "fp-missing" not in {key for _, keys in chunks for key in keys}
        assert all(len(chunk) <= MATERIAL_READ_CHUNK for chunk, _ in chunks)

        # Oracle: the pre-optimisation algorithm, on the same provider.
        selected = sorted(ids)
        fingerprint = _hashlib.sha256(b"training-background-selection-v2\n")
        for offset in range(0, len(selected), 500):
            chunk = selected[offset:offset + 500]
            by_id = {str(row.get("id") or ""): row for row in materials.get_many(chunk)}
            gt_by_id = annotations.get_many(chunk)
            for image_id in chunk:
                row = by_id.get(image_id) or {}
                gt = gt_by_id.get(image_id) or {}
                identity = (image_id, bool(row), row, gt.get("version"),
                            annotations.record_digest(gt))
                fingerprint.update(_json.dumps(
                    identity, ensure_ascii=False, sort_keys=True,
                    separators=(",", ":"), default=str).encode("utf-8"))
                fingerprint.update(b"\n")
        assert training_background_selection_fingerprint(project, selected) == fingerprint.hexdigest()
    finally:
        _clean_project(project_id)
