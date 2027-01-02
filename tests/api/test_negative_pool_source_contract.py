from __future__ import annotations

import json
import sqlite3
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from platform_core.annotation_repository import AnnotationRepository
from platform_core.material_repository import MaterialRepository
from platform_core.negative_pool import NegativePool
from platform_core.training_label_tasks import (
    resolve_training_label_contract, task_negative_context, task_negative_identity,
)
from platform_core.training_material_picker_api import training_material_picker_router
from platform_core.training_material_usage import TrainingMaterialUsage
from platform_core.training_selection_reference import (
    freeze_selection, read_selection, selection_context,
)

ENDPOINT = "/api/v62/projects/p1/training-materials"
KEYS = ("repository_revision", "annotation_revision", "usage_revision",
        "negative_pool_revision", "negative_confirmation_revision")
BASE = {"algorithm_asset_id": "a1", "role": "train", "train_labels": ["smoke"],
        "history_policy": "include_history"}


def _record(material_id: str, index: int) -> dict:
    return {
        "id": material_id, "filename": f"{material_id}.jpg",
        "storage_source_id": "default_local", "storage_type": "local",
        "object_key": f"uploads/{material_id}.jpg",
        "content_sha256": f"{index + 11:064x}"[-64:], "size_bytes": 900 + index,
        "processing_status": "processed", "box_count": 1, "annotated": True,
        "labels": ["smoke"], "width": 400, "height": 300,
        "created_at": f"2026-09-16T08:{index:02d}:00+00:00",
    }


def _fixture(tmp_path):
    data_dir = tmp_path / "data"
    project_path = data_dir / "projects" / "p1"
    repository = MaterialRepository(project_path)
    ids = [f"m{index:04d}" for index in range(8)]
    repository.upsert_many([_record(material_id, index) for index, material_id in enumerate(ids)])
    meta = {"labels": ["smoke", "person"],
            "label_meta": [{"code": "smoke", "status": "active"}, {"code": "person", "status": "active"}]}
    (project_path / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    annotations = AnnotationRepository(project_path)
    pool = NegativePool(repository)
    category = pool.category(name="公开背景")["id"]
    # Membership is created before the GT fixture: the public-pool transfer
    # contract is exercised in its own tests, not implicitly here.
    pool.members(["m0000"], category_ids=[category])
    pool.members(["m0001"], category_ids=[category])
    pool.members(["m0002"], algorithm_id="a1")
    pool.members(["m0003"], algorithm_id="a2")
    pool.members(["m0004"], category_ids=[category], algorithm_id="a1")
    pool.members(["m0005"], algorithm_id="a1")
    pool.members(["m0007"], algorithm_id="a1")
    rows = []
    for material_id in ("m0000", "m0003", "m0006"):
        label = "smoke" if material_id in {"m0000", "m0006"} else "person"
        rows.append({"image_id": material_id, "annotation_state": "annotated",
                     "annotation_scope": ["smoke", "person"],
                     "boxes": [{"id": f"box-{material_id}", "label": label,
                                "x1": 40, "y1": 20, "x2": 200, "y2": 100}]})
    # Legal public-pool members carry no current target boxes. m0001/m0002/m0004
    # represent transferred/confirmed background material for the smoke scope;
    # m0005/m0007 stay unannotated pending material.
    rows.extend({
        "image_id": material_id, "annotation_state": "confirmed_empty",
        "annotation_scope": ["smoke", "person"], "boxes": [],
    } for material_id in ("m0001", "m0002", "m0004"))
    annotations.upsert_many(rows)
    annotations.upsert_many([{
        "image_id": material_id, "annotation_state": "unannotated",
        "annotation_scope": [], "boxes": [],
    } for material_id in ("m0005", "m0007")])
    task_path = data_dir / "task_runtime" / "tasks.sqlite3"
    task_path.parent.mkdir(parents=True, exist_ok=True)
    sqlite3.connect(task_path).close()
    TrainingMaterialUsage(task_path).mark_coverage("p1", "a1", complete=True)
    app = FastAPI()
    app.include_router(training_material_picker_router(
        lambda project_id: {"id": project_id} if project_id == "p1" else None,
        lambda: data_dir,
        algorithm_provider=lambda _project, algorithm_id: {"id": algorithm_id, "versions": []},
    ))
    return TestClient(app), repository, annotations, pool, data_dir, project_path


def _revisions(data_dir, payload, role=None):
    context = selection_context(data_dir, "p1", payload, role or payload.get("role") or "train")
    return dict(zip(KEYS, context["revisions"])), context


def _post(client, path, payload):
    return client.post(ENDPOINT + path, json=payload)


def test_pool_source_lists_public_members_and_keeps_legacy_algorithm_scope_readable(tmp_path):
    client, *_ = _fixture(tmp_path)
    project = _post(client, "/page", {**BASE, "negative_pool_only": True,
                                      "negative_pool_scope": "project", "page_size": 50})
    assert project.status_code == 200, project.text
    body = project.json()
    assert body["negative_pool_scope"] == "project"
    # Public pool: every member without a current annotation conflict. Historical
    # algorithm claims no longer exclude m0002/m0004.
    assert {row["id"] for row in body["items"]} == {"m0001", "m0002", "m0004", "m0005", "m0007"}

    algorithm = _post(client, "/page", {**BASE, "negative_pool_only": True,
                                        "negative_pool_scope": "algorithm", "page_size": 50})
    assert algorithm.status_code == 200, algorithm.text
    assert algorithm.json()["negative_pool_scope"] == "algorithm"
    assert {row["id"] for row in algorithm.json()["items"]} == {"m0002", "m0004", "m0005", "m0007"}

    # The legacy entry now defaults to the public pool.
    legacy = _post(client, "/page", {**BASE, "negative_pool_only": True, "page_size": 50})
    assert {row["id"] for row in legacy.json()["items"]} == {"m0001", "m0002", "m0004", "m0005", "m0007"}

    legacy_project = client.get(ENDPOINT, params={
        "algorithm_asset_id": "a1", "negative_pool_only": "true",
        "negative_pool_scope": "project", "history_policy": "include_history", "limit": 50})
    assert legacy_project.status_code == 200, legacy_project.text
    assert {row["id"] for row in legacy_project.json()["items"]} == {
        "m0001", "m0002", "m0004", "m0005", "m0007"}


def test_pool_freeze_only_freezes_formal_confirmed_negatives(tmp_path):
    client, _repository, _annotations, _pool, data_dir, _project = _fixture(tmp_path)
    project_scope = {**BASE, "negative_pool_only": True, "negative_pool_scope": "project"}
    revisions, context = _revisions(data_dir, project_scope)
    frozen = _post(client, "/selection-reference", {**project_scope, "request_id": str(uuid4())})
    assert frozen.status_code == 200, frozen.text
    assert frozen.json()["count"] == 3
    assert set(read_selection(data_dir, frozen.json()["selection_ref"], context)) == {
        "m0001", "m0002", "m0004"}

    algorithm_scope = {**BASE, "negative_pool_only": True, "negative_pool_scope": "algorithm"}
    frozen_algorithm = _post(client, "/selection-reference", {**algorithm_scope, "request_id": str(uuid4())})
    assert frozen_algorithm.status_code == 200, frozen_algorithm.text
    assert frozen_algorithm.json()["count"] == 2

    # A pool source may not be frozen as pending or positive rows.
    pending = _post(client, "/selection-reference", {
        **project_scope, "sample_role": "pending_negative", "request_id": str(uuid4())})
    assert pending.status_code == 422
    assert "只能冻结已确认负样本" in pending.json()["detail"]


def test_train_picker_filters_positive_and_pool_samples_with_the_same_history_policy(tmp_path):
    client, _repository, _annotations, _pool, data_dir, _project = _fixture(tmp_path)
    usage = TrainingMaterialUsage(data_dir / "task_runtime" / "tasks.sqlite3")
    usage.record_selected("p1", "a1", "old-training", {
        "snapshot_id": "old-snapshot", "images": [
            {"image_id": material_id, "role": "train", "content_sha256": _record(material_id, index)["content_sha256"]}
            for material_id, index in (("m0001", 1), ("m0006", 6))
        ],
    })
    usage.record_execution("old-training", first_batch=True, completed_epoch=True)

    pool_scope = {"negative_pool_only": True, "negative_pool_scope": "project", "defer_role_counts": True}
    cases = (
        (pool_scope, "confirmed_negative", {"m0001", "m0002", "m0004"}, {"m0002", "m0004"}),
        ({"labels": ["smoke"], "annotation_state": "annotated"}, "positive", {"m0000", "m0006"}, {"m0000"}),
    )
    for source, sample_role, historical_ids, new_ids in cases:
        scope = {**BASE, **source}
        browsing = _post(client, "/role-page", {**scope, "history_policy": "new_for_algorithm"})
        assert browsing.status_code == 200, browsing.text
        assert {row["id"] for row in browsing.json()["items"] if row["sample_role"] == sample_role} == historical_ids
        assert {row["id"] for row in browsing.json()["items"] if row["training_usage"]["excluded"]} == historical_ids - new_ids
        for policy, expected in (("include_history", historical_ids), ("new_for_algorithm", new_ids)):
            scoped = {**scope, "history_policy": policy}
            endpoint = "/role-page" if source is pool_scope else "/page"
            listed = _post(client, endpoint, {**scoped, "browse_only": False})
            assert listed.status_code == 200, listed.text
            items = [row for row in listed.json()["items"] if row.get("sample_role", sample_role) == sample_role]
            assert {row["id"] for row in items} == expected
            if source is pool_scope:
                assert all(row["annotation_state"] == "confirmed_empty" and row["box_count"] == 0 for row in items)
            frozen = _post(client, "/selection-reference", {
                **scoped, "sample_role": sample_role, "request_id": str(uuid4()),
            })
            assert frozen.status_code == 200, frozen.text
            _, context = _revisions(data_dir, scoped)
            assert set(read_selection(data_dir, frozen.json()["selection_ref"], context)) == expected

    legacy_filters = _post(client, "/role-page", {**BASE, **pool_scope, "annotation_state": "annotated"})
    assert legacy_filters.status_code == 200, legacy_filters.text
    assert legacy_filters.json()["items"] == []


def test_pool_derive_rejects_members_that_lost_formal_negative_status(tmp_path):
    client, _repository, _annotations, _pool, data_dir, _project = _fixture(tmp_path)
    scope = {**BASE, "negative_pool_only": True, "negative_pool_scope": "algorithm"}
    revisions, context = _revisions(data_dir, scope)
    # A parent that still contains a pending row (as could exist if the formal
    # GT changed after freeze) must fail closed on the next confirmation.
    parent = freeze_selection(data_dir, context, ["m0002", "m0005"],
                              request_id=str(uuid4()), request_scope=json.dumps(scope, sort_keys=True))
    derived = _post(client, "/selection-derive", {
        **scope, "parent_ref": parent["selection_ref"], "excluded_image_ids": [],
        "expected_revisions": revisions, "confirm": True, "request_id": str(uuid4()),
    })
    assert derived.status_code == 422
    assert "已失去正式负样本资格" in derived.json()["detail"]


def test_pool_union_combines_ordinary_and_both_pool_sources(tmp_path):
    client, _repository, _annotations, _pool, data_dir, _project = _fixture(tmp_path)
    union = {**BASE, "negative_pool_scope": "project", "positive_ids": ["m0006"],
             "negative_ids": ["m0001", "m0002", "m0004"]}
    revisions, _context = _revisions(data_dir, union)
    legal = _post(client, "/selection-union", {**union, "expected_revisions": revisions,
                                               "request_id": str(uuid4())})
    assert legal.status_code == 200, legal.text
    assert legal.json()["count"] == 4

    # m0003 is in the public pool but still keeps a formal person box, so the
    # no-current-GT pool contract rejects it even though its label is outside
    # the smoke scope.
    foreign = _post(client, "/selection-union", {
        **union, "negative_ids": ["m0003"], "expected_revisions": revisions,
        "request_id": str(uuid4())})
    assert foreign.status_code == 422
    assert "正式负样本资格" in foreign.json()["detail"]

    conflict_target = _post(client, "/selection-union", {
        **union, "negative_ids": ["m0000"], "expected_revisions": revisions,
        "request_id": str(uuid4())})
    assert conflict_target.status_code == 422
    assert "正式负样本资格" in conflict_target.json()["detail"]

    pending = _post(client, "/selection-union", {
        **union, "negative_ids": ["m0005"], "expected_revisions": revisions,
        "request_id": str(uuid4())})
    assert pending.status_code == 422
    assert "正式负样本资格" in pending.json()["detail"]

    algorithm_union = {**BASE, "negative_pool_scope": "algorithm", "positive_ids": ["m0006"],
                       "negative_ids": ["m0002", "m0004"]}
    algorithm_revisions, _context = _revisions(data_dir, algorithm_union)
    assert _post(client, "/selection-union", {
        **algorithm_union, "expected_revisions": algorithm_revisions,
        "request_id": str(uuid4())}).status_code == 200
    assert _post(client, "/selection-union", {
        **algorithm_union, "negative_ids": ["m0001"],
        "expected_revisions": algorithm_revisions, "request_id": str(uuid4())}).status_code == 422

    stale = dict(revisions, annotation_revision=str(int(revisions["annotation_revision"]) + 1))
    assert _post(client, "/selection-union", {
        **union, "expected_revisions": stale, "request_id": str(uuid4())}).status_code == 409

    unknown_label = {**union, "train_labels": ["missing-label"]}
    unknown_revisions, _context = _revisions(data_dir, unknown_label)
    assert _post(client, "/selection-union", {
        **unknown_label, "expected_revisions": unknown_revisions,
        "request_id": str(uuid4())}).status_code == 422


def test_project_pool_reference_is_usable_as_a_union_negative_source(tmp_path):
    client, _repository, _annotations, _pool, data_dir, _project = _fixture(tmp_path)
    scope = {**BASE, "negative_pool_only": True, "negative_pool_scope": "project"}
    frozen = _post(client, "/selection-reference", {**scope, "request_id": str(uuid4())})
    assert frozen.status_code == 200, frozen.text
    union = {**BASE, "negative_pool_scope": "project", "positive_ids": ["m0006"],
             "negative_ref": frozen.json()["selection_ref"]}
    revisions, _context = _revisions(data_dir, union)
    combined = _post(client, "/selection-union", {**union, "expected_revisions": revisions,
                                                  "request_id": str(uuid4())})
    assert combined.status_code == 200, combined.text
    assert combined.json()["count"] == 4


def test_receipt_confirmed_member_can_join_the_algorithm_pool_union(tmp_path):
    client, repository, annotations, _pool, data_dir, project_path = _fixture(tmp_path)
    contract = resolve_training_label_contract(
        data_dir, project_path, {"algorithm_asset_id": "a1", "train_labels": ["smoke"]},
        {"id": "a1", "versions": []}, require_positive_evidence=False,
        include_base_weight_digest=False)
    row = {**annotations.get("m0007"), "content_sha256": repository.get("m0007")["content_sha256"],
           "id": "m0007"}
    receipts = annotations.confirm_task_negatives(
        task_negative_context(contract), [task_negative_identity(row, contract)],
        {"actor_id": "source-contract"})
    assert receipts

    union = {**BASE, "negative_pool_scope": "algorithm", "positive_ids": ["m0006"],
             "negative_ids": ["m0007"]}
    revisions, _context = _revisions(data_dir, union)
    accepted = _post(client, "/selection-union", {**union, "expected_revisions": revisions,
                                                  "request_id": str(uuid4())})
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["count"] == 2


def test_independent_test_cannot_freeze_from_the_project_pool(tmp_path):
    client, _repository, _annotations, _pool, data_dir, _project = _fixture(tmp_path)
    scope = {**BASE, "role": "test", "negative_pool_only": True, "negative_pool_scope": "project"}
    refused = _post(client, "/selection-reference", {**scope, "request_id": str(uuid4())})
    assert refused.status_code == 422, refused.text
    assert "仅可用于训练" in refused.text
    # The same pool source stays a legal Train-only freeze.
    frozen = _post(client, "/selection-reference", {**scope, "role": "train", "request_id": str(uuid4())})
    assert frozen.status_code == 200, frozen.text
    assert frozen.json()["count"] == 3


def test_ordinary_test_entrance_refuses_foreign_pool_members_and_content_aliases(tmp_path):
    client, repository, annotations, _pool, data_dir, _project = _fixture(tmp_path)
    scope = {**BASE, "role": "test", "history_policy": "new_for_algorithm"}
    # m0003 is only in another algorithm's pool, but has formal GT.
    refused = _post(client, "/selection-summary",
                    {**scope, "image_ids": ["m0003"], "validate_selection": True})
    assert refused.status_code == 422, refused.text
    assert "仅可用于训练" in refused.text
    # A re-uploaded alias (same content digest) of a pool member is refused too.
    repository.upsert_many([_record("m0008", 0)])
    annotations.upsert_many([{
        "image_id": "m0008", "annotation_state": "annotated",
        "annotation_scope": ["smoke", "person"],
        "boxes": [{"id": "box-m0008", "label": "person", "x1": 40, "y1": 20, "x2": 200, "y2": 100}],
    }])
    alias = _post(client, "/selection-summary",
                  {**scope, "image_ids": ["m0008"], "validate_selection": True})
    assert alias.status_code == 422, alias.text
    assert "仅可用于训练" in alias.text
    # An ordinary formal-GT material that is not pool-restricted stays selectable.
    ordinary = _post(client, "/selection-summary",
                     {**scope, "image_ids": ["m0006"], "validate_selection": True})
    assert ordinary.status_code == 200, ordinary.text
    assert ordinary.json()["selection_validation"]["eligible_count"] == 1


def test_pool_member_without_a_digest_is_excluded_by_identity_in_test_queries(tmp_path):
    client, repository, annotations, _pool, data_dir, _project = _fixture(tmp_path)
    # A historical pool member may have no content digest at all; identity alone
    # must still exclude it from Test/evaluation, while Train keeps it.
    row = _record("m0001", 1)
    row["content_sha256"] = ""
    repository.upsert_many([row])
    scope = {**BASE, "history_policy": "new_for_algorithm"}
    ordinary = _post(client, "/page", {**scope, "page_size": 50})
    assert ordinary.status_code == 200, ordinary.text
    assert "m0001" in {item["id"] for item in ordinary.json()["items"]}
    test_page = _post(client, "/page", {**scope, "role": "test", "page_size": 50})
    assert test_page.status_code == 200, test_page.text
    assert "m0001" not in {item["id"] for item in test_page.json()["items"]}
    train_bulk = _post(client, "/bulk-selection", {**scope, "role": "train", "all_available": True})
    assert train_bulk.status_code == 200, train_bulk.text
    assert "m0001" in set(train_bulk.json()["items"])
    test_bulk = _post(client, "/bulk-selection", {**scope, "role": "test", "all_available": True})
    assert test_bulk.status_code == 200, test_bulk.text
    assert "m0001" not in set(test_bulk.json()["items"])
    role_page = _post(client, "/role-page", {**scope, "role": "test",
                                            "sample_role": "confirmed_negative", "page": 1, "page_size": 50})
    assert role_page.status_code == 200, role_page.text
    assert "m0001" not in {item["id"] for item in role_page.json()["items"]}
    train_role_page = _post(client, "/role-page", {**scope, "role": "train",
                                                   "sample_role": "confirmed_negative", "page": 1, "page_size": 50})
    assert train_role_page.status_code == 200, train_role_page.text
    assert "m0001" in {item["id"] for item in train_role_page.json()["items"]}


def test_test_freeze_never_offers_pool_members_or_their_aliases(tmp_path):
    client, repository, annotations, _pool, data_dir, _project = _fixture(tmp_path)
    repository.upsert_many([_record("m0008", 0)])
    annotations.upsert_many([{
        "image_id": "m0008", "annotation_state": "annotated",
        "annotation_scope": ["smoke", "person"],
        "boxes": [{"id": "box-m0008", "label": "person", "x1": 40, "y1": 20, "x2": 200, "y2": 100}],
    }])
    scope = {**BASE, "role": "test", "history_policy": "new_for_algorithm"}
    freeze_payload = {**scope, "request_id": str(uuid4())}
    frozen = _post(client, "/selection-reference", freeze_payload)
    assert frozen.status_code == 200, frozen.text
    _revisions_map, context = _revisions(data_dir, freeze_payload, "test")
    members = set(read_selection(data_dir, frozen.json()["selection_ref"], context))
    assert "m0006" in members
    assert members.isdisjoint({"m0000", "m0001", "m0002", "m0003", "m0004",
                               "m0005", "m0007", "m0008"})


def test_test_union_validates_the_full_frozen_train_and_test_sets(tmp_path):
    client, repository, annotations, _pool, data_dir, _project = _fixture(tmp_path)
    repository.upsert_many([_record("m0008", 8)])
    annotations.upsert_many([{
        "image_id": "m0008", "annotation_state": "annotated", "annotation_scope": ["smoke", "person"],
        "boxes": [{"id": "box-m0008", "label": "smoke", "x1": 40, "y1": 20, "x2": 200, "y2": 100}],
    }])
    test_scope = {**BASE, "role": "test"}

    def freeze(scope, query):
        response = _post(client, "/selection-reference", {**scope, "query": query, "request_id": str(uuid4())})
        assert response.status_code == 200, response.text
        assert response.json()["count"] == 1
        return response.json()["selection_ref"]

    train = freeze(BASE, "m0006.jpg")
    overlaps_train = freeze(test_scope, "m0006.jpg")
    separated = freeze(test_scope, "m0008.jpg")
    revisions, context = _revisions(data_dir, test_scope)
    union_scope = {**test_scope, "train_selection_ref": train, "expected_revisions": revisions}
    blocked = _post(client, "/selection-union", {
        **union_scope, "request_id": str(uuid4()),
        "source_refs": [{"kind": "ordinary", "selection_ref": overlaps_train}],
    })
    assert blocked.status_code == 422, blocked.text
    assert "独立 Test 与训练素材不能重叠" in blocked.json()["detail"]

    request = {**union_scope, "request_id": str(uuid4()),
               "source_refs": [{"kind": "ordinary", "selection_ref": separated}]}
    accepted = _post(client, "/selection-union", request)
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["count"] == 1
    assert read_selection(data_dir, accepted.json()["selection_ref"], context) == ["m0008"]
    replay = _post(client, "/selection-union", request)
    assert replay.status_code == 200, replay.text
    assert replay.json()["selection_ref"] == accepted.json()["selection_ref"]

    # A replacement Train scope is checked against the already accepted Test receipt.
    replacement_train = freeze(BASE, "m0008.jpg")
    replacement_check = _post(client, "/selection-union", {
        **union_scope, "train_selection_ref": replacement_train, "request_id": str(uuid4()),
        "source_refs": [{"kind": "ordinary", "selection_ref": accepted.json()["selection_ref"]}],
    })
    assert replacement_check.status_code == 422, replacement_check.text
    assert "独立 Test 与训练素材不能重叠" in replacement_check.json()["detail"]
