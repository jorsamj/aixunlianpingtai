"""Public negative-pool contract: project-wide membership, no current target GT.

These tests exercise the formal owners directly (MaterialRepository,
AnnotationRepository, NegativePool) because the product rule is an owner rule,
not a UI rule. They also prove the legacy per-algorithm association is only
provenance: it never excludes a public candidate and never blocks removal.
"""
from __future__ import annotations

import json
import sqlite3

import pytest

from platform_core.annotation_repository import AnnotationRepository
from platform_core.material_repository import MaterialRepository
from platform_core.negative_pool import NegativePool, NegativePoolAnnotationConflict


def _material(index: int) -> dict:
    return {
        "id": f"m{index:04d}", "filename": f"m{index:04d}.png",
        "storage_source_id": "default_local", "storage_type": "local",
        "object_key": f"uploads/m{index:04d}.png",
        "content_sha256": f"{index + 100:064x}"[-64:], "size_bytes": 800 + index,
        "processing_status": "processed", "created_at": f"2026-10-0{index + 1}T00:00:00+00:00",
    }


def _fixture(tmp_path):
    repository = MaterialRepository(tmp_path)
    repository.upsert_many([_material(index) for index in range(4)])
    annotations = AnnotationRepository(tmp_path)
    annotations.upsert_many([
        {"image_id": "m0000", "annotation_state": "annotated",
         "annotation_scope": ["smoke", "person"],
         "boxes": [{"id": "b0", "label": "smoke", "x1": 1, "y1": 2, "x2": 8, "y2": 9}]},
        {"image_id": "m0001", "annotation_state": "annotated",
         "annotation_scope": ["smoke", "person"],
         "boxes": [{"id": "b1", "label": "person", "x1": 1, "y1": 2, "x2": 8, "y2": 9}]},
    ])
    return repository, annotations, NegativePool(repository)


def test_public_pool_add_needs_confirmation_then_clears_only_current_gt(tmp_path):
    repository, annotations, pool = _fixture(tmp_path)
    before = annotations.get("m0000")

    with pytest.raises(NegativePoolAnnotationConflict) as raised:
        pool.members(["m0000"])
    assert raised.value.material_ids == ["m0000"]
    assert annotations.get("m0000") == before

    # Legal: an unannotated public member and no category at all.
    assert pool.members(["m0003"], report_counts=True) == {
        "affected": 1, "added": 1, "already_present": 0}

    transferred = pool.members(["m0000"], clear_annotations=True, report_counts=True)
    assert transferred["affected"] == 1
    assert transferred["cleared_annotations"] == 1
    assert transferred["annotation_transfer"][0]["version"] == before["version"]
    assert transferred["annotation_transfer"][0]["boxes"] == 1

    cleared = annotations.get("m0000")
    assert cleared["boxes"] == []
    assert cleared["annotation_state"] == "confirmed_empty"
    assert cleared["annotation_scope"] == []
    assert cleared["version"] == before["version"] + 1

    # The exact prior formal GT is append-only evidence, not silently destroyed.
    with sqlite3.connect(annotations.path) as db:
        evidence = db.execute(
            "SELECT prior_version,prior_digest,prior_annotation_json FROM annotation_transfer_evidence "
            "WHERE image_id='m0000'").fetchall()
    assert len(evidence) == 1
    assert evidence[0][0] == before["version"]
    assert evidence[0][1] == before["content_digest"]
    prior = json.loads(evidence[0][2])
    assert prior["boxes"][0]["label"] == "smoke"
    assert prior["annotation_state"] == "annotated"

    # The derived material projection no longer advertises target labels.
    material = repository.get("m0000")
    assert material["labels"] == []
    assert material["box_count"] == 0
    assert material["annotation_state"] == "confirmed_empty"

    # Replaying the same transfer is a no-op, not a second annotation revision.
    replay = pool.members(["m0000"], clear_annotations=True, report_counts=True)
    assert replay["affected"] == 1 and "cleared_annotations" not in replay
    assert annotations.get("m0000")["version"] == cleared["version"]


def test_confirmed_empty_member_is_not_asked_to_clear_again(tmp_path):
    _, annotations, pool = _fixture(tmp_path)
    annotations.upsert_many([{
        "image_id": "m0001", "annotation_state": "confirmed_empty",
        "annotation_scope": [], "boxes": [],
    }])
    result = pool.members(["m0001"], report_counts=True)
    assert result == {"affected": 1, "added": 1, "already_present": 0}


def test_legacy_algorithm_links_do_not_exclude_or_block_public_management(tmp_path):
    repository, annotations, pool = _fixture(tmp_path)
    pool.members(["m0001"], algorithm_id="historical")
    assert pool.scoped_member_ids(["m0001"], scope="algorithm", algorithm_id="historical") == {"m0001"}
    # The public scope includes a material an old algorithm association once
    # pointed at; no algorithm filtering exists in the public pool.
    assert pool.scoped_member_ids(["m0001"], scope="project") == {"m0001"}

    # Removal is a project-owner action: the legacy association is dropped with
    # the membership, while the material, its GT and its bytes stay untouched.
    removed = pool.members(["m0001"], action="remove", report_counts=True)
    assert removed == {"affected": 1, "removed": 1, "already_absent": 0,
                       "removed_algorithm_links": 1}
    assert repository.get("m0001") is not None
    assert annotations.get("m0001")["boxes"]
    assert pool.member_snapshot("m0001") == {"member": None, "categories": [], "algorithms": []}

    # Repeating removal reports already_absent instead of inventing a deletion.
    assert pool.members(["m0001"], action="remove", report_counts=True) == {
        "affected": 1, "removed": 0, "already_absent": 1}


def test_category_filter_is_or_semantics_without_duplicate_counts_and_uncategorized(tmp_path):
    repository, annotations, pool = _fixture(tmp_path)
    annotations.upsert_many([
        {"image_id": "m0002", "annotation_state": "unannotated", "annotation_scope": [], "boxes": []},
        {"image_id": "m0003", "annotation_state": "unannotated", "annotation_scope": [], "boxes": []},
    ])
    first = pool.category(name="蒸汽")["id"]
    second = pool.category(name="反光")["id"]
    pool.members(["m0000", "m0001"], category_ids=[first], clear_annotations=True)
    pool.members(["m0000"], category_ids=[second])
    pool.members(["m0002", "m0003"])

    both = pool.query(category_ids=[first, second])
    assert both["total"] == 2
    assert {row["id"] for row in both["items"]} == {"m0000", "m0001"}
    assert both["items"][0]["negative_pool"]["categories"]

    uncategorized = pool.query(uncategorized=True)
    assert {row["id"] for row in uncategorized["items"]} == {"m0002", "m0003"}

    # Category changes never write GT or a detection class.
    assert annotations.get("m0000")["boxes"] == []
    assert repository.get("m0000")["labels"] == []



def test_large_unannotated_batch_add_stays_bounded_and_transfer_needs_chunks(tmp_path):
    repository = MaterialRepository(tmp_path)
    repository.upsert_many([_material(index) for index in range(520)])
    pool = NegativePool(repository)
    assert pool.members([f"m{index:04d}" for index in range(520)]) == {"affected": 520}
    assert pool.query(page_size=1)["total"] == 520
    # Explicit clearing remains a bounded 200-image confirmation; clients keep
    # chunking and never ask one request to rewrite thousands of GT records.
    with pytest.raises(ValueError, match="at most 200"):
        pool.members([f"m{index:04d}" for index in range(201)], clear_annotations=True)
