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
from fastapi import FastAPI
from fastapi.testclient import TestClient

from platform_core.annotation_repository import AnnotationRepository
from platform_core.algorithm_repository import open_algorithm_repository
from platform_core.material_repository import MaterialRepository
from platform_core.negative_pool import NegativePool, NegativePoolAnnotationConflict
from platform_core.negative_pool_api import create_negative_pool_router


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

def test_category_operation_receipt_is_atomic_and_actor_project_scoped(tmp_path):
    repositories = {project: MaterialRepository(tmp_path / project) for project in ("first", "second")}
    app = FastAPI()
    app.include_router(create_negative_pool_router(
        repositories.__getitem__, lambda project: repositories[project], lambda _project, row: row,
        category_actor=lambda request, _project: request.headers["x-test-actor"],
    ))
    base = "/api/v61/projects/first/negative-pool"
    other = "/api/v61/projects/second/negative-pool"
    owner = {"x-test-actor": '["local","owner"]'}
    packet = {"name": "可查证分类", "operation_id": "category-create-1", "expected_revision": "0"}
    with TestClient(app) as client:
        created = client.post(base + "/categories", json=packet, headers=owner)
        assert created.status_code == 200, created.text
        receipt = created.json()
        lookup = "/category-operations/category-create-1"
        assert client.get(base + lookup, headers=owner).json() == receipt
        assert client.post(base + "/categories", json=packet, headers=owner).json() == receipt
        assert client.post(base + "/categories", json={**packet, "name": "改变意图"}, headers=owner).status_code == 409
        assert client.get(other + lookup, headers=owner).status_code == 404
        assert client.get(base + lookup, headers={"x-test-actor": '["changlian","owner"]'}).status_code == 404
        assert client.get(base + lookup, headers={"x-test-actor": '["local","other"]'}).status_code == 404
        assert client.get(base + "/operations/category-create-1?operation_kind=negative_pool.members.v2").status_code == 404
        assert receipt["previous_revision"] == "0"
        assert receipt["negative_pool_revision"] == "1"
        assert "category_actor" not in receipt
        stale = client.post(base + "/categories", json={**packet, "operation_id": "stale"}, headers=owner)
        assert stale.status_code == 409
        assert stale.json()["code"] == "CATEGORY_REVISION_CHANGED"
        assert client.get(base + "/category-operations/stale", headers=owner).status_code == 404
        assert client.get(base + "/categories").json()["category_revision"] == "1"


def test_two_category_submissions_with_the_same_revision_have_one_receipt(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    repository = MaterialRepository(tmp_path)
    app = FastAPI()
    app.include_router(create_negative_pool_router(
        lambda _project: repository, lambda _project: repository, lambda _project, row: row,
        category_actor=lambda request, _project: request.headers["x-test-actor"],
    ))
    base = "/api/v61/projects/current/negative-pool"
    barrier = Barrier(2)

    def create(number):
        identity = {"x-test-actor": f'["local","owner-{number}"]'}
        packet = {"name": f"作业类别 {number}", "operation_id": f"category-{number}", "expected_revision": "0"}
        with TestClient(app) as client:
            barrier.wait(timeout=5)
            response = client.post(base + "/categories", json=packet, headers=identity)
            return number, identity, packet, response

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = sorted(executor.map(create, (1, 2)), key=lambda result: result[-1].status_code)
    assert [response.status_code for _, _, _, response in results] == [200, 409]
    with TestClient(app) as client:
        winner, owner, packet, accepted = results[0]
        loser, other, _, refused = results[1]
        assert refused.json()["code"] == "CATEGORY_REVISION_CHANGED"
        assert client.get(f"{base}/category-operations/category-{winner}", headers=owner).json() == accepted.json()
        assert client.get(f"{base}/category-operations/category-{winner}", headers=other).status_code == 404
        assert client.get(f"{base}/category-operations/category-{loser}", headers=other).status_code == 404
        assert client.post(base + "/categories", json=packet, headers=owner).json() == accepted.json()
        categories = client.get(base + "/categories").json()
        assert len(categories["items"]) == 1
        assert categories["category_revision"] == "1"


def test_public_member_write_readback_is_identity_and_revision_bound(tmp_path):
    repository, _, pool = _fixture(tmp_path)
    category = pool.category(name="背景")
    app = FastAPI()
    app.include_router(create_negative_pool_router(
        lambda _project: repository, lambda _project: {}, lambda _project, row: row,
    ))
    url = "/api/v61/projects/example/negative-pool/members"
    with TestClient(app) as client:
        prior = pool.revision()
        for action, categories, expected in (
            ("add", [category["id"]], True),
            ("set", [], True),
            ("remove", [], False),
        ):
            packet = {
                "image_ids": ["m0002", "m0003"], "action": action,
                "category_ids": categories, "expected_revision": prior,
                "categories_only": action == "set", "operation_id": f"scope-check-{action}",
                "operation_kind": "negative_pool.members.v2",
            }
            written = client.post(url, json=packet)
            assert written.status_code == 200, written.text
            revision = written.json()["negative_pool_revision"]
            assert client.post(url, json=packet).json() == written.json()
            actual = client.post(url + "/readback", json={
                "image_ids": packet["image_ids"], "expected_revision": revision,
            })
            assert actual.json() == {
                "project_id": "example", "negative_pool_revision": revision,
                "items": [{"image_id": image_id, "is_member": expected, "category_ids": categories}
                          for image_id in packet["image_ids"]],
            }
            assert client.post(url + "/readback", json={
                "image_ids": packet["image_ids"], "expected_revision": prior,
            }).status_code == 409
            prior = revision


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

    versions = pool.annotation_conflicts(["m0000"])["annotation_versions"]
    transferred = pool.members(["m0000"], clear_annotations=True,
                               annotation_versions=versions, report_counts=True)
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
    # The new audit table is part of the formal annotation evidence structure
    # (export/import sees it), not an invisible side table.
    assert "annotation_transfer_evidence" in annotations.evidence_structure()["tables"]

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
    # Legacy algorithm ingress cannot bypass the public no-GT contract.
    with pytest.raises(NegativePoolAnnotationConflict):
        pool.members(["m0001"], algorithm_id="historical")
    assert annotations.get("m0001")["boxes"]
    pool.members(["m0002"], algorithm_id="historical")
    assert pool.scoped_member_ids(["m0002"], scope="algorithm", algorithm_id="historical") == {"m0002"}
    # The public scope includes a material an old algorithm association once
    # pointed at; no algorithm filtering exists in the public pool.
    assert pool.scoped_member_ids(["m0002"], scope="project") == {"m0002"}

    # Removal is a project-owner action: the legacy association is dropped with
    # the membership, while the material, its GT and its bytes stay untouched.
    removed = pool.members(["m0002"], action="remove", report_counts=True)
    assert removed == {"affected": 1, "removed": 1, "already_absent": 0,
                       "removed_algorithm_links": 1}
    assert repository.get("m0002") is not None
    assert annotations.get("m0002")["boxes"] == []
    assert pool.member_snapshot("m0002") == {"member": None, "categories": [], "algorithms": []}

    # Repeating removal reports already_absent instead of inventing a deletion.
    assert pool.members(["m0002"], action="remove", report_counts=True) == {
        "affected": 1, "removed": 0, "already_absent": 1}


def test_algorithm_membership_scope_is_opt_in_and_applies_before_pagination(tmp_path):
    repository, _, pool = _fixture(tmp_path)
    algorithms = open_algorithm_repository(repository.project_path / "algorithms.json")
    for algorithm_id in ("linked", "empty"):
        algorithms.create_algorithm({"id": algorithm_id, "name": algorithm_id})
    pool.members(["m0002"], algorithm_id="linked")
    pool.members(["m0003"])
    app = FastAPI()
    app.include_router(create_negative_pool_router(
        lambda _project: repository, lambda _project: {}, lambda _project, row: row,
    ))
    url = "/api/v61/projects/example/negative-pool"
    with TestClient(app) as client:
        public = client.get(url, params={"algorithm_id": "linked", "page_size": 1}).json()
        assert public["scope_kind"] == "project"
        assert public["total"] == 2
        scoped = client.get(url, params={
            "membership_scope": "algorithm", "algorithm_id": "linked", "page_size": 1,
        }).json()
        assert scoped["scope_kind"] == "algorithm"
        assert scoped["total"] == 1
        assert [row["id"] for row in scoped["items"]] == ["m0002"]
        assert client.get(url, params={
            "membership_scope": "algorithm", "algorithm_id": "empty",
        }).json()["total"] == 0
        assert client.get(url, params={"membership_scope": "algorithm"}).status_code == 400


def test_category_filter_is_or_semantics_without_duplicate_counts_and_uncategorized(tmp_path):
    repository, annotations, pool = _fixture(tmp_path)
    annotations.upsert_many([
        {"image_id": "m0002", "annotation_state": "unannotated", "annotation_scope": [], "boxes": []},
        {"image_id": "m0003", "annotation_state": "unannotated", "annotation_scope": [], "boxes": []},
    ])
    first = pool.category(name="蒸汽")["id"]
    second = pool.category(name="反光")["id"]
    versions = pool.annotation_conflicts(["m0000", "m0001"])["annotation_versions"]
    pool.members(["m0000", "m0001"], category_ids=[first],
                 clear_annotations=True, annotation_versions=versions)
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


def test_transfer_is_bound_to_reviewed_versions_and_never_clears_newer_gt(tmp_path):
    _, annotations, pool = _fixture(tmp_path)
    assert annotations.get("m0000")["boxes"]
    versions = pool.annotation_conflicts(["m0000"])["annotation_versions"]
    assert versions["m0000"] == annotations.get("m0000")["version"]
    with pytest.raises(NegativePoolAnnotationConflict) as required:
        pool.members(["m0000"], clear_annotations=True, report_counts=True)
    assert required.value.code == "NEGATIVE_POOL_ANNOTATION_VERSION_REQUIRED"

    # A user saves a newer formal GT after the confirmation was prepared.
    annotations.upsert("m0000", [{"id": "new", "label": "fire", "x1": 2, "y1": 2, "x2": 9, "y2": 9}],
                       annotation_state="annotated", annotation_scope=["fire"])
    with pytest.raises(NegativePoolAnnotationConflict) as changed:
        pool.members(["m0000"], clear_annotations=True,
                     annotation_versions=versions, report_counts=True)
    assert changed.value.code == "NEGATIVE_POOL_ANNOTATION_VERSION_CHANGED"
    assert [box["label"] for box in annotations.get("m0000")["boxes"]] == ["fire"]

    fresh = pool.annotation_conflicts(["m0000"])["annotation_versions"]
    pool.members(["m0000"], clear_annotations=True, annotation_versions=fresh, report_counts=True)
    assert annotations.get("m0000")["boxes"] == []


def test_transfer_receipt_resumes_after_partial_annotation_failure(tmp_path, monkeypatch):
    _, annotations, pool = _fixture(tmp_path)
    versions = pool.annotation_conflicts(["m0000"])["annotation_versions"]
    original = AnnotationRepository.upsert_many
    calls = {"count": 0}

    def fail_once(self, rows, **kwargs):
        calls["count"] += 1
        if calls["count"] == 1:
            raise RuntimeError("injected annotation owner failure")
        return original(self, rows, **kwargs)

    monkeypatch.setattr(AnnotationRepository, "upsert_many", fail_once)
    revision = pool.revision()
    with pytest.raises(ValueError, match="TRANSFER_PARTIAL"):
        pool.members(["m0000"], action="add", expected_revision=revision,
                     operation_id="op-partial", project_id="p",
                     operation_kind="negative_pool.members.v2",
                     clear_annotations=True, annotation_versions=versions,
                     report_counts=True)
    pending = pool.member_operation("op-partial", algorithm_id="", project_id="p")
    assert pending["gt_conversion_status"] == "pending"
    assert annotations.get("m0000")["boxes"]

    completed = pool.members(["m0000"], action="add", expected_revision=revision,
                             operation_id="op-partial", project_id="p",
                             operation_kind="negative_pool.members.v2",
                             clear_annotations=True, annotation_versions=versions,
                             report_counts=True)
    assert completed["gt_conversion_status"] == "completed"
    assert completed["cleared_annotations"] == 1
    stored = pool.member_operation("op-partial", algorithm_id="", project_id="p")
    assert stored["gt_conversion_status"] == "completed"
    # The receipt completion is itself an owner-evidence change and advances
    # the same revision it reports, so U3 can never see same-revision drift.
    assert stored["negative_pool_revision"] == pool.revision()
    assert annotations.get("m0000")["boxes"] == []


def test_clear_annotations_rejects_non_boolean_and_preflight_is_read_only(tmp_path):
    _, annotations, pool = _fixture(tmp_path)
    before = annotations.get("m0000")
    with pytest.raises(ValueError, match="boolean"):
        pool.members(["m0000"], clear_annotations="false")
    preflight = pool.annotation_conflicts(["m0000", "m0003"])
    assert preflight["count"] == 1
    assert preflight["annotation_versions"] == {"m0000": before["version"]}
    assert annotations.get("m0000") == before


def test_transfer_evidence_is_part_of_the_formal_annotation_snapshot(tmp_path):
    from platform_core.u3_shadow import export_project_snapshot

    repository, annotations, pool = _fixture(tmp_path)
    versions = pool.annotation_conflicts(["m0001"])["annotation_versions"]
    pool.members(["m0001"], clear_annotations=True, annotation_versions=versions)
    snapshot = export_project_snapshot(repository.project_path, repository.project_path.name)
    rows = snapshot["stores"]["annotations"]["evidence"]["annotation_transfer_evidence"]
    assert len(rows) == 1
    assert rows[0]["payload"]["image_id"] == "m0001"
    assert json.loads(rows[0]["payload"]["prior_annotation_json"])["boxes"][0]["label"] == "person"
