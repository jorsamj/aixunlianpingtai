from __future__ import annotations

import json
import sqlite3
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from platform_core.annotation_repository import AnnotationRepository
from platform_core.material_repository import MaterialRepository
from platform_core.negative_pool import NegativePool
from platform_core.training_material_picker_api import training_material_picker_router
from platform_core.training_material_usage import TrainingMaterialUsage
from platform_core.training_selection_reference import (
    freeze_selection, read_selection, selection_context,
)

ENDPOINT = "/api/v62/projects/p1/training-materials"
KEYS = ("repository_revision", "annotation_revision", "usage_revision",
        "negative_pool_revision", "negative_confirmation_revision")
BASE = {"algorithm_asset_id": "a1", "train_labels": ["fire"],
        "history_policy": "include_history"}

MATERIALS = [
    ("m0000", "train-a.jpg", "fire"),
    ("m0001", "train-b.jpg", "fire"),
    ("m0002", "test-a.jpg", "fire"),
    ("m0003", "test-b.jpg", "fire"),
    ("n0004", "bg-a.jpg", "person"),
    ("n0005", "bg-b.jpg", "person"),
    ("n0006", "bg-other.jpg", "person"),
    ("m0007", "pending.jpg", ""),
    ("n0008", "bg-c.jpg", "person"),
    ("n0004", "pool-a.jpg", ""),
    ("n0005", "pool-b.jpg", ""),
    ("n0006", "pool-other.jpg", ""),
    ("n0008", "pool-c.jpg", ""),
]


def _fixture(tmp_path):
    data_dir = tmp_path / "data"
    project_path = data_dir / "projects" / "p1"
    repository = MaterialRepository(project_path)
    repository.upsert_many([{
        "id": material_id, "filename": name,
        "storage_source_id": "default_local", "storage_type": "local",
        "object_key": f"uploads/{name}", "content_sha256": f"{index + 31:064x}"[-64:],
        "size_bytes": 700 + index, "processing_status": "processed",
        "box_count": 1, "annotated": True, "labels": ["fire"], "width": 320, "height": 240,
        "created_at": f"2026-09-17T10:{index:02d}:00+00:00",
    } for index, (material_id, name, _label) in enumerate(MATERIALS)])
    (project_path / "meta.json").write_text(json.dumps({
        "labels": ["fire", "person"],
        "label_meta": [{"code": "fire", "status": "active"}, {"code": "person", "status": "active"}],
    }), encoding="utf-8")
    annotations = AnnotationRepository(project_path)
    annotations.upsert_many([{
        "image_id": material_id,
        "annotation_state": "annotated" if label else "unannotated",
        "annotation_scope": ["fire", "person"] if label else [],
        "boxes": ([{"id": f"box-{material_id}", "label": label,
                    "x1": 20, "y1": 15, "x2": 160, "y2": 120}] if label else []),
    } for material_id, _name, label in MATERIALS])
    task_path = data_dir / "task_runtime" / "tasks.sqlite3"
    task_path.parent.mkdir(parents=True, exist_ok=True)
    sqlite3.connect(task_path).close()
    TrainingMaterialUsage(task_path).mark_coverage("p1", "a1", complete=True)
    pool = NegativePool(repository)
    category = pool.category(name="公共背景")["id"]
    pool.members(["n0004", "n0008"], algorithm_id="a1")
    pool.members(["n0005"], category_ids=[category])
    pool.members(["n0006"], algorithm_id="a2")
    from platform_core.training_label_tasks import task_negative_context, task_negative_identity
    for algorithm in ("a1", "a2"):
        contract = {"algorithm_id": algorithm, "effective_label_codes": ["fire"],
                    "task_negative_confirmations": []}
        rows = [{**annotations.get(image_id),
                 "content_sha256": repository.get(image_id)["content_sha256"],
                 "id": image_id}
                for image_id in ("n0004", "n0005", "n0006", "n0008")]
        annotations.confirm_task_negatives(
            task_negative_context(contract),
            [task_negative_identity(row, contract) for row in rows],
            {"actor_id": "union-fixture"},
        )
    app = FastAPI()
    app.include_router(training_material_picker_router(
        lambda project_id: {"id": project_id} if project_id == "p1" else None,
        lambda: data_dir,
        algorithm_provider=lambda _project, algorithm_id: {"id": algorithm_id, "versions": []},
    ))
    return TestClient(app), repository, annotations, data_dir, project_path, pool


def _revisions(data_dir, payload, role=None):
    context = selection_context(data_dir, "p1", payload, role or payload.get("role") or "train")
    return dict(zip(KEYS, context["revisions"])), context


def _post(client, path, payload):
    return client.post(ENDPOINT + path, json=payload)


def test_train_union_deduplicates_same_role_sources_and_keeps_the_true_count(tmp_path):
    client, _repository, _annotations, data_dir, _project, _pool = _fixture(tmp_path)
    union = {**BASE, "role": "train", "positive_ids": ["m0000", "n0004"], "negative_ids": ["n0004"]}
    revisions, _context = _revisions(data_dir, union)
    combined = _post(client, "/selection-union", {**union, "expected_revisions": revisions,
                                                  "request_id": str(uuid4())})
    assert combined.status_code == 200, combined.text
    assert set(combined.json()) == {"selection_ref", "count"}
    assert combined.json()["count"] == 2
    context = selection_context(data_dir, "p1", union, "train")
    assert set(read_selection(data_dir, combined.json()["selection_ref"], context)) == {"m0000", "n0004"}


def test_train_union_rejects_test_members_from_both_explicit_and_frozen_scopes(tmp_path):
    client, _repository, _annotations, data_dir, _project, _pool = _fixture(tmp_path)
    test_scope = {**BASE, "role": "test", "query": "train"}
    test_freeze = _post(client, "/selection-reference", {**test_scope, "request_id": str(uuid4())})
    assert test_freeze.status_code == 200, test_freeze.text
    assert test_freeze.json()["count"] == 2

    union = {**BASE, "role": "train", "positive_ids": ["m0000"]}
    revisions, _context = _revisions(data_dir, union)
    assert _post(client, "/selection-union", {
        **union, "test_image_ids": ["m0000"], "expected_revisions": revisions,
        "request_id": str(uuid4())}).status_code == 422
    assert _post(client, "/selection-union", {
        **union, "test_selection_ref": test_freeze.json()["selection_ref"],
        "expected_revisions": revisions, "request_id": str(uuid4())}).status_code == 422
    assert _post(client, "/selection-union", {
        **union, "test_image_ids": [], "expected_revisions": revisions,
        "request_id": str(uuid4())}).status_code == 200


def test_test_union_refuses_pool_sources_and_keeps_ordinary_checks(tmp_path):
    client, _repository, _annotations, data_dir, _project, _pool = _fixture(tmp_path)
    train_scope = {**BASE, "role": "train", "query": "train"}
    train_freeze = _post(client, "/selection-reference", {**train_scope, "request_id": str(uuid4())})
    assert train_freeze.status_code == 200, train_freeze.text
    assert train_freeze.json()["count"] == 2

    for scope, ids in (("project", ["n0004", "n0005"]), ("algorithm", ["n0006"])):
        union = {**BASE, "role": "test", "negative_pool_scope": scope,
                 "positive_ids": ["m0002", "m0003"], "negative_ids": ids,
                 "train_selection_ref": train_freeze.json()["selection_ref"]}
        revisions, _context = _revisions(data_dir, union, "test")
        refused = _post(client, "/selection-union", {**union, "expected_revisions": revisions,
                                                     "request_id": str(uuid4())})
        assert refused.status_code == 422, refused.text
        assert "仅可用于训练" in refused.json()["detail"]

    union = {**BASE, "role": "test", "positive_ids": ["m0002", "m0003"],
             "train_selection_ref": train_freeze.json()["selection_ref"]}
    revisions, _context = _revisions(data_dir, union, "test")
    combined = _post(client, "/selection-union", {**union, "expected_revisions": revisions,
                                                  "request_id": str(uuid4())})
    assert combined.status_code == 200, combined.text
    assert combined.json()["count"] == 2
    context = selection_context(data_dir, "p1", union, "test")
    assert set(read_selection(data_dir, combined.json()["selection_ref"], context)) == {"m0002", "m0003"}

    summary = _post(client, "/selection-summary", {
        **BASE, "role": "test", "summary_only": True,
        "test_selection_ref": combined.json()["selection_ref"]})
    assert summary.status_code == 200, summary.text
    assert summary.json()["requested_count"] == summary.json()["matched_count"] == 2
    assert summary.json()["selection_reference"] is True


def test_test_union_rejects_train_overlap_from_a_frozen_train_reference(tmp_path):
    client, _repository, _annotations, data_dir, _project, _pool = _fixture(tmp_path)
    train_freeze = _post(client, "/selection-reference", {
        **BASE, "role": "train", "query": "test", "request_id": str(uuid4())})
    assert train_freeze.status_code == 200, train_freeze.text
    union = {**BASE, "role": "test", "positive_ids": ["m0002"],
             "train_selection_ref": train_freeze.json()["selection_ref"]}
    revisions, _context = _revisions(data_dir, union, "test")
    rejected = _post(client, "/selection-union", {**union, "expected_revisions": revisions,
                                                   "request_id": str(uuid4())})
    assert rejected.status_code == 422
    assert "不能重叠" in rejected.json()["detail"]


def test_test_union_requires_a_train_scope_and_keeps_per_member_gt_checks(tmp_path):
    client, _repository, _annotations, data_dir, _project, _pool = _fixture(tmp_path)
    union = {**BASE, "role": "test", "positive_ids": ["m0002"]}
    revisions, _context = _revisions(data_dir, union, "test")
    assert _post(client, "/selection-union", {
        **union, "expected_revisions": revisions, "request_id": str(uuid4())}).status_code == 422

    train_freeze = _post(client, "/selection-reference", {
        **BASE, "role": "train", "query": "train", "request_id": str(uuid4())})
    assert train_freeze.status_code == 200, train_freeze.text
    with_pending = {**union, "positive_ids": ["m0002", "m0007"],
                    "train_selection_ref": train_freeze.json()["selection_ref"]}
    revisions, _context = _revisions(data_dir, with_pending, "test")
    rejected = _post(client, "/selection-union", {
        **with_pending, "expected_revisions": revisions, "request_id": str(uuid4())})
    assert rejected.status_code == 422
    assert "独立 Test 资格" in rejected.json()["detail"]


def test_test_union_rejects_another_algorithms_dedicated_negative(tmp_path):
    client, _repository, _annotations, data_dir, _project, _pool = _fixture(tmp_path)
    train_freeze = _post(client, "/selection-reference", {
        **BASE, "role": "train", "query": "train", "request_id": str(uuid4())})
    union = {**BASE, "role": "test", "positive_ids": ["m0002"],
             "negative_pool_scope": "project", "negative_ids": ["n0006"],
             "train_selection_ref": train_freeze.json()["selection_ref"]}
    revisions, _context = _revisions(data_dir, union, "test")
    rejected = _post(client, "/selection-union", {**union, "expected_revisions": revisions,
                                                   "request_id": str(uuid4())})
    assert rejected.status_code == 422
    # Pools are Train-only now, so the foreign negative is refused before the
    # older source-scope message could be reached.
    assert "仅可用于训练" in rejected.json()["detail"]


def test_union_rejects_fixed_zip_reference_as_a_source(tmp_path):
    from platform_core.zip_fixed_training import MODE

    client, _repository, _annotations, data_dir, _project, _pool = _fixture(tmp_path)
    scope = {**BASE, "role": "train"}
    _revisions_value, context = _revisions(data_dir, scope)
    fixed = freeze_selection(data_dir, context, ["m0000"], request_id=str(uuid4()),
                             request_scope=json.dumps({"sample_role": MODE}))
    union = {**BASE, "role": "train", "positive_ref": fixed["selection_ref"]}
    revisions, _context = _revisions(data_dir, union)
    rejected = _post(client, "/selection-union", {**union, "expected_revisions": revisions,
                                                   "request_id": str(uuid4())})
    assert rejected.status_code == 422


def test_derived_train_reference_can_be_combined_with_pool_negatives(tmp_path):
    client, _repository, _annotations, data_dir, _project, _pool = _fixture(tmp_path)
    scope = {**BASE, "role": "train", "query": "train"}
    revisions, context = _revisions(data_dir, scope)
    parent = _post(client, "/selection-reference", {**scope, "request_id": str(uuid4())})
    assert parent.status_code == 200, parent.text
    derived = _post(client, "/selection-derive", {
        **scope, "parent_ref": parent.json()["selection_ref"], "excluded_image_ids": ["m0000"],
        "expected_revisions": revisions, "confirm": True, "request_id": str(uuid4())})
    assert derived.status_code == 200, derived.text
    assert derived.json()["count"] == 1

    union = {**BASE, "role": "train", "positive_ref": derived.json()["selection_ref"],
             "negative_ids": ["n0004"]}
    union_revisions, _context = _revisions(data_dir, union)
    combined = _post(client, "/selection-union", {**union, "expected_revisions": union_revisions,
                                                  "request_id": str(uuid4())})
    assert combined.status_code == 200, combined.text
    assert combined.json()["count"] == 2
    union_context = selection_context(data_dir, "p1", union, "train")
    assert set(read_selection(data_dir, combined.json()["selection_ref"], union_context)) == {"m0001", "n0004"}


def test_train_union_rejects_a_history_exposed_explicit_member(tmp_path):
    client, repository, _annotations, data_dir, _project, _pool = _fixture(tmp_path)
    usage = TrainingMaterialUsage(data_dir / "task_runtime" / "tasks.sqlite3")
    source = repository.get("m0000")
    usage.record_selected("p1", "a1", "past", {
        "snapshot_id": "source", "images": [{
            "image_id": "m0000", "role": "train", "content_sha256": source["content_sha256"]}]})
    usage.record_execution("past", completed_epoch=True)

    union = {**BASE, "role": "train", "positive_ids": ["m0000"], "history_policy": "new_for_algorithm"}
    revisions, _context = _revisions(data_dir, union)
    rejected = _post(client, "/selection-union", {**union, "expected_revisions": revisions,
                                                   "request_id": str(uuid4())})
    assert rejected.status_code == 422
    assert "当前策略不可使用" in rejected.json()["detail"]

    allowed = {**union, "history_policy": "include_history"}
    revisions, _context = _revisions(data_dir, allowed)
    assert _post(client, "/selection-union", {
        **allowed, "expected_revisions": revisions, "request_id": str(uuid4())}).status_code == 200


def test_union_without_labels_cannot_create_an_unconfirmed_negative_reference(tmp_path):
    client, _repository, _annotations, data_dir, _project, pool = _fixture(tmp_path)
    pool.members(["m0007"], algorithm_id="a1")
    unlabelled = {"algorithm_asset_id": "a1", "role": "train",
                  "positive_ids": ["m0000"], "negative_ids": ["m0007"]}
    response = _post(client, "/selection-union", {**unlabelled, "request_id": str(uuid4())})
    assert response.status_code == 422, response.text
    assert "标签" in response.json()["detail"]


def test_negative_reference_source_identity_is_symmetric(tmp_path):
    client, _repository, _annotations, data_dir, _project, _pool = _fixture(tmp_path)
    project_scope = {**BASE, "role": "train", "negative_pool_only": True,
                     "negative_pool_scope": "project"}
    project_freeze = _post(client, "/selection-reference", {
        **project_scope, "request_id": str(uuid4())})
    assert project_freeze.status_code == 200, project_freeze.text
    project_ref = project_freeze.json()["selection_ref"]

    algorithm_scope = {**BASE, "role": "train", "negative_pool_only": True,
                       "negative_pool_scope": "algorithm"}
    algorithm_freeze = _post(client, "/selection-reference", {
        **algorithm_scope, "request_id": str(uuid4())})
    assert algorithm_freeze.status_code == 200, algorithm_freeze.text
    algorithm_ref = algorithm_freeze.json()["selection_ref"]

    def union(negative_ref, scope):
        payload = {**BASE, "role": "train", "positive_ids": ["m0000"],
                   "negative_ref": negative_ref, "negative_pool_scope": scope}
        revisions, _context = _revisions(data_dir, payload)
        return _post(client, "/selection-union", {
            **payload, "expected_revisions": revisions, "request_id": str(uuid4())})

    rejected = union(project_ref, "algorithm")
    assert rejected.status_code == 422
    assert "来源" in rejected.json()["detail"]
    assert union(project_ref, "project").status_code == 200
    assert union(algorithm_ref, "project").status_code == 422
    assert union(algorithm_ref, "algorithm").status_code == 200

    # A legacy reference without a recorded source keeps working only for the
    # historical algorithm meaning. It still carries the task label contract.
    from platform_core.training_selection_reference import freeze_selection
    _revisions_value, context = _revisions(data_dir, {
        "algorithm_asset_id": "a1", "role": "train", "train_labels": ["fire"],
        "history_policy": "include_history"})
    legacy = freeze_selection(
        data_dir, context, ["n0004"], request_id=str(uuid4()),
        request_scope=json.dumps({"negative_pool_only": True,
                                  "sample_role": "confirmed_negative"}))
    assert union(legacy["selection_ref"], "algorithm").status_code == 200
    assert union(legacy["selection_ref"], "project").status_code == 422


def test_positive_extra_members_receive_the_same_history_precheck(tmp_path):
    client, repository, _annotations, data_dir, _project, _pool = _fixture(tmp_path)
    usage = TrainingMaterialUsage(data_dir / "task_runtime" / "tasks.sqlite3")
    source = repository.get("m0002")
    usage.record_selected("p1", "a1", "past-extra", {
        "snapshot_id": "extra", "images": [{
            "image_id": "m0002", "role": "train", "content_sha256": source["content_sha256"]}]})
    usage.record_execution("past-extra", completed_epoch=True)

    parent_scope = {**BASE, "role": "train", "query": "train",
                    "history_policy": "new_for_algorithm"}
    parent = _post(client, "/selection-reference", {**parent_scope, "request_id": str(uuid4())})
    assert parent.status_code == 200, parent.text

    union = {**BASE, "role": "train", "positive_ref": parent.json()["selection_ref"],
             "positive_extra_ids": ["m0002"], "history_policy": "new_for_algorithm"}
    revisions, _context = _revisions(data_dir, union)
    rejected = _post(client, "/selection-union", {**union, "expected_revisions": revisions,
                                                   "request_id": str(uuid4())})
    assert rejected.status_code == 422
    assert "当前策略不可使用" in rejected.json()["detail"]

    include_scope = {**BASE, "role": "train", "query": "train",
                     "history_policy": "include_history"}
    include_parent = _post(client, "/selection-reference", {
        **include_scope, "request_id": str(uuid4())})
    assert include_parent.status_code == 200, include_parent.text
    allowed = {**union, "positive_ref": include_parent.json()["selection_ref"],
               "history_policy": "include_history"}
    revisions, _context = _revisions(data_dir, allowed)
    accepted = _post(client, "/selection-union", {**allowed, "expected_revisions": revisions,
                                                  "request_id": str(uuid4())})
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["count"] == 3


def _freeze(client, payload):
    return _post(client, "/selection-reference", {**payload, "request_id": str(uuid4())})


def _derived(client, data_dir, payload, parent_ref, excluded):
    revisions, _context = _revisions(data_dir, payload)
    return _post(client, "/selection-derive", {
        **payload, "parent_ref": parent_ref, "excluded_image_ids": excluded,
        "expected_revisions": revisions, "confirm": True, "request_id": str(uuid4()),
    })


def test_multi_source_train_combines_three_frozen_references(tmp_path):
    client, _repository, _annotations, data_dir, _project, _pool = _fixture(tmp_path)
    ordinary = _freeze(client, {**BASE, "role": "train", "query": "train"})
    project = _freeze(client, {**BASE, "role": "train", "negative_pool_only": True,
                               "negative_pool_scope": "project"})
    algorithm = _freeze(client, {**BASE, "role": "train", "negative_pool_only": True,
                                 "negative_pool_scope": "algorithm"})
    assert ordinary.json()["count"] == 2
    assert project.json()["count"] == 4
    assert algorithm.json()["count"] == 2
    refs = [
        {"kind": "ordinary", "selection_ref": ordinary.json()["selection_ref"]},
        {"kind": "project", "selection_ref": project.json()["selection_ref"]},
        {"kind": "algorithm", "selection_ref": algorithm.json()["selection_ref"]},
    ]
    payload = {**BASE, "role": "train", "source_refs": refs}
    revisions, _context = _revisions(data_dir, payload)
    request_id = str(uuid4())
    combined = _post(client, "/selection-union", {
        **payload, "expected_revisions": revisions, "request_id": request_id})
    assert combined.status_code == 200, combined.text
    body = combined.json()
    assert body["count"] == 6
    assert body["requested_count"] == 8
    assert body["deduplicated_count"] == 2
    assert {row["kind"] for row in body["sources"]} == {"ordinary", "project", "algorithm"}
    context = selection_context(data_dir, "p1", payload, "train")
    members = set(read_selection(data_dir, body["selection_ref"], context))
    assert members == {"m0000", "m0001", "n0004", "n0005", "n0006", "n0008"}

    replay = _post(client, "/selection-union", {
        **payload, "expected_revisions": revisions, "request_id": request_id})
    assert replay.status_code == 200, replay.text
    assert replay.json() == body
    other = _post(client, "/selection-union", {
        **payload, "expected_revisions": revisions, "request_id": str(uuid4())})
    assert other.status_code == 200, other.text
    assert set(read_selection(data_dir, other.json()["selection_ref"], context)) == members


def test_multi_source_test_refuses_pool_sources_and_rejects_foreign_sources(tmp_path):
    client, _repository, _annotations, data_dir, _project, _pool = _fixture(tmp_path)
    train_ref = _freeze(client, {**BASE, "role": "train", "query": "train"})
    test_ordinary = _freeze(client, {**BASE, "role": "test", "query": "test"})
    assert test_ordinary.status_code == 200, test_ordinary.text
    assert test_ordinary.json()["count"] == 2
    # A Test-role pool freeze is no longer a legal source at all.
    project = _freeze(client, {**BASE, "role": "test", "negative_pool_only": True,
                               "negative_pool_scope": "project"})
    assert project.status_code == 422, project.text
    assert "仅可用于训练" in project.json()["detail"]
    payload = {**BASE, "role": "test",
               "source_refs": [
                   {"kind": "ordinary", "selection_ref": test_ordinary.json()["selection_ref"]},
               ],
               "train_selection_ref": train_ref.json()["selection_ref"]}
    revisions, _context = _revisions(data_dir, payload, "test")
    combined = _post(client, "/selection-union", {
        **payload, "expected_revisions": revisions, "request_id": str(uuid4())})
    assert combined.status_code == 200, combined.text
    assert combined.json()["count"] == 2
    context = selection_context(data_dir, "p1", payload, "test")
    assert set(read_selection(data_dir, combined.json()["selection_ref"], context)) == {
        "m0002", "m0003"}

    conflict_test = _freeze(client, {**BASE, "role": "test", "query": "train"})
    conflict_payload = {**BASE, "role": "train",
                        "source_refs": [{"kind": "ordinary",
                                         "selection_ref": train_ref.json()["selection_ref"]}],
                        "test_selection_ref": conflict_test.json()["selection_ref"]}
    revisions, _context = _revisions(data_dir, conflict_payload)
    rejected = _post(client, "/selection-union", {
        **conflict_payload, "expected_revisions": revisions, "request_id": str(uuid4())})
    assert rejected.status_code == 422
    assert "不能重叠" in rejected.json()["detail"]

    foreign = _freeze(client, {**BASE, "algorithm_asset_id": "a2", "role": "train",
                               "negative_pool_only": True,
                               "negative_pool_scope": "algorithm"})
    assert foreign.status_code == 200, foreign.text
    assert foreign.json()["count"] == 1
    foreign_payload = {**BASE, "role": "train",
                       "source_refs": [{"kind": "algorithm",
                                        "selection_ref": foreign.json()["selection_ref"]}]}
    revisions, _context = _revisions(data_dir, foreign_payload)
    assert _post(client, "/selection-union", {
        **foreign_payload, "expected_revisions": revisions,
        "request_id": str(uuid4())}).status_code == 422


def test_multi_source_derived_references_preserve_per_source_exclusions(tmp_path):
    client, _repository, _annotations, data_dir, _project, _pool = _fixture(tmp_path)
    ordinary_scope = {**BASE, "role": "train", "query": "train"}
    ordinary = _freeze(client, ordinary_scope)
    project_scope = {**BASE, "role": "train", "negative_pool_only": True,
                     "negative_pool_scope": "project"}
    project = _freeze(client, project_scope)
    algorithm_scope = {**BASE, "role": "train", "negative_pool_only": True,
                       "negative_pool_scope": "algorithm"}
    algorithm = _freeze(client, algorithm_scope)

    ordinary_child = _derived(client, data_dir, ordinary_scope,
                              ordinary.json()["selection_ref"], ["m0000"])
    project_child = _derived(client, data_dir, project_scope,
                             project.json()["selection_ref"], ["n0005"])
    algorithm_child = _derived(client, data_dir, algorithm_scope,
                               algorithm.json()["selection_ref"], ["n0008"])
    assert ordinary_child.json()["count"] == 1
    assert project_child.json()["count"] == 3
    assert algorithm_child.json()["count"] == 1

    refs = [
        {"kind": "ordinary", "selection_ref": ordinary_child.json()["selection_ref"]},
        {"kind": "project", "selection_ref": project_child.json()["selection_ref"]},
        {"kind": "algorithm", "selection_ref": algorithm_child.json()["selection_ref"]},
    ]
    payload = {**BASE, "role": "train", "source_refs": refs}
    revisions, _context = _revisions(data_dir, payload)
    request_id = str(uuid4())
    combined = _post(client, "/selection-union", {
        **payload, "expected_revisions": revisions, "request_id": request_id})
    assert combined.status_code == 200, combined.text
    body = combined.json()
    assert body["count"] == 4
    assert body["requested_count"] == 5
    assert body["deduplicated_count"] == 1
    context = selection_context(data_dir, "p1", payload, "train")
    assert set(read_selection(data_dir, body["selection_ref"], context)) == {
        "m0001", "n0004", "n0006", "n0008"}
    replay = _post(client, "/selection-union", {
        **payload, "expected_revisions": revisions, "request_id": request_id})
    assert replay.json() == body


def test_multi_source_rejects_source_identity_and_formal_negative_mismatches(tmp_path):
    from platform_core.training_selection_reference import freeze_selection
    from platform_core.zip_fixed_training import MODE

    client, _repository, _annotations, data_dir, _project, _pool = _fixture(tmp_path)
    ordinary = _freeze(client, {**BASE, "role": "train", "query": "train"})
    project = _freeze(client, {**BASE, "role": "train", "negative_pool_only": True,
                               "negative_pool_scope": "project"})

    def combine(refs):
        payload = {**BASE, "role": "train", "source_refs": refs}
        revisions, _context = _revisions(data_dir, payload)
        return _post(client, "/selection-union", {
            **payload, "expected_revisions": revisions, "request_id": str(uuid4())})

    assert combine([{"kind": "project",
                     "selection_ref": ordinary.json()["selection_ref"]}]).status_code == 422
    assert combine([{"kind": "ordinary",
                     "selection_ref": project.json()["selection_ref"]}]).status_code == 422
    assert combine([{"kind": "algorithm",
                     "selection_ref": project.json()["selection_ref"]}]).status_code == 422
    assert combine([{"kind": "ordinary",
                     "selection_ref": ordinary.json()["selection_ref"]},
                    {"kind": "ordinary",
                     "selection_ref": ordinary.json()["selection_ref"]}]).status_code == 422

    _revisions_value, context = _revisions(data_dir, {**BASE, "role": "train"})
    legacy = freeze_selection(
        data_dir, context, ["n0004"], request_id=str(uuid4()),
        request_scope=json.dumps({"negative_pool_only": True,
                                  "sample_role": "confirmed_negative"}))
    assert combine([{"kind": "algorithm",
                     "selection_ref": legacy["selection_ref"]}]).status_code == 200
    assert combine([{"kind": "project",
                     "selection_ref": legacy["selection_ref"]}]).status_code == 422

    pending = freeze_selection(
        data_dir, context, ["m0007"], request_id=str(uuid4()),
        request_scope=json.dumps({"negative_pool_only": True,
                                  "negative_pool_scope": "algorithm",
                                  "sample_role": "confirmed_negative"}))
    assert combine([{"kind": "algorithm",
                     "selection_ref": pending["selection_ref"]}]).status_code == 422

    fixed = freeze_selection(
        data_dir, context, ["m0000"], request_id=str(uuid4()),
        request_scope=json.dumps({"sample_role": MODE}))
    assert combine([{"kind": "ordinary",
                     "selection_ref": fixed["selection_ref"]}]).status_code == 422


def test_multi_source_accepts_bounded_explicit_supplements(tmp_path):
    client, _repository, _annotations, data_dir, _project, _pool = _fixture(tmp_path)
    ordinary = _freeze(client, {**BASE, "role": "train", "query": "train"})
    algorithm = _freeze(client, {**BASE, "role": "train", "negative_pool_only": True,
                                 "negative_pool_scope": "algorithm"})
    payload = {**BASE, "role": "train", "source_refs": [
        {"kind": "ordinary", "selection_ref": ordinary.json()["selection_ref"],
         "image_ids": ["m0002"]},
        {"kind": "algorithm", "selection_ref": algorithm.json()["selection_ref"],
         "image_ids": ["n0008"]},
    ]}
    revisions, _context = _revisions(data_dir, payload)
    combined = _post(client, "/selection-union", {
        **payload, "expected_revisions": revisions, "request_id": str(uuid4())})
    assert combined.status_code == 200, combined.text
    body = combined.json()
    assert body["count"] == 5
    assert body["requested_count"] == 6
    assert body["deduplicated_count"] == 1
    ordinary_source = next(row for row in body["sources"] if row["kind"] == "ordinary")
    algorithm_source = next(row for row in body["sources"] if row["kind"] == "algorithm")
    assert ordinary_source["explicit_count"] == 1
    assert algorithm_source["explicit_count"] == 1
    context = selection_context(data_dir, "p1", payload, "train")
    assert set(read_selection(data_dir, body["selection_ref"], context)) == {
        "m0000", "m0001", "m0002", "n0004", "n0008"}


def test_multi_source_explicit_supplement_rejects_unqualified_members(tmp_path):
    client, repository, _annotations, data_dir, _project, _pool = _fixture(tmp_path)
    ordinary = _freeze(client, {**BASE, "role": "train", "query": "train",
                                "history_policy": "new_for_algorithm"})
    algorithm = _freeze(client, {**BASE, "role": "train", "negative_pool_only": True,
                                 "negative_pool_scope": "algorithm"})

    def combine(ref, kind, ids, policy="include_history"):
        payload = {**BASE, "role": "train", "history_policy": policy, "source_refs": [
            {"kind": kind, "selection_ref": ref, "image_ids": ids}]}
        revisions, _context = _revisions(data_dir, payload)
        return _post(client, "/selection-union", {
            **payload, "expected_revisions": revisions, "request_id": str(uuid4())})

    assert combine(algorithm.json()["selection_ref"], "algorithm", ["n0006"]).status_code == 422
    assert combine(algorithm.json()["selection_ref"], "algorithm", ["n0005"]).status_code == 422

    usage = TrainingMaterialUsage(data_dir / "task_runtime" / "tasks.sqlite3")
    source = repository.get("m0002")
    usage.record_selected("p1", "a1", "past-supplement", {
        "snapshot_id": "supplement", "images": [{
            "image_id": "m0002", "role": "train", "content_sha256": source["content_sha256"]}]})
    usage.record_execution("past-supplement", completed_epoch=True)
    historical = _freeze(client, {**BASE, "role": "train", "query": "train",
                                  "history_policy": "new_for_algorithm"})
    rejected = combine(historical.json()["selection_ref"], "ordinary", ["m0002"],
                       policy="new_for_algorithm")
    assert rejected.status_code == 422
    assert "显式补选" in rejected.json()["detail"]
    included = _freeze(client, {**BASE, "role": "train", "query": "train",
                                "history_policy": "include_history"})
    assert combine(included.json()["selection_ref"], "ordinary", ["m0002"],
                   policy="include_history").status_code == 200


def test_multi_source_explicit_only_source_is_frozen_with_source_identity(tmp_path):
    client, _repository, _annotations, data_dir, _project, _pool = _fixture(tmp_path)
    payload = {**BASE, "role": "train", "source_refs": [
        {"kind": "ordinary", "image_ids": ["m0000", "m0001"]},
        {"kind": "project", "image_ids": ["n0004"]},
    ]}
    revisions, _context = _revisions(data_dir, payload)
    combined = _post(client, "/selection-union", {
        **payload, "expected_revisions": revisions, "request_id": str(uuid4())})
    assert combined.status_code == 200, combined.text
    assert combined.json()["count"] == 3
    assert combined.json()["requested_count"] == 3
    assert {row["selection_ref"] for row in combined.json()["sources"]} == {""}
    context = selection_context(data_dir, "p1", payload, "train")
    assert set(read_selection(data_dir, combined.json()["selection_ref"], context)) == {
        "m0000", "m0001", "n0004"}


def test_test_multi_source_requires_ground_truth_for_explicit_supplements(tmp_path):
    client, repository, annotations, data_dir, _project, _pool = _fixture(tmp_path)
    repository.upsert_many([{ "id": "m0009", "filename": "test-c.jpg",
        "storage_source_id": "default_local", "storage_type": "local",
        "object_key": "uploads/test-c.jpg", "content_sha256": "e" * 64, "size_bytes": 712,
        "processing_status": "processed", "box_count": 1, "annotated": True,
        "labels": ["fire"], "width": 320, "height": 240,
        "created_at": "2026-09-17T11:00:00+00:00"}])
    annotations.upsert_many([{
        "image_id": "m0009", "annotation_state": "annotated",
        "annotation_scope": ["fire", "person"],
        "boxes": [{"id": "box-m0009", "label": "fire", "x1": 20, "y1": 15, "x2": 160, "y2": 120}],
    }])
    train_ref = _freeze(client, {**BASE, "role": "train", "query": "train"})
    test_ordinary = _freeze(client, {**BASE, "role": "test", "query": "test"})

    def combine(ids):
        payload = {**BASE, "role": "test", "source_refs": [
            {"kind": "ordinary", "selection_ref": test_ordinary.json()["selection_ref"],
             "image_ids": ids},
        ], "train_selection_ref": train_ref.json()["selection_ref"]}
        revisions, _context = _revisions(data_dir, payload, "test")
        return _post(client, "/selection-union", {
            **payload, "expected_revisions": revisions, "request_id": str(uuid4())})

    legal = combine(["m0009"])
    assert legal.status_code == 200, legal.text
    assert legal.json()["count"] == 3
    assert legal.json()["requested_count"] == 4  # ref (m0002/m0003/m0009) +重复补选 m0009
    rejected = combine(["m0007"])
    assert rejected.status_code == 422
    assert "显式补选" in rejected.json()["detail"]


def test_combined_reference_survives_source_expiry_and_keeps_members(tmp_path):
    import json
    import sqlite3

    client, _repository, _annotations, data_dir, _project, _pool = _fixture(tmp_path)
    ordinary = _freeze(client, {**BASE, "role": "train", "query": "train"})
    algorithm = _freeze(client, {**BASE, "role": "train", "negative_pool_only": True,
                                 "negative_pool_scope": "algorithm"})
    payload = {**BASE, "role": "train", "source_refs": [
        {"kind": "ordinary", "selection_ref": ordinary.json()["selection_ref"]},
        {"kind": "algorithm", "selection_ref": algorithm.json()["selection_ref"]},
    ]}
    revisions, context = _revisions(data_dir, payload)
    combined = _post(client, "/selection-union", {
        **payload, "expected_revisions": revisions, "request_id": str(uuid4())})
    assert combined.status_code == 200, combined.text
    members = set(read_selection(data_dir, combined.json()["selection_ref"], context))

    for source in (ordinary.json()["selection_ref"], algorithm.json()["selection_ref"]):
        path = data_dir / "task_runtime" / "artifacts" / source / "selection.sqlite3"
        with sqlite3.connect(path) as database:
            row = database.execute(
                "SELECT value FROM meta WHERE key='training_selection'").fetchone()
            metadata = json.loads(row[0])
            metadata["expired"] = True
            database.execute(
                "UPDATE meta SET value=? WHERE key='training_selection'",
                (json.dumps(metadata, sort_keys=True),))
            database.commit()
    # Source references are expired, but the already-frozen combination remains
    # an immutable, consumable selection.
    assert set(read_selection(data_dir, combined.json()["selection_ref"], context)) == members


def test_union_replay_returns_same_receipt_after_source_expiry(tmp_path):
    import json
    import sqlite3

    client, _repository, _annotations, data_dir, _project, _pool = _fixture(tmp_path)
    ordinary = _freeze(client, {**BASE, "role": "train", "query": "train"})
    algorithm = _freeze(client, {**BASE, "role": "train", "negative_pool_only": True,
                                 "negative_pool_scope": "algorithm"})
    payload = {**BASE, "role": "train", "source_refs": [
        {"kind": "ordinary", "selection_ref": ordinary.json()["selection_ref"]},
        {"kind": "algorithm", "selection_ref": algorithm.json()["selection_ref"]},
    ]}
    revisions, _context = _revisions(data_dir, payload)
    request_id = str(uuid4())
    body = {**payload, "expected_revisions": revisions, "request_id": request_id}
    first = _post(client, "/selection-union", body)
    assert first.status_code == 200, first.text
    for source in (ordinary.json()["selection_ref"], algorithm.json()["selection_ref"]):
        path = data_dir / "task_runtime" / "artifacts" / source / "selection.sqlite3"
        with sqlite3.connect(path) as database:
            row = database.execute(
                "SELECT value FROM meta WHERE key='training_selection'").fetchone()
            metadata = json.loads(row[0])
            metadata["expired"] = True
            database.execute(
                "UPDATE meta SET value=? WHERE key='training_selection'",
                (json.dumps(metadata, sort_keys=True),))
            database.commit()
    # The server already published this request identity. Retrying after the
    # source ranges expired must return the same frozen combination instead of
    # re-reading (and rejecting) the expired sources.
    replay = _post(client, "/selection-union", body)
    assert replay.status_code == 200, replay.text
    assert replay.json()["selection_ref"] == first.json()["selection_ref"]
    assert replay.json()["count"] == first.json()["count"]
    # A different scope under the same UUID must not receive the old receipt.
    changed = {**body, "source_refs": [
        {"kind": "ordinary", "selection_ref": ordinary.json()["selection_ref"]}]}
    assert _post(client, "/selection-union", changed).status_code == 422
    # The combined receipt itself must still be valid: an expired final
    # reference cannot be replayed as a success.
    final_path = data_dir / "task_runtime" / "artifacts" / first.json()["selection_ref"] / "selection.sqlite3"
    with sqlite3.connect(final_path) as database:
        row = database.execute(
            "SELECT value FROM meta WHERE key='training_selection'").fetchone()
        metadata = json.loads(row[0])
        metadata["expired"] = True
        database.execute(
            "UPDATE meta SET value=? WHERE key='training_selection'",
            (json.dumps(metadata, sort_keys=True),))
        database.commit()
    assert _post(client, "/selection-union", body).status_code == 422


def test_legacy_union_replay_after_positive_source_expiry(tmp_path):
    import json
    import sqlite3

    client, _repository, _annotations, data_dir, _project, _pool = _fixture(tmp_path)
    positive = _freeze(client, {**BASE, "role": "train", "query": "train"})
    payload = {**BASE, "role": "train", "positive_ref": positive.json()["selection_ref"],
               "negative_ids": ["n0004"]}
    revisions, _context = _revisions(data_dir, payload)
    request_id = str(uuid4())
    body = {**payload, "expected_revisions": revisions, "request_id": request_id}
    first = _post(client, "/selection-union", body)
    assert first.status_code == 200, first.text
    path = data_dir / "task_runtime" / "artifacts" / positive.json()["selection_ref"] / "selection.sqlite3"
    with sqlite3.connect(path) as database:
        row = database.execute(
            "SELECT value FROM meta WHERE key='training_selection'").fetchone()
        metadata = json.loads(row[0])
        metadata["expired"] = True
        database.execute(
            "UPDATE meta SET value=? WHERE key='training_selection'",
            (json.dumps(metadata, sort_keys=True),))
        database.commit()
    replay = _post(client, "/selection-union", body)
    assert replay.status_code == 200, replay.text
    assert replay.json()["selection_ref"] == first.json()["selection_ref"]
    changed = {**body, "negative_ids": ["n0008"]}
    assert _post(client, "/selection-union", changed).status_code == 422


def test_legacy_positive_extra_replay_recovers_both_receipts(tmp_path):
    import json
    import sqlite3

    client, _repository, _annotations, data_dir, _project, _pool = _fixture(tmp_path)
    positive = _freeze(client, {**BASE, "role": "train", "query": "train"})
    payload = {**BASE, "role": "train", "positive_ref": positive.json()["selection_ref"],
               "positive_extra_ids": ["m0002"]}
    revisions, _context = _revisions(data_dir, payload)
    request_id = str(uuid4())
    body = {**payload, "expected_revisions": revisions, "request_id": request_id}
    first = _post(client, "/selection-union", body)
    assert first.status_code == 200, first.text
    assert first.json()["positive_selection_ref"].startswith("trainselection_")
    path = data_dir / "task_runtime" / "artifacts" / positive.json()["selection_ref"] / "selection.sqlite3"
    with sqlite3.connect(path) as database:
        row = database.execute(
            "SELECT value FROM meta WHERE key='training_selection'").fetchone()
        metadata = json.loads(row[0])
        metadata["expired"] = True
        database.execute(
            "UPDATE meta SET value=? WHERE key='training_selection'",
            (json.dumps(metadata, sort_keys=True),))
        database.commit()
    replay = _post(client, "/selection-union", body)
    assert replay.status_code == 200, replay.text
    assert replay.json() == first.json()
    assert replay.json()["positive_selection_ref"] == first.json()["positive_selection_ref"]


def test_union_replay_rejects_corrupted_final_receipt(tmp_path):
    import sqlite3

    client, _repository, _annotations, data_dir, _project, _pool = _fixture(tmp_path)
    positive = _freeze(client, {**BASE, "role": "train", "query": "train"})
    payload = {**BASE, "role": "train", "positive_ref": positive.json()["selection_ref"],
               "negative_ids": ["n0004"]}
    revisions, _context = _revisions(data_dir, payload)
    body = {**payload, "expected_revisions": revisions, "request_id": str(uuid4())}
    first = _post(client, "/selection-union", body)
    assert first.status_code == 200, first.text
    final_path = data_dir / "task_runtime" / "artifacts" / first.json()["selection_ref"] / "selection.sqlite3"
    with sqlite3.connect(final_path) as database:
        database.execute("DELETE FROM selection WHERE image_id=(SELECT image_id FROM selection LIMIT 1)")
        database.commit()
    assert _post(client, "/selection-union", body).status_code == 422
